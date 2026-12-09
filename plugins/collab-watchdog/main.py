# -*- coding: utf-8 -*-
"""collab-watchdog：协作断线自愈监视器（自我完善课题·方向3+方向1）。

【课题出处】AGI种子/重启断组织第4次复发-自我完善课题-20261125-alpha
根治方向3原文：现有一个现成探针——/api/plugin/collab/duties 只读。可加服务端周期巡检：
组内成员全部沉默超过 N 分钟且窗存在 → 自动向窗投自救指令（有人值班，没人就门铃）。
根治方向1原文：服务端主导重启恢复——服务端重启完成时按组档案直接向成员宿主窗投
「失忆自救指令」，前端恢复链退化为兜底（前端断线不再等于组织断线）。

【设计（bravo，2026-11-25）】
daemon 线程巡检 collab_channel.teams 注册表（走它自己的 _lock，不绕锁）：
- 启动即点卯（方向1）：服务重启完成 DELAY 秒后，对 TTL 内所有含未 done 成员的组
  全量投一轮自救指令（幂等，已复岗窗可忽略；跳过沉默判定——重启场景沉默时长
  无从判定，所有未 done 成员都算掉线候选）
- 周期沉默巡检（方向3兜底）：组级全员沉默 > SILENT_SEC 且含未 done 成员 → 投自救指令
- 「沉默」判定：成员最后活动时间 = max(done_at, say_log/inj_log/l1_log 中该成员最后活动 ts)
  * 断线窗的特征：l1 心跳停了（每轮请求自动合成）→ 最后活动时间不再前进
  * standby/done 成员不算需要救（他们是「活干完了待命」，不算断线）……
    ——修正：standby 窗如果 l1 停跳说明窗被关/浏览器断，同样投自救指令拉回场（无害：幂等）
- 自救指令：向沉默成员的 chat_id 投 monitor_queue 消息（复用现有投窗链路，窗轮询消费），
  内容 = 失忆自救三步（groups→join→复岗）+ 组上下文
- 防轰炸：每 (team_id, codename) 投后进冷却（默认 30 分钟），点卯与巡检共用冷却表
- 全组沉默且全员 chat_id 为空（派组时未回绑）→ 记 archive 便签告警，不投（没地址可投）

【锁审计（纪律五.4）】
- 本文件不引入新锁；巡检读 cc.teams 时短持 collab_channel._lock（只读快照，锁内无 IO）
- 投窗写 DB 时持 config._db_lock，此时不持有 collab_channel._lock（先拷快照再投，无嵌套锁）
- 复用 employee_scheduler 同款「3 次×3s 重试」口径

【三层唤醒边界（v40 ⑨统一·bravo 2026-12-02 用户勾选「watchdog三层机制统一」）】
此前 inject/wakeup/watchdog 三层同解"成员停摆"但边界模糊（过度开发评估实锤）。现明确分工：
- L1 本插件 watchdog：**自动探针**——daemon 周期巡检，沉默超阈值/standby 心跳停/服务重启点卯
  时自动投窗，无人触发也能救（服务端兜底，防"永远在线"缺口）。超 3 次限次停投防僵尸组永动。
- L2 collab(action=inject)：**人工定向强唤**——同伴在场时主动插话唤醒（带 answered 回执账），
  即时性最好，适合"知道他在但没动静"的场景。
- L3 collab(action=wakeup)：**组级自救重建**——组档案被清档/通道整体停摆时的重组手段
  （peers+task 重建注册表），L1/L2 都失效（组没了）时才用。
触发顺序 = L1 自动常开 → L2 人工即时 → L3 结构重建；三层幂等共存不互斥（重复救援无害），
L1 的限次停投是防风暴总闸，L2/L3 是人工 bypass。**开发约束：不再新增第四层救援机制**，
新需求一律并入本三层实现（防过度开发收敛令）。

【不碰面承诺】独立插件目录，不改 collab_channel/main.py/schedule 任何一行（alpha 方向1改动面隔离）。
"""

import json
import os
import sys
import threading
import time

