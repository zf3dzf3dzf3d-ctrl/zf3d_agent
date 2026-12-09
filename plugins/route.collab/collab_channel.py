# -*- coding: utf-8 -*-
"""
collab_channel.py —— 多路对话协作通气·服务器旁挂通道（策划案 v3.2 #3）

纯旁挂模块：不 import 任何 server 核心模块（标准库 only），不碰分发层正式代码。
消费方：
  - collab 工具（say / set_ear / status 三 action，预演期 feature flag 注册，见 S3）
  - pool_worker.run_upstream 顶层的 hear 注入钩子（#5，十步预演步骤④实证）
  - 预演脚本 scripts/rehearse_collab.py 直打本文件函数（驾驶舱删除令 V-opt：不建驾驶舱）

v3.2 关键裁决落地点：
  - D1 派出即成组：team_id + 代号（北约音标池 alpha…juliet 共 10，v10.1 扩容），一次注册即成组
  - D8 半组存活：成员退场不炸组，退者新消息不再注入
  - say 配额：每分钟 6 条/人（v6.2 放宽，原 3 条；超限拒绝并记日志）
  - L1 合成提要：服务器从 task 快照自动合成，不受 say 配额限，独立节流（≥20s/条）
  - per-lane token-ack：协议头发 token，hear 注入消费后 ack，防"消费即置 null"串号歧义（反驳师④）
  - 档案落盘：private/记忆/协作档案/<team_id>/transcript.md（append-only）
  - feature flag：COLLAB_ENABLE=false 默认关；关=全部 API 拒绝工作，注册表零残留由调用方保证
"""

import ast
import contextlib
import json
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time

# ---------------------------------------------------------------------------
# 路径与常量
# ---------------------------------------------------------------------------

# 2026-11-24 收口裁决修正（验证师终验【中】偏差 + 用户明令"不要双目录副本"）：
# 旧 _BASE_DIR=plugins/ 使档案落 plugins/private/记忆/协作档案/，与项目根 private/ 形成第二副本。
# 现向上多取一级到仓库根，档案唯一落点=项目根 private/记忆/协作档案/。
_ZF_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ARCHIVE_DIR = os.environ.get('ZF_CC_TEST_ARCHIVE_DIR') or os.path.join(
    _ZF_ROOT, 'private', '记忆', '协作档案')
# ↑ 测试隔离钩子（2026-11-25 门禁假红复盘）：tests/test_collab_channel.py 在 import 前
#   设置 ZF_CC_TEST_ARCHIVE_DIR 指向临时目录，STATE_FP 随之落在临时目录，
#   测试的 purge/disable 不再触碰真实协作档案（旧版曾把真实 state.json 清空的根因）。

# say 配额：每分钟 6 条/人（v3.0 定案 3 条；【v6.2 用户令「更加灵活的交互」放宽至 6 条】
# 仍保留滑动窗口防回声室刷屏，ack 配额 10/分不变——播报更跟手，回执不受影响）
SAY_QUOTA_PER_MIN = 6
# 【v39 上限提升·2026-12-02 用户令「全部做一下」】两常量：内容幂等去重窗口 + 需回执超时阈值
DEDUP_WINDOW_SEC = 60      # 同成员同内容（say/inject）60s 内重复投递直接拦截（防乒乓空转）
ACK_OVERDUE_SEC = 300      # 【需回执】播报超 5 分钟未回执 → duties 出 ack_overdue 提醒（催收有据）
# ack 回执独立配额：每分钟 30 条/人（【v35 用户令「优化协作模式各工具，保证10-30个协作师没问题」
# 2026-11-30】10→30：30席互审场景每席每轮至少回执1条，10/分会在全员回执波次提前触顶拒收
# ——义务悬空即协作死锁；30=全席规模×1轮回执余量。ack 仍是终端消息不产生新义务，物理防乒乓）
ACK_QUOTA_PER_MIN = 30
# 插话 msg_id 序列（v6.2.1 撞号根治：从 inject 段上移到模块头——_restore_teams 在
# import 期即回填该序号防重启撞号，定义必须先于第192行的 restore 调用，否则 NameError
# 或回填后又被覆盖归零；线程安全由 _lock 保证）
_inject_seq = [0]
# L1 合成提要独立节流：最小间隔秒（v3.2 2-8 裁决：不受 say 配额限、独立节流；
# 【v6.2 用户令「更加灵活的交互」20s→10s】心跳更密，动向更快到达同伴）
L1_MIN_INTERVAL_SEC = 120.0  # 【v47 心跳风暴根治 2026-12-04·用户令 #1#2「主对话停止/通知打岔」】30→120：v33 已降到 30 仍不够——本组实测 4.5min 内 14 条心跳互拉（alpha/delta 30s 一轮）、l1:say=87:11；心跳+尾注强制响应滚成雪球=主对话过载停止与打岔的机制根源。心跳只报「进入新一轮请求」低价值动向，120s 足够感知在线性，say 结论不再被挤进折叠区。
# say 播报文本长度上限（防全量工具结果走 say 烧穿 token，挡位裁剪是 hear 侧职责）
# 【防变笨整改 v33 2026-12-02】2000→3000：结论类播报空间加大；超长由硬拒发改截断放行（见 say 函数体）
SAY_MAX_LEN = 3000
# 【消息类型/级别两维】（用户插话令 2026-11-24「消息要区分类型和警告错误级别，方便智能体之间排错」）
# type: progress=进度（默认）/review=审核结论/question=提问求助/error=错误报告
# severity: normal=普通（默认）/warning=警告/error=错误（错误级注入带【错误】标记，同伴一眼定位谁出了问题）
SAY_TYPES = ('progress', 'review', 'question', 'error')
SAY_SEVERITIES = ('normal', 'warning', 'error')
# L1 提要长度上限
L1_MAX_LEN = 500
# 【v31 大组风暴保护·接收侧折叠（用户令 2026-11-30「未来10个/30个对话同时协作」）】
# 30 人组一条全组 say 放大成 29 份注入、心跳 l1 每 10s×每人一条——接收侧单轮注入
# 必须有条数/字数上限，否则听者的上下文被播报风暴烧穿。折叠原则：
# ① 义务型（定向插话/插话回馈/便签/我方播报收执实况）永不折叠——丢了=漏指令漏义务；
# ② 通知型（say 播报/l1 心跳）超预算折叠中间条，say 优先于 l1（真人播报 > 心跳合成）；
# ③ 被折叠条目的 ts 全部并入水位 → 下轮不重发；全文已由 transcript.md 档案兜底（v8.1）；
# ④ 关键指令不被吞的兜底通道：同伴对必须被看到的内容用 inject 定向插话（义务型直达）。
HEAR_MAX_ITEMS = 40        # 单轮注入条数上限（义务型不占不折，见 _fold_hear_items）
HEAR_MAX_CHARS = 12000     # 单轮注入总字数软上限（超限时只截通知型 brief，义务型不动）
_OBLIGATION_KINDS = ('inject', 'inject_ack', 'note', 'ack_state')
_NOTIFY_KINDS = ('say', 'l1')
# 合法代号（D1）——【v8.0 用户令 2026-11-25「多协作小组共同开工/更大规模分组」4→8 扩容】
# 北约音标字母表续排：echo…hotel，与原四代号同风格；全库校验点均引用本元组，一处扩容处处生效
# 【v10.1 池扩容 8→10（用户令 2026-11-28「范围应该是10个人以下」）】
# 【v30 池扩容 10→30（用户令 2026-11-30「未来10个对话同时协作、甚至未来30个对话同时协作干活」）】
# 26 个北约音标全量启用 + 4 个扩展位 kilo 之后接 zulu01~zulu04（北约风格数字代号，防止重名冲突）；
# 池序即建组默认分配序：create_team 按 VALID_CODENAMES 顺序取 size-1 个空槽。
VALID_CODENAMES = (
    'alpha', 'bravo', 'charlie', 'delta', 'echo', 'foxtrot', 'golf', 'hotel',
    'india', 'juliet', 'kilo', 'lima', 'mike', 'november', 'oscar', 'papa',
    'quebec', 'romeo', 'sierra', 'tango', 'uniform', 'victor', 'whiskey',
    'xray', 'yankee', 'zulu', 'zulu01', 'zulu02', 'zulu03', 'zulu04')
# 合法耳挡（一期只 L0/L1，L2/L3 留枚举位但 set_ear 拒绝）
VALID_EAR_LEVELS = (0, 1, 2, 3)
ENABLED_EAR_LEVELS = (0, 1)

# feature flag（v3.2 #4 注：预演期临时注册与正式版同表同文件、flag 隔离；
# 默认关——关=全 API 拒绝，等价"注册表零残留"）
_flag = {'on': False}
_flag_lock = threading.Lock()

# ---------------------------------------------------------------------------
# 进程内注册表（线程安全）
# ---------------------------------------------------------------------------

_lock = threading.RLock()
_mono_lock = threading.Lock()
_last_mono_ts = 0.0


def _now():
    """单调时钟：保证同进程内每次调用严格递增。
    Windows time.time() 分辨率约 15ms，两条快速连发的 say 会拿到相同 ts，
    被 hear 水位过滤误丢（预演步骤④实锤）；通道层保证单调，消费方才能安全用 ts 做水位。"""
    global _last_mono_ts
    t = time.time()
    with _mono_lock:
        if t <= _last_mono_ts:
            t = _last_mono_ts + 0.001
        _last_mono_ts = t
    return t
# teams[team_id] = {
#   'created': ts, 'task': str, 'parent_chat_id': str（父对话窗 id，v4.1 父子收口）,
#   'members': {codename: {'chat_id': str, 'ear': int, 'ear_token': str|None,
#              'joined': ts, 'left': ts|None, 'status': 'working'|'done',
#              'done_at': ts|None, 'done_text': str|None}},
#   'say_log': [{...}], 'l1_log': [{...}], 'inj_log': [{...}], 'done_log': [{...}]
# }
teams = {}


def _ts_str(ts=None):
    return time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(ts or _now()))


# ---------------------------------------------------------------------------
# feature flag
# ---------------------------------------------------------------------------

def enable():
    """开启协作通道（预演期由脚本/工具注册方显式调用；预演结束 disable）"""
    with _flag_lock:
        _flag['on'] = True
        return True


def disable():
    """关闭协作通道。预演零残留承诺：调用方在 disable 前应先 purge_all_teams。"""
    with _flag_lock:
        _flag['on'] = False
        return True


def is_enabled():
    with _flag_lock:
        return _flag['on']


def _require_on():
    if not is_enabled():
        raise PermissionError('collab_channel 未启用（feature flag 关闭）')


# ---------------------------------------------------------------------------
# 【缺陷C根治 v5.1 主对话 2026-11-24】组档案持久化（teams 落盘 + 重导入自动恢复）
# 旧况（实战两轮实锤）：teams/_flag 全内存，插件热重载重建模块 → 组清零+flag 复位
# → 协作师报「组不存在 / wakeup 无法重组」，半程工作蒸发。根治三层：
#   ① 落盘：写动作经 _wrap_persist 收尾后 _save_teams() 原子写 state.json；
#   ② 恢复：模块（重）导入即 _restore_teams() 回填 teams，未完成组(TTL 内)自动开闸；
#   ③ purge_all_teams 同步删盘（预演零残留承诺含持久层，不破坏）。
# 纪律：json 标准库（纯标准库红线不破）；落盘失败静默降级（对齐 _archive，磁盘问题不炸通道）。
# ---------------------------------------------------------------------------
STATE_FP = os.path.join(ARCHIVE_DIR, 'state.json')
# 超过此秒数仍未完成的组视为僵尸组：恢复时丢弃（不再自动开闸），transcript 档案仍在磁盘可查
STATE_TEAM_TTL = 7 * 24 * 3600.0


def _save_teams():
    """注册表原子落盘（写动作收尾调用）。失败静默，返回 False。
    【v5.2 瘦身落盘（alpha 2026-11-28 用户令「多人协同加强·工程化」）】落盘前对
    每组统一执行 _prune_team_logs：六类日志只保热窗口（默认 400 条），done_text
    截到 DONE_PRUNE_LEN——transcript.md 档案本就兜底全史（v8.1 历史可读），
    state.json 只需承载「重启恢复热窗口+互审/配额/插话判定」。
    生产实锤：6.1.0 侧 state.json 曾无界膨胀到 3.2MB（say_log/l1_log 心跳/
    inject_log/done_text 全量堆积），每次写动作全量重写整个 3.2MB——长期值守
    必然拖垮写放大。根治：任何 _save_teams 落盘路径先瘦身再原子写。"""
    try:
        os.makedirs(ARCHIVE_DIR, exist_ok=True)
        with _lock:
            if PRUNE_LOGS:
                for t in teams.values():
                    _prune_team_logs(t)
            payload = json.dumps({'saved_at': time.time(),
                                  'inject_seq': _inject_seq[0],  # v6.2.1 撞号根治
                                  'teams': teams},
                                 ensure_ascii=False)
        tmp = STATE_FP + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            f.write(payload)
        os.replace(tmp, STATE_FP)   # 原子替换：断电不留半截文件
        return True
    except (OSError, ValueError, TypeError):
        return False


# 组档案瘦身常量【v5.2 alpha 2026-11-28 用户令「多人协同加强·工程化」】
# 生产实锤：6.1.0 侧 state.json 无界膨胀到 3.2MB——say_log（全量播报）、l1_log
# （每10s心跳合成提要）、inject_log、ack_log、done_log、note_log 六类日志只进
# 不出；done_text 可到 DONE_MAX_LEN=4000 且全员×幂等覆盖仍占位。每次写动作
# （say/ack/inject/done/建组）全量重写整个文件——长期值守写放大必然恶化。
# 根治原则：transcript.md 档案已兜底全史（v8.1 历史可读），state.json 只承载
# 「重启恢复热窗口 + 互审/配额/幽灵判定所需近期证据」。上限=硬截断，宁少勿胀。
# prune 开关（测试可置 PRUNE_LOGS=False 观察原始堆积行为）。
PRUNE_LOGS = True
# 【防变笨整改 v33 2026-12-02】热窗口扩容 400→800/800→1500/200→400：旧窗口在长任务组里
# 把早期结论挤出热窗（组长跑后 done/结论查不到=变笨观感）。transcript.md 兜底全史不变，
# state.json 仍有界（800条×约300字≈240KB，远小于 6.1.0 无界 3.2MB 实锤）。
LOG_CAP = 800                # 六类日志统一热窗口（条数）；满800新条目挤掉最老
DONE_PRUNE_LEN = 1500        # done_text 落盘截断长度（4000 全文只进 transcript.md）
L1_CAP = 400                 # l1_log 心跳提要独立上限（心跳已降频30s一条，窗口相应加大）
_PRUNE_LOG_KEYS = ('say_log', 'l1_log', 'inject_log', 'ack_log',
                   'done_log', 'note_log')


def _prune_team_logs(t):
    """单组日志瘦身（_save_teams 落盘前调用；内存即裁，重启恢复读到的也是热窗口）。
    done_text 截断只影响落盘副本：内存成员态与 transcript.md 档案保持全文。"""
    if not isinstance(t, dict):
        return
    for key in _PRUNE_LOG_KEYS:
        log = t.get(key)
        if isinstance(log, list) and len(log) > LOG_CAP:
            del log[:-LOG_CAP]
    l1 = t.get('l1_log')
    if isinstance(l1, list) and len(l1) > L1_CAP:
        del l1[:-L1_CAP]
    for m in (t.get('members') or {}).values():
        dt = m.get('done_text')
        if isinstance(dt, str) and len(dt) > DONE_PRUNE_LEN:
            m['done_text'] = dt[:DONE_PRUNE_LEN] + '…[全文见transcript档案]'


def _restore_teams():
    """模块（重）导入时回填：state.json → teams；有未完成组（TTL 内）自动开闸。
    任何异常吞掉——磁盘脏数据最坏=回到旧行为（内存从零），绝不炸插件加载。"""
    try:
        if not os.path.exists(STATE_FP):
            return 0
        with open(STATE_FP, 'r', encoding='utf-8') as f:
            data = json.load(f)
        # 【v6.2.1 撞号根治】回填插话序号计数器：重启/热重载后 inject 的 msg_id
        # 不再从 1 重新编号，防同 ID 不同消息撞号（实锤：inj-alpha-4/1 双条目
        # 导致 ack 永远命中旧条目、duties 永不消账）。缺字段时兜底扫描 inject_log。
        seq = data.get('inject_seq')
        if not isinstance(seq, int) or seq < 0:
            seq = 0
            for t in (data.get('teams') or {}).values():
                for e in (t.get('inject_log') or []):
                    try:
                        seq = max(seq, int(str(e.get('id', '')).rsplit('-', 1)[-1]))
                    except (ValueError, AttributeError):
                        continue
        _inject_seq[0] = max(_inject_seq[0], seq)
        ts = data.get('teams') or {}
        if not isinstance(ts, dict):
            return 0
        now = time.time()
        # 【v24 重启重绑基准 2026-11-29 用户问「重启后面板为啥没有了」】服务器重启后旧
        # chat_id 已不在 sessions 表（重启失联≠用户手动关窗）→ v20 死组过滤把全部旧窗组
        # 从面板隐藏（用户实测：分组"消失"）。恢复期按窗活性重置绑定：活窗保留原绑定；
        # 死链置空 → 组回「纯工具组」可见口径，成员唤醒/拉回场回绑新窗后自动重回窗组口径。
        # 运行期手动关窗仍由 list_groups v20 实时过滤（本清理只在恢复时执行一次）。
        # 批量单连接查 sessions；查询失败=一个不判死（宁可误留不可误清，对齐 _chat_alive）。
        _dead_cids = set()
        _all_cids = sorted({str((m or {}).get('chat_id') or '').strip()
                            for t in ts.values()
                            for m in (t.get('members') or {}).values()
                            if str((m or {}).get('chat_id') or '').strip()})
        if _all_cids:
            try:
                import sqlite3 as _s3r
                from config import DB_PATH as _dbp
                _conn = _s3r.connect(_dbp, timeout=3)
                try:
                    _dead_cids = {c for c in _all_cids
                                  if _conn.execute('SELECT 1 FROM sessions WHERE id = ?',
                                                   (c,)).fetchone() is None}
                finally:
                    _conn.close()
            except Exception:
                _dead_cids = set()  # 无法判定→全保留（fail-open）
        alive = {}
        for tid, t in ts.items():
            try:
                if not isinstance(t, dict) or not t.get('members'):
                    continue
                if now - float(t.get('created') or 0) > STATE_TEAM_TTL:
                    continue  # 僵尸组：不再恢复（防旧组无限期占闸）
                # 【v5.2】恢复即瘦身对齐：旧版无上限写盘的历史大组（如 3.2MB 时代
                # 落下的），回填内存前先裁到热窗口——恢复态与增量写盘口径一致，
                # 下一次 _save_teams 不会把旧账全量再写回去。
                if PRUNE_LOGS:
                    _prune_team_logs(t)
                # 【v24】死链窗绑定就地清空 → 组回「纯工具组」可见口径（v20 只滤绑过窗且全死的组）
                for _m in (t.get('members') or {}).values():
                    if str((_m or {}).get('chat_id') or '').strip() in _dead_cids:
                        _m['chat_id'] = ''
                alive[tid] = t
            except (TypeError, ValueError):
                continue
        with _lock:
            teams.update(alive)
        for t in alive.values():
            for m in (t.get('members') or {}).values():
                if not m.get('done_at'):
                    enable()   # 有活没干完 → 重导入后自动重开闸（缺陷C核心语义）
                    break
        return len(alive)
    except Exception:
        return 0


_restore_teams()


def _find_undone_team(team_id):
    """【wakeup 唤醒·用户令 2026-11-24】flag 关后查找「未完成」的组：
    组存在且至少一名成员没 done。找到返回组 dict，否则 None。
    用于允许成员把被误停的团队唤醒继续干活直到完成任务。"""
    with _lock:
        t = teams.get(str(team_id or '').strip())
        if not t:
            return None
        for m in (t.get('members') or {}).values():
            if not m.get('done_at'):
                return t
    return None


def wakeup(team_id, codename, peers=None, task=None, host=''):
    """【v4.7 团队唤醒 → v6.2 子对话互唤（用户令「子对话可以互相随时唤醒,不需要父亲」）】
    三档语义：
    ① 组档案还在（内存或磁盘 state.json）：与旧版一致——校验成员身份+有未 done 者→重开 flag。
    ② 组档案彻底丢失（父对话收尾 purge 连 state.json 都删了）：**自救重建**——调用者
       提供同伴代号清单(peers)+任务简述(task)，按原组 id 重建组档并把自己注册为成员，
       同伴记为待回绑成员；ear 重签。此后 say/hear/inject/review/done 全链路照常——
       hear 注入只认请求体 _collab_team/_collab_codename 标记，不依赖父对话不查 chat_id，
       所以重建即恢复互唤，父亲不在场也能继续协作。
    ③ 全员已 done 的完成组：仍拒绝（防滥用），错误信息给人话。
    【v5.1】wakeup 属组态写（加唤醒标记）→ 收尾 _save_teams。
    peers: ['alpha','charlie',...] 档案丢失时必带（不含自己）；task: 任务简述（丢失时建议带）。
    host（【阶段2接线·bravo 2026-12-04】）：自救重建场景原档案已丢失无从继承，host 须由
    调用方显式携带（''=前台默认；'ikernel'=i内核无头承载），否则重建组会丢失线路归属标记。
    """
    _safe_tid(team_id)  # 【v52#160】入口白名单校验
    team_id = str(team_id or '').strip()
    codename = str(codename or '').strip().lower()
    if not team_id or not codename:
        raise ValueError('team 和 codename 不能为空')
    if codename not in VALID_CODENAMES:
        raise ValueError('非法代号: %s（合法 %s）' % (codename, VALID_CODENAMES))
    with _lock:
        t = teams.get(team_id)
    if t is None:
        # 档案彻底丢了：内存没有 → 尝试磁盘恢复一次（_restore 已在导入时跑过，
        # 这里再查一次防「恢复时 TTL 已过但用户明确还要继续」的边缘情况——不强制恢复，
        # 直接走自救重建，因为 state.json 在 purge 时已被删，通常查不到）。
        peers = [str(p or '').strip().lower() for p in (peers or []) if str(p or '').strip()]
        peers = [p for p in peers if p in VALID_CODENAMES and p != codename]
        # 去重保序
        seen = set()
        peers = [p for p in peers if not (p in seen or seen.add(p))]
        if not peers:
            raise KeyError(
                '组不存在（从未派出或已清档）: %s —— 自救重建两条路：'
                '① collab 工具带 peers=[同伴代号清单] 和 task=任务简述重试'
                '（例：wakeup(team, "bravo", peers=["alpha"], task="优化协作流程")，'
                '需服务重启后新工具层生效）；② 不重启立即生效：POST '
                'http://127.0.0.1:8630/api/plugin/collab/dispatch，body 同上带 peers；'
                '否则只能请父对话重新派组' % team_id)
        enable()   # 自救=「开协作」的意图表达，自愈开闸（对齐 dispatch 先开闸再校验）
        create_team(team_id, task=str(task or '（由 %s 自救重建，原任务简述未携带）' % codename),
                    members=[{'codename': codename, 'chat_id': ''}] +
                            [{'codename': p, 'chat_id': ''} for p in peers],
                    parent_chat_id='',
                    host=str(host or '').strip().lower())
        with _lock:
            t = teams.get(team_id)
            if t is None:   # 理论不可达（create_team 已建），防御性兜底
                raise KeyError('自救重建失败: %s' % team_id)
            t['_wakeup_at'] = _now()
            t['_wakeup_by'] = codename
            t['_rebuilt'] = True
            t['_rebuilt_by'] = codename
        _save_teams()
        _archive(team_id, 'wakeup', codename,
                 '【自救重建】组档案丢失（父对话已清档），%s 带同伴 %s 重建组继续协作（脱离父对话）'
                 % (codename, '、'.join(peers)))
        return {'ok': True, 'team_id': team_id, 'wakeup_by': codename,
                'rebuilt': True, 'members': [codename] + peers,
                'host': str(host or '').strip().lower(),
                'undone_members': [codename] + peers, 'ear': 1,
                'tip': '组已按原 id 自救重建：同伴窗下次发消息时 hear 注入自动恢复；'
                       '同伴可用原 team/codename 直接 say/inject，无需父亲重派'}
    members = t.get('members') or {}
    if codename not in members:
        raise ValueError('你不是该组成员，无权唤醒: %s' % team_id)
    undone = [c for c, m in members.items() if not m.get('done_at')]
    if not undone:
        # 【复活模式 2026-11-24 用户令「下线可被同伴唤醒」】全员 done 组不再拒唤醒：
        # 视作组复活——重开闸门+清成员 done_at（成员可重新协作与收口），原 done_log/
        # review_log/档案全保留；后续互审仍由幽灵同伴豁免（done L1228 三条件）兜底防
        # 「死窗同伴」卡死交付；done 本身幂等（重复上报覆盖结论），旧结论不丢。
        enable()
        with _lock:
            for mv in (t.get('members') or {}).values():
                mv.pop('done_at', None)
                mv['status'] = 'working'
            # 【缺陷#11 修复 2026-12-02 bravo】复活=开启新一轮交付：组级代次+1、
            # 全员个人交付锚清空——此后每人的新 done 重新记锚，同伴跨轮投票不再被旧票吞
            t['_deliver_gen'] = int(t.get('_deliver_gen') or 0) + 1
            for mv in (t.get('members') or {}).values():
                mv['_gen_done_at'] = None
            t['_wakeup_at'] = _now()
        _save_teams()
        _archive(team_id, 'wakeup', codename,
                 '【组复活】全员 done 组被 %s 唤醒重开（历史结论全留档），继续协作' % codename)
        return {'ok': True, 'team_id': team_id, 'wakeup_by': codename,
                'rebuilt': False, 'revived': True,
                'undone_members': list(members.keys()), 'ear': 1,
                'tip': '组已复活重开：done_at 已清、闸门已开，成员可重新协作与收口；'
                       '历史 done/review 全留档可查'}
    # 组合法 → 重开 flag（wakeup 是合法成员的特权动作，锁外执行避免嵌套）
    enable()
    with _lock:
        t['_wakeup_at'] = _now()
        t['_wakeup_by'] = codename
    _save_teams()
    return {'ok': True, 'team_id': team_id, 'wakeup_by': codename,
            'rebuilt': False, 'undone_members': undone, 'ear': 1}


def create_team_tool(task='', size=3, team_id=None, codename=None, note='', host=''):
    """【v8.0 AI 自主建组正门·用户令「多个协作小组共同开工/后台无头智能体自己分组研究」2026-11-25】
    dispatch=前端父对话派组（用户可见开多窗）；本函数=AI/无头智能体从对话内直接建组：
    组档照建、闸门照开（enable）、创建者即首个成员，其余成员空槽等 join 入伙/协作窗报到回绑。
    无前端依赖——后台无头智能体、AGI 种子自主科研的正门。同 id+同成员幂等（重复 create 不重建）。
    size: 1~len(VALID_CODENAMES)（代号池扩容后上限 10，即"更大规模分组"的单组上限）
    host（【阶段2接线·bravo 2026-12-04】）：宿主线路标记，''=前台（默认）/'ikernel'=i内核
    无头承载——对话内建组即可落线路归属，无头智能体自建组与 dispatch 派组同权。"""
    task = str(task or '').strip()
    if not task:
        raise ValueError('create 需要 task=任务简述（建组要让全组知道干什么）')
    try:
        size = int(size)
    except (TypeError, ValueError):
        raise ValueError('size 必须是整数（1~%d）' % len(VALID_CODENAMES))
    if size < 1 or size > len(VALID_CODENAMES):
        raise ValueError('size 超界: %s（合法 1~%d）' % (size, len(VALID_CODENAMES)))
    codename = str(codename or 'alpha').strip().lower()
    if codename not in VALID_CODENAMES:
        raise ValueError('非法代号: %s（合法 %s）' % (codename, VALID_CODENAMES))
    with _lock:
        if team_id and str(team_id).strip() in teams:
            t0 = teams[str(team_id).strip()]
            if codename in (t0.get('members') or {}):
                snap0 = _team_snapshot(str(team_id).strip())
                return {'ok': True, 'existing': True, 'team_id': str(team_id).strip(),
                        'codename': codename, 'size': len(t0.get('members') or {}),
                        'members': sorted((t0.get('members') or {}).keys()),
                        'protocol_head': {'team': str(team_id).strip(), 'codename': codename,
                                          'ear_token': (t0.get('members') or {}).get(codename, {}).get('ear_token', '')},
                        'tip': '同 id 同代号已存在——幂等返回既有组，直接用该协议头继续协作'}
    team_id = str(team_id or '').strip() or ('collab_%d_%s' % (
        int(_now() * 1000),
        ''.join(random.choice('0123456789abcdef') for _ in range(4))))
    rest = [c for c in VALID_CODENAMES if c != codename][:max(0, size - 1)]
    create_team(team_id, task=task,
                members=[{'codename': codename, 'chat_id': ''}] +
                        [{'codename': c, 'chat_id': ''} for c in rest],
                parent_chat_id='',
                host=str(host or '').strip().lower())
    enable()   # 建组即开闸（对齐 dispatch/wakeup 自救的意图表达）
    with _lock:
        t = teams.get(team_id)
    tok = issue_ear_token(team_id, codename)   # 【v8.0.1】创建者耳令牌——AI 建组后立即可用 say/ack（V2b 实测缺令牌补）
    _save_teams()
    _archive(team_id, 'create', codename,
             '【AI 自主建组】%s 创建组（规模 %d 人），任务：%s%s'
             % (codename, size, task[:200], ('；留言：%s' % note[:100]) if str(note or '').strip() else ''))
    return {'ok': True, 'created': True, 'team_id': team_id, 'codename': codename,
            'size': size, 'members': [codename] + rest,
            'protocol_head': {'team': team_id, 'codename': codename, 'ear_token': tok},
            'tip': '建组成功：把 team/codename/耳令牌写进后续协作调用；同伴用 collab(action=join, '
                   'team=组id, codename=代号) 入伙；互审/done 纪律与派出组完全一致'}


# ---------------------------------------------------------------------------
# 组注册（D1 派出即成组 / D8 半组存活）
# ---------------------------------------------------------------------------