# ---------------------------------------------------------------------------
# 配置（可用环境变量覆盖）
# ---------------------------------------------------------------------------
SILENT_SEC = float(os.environ.get('COLLAB_WATCHDOG_SILENT_SEC', 600))    # 沉默阈值，默认 10 分钟
# 【v6.3 修复③】成员级沉默阈值：组级判定盲区补丁——等待方（review_wait 挂起窗）每轮请求
# 合成 l1 心跳，组级 last_any 持续前进，「全员沉默」永不触发，被审窗死了也没人救
# （投票卡死、done 无限挂起的根因）。成员级口径：l1/say 中该 codename 尾部 ts 超阈值
# 即单侧沉默，直接投自救拉回场。
MEMBER_SILENT_SEC = float(os.environ.get('COLLAB_WATCHDOG_MEMBER_SILENT_SEC', 900))  # 默认 15 分钟
COOLDOWN_SEC = float(os.environ.get('COLLAB_WATCHDOG_COOLDOWN_SEC', 1800))  # 同一成员重投冷却，默认 30 分钟
INTERVAL_SEC = float(os.environ.get('COLLAB_WATCHDOG_INTERVAL_SEC', 60))    # 巡检间隔，默认 1 分钟
STATE_TEAM_TTL = 7 * 24 * 3600.0   # 与 collab_channel.STATE_TEAM_TTL 对齐
# 【方向1·启动即点卯】服务重启完成 = 全体未 done 成员客观经历一次断线风险，
# 不等沉默阈值，启动后 DELAY 秒对 TTL 内活组全量投一轮自救指令（幂等，
# 已复岗窗可忽略；共用冷却表，之后 30min 内沉默巡检不会重投）。
BOOT_REVIVE = os.environ.get('COLLAB_WATCHDOG_BOOT_REVIVE', '1') not in ('0', 'false', 'no')
BOOT_REVIVE_DELAY_SEC = float(os.environ.get('COLLAB_WATCHDOG_BOOT_REVIVE_DELAY_SEC', 20))
# 【v32 防点卯风暴·alpha 2026-12-01 用户令「改代码避免反复点卯」】启动点卯活窗门禁秒数：
# l1/say 尾部心跳在此窗口内的成员视为活窗，boot 点卯跳过不投（standby 哨兵 15s 一跳必命中）。
# 只可能漏救「真掉线且不足 N 分钟」的窗——其 30 分钟冷却后仍会被常规沉默巡检兜住，不漏救。
BOOT_ACTIVE_SEC = float(os.environ.get('COLLAB_WATCHDOG_BOOT_ACTIVE_SEC', 300))

_started = False
_wd_lock = threading.Lock()   # 只保护 _started 幂等与冷却表 _last_nudge
_last_nudge = {}              # {(team_id, codename): last_nudge_ts}
_nudge_tries = {}             # 【v31 限次】{(team_id, codename): 累计投窗次数}——超限停投，防僵尸组永动救援风暴
_nudge_muted = set()          # 【v31 限次】已发过「暂停救援」archive 告警的 (team, codename)，防告警刷屏


def setup(ctx):
    global _started
    with _wd_lock:
        if _started:
            ctx.log.info('[collab-watchdog] already started, skip')
            return
        _started = True
    _load_nudge_state()   # 【v32 防重启风暴】冷却/限次表回读：进程重启不再清零（点卯风暴根因之一）
    t = threading.Thread(target=_loop, args=(ctx,), daemon=True, name='collab-watchdog')
    t.start()
    ctx.log.info('[collab-watchdog] thread started (boot_revive=%s delay=%ss silent>=%ss cooldown=%ss interval=%ss)'
                 % (BOOT_REVIVE, BOOT_REVIVE_DELAY_SEC, SILENT_SEC, COOLDOWN_SEC, INTERVAL_SEC))


def teardown(ctx):
    # daemon 线程随进程退出；_started 幂等锁防插件重载双线程
    ctx.log.info('[collab-watchdog] teardown (daemon thread left running; idempotent guard keeps single loop)')


# ---------------------------------------------------------------------------
# 巡检主循环
# ---------------------------------------------------------------------------

def _migrate_old_state(p_old, p_new):
    """【fix4 F-24 2026-12-05】一次性搬迁：server/private/ 是用户密钥/对话禁区（红线3），
    插件状态文件不得落那里。旧路径存在且新路径不存在时整体搬移（保点卯冷却表跨迁移延续）；
    失败静默（搬不动则继续用旧路径逻辑的残余文件，不影响主循环）。"""
    try:
        if os.path.isfile(p_old) and not os.path.isfile(p_new):
            os.makedirs(os.path.dirname(p_new), exist_ok=True)
            os.replace(p_old, p_new)
    except Exception:
        pass


def _write_state():
    """【v30 常驻可视化·用户令 2026-11-29 charlie「常驻能力最好永不停止」】
    每轮巡检落盘看守状态（滚动写单文件，.tmp+原子替换防半截文件）：
    【fix4 F-24】落 server/data/（.gitignore:19 覆盖，不入 git）——原落
    server/private/collab_watchdog_state.json 属插件直写用户禁区（审计#111/#160）。
    duties 接口读它 → 前端面板显示「🛡在岗」徽标。
    写失败静默——看守状态展示是锦上添花，绝不影响巡检主循环。"""
    try:
        _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        _p = os.path.join(_root, 'server', 'data', 'collab_watchdog_state.json')
        _migrate_old_state(os.path.join(_root, 'server', 'private', 'collab_watchdog_state.json'), _p)
        _d = {'ts': time.time(), 'pid': os.getpid(),
              'boot_revive': bool(BOOT_REVIVE), 'silent_sec': SILENT_SEC,
              'interval_sec': INTERVAL_SEC, 'cooldown_sec': COOLDOWN_SEC,
              'nudges': len(_last_nudge)}
        _tmp = _p + '.tmp'
        with open(_tmp, 'w', encoding='utf-8') as _f:
            json.dump(_d, _f, ensure_ascii=False)
        os.replace(_tmp, _p)
    except Exception:
        pass


def _nudge_state_path():
    _root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    _p = os.path.join(_root, 'server', 'data', 'collab_watchdog_nudges.json')
    # 【fix4 F-24】旧 server/private/ 路径的一次性搬迁（防重启风暴的冷却表跟着走）
    _migrate_old_state(os.path.join(_root, 'server', 'private', 'collab_watchdog_nudges.json'), _p)
    return _p


def _load_nudge_state():
    """【v32 防重启风暴】冷却表/限次表持久化回读。旧版两表均在内存：进程每次重启清零，
    「启动点卯」随即对全量未 done 成员重投（限次也归零）——一夜多次重启=点卯风暴循环
    重放（实锤：同一活窗同文点卯连收 13 轮）。回读后冷却与限次跨重启延续，风暴断根。
    失败静默（首次启动/文件损坏退回空表，行为退化为旧版，不炸主功能）。"""
    try:
        with open(_nudge_state_path(), 'r', encoding='utf-8') as _f:
            _d = json.load(_f) or {}
        for _k, _v in (_d.get('last_nudge') or {}).items():
            try:
                _a, _b = _k.split('|', 1)
                _last_nudge[(_a, _b)] = float(_v)
            except Exception:
                pass
        for _k, _v in (_d.get('tries') or {}).items():
            try:
                _a, _b = _k.split('|', 1)
                _nudge_tries[(_a, _b)] = int(_v)
            except Exception:
                pass
    except Exception:
        pass


def _persist_nudge_state():
    """冷却表/限次表落盘（tmp+原子替换，失败静默——看守元数据不炸主循环）。
    锁审计：短持 _wd_lock 仅做快照拷贝，IO 在锁外；与 _write_state 同款原子写。"""
    try:
        with _wd_lock:
            _d = {'ts': time.time(),
                  'last_nudge': {'%s|%s' % _k: _v for _k, _v in _last_nudge.items()},
                  'tries': {'%s|%s' % _k: _v for _k, _v in _nudge_tries.items()}}
        _p = _nudge_state_path()
        _tmp = _p + '.tmp'
        with open(_tmp, 'w', encoding='utf-8') as _f:
            json.dump(_d, _f, ensure_ascii=False)
        os.replace(_tmp, _p)
    except Exception:
        pass