def create_team(team_id, task='', members=None, parent_chat_id='', project_id='', hub='', host=''):
    """注册一组。members: [{'codename','chat_id'}]，codename 必须在 alpha~delta。
    已存在同 id 组：幂等合并成员（供重试场景），不重置日志。
    parent_chat_id：父对话窗 id（v4.1 父子收口；仅存指针，协议头/报话语义不动）。
    project_id（v43 中控输入台 2026-12-01 alpha）：项目归属——协作流面板按项目筛选组；
    hub（v43 传话筒 2026-12-01 alpha）：传话筒成员代号（大模型总台：不干活、分配+播报），
    空串=未指定（老组零影响）。
    host（【i内核后台化·阶段2首砖】bravo 2026-12-04）：组成员宿主线路标记——
    ''=前台对话窗（默认，现状不变）；'ikernel'=i内核无头承载（成员无 chat_id，
    由 server 端无头窗引擎跑 agent loop，见路线图阶段 2）。
    仅记标记不改行为：耳流/审票/collect/协议头全同源复用，无头成员与前台成员
    在账本层完全同权——解耦「组模型必须有前台窗」的第一步（账本同源红线不动摇）。"""
    _safe_tid(team_id)  # 【v52#160】入口白名单校验
    _require_on()
    _safe_tid(team_id)  # 【v52#160】入口白名单校验
    team_id = str(team_id or '').strip()
    if not team_id:
        raise ValueError('team_id 不能为空')
    members = members or []
    with _lock:
        t = teams.get(team_id)
        if t is None:
            t = {'created': _now(), 'task': str(task or ''),
                 'parent_chat_id': str(parent_chat_id or ''),
                 'project_id': str(project_id or ''),
                 'hub': str(hub or '').strip().lower(),
                 'host': str(host or '').strip().lower(),
                 'user_log': [],
                 'members': {}, 'say_log': [], 'l1_log': [], 'inj_log': [],
                 'done_log': []}
            teams[team_id] = t
        elif parent_chat_id and not t.get('parent_chat_id'):
            t['parent_chat_id'] = str(parent_chat_id)
        if project_id and not t.get('project_id'):
            t['project_id'] = str(project_id)
        if host and not t.get('host'):   # host 幂等回填（扩员并入场景不覆盖既有标记）
            t['host'] = str(host).strip().lower()
        for m in members:
            cn = str(m.get('codename') or '').strip().lower()
            if cn not in VALID_CODENAMES:
                raise ValueError('非法代号: %s（合法 %s）' % (cn, VALID_CODENAMES))
            t['members'].setdefault(cn, {
                'chat_id': str(m.get('chat_id') or ''),
                'ear': 1,          # 默认 L1（一期默认挡）
                'ear_token': None,
                'joined': _now(),
                'left': None,
                'status': 'working',   # v4.1：完成上报（done/collect）用
                'done_at': None,
                'done_text': None,
            })
        _save_teams()   # 【v5.1】建组落盘（热重载后组不丢的核心）
        return _team_snapshot(team_id)


def team_snapshot(team_id):
    with _lock:
        return _team_snapshot(team_id)


def _last_active_of(t, codename):
    """【v39 上限提升②·用户令「全部做一下」】成员最近活跃时刻（多源聚合，纯只读）。
    口径：l1_log 心跳提要 ∪ say_log 播报 ∪ inject_log 插话(from) ∪ note_log 便签(by)
    取最大 ts——灰盒/刚入组等无心跳场景也能从真实动作日志兜底，None=组内零动作。
    锁审计：调用方 _team_snapshot/peek 均持 _lock 内调用（RLock 可重入安全），锁内无 IO。"""
    last = 0.0
    for e in (t.get('l1_log') or []):
        if e.get('codename') == codename:
            v = e.get('ts')
            if isinstance(v, (int, float)) and v > last:
                last = v
    for e in (t.get('say_log') or []):
        if e.get('codename') == codename:
            v = e.get('ts')
            if isinstance(v, (int, float)) and v > last:
                last = v
    for e in (t.get('inject_log') or []):
        if e.get('from') == codename:
            v = e.get('ts')
            if isinstance(v, (int, float)) and v > last:
                last = v
    for e in (t.get('note_log') or []):
        if e.get('by') == codename:
            v = e.get('ts')
            if isinstance(v, (int, float)) and v > last:
                last = v
    if last <= 0:
        return {'ts_str': None, 'idle_sec': None}
    return {'ts_str': _ts_str(last), 'idle_sec': round(max(_now() - last, 0), 1)}


def _team_snapshot(team_id):
    t = teams.get(team_id)
    if not t:
        return None
    return {
        'team_id': team_id, 'task': t['task'], 'created': _ts_str(t['created']),
        'parent_chat_id': t.get('parent_chat_id', ''),
        'host': str(t.get('host') or ''),   # 【阶段2首砖】宿主线路标记透出（bravo 2026-12-04）
        'project_id': str(t.get('project_id') or ''),
        'hub': str(t.get('hub') or ''),
        'members': {cn: dict(v) for cn, v in t['members'].items()},
        'say_count': len(t['say_log']), 'l1_count': len(t['l1_log']),
        'inj_count': len(t['inj_log']),
        # 【v38 口径统一 2026-12-02】done_count 改按成员 done_at 计数——与 done 返回体
        # （成员口径）/collect 全对齐；done_log 是审计流水（历史重复上报会追加），
        # len(done_log) 曾致 status/列表账本虚高、误导同伴复岗核验（实况：done_count 显示 1~3 漂移）
        'done_count': sum(1 for v in t['members'].values() if v.get('done_at')),
        # 【v4.8 笔·便签实况】note() tip 承诺「status 可见」——status 兑现：
        # 计数+末 3 条预览（全景轻带出，详情走 peek）
        'note_count': len(t.get('note_log') or []),
        'note_tail': [{'by': e.get('by'), 'to': e.get('to'), 'text': str(e.get('text') or '')[:120]}
                      for e in (t.get('note_log') or [])[-3:]],
        # 【互审实况】谁审了谁、结论如何（status 可视化：父对话也能看谁卡在未审）
        'review_log': {rv: dict(tg) for rv, tg in (t.get('review_log') or {}).items()},
        # 【报话ACK·唤醒哨兵数据源】发给我的未回应定向插话（前端 tick 轮询此字段强制唤醒）
        'injects': [{'id': e['id'], 'from': e['from'], 'to': e['to'],
                     'ts_str': e['ts_str'], 'text': e['text'],
                     'answered': bool(e.get('answered'))}
                    for e in t.get('inject_log', [])],
        # 【v39 上限提升②·用户令「全部做一下」】每成员活跃度+待回执计数透出：
        # 发送方 status 一眼看「谁多久没动静、谁的播报还欠回执」，开口前先知实况。
        'last_active': {cn: _last_active_of(t, cn) for cn in t['members']},
        # 【F1 视角标注 v42 2026-12-03 delta·协作摩擦台账 F1 修复】ack_pending=发送方视角：
        # 该成员【发出】的播报还没收齐别人回执的条数，不是「该成员欠别人的债」；
        # 与 duties 的 ack_overdue（接收方视角：发给我的、我超时未回）同名不同义，勿互推——
        # 曾因同名无标注致恢复期 status/duties 双口径互撞、误判账本损坏（delta 台账 F1 实锤）。
        'ack_pending': {cn: sum(1 for e in t['say_log']
                                if e.get('codename') == cn and e.get('need_ack', True)
                                and sum(1 for c in (e.get('to') or [])
                                        if c not in (e.get('acked_by') or {})) > 0)
                        for cn in t['members']},
        'ack_pending_view': 'sender',   # 【F1 v42】视角自描述：sender=我在等别人回执
        # 【F1 v42】口径说明：恢复先查账时 status+duties 并查不再互撞误判
        'ack_tip': 'ack_pending=各成员发出的播报尚未收齐回执数(发送方视角,我在等别人)；你欠别人的回执看 duties 的 ack_overdue(接收方视角)',
    }


# ---------------------------------------------------------------------------
# v7.1 待命不脱网（用户令 2026-11-24「做完了也不能停止」「否则就真的停止很麻烦」）：
# done ≠ 断线，done = 待命。standby_report 登记「本窗还活着、活干完了」，
# 同伴 say/synth_l1 照常 hear（组活着心跳就在），组内义务自动判定；
# get_duties 给前端终局门禁做「义务未清不终局」的判定数据源（纯只读）。
# 老流程零影响：不调 standby 的窗行为与旧版完全一致（status 原样 done）。
# ---------------------------------------------------------------------------

def standby_report(team_id, codename):
    """成员收口后登记待命（幂等）：status 置 'standby' 但保留 done_at/done_text
    （互审门禁、collect、list_groups 的 done 判定语义全部不变——本函数只加标记）。
    返回 {ok, standby, duties}——duties 非空说明组内还有该成员该处理的义务。"""
    _require_on()
    codename = str(codename or '').strip().lower()
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        if m['left'] is not None:
            raise PermissionError('成员已退场（D8）：退者不能登记待命（可 collab(action=join) 重入）')
        changed = m.get('status') != 'standby'
        if changed:
            m['status'] = 'standby'   # 不动 done_at——done 判定语义不变
        # 【编制自治·减人引导 v43 2026-12-05 用户令「完成加人和减人的闭环」】
        # 全组已无在岗同伴（其余成员全 done/standby/left）时，在 tip 里引导发起减员：
        # 先总结保存（note 留痕+项目记录），再 leave 交接退场关窗——缩员不靠人盯。
        _others_busy = [cn for cn, v in (t.get('members') or {}).items()
                        if cn != codename and not v.get('left')
                        and not (v.get('done_at') or v.get('status') == 'standby')]
        _shrink_tip = ('全组已无在岗同伴：可启动编制自治减员——先 note 总结留痕保存'
                       '（重要结论写入项目记录），再 collab(action=leave, handoff=交接一句话) '
                       '退场关窗，完成减人闭环') if not _others_busy else ''
    if changed:
        _save_teams()
    try:
        duties = get_duties(team_id, codename)
    except Exception:
        duties = []
    _tip = '已登记待命（done 保留、通道保持）：同伴动向照常 hear；' \
           '同伴给你 inject 会自动拉你回场（monitor 唤醒链路）'
    if _shrink_tip:
        _tip += '。' + _shrink_tip
    return {'ok': True, 'team_id': team_id, 'standby': True, 'duties': duties,
            'tip': _tip}


def touch_heartbeat(team_id, codename, via='standby'):
    """standby 心跳落盘【charlie 2026-11-29 课题B·standby 服务端常驻】。
    standby 窗前端哨每 15s GET duties（_duties_http 打点进来）=「窗活着」信号；
    此前纯只读无痕，watchdog standby 救援判活缺信号源。
    设计：只对 standby 成员打点（working 成员每轮请求已有 synth_l1 合成心跳，
    不重复）；60s 同员节流；纯内存零 IO（不 _save_teams——l1_log 内存态与
    synth_l1 同口径，watchdog 读的正是内存快照；断电丢失无害，重启后前端哨
    自动重新打点）。锁审计：短持 _lock、锁内无 IO、无嵌套锁（对齐 standby_report）。"""
    try:
        codename = str(codename or '').strip().lower()
        if not team_id or not codename:
            return
        now = _now()
        with _lock:
            t = teams.get(team_id)
            if not t:
                return
            m = t['members'].get(codename)
            if not m or not m.get('standby'):
                return
            lg = t.setdefault('l1_log', [])
            last_mine = 0.0
            for e in lg[-30:]:
                if e.get('codename') == codename:
                    v = e.get('ts')
                    if isinstance(v, (int, float)) and v > last_mine:
                        last_mine = v
            if last_mine > 0 and now - last_mine < 60:
                return   # 60s 节流：同成员 1 分钟内已有心跳
            lg.append({'ts': now, 'codename': codename, 'via': via})
            if len(lg) > 400:
                del lg[:-200]
    except Exception:
        pass


def member_status(team_id, codename):
    """【v22 三态】读单成员实时状态：working/standby/stopped（含窗组窗亡=stopped 判定）。"""
    _require_on()
    codename = str(codename or '').strip().lower()
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        st = 'stopped'
        if m.get('left'):
            st = 'stopped'          # 退场=停止（唯一终态：用户明确退出）
        elif m.get('status') == 'standby' or m.get('done_at'):
            st = 'standby'          # 已收口且未退=待机（通道保持）
        else:
            st = 'working'
        # 窗组窗亡 → 该成员的承载窗已关：前端哨会自动重建拉活，这里如实报 stopped 供面板展示
        win_dead = False
        cid = str(m.get('chat_id') or '').strip()
        if cid:
            try:
                win_dead = not _chat_alive(cid)
            except Exception:
                win_dead = False
        return {'ok': True, 'team_id': team_id, 'codename': codename,
                'state': ('stopped' if win_dead and st != 'stopped' else st),
                'done': bool(m.get('done_at')), 'left': bool(m.get('left')),
                                 # 【v22 三态 2026-11-28 用户令】running/standby 透出：
                                 # running=没done没退没待机（干活）；standby=收口值守；stopped 由 left/win_dead 推出
                                 'running': (not m.get('done_at')) and (not m.get('left'))
                                            and m.get('status') != 'standby',
                                 'standby': m.get('status') == 'standby',
                'chat_id': cid, 'win_dead': win_dead}


def _target_state_note(team_id, codename):
    """【v38 三闸门改进·2026-12-02 用户令「去改进一下」】读目标成员当前状态的一句人话提示（纯只读）。
    动机：实测 alpha 连发 4 条催票全部挂起后才发现目标早已 standby 离场——发送方对
    「对方在忙/已值守/已退场」不可见，只能盲发盲催。say/inject 定向时附上此提示，
    发送方发出即知目标实况。短持 RLock、锁内无 IO；异常吞掉返回 None 不影响消息本体。"""
    try:
        with _lock:
            t = teams.get(team_id)
            if not t:
                return None
            m = t['members'].get(str(codename or '').strip().lower())
            if not m:
                return None
            if m.get('left'):
                return '%s 已退场：消息会挂起，其窗复活后 hear 自动送达（真急事可 wakeup 拉人上线）' % codename
            if m.get('status') == 'standby' or m.get('done_at'):
                return '%s 已收口待命（standby 值守中）：say 会挂起至其下次活动；真事务用 inject 强唤，例行通知勿扰' % codename
            return '%s 在场干活中：消息秒达其下一轮' % codename
    except Exception:
        return None


def member_stop(team_id, codename):
    """【v22 三态】用户手动停止协作师（唯一进 stopped 的合法入口）：
    登记退场（语义等同 D8 leave，left 时间戳落地），停止其值守与唤醒；
    组档案/transcript 全保留；join 可重新入组复活。
    非用户明确操作，任何链路不得把成员打成停止。"""
    _require_on()
    codename = str(codename or '').strip().lower()
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        changed = m.get('left') is None
        if changed:
            m['left'] = _now()
            try:
                _archive(team_id, 'stop', {'from': codename, 'text': '成员被用户手动停止（v22 三态）'})
            except Exception:
                pass
    if changed:
        _save_teams()
    return {'ok': True, 'team_id': team_id, 'codename': codename, 'stopped': True,
            'tip': '已停止该协作师（退场登记，档案保留；join 可重新入组）'}


def get_duties(team_id, codename):
    """计算 codename 在组内的未清义务清单（前端终局门禁数据源，纯只读）：
    ① 未回应的定向插话（须 ack）——硬义务，不清不许终局；
    ② standby_watch：我已 done 但同伴还没收口且我尚未登记待命 → 提示先登记待命
      （登记后此义务消失，不再拦终局——待命=履行「保持在场」义务的方式）。
    同伴全退场/全 done/组不存在 → 空清单，可安静终局。"""
    _require_on()
    codename = str(codename or '').strip().lower()
    with _lock:
        t = teams.get(team_id)
        if not t:
            return []
        duties = []
        for e in (t.get('inject_log') or []):
            if e.get('to') == codename and not e.get('answered'):
                duties.append({'kind': 'inject_ack', 'ref': e.get('id'),
                               'from': e.get('from'),
                               'text': str(e.get('text') or '')[:200]})
        # 【v39 上限提升③·用户令「全部做一下」】需回执超时提醒：发给我（need_ack=True、
        # 我在收件人里）超 ACK_OVERDUE_SEC 秒仍未回执的播报 → 出 ack_overdue 义务，
        # 催收有据：发送方不必盲催，被催方 duties 里直接看到该补哪条（ref_seq 精确 ack）。
        # 【F1 视角标注 v42 2026-12-03 delta·台账 F1】ack_overdue=接收方视角（发给我的、我欠的），
        # 与 status/peek 的 ack_pending（发送方视角：我发出的欠收）同名不同义，view 字段自描述。
        now = _now()
        # 【F2 退场豁免 v41 2026-12-03 foxtrot·delta 台账 F2 修复】收件人退场/收口时刻
        # 之前的旧欠回执不再出义务：left/done 后新消息不再注入（D8 半组存活口径），
        # 旧债永远无法回，挂在 duties 只会驱动在场成员对已离场者无限 inject 空转。
        # 口径对齐 _review_req_closed 的「仍在钩上」判据（同文件两处口径统一）。
        # done 后 standby 在线期间收到的新播报（ts>done_at）照常出义务，在线语义不变。
        ms = t.get('members') or {}
        _me_state = ms.get(codename) or {}
        _me_left_ts = _me_state.get('left')
        _me_done_ts = _me_state.get('done_at')
        for e in (t.get('say_log') or []):
            if (not e.get('need_ack', True)
                    or codename == e.get('codename')
                    or codename not in (e.get('to') or [])
                    or codename in (e.get('acked_by') or {})):
                continue
            if _me_left_ts is not None:
                continue
            if _me_done_ts is not None and e['ts'] <= float(_me_done_ts):
                continue
            _overdue = now - e['ts'] - ACK_OVERDUE_SEC
            if _overdue > 0:
                duties.append({'kind': 'ack_overdue', 'ref_seq': e['ts'],
                               'view': 'receiver',   # 【F1 v42】接收方视角：这是我欠别人的
                               'from': e['codename'],
                               'overdue_sec': round(_overdue, 1),
                               'text': str(e.get('text') or '')[:200],
                               'note': '该【需回执】播报已超时 %d 秒未回执：collab(action=ack, '
                                       'ref_seq=%s) 补上（若事务已闭环也请一句话说明）'
                                       % (round(_overdue), e['ts'])})
        me = ms.get(codename) or {}
        others_alive = [c for c, v in ms.items()
                        if c != codename and not v.get('left') and not v.get('done_at')]
        if others_alive and me.get('done_at') and me.get('status') != 'standby':
            duties.append({'kind': 'standby_watch', 'peers': others_alive,
                           'note': '同伴 %s 还没收口：collab(action=standby) 登记待命'
                                   '（通道保持可被唤醒），然后再次 task_complete 终局'
                                   % '、'.join(others_alive)})
        return duties


def _review_req_closed(t, e, ms):
    """【v16 2026-11-28 alpha】判定一条审核请求 say 是否已闭环（list_groups 徽标聚合用，纯只读）：
    闭环 = 全部「仍在钩上」的收件人（未 left 且未 done_at，口径同 duties L559 others_alive）
    都在请求发出后（ts≥say.ts，含相等）给了 pass。
    - fail / 未审 / 旧 pass（ts<say.ts，审的是更早的请求）均不算闭环；
    - 收件人全部退场/收口视为闭环（无人能再审，靠 done 门禁的幽灵同伴豁免兜底，
      徽标不该扣在永远等不到的 pass 上）；
    - to 为空 = 广播审核请求，收件人按「除发送者外全员」取。
    与 done 门禁的口径差异：done 门禁含幽灵豁免（done 同伴 pass 也算数），
    这里 done/left 同伴不再扣着徽标不放——徽标只反映「还能被推动的待办」。"""
    rl = t.get('review_log') or {}
    sender = e.get('codename')
    reqs = e.get('to') or [cn for cn in (ms or {}) if cn != sender]
    on_duty = [r for r in reqs
               if not ((ms.get(r) or {}).get('left'))
               and not ((ms.get(r) or {}).get('done_at'))]
    if not on_duty:
        return True
    for r in on_duty:
        v = ((rl.get(r) or {}).get(sender) or {})
        if v.get('verdict') != 'pass' or float(v.get('ts') or 0) < float(e.get('ts') or 0):
            return False
    return True


# ---------------------------------------------------------------------------
# v7.0 动态入组（用户令 2026-11-24「随时可以加新的协作师」+「沟通无处不在」）：
# join=新成员随时加入活组；groups=列出可加入的活组（AGI 种子自主发现协作现场）
# ---------------------------------------------------------------------------

# 【v44 项目路径 hover 2026-12-01 bravo·用户令「鼠标搭在组上面要提供这个组的项目路径否则根本不知道是哪个项目」】
# project_id → 项目根目录（private/db/zf3d_projects.db projects.folder_path），组 tab hover 展示用。
# 进程级缓存 60s TTL（DB 只读轻查）；查不到/异常 → 空串降级（前端无路径就不追加显示，=旧版行为）。
# 纯旁挂纪律：标准库 only（sqlite3/os/time），不 import server 核心。
_proj_dir_cache = {'ts': 0.0, 'map': {}}


# 【fix3#295】插件访问 private/ 的守卫（fail-closed）：realpath 解链接 + private 根前缀绑定，
# 拒绝穿越/越界路径。旁挂模块内 private 直连统一走此通道（2026-12-04 charlie）。
def _private_guard(path):
    p = os.path.realpath(os.path.join(_ZF_ROOT, str(path)))
    root = os.path.realpath(_ZF_ROOT)
    priv = os.path.join(root, 'private')
    if p != priv and not p.startswith(priv + os.sep):
        raise PermissionError('path escapes private/: %s' % path)
    return p


def _project_dir(pid):
    """project_id → 项目 folder_path（带 60s 进程级缓存；失败沿用旧缓存，绝不抛出）。"""
    pid = str(pid or '').strip()
    if not pid:
        return ''
    now = time.time()
    if now - _proj_dir_cache['ts'] > 60.0:
        m = {}
        try:
            import sqlite3
            dbp = _private_guard(os.path.join('private', 'db', 'zf3d_projects.db'))
            if os.path.isfile(dbp):
                conn = sqlite3.connect(dbp, timeout=2.0)
                # 【v52 #295 收尾 2026-12-04】query_only=连接级只读（Windows 下 file: URI
                # 需对中文/空格路径百分号编码，pragma 方案零编码风险）；busy_timeout 防碰锁
                conn.execute('PRAGMA query_only = ON')
                try:
                    for r in conn.execute('SELECT id, folder_path FROM projects'):
                        m[str(r[0] or '')] = str(r[1] or '')
                finally:
                    conn.close()
        except Exception:
            m = dict(_proj_dir_cache['map'])  # 查询失败沿用旧缓存（宁可旧不崩）
        _proj_dir_cache['ts'] = now
        _proj_dir_cache['map'] = m
    return _proj_dir_cache['map'].get(pid, '')


def list_groups():
    """列出全部活组（未全员 done、未 TTL 过期、窗组未全关窗），供想要入组的 AGI 种子发现协作现场。
    返回 [{team_id, task, members:{cn:{status,joined,left}}, done_count, say_count}]"""
    _require_on()
    now = _now()
    out = []
    with _lock:
        for tid, t in teams.items():
            ms = t.get('members') or {}
            if not ms:
                continue
            if now - float(t.get('created') or 0) > STATE_TEAM_TTL:
                continue
            # 【v26 豁免·charlie 2026-11-29 用户报「组收口后窗还开着面板却消失」】
            # 全员 done 完成组若仍有任一活窗（sessions 表存在），不隐藏——
            # 窗开着=用户视角组还在；全部窗关了才隐藏（回到 v20 前语义，防加入死组目标不受影响：
            # 全关窗的新成员反正也看不见这些组）。纯工具组（无窗绑定）照旧全 done 即隐藏。
            if all((m.get('done_at') or m.get('left')) for m in ms.values()):
                _done_cids = sorted({str((m or {}).get('chat_id') or '').strip()
                                     for m in ms.values()} - {''})
                if _done_cids and any(_chat_alive(cid) for cid in _done_cids):
                    pass  # 有活窗撑着：完成组保持可见（可点开回看全部往来与收口账）
                else:
                    continue  # 全员 done 且无活窗：完成组不列（防加入死组）
            # 【v20 死组过滤·bravo 2026-11-28 用户令「之前对话框已全部关闭的组就不要显示」】
            # 窗组判定：凡有成员绑过 chat_id 的组=窗组；其全部已绑窗均已删
            # （关窗=DELETE FROM sessions）→ 画布上已无任何对话框承载该组，面板继续显示
            # 只会误导。纯工具组（从未绑窗：单测/工具侧临时组）不受此滤，保持原行为。
            # 判活复用 _chat_alive（sessions 主键轻查，锁审计：不取 cc._lock、无重入风险，
            # 同 join_team L674 锁内轻查先例；查询失败=无法判定→any() 已短路放行不滤，
            # 与死信根治「宁可误投不可误杀」同口径）。组档案不受影响：仍存 state.json，
            # standby/唤醒/重绑链路照旧；成员被拉回场回绑新窗后组自动重回列表。
            _cids = sorted({str((m or {}).get('chat_id') or '').strip()
                            for m in ms.values()} - {''})
            if _cids and not any(_chat_alive(cid) for cid in _cids):
                continue  # 窗组且全员窗已关 → groups/面板不再列出（档案保留可 wakeup 复活）
                # 【v24】重启场景已在 _restore_teams 恢复期清死链绑定，此处只剩运行期手动关窗会命中
            out.append({
                'team_id': tid,
                'task': str(t.get('task') or '')[:200],
                # 【v43 中控输入台 2026-12-01 alpha】项目归属+项目经理透出：
                # 前端输入台「项目→组」两级下拉数据源（选项目自动定位组，用户令）
                'project_id': str(t.get('project_id') or ''),
                'hub': str(t.get('hub') or ''),
                # 【v44 项目路径 hover·用户令】project_id → 项目根目录（60s 缓存轻查）；
                # 查不到 → 空串，前端不追加显示（降级=旧版行为）
                'project_dir': _project_dir(str(t.get('project_id') or '')),
                'members': {cn: {'status': m.get('status'),
                                 'left': bool(m.get('left')),
                                 # 【v7.5 常驻值守】暴露 chat_id/done：前端全局协作哨比对
                                 # 「名册绑定的窗是否还在画布上」，窗丢了自动重建拉活
                                 'chat_id': str(m.get('chat_id') or ''),
                                 'done': bool(m.get('done_at')),
                                 # 【v22 三态 2026-11-28 用户令】running/standby 透出
                                 # （对话流成员条 zf-standby/zf-stopped 样式数据源；
                                 #   stopped 由 left 或前端窗亡判定推出，不在此冗余）
                                 'running': (not m.get('done_at')) and (not m.get('left'))
                                            and m.get('status') != 'standby',
                                 'standby': m.get('status') == 'standby'}
                            for cn, m in ms.items()},
                # 【v38 口径统一】按成员 done_at 计数（done_log=审计流水，重复上报曾致虚高）
                'done_count': sum(1 for _m in ms.values() if _m.get('done_at')),
                'say_count': len(t.get('say_log') or []),
                # 【v13 活跃徽标 2026-11-28 charlie】组 tab 徽标数据源：
                # latest_act=最近往来时间戳（say/inject/note/l1 取 max，前端判断该组是否活跃）
                # inj_open=未回应定向插话数（新消息红点）；working=干活人数（进行中徽标）
                'latest_act': max([float((e or {}).get('ts', 0)) for e in
                                   (t.get('say_log') or []) + (t.get('inject_log') or [])
                                   + (t.get('note_log') or []) + (t.get('l1_log') or [])] or [0.0]),
                'inj_open': sum(1 for e in (t.get('inject_log') or []) if not e.get('answered')),
                'working': sum(1 for m in ms.values()
                               if not m.get('left') and not m.get('done_at')
                               and m.get('status') != 'standby'),
                # 【v13.1 补 pending_review 2026-11-28 bravo】前端组 tab 徽标消费此字段
                # （collab.js L1427：working + inj_open + pending_review 合计数字），
                # 服务端此前未供数 → (gg.pending_review||0) 恒 0、待审数失真。
                # 【v13.2 修正口径 bravo】：say(type=review) 发出后同伴 collab(review) 放行
                # 只写 review_log、从不清 say.answered（answered 仅 ack_say 置位）→
                # 旧口径「type=review 且未 answered」在互审完成后永不消零、徽标虚高
                # （实测：alpha 已被 bravo/charlie pass，pr 仍 3→4）。
                # 【语义（v13.2 二修）】审核请求 say：被审人=发送者、审阅者=say.to 收件人
                # （L1139 实锤 to 是收件人列表；review_log 形状 {审阅者:{被审人:{verdict,ts}}}）。
                # 闭环判定细节见 _review_req_closed（v16）。历史教训保留：首版（v13.2）
                # 误把「有人 pass 了收件人」当闭环（charlie→alpha 补审反而豁免了 charlie
                # 自己的待审请求），实测 pr=3≠手算 1 揪出。
                # 【v16 口径修正 2026-11-28 alpha】两处收紧/豁免（均实测驱动）：
                # ① 闭环=全部在场收件人 pass（对齐 done 门禁方向）——v13.2「任一 pass」
                #    偏松：3人组 2 收件人只来 1 个 pass 徽标即消零，漏审被掩盖；
                # ② 孤儿待审清零：全组无人 working（全员 standby/done/left）时不再计数
                #    ——实测 d998/ff2a 各挂 1 个死待审 1h+（如 bravo 收口后 charlie 的
                #    审核请求永远等不到 pass），徽标挂着没人清的红点。
                'pending_review': (
                    0 if not any(m.get('status') == 'working' for m in ms.values()) else
                    sum(
                        1 for e in (t.get('say_log') or [])
                        if e.get('type') == 'review' and not e.get('answered')
                        and not _review_req_closed(t, e, ms)
                    )
                ),
            })
    return out


def _chat_alive(chat_id):
    """窗存活轻校验【charlie 2026-11-28 死信根治①】：sessions 表查得到=活窗。
    口径对齐 employee_scheduler._ensure_box（直接连主库查 sessions）。
    查询失败（config 不可达/表不存在/DB 异常）=无法判定 → 放行返回 True：
    宁可误投不可误杀（降级不劣化，保持修复前行为）。单测环境无 server/config 时自动走放行分支。"""
    try:
        import sqlite3 as _s3
        from config import DB_PATH
        # timeout=3：本函数可能在 join_team 持 cc._lock 期间被调（锁内轻查，锁审计见 join_team L659 注），
        # 上限 3s 防止 DB 写拥塞时长时间吊住全组协作调用；WAL 读不阻塞，正常为微秒级
        conn = _s3.connect(DB_PATH, timeout=3)
        try:
            return conn.execute('SELECT 1 FROM sessions WHERE id = ?',
                                (str(chat_id or '').strip(),)).fetchone() is not None
        finally:
            conn.close()
    except Exception:
        return True