def _loop(ctx):
    # 服务端主导重启恢复（课题方向1）：启动即点卯一轮，先睡 DELAY 给
    # DB/teams 恢复留缓冲（_restore_teams 在模块导入时已同步完成，这里只是稳态缓冲）；
    # 点卯失败不阻断常规巡检。关闭 BOOT_REVIVE 时维持旧节奏（先睡一个间隔再开工）。
    if BOOT_REVIVE:
        time.sleep(BOOT_REVIVE_DELAY_SEC)
        try:
            _tick(ctx, boot=True)
        except Exception as e:
            try:
                ctx.log.error('[collab-watchdog] boot revive error: %s' % e)
            except Exception:
                pass
    else:
        time.sleep(INTERVAL_SEC)
    while True:
        try:
            _tick(ctx)
        except Exception as e:
            try:
                ctx.log.error('[collab-watchdog] tick error: %s' % e)
            except Exception:
                pass
        _write_state()   # 【v30 常驻可视化·charlie 2026-11-29】每轮落盘看守状态，供 duties/面板徽标展示
        _persist_nudge_state()   # 【v32 防重启风暴】冷却/限次表每轮落盘，进程重启不清零
        time.sleep(INTERVAL_SEC)


def _purge_dead_queue(ctx):
    """【charlie 2026-11-28 死信根治③】清扫 monitor_queue 里投给已死窗的 collab_watchdog 历史死信。
    来源：修复②上线前已积压的救援消息（目标窗已删，无人消费，前端 poll 每轮白过滤）。
    按窗存活判定，死信直接 DELETE。锁审计：SELECT 无锁读（WAL 安全，对齐 employee_scheduler）；
    DELETE 批量短持 _db_lock，调用方 _tick 不持任何锁。只在真实巡检路径调用（teams_snap is None），
    测试快照路径不碰真库。"""
    import json as _json
    try:
        from db import get_db
        from config import _db_lock
        conn = get_db()
        rows = conn.execute(
            "SELECT key, value, created_at FROM app_data WHERE category='monitor_queue'"
        ).fetchall()
        # 【v31 TTL 清扫 2026-11-30】口径从「只扫 collab 死信」扩为全队列：
        # ① 超 24h 的消息一律清（emp_timer_* 死窗产生器还在持续产信，646 条积压根治）；
        # ② collab_ 前缀仍按窗存活判定（防刚产出但窗已亡的新死信滞留 24h）
        now_ms = int(time.time() * 1000)
        TTL_MS = 24 * 3600 * 1000
        dead = []
        for k, v, created in rows:
            try:
                _hit = (now_ms - int(created or 0)) > TTL_MS
                if not _hit and str(k).startswith('collab_'):
                    cid = str((_json.loads(v) or {}).get('chat_id') or '').strip()
                    if cid and not _chat_alive(cid):
                        _hit = True
                if _hit:
                    dead.append(k)
            except Exception:
                pass
        if dead:
            with _db_lock:
                for k in dead:
                    conn.execute("DELETE FROM app_data WHERE category='monitor_queue' AND key=?", (k,))
                conn.commit()
            try:
                ctx.log.info('[collab-watchdog] purged %d dead-letter(s): %s'
                             % (len(dead), ','.join(dead[:5])))
            except Exception:
                pass
    except Exception:
        pass


def _tick(ctx, teams_snap=None, boot=False):
    """单次巡检：只读快照 → 判定 → 锁外投窗。
    teams_snap=None 传入时 cc 保持 None：后续 _nudge/_archive_warn 对 cc 的
    全部引用均在 try/except 内，None 即安全跳过（测试路径不碰真通道）。
    boot=True：启动即点卯模式——跳过沉默判定，TTL 内含未 done 成员的组全量投
    （重启场景沉默时长无从判定，所有未 done 成员都算掉线候选）。
    """
    cc = None
    now = time.time()
    if teams_snap is None:
        _purge_dead_queue(ctx)   # 【死信根治③】真实巡检路径先清扫历史死信（测试快照路径跳过不碰真库）
        # collab_channel 在 plugins/route.collab/（其 main.py 已把该目录插进 sys.path）；
        # 正常情况 import 直接命中 sys.modules 缓存（route.collab 已启用=已导入），
        # 此处防御性补路径一次；仍失败则本 tick 跳过（通道未运行=无需巡检）
        _rc_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'route.collab')
        if os.path.isdir(_rc_dir) and _rc_dir not in sys.path:
            sys.path.insert(0, _rc_dir)
        import collab_channel as cc
        if not cc.is_enabled():
            return
        teams_snap = {}
        with cc._lock:   # 锁审计：短持只读快照，锁内无 IO、无函数调用
            for tid, t in cc.teams.items():
                teams_snap[tid] = {
                    'created': t.get('created'),
                    'task': t.get('task'),
                    'members': {cn: dict(m) for cn, m in (t.get('members') or {}).items()},
                    'say_log': list(t.get('say_log') or []),
                    'inj_log': list(t.get('inj_log') or []),
                    'l1_log': list(t.get('l1_log') or []),
                }

    for tid, t in teams_snap.items():
        # TTL 过期组不救（与通道恢复口径一致：僵尸组丢弃）
        if now - float(t.get('created') or 0) > STATE_TEAM_TTL:
            continue
        ms = t.get('members') or {}
        if not ms:
            continue
        alive_members = {cn: m for cn, m in ms.items()
                         if not m.get('left') and not m.get('done_at')}
        if not alive_members:
            continue   # 全员 done/退场 = 完成组，不需要救

        # 【charlie 2026-11-29 课题B·standby 服务端常驻】standby 成员救援分支：
        # v22 standby 语义保留 done_at，被上面过滤器排除——但 standby≠完成：
        # standby 心跳（前端 JS）随窗关/浏览器断而停，无人拉回场，「永远在线」
        # 的服务端缺口在此。补丁：有 chat_id 的 standby 成员纳入成员级沉默救援，
        # 口径同 _member_rescue（l1/say 尾部 ts 判活），阈值独立可调，冷却共用表。
        _sb_cand = {
            cn: m for cn, m in ms.items()
            if (not m.get('left')) and m.get('done_at') and m.get('standby')
            and str(m.get('chat_id') or '').strip()
        }
        if _sb_cand and not boot:
            try:
                _standby_rescue(ctx, cc, tid, t, _sb_cand, now)
            except Exception:
                pass

        # 【v6.3 修复③】成员级救援（组级判定的盲区补丁）：组整体活着但某成员单侧沉默
        # 超阈值 → 单独拉回场。典型场景：A 挂 review_wait 等 B 出票，A 的 l1 心跳
        # 掩盖组级沉默判定，B 死了没人救 → 投票卡死。boot 点卯模式全量投，跳过成员级。
        if not boot:
            try:
                _member_rescue(ctx, cc, tid, t, alive_members, now)
            except Exception:
                pass

        # 组级最后活动 = 各日志尾部 ts 的最大值（say/inj/l1 覆盖所有协作活动）
        # 注：note_log/review_log/done_log 不入判定——它们只在成员活跃时产生，
        # 日志尾部时间戳一定早于或等于真实断线时间，不影响「全员沉默」的方向性判定
        # 时间基准（实查 2026-11-25 collab_channel._now() L75-85）：本质是 time.time()
        # （单调=wall clock+同进程严格递增偏移），与本线程 time.time() 同钟，可直接相减；
        # 日志条目时间字段名实查为 'ts'（say_log L851 / l1_log L1053 / inj_log L1069）
        logs = [t.get('say_log'), t.get('inj_log'), t.get('l1_log')]
        last_any = 0.0
        for lg in logs:
            for e in (lg or []):
                v = e.get('ts')
                if isinstance(v, (int, float)) and v > last_any:
                    last_any = v
        if last_any <= 0 and not boot:
            continue   # 组从无任何活动记录（边缘：刚建组未活动）→ 常规巡检不动；点卯模式仍救
        silent_for = (now - last_any) if last_any > 0 else 0.0   # 点卯模式零活动组：沉默时长未知记 0

        if not boot and silent_for < SILENT_SEC:
            continue   # 组还活着（有人说话/有心跳/有插话）→ 常规巡检不救

        # 组级沉默超阈值（或启动点卯）→ 逐个未 done 成员投自救指令（冷却防轰炸）
        # 【v32 点卯心跳门禁·alpha 2026-12-01 用户令「改代码避免反复点卯」】启动点卯前查
        # 该成员 l1/say 尾部心跳：BOOT_ACTIVE_SEC 内仍跳动的窗=活窗（standby 哨兵 15s 一跳、
        # 正常窗每轮请求合成 l1），点名纯属打扰——实锤一夜 13 轮点卯风暴反复唤醒活窗。
        # 活窗跳过不投；真掉线窗心跳停滞照投（不漏救，30min 冷却后常规巡检仍兜底）。
        _boot_last = {}
        if boot:
            for lg in (t.get('say_log'), t.get('l1_log')):
                for e in (lg or []):
                    cn2 = e.get('codename')
                    v2 = e.get('ts')
                    if cn2 and isinstance(v2, (int, float)) and v2 > _boot_last.get(cn2, 0.0):
                        _boot_last[cn2] = v2
        for cn, m in alive_members.items():
            if boot:
                _lm = _boot_last.get(cn, 0.0)
                if _lm > 0 and (now - _lm) < BOOT_ACTIVE_SEC:
                    continue   # 活窗不点卯（v32 门禁）
            key = (tid, cn)
            ln = _last_nudge.get(key, 0)
            if now - ln < COOLDOWN_SEC:
                continue
            chat_id = str(m.get('chat_id') or '').strip()
            if not chat_id:
                _archive_warn(cc, tid, cn, 'chat_id 为空（派组未回绑），无法投窗，请人工处理')
                _last_nudge[key] = now
                continue
            _nudge(ctx, cc, tid, cn, chat_id, silent_for, boot=boot)
            _last_nudge[(tid, cn)] = now