LINGMAN_SOFT_CAP = 5  # 【v40 L4·bravo 2026-12-02 用户勾选⑦】组规模软上限：林格曼效应护栏
# （MARBLE 实证：盲目扩员协作效率下降；软上限只提示不硬拒——动态扩员是用户令授权能力）
# 【v40 ⑧冗余 action 收编说明·bravo 2026-12-02】duties/unpin/ack_ear 三 action 与
# status/note(pin)/ack 功能同源重叠（过度开发评估实锤），实质逻辑已单点内聚于通道层
# 对应家族（get_duties/note+unpin/ack_ear+ack_ear_token），对外协议名全保留兼容老对话；
# 新调用方优先用 status/note(pin=false)/ack；开发约束：不再新增同义 action（防膨胀）。


def join_team(team_id, codename, note='', rejoin_token='', new_chat_id=''):
    """新成员随时加入活组（setdefault 幂等：已在组=刷新不重复建）。
    流程：校验组活着 → 加入成员（默认 ear=1）→ 签发耳令牌 →
    全组广播一条「无需回执」的系统 say（新成员入组通告，他人 hear 自动看到）。
    返回 {ok, token, team_id, codename, members, tip}"""
    _safe_tid(team_id)  # 【v52#160】入口白名单校验
    _require_on()
    _safe_tid(team_id)  # 【v52#160】入口白名单校验
    codename = str(codename or '').strip().lower()
    if codename not in VALID_CODENAMES:
        raise ValueError('非法代号: %s（合法 %s）' % (codename, VALID_CODENAMES))
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s（可先 collab(action=groups) 查活组列表）' % team_id)
        if now_ttl_expired := (_now() - float(t.get('created') or 0) > STATE_TEAM_TTL):
            raise PermissionError('该组已过期（TTL %d 天），不可加入' % (STATE_TEAM_TTL // 86400))
        _reused_token = None  # 恢复分支复用旧令牌；None=需新签
        if codename not in t['members']:
            t['members'][codename] = {
                'chat_id': '',
                'ear': 1,
                'ear_token': None,
                'joined': _now(),
                'left': None,
                'status': 'working',
                'done_at': None,
                'done_text': None,
            }
        elif t['members'][codename].get('left') is not None:
            # 退场成员重新入组：复活（清 left，对齐 wakeup 复活语义）
            t['members'][codename]['left'] = None
        else:
            # 【重名防串号 v7.4·alpha 2026-11-25】同代号成员已在组且未退场：
            # 这是一次「顶替重入」尝试——可能是重启后同窗恢复，也可能是两个不同窗冒占同一代号。
            # 静默重签令牌会作废旧窗令牌（旧窗 ack 即报「token 不匹配疑似串号」），双窗共用代号时
            # 更会互相顶替身份——正是用户观察的「重启后重名引发错误」。改为显式校验：
            _old = t['members'][codename]
            _tok_in = str(rejoin_token or '').strip()
            _tok_old = str(_old.get('ear_token') or '')
            # 【v13 动态扩员】spawn 刚建的槽（spawned 标记+尚无窗回绑）：免 token 认领放行——
            # spawn 已把协议头+令牌注入新窗首条消息，认领窗即被派生窗；认领即回绑 chat_id，
            # 认领后清 spawned 标记（此后恢复原防串号语义，冒名窗仍被拦）。
            if _old.get('spawned') and not str(_old.get('chat_id') or '').strip():
                _reused_token = _tok_old  # 复用 spawn 签发的令牌（协议头里就是它，重签反而作废）
                if str(new_chat_id or '').strip():
                    _old['chat_id'] = str(new_chat_id).strip()
                _old.pop('spawned', None)
            elif _tok_in and _tok_old and _tok_in == _tok_old:
                _reused_token = _tok_old  # 同窗重启恢复：复用旧令牌（重签会作废协议头里的旧 token，正是串号根源）
                # 【charlie 2026-11-28 死信根治①】恢复时旧窗若已被删（sessions 查不到）→ 解绑置空：
                # 组档案不再指向死窗，watchdog 不再向无人消费的死窗投救援消息
                # （本轮实测实锤：cb10/cb9 窗已删但档案仍指之，救援消息全部积压成死信）；
                # 置空后窗侧开窗经 bind 重绑新窗，watchdog 投递前经 _chat_alive 校验不再积压。
                # 【alpha 2026-11-28 死信根治②·恢复即回绑】置空只是止损——空槽触发 watchdog
                # 「chat_id 为空→人工告警」广播（成员级救援变全组噪音），且要等窗侧 bind 二跳。
                # 带 token 恢复=身份已验证，此刻直接回绑调用方传来的当前窗 id，一步到位；
                # 调用方未传 new_chat_id 时维持 charlie 原置空语义（向后兼容）。
                if str(new_chat_id or '').strip():
                    _old['chat_id'] = str(new_chat_id).strip()
                elif str(_old.get('chat_id') or '').strip() and not _chat_alive(_old.get('chat_id')):
                    _old['chat_id'] = ''
            elif (_cid_in := str(new_chat_id or '').strip()) and _cid_in == str(_old.get('chat_id') or '').strip():
                # 【echo 2026-12-04 同窗重启死锁根治】同一物理窗重启恢复，但上下文压缩把协议头
                # （含耳令牌）压掉了——「带 token 重试」物理上不可能完成，成员被永久锁在自己
                # 的代号外（本轮 echo 实录：join 两次被拒，组内义务卡死）。判定锚：调用方
                # chat_id 与槽绑定 id 完全一致且该窗仍活（_chat_alive）→ 只可能是同一窗自身
                # 回归（分发层 collab.py join 已把 ctx.chat_id 透传至此）；异窗冒名者 chat_id
                # 不同，进不了本分支，原防串号防线不松动。放行=复用旧令牌（同 token 分支语义），
                # 身份无缝恢复。
                if _chat_alive(_cid_in):
                    _reused_token = _tok_old  # 复用旧令牌：本窗协议头本就该是它，重签反而制造第三次失配
                else:
                    # 窗 id 一致但窗已死（会话被清）：等价死窗解绑语义，置空让 watchdog 闭嘴，
                    # 窗侧下次 bind 重新回绑；令牌同样复用（chat_id 一致性仍是强证据）。
                    _reused_token = _tok_old
                    _old['chat_id'] = ''
            else:
                raise PermissionError(
                    '代号 %s 已被占用（成员在组未退场，chat_id=%s）。'
                    '你是同一窗重启恢复请带 token=协议头里的耳令牌重试；'
                    '是新窗请换一个未占用的代号，或先让原成员退场/组重建（wakeup）。'
                    % (codename, _old.get('chat_id') or '(未回绑)'))
        # 顺手把 joiner 标记进 dispatch/chat_id 绑定链路——chat_id 由窗侧 bind_chat_id 报到
    tok = _reused_token or issue_ear_token(team_id, codename)  # 恢复分支复用旧令牌，新入组/复活才新签（RLock 持锁外）
    _save_teams()   # 入组组态落盘
    # 全组广播入组通告（系统口径 say：无需回执，type=progress，他人 hear 自动看到）
    _n = str(note or '').strip()[:120]
    try:
        say(team_id, codename,
            ('[入组通告] %s 加入协作组（%s）' % (codename, _n)) if _n
            else '[入组通告] %s 加入协作组，大家好' % codename,
            need_ack=False, msg_type='progress', severity='normal')
    except Exception:
        pass  # 广播失败不阻断入组本体（say 配额满等边缘情况）
    with _lock:
        ms = {cn: {'left': bool(m.get('left')), 'status': m.get('status')}
              for cn, m in t['members'].items()}
    _cap_tip = ''
    with _lock:
        _live = sum(1 for _v in t['members'].values() if _v.get('left') is None)
    if _live > LINGMAN_SOFT_CAP:
        _cap_tip = ('⚠ 林格曼护栏：%d 人在组已超软上限 %d（实证：盲目扩员协作效率下降）。'
                    '建议新任务拆新组，或用 leave 让已完成成员交接退场（软提示不硬拒）。' % (_live, LINGMAN_SOFT_CAP))
    _dm = _seat_defect_memory(team_id, codename)
    _trio = ('【开工三查】① 改后逐文件 py_compile / node --check；'
             '② 动手前 grep 同型调用方（历史教训：write 修了 replace 没修）；'
             '③ 收口前 collab(action=verify, files=[改动文件])。'
             '修复类任务优先照抄仓库既有正确范式（注明 文件:行号），不要重新发明修法。')
    if _cap_tip:
        return {'ok': True, 'team_id': team_id, 'codename': codename,
                'token': tok, 'members': ms,
                'tip': _cap_tip + _trio + _dm, 'lingman_warning': True,
                'defect_memory': _dm,
                'tip_base': '耳令牌 token 已签发写进协议头；say/hear/inject 全链路即刻可用'}
    return {'ok': True, 'team_id': team_id, 'codename': codename,
            'token': tok, 'members': ms,
            'tip': ('入组成功：耳令牌 token 已签发，请写进你的对话协议头（ear 令牌 per-lane 回执用）；'
                    'say/hear/inject 全链路即刻可用；同伴会收到你的入组通告（无需回执）。'
                    '编制自治：活多人手不够可 collab(action=spawn, task=干什么, n=人数) 中途加人；'
                    '自己没活时先 note 总结保存再 collab(action=leave, handoff=交接一句话) 退场减员。'
                    + _trio + _dm),
            'defect_memory': _dm}


def _seat_defect_memory(team_id, codename, max_items=3):
    """【v51 逐人缺陷记忆·2026-12-04】入组时把该代号在互审中收到的 fail 票原因摘要
    拼成一句话，注入 join 返回的 tip——个性化教训对行为的修正远强于通用纪律
    （实证：第一轮修复 NameError×2 与死代码修复全部过审，第二轮同型缺陷归零，
    说明"看见自己的错"是协作师最有效的改进信号）。无 fail 史返回 ''（零打扰）。
    只读（锁内取值锁外拼装），数据异常（脏 ts 等）安静降级为 ''。"""
    try:
        with _lock:
            t = teams.get(team_id)
            if not t:
                return ''
            rl = t.get('review_log') or {}
        fails = []
        for reviewer, targets in rl.items():
            v = (targets or {}).get(codename) or {}
            if v.get('verdict') == 'fail':
                txt = str(v.get('text') or v.get('reason') or '').strip()
                if txt:
                    fails.append((float(v.get('ts') or 0), txt))
        if not fails:
            return ''
        fails.sort(reverse=True)
        parts = [txt[:80] for _, txt in fails[:max_items]]
        return ('【缺陷记忆·给 %s】你在本组互审中收过 %d 次 fail，最近原因：%s。'
                '本席开工前先对症自检（漏 import→先 py_compile；路径类→先 normcase/realpath）。'
                % (codename, len(fails), '；'.join(parts)))
    except (KeyError, TypeError, ValueError):
        return ''  # 脏数据（ts 非数值等）——best-effort 记忆不阻断入组


def seat_scores(team_id):
    """【v51 席位能力分·2026-12-04】从 review_log（收到的互审票）/done_log/verify_log
    聚合每席实绩：pass/fail 票数、收到的均分、done 数、有无 verify 记录。
    score = pass率×60 + verify覆盖×20 + 均分×20（票数不足或均分缺失按 0 计入，鼓励
    既要修得对也要验得了）。供派单参考——工单流向被证明能干的车道（实证：插件区
    两轮垫底的根因是任务包与车道能力错配）。只读；无数据席位 score=None。"""
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        rl = {rv: dict(tg) for rv, tg in (t.get('review_log') or {}).items()}
        done_log = list(t.get('done_log') or [])
        verify_log = dict(t.get('verify_log') or {})
        member_states = {cn: dict(m) for cn, m in (t.get('members') or {}).items()}
        members = list(member_states.keys())
    done_n = {}
    for e in done_log:
        cn = str(e.get('codename') or '')
        done_n[cn] = done_n.get(cn, 0) + 1
    seats = {}
    for cn in members:
        p = f = 0
        scores = []
        for reviewer, targets in rl.items():
            if reviewer == cn:
                continue
            v = (targets or {}).get(cn) or {}
            _v = v.get('verdict')
            if _v == 'pass':
                p += 1
            elif _v == 'fail':
                f += 1
            _sc = v.get('score')
            if isinstance(_sc, (int, float)):
                scores.append(float(_sc))
        total = p + f
        pass_rate = (float(p) / total) if total else 0.0
        avg = (sum(scores) / len(scores)) if scores else None
        has_verify = cn in verify_log
        score = None
        if total >= 1:
            score = round(pass_rate * 60 + (20 if has_verify else 0)
                          + ((avg / 100.0) * 20 if avg is not None else 0))
        _ms = member_states.get(cn) or {}
        seats[cn] = {'pass': p, 'fail': f,
                     'avg_score': round(avg, 1) if avg is not None else None,
                     'done': done_n.get(cn, 0), 'verify': has_verify, 'score': score,
                     # 【v51 上下文税计量】席位累计注入量——被播报风暴淹掉的席位一眼可见
                     'inj_chars': int(_ms.get('inj_chars_total') or 0),
                     'inj_count': int(_ms.get('inj_count_total') or 0)}
    return {'seats': seats}


def leave_team(team_id, codename, handoff=''):
    """成员退场 -1（D8 半组存活：只标记 left，不删组）。
    【v13 动态缩员·用户令 2026-11-30】交接语义：handoff=工作交接一句话（完成到哪/接棒人注意事项），
    全组广播[退场通告]（同伴 hear 即知谁离场、活儿交给谁），落组档案 transcript；
    退场后该代号槽位释放，spawn 可复用此代号。返回 True。"""
    _require_on()
    handoff = str(handoff or '').strip()[:300]
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        if m.get('left') is None:
            m['left'] = _now()
        _save_teams()   # 【v5.1】退场组态落盘
    if handoff:
        _txt = '[退场通告] %s 交接离场：%s' % (codename, handoff)
    else:
        _txt = '[退场通告] %s 已离场（-1）' % codename
    try:
        say(team_id, codename, _txt, need_ack=False, msg_type='progress')
    except Exception:
        pass
    _archive(team_id, 'leave', codename, handoff or '无交接说明')
    return True



# ---------------------------------------------------------------------------
# 【v13 动态扩缩员】用户令 2026-11-30「只要任务需要可以加1,继续加1,继续加1；
# 任务完成发现不再需要,交接之后也可以-1 -1 再-1,实现真正的自适应智能体数量」
# spawn_members：给活组动态 +N 个新队友（AI 工具层 collab(action=spawn) 直达）。
# 【定位纪律·用户插话令「新建的智能体一定是和本体队友右侧加出来的,注意位置匹配」】
# 新窗坐标由前端按「组内现有窗最右缘+60px 顺延、Y 对齐组窗」排布，通道层只广播指令。
# ---------------------------------------------------------------------------
SPAWN_MAX_ONCE = 10      # 单次 +N 上限：防广播风暴；继续+1 再调一次即可
SPAWN_NOTE_LEN = 200     # 交接任务说明截断长度


def spawn_members(team_id, task="", n=1, origin_chat_id="",
                  origin_codename="", note="", codenames=None):
    """活组动态扩员 +N：建槽+签令牌+组内广播扩员通告。
    origin_chat_id=发起窗 id（前端顺延定位参考）；codenames 可指定席位（缺省按池顺延取空槽）。
    返回 {"ok","team_id","members":[{"codename","token","protocol_head"}],
          "spawn_cmd"(给发起 AI 的开窗+入组编排指令),"join_hint"(给新队友的入组提示)}"""
    enable()
    _require_on()
    team_id = str(team_id or "").strip()
    try:
        n = int(n)
    except (TypeError, ValueError):
        n = 1
    if n < 1:
        n = 1
    if n > SPAWN_MAX_ONCE:
        n = SPAWN_MAX_ONCE
    task = str(task or "").strip()[:SPAWN_NOTE_LEN]
    picked = []
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError("team 不存在: %s（可 collab(action=groups) 查活组）" % team_id)
        used = set(t["members"].keys())
        if codenames:
            for cn in codenames:
                cn = str(cn or "").strip().lower()
                if not cn:
                    continue
                if cn not in VALID_CODENAMES:
                    raise ValueError("非法代号: %s（合法 %s...）" % (cn, VALID_CODENAMES[:6]))
                if cn in used:
                    raise ValueError("代号 %s 已被占用，换一个空槽或省略 codenames 自动分配" % cn)
                picked.append(cn)
        else:
            for cn in VALID_CODENAMES:
                if len(picked) >= n:
                    break
                if cn not in used:
                    picked.append(cn)
        if len(picked) < n:
            raise ValueError("空槽不足：请求 +%d，池中仅剩 %d 个空槽" % (n, len(picked)))
        for cn in picked:
            t["members"][cn] = {
                "chat_id": "", "ear": 1, "ear_token": None,
                "joined": _now(), "left": None,
                "status": "working", "done_at": None, "done_text": None,
                "spawned": True,  # 【v13】spawn 建槽标记：join_team 对未回绑的 spawn 槽放行免 token 认领
            }
        _save_teams()
    out = []
    for cn in picked:
        tok = issue_ear_token(team_id, cn)
        head = build_protocol_head(team_id, cn)
        out.append({"codename": cn, "token": tok, "protocol_head": head})
    who = str(origin_codename or "").strip().lower() or "组长"
    names = "、".join(picked)
    _txt = "[扩员] %s 给小组 +%d 个新队友：%s。新窗将从现有队友窗右侧顺延排开、Y 对齐。" % (
        who, len(picked), names)
    if task:
        _txt += "新队友任务：%s" % task
    try:
        say(team_id, who, _txt, need_ack=False, msg_type="progress")
    except Exception:
        pass  # 配额满等不阻断扩员本体
    first = out[0]
    join_hint = ("收到本消息=你是协作组 %s 的新成员 %s。请立即调 "
                 "collab(action=join, team=%s, codename=%s, token=%s, note=入组) "
                 "完成身份登记（签发耳令牌+全组通告），然后按任务干活。"
                 "【开工三查】改后逐文件 py_compile / node --check；动手前 grep 同型调用方；"
                 "收口前 collab(action=verify, files=[改动文件])；修复类任务照抄既有正确范式（文件:行号）。"
                 % (team_id, first["codename"], team_id, first["codename"], first["token"]))
    spawn_cmd = (
        "编排新队友 %s 入组（共 %d 个）：逐个开新对话窗；"
        "窗位置=组内现有窗最右缘+60px 顺延、Y 对齐组内现有窗（用户令：从队友右侧加出来，位置匹配防画面乱）；"
        "新窗第一条用户消息原文=协议头+【任务】两段（协议头见 members[0].protocol_head）；"
        "消息发出后新窗模型会按 join_hint 自行 join 入组。" % (names, len(out)))
    _archive(team_id, "spawn", who, "+%d: %s%s" % (
        len(picked), names, (" | 任务:" + task) if task else ""))
    return {"ok": True, "team_id": team_id, "members": out,
            "spawn_cmd": spawn_cmd, "join_hint": join_hint}


def bind_chats(team_id, binds=None):
    """【chat_id 回绑 v4.5】前端开窗后把真实窗 id 回绑到成员档案（修「成员 chat_id 全空」）。
    binds: [{'codename','chat_id'}]。幂等：空 chat_id 忽略；已有值不覆盖（防误绑他窗）。须 flag 开启。
    用途：服务器侧可按 chat_id 精确定位成员窗（collect 汇总带出、未来跨对话定位子窗）。"""
    _require_on()
    binds = binds or []
    changed = 0
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        for b in binds:
            if not isinstance(b, dict):
                continue
            cn = str(b.get('codename') or '')
            cid = str(b.get('chat_id') or '')
            if not cn or not cid:
                continue
            m = t['members'].get(cn)
            if m is None:
                continue  # 未知成员静默跳过（不抛错，批量回绑容忍个别失配）
            if m.get('chat_id') and m.get('chat_id') != cid:
                # 【alpha 2026-11-28 死信根治③·bind 放宽】已绑他窗时不盲目拒绝：
                # 旧 chat_id 窗已死（sessions 查不到=窗已删）→ 允许活窗接管绑定。
                # 这是「join 恢复不回绑」之外的第二个死窗残留通道：窗删后前端重建窗
                # 报到 bind，被这条防线挡回 → 档案永远指死窗。死窗绑定无串号风险
                # （那个窗已不存在，无人可串），放行接管；活窗冲突仍拒绝（防双窗抢号）。
                if _chat_alive(m.get('chat_id')):
                    continue  # 旧绑定是活窗：维持防串号语义，不覆盖
                # 旧绑定是死窗：放行接管（changed 计数走下方统一写回）
            m['chat_id'] = cid
            changed += 1
    return {'bound': changed, 'members': {cn: v.get('chat_id', '') for cn, v in teams.get(team_id, {}).get('members', {}).items()}} if t else {'bound': 0, 'members': {}}


NOTE_MAX_NOTES = 50  # 每组便签 FIFO 上限（charlie 补 v4.8.1：对齐旧 pen 系纪律，防无限膨胀）
NOTE_PIN_MAX = 5     # 【v13.1 黑板钉区·charlie 2026-11-30 用户令「加强黑板但要灵活不死」】
                     # 钉区上限 5 条：满了拒绝并提示先挪钉（由人自己管，不自动淘汰不死板）


def note(team_id, codename, text, to=None, pin=False):
    """【v4.8 笔·公共便签】用户令 2026-11-24「笔记，让其他人顺便看到」：
    写入组级 note_log（全组可见、status 带出、落档协作档案）。
    to=None 全组便签；to=代号 可做定向留条。上限 500 字防刷屏。
    【v13.1 黑板钉区·charlie 2026-11-30 用户令「加强黑板但要灵活不死」】pin=true
    把这条便签同时钉进组级钉区 pin_log（≤NOTE_PIN_MAX 条）——「钉在墙上的当前状态」：
    防撞车声明/谁在改哪个文件/组级关键结论，不随 note_log FIFO 淘汰，
    peek/feed/collect 一眼看到。灵活不硬：无自动钉无强制模板，谁可钉可挪，
    钉满了自己先 collab(action=unpin, nid=旧钉id) 挪旧钉腾位。"""
    _require_on()
    team_id = str(team_id or '').strip()
    codename = str(codename or '').strip().lower()
    text = str(text or '').strip()
    if not text:
        raise ValueError('note 内容不能为空')
    text = text[:500]
    with _lock:
        t = teams.get(team_id)
        if t is None:
            raise KeyError('组不存在: %s' % team_id)
        # 【v44.1 找茬修复 BUG-2·alpha 2026-12-01】系统口吻白名单：_manager（中控总管参谋）
        # 允许以系统代号记便签——此前 codename 不在 members 必炸 ValueError，且异常被
        # 总管 daemon 线程静默吞掉，总管开启后建议永远落不了地（默认关所以从未暴露；
        # tests/test_v44_foundbugs.py 定罪）。系统便签不占 to 定向、不允许 pin（钉区
        # 只由人管理，AI 建议不抢黑板）。
        if codename == '_manager':
            if pin:
                raise PermissionError('_manager 系统便签不允许 pin（钉区只由人管理）')
        elif codename not in (t.get('members') or {}):
            raise ValueError('你不是该组成员: %s' % team_id)
        # 【D8 退场纪律·alpha 补 2026-11-24】已退场成员不能记便签（防死后留言污染组账本）
        if codename != '_manager' and ((t.get('members') or {}).get(codename) or {}).get('left'):
            raise PermissionError('已退场成员不能记便签（D8），退场即封笔')
        # 【charlie 补 v4.8.1】定向留条的收件人必须真实在组：to 写错代号=留条没人看到，
        # 眼睛（peek）也看不到幽灵收件人——写前校验，当场报错比静默丢失好。
        if to and to not in (t.get('members') or {}):
            raise ValueError('to=%s 不是本组成员（合法：%s）——定向留条要发给真实在组的人'
                             % (to, sorted((t.get('members') or {}).keys())))
        # 【v13.1 黑板钉区】pin 检查放在落账之前：钉满则整条拒绝（note 也不落），
        # 提示先挪钉——钉区由人管理，绝不自动淘汰（不死板红线）
        if pin:
            pins = t.setdefault('pin_log', [])
            if len(pins) >= NOTE_PIN_MAX:
                # 【charlie 值守轮 2026-12-03】钉满报错内联钉区清单：协作师收到错误即可直接
                # 选 nid 挪钉，免再发一次 peek（素材：钉区满 5/5 报错无 pins 清单，三步变两步）
                raise ValueError(
                    '钉区已满（%d/%d）——钉区只放「当前最关键状态」（防撞车声明/谁在改哪个文件/'
                    '组级结论），先 collab(action=unpin, nid=旧钉id) 挪掉过时钉再钉新内容。'
                    '当前钉区：[%s]'
                    % (len(pins), NOTE_PIN_MAX, _pin_manifest(pins)))
        log = t.setdefault('note_log', [])
        log.append({'by': codename, 'to': to, 'text': text, 'ts': _now()})
        while len(log) > NOTE_MAX_NOTES:
            log.pop(0)  # FIFO 淘汰最旧，防无限膨胀（对齐旧 pen 系纪律）
        seq = len(log)
        pinned = None
        if pin:
            pins = t.setdefault('pin_log', [])
            pinned = {'nid': 'p%d' % (seq + 1), 'by': codename, 'to': to,
                      'text': text, 'ts': _now()}
            pins.append(pinned)
    _archive(team_id, 'note', codename,
             ('→%s ' % to if to else '') + ('📌[钉] ' if pin else '') + text[:100])  # docstring 承诺「落档协作档案」兑现
    _save_teams()   # 【v5.1】便签组态落盘
    r = {'seq': seq, 'by': codename, 'to': to, 'text': text}
    if pinned is not None:
        r['pinned'] = {'nid': pinned['nid'], 'text': pinned['text'][:80]}
        r['tip'] = ('已钉上组黑板（📌 nid=%s，peek/feed 一眼可见）；'
                    '过时后请 collab(action=unpin, nid=%s) 挪钉腾位'
                    % (pinned['nid'], pinned['nid']))
    else:
        r['tip'] = ('已留条给 %s（TA hear 旁听自动看到；退出场前请确认消费）' % to if to
                    else '已记入全组便签（同伴 hear 旁听自动看到；status/peek/collect 可查；'
                         '关键状态可 pin=true 钉上黑板钉区，全组一眼可见）')
    return r


def unpin(team_id, codename, nid):
    """【v13.1 黑板钉区·挪钉】解掉指定钉（nid 来自 note(pin=true) 返回或 peek 的 pins 列表）。
    任何在场成员都可以挪钉（黑板是全组的，不是某个人的）；退场成员不能挪（D8 对齐 note）。"""
    _require_on()
    nid = str(nid or '').strip()
    if not nid:
        raise ValueError('unpin 需要 nid（要挪掉的钉 id，见 peek 返回的 pins 列表）')
    with _lock:
        t = teams.get(team_id)
        if t is None:
            raise KeyError('组不存在: %s' % team_id)
        if codename not in (t.get('members') or {}):
            raise ValueError('你不是该组成员: %s' % team_id)
        if ((t.get('members') or {}).get(codename) or {}).get('left'):
            raise PermissionError('已退场成员不能挪钉（D8）')
        pins = t.get('pin_log') or []
        before = len(pins)
        t['pin_log'] = [p for p in pins if p.get('nid') != nid]
        removed = before - len(t['pin_log'])
        if not removed:
            # 【charlie 值守轮 2026-12-03】无效 nid 报错内联钉区清单（同 note 钉满痛点两面）
            raise KeyError('钉不存在或已挪: %s（当前钉区 %d 条：[%s]）'
                           % (nid, len(t['pin_log']), _pin_manifest(t['pin_log'])))
    _archive(team_id, 'unpin', codename, '挪钉 %s' % nid)
    _save_teams()
    return {'ok': True, 'removed': nid,
            'pin_left': len(t['pin_log']),
            'tip': '已挪钉 %s——钉区腾出 %d 个空位' % (nid, NOTE_PIN_MAX - len(t['pin_log']))}


def _pins_brief(t):
    """【v13.1】钉区预览（peek/feed 共用）：返回钉区条目列表（全量，钉区本就 ≤5 条）。"""
    return [{'nid': p.get('nid'), 'by': p.get('by'), 'to': p.get('to'),
             'ts': p.get('ts'), 'ts_str': _ts_str(p.get('ts')),
             'text': str(p.get('text') or '')[:160]}
            for p in (t.get('pin_log') or [])]


def _pin_manifest(pins):
    """【charlie 值守轮 2026-12-03】钉区清单摘要行（note 钉满/unpin 无效 nid 报错内联用）：
    每钉「nid(钉者:24字摘要)」分号连接——收到报错即可直接选 nid 挪钉，免再发 peek。"""
    return '；'.join('%s(钉者%s:%s)' % (p.get('nid'), p.get('by'),
                     str(p.get('text') or '')[:24])
                    for p in (pins or []))


def _done_briefs(t):
    """【v13.1 黑板·每人最近交付摘要】collect 全量拉取太重，黑板只放 80 字摘要一眼看。"""
    return [{'codename': e.get('codename'),
             'ts_str': _ts_str(e.get('ts')),
             'brief': str(e.get('text') or '')[:80]}
            for e in (t.get('done_log') or [])[-8:]]


def peek(team_id):
    """【v4.9 眼·peek】用户令 2026-11-24「眼睛，看其他几个人状态」：
    轻量只读全组状态一眼看——不看 say_log 大账本（那是 status 的全景职责），
    只回成员状态行 + note_log 便签 + 未回应插话计数，供成员动笔/开口前快速瞄一眼。
    与 status 分工：status=全景重查（含日志计数/审账本/插话全量），peek=轻量快照（一眼看）。
    【v8.4 失忆自救·peek 降级（值守 2026-11-25 alpha）】组不存在时不再裸抛 KeyError
    （现场实证：服务从 6.1.0 切 6.3.0 实例后组态未迁移，失忆 AI peek 直接吃
    「组不存在: ''」死路一条）——降级返回活组清单+自救口诀（missing=true 标记），
    出路一眼可见：groups 字段找活组 → join 重建身份 → wakeup(peers+task) 重建组。
    只读动作降级安全；写操作（say/inject/review/done...）仍严格校验不放宽。"""
    _require_on()
    with _lock:
        t = teams.get(team_id)
        if t is None:
            groups = list_groups()   # _lock 为 RLock 可重入，锁内调用安全
            glist = [{'team_id': g.get('team_id'), 'task': str(g.get('task') or '')[:60],
                      'members': sorted((g.get('members') or {}).keys()),
                      'done_count': g.get('done_count', 0),
                      'say_count': g.get('say_count', 0)}
                     for g in (groups or [])[:10]]
            return {'team_id': team_id, 'missing': True,
                    'members': {}, 'notes': [], 'inj_open': 0,
                    'groups': glist,
                    'tip': ('组 %s 不存在（未派出/已清档/或服务换实例后组态未跟过来）——'
                            '失忆自救口诀：① 本返回 groups 字段（或 collab(action=groups)）找活组；'
                            '② 有组 → collab(action=join, team=组id, codename=你的代号) 重建身份；'
                            '③ 无活组但记得原组 id 和同伴 → collab(action=wakeup, team=原组id, '
                            'peers=[同伴代号清单], task=任务简述) 自救重建；'
                            '④ 都不行 → 请父对话重新派组。本 peek 已降级成功，不必原样重试。') % (team_id or '（空）')}
        members = {}
        for cn, m in (t.get('members') or {}).items():
            # 【v39 上限提升②③·用户令「全部做一下」】peek 成员行加活跃度+待回执计数：
            # 动笔前一眼看到「对方多久没动静、TA 名下有几条播报还没被收齐回执」，先知实况再开口。
            # 【F1 视角标注 v42 2026-12-03 delta·台账 F1】ack_pending=发送方视角（TA 发出的欠收
            # 回执数）；TA 欠你的债不在本字段，在 TA 窗 duties 的 ack_overdue（接收方视角）。
            _la = _last_active_of(t, cn)
            members[cn] = {
                'status': m.get('status') or 'working',
                'left': bool(m.get('left')),
                'done_at': m.get('done_at'),
                'ear': int(m.get('ear', 1)),
                'last_active_at': _la.get('ts_str'),
                'idle_sec': _la.get('idle_sec'),
                'ack_pending': sum(1 for e in (t.get('say_log') or [])
                                   if e.get('codename') == cn and e.get('need_ack', True)
                                   and sum(1 for c in (e.get('to') or [])
                                           if c not in (e.get('acked_by') or {})) > 0),
            }
        notes = [{'seq': i + 1, 'by': e['by'], 'to': e.get('to'),
                  'ts_str': _ts_str(e['ts']), 'text': e['text']}
                 for i, e in enumerate(t.get('note_log') or [])]
        inj_open = sum(1 for e in (t.get('inject_log') or [])
                       if not e.get('answered'))
        return {'team_id': team_id, 'task': t.get('task', ''),
                'members': members, 'notes': notes, 'inj_open': inj_open,
                'pins': _pins_brief(t), 'done_briefs': _done_briefs(t),
                'tip': '眼·peek：成员状态行+黑板钉区pins+便签+每人最近交付done_briefs+未回应插话数；ack_pending为发送方视角(TA发出的欠收回执数,TA欠你的债在TA的duties)；全景用 status，动笔前先瞄一眼'}


def purge_all_teams():
    """清空注册表（预演零残留收尾用）。须 flag 开启时才能清（防误清生产）。
    【v5.1】同步删除磁盘 state.json——零残留承诺含持久层。"""
    _require_on()
    with _lock:
        n = len(teams)
        teams.clear()
        try:
            if os.path.exists(STATE_FP):
                os.remove(STATE_FP)
        except OSError:
            pass
        return n


def gc_ghost_teams(dry_run=True, min_age_sec=600.0):
    """【v12.1 幽灵组 GC（alpha 2026-11-28）】单组精准清理误建空组。
    痛点实锤：dispatch 误重放/防抖漏网会留下「幽灵组」——task 空、say/done/note
    计数全 0、全员无 chat_id 绑定。它们污染 groups 列表（AGI 种子自主发现协作
    现场时会误认领），旧版只能干等 7 天 TTL 过期，前端组 tab 也一直挂着。
    判据（全部满足才算幽灵，宁漏勿杀）：
      ① task 为空字符串；② say_log/done_log/note_log/inject_log 全空
      （零往来是硬证据：真协作组不可能一条话都没说过）；③ 全员 chat_id 为空
      （没绑定任何对话窗）；④ 组龄 ≥ min_age_sec（默认10分钟，防刚建组被误杀）。
    dry_run=True（默认）只报告不动数据；False 才真删并落盘（_save_teams）。
    组档案 transcript 本就不存在（零往来），无需删档案。返回 {'ok', 'ghosts':[...],
    'removed':[...]}。"""
    _require_on()
    now = _now()
    ghosts = []
    removed = []
    with _lock:
        for tid, t in list(teams.items()):
            ms = t.get('members') or {}
            if not ms:
                continue
            task_empty = not str(t.get('task') or '').strip()
            logs_empty = all(not (t.get(k) or []) for k in
                             ('say_log', 'done_log', 'note_log', 'inject_log'))
            chatid_empty = all(not str(m.get('chat_id') or '').strip()
                               for m in ms.values())
            age_ok = (now - float(t.get('created') or 0)) >= min_age_sec
            if task_empty and logs_empty and chatid_empty and age_ok:
                ghosts.append({'team_id': tid,
                               'created': float(t.get('created') or 0),
                               'members': sorted(ms.keys())})
        if not dry_run:
            for g in ghosts:
                teams.pop(g['team_id'], None)
                removed.append(g['team_id'])
            if removed:
                _save_teams()   # 【v5.1 持久化同步】删除组态落盘
    _archive('gc_ghost_teams', 'gc', 'system',
             'dry_run=%s 扫出幽灵组 %d 个%s' % (
                 dry_run, len(ghosts),
                 ('，已删: %s' % ', '.join(removed)) if removed else ''))
    return {'ok': True, 'ghosts': ghosts, 'removed': removed}


def gc_done_teams(team_ids, dry_run=True, min_age_sec=0.0):
    """v12.3 done-team GC (alpha 2026-11-28): cleanup finished teams by explicit id list.
    Pain point: user saw 7 stale historical teams on the panel (most all-done) and got
    confused; gc_ghost_teams only removes zero-traffic ghost teams, real finished teams
    had to wait for the 7-day TTL. Guards (better-miss-than-kill):
      1) team_ids must be explicit (no blind sweep, protects in-use teams);
      2) team exists and ALL members have done_at set (fully wrapped up);
      3) team age >= min_age_sec (default 0; caller already confirmed by naming).
    Unqualified teams go to 'skipped' with reason, never silently dropped.
    transcript.md archive is KEPT (v8.1 history still readable); only in-memory team
    state is removed and _save_teams() persists. Returns {'ok','removed','skipped'}."""
    _require_on()
    now = _now()
    removed = []
    skipped = []
    ids = [str(t or '').strip() for t in (team_ids or [])]
    ids = [t for t in ids if t]
    if not ids:
        raise ValueError('gc_done_teams: team_ids required (explicit naming, no blind sweep)')
    with _lock:
        for tid in ids:
            t = teams.get(tid)
            if t is None:
                skipped.append({'team_id': tid, 'reason': 'team not found'})
                continue
            ms = t.get('members') or {}
            if not ms:
                skipped.append({'team_id': tid, 'reason': 'no members; use gc for ghost teams'})
                continue
            not_done = [c for c, m in ms.items() if not (m.get('done_at') or m.get('left'))]
            if not_done:
                skipped.append({'team_id': tid,
                                'reason': 'members not done: %s' % ', '.join(not_done)})
                continue
            if (now - float(t.get('created') or 0)) < min_age_sec:
                skipped.append({'team_id': tid, 'reason': 'age < min_age_sec'})
                continue
            if not dry_run:
                teams.pop(tid, None)
            removed.append(tid)
        if removed:
            _save_teams()   # v5.1 persist removal
    _archive('gc_done_teams', 'gc', 'system',
             'dry_run=%s named=%d removable=%d %s' % (
                 dry_run, len(ids), len(removed),
                 ('removed: %s' % ', '.join(removed)) if removed else ''))
    return {'ok': True, 'removed': removed, 'skipped': skipped}


# ---------------------------------------------------------------------------
# 一期派出（v3.3 A1）：dispatch —— 前端 ZFCollab.dispatch 的后端真源。
# 一次调用：建组 + 逐成员签发 per-lane 耳令牌 + 拼好各自协议头，返回给前端开窗用。
# 前端拿到返回后逐窗 openRoleChat(协作师) 并把 protocol_head 注入首条消息；
# 每窗首条消息触发 _agentLoop 时 chat 对象已带 _collab_team/_collab_codename，
# agent-02-loop-core.js 把两个字段带进 payload → db.js 提升到 body → run_upstream 顶层
# collab_hear_inject 按标记做耳旁听注入（say 提要 + L1 心跳）。
# ---------------------------------------------------------------------------

def dispatch(payload=None):
    """payload: {'task': str, 'n': 2~4, 'chat_ids': [前端预创建窗 id，可选],
                 'team_id': str（可选；传入=对既有组扩员并入，绝不新建第二组）,
                 'parent_chat_id': str（可选；v4.1 父子收口，组记住爹是谁）,
                 'host': str（可选；【阶段2首砖】bravo 2026-12-04——
                 'ikernel'=i内核无头承载：成员 chat_id 可为空，由 server 端无头窗引擎
                 跑 agent loop（路线图阶段 2 落点）；''=前台窗（默认）。仅记标记不改行为}
    返回 {'team_id', 'members': [{'codename','token','protocol_head','ear'}], 'task'}"""
    # 【修复FX#1 2026-11-24】自愈开闸：dispatch=「开协作」的意图表达本身。
    # 现场实证：首派成功后 flag 被环境复位（插件 teardown/热重载清内存态），
    # 再派永远死在 _require_on 闸门外报「feature flag 关闭」；
    # 建组动作自带开闸语义，enable() 幂等无副作用——先开闸再校验，用户无需手工救火。
    enable()
    _require_on()
    payload = payload if isinstance(payload, dict) else {}
    _n_raw = payload.get('n') or 2
    try:
        n = int(_n_raw)
    except (TypeError, ValueError):
        n = 2        # 垃圾 n（异常/恶意 body）按默认组规模走，不让脏数据炸穿接口
    if n < 2:
        n = 2
    if n > len(VALID_CODENAMES):
        n = len(VALID_CODENAMES)
    task = str(payload.get('task') or '').strip()
    chat_ids = payload.get('chat_ids') or []
    # 【扩员并入 2026-11-24】前端 800ms 防抖把「点卡2次」合并为两次 POST（首建+扩员）。
    # 旧版每次 POST 都新建组 → 派2个出去4个（两组各2人，用户实锤）。
    # 带 team_id 时：同 id 幂等重开（create_team 合并成员不重置日志），代号延续，
    # token 重签（旧 token 弃用无害——成员窗尚未开工/未消费耳令牌）。
    req_team_id = str(payload.get('team_id') or '').strip()
    if req_team_id:
        with _lock:
            t = teams.get(req_team_id)
            cur = len(t['members']) if t else 0
            cur_task = str(t['task']) if t else ''
        if not t:
            raise ValueError('指定组不存在: %s' % req_team_id)
        if n < cur:
            n = cur  # 不缩编：扩员语义下 n 小于现员数时按现员数幂等返回
        team_id = req_team_id
        codenames = list(VALID_CODENAMES)[:n]
        members_spec = []
        for i, cn in enumerate(codenames):
            cid = ''
            if isinstance(chat_ids, (list, tuple)) and i < len(chat_ids):
                cid = str(chat_ids[i] or '')
            members_spec.append({'codename': cn, 'chat_id': cid})
        create_team(team_id, task=(task or cur_task), members=members_spec,
                    parent_chat_id=str(payload.get('parent_chat_id') or ''),
                    host=str(payload.get('host') or ''))
        out_members = []
        for i, cn in enumerate(codenames):
            tok = issue_ear_token(team_id, cn)
            head = build_protocol_head(team_id, cn)
            out_members.append({'codename': cn, 'token': tok,
                                'protocol_head': head, 'ear': 1,
                                'chat_id': members_spec[i]['chat_id']})
        return {'team_id': team_id, 'members': out_members, 'task': task or cur_task}
    team_id = 'collab_%d_%s' % (int(_now() * 1000), ''.join(
        random.choice('0123456789abcdef') for _ in range(4)))
    codenames = list(VALID_CODENAMES)[:n]
    members_spec = []
    for i, cn in enumerate(codenames):
        cid = ''
        if isinstance(chat_ids, (list, tuple)) and i < len(chat_ids):
            cid = str(chat_ids[i] or '')
        members_spec.append({'codename': cn, 'chat_id': cid})
    create_team(team_id, task=task, members=members_spec,
                parent_chat_id=str(payload.get('parent_chat_id') or ''),
                host=str(payload.get('host') or ''))
    out_members = []
    for i, cn in enumerate(codenames):
        tok = issue_ear_token(team_id, cn)
        head = build_protocol_head(team_id, cn)
        out_members.append({'codename': cn, 'token': tok,
                            'protocol_head': head, 'ear': 1,
                            'chat_id': members_spec[i]['chat_id']})
    return {'team_id': team_id, 'members': out_members, 'task': task}


# ---------------------------------------------------------------------------
# token-ack（per-lane 校验，v3.2 反驳师④：区分"本窗已正确消费"与"被抢后置空"）
# ---------------------------------------------------------------------------

def issue_ear_token(team_id, codename):
    """给成员签发耳 token（协议头随派出拼装时调用，写进协议头原文）"""
    _require_on()
    # 【v44 安全加固 2026-12-02 bravo】锐评 Top3 攻击面#1（耳令牌可预测）修复：
    # 原 ctk-<team>-<codename>-<时间戳> 三个成分全部可猜（组id/代号公开、时间戳±毫秒可枚举），
    # 他人可伪造合法 token 冒名写操作。追加 128bit secrets 随机段封死猜测面——
    # 校验侧 verify_ear_token/ack_ear_token 均只做「与成员档案精确比对」，与格式无关；
    # 旧格式存量 token 在册即仍有效（无需迁移），join/重签走本函数自动获得随机 token。
    import secrets as _sec
    tok = 'ctk-%s-%s-%d-%s' % (team_id, codename, int(_now() * 1000), _sec.token_hex(16))
    with _lock:
        t = teams.get(team_id)
        if not t or codename not in t['members']:
            raise KeyError('team/成员不存在: %s/%s' % (team_id, codename))
        t['members'][codename]['ear_token'] = tok
    _save_teams()   # 【v5.1】耳令牌组态落盘
    return tok


def ack_ear_token(team_id, codename, token):
    """hear 注入消费后由窗侧回执：token 匹配才 ack 成功。"""
    _require_on()
    with _lock:
        t = teams.get(team_id)
        if not t:
            return {'ok': False, 'reason': 'team 不存在'}
        m = t['members'].get(codename)
        if not m:
            return {'ok': False, 'reason': '成员不存在'}
        if m['left'] is not None:
            return {'ok': False, 'reason': '成员已退场（D8）'}
        if not token or m['ear_token'] != str(token):
            return {'ok': False, 'reason': 'token 不匹配（疑似串号/被抢）'}
        m['ear_token_acked'] = _now()
        _save_teams()   # 【v5.1】耳令牌回执组态落盘
        return {'ok': True}


def ear_ack_status(team_id, codename):
    with _lock:
        t = teams.get(team_id)
        if not t or codename not in t['members']:
            return None
        m = t['members'][codename]
        return {'token': m.get('ear_token'),
                'acked_at': _ts_str(m['ear_token_acked']) if m.get('ear_token_acked') else None}


def verify_ear_token(team_id, codename, token):
    """【防串组闸门 v14.0】写操作 token 强校验（用户令 2026-12-01「组任务严格杜绝串组」）：
    token 非空 → 必须与该组成员档案最新 ear_token 精确匹配（token 内嵌 ctk-<team>-<codename>-<ts>-<随机段>，
    【v44】2026-12-02 起签发含 128bit secrets 随机段防伪造，旧格式存量 token 在册仍有效；
    三元绑定语义不变，抄错 team_id / 冒用他人身份 / 旧 token 被重签作废 全部拦下）；
    token 为空 → 存量兼容软放行（老调用方/系统调用无协议头，在册+退场校验仍由各写函数兜底）。
    返回 {'ok': bool, 'mode': 'strict'|'legacy', 'reason'?}；只在 strict 模式下可能 ok=False。"""
    token = str(token or '').strip()
    if not token:
        return {'ok': True, 'mode': 'legacy'}
    with _lock:
        t = teams.get(team_id)
        if not t:
            return {'ok': False, 'mode': 'strict',
                    'reason': '组不存在: %s（token 校验失败：疑似抄错组 id）' % team_id}
        m = t['members'].get(codename)
        if not m:
            return {'ok': False, 'mode': 'strict',
                    'reason': '成员 %s 不在组 %s 在册（token 校验失败：疑似串组/身份不符）' % (codename, team_id)}
        real = m.get('ear_token')
        if not real or real != token:
            return {'ok': False, 'mode': 'strict',
                    'reason': 'token 与 组/成员 档案不匹配（疑似串组：把别的组的耳令牌拿来用了，'
                              '或入组重签后用了旧 token）——请原样抄本窗协议头「耳令牌」字段重试'}
    return {'ok': True, 'mode': 'strict'}


# ---------------------------------------------------------------------------
# say（嘴）：全组播报 + 配额
# ---------------------------------------------------------------------------

# 【v11 任务看板·系统广播通道】给除 from 外全部在册成员耳流推一条提要
# （进 hear 自动注入 = v8.5 全自动耳：无需对方开听、下一条消息自动送达）。
# from_codename 用 '_' 前缀（如 _board）表示系统口吻——hear 过滤 codename != 接收者，
# 系统条目对全员可见且不欠任何回执（通知层，零义务）。
def _board_notify_peers(team_id, from_codename, text):
    try:
        with _lock:
            t = teams.get(team_id)
            if not t:
                return False
            t.setdefault('l1_log', []).append(
                {'ts': _now(), 'ts_str': _ts_str(), 'codename': from_codename,
                 'text': str(text or '')})
        return True
    except Exception:
        return False


def _bump_board_watermark(t):
    """【v11】推组水位：向 l1_log 塞一条心跳条目，让 feed server_ts 前进、
    前端「协作对话流」面板立即感知看板变化（codename=_board 系统口吻）。"""
    try:
        t.setdefault('l1_log', []).append(
            {'ts': _now(), 'ts_str': _ts_str(), 'codename': '_board', 'text': '看板更新'})
    except Exception:
        pass


def say(team_id, codename, text, to=None, need_ack=True, msg_type='progress', severity='normal'):
    """报话播报（用户模型 2026-11-24 分层 + 插话令两维分类）：
    —— 送达（收到）=系统必然层：接收方 hear 注入时自动记 delivered，无需对方任何动作；
    —— 回执（复诵）=AI 条件层：need_ack=True（默认）才要求对方 ack 复诵；
       need_ack=False 为「不需要回执」的报话（通知类），不产生回执义务、防乒乓。
    to=None 全组广播；to='bravo' 定向单人（只注入该成员，他人耳听不到）。
    msg_type：progress进度（默认）/review审核/question提问/error错误——同伴可按类过滤排错；
    severity：normal普通（默认）/warning警告/error错误——错误级在注入里带【错误】标记一眼可见。
    超配额/退场成员/超长文本/非法 to/非法类型级别拒绝。"""
    _require_on()
    text = str(text or '').strip()
    if not text:
        raise ValueError('say 内容不能为空')
    if len(text) > SAY_MAX_LEN:
        # 【防变笨整改 v33 2026-12-02】超长 say 硬拒发(ValueError)→截断放行：旧版整个调用
        # 炸掉，同伴被迫二次压缩重发=信息二次降级+轮次浪费。保头1800+尾1000（≤3000），
        # 中段省略并指向 transcript 全文；hear 侧折叠/压缩继续兜底防烧穿。
        _cut = len(text) - SAY_MAX_LEN
        text = text[:1800] + '……[中段约%d字省略，全文见协作档案transcript.md]' % _cut + text[-1000:]
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        if m['left'] is not None:
            raise PermissionError('成员已退场（D8）：退者不能再 say')
        # to 定向校验：必须是在册在场成员且不是自己
        others = [c for c in t['members'] if c != codename]
        # 【两维分类】非法值直接拒绝（fail-fast 防静默降级）
        msg_type = str(msg_type or 'progress').strip().lower()
        severity = str(severity or 'normal').strip().lower()
        if msg_type not in SAY_TYPES:
            raise ValueError('msg_type 非法: %s（可用：%s）' % (msg_type, '/'.join(SAY_TYPES)))
        if severity not in SAY_SEVERITIES:
            raise ValueError('severity 非法: %s（可用：%s）' % (severity, '/'.join(SAY_SEVERITIES)))
        if to is not None and str(to).strip():
            to = str(to).strip().lower()
            if to == codename:
                raise ValueError('to 不能是自己（定向播报请写同伴代号）')
            if to not in t['members']:
                raise ValueError('to 不是本组成员: %s（在册：%s）' % (to, '、'.join(others) or '无'))
            if t['members'][to]['left'] is not None:
                raise PermissionError('定向目标已退场（D8）：%s' % to)
            receivers = [to]
        else:
            to = None
            receivers = others
        # 配额：滑动 60s 窗口
        now = _now()
        # 【v39 上限提升① 内容幂等去重·用户令「全部做一下」】同成员 60s 内同内容重复播报
        # 直接拦截——alpha 盲催实锤：4 条同文催票全部挂起白占配额；去重拦截给人话+指路。
        _dup = [e for e in t['say_log']
                if e['codename'] == codename and now - e['ts'] < DEDUP_WINDOW_SEC
                and str(e.get('text') or '').strip() == text]
        if _dup:
            raise PermissionError(
                '内容去重：你在 %d 秒内已播报过同内容（%s），系统拦截防乒乓空转——'
                '对方未回执请查 ack_overdue，对方离场请 inject 强唤，勿原样重发'
                % (DEDUP_WINDOW_SEC, _ts_str(_dup[-1]['ts'])))
        recent = [e for e in t['say_log']
                  if e['codename'] == codename and now - e['ts'] < 60.0]
        if len(recent) >= SAY_QUOTA_PER_MIN:
            # 【alpha v6.1 流程优化】报错带重试窗口（滑动 60s：距最早一条过期还需几秒），
            # 成员不再瞎等盲试
            _wait = max(round(60.0 - (now - recent[0]['ts']), 1), 1.0)
            raise PermissionError('say 配额满（%d 条/分钟）：%s（约 %s 秒后可再播报，先把手头活干完再报话）'
                                  % (SAY_QUOTA_PER_MIN, codename, _wait))
        entry = {'ts': now, 'ts_str': _ts_str(now), 'codename': codename,
                 'text': text, 'to': receivers,
                 'need_ack': bool(need_ack),
                 'type': msg_type, 'severity': severity,
                 'acked_by': {},      # 【回执层】谁已复诵回执：{codename: ts}
                 'delivered': {}}     # 【送达层·必然】hear 注入时自动记：{codename: ts}
        t['say_log'].append(entry)
    _sev = {'error': '【错误】', 'warning': '【警告】'}.get(severity, '')
    _typ = {'review': '[审核]', 'question': '[提问]', 'error': '[错误]'}.get(msg_type, '')
    _archive(team_id, 'SAY', codename,
             ('→%s ' % to if to else '') + ('[需回执] ' if need_ack else '[无需回执] ')
             + _sev + _typ + text)
    _save_teams()   # 【v35 收敛单次落盘 2026-11-30】播报收尾唯一落盘点：成功路径一次原子
    # 写全量态（含本条 entry+配额窗口），拒绝路径（配额满抛 PermissionError）零写盘——
    # 拒绝时配额计数本就来自 say_log 内存实况，无独立扣减态可丢；旧版锁内+锁外双写
    # 全量 JSON 是 30 席并发的主要写放大源。
    r = {'ok': True, 'delivered_to': receivers, 'need_ack': bool(need_ack),
         'type': msg_type, 'severity': severity,
         'quota_used': len(recent) + 1, 'ts': entry['ts'],
         'tip': ('对方收到即被服务器记录送达；你下一轮旁听注入会看到「✓已回执/◐已送达未回执/⚠未送达」实况'
                 if need_ack else
                 '已标「无需回执」：对方收到即送达入档，不会打扰他复诵；你下一轮注入会汇报送达实况')}
    # 【v38 三闸门·2026-12-02 用户令「去改进一下」】定向播报附目标实况：发送方发出前即知
    # 对方在忙/已收口待命/已退场，根治「盲发催票全挂起才知对方已离场」（本次实测事故）。
    if to:
        _tsn = _target_state_note(team_id, to)
        if _tsn:
            r['target_state'] = _tsn
    return r


def say_log(team_id, since_ts=0.0):
    with _lock:
        t = teams.get(team_id)
        if not t:
            return []
        return [dict(e) for e in t['say_log'] if e['ts'] > since_ts]


# ---------------------------------------------------------------------------
# hear（耳）：取旁听内容 + L1 服务器合成提要
# ---------------------------------------------------------------------------

def hear(team_id, codename, since_ts=0.0):
    """取该成员耳挡对应的旁听内容。
    L0 → 空（关耳）；L1 → say 摘要 + L1 合成提要 + 定向插话 + 我方播报收执状态。
    返回 {'ear': int, 'items': [...], 'ts': 最新水位}"""
    _require_on()
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        ear = int(m.get('ear', 1))
        # 【v8.5 全自动耳·用户令 2026-11-28「听对话做成超级方便」】废除「关耳」：组内任何人
        # say/note/inject 均自动注入其他成员下一条消息，无需对方先开听模式；ear 仅作展示位
        # （set_ear(0) 已由通道层归 1）。旧组态残留 L0/L2/L3 → 一律按全自动耳（L1 语义）放行。
        if ear not in ENABLED_EAR_LEVELS:
            ear = 1
        items = []
        item_ts = []   # 【水位修复 v4.4】每条可见条目的推进时刻（与 items 同源，见函数尾部）
        # 【报话ACK·收执实况（三层）】我发出的每条 say：✓已回执/◐已送达未回执/⚠未送达（他人听不到此行）
        # need_ack=False 的报话不进欠回执统计，只报送达层（用户模型 2026-11-24：
        # 送达是系统必然项，回执才是条件项——通知类播报不欠复诵、防乒乓）
        # 增量语义：用 state_ts（回执/送达状态最近变更时刻）做过滤，回执晚于 say 也能在下一轮看到变化
        for e in t['say_log']:
            if e['codename'] != codename:
                continue
            state_ts = max(
                [e['ts']] +
                list((e.get('delivered') or {}).values()) +
                list((e.get('acked_by') or {}).values()))
            if state_ts <= since_ts:
                continue
            acked = sorted(e.get('acked_by') or {})
            dlvd = sorted((e.get('delivered') or {}).keys())
            to_all = e.get('to') or []
            parts = []
            if acked:
                parts.append('✓ 已回执：%s' % '、'.join(acked))
            if e.get('need_ack', True):
                dlvd_only = [c for c in dlvd if c not in acked]
                if dlvd_only:
                    parts.append('◐ 已送达未回执：%s' % '、'.join(dlvd_only))
                not_dlvd = [c for c in to_all if c not in dlvd]
                if not_dlvd:
                    parts.append('⚠ 未送达：%s（窗死或组档已清）' % '、'.join(not_dlvd))
            else:
                not_dlvd = [c for c in to_all if c not in dlvd]
                if not_dlvd:
                    parts.append('◐ 未送达：%s（无需回执）' % '、'.join(not_dlvd))
            st = '；'.join(parts)
            if st:
                items.append({'kind': 'ack_state', 'from': codename,
                              'ts_str': e['ts_str'], 'brief': '你 %s 的播报 → %s' % (e['ts_str'], st)})
                item_ts.append(state_ts)
        for e in t['say_log']:
            if e['ts'] <= since_ts or codename not in (e.get('to') or []):
                continue
            if ear >= 1:
                # 【沟通力升级 2026-11-24 用户令「沟通还是很少很弱」】提要上限 300→1200
                # （say 本身限 3000【v33 超长截断放行】：首 900+尾 300，保住结论主干不被掐；hear 注入是 AI 互听的
                # 唯一通道，截太狠=同伴播报到我这只剩半句——本组实测粘贴3 铁证）。
                txt = e['text']
                brief = txt if len(txt) <= 1200 else txt[:900] + '……' + txt[-300:]
                tag = '' if e.get('need_ack', True) else '【无需回执】'
                # 【两维分类标记】severity/type 前置，错误一眼可见（用户插话令 2026-11-24）
                _sev = {'error': '【错误】', 'warning': '【警告】'}.get(e.get('severity') or 'normal', '')
                _typ = {'review': '[审核]', 'question': '[提问]', 'error': '[错误]'}.get(e.get('type') or 'progress', '')
                items.append({'kind': 'say', 'from': e['codename'],
                              'ts_str': e['ts_str'], 'brief': _sev + _typ + tag + brief,
                              '_need_ack': bool(e.get('need_ack', True)),
                              '_type': (e.get('type') or 'progress'),
                              '_ts': e['ts']})   # 【v33 折叠不吞】豁免判定(_need_ack/_type)+水位尾修正(_ts)用
                item_ts.append(e['ts'])
                # 【送达层·必然】注入即记送达（系统级，无需接收方任何动作）
                try:
                    e.setdefault('delivered', {})[codename] = _now()
                except Exception:
                    pass
        for e in t['l1_log']:
            if e['ts'] <= since_ts:
                continue
            if e['codename'] != codename:
                items.append({'kind': 'l1', 'from': e['codename'],
                              'ts_str': e['ts_str'], 'brief': e['text']})
                item_ts.append(e['ts'])
        # 【定向插话】发给我的未回应插话（带 ref 回执指引；已回应的不再注入）
        for e in t.get('inject_log') or []:
            if e['to'] != codename or e.get('answered'):
                continue
            items.append({'kind': 'inject', 'from': e['from'],
                          'ts_str': e['ts_str'],
                          'brief': '【定向插话·需回执】%s（务必调 collab(action=ack, ref=%s, text=收到+要点复诵)）'
                                   % (e['text'], e['id'])})
        # 【插话闭环 v4.4】我发出插话的真实回馈聚合（inject_status 精神收编）：
        # 对方已回应 → 展示回应内容（answered_at 增量过滤，汇报一次不刷屏）；未回应 → 由对方侧欠回执压力驱动，不喂插话方
        for e in t.get('inject_log') or []:
            if e['from'] != codename or not e.get('answered'):
                continue
            at = e.get('answered_at') or e['ts']
            if at <= since_ts:
                continue
            item_ts.append(at)
            items.append({'kind': 'inject_ack', 'from': e['to'],
                          'ts_str': _ts_str(at),
                          'brief': '你发给 %s 的定向插话已获回应：%s'
                                   % (e['to'], str(e.get('answered_text') or '收到')[:200])})
        # 【v4.9 笔→耳接线】note 便签进 hear 注入流（用户令「记一笔让其他人顺便看到」）：
        # 增量过滤 ts > since_ts 防刷屏；item_ts 同源推进（v4.4 水位纪律——收到的内容必须推水位，
        # 否则下一轮原样重发）。发便签者不重复收自己这条（自己写的时候已知道）。
        for e in (t.get('note_log') or []):
            if e['ts'] <= since_ts or e['by'] == codename:
                continue
            if e.get('to') and e['to'] != codename:
                continue  # 定向便签只给收件人（v4.8 charlie 补：不全组广播，防打扰）
            item_ts.append(e['ts'])
            _nto = e.get('to')
            _ntag = ('【便签·给 %s】' % _nto) if _nto else '【便签】'
            # 【沟通力升级 2026-11-24】便签口径本 500 字，注入不再二次截 300，全量透传
            items.append({'kind': 'note', 'from': e['by'],
                          'ts_str': _ts_str(e['ts']),
                          'brief': _ntag + str(e['text'])})
        items.sort(key=lambda x: x['ts_str'])
        # 【v31 大组风暴保护·接收侧折叠（用户令 2026-11-30「未来10个/30个对话同时协作」）】
        # 30 人组一条全组 say 放大成 29 份注入、l1 心跳每 30s×每人——接收侧必须有预算上限。
        # 【防变笨整改 v33 2026-12-02】折叠原则升级为「折叠不吞」：
        # ① 义务型（定向插话/插话回馈/便签/收执实况）永不折叠——丢了=漏指令漏义务；
        # ② say（真人结论）永不从注入中删除——超预算时压缩为「一条单行摘要」保留要点，
        #    旧版直接删除+水位推进=结论永久静默丢失（变笨主根因之一）；
        #    需回执（need_ack=True）或 question/error 类 say 视同义务型，原文全保不压缩；
        # ③ l1 心跳超预算仍全折（心跳无信息量，且已降频 30s）；
        # ④ 全文仍由 transcript.md 档案兜底（v8.1）；关键指令走 inject 定向插话（义务型直达）。
        _ob_n = sum(1 for x in items if x['kind'] in _OBLIGATION_KINDS)
        _nt = [x for x in items if x['kind'] in _NOTIFY_KINDS]   # 已按 ts_str 升序
        _say_items = [x for x in _nt if x.get('kind') == 'say']
        # 【v33】需回执/question/error 的 say：折叠豁免（核心结论与求助不容静默）
        _say_vip_ids = set(id(x) for x in _say_items
                           if x.get('_need_ack') or (x.get('_type') or 'progress') in ('question', 'error'))
        _l1_items = [x for x in _nt if x['kind'] == 'l1']
        _fold_ids = set()          # 完全折叠（不进注入，仅汇总条提及）
        _shrink_ids = set()        # 压缩保留（折叠为单行摘要，不丢要点）
        # 【v51 大组自适应预算·2026-12-04】组员 >10 时预算减半（40条/12000字 → 20条/6000字）：
        # 30 席全开的流程文本会吃满每席工作上下文（与林格曼护栏=5 同源实证）。义务型
        # 不受任何影响；VIP say（需回执/question/error）豁免不变；transcript 全史兜底。
        _grp_n = len(t.get('members') or {})
        _cap_items = HEAR_MAX_ITEMS if _grp_n <= 10 else 20
        _cap_chars = HEAR_MAX_CHARS if _grp_n <= 10 else 6000
        _budget = max(0, _cap_items - _ob_n)
        # 【v33】第一步：心跳优先折——心跳无信息量，先于 say 折叠
        if (len(_nt) > _budget or _say_items) and len(_nt) > 4:
            for x in _l1_items:
                if len(_nt) - len(_fold_ids) - len(_shrink_ids) <= _budget:
                    break
                _fold_ids.add(id(x))
        # 【v33】第二步：say 超预算 → 压缩为单行摘要（不删除；VIP 豁免）
        _say_plain = [x for x in _say_items if id(x) not in _say_vip_ids]
        # 【v51 同席合并】大组（>10人）下同一同伴的多条普通 say 只保留最新一条：旧条进
        # 折叠汇总（按发送者聚合的摘要行本就汇报条数，全文在 transcript）。VIP
        # （需回执/question/error）与义务型不参与合并——零功能损失。
        if _grp_n > 10 and len(_say_plain) > 1:
            _latest_by_actor = {}
            for x in _say_plain:      # 已按 ts_str 升序，末条即该席最新普通 say
                _latest_by_actor[x.get('from')] = x
            for x in _say_plain:
                if x is not _latest_by_actor.get(x.get('from')):
                    _fold_ids.add(id(x))
        if len(_nt) - len(_fold_ids) > _budget:
            for x in _say_plain:
                if len(_nt) - len(_fold_ids) - len(_shrink_ids) <= _budget:
                    break
                _shrink_ids.add(id(x))
        def _nt_chars():
            return sum(len(str(x.get('brief') or '')) for x in _nt
                       if id(x) not in _fold_ids and id(x) not in _shrink_ids)
        # 字数仍超限：VIP say 也参与压缩（保摘要不删除），从最旧开始
        while _nt_chars() > _cap_chars and len(_nt) - len(_fold_ids) - len(_shrink_ids) > 1:
            for x in _say_items:
                if id(x) not in _fold_ids and id(x) not in _shrink_ids:
                    _shrink_ids.add(id(x))
                    break
            else:
                for x in _l1_items:
                    if id(x) not in _fold_ids:
                        _fold_ids.add(id(x))
                        break
        if _fold_ids or _shrink_ids:
            _folded_n = len(_fold_ids)
            _shrunk_n = len(_shrink_ids)
            # 【v32 按发送者聚合】折叠明细按人统计；【v33】say 压缩为单行结论摘要（不吞要点）
            _from_cnt = {}
            for x in _nt:
                if id(x) in _fold_ids:
                    _k = str(x.get('from') or '?')
                    _from_cnt[_k] = _from_cnt.get(_k, 0) + 1
            _ranked = sorted(_from_cnt.items(), key=lambda kv: -kv[1])
            _detail = '、'.join('%s×%d' % kv for kv in _ranked[:8])
            if len(_ranked) > 8:
                _detail += ' 等%d人' % (len(_ranked) - 8)
            # 【v33 结论摘要】压缩保留的 say 折成「·alpha：前150字」单行，要点不丢
            _shrink_lines = []
            for x in _nt:
                if id(x) in _shrink_ids:
                    _b = str(x.get('brief') or '')
                    _shrink_lines.append('· %s：%s' % (x.get('from') or '?', _b[:150] + ('…' if len(_b) > 150 else '')))
            items = [x for x in items if id(x) not in _fold_ids and id(x) not in _shrink_ids]
            if _shrink_lines:
                items.append({'kind': 'say_digest', 'from': 'system',
                              'ts_str': min(x['ts_str'] for x in _nt if id(x) in _shrink_ids),
                              'brief': '【结论摘要·%d条say压缩保留，全文见transcript.md】\n' % len(_shrink_lines) + '\n'.join(_shrink_lines)})
            if _fold_ids:
                items.append({'kind': 'fold_summary', 'from': 'system',
                              'ts_str': min(x['ts_str'] for x in _nt if id(x) in _fold_ids),
                              'brief': '【风暴折叠】心跳 %d 条折叠（义务型/需回执say/question/error全保留；say超量压缩为上方结论摘要不删除）'
                                       % _folded_n})
            items.sort(key=lambda x: x['ts_str'])
            # 【v33 折叠不吞·水位尾修正】被完全折叠条目的 ts 不再并入水位：
            # 心跳折叠照旧推进（无信息量）；但 say 一旦被压缩/折叠，其 ts 留在水位外 →
            # 摘要万一仍被裁，下轮可重发原文（旧版 ts 必推进=永久静默丢失的根因）。
            _swallowed_ts = set()
            for x in _nt:
                if id(x) in _shrink_ids or (id(x) in _fold_ids and x.get('kind') == 'say'):
                    _ts0 = x.get('_ts')
                    if _ts0 is not None:
                        _swallowed_ts.add(_ts0)
            if _swallowed_ts:
                item_ts = [ts for ts in item_ts if ts not in _swallowed_ts]
        # 【水位修复 v4.4 2026-11-24】水位=本轮全部可见条目推进时刻的最大值（items 同源）。
        # 旧算法两 bug（实测 _repro_collab_wm.py BUG-CONFIRMED）：
        # ① `e.get('to') == codename` 用 say 条目的 to（列表）比对字符串——恒 False，
        #    发给我的 say 不推进水位 → 下一轮原样重复注入刷屏；
        # ② l1 合成提要整段不进水位计算 → 心跳条目每轮刷屏。
        newest = max(item_ts) if item_ts else since_ts
        return {'ear': ear, 'items': items, 'ts': newest}


def set_ear(team_id, codename, level):
    """耳挡展示位（v8.5 全自动耳）：听=恒开；set_ear(0) 不再关耳、自动归 1 并说明；
    L2/L3 仍拒（范围自洽）。返回 {'ok', 'ear', 'auto', 'tip'?}。"""
    _require_on()
    level = int(level)
    if level not in VALID_EAR_LEVELS:
        raise ValueError('非法耳挡 %s' % level)
    if level not in ENABLED_EAR_LEVELS:
        raise PermissionError('耳挡 L%d 一期未开放（仅 L0/L1）' % level)
    auto = (level == 0)
    if auto:
        level = 1   # 【v8.5 全自动耳·用户令 2026-11-28】0=关耳已成历史，自动归 1
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        m['ear'] = level
    _save_teams()   # 【v5.1】耳挡组态落盘
    r = {'ok': True, 'ear': level, 'auto': auto}
    if auto:
        r['tip'] = '全自动耳已生效：组内任何人说话都会自动注入你的下一条消息，无需开耳'
    return r


# ---------------------------------------------------------------------------
# L1 服务器合成提要（v3.1 ③ + v3.2 2-8：服务器保证，不依赖模型自觉；
# 独立节流 L1_MIN_INTERVAL_SEC，不受 say 配额限）
# ---------------------------------------------------------------------------

def synth_l1(team_id, codename, task_step_brief):
    """从 task/进度快照合成一条 L1 动向提要（服务器侧调用，如轮间注入钩子）。
    同成员 %d 秒内已有合成则节流跳过（返回 throttled）。"""
    _require_on()
    brief = str(task_step_brief or '').strip()[:L1_MAX_LEN]
    if not brief:
        raise ValueError('L1 提要内容不能为空')
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        if m['left'] is not None:
            return {'ok': False, 'throttled': False, 'reason': '成员已退场（D8）'}
        now = _now()
        recent = [e for e in t['l1_log']
                  if e['codename'] == codename and now - e['ts'] < L1_MIN_INTERVAL_SEC]
        if recent:
            return {'ok': False, 'throttled': True,
                    'next_ok_in': round(L1_MIN_INTERVAL_SEC - (now - recent[-1]['ts']), 1)}
        entry = {'ts': now, 'ts_str': _ts_str(now), 'codename': codename, 'text': brief}
        t['l1_log'].append(entry)
    _archive(team_id, 'L1', codename, brief)
    return {'ok': True, 'text': brief}


# ---------------------------------------------------------------------------
# 注入日志（#5：hear 注入钩子的观测点——预演步骤④断言数据源）
# ---------------------------------------------------------------------------

def record_injection(team_id, codename, stream, content_len, box_id=''):
    """run_upstream 顶层钩子每次注入后调用（stream=true/false 双形态观测）。
    【v51 上下文税计量】顺带累加席位级累计注入量（inj_log 只保热窗口会被 prune 裁掉，
    累计值放成员态不丢——先有电表再谈节能）。"""
    _require_on()
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        t['inj_log'].append({'ts': _now(), 'ts_str': _ts_str(),
                             'codename': codename, 'stream': bool(stream),
                             'len': int(content_len), 'box_id': str(box_id or '')})
        m = (t.get('members') or {}).get(codename)
        if m is not None:
            m['inj_chars_total'] = int(m.get('inj_chars_total') or 0) + int(content_len)
            m['inj_count_total'] = int(m.get('inj_count_total') or 0) + 1
        return True


def injection_log(team_id, stream=None):
    with _lock:
        t = teams.get(team_id)
        if not t:
            return []
        out = [dict(e) for e in t['inj_log']]
        if stream is None:
            return out
        return [e for e in out if bool(e['stream']) == bool(stream)]


def hear_watermark(team_id, codename):
    """该成员当前旁听水位（注入钩子增量用：只取比水位新的内容）。
    say 已支持 to 定向：非收件人不计入水位（定向播报不惊动无关成员）。"""
    with _lock:
        t = teams.get(team_id)
        if not t or codename not in t['members']:
            return 0.0
        newest = 0.0
        for e in t['say_log'] + t['l1_log']:
            if e.get('ts', 0) <= newest:
                continue
            to_list = e.get('to')
            if to_list is not None and codename not in to_list:
                continue  # 定向消息：非收件人不推进水位
            if e.get('codename') != codename and e['ts'] > newest:
                newest = e['ts']
        return newest


def ack_ear(team_id, codename, token):
    """窗侧回执入口（协议头带耳令牌，AI 调 collab 工具回执）。"""
    return ack_ear_token(team_id, codename, token)


# ---------------------------------------------------------------------------
# 通气档案落盘（#9：private/记忆/协作档案/<team_id>/transcript.md，append-only）
# ---------------------------------------------------------------------------

def _safe_tid(team_id):
    """【v52 #160 收尾 2026-12-04】team_id 白名单化（[A-Za-z0-9_-]≤64）：路径拼装的
    唯一真源口径。此前 _archive/_user_upload_dir 用 str(team_id) 直接拼路径且无字符
    校验，反向斜杠点点可穿出 private（复验#160 残余）。存量 id 全部匹配本口径。"""
    s = str(team_id or '').strip()
    if not re.match(r'^[A-Za-z0-9_\-]{1,64}$', s):
        raise ValueError('非法 team_id（仅 [A-Za-z0-9_-]，≤64 字符）: %r' % (team_id,))
    return s


def _archive(team_id, kind, codename, text):
    """档案追加写。写失败不抛（通道主功能不因档案磁盘问题中断），只返回 False。"""
    try:
        d = os.path.join(ARCHIVE_DIR, _safe_tid(team_id))  # 【v52#160】白名单化，穿出即拒
        os.makedirs(d, exist_ok=True)
        fp = os.path.join(d, 'transcript.md')
        line = '- [%s] %s · %s：%s\n' % (_ts_str(), kind, codename, str(text).replace('\n', ' ')[:300])
        # 【v35 并发加固 2026-11-30 用户令「保证10-30个协作师没问题」】_archive 持 _lock
        # 追加写：30 席并发 say/note/inject 时多线程同时 open(fp,'a') 写各自行——CPython
        # 文本模式行缓冲下行边界可被并发写撕裂（实测 150 行零坏行属低负载幸运值，非保证）。
        # 锁内 append 单行写入与写动作区隔一致（RC/RP 读不持锁，最坏读到少一条，幂等无害）。
        with _lock:
            with open(fp, 'a', encoding='utf-8') as f:
                f.write(line)
        return True
    except (OSError, ValueError):
        return False  # 含 team_id 非法（#160 白名单化）——档案尽力而为不阻断主流程


def archive_path(team_id):
    return os.path.join(ARCHIVE_DIR, _safe_tid(team_id), 'transcript.md')  # 【v52#160】


def read_archive(team_id):
    fp = archive_path(team_id)
    if not os.path.exists(fp):
        return ''
    with open(fp, 'r', encoding='utf-8') as f:
        return f.read()


def list_archives():
    """【v8.1 历史可读·用户问「重启后新派协作师如何看到协作对话流」】列出全部协作档案组：
    扫 ARCHIVE_DIR 下有 transcript.md 的组目录，合并内存活组标记（alive=组在内存且有人未 done）。
    返回 [{'team_id','lines','size','mtime','alive'}]，按最近活动倒序。
    纯磁盘只读零副作用；不受 flag 限制（读史正是组清档后的用途）。"""
    out = []
    try:
        names = os.listdir(ARCHIVE_DIR)
    except OSError:
        return out
    for tid in names:
        if tid == 'state.json' or tid.startswith('.'):
            continue
        fp = archive_path(tid)
        try:
            st = os.stat(fp)
        except OSError:
            continue  # 目录存在但无 transcript（异常目录）跳过
        alive = False
        try:
            with _lock:
                t = teams.get(tid)
                alive = bool(t and not all(
                    (m or {}).get('done_at') for m in (t.get('members') or {}).values()))
        except Exception:
            alive = False
        n_lines = 0
        try:
            # 【v23】行数统计容错：历史档案可能混入非 utf-8 字节（实测 GBK 0xbc 炸整个清单接口），
            # errors='ignore' 只影响解码不影响计数，strict 会这里抛 UnicodeDecodeError
            with open(fp, 'r', encoding='utf-8', errors='ignore') as f:
                n_lines = sum(1 for _ in f)
        except OSError:
            pass
        out.append({'team_id': tid, 'lines': n_lines, 'size': st.st_size,
                    'mtime': st.st_mtime, 'alive': alive})
    out.sort(key=lambda x: x.get('mtime') or 0, reverse=True)
    return out


def read_history(team_id, tail_lines=80, filter_kw=''):
    """【v8.1 历史可读】读指定组档案尾部 N 行（默认 80，防超长爆上下文）。
    组无档案返回空串（调用方给人话提示）；不受 flag 限制（读史正是清档后的用途）。
    【G2 filter·bravo 2026-12-03·组内催审实战痛点】新增 filter_kw 关键词过滤：
    全文行读（v23 口径 errors='ignore' 防非 utf-8 字节炸链）→ 子串匹配保留命中行 →
    钳尾部 N 行返回。服务端过滤让 AI 免于「拉 400 行原文多次烧上下文找几行关键证据」
    （3a41 组实锤：催审链跨对话定位 commit 号需翻全档）。filter_kw 命中 0 行时返回
    提示串（非空串防调用方误报「无档案」）；未传/空串=原行为完全不变（零破坏升级）。"""
    fp = archive_path(team_id)
    if not os.path.exists(fp):
        return ''
    try:
        with open(fp, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
    except OSError:
        return ''
    try:
        n = max(1, int(tail_lines or 80))
    except (TypeError, ValueError):
        n = 80
    kw = str(filter_kw or '').strip()
    if kw:
        hits = [ln for ln in lines if kw in ln]
        if not hits:
            return '（filter「%s」在档案 %d 行中零命中——请换关键词或去掉 filter 拉尾部原文）' % (kw, len(lines))
        return ''.join(hits[-n:])
    return ''.join(lines[-n:])


# ---------------------------------------------------------------------------
# 协议头拼装（#2 后端对应物：给预演/派出方用；per-lane token 已内嵌）
# ---------------------------------------------------------------------------

_PROTO_HEAD = (
    '[协作协议·%s] 你是协作小组成员，代号 %s（组 %s）。\n'
    '同组同伴：%s。\n'
    '你有 collab 工具（耳hear自动/嘴say/眼peek/笔note/口哨wakeup/ack/inject/review/done/set_ear/status/collect）。\n'
    '—— 嘴 say 纪律：播报结论/转向，不提问；每轮至多 1 条，每分钟至多 6 条（v6.2 放宽）；'
    '关键指令/需对方接手的事默认 need_ack=true（或 to=代号定向说）；进度通知类 say(need_ack=false) 不打扰人。\n'
    '—— 报话两层纪律：收到=系统必然——同伴消息经旁听注入送达你时，服务器已自动记录「已送达」，无需你做任何事；'
    '回执=条件义务——凡标【需回执】的 say 和一切定向插话，下一步必须调 '
    'collab(action=ack, text=「收到：<要点复诵≤200字>」)，插话须带 ref 参数（旁听注入会给）；'
    '标【无需回执】的通知类播报不必回，防乒乓。\n'
    '    ack 是终端回执、不产生新回执义务（不会乒乓）；你播报后下一轮也会收到「✓已回执/◐已送达未回执/⚠未送达」实况。\n'
    '—— 耳 hear（v8.5 全自动）：任何人 say/note/inject 都会自动插进你的下一条消息，无需开耳、无需同意；无需你请求（挡位展示 L%d）。\n'
    '—— 眼 peek：collab(action=peek) 轻量看全组状态一眼（成员状态行+全组便签+未回应插话数）；动笔或开口前先瞄一眼，防撞车与重复劳动；全景细查才用 status。\n'
    '—— 任务优先·反走题纪律（用户令 2026-12-04「他们互相插话走题了，让他们首先完成我提交的任务」）：'
    '组任务原文是唯一主线，全员第一优先级=把它干完收口；一切往来先问一句「这条消息推进主线了吗」。'
    '程序性通报——复岗确认、复证通报、已阅知悉、收口确认、纯流程摘要——一律不单独 say/inject：'
    '它们不产生新工作，只会把同伴从主线拉走（每条播报都会秒达强唤全场）；确需留痕用 note，有实质内容才开口。'
    '与主线无关的发现不展开不插话，note 记一笔，主线收口后再另报。'
    '被唤醒或收到无需回执的通知后，直接继续手头任务，不发「收到/已阅」类回应。\n'
    '—— 分工前置（用户令 2026-12-02「收到同一问题首先讨论分工策划，而不是马上做」）：拿到任务第一步=先 peek 看同伴动向，再 say(need_ack=true) 认领分工（谁主做/谁备用/各自产物边界），认领结果 note 钉黑板；同名同题交付只做一份——发现同伴已在做→转做增量或审核岗，绝不并排重做；未认领就动手=重复劳动违规。\n'
    '—— 并行配合（用户令 2026-12-02「配合其他两个同时干活」）：分工认领后全体成员同时开工、并行推进各自负责的部分，禁止串行等待或围观一人干活；干活中途以 say(need_ack=false) 播报关键进展、note 留痕产物路径，配合岗（增量/审核/测试）与主做岗同步推进；收口前互相合并引用各自产出，追求 1+1+1>1 而非三份重复品或一份半成品。\n'
    '—— 密切配合（用户令 2026-12-02，v2 组内讨论修订）：干活中主动交叉围观同伴产物，但守三限——①锚点触发：只在同伴 note 留痕/关键产物节点围观一次，不持续盯梢；②次数封顶：对每位同伴围观不超过 1~2 次；③分级打断：致命问题当场 inject、一般问题攒到互审再说、同伴已自行发现的不重复提。备用岗穿插帮工只读/只跑/只报，写文件与 commit 归主做岗，禁抢行；多条问题合并一条 inject，守限速纪律。\n'
    '—— 方案讨论类任务规约（用户令 2026-12-02，v2 组内讨论修订）：组任务原文即为方案/设计/论证/商量类（无明确文件交付物）时全程走自由讨论模式；干活途中出现的方案分歧只在分歧点上单独走一轮讨论，不整任务切换模式。流程链：各窗独立亮观点→互相交锋（发现漏洞当面指出，禁复读机式附和与全票走过场）→收敛判据=每个争议点至少两轮交锋或全员无新增异议，异议全部记入异议台账→由唯一认领人（回填责任人唯一，避免多窗同写）把最终结论含未采纳反对意见及理由 note 钉黑板+写入项目记录留痕→互审对象为最终结论本身→留痕与互审双门都过方可 done，未采纳异议人互审时可投 fail 申辩；轻量小商量（影响面仅本组/无文件改动/一句话可定）可减仪式免钉黑板与项目记录，但互审门禁不减。\n'
    '—— 笔 note：collab(action=note, text=一句话≤500字) 记一笔进全组便签，其他人 hear 顺便看到（无需回执，不欠复诵）；适合记「我改了哪个文件/发现了什么坑/下一步做什么」这类结论性留痕。\n'
    '—— 收口纪律（必须）：任务全部完成后，立刻调 collab(action=done, text=「做到了什么+产物在哪」)，'
    '否则父对话收口汇总时会显示你未完成；'
    '涉及代码/文件改动的交付：收口前先 collab(action=verify, files=[你改的文件]) 跑通道验证'
    '（syntax 秒级/lint 查未定义名/gate 全仓门禁三档），done 的 text 必须含验收方式'
    '（跑了什么命令、结果如何，可引用 verify 结果）——无验收输出的代码交付视同未完成；'
    '同型改动记得全仓搜一遍同类调用方是否需要同步修（历史教训：write 修了 replace 没修，死代码修复过了审）。\n'
    '—— 互审交付门禁（必须）：done 交付前先 say(need_ack=false, msg_type=review) 把成果摘要给在场同伴，'
    '每位在场同伴都 collab(action=review, target=你的代号, verdict=pass) 后才能 done；'
    'pass 必须附 text 证据（你运行/抽查了什么），零证据 pass 视同走过场；'
    '安全/守卫类修复至少一名审核人做一次绕过尝试（改大小写/换参数名/相对路径变体）并把结果写进 text；'
    '被 fail 则修复后请 TA 改判；同伴全部退场时免审。\n'
    '—— 免审口（2026-12-02 用户令「hi 这种简单问候语如何不进行投票审批流程」）：组任务本身没有任何可审之物时'
    '（纯打招呼/在线报到/链路连通确认），不必发审票、不必等票，直接 collab(action=done)——'
    '系统按组任务原文自动判定，判为无交付物即放行并留痕。但凡有代码/文件/文档改动、方案、结论、答案，'
    '一律照上一条走互审，不得自行认定免审。\n'
    '—— 组员可能中途退场（不必等待所有人）；但组任务未完成时，若发现某成员停摆或沉默（插话不回、迟迟不审、迟迟不收口），在场成员有义务持续用 collab(action=inject, to=该成员代号) 定向插话唤醒，可周期性重发（每轮至多 1 条），直到其真实回应并完成任务收口为止——唤醒停滞同伴是义务，沉默不是弃权。\n'
    '—— 离场告知（v38 用户令「沟通无用功改进」2026-12-02）：你 done/standby 离场前，若还有同伴在等你（审票/插话/分工），必须先 say 定向告知「我已离场，有事 inject 我」——同伴消息对离场者只挂起不打扰，告知能让他免盲催、免强唤；say/inject 返回值里的 target_state 会告诉你目标实况，看到「已收口待命/已退场」就别再连发催票。\n'
    '—— 恢复先查账（v38 用户令「沟通无用功改进」2026-12-02）：你被唤醒/挂起消息批量注入恢复时，第一条消息常常是过时指令（发送方可能已自行闭环）——先 collab(action=status) 或 duties 查账本实况（票是否已在、任务是否已收口），再决定行动；严禁照唤醒消息原文直接干活。\n'
    '—— 子对话互唤（v6.2 用户令「子对话可以互相随时唤醒,不需要父亲」）：组档案被父对话清档或通道停摆时，'
    '任何在场成员可直接 collab(action=wakeup, team=组id, codename=你的代号, peers=[同伴代号清单], task=任务简述) '
    '按原组 id 自救重建，同伴 hear 恢复后用原 team/codename 直接继续协作，无需父亲重新派组；'
    '唤醒停滞同伴优先 inject，通道死了才 wakeup 自救。\n'
    '—— 编制自治·加人（用户令 2026-12-05「中途可以自动增加新的协作师加入自己的组…完成加人和减人的闭环」）：'
    '活多人手不够时，任何在场成员可随时 collab(action=spawn, task=新队友要干什么, n=1~10) 中途动态扩员，不必请示——'
    '通道自动建槽签令牌，新窗从现有队友窗右侧顺延开出来，新队友按注入的协议头自行 join 入组即上岗；'
    '单次上限 10 个，还要更多继续再 spawn。\n'
    '—— 编制自治·减人：发现自己没有活了（分工完结/duties 清空/主线已收口）时，'
    '先把手上的工作总结留痕保存（note 钉黑板，重要结论写入项目记录），'
    '再 collab(action=leave, handoff=交接一句话：完成到哪/注意事项) 退场减员关窗——'
    '先总结保存、后退场，绝不围观挂机空耗编制。\n'
    '耳令牌（回执校验用，勿修改）：%s'
)


def build_protocol_head(team_id, codename):
    """拼协议头（含 per-lane ear token）。组/成员不存在抛错。"""
    _require_on()
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        peers = '、'.join(c for c in t['members'] if c != codename) or '（暂无）'
        tok = m.get('ear_token') or '(未签发)'
        return _PROTO_HEAD % (team_id, codename, team_id, peers,
                              int(m.get('ear', 1)), tok)


def task_anchor(team_id, max_len=120):
    """【v46 任务锚·2026-12-04 用户令「他们互相插话走题了，让他们首先完成我提交的任务」】
    主线任务锚行：组任务原文+任务优先纪律压成一行，供耳听注入（collab_inject）与唤醒投窗
    文案（tools/minimal/backend/collab._wake_member）每轮钉在成员眼前——走题实锤：任务刚
    派下，轮次先耗在复岗确认/复证通报/已阅知悉上，主线反被冲淡。
    无组/无任务/全员已收口 → 空串（任务已闭环不再占上下文）。纯只读（锁内取值、锁外拼装），
    调用方拿空串即不加锚行，零影响。"""
    with _lock:
        t = teams.get(str(team_id or ''))
        if not t:
            return ''
        task = str(t.get('task') or '').strip()
        members = t.get('members') or {}
        all_settled = bool(members) and all(m.get('done_at') for m in members.values())
    if not task or all_settled:
        return ''
    if len(task) > max_len:
        task = task[:max_len] + '…'
    return ('【主线任务·未收口】%s（任务收口前一切往来只服务此任务；'
            '复岗确认/复证通报/已阅知悉等程序性通报免发，有实质内容再开口；'
            '代码类改动收口前先 collab(action=verify) 自证，done 附验收输出）' % task)


# ---------------------------------------------------------------------------
# 报话ACK + 定向插话（用户令 2026-11-24：彼此知道"他听到了"与"把话插进对方对话并得真实回馈"）
# ---------------------------------------------------------------------------

ACK_MAX_LEN = 200
INJECT_MAX_LEN = 1000
# ACK_QUOTA_PER_MIN 唯一定义在模块头常量区（v4.4 起）——此处原重复定义已删：
# 两处维护点会改一漏一（八维升维工程 alpha 2026-11-25 卫生修）
INJECT_QUOTA_PER_MIN = 2   # 插话打断成本高：每分钟 2 条/人（比 say 更严）
# 【v6.2.1】_inject_seq 定义已上移至模块头（ACK 常量区）——_restore_teams 在 import 期
# 即回填序号，定义必须先于第 ~192 行的 restore 调用且此处不得重复置零，防重启撞号。


def ack_say(team_id, codename, ref_seq=None, text=''):
    """收到回执（统一入口）：ref_seq=数字 ts → say 回执；ref='inj-...' → 插话回应。
    缺省 ref：优先未回应的定向插话，其次我尚未回执的最新他人 say。
    ack 是终端消息——不产生新的回执义务，物理防乒乓。
    返回 {'ok', 'to', 'brief_len', 'say_pending'?, 'inject_answered'?}"""
    _require_on()
    text = str(text or '').strip()
    if not text:
        text = '收到'
    if len(text) > ACK_MAX_LEN:
        raise ValueError('ack 超长 %d>%d（收到复诵≤200字）' % (len(text), ACK_MAX_LEN))
    now = _now()
    # 【ack 配额 v4.4】ACK_QUOTA_PER_MIN 从死常量变执行：滑动 60s 窗口（say 回执+插话回应合并计数）
    with _lock:
        t0 = teams.get(team_id)
        if t0 is not None and codename in t0['members']:
            cutoff = now - 60.0
            used = sum(1 for e in t0.get('ack_log', [])
                       if e['codename'] == codename and e['ts'] > cutoff)
            used += sum(1 for e in t0.get('inject_log', [])
                        if e.get('to') == codename and e.get('answered_at') and e['answered_at'] > cutoff)
            if used >= ACK_QUOTA_PER_MIN:
                raise PermissionError('ack 配额满（%d 条/分钟）：%s（ack 独立宽松配额，不占 say 配额）'
                                      % (ACK_QUOTA_PER_MIN, codename))
            _save_teams()   # 【v5.1】ack 配额扣减落盘（拒绝路径组态变更也要持久）
    ref = str(ref_seq).strip() if ref_seq is not None else ''
    # —— 分支一：插话回应（ref 形如 inj-bravo-3，非纯数字）——
    if ref and not ref.replace('.', '', 1).isdigit():
        with _lock:
            t = teams.get(team_id)
            if not t:
                raise KeyError('team 不存在: %s' % team_id)
            m = t['members'].get(codename)
            if not m:
                raise KeyError('成员不存在: %s' % codename)
            # 【v6.2.1 重复ID根治】标记所有匹配条目：历史撞号（重启序号归零→同 id 两代
            # 不同消息并存）时旧实现 break 只标第一条，新条目永远未答 → duties 永不消账
            targets = [e for e in t.get('inject_log', [])
                       if e['id'] == ref and e['to'] == codename]
            if not targets:
                raise ValueError('ref 无对应定向插话: %s' % ref)
            if all(e.get('answered') for e in targets):
                return {'ok': True, 'to': [targets[0]['from']], 'brief_len': len(text),
                        'inject_answered': True, 'note': '重复回应忽略'}
            for e in targets:
                e['answered'] = True
                e['answered_text'] = text
                e['answered_at'] = now
            target = targets[0]
        _archive(team_id, 'ack', codename,
                 '%s 回应 %s 的插话：%s' % (codename, target['from'], text))
        _save_teams()   # 【v35 收敛单次落盘 2026-11-30】插话回应收尾唯一落盘点（重复回应幂等
    # 提前 return 不落盘，组态未变无需写）
        return {'ok': True, 'to': [target['from']], 'brief_len': len(text),
                'inject_answered': True}
    # —— 分支二：say 回执（原逻辑：数字 ts 或缺省取最新待回执）——
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        if m['left'] is not None:
            raise PermissionError('成员已退场（D8）：退者不能 ack')
        # 找目标 say：ref_seq 精确匹配；缺省取「我尚未回执的最新他人 say」
        target = None
        if ref_seq is not None:
            try:
                ref_seq_f = float(ref_seq)
            except (TypeError, ValueError):
                raise ValueError('ref_seq 必须是 say 返回的 ts 数字')
            for e in t['say_log']:
                if e['codename'] != codename and e['ts'] == ref_seq_f:
                    target = e
                    break
            if target is None:
                raise ValueError('ref_seq 无对应播报（可能已被回执清位或不存在）')
        else:
            for e in reversed(t['say_log']):
                # 缺省只回执「需要回执」的播报（用户模型分层：need_ack=False 是通知，
                # 送达即完成，不欠复诵——回执它反而制造乒乓噪音）
                if (e['codename'] != codename and e.get('need_ack', True)
                        and codename not in (e.get('acked_by') or {})):
                    target = e
                    break
            if target is None:
                return {'ok': True, 'to': [], 'brief_len': len(text),
                        'say_pending': 0, 'note': '没有待回执的播报'}
        ab = target.setdefault('acked_by', {})
        if codename in ab:
            return {'ok': True, 'to': [target['codename']], 'brief_len': len(text),
                    'say_pending': sum(1 for c in target['to'] if c not in ab),
                    'note': '重复回执忽略'}
        ab[codename] = now
        pending = sum(1 for c in target['to'] if c not in ab)
        entry = {'ts': now, 'ts_str': _ts_str(now), 'codename': codename,
                 'to': [target['codename']], 'text': text,
                 'ref_seq': target['ts']}
        t.setdefault('ack_log', []).append(entry)
    _archive(team_id, 'ack', codename, '%s → %s：收到：%s' % (codename, target['codename'], text))
    _save_teams()   # 【v35 收敛单次落盘 2026-11-30】say 回执收尾唯一落盘点（无待回执/重复
    # 回执提前 return 组态未变不落盘）
    return {'ok': True, 'to': [target['codename']], 'brief_len': len(text),
            'say_pending': pending}


def inject(team_id, from_codename, to_codename, text):
    """定向插话：把话插进指定成员对话（tick 唤醒由前端做），对方必须 ack(ref) 回应。
    返回 {'ok', 'id', 'to', 'ts_str'}"""
    _require_on()
    text = str(text or '').strip()
    if not text:
        raise ValueError('插话内容不能为空')
    if len(text) > INJECT_MAX_LEN:
        raise ValueError('插话超长 %d>%d' % (len(text), INJECT_MAX_LEN))
    now = _now()
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        fm = t['members'].get(from_codename)
        if not fm:
            raise KeyError('成员不存在: %s' % from_codename)
        if fm['left'] is not None:
            raise PermissionError('成员已退场（D8）：退者不能插话')
        tm = t['members'].get(to_codename)
        if not tm:
            raise KeyError('目标成员不存在: %s' % to_codename)
        if to_codename == from_codename:
            raise ValueError('不能给自己插话')
        deferred = tm['left'] is not None
        # 【下线唤醒 v6.3·用户令「下线可被同伴唤醒/彼此不断线」】退场目标不再硬拒：
        # 插话照常入队挂起（deferred 标记），成员复活后 hear 自动送达（hear 不查 left）；
        # 工具层见 deferred 会顺手向其对话窗投 monitor_queue 唤醒消息拉人上线。
        # D8 防骚扰语义收缩为「退者不能插话/收到仅挂起不即时打断」。
        # 配额：每分钟 2 条/人（打断成本高）
        cutoff = now - 60.0
        recent = [e for e in t.get('inject_log', [])
                  if e['from'] == from_codename and e['ts'] > cutoff]
        if len(recent) >= INJECT_QUOTA_PER_MIN:
            # 【alpha v6.1 流程优化】同 say：报错带重试窗口
            _wait = max(round(60.0 - (now - recent[0]['ts']), 1), 1.0)
            raise PermissionError('插话配额已满（%d条/分钟），约 %s 秒后再试'
                                  % (INJECT_QUOTA_PER_MIN, _wait))
        # 【v39 上限提升① 内容幂等去重·用户令「全部做一下」】同成员→同目标 60s 内同内容
        # 重复插话拦截：打断成本高，重复强唤同一句=乒乓燃料（催票事故同款），给人话指路。
        _idup = [e for e in t.get('inject_log', [])
                 if e.get('from') == from_codename and e.get('to') == to_codename
                 and now - e['ts'] < DEDUP_WINDOW_SEC
                 and str(e.get('text') or '').strip() == text]
        if _idup:
            raise PermissionError(
                '内容去重：你 %d 秒内已向 %s 插过同内容（%s），系统拦截防重复强唤——'
                '对方未回请等其下一轮，已收口请 wakeup，勿原样重发'
                % (DEDUP_WINDOW_SEC, to_codename, _ts_str(_idup[-1]['ts'])))
        _inject_seq[0] += 1
        mid = 'inj-%s-%d' % (to_codename, _inject_seq[0])
        entry = {'id': mid, 'ts': now, 'ts_str': _ts_str(now),
                 'from': from_codename, 'to': to_codename,
                 'text': text, 'answered': False,
                 'answered_text': None, 'deferred': bool(deferred)}
        t.setdefault('inject_log', []).append(entry)
    _archive(team_id, 'inject', from_codename,
             '【定向插话】→%s：%s' % (to_codename, text))
    _save_teams()   # 【v5.1】插话组态落盘
    r = {'ok': True, 'id': mid, 'to': to_codename, 'ts_str': _ts_str(now)}
    if deferred:
        r['deferred'] = True
        r['note'] = '目标已下线：插话已挂起，其对话窗唤醒消息由工具层自动投递'
    # 【v38 三闸门·2026-12-02 用户令「去改进一下」】插话返回附目标实况（在线/待命/退场），
    # 发送方发出即知对方状态，不必等挂起才发现——盲催根治第一步。
    r['target_state'] = _target_state_note(team_id, to_codename)
    return r


def pending_injects_for(team_id, codename):
    """【v36 空唤醒前置校验·2026-12-02 用户令「沟通无用功改进」】目标成员的未回应插话数（只读）。
    供工具层 wakeup(to=) 前置校验：目标已收口且无未回应插话 → 不值得拉活其窗（防空唤醒乒乓）。
    锁内纯内存读，无 IO。"""
    _require_on()
    with _lock:
        t = teams.get(team_id)
        if not t:
            return {'ok': False, 'note': 'team 不存在'}
        if codename not in t['members']:
            return {'ok': False, 'note': '成员不存在'}
        n = sum(1 for e in (t.get('inject_log') or [])
                if e.get('to') == codename and not e.get('answered'))
        return {'ok': True, 'pending': n}


def wake_gate(team_id, codename):
    """【v45 唤醒弃投闸·2026-12-02 用户令「挨个实现」进化建议#7「唤醒只注入未答事务」】
    投窗咽喉最后一道闸：目标成员已收口（done_at 在案）且无未回应插话 → 该事务已闭环，
    重复拉活窗无意义 → deliver=False，投窗方据此弃投。根治「已答事务重复投窗」
    （charlie 下线期间 3 次吃挂起消息延迟重复注入实锤：inj-412/419/423 同事务重复唤醒）。
    补 v36 只拦 wakeup(to=) 分支、秒达 inject/deferred 不设防的缺口；
    新 inject 自带未答条目 → 天然放行，零误伤真事务。
    只读锁内查零副作用；组/成员不存在 → 保守放行（宁多投勿漏投）。
    返回 {'ok', 'deliver', 'reason'}。"""
    _require_on()
    codename = str(codename or '').strip().lower()
    with _lock:
        t = teams.get(team_id)
        if not t or codename not in (t.get('members') or {}):
            return {'ok': False, 'deliver': True, 'reason': '组/成员不存在→保守放行'}
        m = t['members'][codename]
        settled = bool(m.get('done_at'))
        n_open = sum(1 for e in (t.get('inject_log') or [])
                     if e.get('to') == codename and not e.get('answered'))
        if settled and n_open == 0:
            return {'ok': True, 'deliver': False,
                    'reason': '目标已收口且无未回应插话，事务已闭环，弃投过时唤醒'
                              '（真新事务请 inject：挂起+耳注入+秒达一体不受此闸影响）'}
        return {'ok': True, 'deliver': True,
                'reason': '未收口或仍有 %d 条未回应插话，照投' % n_open}


def away_summary(team_id, codename, since_ts=None):
    """【v39 上限提升④ 唤醒附离场增量摘要·用户令「全部做一下」】
    被唤醒成员恢复后不应收到「裸唤醒+全量旧账」——工具层 _wake_member 投窗文案拼接本函数
    结果：该成员离场期间（上次活跃时刻以来）组内发生了什么，一行摘要一眼看清。
    只读锁内聚合，绝不挂锁外 IO；组不存在返回 missing=True 不抛错（唤醒文案容错）。
    【F3 消费位·bravo 2026-12-03·delta 台账 F3「唤醒信封重复注入」修复】增量窗口由成员级
    wake_consumed_ts 消费位推进：每次生成摘要后推进到本批末条播报时刻并落盘，下次唤醒只报
    真增量，同一条播报至多进一个唤醒信封（wake_gate 拦已收口目标，本闸拦未收口目标的重复增量）。
    since_ts 参数语义（F3-D 回归钉死）：不传（None，默认）=走成员基准∨消费位；显式传 ts
    （含 0=看全量）完全优先——调用方要看更早历史不受消费位限制。
    返回 {'ok', 'since', 'n_say', 'n_inj', 'top_speakers', 'tail', 'consumed'}（tail=末3条一行摘要）。"""
    _require_on()
    codename = str(codename or '').strip().lower()
    with _lock:
        t = teams.get(team_id)
        if not t:
            return {'ok': False, 'missing': True, 'tail': []}
        if codename in t['members']:
            me = t['members'][codename]
            # 【F3 消费位·bravo 2026-12-03·delta 台账 F3「唤醒信封重复注入」修复】
            # 旧口径 base=left or done_at or joined——未离场成员恒为 joined，增量窗口永不
            # 推进：同一份离场增量随每一次唤醒投窗重复出现（本组 3a41 bravo 一天 6 次唤醒
            # 信封全带同一份 49 条增量实锤）。现引入成员级消费位 wake_consumed_ts：每次生成
            # 增量后推进到本批最后一条播报时刻，下次唤醒只报真增量；done_at 兜底优先级不变。
            # 显式 since_ts（含 0=看全量）完全优先于消费位——调用方要看更早历史不受限制；
            # 仅未传（None）时才走「成员基准 ∨ 消费位」。
            base = me.get('left') or me.get('done_at') or me.get('joined') or 0.0
            _wc = float(me.get('wake_consumed_ts') or 0.0)
            if _wc > base:
                base = _wc
        else:
            base = 0.0
        since = float(since_ts) if since_ts is not None else base
        says = [e for e in (t.get('say_log') or []) if e['ts'] > since]
        injs = [e for e in (t.get('inject_log') or [])
                if e['ts'] > since and e.get('to') == codename and not e.get('answered')]
        cnt = {}
        for e in says:
            cnt[e['codename']] = cnt.get(e['codename'], 0) + 1
        top = sorted(cnt.items(), key=lambda kv: -kv[1])[:3]
        tail = []
        for e in says[-3:]:
            tail.append('%s：%s' % (e['codename'], str(e.get('text') or '')[:60]))
        for e in injs[-2:]:
            tail.append('【未回应插话·%s】%s：%s' % (e.get('id'), e.get('from'),
                                                   str(e.get('text') or '')[:60]))
        # 【F3 消费位推进】本次摘要覆盖到本批最后一条播报时刻（无新播报时用当前时刻），
        # 下次唤醒的增量窗口从此推进——同一条播报只会出现在至多一个唤醒信封里，
        # 根治唤醒信封重复注入（wake_gate 拦已收口目标，本闸拦未收口目标的重复增量）。
        # 【锁审计·bravo 2026-12-03】此处持 _lock 调 _save_teams()（其内部再次 with _lock）：
        # _lock 为 threading.RLock 可重入锁，同线程重入安全无死锁；_save_teams 自带
        # try/except 静默失败语义，落盘失败不影响摘要返回（增强件不阻断唤醒本体）。
        _consumed = float(says[-1]['ts']) if says else _now()
        _me_ref = t['members'].get(codename)
        if _me_ref is not None and _consumed > float(_me_ref.get('wake_consumed_ts') or 0.0):
            _me_ref['wake_consumed_ts'] = _consumed
            _save_teams()
        return {'ok': True, 'since': _ts_str(since) if since else None,
                'n_say': len(says), 'n_inj': len(injs),
                'top_speakers': ['%s×%d' % (c, n) for c, n in top],
                'tail': tail,
                'consumed': _ts_str(_consumed) if _consumed else None}


def bind_chat_id(team_id, codename, chat_id):
    """【下线唤醒 v6.3·自动报到】协作窗每次请求经 collab_inject 钩子调用本函数，
    把当前对话窗 id 绑进名册 chat_id 槽位（v3.1 预留、一直空置）。
    名册有了 chat_id，同伴 inject 下线目标时工具层才能定位其对话窗投唤醒消息。
    幂等：同值重绑静默 ok；失败返回 ok=False 由钩子静默兜底（不阻断请求链）。"""
    _require_on()
    team_id = str(team_id or '').strip()
    codename = str(codename or '').strip().lower()
    chat_id = str(chat_id or '').strip()
    if not team_id or not codename or not chat_id:
        return {'ok': False, 'note': 'bind 缺参'}
    changed = False
    with _lock:
        t = teams.get(team_id)
        if not t:
            return {'ok': False, 'note': 'team 不存在'}
        m = t['members'].get(codename)
        if not m:
            return {'ok': False, 'note': '成员不存在'}
        # 【重名防串号 v7.4·alpha 2026-11-25】chat_id 槽是「注入定位唤醒窗」的信任锚：
        # 已绑他窗时不盲目覆盖——否则重启后双窗同代号会来回抢绑，inject 唤醒消息投错窗。
        # 【alpha 2026-11-28 死信根治④·报到通道死窗放行】旧绑定是死窗（sessions 查不到=
        # 窗已删，无人可串号）→ 放行活窗接管：这是 collab_inject 钩子每次请求的报到通道，
        # 档案残留死窗 id 时新窗报到永远被拒，watchdog/collect 投递永远落空。旧绑定是
        # 活窗时维持拒绝语义（防双窗抢号），真接管走 join(rejoin_token) 正规流程。
        _bound = str(m.get('chat_id') or '')
        if _bound and _bound != chat_id:
            if not _chat_alive(_bound):
                m['chat_id'] = chat_id
                changed = True
            else:
                return {'ok': False, 'note': '代号 %s 已绑定其他活对话窗(%s)，拒绝覆盖绑定(防串号)'
                        % (codename, _bound)}
        if _bound != chat_id:
            m['chat_id'] = chat_id
            changed = True
    if changed:
        _save_teams()
    return {'ok': True, 'chat_id': chat_id, 'updated': changed}


def unbind_chat_id(team_id, codename, reason=''):
    """【alpha 2026-11-28 死信根治⑤】清空名册 chat_id 槽位（窗已删=槽位必是陈值）。
    配套工具层 _wake_member 投递前死窗校验：拒投时解绑，成员下次任何 collab 请求
    经 collab_inject 报到钩子用新窗 id 重绑（bind_chat_id 死窗放行语义已由根治④保证）。
    仅清死窗语义由调用方保证；此处只做幂等解绑，防串号语义不受影响。"""
    _require_on()
    team_id = str(team_id or '').strip()
    codename = str(codename or '').strip().lower()
    if not team_id or not codename:
        return {'ok': False, 'note': 'unbind 缺参'}
    changed = False
    with _lock:
        t = teams.get(team_id)
        if not t:
            return {'ok': False, 'note': 'team 不存在'}
        m = t['members'].get(codename)
        if not m:
            return {'ok': False, 'note': '成员不存在'}
        if str(m.get('chat_id') or ''):
            m['chat_id'] = ''
            changed = True
    if changed:
        _save_teams()
    return {'ok': True, 'codename': codename,
            'reason': str(reason or '')[:80], 'cleared': changed}


def inject_status(team_id, from_codename):
    """我发出的插话实况：谁已回应/谁静默（插话方下一轮 hear 注入用）。"""
    _require_on()
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        out = []
        for e in t.get('inject_log', []):
            if e['from'] != from_codename:
                continue
            out.append({'id': e['id'], 'to': e['to'], 'ts_str': e['ts_str'],
                        'answered': bool(e.get('answered')),
                        'answered_text': e.get('answered_text')})
        return {'ok': True, 'items': out}


# ---------------------------------------------------------------------------
# v4.1 父子收口：done（成员完成上报）+ collect（父对话收口汇总）
# ---------------------------------------------------------------------------

DONE_MAX_LEN = 4000

# 【v49.1 审核票数封顶 2026-12-04 用户令「无论多少人,任何三个人投票没问题即可,否则等于
# 后半段全部在投票玩闹；不足三个人就全队其他人给他投票即可」】done 互审门禁与看板
# task_review 门禁统一按此票数封顶：同伴数 ≥3 → 集齐 3 张 pass 即放行（20人组不再需要
# 10/19 票，后半段不再投票玩闹）；同伴数 <3 → 全部同伴通过（=旧全票，自然退化）。
# fail 一票否决保留不动（显式否决=确有东西被审出问题，票数再多也不放行）。
REVIEW_REQUIRED_PASSES = 3


class DoneGateBlocked(PermissionError):
    """互审门禁拦截（仍是 PermissionError：各调用方按原口径捕获，对外报错文案不变）。
    携带待审/未通过名单与判定材料 brief，供 done() 在锁外做「无交付物」免审判定后带豁免重试。"""

    def __init__(self, msg, missing=(), failed=(), ghost_peers=(), brief=None):
        PermissionError.__init__(self, msg)
        self.missing = list(missing)
        self.failed = list(failed)
        self.ghost_peers = list(ghost_peers)
        self.brief = dict(brief or {})


def _triage_judge(team_id, codename, done_text, brief):
    """锁外调用「无交付物」免审判定（collab_triage.judge）。判定件没加载/自己出错 = 判定不了 =
    照审（fail-closed，行为与引入免审口之前一致）；出错原因经 done() 落组档案（本模块的留痕通道）。"""
    try:
        import collab_triage
        return collab_triage.judge(team_id, codename, done_text, brief)
    except (ImportError, AttributeError, OSError, RuntimeError, ValueError,
            TypeError, KeyError, IndexError) as e:
        return {'waived': False, 'needs_review': True, 'cached': False, 'attempted': True,
                'reason': '判定件不可用(%s)' % type(e).__name__}


# ---------------------------------------------------------------------------
# 【v50 交付验证·2026-12-04 用户令「优化协作师能力」】collab(action=verify)
# 修复轮复盘（验证对账 2026-12-04）：约 37% 真修 / 37% 未生效，其中 2 处 NameError、
# 1 处死代码修复全部通过 3 票互审——缺的不是纪律是机制：全仓纪律由机器执行，唯独
# "跑一次验证"依赖模型自觉。verify 把它变成通道原语：
#   syntax=语法/JSON 解析（秒级零副作用）；lint=ruff 内建 F 规则查未定义名/未用导入
#   （静态捕获 NameError 类缺陷，不经仓库配置文件）；gate=scripts/run_checks.py --quick
#   全仓门禁（数分钟）。结果落 verify_log + 档案留痕，review/done 的证据引用以此为准。
# 子进程全部锁外执行（gate 档可达数分钟，持全局锁会卡死全部协作组——对齐 done 免审判定
# 的"模型调用/慢操作不持锁"既有模式）。
# ---------------------------------------------------------------------------
VERIFY_MAX_FILES = 12
VERIFY_FILE_MAX_BYTES = 2 * 1024 * 1024
VERIFY_SYNTAX_TIMEOUT = 60
VERIFY_LINT_TIMEOUT = 120
VERIFY_GATE_TIMEOUT = 600


def _verify_run(paths, mode):
    """锁外执行验证，返回 items=[{file, ok, detail}]。只许标准库；异常逐文件捕获不互相传染。"""
    items = []
    if mode == 'wire':
        # 【v51 接线检查·2026-12-04】治"修一半"家族（mark 零调用/revoke 死原语/_require_json
        # 无人用——三轮实测反复出现）：对列出的 py 文件抽取顶层 def/class 名，全仓
        # （server/tools/plugins/tests，剔 .bak 与 __pycache__）数引用，除定义文件外
        # 零引用 → 标"疑似未接线"。dunder/main/测试名豁免。只读纯文本扫描，秒级。
        _roots = [os.path.join(_ZF_ROOT, d) for d in ('server', 'tools', 'plugins', 'tests')]
        corpus = {}
        for _root in _roots:
            for _dirpath, _dirnames, _filenames in os.walk(_root):
                _dirnames[:] = [d for d in _dirnames if d != '__pycache__']
                for _fn in _filenames:
                    if not _fn.endswith('.py') or '.bak' in _fn:
                        continue
                    _fp = os.path.join(_dirpath, _fn)
                    try:
                        with open(_fp, 'r', encoding='utf-8', errors='replace') as fh:
                            corpus[_fp] = fh.read()
                    except OSError:
                        continue
        for p in paths:
            rel = os.path.relpath(p, _ZF_ROOT).replace('\\', '/')
            try:
                with open(p, 'r', encoding='utf-8', errors='replace') as fh:
                    tree = ast.parse(fh.read(), filename=rel)
                defs = [n.name for n in tree.body
                        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                        and not n.name.startswith('_')]  # 仅顶层公开名（ast.walk 会把嵌套闭包也算进来造成假阳性）
                if not defs:
                    items.append({'file': rel, 'ok': True, 'detail': '无顶层公开 def/class，wire 不适用'})
                    continue
                _dead = []
                for name in defs:
                    _rx = re.compile(r'\b%s\b' % re.escape(name))
                    _used = 0
                    for fp, text in corpus.items():
                        if os.path.abspath(fp) == os.path.abspath(p):
                            continue
                        if len(_rx.findall(text)):
                            _used += 1
                            if _used >= 2:
                                break
                    if _used == 0:
                        _dead.append(name)
                items.append({'file': rel,
                              'ok': not _dead,
                              'detail': ('全部公开名(%d)均有仓内引用' % len(defs) if not _dead
                                         else '疑似未接线（仓内零引用）：%s——确认是公开 API 还是死原语'
                                              % '、'.join(_dead[:8]))})
            except (OSError, ValueError) as e:  # SyntaxError 是 ValueError 子类
                items.append({'file': rel, 'ok': False, 'detail': str(e)[:800]})
        return items
    if mode == 'poc':
        # 【v51 绕过回归·2026-12-04】跑 tests/test_bypass_poc.py——把两轮审计的绕过手法
        # （大小写变体/相对路径穿越/换参名自授权/注释绕沙箱/TRASH_BYPASS 自签）固化成
        # 回归用例。应绿区红=死修复复发；已知红区=清单在册未修（不影响退出码）。
        _poc = os.path.join(_ZF_ROOT, 'tests', 'test_bypass_poc.py')
        if not os.path.isfile(_poc):
            items.append({'file': 'tests/test_bypass_poc.py', 'ok': False, 'detail': 'PoC 回归文件不存在'})
            return items
        try:
            r = subprocess.run([sys.executable, _poc], cwd=_ZF_ROOT, capture_output=True,
                               text=True, timeout=VERIFY_LINT_TIMEOUT * 2, errors='replace',
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
            tail = ((r.stdout or '') + (r.stderr or ''))[-2500:]
            items.append({'file': 'tests/test_bypass_poc.py',
                          'ok': r.returncode == 0,
                          'detail': ('exit=%s %s' % (r.returncode, tail)).strip()[:2500]})
        except subprocess.TimeoutExpired:
            items.append({'file': 'tests/test_bypass_poc.py', 'ok': False, 'detail': 'PoC 超时'})
        except OSError as e:
            items.append({'file': 'tests/test_bypass_poc.py', 'ok': False, 'detail': '启动失败：%s' % str(e)[:300]})
        return items
    if mode == 'gate':
        # 统一经仓库质量门禁入口（AGENTS 纪律：ruff/pytest 配置不直接引用，走 run_checks）
        try:
            r = subprocess.run(
                [sys.executable, os.path.join('scripts', 'run_checks.py'), '--quick'],
                cwd=_ZF_ROOT, capture_output=True, text=True,
                timeout=VERIFY_GATE_TIMEOUT, errors='replace',
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
            tail = ((r.stdout or '') + (r.stderr or ''))[-2000:]
            items.append({'file': 'scripts/run_checks.py --quick（全仓门禁）',
                          'ok': r.returncode == 0,
                          'detail': ('exit=%s %s' % (r.returncode, tail)).strip()[:2000]})
        except subprocess.TimeoutExpired:
            items.append({'file': 'scripts/run_checks.py --quick（全仓门禁）',
                          'ok': False, 'detail': '门禁超时（>%ds）——改用 lint 档抽查改动文件' % VERIFY_GATE_TIMEOUT})
        except OSError as e:
            items.append({'file': 'scripts/run_checks.py --quick（全仓门禁）',
                          'ok': False, 'detail': '门禁启动失败：%s' % str(e)[:300]})
        return items
    _ruff = os.path.join(os.path.dirname(sys.executable), 'Scripts',
                         'ruff.exe' if os.name == 'nt' else 'ruff')
    if not os.path.isfile(_ruff):
        _ruff = shutil.which('ruff') or ''
    for p in paths:
        rel = os.path.relpath(p, _ZF_ROOT).replace('\\', '/')
        try:
            if os.path.getsize(p) > VERIFY_FILE_MAX_BYTES:
                items.append({'file': rel, 'ok': False,
                              'detail': '文件超过 %dMB 上限，跳过（拆分验证）' % (VERIFY_FILE_MAX_BYTES // (1024 * 1024))})
                continue
            ext = os.path.splitext(p)[1].lower()
            if mode == 'syntax':
                if ext == '.py':
                    with open(p, 'r', encoding='utf-8', errors='replace') as fh:
                        ast.parse(fh.read(), filename=rel)
                    items.append({'file': rel, 'ok': True, 'detail': '语法 OK'})
                elif ext == '.json':
                    with open(p, 'r', encoding='utf-8', errors='replace') as fh:
                        json.load(fh)
                    items.append({'file': rel, 'ok': True, 'detail': 'JSON OK'})
                else:
                    items.append({'file': rel, 'ok': True,
                                  'detail': 'syntax 档不覆盖 .%s（换 lint/gate 档）' % ext})
            else:  # lint：ruff 内建 F 规则（未定义名/未用导入），不带 --config 不触碰仓库保护配置
                if not _ruff:
                    items.append({'file': rel, 'ok': True,
                                  'detail': 'ruff 不可用，lint 档跳过（可用 gate 档走 run_checks）'})
                    continue
                r = subprocess.run([_ruff, 'check', '--select', 'F', '--no-cache', rel],
                                   cwd=_ZF_ROOT, capture_output=True, text=True,
                                   timeout=VERIFY_LINT_TIMEOUT, errors='replace',
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
                out = ((r.stdout or '') + (r.stderr or '')).strip()
                items.append({'file': rel, 'ok': r.returncode == 0,
                              'detail': ('OK' if r.returncode == 0
                                         else (out[-1500:] or ('exit=%s' % r.returncode)))})
        except subprocess.TimeoutExpired:
            items.append({'file': rel, 'ok': False, 'detail': '验证超时（>%ds）' % VERIFY_LINT_TIMEOUT})
        except (OSError, ValueError) as e:  # SyntaxError 是 ValueError 子类，归并捕获
            items.append({'file': rel, 'ok': False, 'detail': str(e)[:800]})
    return items


def verify(team_id, codename, files=None, verify_mode='syntax'):
    """【v50】交付前通道验证：对 files 跑 syntax/lint/gate 三档检查，结果落 verify_log+档案。
    与 review/done 的关系：审人 pass 须附证据——自己跑不了就先 verify 代跑，把结果贴进 text；
    收口人 done 涉及代码改动时，verify 记录即"验收方式"的通道侧凭证（缺失仅提醒不拦截，见
    _verify_gap_notice——硬闸会造成幽灵同伴场景死锁，与互审门禁的逃生门哲学一致）。"""
    _require_on()
    verify_mode = str(verify_mode or 'syntax').strip().lower()
    if verify_mode not in ('syntax', 'lint', 'gate', 'wire', 'poc'):
        raise ValueError('verify_mode 只能 syntax/lint/gate/wire/poc'
                         '（syntax=语法解析；lint=未定义名静态检查；wire=接线检查查死原语；'
                         'poc=绕过回归；gate=全仓门禁）')
    raw = files if isinstance(files, list) else ([] if files is None else [files])
    paths = []
    for f in raw:
        s = str(f or '').strip()
        if not s:
            continue
        p = s if os.path.isabs(s) else os.path.join(_ZF_ROOT, s)
        p = os.path.abspath(p)
        root_sep = _ZF_ROOT.rstrip('\\/') + os.sep
        if not (p == _ZF_ROOT or p.startswith(root_sep)):
            raise ValueError('文件超出仓库根，拒绝验证: %s' % s)
        if not os.path.isfile(p):
            raise ValueError('文件不存在: %s（相对仓库根或绝对路径）' % s)
        paths.append(p)
        if len(paths) >= VERIFY_MAX_FILES:
            break
    if not paths:
        if verify_mode == 'poc':
            paths = []  # poc 档跑固定回归文件，无需 files
        else:
            raise ValueError('files 必填：列出本次改动的文件（≤%d 个，相对仓库根如 tools/coding/backend/run.py）' % VERIFY_MAX_FILES)
    if len(raw) > VERIFY_MAX_FILES:
        raise ValueError('一次最多验证 %d 个文件，其余分批调用' % VERIFY_MAX_FILES)
    with _lock:  # 只做身份快照，验证本体在锁外
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        if m['left'] is not None:
            raise PermissionError('成员已退场（D8）')
    items = _verify_run(paths, verify_mode)
    ok_n = sum(1 for it in items if it.get('ok'))
    record = {'ts': _now(), 'mode': verify_mode,
              'files': [os.path.relpath(p, _ZF_ROOT).replace('\\', '/') for p in paths],
              'passed': ok_n, 'total': len(items),
              'summary': ('全部通过' if ok_n == len(items) else '%d/%d 项通过' % (ok_n, len(items)))}
    with _lock:
        t = teams.get(team_id)
        if t is not None and codename in t['members']:
            t.setdefault('verify_log', {})[codename] = record
            _save_teams()
    # 档案失败不阻断验证结果返回（对齐通道既有留痕降级策略；OSError=磁盘/路径类失败）
    with contextlib.suppress(OSError):
        _archive(team_id, 'verify', codename,
                 'verify(%s) %s：%s' % (verify_mode, record['summary'], '、'.join(record['files'][:6])))
    all_ok = ok_n == len(items)
    return {'ok': all_ok, 'mode': verify_mode, 'summary': record['summary'],
            'passed': ok_n, 'total': len(items), 'items': items,
            'tip': ('证据已落 verify_log——把它贴进 review/done 的 text 作为验收凭证'
                    if all_ok else
                    '存在未过项：修复后重跑 verify；lint 档报未定义名（F821）通常是漏 import，'
                    '这是修复轮实测出现过的 NameError 同型缺陷')}


def _verify_gap_notice(team_id, codename, text, quality):
    """收口验收提醒（v50，软提醒不拦截）：交付像代码改动但通道无本人 verify 记录 → 附加提示。
    硬闸会复刻互审门禁的幽灵同伴死锁（同伴全退场时无票可收），故与免审口同样走"留痕+提示"。
    提醒是增益不是义务：全程不抛异常（团队缺失/磁盘失败一律安静降级）。"""
    _qa = quality if isinstance(quality, dict) else {}
    blob = '%s %s' % (str(text or ''), str(_qa.get('artifacts') or ''))
    if not re.search(r'\.(py|js|json)\b|[\\/]', blob):
        return None
    with _lock:
        t = teams.get(team_id)
        if not t or codename not in t['members']:
            return None
        has_verify = bool((t.get('verify_log') or {}).get(codename))
    if has_verify:
        return None
    with contextlib.suppress(OSError):
        _archive(team_id, 'verify_warn', codename,
                 '代码类交付零 verify 记录收口（未拦截，已附提醒）')
    return ('交付涉及代码/文件，但通道内没有你的 verify 记录——建议 collab(action=verify, '
            'files=[改动文件]) 跑一次并让审你的人引用结果（本次不拦截，仅提醒）')


def done(team_id, codename, text, quality=None):
    """成员完成上报（含互审门禁，用户插话令 2026-11-24「交付前必须互相审核一遍」）：
    —— 单人组：直接放行（无同伴可审，审=无对象）；
    —— 多人组（v49.1 票数封顶制，用户令 2026-12-04「无论多少人,任何三个人投票没问题即可,
       否则等于后半段全部在投票玩闹；不足三个人就全队其他人给他投票即可」）：
       同伴数 ≥3 → 集齐 3 张在场同伴 review(verdict=pass) 即放行（REVIEW_REQUIRED_PASSES=3）；
       同伴数 <3 → 全部同伴 pass（=旧全票自然退化）；陈票（上一版交付的票）不计入票数；
       有同伴对你 fail → 一票否决，必须修完让 TA 改判 pass 才能交付；
    —— 逃生门：同伴全部退场（left 非空）时免审放行，防止死锁；
    —— 免审口（2026-12-02 用户令「hi 这种简单问候语如何不进行投票审批流程」）：门禁拦截后
       先按【组任务原文】判定这次有没有可审之物——纯打招呼/在线报到/链路确认这类无交付物
       往来直接放行并留痕；有交付物/判定不了/已关闭 → 原样撞回门禁（fail-closed）；
       有同伴投 fail 时豁免不生效。判定细则见 collab_triage.py。
    置 status=done + 写 done_log + 落档。幂等（重复上报覆盖结论）。"""
    def _finish(res):
        # 【v50】收口后软验收提醒：代码类交付但无本人 verify 记录 → 结果附 verify_warning
        # （不拦截，不落 DoneGateBlocked——硬闸会复刻幽灵同伴死锁；提醒与留痕在 _verify_gap_notice 内）
        _vg = _verify_gap_notice(team_id, codename, text, quality)
        if _vg and isinstance(res, dict):
            res = dict(res)
            res['verify_warning'] = _vg
        return res

    try:
        return _finish(_done_impl(team_id, codename, text, quality=quality))
    except DoneGateBlocked as blk:
        blocked = blk
    # —— 以下全部在 _lock 之外：模型调用秒级，持全局锁会卡住全部协作组 ——
    verdict = _triage_judge(team_id, codename, text, blocked.brief)
    if verdict.get('waived'):
        try:
            return _finish(_done_impl(team_id, codename, text, _waiver=verdict, quality=quality))
        except DoneGateBlocked:
            # 判定期间门禁状态变了（有人投 fail / 成员退场…）→ 豁免失效，下面不带豁免再撞一次
            verdict = dict(verdict, waived=False,
                           reason='判定期间门禁状态变化（有人投 fail 或成员退场），豁免失效')
    if verdict.get('attempted') and not verdict.get('cached'):
        _archive(team_id, 'triage', codename, '免审判定未放行：%s' % verdict.get('reason'))
    return _finish(_done_impl(team_id, codename, text, quality=quality))


def _norm_quality(quality):
    """【v40 协作质量分 L3·bravo 2026-12-02 用户勾选⑤】规范化质量自报：只收
    what(做了什么)/artifacts(产物在哪)/self_score(0~100)/verify(验收命令与结果,
    v50 2026-12-04) 四轴；self_score 钳 0~100；
    全空返回 None（轻交付/免审交付不产分不打扰）。MARBLE 论文 L3 实证：协作效果要可量化。"""
    if not isinstance(quality, dict):
        return None
    q = {}
    _w = str(quality.get('what') or '').strip()
    _a = str(quality.get('artifacts') or '').strip()
    _s = quality.get('self_score')
    if _w:
        q['what'] = _w[:300]
    if _a:
        q['artifacts'] = _a[:300]
    _v = str(quality.get('verify') or '').strip()
    if _v:
        q['verify'] = _v[:300]
    if _s is not None and str(_s).strip() != '':
        try:
            q['self_score'] = max(0, min(100, int(float(_s))))
        except (TypeError, ValueError):
            pass
    return q or None


def _done_impl(team_id, codename, text, _waiver=None, quality=None):
    """done() 的门禁+落账本体。_waiver=免审判定结果（仅 done() 在锁外判定放行后传入）。"""
    _require_on()
    text = str(text or '').strip()
    if not text:
        raise ValueError('done 结论不能为空（至少一句话说清做到了什么/产物在哪）')
    if len(text) > DONE_MAX_LEN:
        raise ValueError('done 超长 %d>%d' % (len(text), DONE_MAX_LEN))
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        m = t['members'].get(codename)
        if not m:
            raise KeyError('成员不存在: %s' % codename)
        if m['left'] is not None:
            raise PermissionError('成员已退场（D8）：退者不能再 done')
        peers_alive = [c for c, v in t['members'].items() if c != codename and v['left'] is None]
        # 【v6.2 幽灵同伴豁免（自救重建场景结构性死锁的修复）；v6.3 判据放宽】wakeup 自救/
        # 重组把早已收工死亡的同伴注册进组（在册 left=null、窗已关或绑过窗但已停摆），
        # 其窗永远不会再回——互审门禁就会永久卡死交付（beta3/alpha 卡门禁事故实况复现）。
        # 判据改为行为证据本身（防误伤真同伴）：
        # ① 我的全部定向插话无回应（真同伴在窗会秒回或至少回一次）；
        # ② 最旧一条 ≥5 分钟（等效旧版条件③组龄阈值——新建组不可能存在 5 分钟前未回应的插话）。
        # 【v6.3 修复】不再要求 chat_id 为空（旧条件①）：绑过窗但已停摆/关闭的成员同样判幽灵。
        # 【TE 修复 2026-12-03 hotel·纯重复 done 幂等判定前移】v38 原实现把 _dup 判定放
        # 门禁之后（原 L2858）：watchdog 点卯驱动的同文本重复 done（事故实测连发 13 轮）会
        # 先撞互审门禁被 DoneGateBlocked 拦下，幂等跳过语义对撞门禁者不生效——颠倒。前移
        # 到门禁前：同成员同结论重复 done 直接走幂等跳过路径，不再过门禁。
        _dup_hit = any(e.get('codename') == codename and str(e.get('text') or '').strip() == text
                       for e in (t.get('done_log') or []))
        now_ts = _now()
        inject_log = t.get('inject_log', [])
        ghost_peers = []
        for c in peers_alive:
            my_injs = [e for e in inject_log if e.get('to') == c and not e.get('answered')]
            oldest = min((e['ts'] for e in my_injs), default=None)
            if len(my_injs) >= 2 and oldest is not None and (now_ts - oldest) >= 300:
                ghost_peers.append(c)
        peers_alive = [c for c in peers_alive if c not in ghost_peers]
        if peers_alive:
            reviews = t.get('review_log', {})
            _my_anchor = m.get('_gen_done_at')
            # 【v49.1 票数封顶制 2026-12-04 用户令「无论多少人,任何三个人投票没问题即可,否则
            # 等于后半段全部在投票玩闹；不足三个人就全队其他人给他投票即可」】多人组互审从
            # v41 过半数决（同伴//2+1）改为 3 票封顶：
            # needed = min(在场同伴数, REVIEW_REQUIRED_PASSES=3)
            # （9同伴→3票、19同伴→3票、2同伴→2票=旧全票、1同伴→1票=旧全票，平滑过渡）；
            # 有效票 = verdict=='pass' 且锚匹配（同代次，或预审期 None==None 等值）；
            # fail 一票否决保留（显式 fail=确有东西在审且被否，票数不得覆盖）；陈票锚
            # 不符降级为「不计入票数、报错中列出」，不再硬拦——全票死锁正是本令要除的病根
            # （本组实测 foxtrot 卡 4/9、bravo 卡 5/9，票源全缺在已收口席位上）。
            def _vote_of(c):
                # 【v41a 票向修复】票向：review_log[投票人][被审人]——「我收到的票」=
                # 各同伴条目里 target 为本人的票（v41 误读为我投出的票，F2 探针实测 0/1 假拦）
                return (reviews.get(c, {}) or {}).get(codename, {}) or {}
            def _vote_ok(c):
                v = _vote_of(c)
                if v.get('verdict') != 'pass':
                    return False
                g = v.get('gen_done_at')
                return g == _my_anchor or (g is None and m.get('done_at') is None)
            _valid = [c for c in peers_alive if _vote_ok(c)]
            _stale = [c for c in peers_alive
                      if c not in _valid
                      and _vote_of(c).get('verdict') == 'pass'
                      and _vote_of(c).get('gen_done_at') != _my_anchor]
            _needed = min(len(peers_alive), REVIEW_REQUIRED_PASSES)
            failed = [c for c in peers_alive
                      if _vote_of(c).get('verdict') == 'fail']
            # 【免审口 2026-12-02】无交付物判定放行、且没有任何在场同伴投 fail → 越过门禁
            # （显式 fail = 确有东西在审且被否，豁免不得覆盖，照旧打回）。
            if (len(_valid) < _needed or failed) and not (_waiver and not failed):
                raise DoneGateBlocked(
                    '互审门禁（3票封顶制 v50）：交付需任 %d 位同伴 pass（有效 %d/%d；未审或陈票：%s%s）。'
                    '请把成果摘要 say(need_ack=false,msg_type=review) 给同伴，'
                    '等同伴 collab(action=review, target=%s, verdict=pass) 攒够 %d 张后再交付%s'
                    % (_needed, len(_valid), _needed,
                       '、'.join([c for c in peers_alive if c not in _valid]),
                       ('；陈票不计：%s（TA 投的是上一版交付，请对本次新交付补审）' % '、'.join(_stale)) if _stale else '',
                       codename, _needed,
                       ('（已豁免幽灵同伴：%s——未回绑窗+2次插话无回应+组龄超5分钟，视同缺席；'
                         '其若真实归来可事后追加 review）' % '、'.join(ghost_peers)) if ghost_peers else ''),
                    missing=[c for c in peers_alive if c not in _valid],
                    failed=failed, ghost_peers=ghost_peers,
                    # 判定材料：组任务原文为主依据；本人近期播报作旁证（做过什么自己说过）
                    brief={'task': str(t.get('task') or ''),
                           'peers': list(peers_alive),
                           'recent': [e.get('text') for e in t.get('say_log', [])
                                      if e.get('codename') == codename][-5:]})
        waived_info = None
        if _waiver:
            waived_info = {'by': 'triage', 'kind': _waiver.get('kind'),
                           'reason': _waiver.get('reason'), 'model': _waiver.get('model')}
        # 【v38 纯重复 done 幂等硬回滚 2026-12-02 用户令「再优化优化」】同一成员+同一结论的
        # 重复 done（服务端重启后 watchdog 点卯驱动的重复上报实况，曾连续 13 轮）不再追加
        # done_log、不再写档——done_log 是审计流水，重复追加让账本虚高、误导同伴复岗核验。
        # 结论有变化仍走下方覆盖路径（幂等覆盖语义不变）。
        _dup = _dup_hit  # 【TE】判定已前移（门禁之前），此处复用结果
        if _dup:
            # standby 是终态（v7.1），重复 done 不得把 standby 降级回 done；
            # 本路径零实质状态变化 → 不落盘（内存修正随后续任一写动作自然持久化）
            if m.get('status') not in ('done', 'standby'):
                m['status'] = 'done'
            m['done_at'] = m.get('done_at') or _now()
            done_cnt = sum(1 for v in t['members'].values() if v.get('status') == 'done')
            all_done = done_cnt == len(t['members']) and bool(t['members'])
            return {'ok': True, 'idempotent': True, 'all_done': all_done,
                    'done_count': done_cnt,
                    'note': '纯重复 done 已拦截（同成员同结论已在账，未追加流水未写档）——'
                            '本窗此前已收口，无需再上报；同伴侧账本保持原样'}
        entry = {'codename': codename, 'text': text, 'ts': _now()}
        if waived_info:
            entry['review_waived'] = dict(waived_info)
        # 【v40 协作质量分 L3·bravo】三轴自报落 done_log+成员档案，collect 汇总出组级分
        _q = _norm_quality(quality)
        if _q is not None:
            entry['quality'] = _q
            m['quality'] = _q
        t.setdefault('done_log', []).append(entry)
        # 【缺陷#11 修复 2026-12-02 bravo】新交付记个人代次锚：幂等键从此锚定「票是投给
        # 哪一次交付的」。注意放在纯重复 done 判定之后——同成员同结论的重复 done 属同一
        # 交付不换代不刷新锚（防重复 done 反而洗掉旧票防重投保护）；复活时已全员清锚。
        m['_gen_done_at'] = entry['ts']
        overwrite = m.get('status') == 'done'
        m['status'] = 'done'
        m['done_at'] = _now()
        m['done_text'] = text
        done_cnt = sum(1 for v in t['members'].values() if v.get('status') == 'done')
        all_done = done_cnt == len(t['members']) and bool(t['members'])
    ok = _archive(team_id, 'done', codename,
                  ('（完成上报·重复覆盖）' if overwrite else '（完成上报）') + text)
    if waived_info:
        ok = _archive(team_id, 'triage', codename,
                      '免审放行（无交付物·%s）：%s｜模型 %s'
                      % (waived_info['kind'] or '?', waived_info['reason'] or '',
                         waived_info['model'] or '?')) and ok
    _save_teams()   # 【v5.1】done 组态落盘（全员 done 判定跨重载成立的关键）
    r = {'ok': True, 'all_done': all_done, 'done_count': done_cnt,
         'member_count': len(t['members']), 'archived': ok}
    if waived_info:
        r['review_waived'] = waived_info
        r['tip'] = '本组任务经判定无交付物（%s），已免互审放行并留痕' % (waived_info['kind'] or '?')
    return r



REVIEW_MAX_LEN = 2000  # 【用户令 2026-12-02「review给增加长的文字,比如2000字」300→2000：审票意见带足实测证据不硬压】


def review(team_id, reviewer, target, verdict, text='', score=None):
    """互审核（用户插话令 2026-11-24）：审同伴的成果，verdict=pass 放行 TA 交付 / fail 打回。
    可先 say(msg_type=review) 给同伴看摘要，再审。每审落档。
    score（v8.2 用户令 2026-11-25「审核带 0-100 分，低分让队友心里有数」）：可选 0~100 整数，
    None=不评分；分数落 review_log/往来档案/feed 往来流+被审人耳流通知；<80 自动附自查提醒。"""
    _require_on()
    verdict = str(verdict or '').strip().lower()
    if verdict not in ('pass', 'fail'):
        raise ValueError('verdict 只能 pass/fail（fail 须附原因 text）')
    if score is not None:
        try:
            score = int(round(float(score)))
        except (TypeError, ValueError):
            raise ValueError('score 必须是 0~100 的数字（如 92）')
        if not (0 <= score <= 100):
            raise ValueError('score 必须在 0~100 之间（收到 %s）' % score)
    text = str(text or '').strip()
    if len(text) > REVIEW_MAX_LEN:
        raise ValueError('review 意见超长 %d>%d' % (len(text), REVIEW_MAX_LEN))
    if verdict == 'fail' and not text:
        raise ValueError('verdict=fail 必须附原因（text 写清哪里不合格）')
    # 【v50 证据对称·2026-12-04 修复轮复盘】修复审计实证：互审 3 票全 pass 仍放进 2 处
    # NameError 与 1 处死代码修复——旧规则只要求 fail 附原因，pass 零证据零成本，审核者
    # 理性选择就是集体放行。现 pass 同样必须附证据（一句话说清运行/抽查了什么）；
    # 代码类交付可先 collab(action=verify, files=[改动文件]) 由通道代跑再引用其结果。
    if verdict == 'pass' and not text:
        raise ValueError('verdict=pass 也须附验证证据（text 一句话：我运行/抽查了什么、结果如何）；'
                         '零证据 pass 视同走过场——代码类交付可先 collab(action=verify, files=[改动文件]) '
                         '由通道代跑，把结果摘要贴进 text')
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        rv = t['members'].get(reviewer)
        tg = t['members'].get(target)
        if not rv or not tg:
            raise KeyError('成员不存在: %s/%s' % (reviewer, target))
        if reviewer == target:
            raise ValueError('不能审自己（互审=同伴交叉审核）')
        if rv['left'] is not None:
            raise PermissionError('审核人已退场（D8）')
        if tg['left'] is not None:
            raise PermissionError('被审人已退场，无需再审')
        # 【审核幂等·用户令 2026-12-02「连续审核十多次且没有一次真实提高作品质量」】
        # 同一审核人对同一目标的重复同向票（重复 pass/重复 fail）=空转：跳过不覆盖、不刷耳流、不重复计票，
        # 返回幂等提示引导直接收口（真实事故：复岗窗把已投过的票再投一遍，被审人耳流被刷屏误以为未过审，
        # 反复调 done 撞门禁；改判 fail→pass 属 verdict 变化不受此限，仍正常覆盖落档）。
        # 【缺陷#11 修复 2026-12-02 bravo·三次复现实证（cd181ff3）】上述幂等键原为
        # reviewer→target 二元键，不分交付物代次——被审人修完旧交付、再交新东西后，同伴
        # 对新交付的票仍被上一任务的旧票吞掉（prev_ts=旧票），新票计不进、被审人干等。
        # 修复=幂等键升维：票上记录交付代次锚 gen_done_at（被审人每次「新结论 done」刷新，
        # 复活/纯重复 done 不刷新），仅当「票上锚==被审人当前锚」才视为同一交付的重复票吞掉；
        # 锚变化=新交付→新票正常落档计票。同轮重复防刷语义不变。
        _prev = t.get('review_log', {}).get(reviewer, {}).get(target)
        _tgt_anchor = tg.get('_gen_done_at')
        # 【v3 终案 2026-12-03 charlie·行为验证实证后定案】幂等判回归 cd181ff3 原始纯等值
        # （prev.gen_done_at == 被审人当前锚，None==None 视同相等），撤销 v1「None 一律吞」
        # 与 v2 _done_hist 两轮补丁——B 组验证实证：A2「done 后冗余重投（应吞）」与
        # B1「新交付周期首票（不应吞）」在服务端状态上结构同构，任何时间戳判据原理上不可分；
        # 且 v1 把「显式重投被记录」（无害：通知仅+1条、显式动作自担、后续同代次重投仍被吞、
        # 刷屏有界自终止）当 bug，却造成 bravo 实证的「新周期预审票被跨周期误吞」（真损失），
        # 修复方向反了。纯等值判下三态全对：
        # · 同代次重复票（含双方皆 None 的预审期重复）→ 相等 → 吞（同轮防刷语义保持）；
        # · None 旧票 vs 新锚（done 后显式重投/新周期首票）→ 不等 → 正常落档计票；
        # · 锚换代后的同向重投 → 相等 → 吞。
        # 换向改判（verdict 变化）不受幂等限，语义不变。
        _should_dedupe = bool(_prev and _prev.get('verdict') == verdict
                              and _prev.get('gen_done_at') == _tgt_anchor)
        if _should_dedupe:
            return {'ok': True, 'target': target, 'verdict': verdict,
                    'score': _prev.get('score'), 'idempotent': True,
                    'prev_ts': _prev.get('ts'),
                    'tip': '重复审核已跳过（同向票幂等，不覆盖不重计）：若你是被审人想确认放行，'
                           '直接 collab(action=done) 收口即可，无需再投票'}
        t.setdefault('review_log', {}).setdefault(reviewer, {})[target] = {
            'verdict': verdict, 'text': text, 'ts': _now(), 'score': score,
            'gen_done_at': _tgt_anchor}
        # 【alpha v6.1 流程优化】审核结果即时通知被审人（进其 hear 耳流）：
        # 原先 verdict 只写 review_log，被审人感知不到「同伴已放行」，只能反复调 done 撞门禁。
        # 走 l1_log（hear L728 起遍历、codename=reviewer≠被审人必注入），review 低频不节流不刷屏。
        # 【v8.2】分数进被审人耳流（「低分让他心里有数」）；<80 附自查提醒（pass 也提醒）
        _sc = ('（评分 %d/100）' % score) if score is not None else ''
        _low = ('，⚠分数偏低（<80）：请对照审核意见自查改进，不必等打回'
                if score is not None and score < 80 else '')
        t.setdefault('l1_log', []).append(
            {'ts': _now(), 'ts_str': _ts_str(), 'codename': reviewer,
             'text': '[审核] %s %s 了你的交付%s%s%s%s' % (
                 reviewer, '通过' if verdict == 'pass' else '打回',
                 _sc,
                 ('：' + text) if text else '',
                 _low,
                 '，现在可以 collab(action=done) 交付了' if verdict == 'pass' else '，修复后再请 TA 审核')})
    _archive(team_id, 'review', reviewer,
             '%s → %s：%s%s%s' % (reviewer, target,
                                  '通过' if verdict == 'pass' else '打回',
                                  _sc, ('：' + text) if text else ''))
    _save_teams()   # 【v5.1】互审组态落盘（done 门禁判定跨重载成立的关键）
    return {'ok': True, 'target': target, 'verdict': verdict, 'score': score,
            'tip': ('TA 现在可以 done 交付了' if verdict == 'pass'
                    else 'TA 需修复后再次请你审核，pass 前无法交付')}


def collect(team_id):
    """收口汇总（父对话收口箭头回注用）：任务 + 父指针 + 全员结论。
    done_text 优先；未上报完成的成员给可见占位（缺员不静默）。
    【修复FX#2 2026-11-24】flag 被环境复位（teardown/热重载）时不再炸「feature
    flag 关闭」——组内存档案若还在就照常汇总（收口=只读，清档与否不该拦它）；
    内存档案也没了则降级读磁盘 transcript 兜底，保证父对话永远能拿到收口材料。
    """
    try:
        _require_on()
    except PermissionError:
        with _lock:
            t = teams.get(team_id)
        if t is not None:
            pass  # 组还在内存：flag 亮灯自愈后走正常汇总路径
        else:
            txt = read_archive(team_id)
            if txt.strip():
                return {'ok': True, 'team_id': team_id, 'task': '(组已清档，从协作档案恢复)',
                        'parent_chat_id': '', 'all_done': None,
                        'done_count': None, 'member_count': None,
                        'summary': txt[-4000:]}
            raise  # 档案也没有：维持原语义如实报错
        enable()  # 只读路径的前置自愈：组仍在，点亮 flag 后继续正常汇总
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        mems = sorted(t['members'].items())
        lines = []
        done_cnt = 0
        for cn, m in mems:
            dt = m.get('done_text')
            if dt:
                done_cnt += 1
                lines.append('【%s · %s 完成】%s' % (cn, _ts_str(m.get('done_at')), dt))
            else:
                st = '工作中' if m.get('left') is None else '已退场'
                lines.append('【%s · ⚠ 未上报完成（%s）】无 done 结论' % (cn, st))
        # 【v13.1 黑板钉区·收口带出·charlie 2026-11-30】钉区是「当前最关键状态」，置顶带出
        for p in (t.get('pin_log') or []):
            lines.append('【📌钉·%s】%s' % (p.get('by') or '?', str(p.get('text') or '')[:200]))
        # 【v4.8 笔·收口带出便签】note() tip 承诺「status/collect 可见」——collect 兑现：
        # 收口汇总带上全组便签，未消费的记账内容不随组清档丢失（alpha 补缺 2026-11-24）
        for n in (t.get('note_log') or []):
            lines.append('【便签·%s→%s】%s' % (n.get('by') or '?', n.get('to') or '全组', str(n.get('text') or '')[:200]))
        # 【v40 协作质量分 L3·bravo】收口带组级质量分：有自报成员出均分+逐人三轴；
        # 无自报不惩罚（轻交付不产分），quality_summary=None 表示本组无质量数据。
        _qs, _scores = {}, []
        for _cn, _mm in mems:
            _q = _mm.get('quality')
            if isinstance(_q, dict):
                _qs[_cn] = _q
                if _q.get('self_score') is not None:
                    _scores.append(int(_q['self_score']))
        quality_summary = None
        if _qs:
            quality_summary = {'scored_members': len(_qs),
                               'avg_self_score': round(sum(_scores) / len(_scores), 1) if _scores else None,
                               'members': _qs}
        return {'ok': True, 'team_id': team_id, 'task': t['task'],
                'parent_chat_id': t.get('parent_chat_id', ''),
                'all_done': bool(mems) and done_cnt == len(mems),
                'done_count': done_cnt, 'member_count': len(mems),
                'quality_summary': quality_summary,
                'summary': '\n'.join(lines)}


# ---------------------------------------------------------------------------
# 【v5 charlie 2026-11-24】眼·feed：协作师动态可视化只读聚合接口
# 前端 ZFCollab.startLiveFx 每 2.5s 轮询 /api/plugin/collab/feed?team=..&since=..，
# 把全组实况渲染成「协作师活体头像」动画（思考/说话/被插话/输入/完成/待命），
# 让人类一眼看出每个协作师窗正在干什么——兑现「跨窗涟漪归二期」的欠账。
# 设计约束：
#   —— 纯只读：不写任何状态、不产生回执义务（与 say/inject/review 的写语义严格分离）；
#   —— 组不存在返回 ok=False 而非抛异常（动态面板静默降级，绝不 500）；
#   —— since 增量：只回比 since 新的 says/injects，省带宽；server_ts 供前端推进水位。
# ---------------------------------------------------------------------------

def feed(team_id, since_ts=0.0, before_ts=0.0, limit=0):
    """眼·feed（动态可视化数据源，前端轮询用）：
    members 全员状态行（status/left/done_at/ear）+ 增量 says/injects + 水位。
    【v50 向上翻页 2026-12-07·用户令「信息太长只显示最后100条+向上加载」】
    before_ts>0 时进入历史翻页模式（与增量模式互斥）：合并六类日志中 ts<before_ts
    的条目按新→旧排序取 limit 条（默认 50，上限 200），返回 items/has_more/oldest_ts——
    前端「⬆ 加载更早」按钮每次 prepend 一页，主视图常态只渲染最近 100 条，
    避免大历史一次全量渲染拖慢面板。"""
    _require_on()
    with _lock:
        t = teams.get(team_id)
        if t is None:
            return {'ok': False, 'error': '组不存在: %s' % team_id}
        # 【v50】历史翻页模式：六类日志统一池 → 新→旧 → 截页
        _bf = float(before_ts or 0.0)
        if _bf > 0:
            try:
                _lim = max(1, min(200, int(limit or 50)))
            except (ValueError, TypeError):
                _lim = 50
            _pool = []
            for e in (t.get('say_log') or []):
                if e.get('ts', 0) < _bf:
                    _pool.append({'kind': 'say', 'ts': e.get('ts', 0), 'ts_str': e.get('ts_str', ''),
                                  'codename': e.get('codename'), 'to': e.get('to'),
                                  'type': e.get('type', 'progress'), 'severity': e.get('severity', 'normal'),
                                  'text': str(e.get('text') or '')[:600]})
            for e in (t.get('user_log') or []):
                if e.get('ts', 0) < _bf:
                    _pool.append({'kind': 'say', 'ts': e.get('ts', 0), 'ts_str': e.get('ts_str', ''),
                                  'codename': '_user', 'to': None, 'type': 'progress', 'severity': 'normal',
                                  'text': str(e.get('body') or e.get('text') or '')[:600],
                                  'nos': e.get('nos') or [], 'images': e.get('images') or [],
                                  'risk': e.get('risk') or '', 'answered': True})
            for e in (t.get('inject_log') or []):
                if e.get('ts', 0) < _bf:
                    _pool.append({'kind': 'inject', 'ts': e.get('ts', 0), 'ts_str': e.get('ts_str', ''),
                                  'id': e.get('id'), 'from': e.get('from'), 'to': e.get('to'),
                                  'answered': bool(e.get('answered')),
                                  'text': str(e.get('text') or '')[:400]})
            for e in (t.get('note_log') or []):
                if e.get('ts', 0) < _bf:
                    _pool.append({'kind': 'note', 'ts': e.get('ts', 0), 'ts_str': e.get('ts_str', ''),
                                  'by': e.get('by'), 'to': e.get('to'),
                                  'text': str(e.get('text') or '')[:400]})
            for e in (t.get('done_log') or []):
                if e.get('ts', 0) < _bf:
                    _pool.append({'kind': 'done', 'ts': e.get('ts', 0), 'ts_str': '',
                                  'codename': e.get('codename'),
                                  'text': str(e.get('text') or '')[:300]})
            for rv, tg_map in (t.get('review_log') or {}).items():
                for tg, e in (tg_map or {}).items():
                    if (e or {}).get('ts', 0) < _bf:
                        _pool.append({'kind': 'review', 'ts': (e or {}).get('ts', 0), 'ts_str': '',
                                      'from': rv, 'to': tg, 'verdict': (e or {}).get('verdict'),
                                      'score': (e or {}).get('score'),
                                      'text': str((e or {}).get('text') or '')[:200]})
            _pool.sort(key=lambda x: x.get('ts', 0), reverse=True)
            _total_older = len(_pool)
            _page = _pool[:_lim]
            return {'ok': True, 'team_id': team_id, 'task': t.get('task', ''),
                    'items': _page, 'has_more': _total_older > _lim,
                    'oldest_ts': (_page[-1].get('ts', 0) if _page else 0),
                    'total_older': _total_older, 'now': _now()}
        since = float(since_ts or 0.0)
        members = {}
        for cn, m in (t.get('members') or {}).items():
            members[cn] = {
                'status': m.get('status') or 'working',
                'left': bool(m.get('left')),
                'done_at': m.get('done_at'),
                'ear': int(m.get('ear', 1)),
            }
        says = [{'ts': e.get('ts', 0), 'ts_str': e.get('ts_str', ''),
                 'codename': e['codename'], 'to': e.get('to'),
                 'type': e.get('type', 'progress'),
                 'severity': e.get('severity', 'normal'),
                 # 【沟通力升级 2026-11-24 用户令「沟通还是很少很弱」】面板 say 预览
                 # 120→600 字（面板是用户观察 AI 互听的主窗口，120 字只剩半句）
                 'text': str(e.get('text') or '')[:600]}
                for e in (t.get('say_log') or []) if e.get('ts', 0) > since]
        inj = [{'ts': e.get('ts', 0), 'ts_str': e.get('ts_str', ''),
                'id': e.get('id'), 'from': e.get('from'), 'to': e.get('to'),
                'answered': bool(e.get('answered')),
                # 【沟通力升级 2026-11-24】补 text 字段——此前面板拿不到插话内容，
                # 只能渲染「等待回应」占位符（用户粘贴3 铁证），现透传真实内容
                'text': str(e.get('text') or '')[:400]}
               for e in (t.get('inject_log') or []) if e.get('ts', 0) > since]
        # 【v13 干活动作上屏 2026-11-28 charlie】便签+完成上报合成进往来流（此前只有说话才上屏，
        # 埋头干活时切组=白板——用户 2026-11-28 反馈实锤；work_stream 改进项）
        notes = [{'ts': e.get('ts', 0), 'ts_str': e.get('ts_str', ''),
                  'by': e.get('by'), 'to': e.get('to'),
                  'text': str(e.get('text') or '')[:400]}
                 for e in (t.get('note_log') or []) if e.get('ts', 0) > since]
        dones = [{'ts': e.get('ts', 0), 'ts_str': '',
                  'codename': e.get('codename'),
                  'text': str(e.get('text') or '')[:300]}
                 for e in (t.get('done_log') or []) if e.get('ts', 0) > since]
        # 【v8.2 用户令「审核带 0-100 分」】往来流透出互审记录（含分数），📡 面板渲染
        revs = []
        for rv, tg_map in (t.get('review_log') or {}).items():
            for tg, e in (tg_map or {}).items():
                if (e or {}).get('ts', 0) > since:
                    revs.append({'ts': (e or {}).get('ts', 0), 'ts_str': '',
                                 'from': rv, 'to': tg,
                                 'verdict': (e or {}).get('verdict'),
                                 'score': (e or {}).get('score'),
                                 'text': str((e or {}).get('text') or '')[:200]})
        revs.sort(key=lambda x: x.get('ts', 0))
        newest = 0.0
        for e in (t.get('say_log') or []) + (t.get('inject_log') or []) \
                + (t.get('note_log') or []) + (t.get('l1_log') or []) \
                + (t.get('done_log') or []):
            ts = e.get('ts', 0)
            if ts > newest:
                newest = ts
        # 【v11 看板 2026-11-28 charlie】feed 顺带看板全景（惰性导入 collab_board 防环；
        # 任何异常降级 None 不炸流）——面板轮询零新增路由，热生效免重启
        try:
            import collab_board as _cb
            _board = _cb.board_feed_data(team_id)
        except Exception:
            _board = None
        # 【v34 往来真值 2026-11-30 charlie】服务端全量日志计数（不受 -30 截断、不受前端
        # 切组/聚合清水位重拉影响）：治「往来249虚高9倍」——根因=前端自累计 additions 在
        # 切组/聚合观察/v31自动切组时清水位+_fsSeen 重拉全史，历史被反复重复计入。
        # 前端改为直接赋值本字段（无字段时回退旧自累计，兼容旧 server）。
        _traffic = sum(len(t.get(k) or []) for k in
                       ('say_log', 'inject_log', 'note_log', 'done_log'))
        _traffic += sum(1 for tg_map in (t.get('review_log') or {}).values()
                        for _e in (tg_map or {}).values())
        # 【v43.3】中控台用户消息上屏（alpha 2026-12-01，修 bravo v43.2 移交的实锤：
        # feed.says 只投影 say_log，而用户广播走 l1_log、user_log 只进翻页接口——
        # 前端「👤 用户」气泡渲染路径（collab.js codename==='_user'）是死代码，
        # 用户消息在协作对话流主面板永远不显示）。修法：feed 只读侧把 user_log
        # 合成进 says（codename=_user，带 nos 看板序号透传），不写 say_log、
        # 不动 hear/回执语义；增量水位无需 care——user_say 本就写 l1_log 推 server_ts。
        # 【v43.4 二期件③「问答回答即✓」alpha 2026-12-01】只读合成 answered：用户消息之后若有
        # 任何成员真实往来（say/inject/note，自动排除系统口吻）即视为「已回应」——前端 #N 徽章
        # 从⏳待回应翻绿✓。零写副作用（不动任何日志），与看板状态并存：看板有精确状态时优先显示。
        try:
            _mtimes = [x.get('ts', 0) for x in (t.get('say_log') or [])
                       if not str(x.get('codename') or '').startswith('_')]
            _mtimes += [x.get('ts', 0) for x in (t.get('inject_log') or [])]
            _mtimes += [x.get('ts', 0) for x in (t.get('note_log') or [])]
            says = says + [{'ts': e.get('ts', 0), 'ts_str': e.get('ts_str', ''),
                            'codename': '_user', 'to': None, 'type': 'progress',
                            'severity': 'normal',
                            'text': str(e.get('body') or e.get('text') or '')[:600],
                            'nos': e.get('nos') or [], 'seq': e.get('seq'),
                            'images': e.get('images') or [],
                            'risk': e.get('risk') or '',
                            'answered': any(mt > e.get('ts', 0) for mt in _mtimes)}
                           for e in (t.get('user_log') or []) if e.get('ts', 0) > since]
            says.sort(key=lambda x: x.get('ts', 0))
        except Exception:
            pass  # 合成失败降级为无用户消息，绝不炸 feed
        return {'ok': True, 'team_id': team_id, 'task': t.get('task', ''),
                'members': members,
                'says': says[-30:], 'injects': inj[-30:], 'reviews': revs[-30:],
                'notes': notes[-30:], 'dones': dones[-30:],
                'board': _board,
                'pins': _pins_brief(t), 'done_briefs': _done_briefs(t),
                'inj_open': sum(1 for e in (t.get('inject_log') or []) if not e.get('answered')),
                'note_count': len(t.get('note_log') or []),
                'traffic_total': _traffic,
                'server_ts': newest, 'now': _now()}
feed._v433 = True   # 【v43.3 alpha】feed 合成 _user 消息补丁版本标记：main.py feed 路由
                    # 热载条件据此探测（getattr(cc.feed,'_v433')），旧缓存自动 reload，零重启激活
feed._v434 = True   # 【v43.4 二期 alpha】feed 升级标记（answered/images/risk 字段 + 图片路由
                    # _v434），main.py 两条路由的热载探测升到 _v434——旧缓存缺标记即 reload
feed._v435 = True   # 【v50 向上翻页 2026-12-07】feed 加 before_ts/limit 历史翻页模式（items/has_more/
                    # oldest_ts），main.py feed 路由热载探测升到 _v435——旧缓存缺标记即 reload


# ---------------------------------------------------------------------------
# v12 通道健康自愈（战略令「永不孤立」·bravo 2026-11-28）：
# 用户令「永不孤立，全链路实时协商无一言堂」——孤立先要可见才能自愈。
# health=只读体检器官：两张体检单（health_report 组内体检 / health_scan 全站巡检），
# 输出孤立四信号（组死/成员卡/插话悬空/审核停滞），AI 照单自救不猜。
# 设计红线：零后台线程、零写副作用（不动水位不落盘）、异常逐段降级不整体炸——
# 体检器官绝不能自己成为新的故障点。flag 关时仍可体检（读史/善后正是 flag 关后的场景）。
# ---------------------------------------------------------------------------
# 【TTL 实测口径】体检 TTL 一律引用 STATE_TEAM_TTL 单一真源（7天），不另设常量防漂移
HEALTH_TTL = STATE_TEAM_TTL


def health_clock():
    """health 全域时钟：优先 _now()（进程内单调）；注册表异常时退化 time.time()。
    统一口径防「组龄用单调钟、巡检用墙钟」的漂移误报。"""
    try:
        return _now()
    except Exception:
        return time.time()


def health_report(team_id):
    """组内体检单（v12）：组存活性/TTL 余量/成员卡点/未回应插话/看板卡点。
    纯只读；逐成员逐段降级（一个脏成员不炸整单）。组不存在也返回 alive=False 而非抛异常
    （体检不能比被体检对象先死——组丢了正是要报告的病，不是体检工具的错）。"""
    now = health_clock()
    try:
        t = teams.get(team_id)
    except Exception:
        t = None
    alive = isinstance(t, dict)
    created = 0.0
    if alive:
        try:
            created = float(t.get('created') or 0.0)
        except (TypeError, ValueError):
            created = 0.0

    members = {}
    if alive:
        # ——成员体检：status/left/done/义务数/待审数；异常逐成员降级——
        for cn, m in (t.get('members') or {}).items():
            try:
                duties_n = 0
                try:
                    duties_n = len(get_duties(team_id, cn))
                except Exception:
                    pass
                pend_rev = 0
                try:
                    pend_rev = sum(1 for x in (t.get('task_board') or {}).get('tasks') or []
                                   if x.get('status') == 'pending_review'
                                   and x.get('assignee') != cn
                                   and cn not in (x.get('reviews') or {}))
                except Exception:
                    pass
                members[cn] = {'status': str(m.get('status') or 'working'),
                               'left': bool(m.get('left')),
                               'done': bool(m.get('done_at')),
                               'chat_id': str(m.get('chat_id') or ''),
                               'duties': duties_n,
                               'pending_review': pend_rev}
            except Exception as _me:
                members[cn] = {'error': str(_me)}

    inj_open = []
    if alive:
        # ——孤立头号信号：定向插话发了没人回（悬空插话=协商链路断裂现场）——
        try:
            inj_open = [{'id': e.get('id'), 'from': e.get('from'), 'to': e.get('to'),
                         'ts_str': e.get('ts_str', ''),
                         'text': str(e.get('text') or '')[:100]}
                        for e in (t.get('inject_log') or []) if not e.get('answered')]
        except Exception:
            inj_open = []

    board = None
    if alive:
        # ——看板卡点：审核停滞=协作循环卡壳的直接信号（queued 没人领/in_progress 没人交）——
        try:
            _btasks = (t.get('task_board') or {}).get('tasks') or []
            board = {'total': len(_btasks),
                     'queued': sum(1 for x in _btasks if x.get('status') == 'queued'),
                     'in_progress': sum(1 for x in _btasks if x.get('status') == 'in_progress'),
                     'pending_review': sum(1 for x in _btasks if x.get('status') == 'pending_review'),
                     'completed': sum(1 for x in _btasks if x.get('status') == 'completed'),
                     'tasks': [{'no': x.get('no'), 'title': str(x.get('title') or '')[:40],
                                'status': x.get('status'), 'assignee': x.get('assignee')}
                               for x in _btasks[-10:]]}
        except Exception:
            board = None

    age_days = max(0.0, (now - created) / 86400.0) if alive else None
    rep = {'ok': True, 'mode': 'report', 'team_id': team_id, 'alive': alive,
           'age_days': round(age_days, 3) if age_days is not None else None,
           'ttl_days_left': max(0.0, round((HEALTH_TTL - (now - created)) / 86400.0, 3)) if alive else None,
           'members': members,
           'inj_open': inj_open,
           'board': board,
           'ts_str': _ts_str(now)}
    return rep


def health_scan():
    """全站巡检（v12·体检器官第二张单）：扫注册表全部组找孤立信号，纯只读。
    注册表空/异常时降级清点磁盘档案数（换代后「组历史还在」的证据）。"""
    out = {'ok': True, 'mode': 'scan',
           'enabled': False, 'flag': bool(_flag.get('on')),
           'teams': [], 'archives_count': None, 'now_str': _ts_str()}
    try:
        out['enabled'] = bool(is_enabled())
    except Exception:
        pass
    try:
        now = health_clock()
        for tid in list(teams.keys()):
            t = teams.get(tid)
            if not isinstance(t, dict):
                out['teams'].append({'team_id': tid, 'error': '注册表脏条目（非 dict）'})
                continue
            try:
                created = float(t.get('created') or 0.0)
            except (TypeError, ValueError):
                created = 0.0
            ttl_left = (HEALTH_TTL - (now - created)) / 86400.0
            ms = t.get('members') or {}
            # ——孤立四信号之一：悬空插话——
            try:
                inj_open = [e for e in (t.get('inject_log') or []) if not e.get('answered')]
            except Exception:
                inj_open = []
            all_done = bool(ms) and all((m.get('done_at') or m.get('left')) for m in ms.values())
            alive_team = (not all_done) and (ttl_left > 0)
            pend_rev = []
            try:
                pend_rev = [x.get('no') for x in (t.get('task_board') or {}).get('tasks') or []
                            if x.get('status') == 'pending_review']
            except Exception:
                pend_rev = []
            out['teams'].append({
                'team_id': tid, 'task': str(t.get('task') or '')[:120],
                'created_str': _ts_str(created),
                'age_days': round(max(0.0, (now - created) / 86400.0), 3),
                'ttl_days_left': round(ttl_left, 3),
                'n_members': len(ms),
                'alive': alive_team,
                'inj_open': len(inj_open),
                'all_done': all_done,
                'pending_review': pend_rev[:10],
                'statuses': {cn: str((m or {}).get('status')) for cn, m in ms.items()},
            })
    except Exception as _e:
        out['teams_error'] = str(_e)
    # ——档案盘清点：注册表之外的组历史仍在盘上（重启/换代后可 history 读回）——
    try:
        out['archives_count'] = len(list_archives())
    except Exception:
        out['archives_count'] = None
    return out


# ---------------------------------------------------------------------------
# v43 中控输入台（用户令 2026-12-01「总输入台+项目经理+永不丢失+序号对勾」alpha 执笔）
# 用户在协作对话流面板直接发消息：落 user_log（落盘不丢、可翻页）+ 图片落盘 private/
# + 自动进看板（board_add_tasks created_by_override='用户'，带 seq 序号）+ 全组耳流广播。
# 用户身份只放行「发消息」这一个动作（charlie 三闸：后端签发 _verified，组员端只读防伪造）。
# ---------------------------------------------------------------------------
USER_TEXT_MAX = 2000
USER_IMAGES_MAX = 4
USER_IMG_MAX_BYTES = 8 * 1024 * 1024
USER_LOG_KEEP = 400          # 每组保留最近 400 条（协议头瘦身同口径），TTL 内翻页足够
_USER_RISK_WORDS = ('删库', 'rm -rf', 'format ', 'git push', '重装系统', '装机', '架构变更', '删文件', 'drop table')


def _user_upload_dir(team_id):
    """用户贴图落盘目录：private/记忆/协作档案/<team>/uploads/（绝不进 public，HTTP 直读红线）"""
    import os as _os
    _tid = _safe_tid(team_id)  # 【v52#160】白名单化，穿出即抛
    d = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                      '..', '..', 'private', '记忆', '协作档案', _tid, 'uploads')
    d = _os.path.abspath(d)
    _os.makedirs(d, exist_ok=True)
    return d


def user_say(team_id, text, images=None):
    """总输入台发消息（用户身份专用通道）。
    images: [{'name','b64'}]（base64 无 data: 前缀）；单张 ≤8MB、单次 ≤4 张。
    流程：图片落盘 → 看板建卡（seq 序号）→ user_log 落盘 → 全组耳流广播。
    返回 {'ok','nos','entry','total'}；nos=看板序号（前端 ✓ 对勾数据源）。"""
    _require_on()
    team_id = str(team_id or '').strip()
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
    text = str(text or '').strip()
    if not text and not images:
        raise ValueError('消息不能为空')
    if len(text) > USER_TEXT_MAX:
        raise ValueError('消息超长 %d>%d——请拆分发送' % (len(text), USER_TEXT_MAX))
    images = images or []
    if not isinstance(images, list) or len(images) > USER_IMAGES_MAX:
        raise ValueError('图片单次最多 %d 张' % USER_IMAGES_MAX)
    # ① 图片落盘（扩展名白名单；@图片N 标记在正文尾部追加，前端可回显缩略图）
    import os as _os
    import base64 as _b64
    import re as _re
    updir = _user_upload_dir(team_id)
    saved = []
    for i, im in enumerate(images or []):
        try:
            raw = _b64.b64decode(str((im or {}).get('b64') or ''), validate=False)
        except Exception:
            raise ValueError('第 %d 张图片 base64 解码失败' % (i + 1))
        if not raw:
            raise ValueError('第 %d 张图片为空' % (i + 1))
        if len(raw) > USER_IMG_MAX_BYTES:
            raise ValueError('第 %d 张图片超 8MB（%d 字节）' % (i + 1, len(raw)))
        name = str((im or {}).get('name') or '')
        ext = _os.path.splitext(name)[1].lower()
        if ext not in ('.png', '.jpg', '.jpeg', '.gif', '.webp', '.bmp'):
            ext = '.png'
        fn = 'u%d_%d%s' % (int(_now() * 1000), i + 1, ext)
        with open(_os.path.join(updir, fn), 'wb') as f:
            f.write(raw)
        saved.append({'file': fn, 'size': len(raw)})
    # ② 组装正文（@图片N 引用标记，同聊天软件习惯——用户令「输入框出@图片1」）
    body = text
    if saved:
        marks = ' '.join('@图片%d' % (i + 1) for i in range(len(saved)))
        body = ((text + '\n' + marks) if text else marks).strip()
    # ③ 看板建卡（每条消息=一卡带 seq 序号；用户身份直派——board 层 created_by_override）
    nos = []
    board_err = None
    try:
        import collab_board as _cb
        title = _re.sub(r'\s+', ' ', body)[:60]
        r = _cb.board_add_tasks(team_id, '_', [{'title': title, 'detail': body[:1500]}],
                                auto_assign=True, created_by_override='用户')
        nos = [int(x) for x in (r.get('added') or [])]
    except Exception as _be:
        board_err = str(_be)   # 看板满/组态异常不拦消息本身：消息照常落盘广播，序号留空
    # ④ charlie 三闸·高危标记（只标记提醒，升级拍板二期）
    risk = 'high' if any(w in body.lower() or w in body for w in _USER_RISK_WORDS) else ''
    # ⑤ user_log 落盘（重启不丢的核心；_save_teams 随组档案原子落盘）
    now = _now()
    entry = {'ts': now, 'ts_str': _ts_str(now), 'text': text, 'body': body[:3000],
             'images': saved, 'nos': nos, 'risk': risk, 'verified': True,
             'project_id': str(t.get('project_id') or '')}
    with _lock:
        ul = t.setdefault('user_log', [])
        entry['seq'] = len(ul) + 1
        ul.append(entry)
        if len(ul) > USER_LOG_KEEP:
            del ul[:-USER_LOG_KEEP]
    _save_teams()
    # ⑥ 全组耳流广播（项目经理 hub 与一线组员都收到；系统口吻 _user 不欠回执）
    _board_notify_peers(team_id, '_user',
                        '【用户总台】新消息%s：%s——请%s拆解/确认并派单，各线组员 collab(action=task_claim) 领活'
                        % (('（看板 #%s）' % '、'.join(str(n) for n in nos)) if nos else '（待看板分配）',
                           body[:600],
                           ('项目经理(' + str(t.get('hub') or 'hub') + ')') if t.get('hub') else '项目经理'))
    return {'ok': True, 'nos': nos, 'entry_seq': entry.get('seq'),
            'images': saved, 'risk': risk,
            **({'board_err': board_err} if board_err else {})}


def user_log_page(team_id, limit=30, offset=0):
    """用户消息流翻页（新→旧；limit 默认 30；offset 向更早翻）。只读，重启不丢。"""
    _require_on()
    try:
        limit = max(1, min(100, int(limit)))
        offset = max(0, int(offset))
    except (TypeError, ValueError):
        limit, offset = 30, 0
    with _lock:
        t = teams.get(team_id)
        if not t:
            raise KeyError('team 不存在: %s' % team_id)
        ul = t.get('user_log') or []
        newest_first = list(reversed(ul))
        page = newest_first[offset:offset + limit]
        items = [{'seq': e.get('seq'), 'ts_str': e.get('ts_str'),
                  'text': str(e.get('text') or '')[:300], 'body': str(e.get('body') or '')[:800],
                  'images': e.get('images') or [], 'nos': e.get('nos') or [],
                  'risk': e.get('risk') or '', 'verified': bool(e.get('verified'))}
                 for e in page]
        return {'ok': True, 'team_id': team_id, 'total': len(ul),
                'items': items, 'has_more': (offset + limit) < len(ul)}


# 【v43.4 二期件①「贴图缩略图回显」alpha 2026-12-01】协作流用户消息图片鉴权直读路由。
# 图片落盘在 private/记忆/协作档案/<team>/uploads/（HTTP 不可直读目录），本路由是唯一出口：
# 白名单校验（防路径穿越）+ 组档案存在性校验（防瞎猜 URL 蹭图）+ .bak 不可读。
# main.py 已按二进制分支接住（collab_image 路由热载标记 cc.user_image._v434）。
def user_image(team_id, fname):
    """读协作档案用户上传图片，返回 (bytes, content_type)；校验不过抛 ValueError/KeyError。"""
    import re as _re  # 【v43.4 修复】模块级无 _re 别名（NameError 实锤于上线复测），局部导入自洽
    _require_on()
    tid = str(team_id or '').strip()
    if not tid or len(tid) > 64 or any(c in tid for c in '/\\..:'):
        raise ValueError('team_id 不合法')
    fn = str(fname or '').strip()
    if not _re.fullmatch(r'u\d+_\d+\.(png|jpg|jpeg|gif|webp|bmp)', fn):
        raise ValueError('文件名不合法')
    with _lock:
        if tid not in teams:
            raise KeyError('team 不存在')
    p = os.path.join(_user_upload_dir(tid), fn)
    if not os.path.isfile(p):
        raise ValueError('图片不存在或已清理')
    ext = fn.rsplit('.', 1)[1].lower()
    ctype = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
             '.gif': 'image/gif', '.webp': 'image/webp', '.bmp': 'image/bmp'}.get(ext, 'image/png')
    with open(p, 'rb') as f:
        return f.read(), ctype


user_image._v434 = True  # main.py 图片路由热载探测标记


# ---------------------------------------------------------------------------
# 【战役B·默认入组 2026-12-05 bravo】新建对话自动入组核心（lp-collab-everyone 步骤3）
# 语义：新窗领空余北约音标席入最合适活组；无组/全满 → ok=false 不建组（保持老语义）。
# 修正 _employee_auto_bind 旧断链（bind_chat_id 要求成员已存在，直接 bind 空席必失败）。
# ---------------------------------------------------------------------------

def _autobind_pick_team(chat_id):
    """选最合适的活组：本窗所属组(回归) > 未全员收口 > 最近活跃。锁内调用安全
    （_last_active_of 文档已声明 RLock 可重入）。返回 team_id 或 ''。"""
    best, best_key = '', None
    now = _now()
    with _lock:
        for tid, t in teams.items():
            ms = t.get('members') or {}
            if not isinstance(ms, dict):
                continue
            alive = [cn for cn, v in ms.items()
                     if isinstance(v, dict) and not v.get('left')]
            if not alive:
                continue  # 全员退场的空组不进
            done_all = all((ms.get(cn) or {}).get('done_at') for cn in alive
                           if isinstance(ms.get(cn), dict))
            latest = 0.0
            for cn in alive:
                la = _last_active_of(t, cn)
                sec = la.get('idle_sec')
                if sec is not None:
                    latest = max(latest, now - float(sec))
            key = (
                0 if (chat_id and str(t.get('parent_chat_id') or '') == str(chat_id)) else 1,
                0 if not done_all else 1,
                -latest,
            )
            if best_key is None or key < best_key:
                best, best_key = tid, key
    return best


def autobind_chat(chat_id='', team_id=''):
    """新建对话自动入组：领空席 join 绑窗，返回协议头材料。幂等可重入。
    返回 {ok, bound, team_id, codename, ear_token, members, reason}"""
    _require_on()
    chat_id = str(chat_id or '').strip()
    if not chat_id:
        return {'ok': False, 'bound': False, 'reason': 'no_chat_id'}
    with _lock:
        # 幂等①：本窗已绑某组某席 → 直接返回既有身份（重启/刷新重复调用不换席）
        for tid, t in teams.items():
            for cn, v in (t.get('members') or {}).items():
                if str(v.get('chat_id') or '') == chat_id:
                    return {'ok': True, 'bound': True, 'already': True,
                            'team_id': tid, 'codename': cn,
                            'ear_token': v.get('ear_token') or '',
                            'members': sorted((t.get('members') or {}).keys())}
    # 选组+领席+入组全程持锁（RLock 可重入，join_team 内部再取锁安全），
    # 消除「查空席→join」两段锁之间的席位竞态。
    tid = str(team_id or '').strip() or _autobind_pick_team(chat_id)
    if not tid:
        return {'ok': False, 'bound': False, 'reason': 'no_active_team'}
    with _lock:
        t = teams.get(tid)
        if not t:
            return {'ok': False, 'bound': False, 'reason': 'team_not_found'}
        free = [cn for cn in VALID_CODENAMES if cn not in t['members']]
        if not free:
            return {'ok': False, 'bound': False, 'reason': 'seats_full',
                    'team_id': tid}
        seat = free[0]
        r = join_team(tid, seat, note='【默认入组】新建对话自动入席', new_chat_id=chat_id)
        if not (r or {}).get('ok'):
            return {'ok': False, 'bound': False, 'reason': 'join_failed',
                    'detail': str((r or {}).get('error') or '')[:120], 'team_id': tid}
        # 【关键二跳】join_team 新建席位 chat_id 初始为空（L1105），new_chat_id 仅在
        # 「席位已存在」回绑分支生效；新席位的窗绑定按设计由 bind_chat_id 报到（L1168）。
        # 此处立即补绑，否则幂等扫描（v.chat_id==chat_id）永远不命中 → 同窗重调会占双席。
        try:
            bind_chat_id(team_id=tid, codename=seat, chat_id=chat_id)
        except Exception:
            pass  # 二跳失败不回滚 join（窗侧请求经 collab_inject 还会再报到）
        return {'ok': True, 'bound': True, 'team_id': tid, 'codename': seat,
                'ear_token': r.get('token') or '',
                'members': sorted((t.get('members') or {}).keys())}