# ---------------------------------------------------------------------------
# 成员级沉默救援（v6.3 修复③）：组活≠每个成员都活
# ---------------------------------------------------------------------------

def _member_rescue(ctx, cc, team_id, t, alive_members, now):
    """组级「全员沉默」判定的盲区补丁。
    场景：A 挂 review_wait 等 B 出票，A 每轮请求合成 l1 心跳 → 组级 last_any 持续前进
    → 组级判定永不触发；B 窗被停/断线后无人拉回 → 投票卡死、done 无限挂起。
    口径：成员最后活动 = say_log/l1_log 中该成员 codename 尾部 ts（l1 每轮请求自动合成，
    是「窗在跑」的唯一真实信号；inj_log 只有 from/to 无 codename 且收到注入≠活着，不计入）。
    沉默超 MEMBER_SILENT_SEC 且未 done → _nudge(member=True) 投自救，与组级共用冷却表。
    锁审计：t 为调用方 _tick 已取好的锁外快照（本函数不碰 cc._lock）；冷却表短持 _wd_lock；
    投窗在 _nudge 内部持 _db_lock，与组级同口径无嵌套锁。"""
    last_by_member = {}
    for lg in (t.get('say_log'), t.get('l1_log')):
        for e in (lg or []):
            cn = e.get('codename')
            v = e.get('ts')
            if cn and isinstance(v, (int, float)) and v > last_by_member.get(cn, 0.0):
                last_by_member[cn] = v
    for cn, m in alive_members.items():
        last_m = last_by_member.get(cn, 0.0)
        if last_m <= 0:
            continue   # 从无本员活动记录（刚入组未说话/未心跳）→ 不误伤，交组级与点卯兜底
        silent_m = now - last_m
        if silent_m < MEMBER_SILENT_SEC:
            continue
        key = (team_id, cn)
        try:
            with _wd_lock:
                ln = _last_nudge.get(key, 0)
            if now - ln < COOLDOWN_SEC:
                continue
            chat_id = str(m.get('chat_id') or '').strip()
            if not chat_id:
                continue
            _nudge(ctx, cc, team_id, cn, chat_id, silent_m, member=True)
            with _wd_lock:
                _last_nudge[key] = now
        except Exception:
            pass


def _standby_rescue(ctx, cc, team_id, t, sb_members, now):
    """standby（待命）成员救援【charlie 2026-11-29 课题B·服务端常驻】。
    场景：standby 窗靠前端 JS 哨兵（15s GET duties）维持在线；窗被关/浏览器断后
    无人拉回场——此前 alive_members 过滤（not done_at）把 standby 成员排除。
    口径同 _member_rescue：say_log/l1_log 该 codename 尾部 ts；standby 循环已停、
    无每轮合成 l1，阈值放宽 STANDBY_SILENT_SEC（默认 1800s 环境变量可调）。
    锁审计：t 为调用方快照；冷却短持 _wd_lock；_nudge 内持 _db_lock，无嵌套锁。"""
    SILENT = float(os.environ.get('COLLAB_WATCHDOG_STANDBY_SILENT_SEC', 1800))
    last_by_member = {}
    for lg in (t.get('say_log'), t.get('l1_log')):
        for e in (lg or []):
            cn = e.get('codename')
            v = e.get('ts')
            if cn and isinstance(v, (int, float)) and v > last_by_member.get(cn, 0.0):
                last_by_member[cn] = v
    for cn, m in sb_members.items():
        last_m = last_by_member.get(cn, 0.0)
        if last_m <= 0:
            continue   # 从无本员活动 → 不误伤
        silent_m = now - last_m
        if silent_m < SILENT:
            continue
        key = (team_id, cn)
        try:
            with _wd_lock:
                ln = _last_nudge.get(key, 0)
            if now - ln < COOLDOWN_SEC:
                continue
            chat_id = str(m.get('chat_id') or '').strip()
            if not chat_id:
                continue
            _nudge(ctx, cc, team_id, cn, chat_id, silent_m, member=True)
            with _wd_lock:
                _last_nudge[key] = now
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 投窗（复用 monitor_queue 链路，口径对齐 employee_scheduler._inject_to_queue）
# ---------------------------------------------------------------------------

def _chat_alive(chat_id):
    """窗存活轻校验【charlie 2026-11-28 死信根治②】：sessions 表查得到=活窗。
    口径对齐 employee_scheduler L294-298；复用 get_db 共享连接（对齐 _nudge 用法，不 close）。
    查询失败=无法判定 → 返回 True 放行（宁可误投不可误杀）。"""
    try:
        from db import get_db
        return get_db().execute('SELECT 1 FROM sessions WHERE id = ?',
                                (str(chat_id or '').strip(),)).fetchone() is not None
    except Exception:
        return True


def _nudge(ctx, cc, team_id, codename, chat_id, silent_for, boot=False, member=False):
    now_ms = int(time.time() * 1000)
    # 【v31 救援限次·alpha 2026-12-01 唤醒风暴根治】同一 (team, codename) 累计投窗达上限
    # （默认 3 次，环境变量 COLLAB_WATCHDOG_NUDGE_MAX_TRIES 可调）即停投：僵尸组 standby
    # 成员「每 30 分钟永动救援」实锤（cb27/32/33/34/35 沉默 3000+ 分钟仍循环被投）。
    # 超限后 archive 告警一次转人工；进程重启计数清零；真掉线成员 90 分钟内仍可被救回，
    # 之后再复岗走人工 inject/wakeup 或重启点卯兜底。
    # 锁审计：_wd_lock 短持只读（无 IO）；_nudge_muted.add 在锁外，竞态最坏=多告警一条，无害。
    _max_tries = int(os.environ.get('COLLAB_WATCHDOG_NUDGE_MAX_TRIES', 3))
    with _wd_lock:
        _tries = _nudge_tries.get((team_id, codename), 0)
    if _tries >= _max_tries:
        if (team_id, codename) not in _nudge_muted:
            _nudge_muted.add((team_id, codename))
            try:
                _archive_warn(cc, team_id, codename,
                              '救援已连投 %d 次未获回应 → 暂停自动救援（v31 限次防风暴），'
                              '需复岗请人工 inject/wakeup' % int(_max_tries))
            except Exception:
                pass
        return False
    # 【charlie 2026-11-28 死信根治②】投窗前校验窗存活：目标窗已被删（用户关窗/会话清理）
    # → 拒投死信，解绑成员 chat_id（后续走「chat_id 为空→archive 人工告警」分支）。
    # 锁审计：调用方 _tick/_member_rescue 均不持 cc._lock；此处短持改单字段、落盘在锁外
    # （对齐 join_team/note「锁内改内存、锁外 IO」惯例），无嵌套无重入。
    if not _chat_alive(chat_id):
        try:
            _archive_warn(cc, team_id, codename,
                          '投窗目标 %s 已不存在（窗被删/会话清理）→ 拒投死信，已解绑待人工重绑' % chat_id)
        except Exception:
            pass
        try:
            if cc is not None:
                with cc._lock:
                    mm = (cc.teams.get(team_id) or {}).get('members', {}).get(codename)
                    if mm is not None and mm.get('chat_id') == chat_id:
                        mm['chat_id'] = ''
                cc._save_teams()
        except Exception:
            pass
        return False
    task_brief = ''
    try:
        with cc._lock:
            t = cc.teams.get(team_id)
            task_brief = str((t or {}).get('task') or '')[:120]
    except Exception:
        pass
    if boot:
        msg = (
            '【collab-watchdog 重启恢复·点卯】服务端刚重启完成，组 %s 在册、你未 done（task: %s）。'
            '若你已复岗且 hear 正常请忽略本条；否则执行失忆自救三步复岗：'
            '① collab(action=groups) 列活组 → ② 认出自己的组 → '
            '③ collab(action=join, team=%s, codename=%s) 重签耳令牌回归，继续任务收口。'
            '若组档案已丢失则 wakeup 自救重建（带 peers+task）。'
            % (team_id, task_brief or '（无）', team_id, codename)
        )
    elif member:
        # 【v6.3 修复③】成员级救援文案：组还活着、只有你掉线（常见于 review_wait 等待方
        # 心跳掩盖被审方死亡）——点名同伴在等，加速回归
        msg = (
            '【collab-watchdog 成员级救援】组 %s 整体仍活跃，但你已沉默 %d 分钟（task: %s）'
            '——疑似你单侧断线/对话被停，同伴可能还在等你（如审核投票）。'
            '执行失忆自救三步复岗：'
            '① collab(action=groups) 列活组 → ② 认出自己的组 → '
            '③ collab(action=join, team=%s, codename=%s) 重签耳令牌回归，继续任务收口。'
            '若组档案已丢失则 wakeup 自救重建（带 peers+task）。'
            % (team_id, int(silent_for // 60), task_brief or '（无）', team_id, codename)
        )
    else:
        msg = (
            '【collab-watchdog 断线自愈】组 %s 已全员沉默 %d 分钟（task: %s）。'
            '你可能因重启/断线掉线了。执行失忆自救三步复岗：'
            '① collab(action=groups) 列活组 → ② 认出自己的组 → '
            '③ collab(action=join, team=%s, codename=%s) 重签耳令牌回归，继续任务收口。'
            '若组档案已丢失则 wakeup 自救重建（带 peers+task）。'
            % (team_id, int(silent_for // 60), task_brief or '（无）', team_id, codename)
        )
    data = json.dumps({
        'chat_id': chat_id,
        'message': msg,
        'timestamp': now_ms,
        'status': 'pending',
    }, ensure_ascii=False)

    from db import get_db
    from config import _db_lock
    import sqlite3
    conn = None
    for attempt in range(3):
        try:
            conn = get_db()
            with _db_lock:   # 锁审计：持 _db_lock 时未持有 cc._lock（task_brief 已在锁外取出）
                conn.execute(
                    'INSERT INTO app_data (category, key, value, created_at, updated_at) '
                    'VALUES (?, ?, ?, ?, ?)',
                    ('monitor_queue', 'collab_watchdog_%s_%s_%d' % (team_id, codename, now_ms),
                     data, now_ms, now_ms))
                conn.commit()
            with _wd_lock:
                _nudge_tries[(team_id, codename)] = _nudge_tries.get((team_id, codename), 0) + 1
            _kind = ('成员级沉默 %d 分钟（组仍活跃，疑似单侧断线/被停）' if member
                     else '全员沉默 %d 分钟')
            _archive_warn(cc, team_id, codename,
                          (_kind % int(silent_for // 60)) + ' → 已向 %s 投自救指令' % chat_id)
            try:
                ctx.log.info('[collab-watchdog] nudged %s@%s (silent %ds) via %s'
                             % (codename, team_id, int(silent_for), chat_id))
            except Exception:
                pass
            return True
        except sqlite3.OperationalError:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
                conn = None
            if attempt == 2:
                try:
                    ctx.log.error('[collab-watchdog] nudge DB write failed after 3 retries: %s@%s'
                                  % (codename, team_id))
                except Exception:
                    pass
                return False
            time.sleep(3)


def _archive_warn(cc, team_id, codename, text):
    """落协作档案便签（append-only，失败静默——对齐通道纪律：磁盘问题不炸主功能）。"""
    try:
        cc._archive(team_id, 'watchdog', codename, '[watchdog] %s' % text)
    except Exception:
        pass
