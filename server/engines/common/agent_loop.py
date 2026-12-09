# -*- coding: utf-8 -*-
"""Agent循环 —— 由 seg1+seg2 合并还原为单文件（语义与原 exec 拼接版一致）"""

# -*- coding: utf-8 -*-
# 【20261123 修复】S3重构(ee1c0e63)把本段错误地留在模块级，_build_tool_pipeline 只剩 docstring 返回 None，
# 854 行拿到 None 后每轮工具调用 TypeError——蜂群/MCP/sys_*/iApp 四层注入对全部引擎静默失效。
# 现按函数 docstring 的设计意图整段回归函数体并 return _iapp_exec_wrap（外层→内层：iapp→sys→mcp→swarm→引擎）。
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
common/agent_loop.py - 通用服务端 agent 循环内核（引擎无关，可插拔）

设计（从 codex-cli turn.rs 取精髓重写，不照搬）：
- 循环内核只负责「调模型 -> 有工具调用就交给引擎执行 -> 结果回填 -> 再调模型」
- 每轮工具调用全部交给引擎自己的 execute_tool_calls 处理：
  * codex_style 有单步纪律（一轮只放行1个）+ 三档审批 -> 内核不感知
  * pi_style / deepseek_direct 可有自己的节奏
- MAX_TURNS 防失控；每轮消息由引擎钩子（compact_messages）压缩（可选）
- 上游 HTTP 调用复用 ctx['target_url'] / ctx['headers']（proxy 已还原密钥）

接口：
    run_agent_loop(engine_id, engine_mod, messages, ctx, on_event=None)
        -> OpenAI 兼容响应 dict（choices[0].message.content 为最终文本）

引擎钩子（全部可选，通过 hasattr 探测）：
    validate_messages(messages) -> messages
    compact_messages(messages)  -> messages
    get_tool_schemas()          -> list[dict]
    execute_tool_calls(tool_calls, ctx) -> list[{tool_call_id, role:'tool', content, _ok}]
"""

import os
import json
import time
import urllib.request
import urllib.error

from util_log import get_logger

log = get_logger('agent_loop')
# 【L1 双循环并轨 2026-12-06 bravo（组 collab_1796559924270_f5f0）】
# 特性单源化：HPCD 压缩 / A1 阈值可配 / token 预算口径，与 loop_s 共用 loop_features。
# 导入失败=全部降级回本文件原逻辑（fail-open，零行为变化），绝不影响主循环。
try:
    import loop_features as _lf
except Exception:
    _lf = None
MAX_TURNS = 50               # 循环上限，防失控
try:
    MAX_TURNS = max(10, int(os.environ.get('ZF_MAX_TURNS', '') or MAX_TURNS))  # 可用 ZF_MAX_TURNS 环境变量覆盖
except ValueError:
    pass
# 【A1 预算硬上限】ZF_MAX_ROUNDS 为 MAX_TURNS 的别名（更低者生效），两开关互为兼容
try:
    MAX_TURNS = min(MAX_TURNS, max(3, int(os.environ.get('ZF_MAX_ROUNDS', '') or MAX_TURNS)))
except ValueError:
    pass

# 【v5.5.5 不中断改造】到达 MAX_TURNS 时任务未完成可延长循环，延长段数上限（默认 5，即最多 MAX_TURNS*(1+5) 轮）
def _max_extensions():
    try:
        return max(0, int(os.environ.get('ZF_MAX_EXTENSIONS', '') or 5))
    except ValueError:
        return 5


# ===== 【2026-12-04 delta·停止循环区】P0：生产主环停止通道（对齐 loop_s A10）=====
# 背景：loop_s（精简环）有 request_stop/stop_flag//api/loop_s/stop 全套停止通道，
# 生产主环（mixin_proxy / mixin_proxy_stream → run_agent_loop）没有任何停止入口——
# 用户点停止只 abort 前端 HTTP 连接，服务端 while 循环（最长 50 轮×6 段续命）
# 无感知继续调上游烧 token。此处用进程内注册表登记"停止意图"，循环顶部检查后
# 安全退出。语义与 loop_s.request_stop 对齐：协作式停止（不杀线程），一轮内必达。
_STOP_REQUESTS = {}  # session_id / box_id（兜底键 __latest__）-> 登记时间戳


def request_stop(session_id='', box_id=''):
    """登记停止意图：命中 session_id 或 box_id 的在跑循环下一轮顶部退出。
    返回登记键数（>0 即已受理）。幂等：重复调用只刷新时间戳。
    无任何标识时登记 __latest__ 兜底键——单用户控制台常态只有一路在跑。"""
    now = time.time()
    n = 0
    for _k in (str(session_id or ''), str(box_id or '')):
        if _k:
            _STOP_REQUESTS[_k] = now
            n += 1
    if n == 0:
        _STOP_REQUESTS['__latest__'] = now
        n = 1
    log.info('[stop] request_stop registered (session=%r box=%r)' % (session_id, box_id))
    return n


def _stop_requested(engine_id='', ctx=None):
    """循环顶部检查：本循环的 session/box（或 __latest__ 兜底）是否被登记停止。
    命中即清除该登记（一次停止只停一个 run）并返回 True；
    登记超过 330 秒未被消费自动过期清理（330s 对齐前端单轮上游超时上限——
    窗口若短于单轮上游调用，忙循环期间登记的停止意图会先过期蒸发导致停止失效）。"""
    if not _STOP_REQUESTS:
        return False
    now = time.time()
    for _k in [k for k, ts in _STOP_REQUESTS.items() if now - ts > 330]:
        _STOP_REQUESTS.pop(_k, None)
    ctx = ctx or {}
    for _k in (str(ctx.get('_session_id') or ''), str(ctx.get('_box_id') or ''), '__latest__'):
        if _k and _k in _STOP_REQUESTS:
            _STOP_REQUESTS.pop(_k, None)
            return True
    return False


def _clear_stale_stops(engine_id='', ctx=None):
    """run 启动时清理本 session/box 的残留停止键（2026-12-04 delta·收口修复②）。
    场景：用户停止旧任务后立刻重发新任务，旧残留键（330s 内仍有效）会误停新任务。
    只清「登记时间早于本 run 启动」的键——启动瞬间刚登记的停止不误清（防竞态）。"""
    try:
        _t0 = time.time()
        _ctx = ctx or {}
        _keys = (str(_ctx.get('_session_id') or ''), str(_ctx.get('_box_id') or ''))
        for _k in [k for k, ts in _STOP_REQUESTS.items()
                   if k and k in _keys and ts < _t0]:
            _STOP_REQUESTS.pop(_k, None)
            log.info('[stop] stale key %r cleared at run start (engine=%s)' % (_k, engine_id))
    except Exception:
        pass


# 【2026-12-04 delta·停止循环区】终止型工具清单（对齐 loop_s L138 _STOP_TOOLS / A9 语义）
_TERMINAL_TOOLS = ('task_complete',)


def _parse_verdict_continue(verdict_text):
    """解析 MAX_TURNS 自评结论：True=继续 / False=完成（空/解析失败默认完成收口）。
    修复旧判定 `'继续' in v and '完成' not in v[:20]` 的两处脆弱：
    ① "尚未完成，还需继续"——前 20 字含'完成'被误判完成强制收口（P1 误杀续命）；
    ② "已完成，无需继续"——含'继续'被误判续命。"""
    v = str(verdict_text or '').strip()
    if not v:
        return False
    head = v[:24]
    # 显式否定"继续"的短语优先判收口
    for _neg in ('无需继续', '不再继续', '不能继续', '无法继续', '不必继续'):
        if _neg in head:
            return False
    if '继续' not in v:
        return False
    # 否定式"完成"（尚未完成/未完成/还没完成…）不算完成信号
    for _nd in ('尚未', '还未', '还没有', '没有完成', '未完成', '没完成', '未达', '还没'):
        if _nd in head:
            return True
    return '完成' not in head


# 【2026-12-04 P0#72 修复（echo 车道）】续命额度改为本次循环调用内的局部计数
# （原模块级 _LOOP_EXTENSIONS 按会话累计但新任务不清零——同一会话上一任务用满
# ZF_MAX_EXTENSIONS 次续命后，后续每个新任务都被直接强制收口，无法续命。
# 现在计数存于循环函数局部变量，每次任务调用天然从 0 开始；线程间互不可见，
# 无共享状态、无内存滞留。同文件 2026-12-02 的会话隔离修复由此条取代。）


# ===================== A1 Token 预算硬上限（v5.4.7）=====================
# 开关：ZF_TOKEN_BUDGET（本轮循环累计 token 预算，0/缺省=不启用）
# 每轮上游返回后从 usage 累加；超预算 → 落收口快照（JSON，含完整 messages，
# 可直接作为后续 messages 续跑），并像 MAX_TURNS 一样强制收口总结。
# 顺序保障：预算在每轮请求发出前检查（先于折叠/请求），不会出现"折叠先烧预算"的次序问题。
def _budget_check():
    """返回本轮循环的 token 预算（0=不启用）。"""
    try:
        return max(0, int(os.environ.get('ZF_TOKEN_BUDGET', '') or 0))
    except ValueError:
        return 0


def _budget_usage(resp):
    """从上游响应提取 usage 累计值；缺 usage 时按消息字符数粗估兜底（1 token≈2字符中文/4字符英文，取 2.5 折中）。"""
    try:
        u = (resp or {}).get('usage') or {}
        t = int(u.get('total_tokens') or (u.get('prompt_tokens', 0) + u.get('completion_tokens', 0)))
        if t > 0:
            return t
    except (TypeError, ValueError, AttributeError, KeyError) as _sw:
        _log("[loop] swallow@L80: %r" % _sw)
        pass
    # 兜底：按 choices 里 message 文本长度估算（含工具调用参数），宁高勿低
    try:
        chars = 0
        for ch in (resp or {}).get('choices') or []:
            m = ch.get('message') or {}
            chars += len(m.get('content') or '')
            for tc in m.get('tool_calls') or []:
                chars += len(tc.get('function', {}).get('arguments') or '')
        return int(chars / 2.5) + 64 if chars else 64  # 64 兜底：连文本都没有也按一次最小请求计
    except (TypeError, ValueError, AttributeError, KeyError):
        return 64


# ===== L2 路径单一真源（alpha 2026-12-06·组 g02）：写读两侧同源 snapshot_paths =====
try:
    from snapshot_paths import SNAPSHOT_DIR as _SNAP_CANON_DIR
    from snapshot_paths import SNAPSHOT_DIRS_ALL as _SNAP_DIRS_ALL
    from snapshot_paths import new_snapshot_path as _snap_new_path
except Exception:   # 兜底：模块单独被拉起（sys.path 无 server/）时退回旧内联路径
    _SNAP_CANON_DIR = None
    _SNAP_DIRS_ALL = None
    _snap_new_path = None


def _budget_snapshot_save(engine_id, messages, spent, budget, kind='budget'):
    """超预算收口快照：落盘 JSON，返回文件路径（失败返回 ''）。

    【C6 resume 指针生产化 2026-12-05 bravo（组 collab_1796475691352_e0c6）】
    快照从"落盘即终点"升级为"可接力指针"：
    - kind 四分类：budget=超预算收口 / extension=续命 checkpoint（alpha C5）/
      checkpoint=周期锚点（alpha L4 2026-12-06） / stop=用户停止
    - resume_hint 中文接力说明（重启后 AI/用户一眼看懂怎么接）
    【L2 收敛 2026-12-06 alpha（组 collab_1796559674967_0c6e）】
    - 恒落 canonical private/agent_steps/snapshots/（=snapshot_paths.SNAPSHOT_DIR，
      与消费端同源；旧第二写点 server/data/_budget_snapshots 已退役）
    - 原子写（.tmp + os.replace）+ 写后读回自检（resume_messages 非空断言）
    """
    try:
        p = ''
        # 【L2 收敛 2026-12-06 alpha·组 g02】写点单一化：恒落 canonical
        # private/agent_steps/snapshots（=snapshot_paths.SNAPSHOT_DIR，消费端同源）。
        # 旧 ZF_EXT_CHECKPOINT_PERSIST=0 的第二写点 server/data/_budget_snapshots retired
        # （三目录零交集正是 L2 断层根因；历史目录由 loop_resume 启动迁移合并）。
        persist = os.environ.get('ZF_EXT_CHECKPOINT_PERSIST', '1').strip() != '0'
        if _snap_new_path:
            p = _snap_new_path(kind, engine_id)
        else:
            p = os.path.join(os.path.normpath(os.path.join(_PRIV_LOG_DIR, '..', 'agent_steps', 'snapshots')),
                             '%s_%s_%s.json' % (kind, engine_id or 'agent', time.strftime('%Y%m%d_%H%M%S')))
        _tmp = p + '.tmp'
        with open(_tmp, 'w', encoding='utf-8') as f:
            json.dump({'engine_id': engine_id, 'spent_tokens': spent,
                       'budget': budget, 'kind': kind, 'persisted': True,
                       'saved_at': time.strftime('%Y-%m-%d %H:%M:%S'),
                       'resume_hint': '上一任务被中断（预算耗尽/续命 checkpoint/用户停止/周期锚点）。'
                                      '接力方法：把该文件里的 resume_messages 数组作为请求 messages '
                                      '重发给同一引擎即可无缝续跑，工具副作用不会重复执行。',
                       'resume_messages': messages}, f, ensure_ascii=False)
        os.replace(_tmp, p)   # 原子落盘：消费端永远只见完整文件（防读到半截 JSON）
        # 【L2 增强】写后读回自检：resume_messages 非空断言——防磁盘静默损坏/写半截
        with open(p, 'r', encoding='utf-8') as f:
            _chk = json.load(f)
        if not isinstance(_chk.get('resume_messages'), list) or not _chk.get('resume_messages'):
            raise ValueError('write-back self-check: resume_messages empty')
        return p
    except Exception as e:
        _log('[WARN] budget snapshot save failed: %s' % e)
        try:
            if p and os.path.exists(p):
                os.remove(p)   # 自检失败的半残快照直接清掉，不让消费端踩雷
        except Exception:
            pass
        return ''


# ===== L4 周期 checkpoint（alpha 2026-12-06·组 g02）：正常轮间周期性续跑锚点 =====
def _periodic_checkpoint(engine_id, messages, spent, budget, turn):
    """正常轮间每 N 轮落一份 kind=checkpoint 快照（补齐「只有断点才落盘」盲区：
    稳定跑 40 轮无异常时中途崩溃，此前会丢掉全部进度）。
    - 开关 ZF_SNAPSHOT_EVERY_TURNS（默认 5，0=关闭；N 越小崩溃损失越小、IO 越频）
    - 与 budget/extension/stop 同格式（resume_messages 续跑契约），消费端全兼容
    - 轮转：同引擎只留最新 3 份 checkpoint 防膨胀
    - 旁挂语义：任何异常静默，绝不阻断主循环
    """
    try:
        try:
            _every = int(os.environ.get('ZF_SNAPSHOT_EVERY_TURNS', '5').strip() or '5')
        except ValueError:
            _every = 5
        if _every <= 0 or turn <= 0 or turn % _every != 0 or not messages:
            return None
        p = _budget_snapshot_save(engine_id, messages, spent, budget, kind='checkpoint')
        # 轮转保留最新 3 份（mtime 新→旧，删第 4 份起）。
        # root 从本次实际落盘路径推导（与写点天然一致，不依赖模块级路径常量）。
        try:
            import glob as _g
            _root = os.path.dirname(p) if p else (
                _SNAP_CANON_DIR or os.path.normpath(
                    os.path.join(_PRIV_LOG_DIR, '..', 'agent_steps', 'snapshots')))
            _olds = sorted(_g.glob(os.path.join(_root, 'checkpoint_%s_*.json' % (engine_id or 'agent'))),
                           key=os.path.getmtime, reverse=True)
            for _o in _olds[3:]:
                os.remove(_o)
        except Exception:
            pass
        return p
    except Exception:
        return None


# ===== C6 resume 指针生产化·消费端（bravo 2026-12-05 组 e0c6）=====
def _resume_latest_snapshot(engine_id=None, kind=None, persist_only=True):
    """找最近一份可接力快照，返回 dict（含 file 绝对路径）或 None。重启后接力入口。"""
    try:
        cands = []
        # 【L2 收敛】读点同源 snapshot_paths：persist_only=True 只看 canonical；
        # False 时 canonical+历史目录并读（历史目录只读，迁移由 loop_resume 负责）
        if _SNAP_DIRS_ALL:
            roots = [_SNAP_CANON_DIR] if persist_only else list(_SNAP_DIRS_ALL)
        else:
            roots = [os.path.normpath(os.path.join(_PRIV_LOG_DIR, '..', 'agent_steps', 'snapshots'))]
            if not persist_only:
                roots.append(os.path.normpath(os.path.join(_DIR, '..', '..', '..', 'server', 'data', '_budget_snapshots')))
        for _d in roots:
            if not os.path.isdir(_d):
                continue
            for _fn in os.listdir(_d):
                if not _fn.endswith('.json'):
                    continue
                fp = os.path.join(_d, _fn)
                try:
                    _mt = os.path.getmtime(fp)
                except OSError:
                    continue
                cands.append((_mt, fp))
        cands.sort(reverse=True)
        for _mt, fp in cands:
            try:
                with open(fp, 'r', encoding='utf-8') as f:
                    snap = json.load(f)
                if not isinstance(snap.get('resume_messages'), list) or not snap.get('resume_messages'):
                    continue
                if engine_id and snap.get('engine_id') and snap.get('engine_id') != engine_id:
                    continue  # 引擎不匹配则跳过（接力一般同引擎；跨引擎显式传 kind=None 硬找）
                if kind and snap.get('kind') != kind:
                    continue
                out = dict(snap)
                out['file'] = os.path.abspath(fp)
                out['mtime'] = _mt
                return out
            except Exception:
                continue
        return None
    except Exception as e:
        _log('[WARN] resume_latest failed: %s' % e)
        return None


def _resume_inject_if_available(engine_id, messages):
    """接力请求首条 user 带【接力任务·勿再派发】标记时，注入最近中断快照的元信息提示。

    【C6 bravo 2026-12-05】标记复用自评接棒协议（防套娃设计同 L1186 alpha 自评注入）。
    注入的是 system 元信息（文件路径/kind/接力方法），不替换 messages 本体；
    模型可据此用 read_file 直接读快照取 resume_messages 续跑。
    任何异常静默（不影响主流程）。"""
    try:
        _first_user = next((str((m or {}).get('content') or '')
                            for m in (messages or [])
                            if isinstance(m, dict) and m.get('role') == 'user'), '')
        if '【接力任务·勿再派发】' not in _first_user:
            return
        snap = _resume_latest_snapshot(engine_id=engine_id)
        if not snap:
            return
        hint = (
            '[C6 接力] 检测到未消费的中断快照：%s（类型 %s | 引擎 %s | 落盘 %s | 已耗 token %s）。'
            '%s 用 read_file 读该文件，取 resume_messages 字段即可无缝续跑。'
            % (snap.get('file'), snap.get('kind'), snap.get('engine_id'),
               snap.get('saved_at'), snap.get('spent_tokens'), snap.get('resume_hint') or '')
        )
        messages.insert(0, {'role': 'system', 'content': hint})
        _log('[%s] C6 resume hint injected from %s' % (engine_id, snap.get('file')))
    except Exception as _re:
        _log('[loop] resume inject failed: %r' % _re)


# ===== 【C4 跨会话记忆沉淀 + C6 自动续跑 2026-12-05 alpha（组 97af 攻坚接续）】=====
def _session_memory_file():
    """跨会话记忆文件：private/session_memory/MEMORY.md（对齐 Claude Code MEMORY.md 模式）"""
    return os.path.normpath(os.path.join(_PRIV_LOG_DIR, '..', 'session_memory', 'MEMORY.md'))


def _session_memory_save(engine_id, final_text):
    """任务正常收尾（task_complete）时自动沉淀最终结论（append 旁挂，异常静默）。
    ZF_SESS_MEMORY_SAVE=0 关；单条截 400 字；文件超 64KB 滚动保新半；同引擎同分钟去重。"""
    try:
        if os.environ.get('ZF_SESS_MEMORY_SAVE', '1').strip() == '0':
            return
        if not isinstance(final_text, str) or len(final_text.strip()) < 20:
            return  # 过短收尾（如纯停止提示）不沉淀
        p = _session_memory_file()
        os.makedirs(os.path.dirname(p), exist_ok=True)
        body = ''
        if os.path.exists(p):
            body = open(p, encoding='utf-8', errors='ignore').read()
            _minute_key = '## %s ' % time.strftime('%Y-%m-%d %H:%M')
            if _minute_key in body and (engine_id or 'agent') in body[-2000:]:
                return  # 同引擎同分钟已记过
            if len(body) > 65536:
                body = body[len(body) // 2:]  # 滚动：保留较新的后半
        line = '## %s · %s\n%s\n\n' % (time.strftime('%Y-%m-%d %H:%M'), engine_id or 'agent',
                                          final_text.strip()[:400])
        with open(p, 'a', encoding='utf-8') as f:
            f.write(line)
        _log('[%s] C4 session memory saved (%d chars)' % (engine_id, min(len(final_text), 400)))
    except Exception as _e:
        _log('[loop] C4 save failed: %r' % _e)


def _session_memory_inject(engine_id, messages):
    """新会话启动时有界注入跨会话记忆尾部（≤1.6KB，旁挂 system，异常静默）。ZF_SESS_MEMORY=0 关。
    【E2 记忆注入升级（2026-12-05 三轮攻坚 alpha，MemGPT 分层记忆对标）】：
    ①条目化带标题：注入每条记忆的「## 时间 · 引擎」首行（导航头），不再是尾部盲取的无头正文——
      模型可按时间/引擎定位，需要细节时 read_file MEMORY.md 检索（召回闭环）。
    ②上下文水位协调：会话已超 70% 折叠窗口时自动砍半注入预算（高水位省预算，与 C1 水位线同口径）。
    ③与 C1 budget_hint 协同：MEMORY 注入也占上下文预算，高水位时优先保工作区。"""
    try:
        if os.environ.get('ZF_SESS_MEMORY', '1').strip() == '0':
            return
        p = _session_memory_file()
        if not os.path.exists(p):
            return
        txt = open(p, encoding='utf-8', errors='ignore').read()
        if len(txt.strip()) < 30:
            return
        # E2-①：条目化——取每个「## 」条目的标题行（含时间与引擎），最多 6 条（尾 6 条最新）
        _heads = []
        for _ln in txt.splitlines():
            _s = _ln.strip()
            if _s.startswith('## ') and len(_s) > 4:
                _heads.append(_s[:120])
        # E3 召回：按当前任务文本（首条非 system 消息）检索最相关记忆条目（MemGPT 式按需召回）
        _recall_lines = []
        try:
            if os.environ.get('ZF_MEM_RECALL', '1').strip() != '0':
                import context_distill as _cd  # 与本文件顶层同源（sys.path 同仓），避免双副本实例
                _q = next((m.get('content') for m in (messages or [])
                           if isinstance(m, dict) and m.get('role') == 'user'
                           and isinstance(m.get('content'), str)), '')
                _hits = _cd.memory_recall(_q, memory_path=p, top_k=2)
                _recall_lines = [h[1] for h in _hits]
        except Exception:
            _recall_lines = []
        if _heads or _recall_lines:
            _picked = _heads[-6:]
            _nav = u'\n'.join(_picked)
            if _recall_lines:  # E3 召回条目（与最近条目去重后前置）
                _recall_new = [rl for rl in _recall_lines if rl not in _picked]
                if _recall_new:
                    _nav = (u'[E3 相关召回] ' + u'\n[E3 相关召回] '.join(_recall_new)
                            + (u'\n' + _nav if _nav else ''))
            # E2-②：高水位收缩——已超折叠窗口 70% 时注入预算 1600→700（标题导航优先，正文少带）
            try:
                _win_chars = int(os.environ.get('ZF_CTX_WINDOW_CHARS', '240000'))
            except ValueError:
                _win_chars = 240000
            try:
                _ctx_chars = sum(len(str(m.get('content') or '')) + len(str(m.get('tool_calls') or ''))
                                 for m in messages if isinstance(m, dict))
            except Exception:
                _ctx_chars = 0
            _budget = 1600
            if _ctx_chars and _ctx_chars > _win_chars * 0.7:
                _budget = 700  # 高水位：只带标题导航+极短尾部
            tail = txt[-(_budget):] if len(txt) > _budget else txt
            body = (u'近期任务记忆条目（新→旧）：\n' + _nav +
                    u'\n（细节用 read_file 读 %s 检索）\n最近记忆正文：\n' % p + tail)
        else:
            body = txt[-1600:] if len(txt) > 1600 else txt
        messages.insert(0, {'role': 'system', 'content':
            '[C4 跨会话记忆] 以下是本机近期任务的沉淀记忆（末尾最新），供延续上下文参考，'
            '与当前任务无关可忽略：\n' + body})
        _log('[%s] C4 session memory injected (%d chars, %d entries, E2)' % (engine_id, len(body), len(_heads) if _heads else 0))
    except Exception as _e:
        _log('[loop] C4 inject failed: %r' % _e)


def _auto_resume_inject_if_available(engine_id, messages):
    """【C6 自动续跑】无需用户手动带【接力任务】标记：发现 1 小时内 budget/stop 快照即
    自动注入接力元信息（被动手动版见 _resume_inject_if_available）。
    默认 off（ZF_AUTO_RESUME=1 开）——自动改写消息属敏感行为，保守上线。"""
    try:
        if os.environ.get('ZF_AUTO_RESUME', '0').strip() != '1':
            return
        snap = _resume_latest_snapshot(engine_id=engine_id)
        if not snap:
            return
        _mt = snap.get('mtime') or 0
        if _mt and (time.time() - _mt) > 3600:
            return  # 只接力 1 小时内的中断，太旧的不自动碰
        hint = ('[C6 自动续跑] 检测到 %d 分钟前有未完成的中断快照：%s（类型 %s，已耗 token %s）。'
                '%s 如当前新任务与该快照相关，用 read_file 读该文件取 resume_messages 续跑；'
                '若无关请忽略本提示。'
                % (int((time.time() - _mt) / 60), snap.get('file'), snap.get('kind'),
                   snap.get('spent_tokens'), snap.get('resume_hint') or ''))
        messages.insert(0, {'role': 'system', 'content': hint})
        _log('[%s] C6 auto-resume hint injected from %s' % (engine_id, snap.get('file')))
    except Exception as _e:
        _log('[loop] auto-resume inject failed: %r' % _e)


# ===== E4 账本恢复闭环（2026-12-05 三轮攻坚 alpha）：会话启动即对账（不再等 70% 折叠）=====
# 痛点：D1 账本钩子只在折叠时触发——重启后的新会话头几轮不知「全系统还有哪些活没干完」，
# 恢复闭环断裂（需烧到 70% 窗口被折叠才第一次看见账本）。
# 方案：会话启动（run_agent_loop 入口、C4/C6 注入旁）即扫描 task_ledger 四源，
# 未完任务以【恢复指针】注入（1 条 system，≤700B 有界，对标 LangGraph checkpoint resume 语义）。
# 与折叠钩子互补：启动注入=恢复视角（找活干），折叠注入=收尾视角（交接活）。
# 只读不写、异常静默、去 5 分钟抖动（进程级缓存）。开关 ZF_LEDGER_ONSTART=0 关闭。
_ledger_onstart_cache = {'ts': 0, 'hint': ''}


def _ledger_onstart_inject(engine_id, messages):
    try:
        if os.environ.get('ZF_LEDGER_ONSTART', '1').strip() == '0':
            return
        # 折叠钩子已注入过账本的会话（真源首条 user 含标记）不再重复注入
        for _m in (messages or []):
            if isinstance(_m, dict) and isinstance(_m.get('content'), str) \
                    and '[跨会话任务账本]' in _m['content']:
                return
        _now = time.time()
        if _now - _ledger_onstart_cache['ts'] < 300 and _ledger_onstart_cache['hint']:
            _hint = _ledger_onstart_cache['hint']  # 5 分钟内复用（防每会话重复全量扫描）
        else:
            from tools.coding.backend import task_ledger as _tlr
            _lctx = type('_Lctx', (), {'base_dir': os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))})()
            _lr = _tlr.handle({'action': 'scan'}, _lctx)
            if not (_lr.get('ok') and (_lr.get('summary') or {}).get('open_items')):
                return  # 全系统无未完任务 → 静默
            _ls = _lr['summary']
            _hint = (u'[账本恢复指针 E4] 全系统有 %d 项未完成任务/阻塞 %d 步（task_ledger 扫描）。'
                     u'若当前任务与下列无关请忽略；相关则先对账再开工：'
                     % (_ls.get('open_items', 0), _ls.get('blocked_steps', 0)))
            for _e in (_lr.get('open') or [])[:4]:
                _hint += (u'\n  - %s:%s %s（done %d/%d）'
                          % (_e.get('source', ''), _e.get('id', ''),
                             str(_e.get('title', ''))[:36], _e.get('done', 0), _e.get('total', 0)))
            _hint += (u'\n查看全量：task_ledger(action=scan)；认领续做：long_plan/plan_batch。'
                      u'（本指针每次会话启动生成，非历史消息）')
            if len(_hint) > 700:
                _hint = _hint[:700]
            _ledger_onstart_cache['ts'], _ledger_onstart_cache['hint'] = _now, _hint
        messages.insert(0, {'role': 'system', 'content': _hint})
        _log('[%s] E4 ledger-onstart injected (open=%s)'
             % (engine_id, (_ledger_onstart_cache.get('hint') or '')[:0] or 'ok'))
    except Exception as _e:
        _log('[loop] E4 ledger-onstart skipped: %r' % _e)
# ===== E4 账本恢复闭环结束 =====
# ===== C4/C6 新函数结束 =====

# =================== A1 Token 预算硬上限结束 ===================

# ===== 【20261202 逐轮 token 观测】环形缓冲 + JSONL 落盘（对标 ZCode usage 透明化）=====
# 每轮记录 turn/usage/累计 spent/messages 长度，事件落 server/logs/loop_metrics.jsonl；
# 进程内环形缓冲保留最近 _LOOP_METRICS_MAX 条，供 on_event('loop_usage') 实时上报前端。
_LOOP_METRICS_MAX = 200
_loop_metrics_buf = []

def _loop_metrics_record(engine_id, turn, resp, spent, n_msgs, on_event=None):
    """逐轮 usage 观测：usage 缺失按 0 记（不猜），任何异常静默不影响主循环。"""
    try:
        _u = (resp or {}).get('usage') or {}
        rec = {'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'engine': engine_id,
               'turn': turn,
               'prompt_tokens': int(_u.get('prompt_tokens') or 0),
               'completion_tokens': int(_u.get('completion_tokens') or 0),
               'spent_total': int(spent or 0), 'messages': int(n_msgs or 0)}
        _loop_metrics_buf.append(rec)
        if len(_loop_metrics_buf) > _LOOP_METRICS_MAX:
            del _loop_metrics_buf[:len(_loop_metrics_buf) - _LOOP_METRICS_MAX]
        _d = os.path.normpath(os.path.join(_DIR, '..', '..', '..', 'server', 'logs'))
        os.makedirs(_d, exist_ok=True)
        with open(os.path.join(_d, 'loop_metrics.jsonl'), 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        if on_event:
            try:
                on_event({'type': 'loop_usage', 'turn': turn, 'usage': rec})
            except Exception:
                pass
    except Exception as _me:
        _log('[loop] metrics record failed: %r' % _me)

UPSTREAM_TIMEOUT = 300      # 单次上游调用超时（秒）

# ===== turbo（急速）模式已彻底移除 2026-11-14：_is_turbo 恒为 False，任何 ctx/env 均无法再激活 turbo 主链路 =====
def _is_turbo(ctx):
    return False  # 【永不降级】急速模式已下线，恒走完整链路

TURBO_REJECT_MAX_CHARS = 24000   # 已停用（turbo 下线），仅保留常量防外部引用报错
TURBO_HEAD_TAIL_KEEP = 6000      # 已停用（turbo 下线）

_DIR = os.path.dirname(os.path.abspath(__file__))
# 【fix2#199a 2026-12-04 charlie】loop 日志迁 private/logs/（原写 server/engines/common 代码树，
# 污染源码目录易误提交；对齐 tool_stats.py 的 private 口径：上跳3层到项目根）
_PRIV_LOG_DIR = os.path.normpath(os.path.join(_DIR, '..', '..', '..', 'private', 'logs'))
_PRIV_LOG = os.path.join(_PRIV_LOG_DIR, '_loop.log')
loop_LOG = _PRIV_LOG  # 兼容旧引用

# ===== 工具结果打回（reject）参数：超长/失败结果不进上下文，原文落盘存档，回填短通知让模型换方法 =====
REJECT_DEFAULTS = {
    'enabled': True,
    'max_chars': 40000,          # 结果超过该长度 → 打回
    'reject_failed': True,       # _ok=False 的失败结果 → 打回（仅当长度超过 min_fail_len）
    'min_fail_len': 2000,        # 失败结果打回的最小长度：短失败通知原文放行（保留引擎语义，如 codex DEFERRED）
    'archive_dir': os.path.normpath(os.path.join(_DIR, '..', '..', '..', 'private', 'tool_result_archive')),
    'notice': ('[工具结果已被打回存档（原因: {reason}，原始长度 {n} 字符），该结果未进入上下文。'
               '如确需原文，用 run_code 对存档文件 {path} 分片读取（每次 4000 字符）；'
               '否则请换方法或缩小范围重新执行。]'),
}


def _log(msg):
    # 【fix3#199x 2026-12-05 charlie】有界追加：接 log_rotate.append_capped（2MB 轮转保尾 512KB），原裸 open 无上限
    try:
        from log_rotate import append_capped  # 函数级导入：与 closure_gate/audio_recorder 同惯例
        append_capped(_PRIV_LOG, time.strftime('%m-%d %H:%M:%S ') + str(msg) + '\n')
    except (OSError, ImportError):
        pass

def _fallback_log(event, ctx, detail='', model=''):
    """【降级透明化 2026-10-28】兜底/降载命中点写结构化 jsonl 日志，纯观测不改变任何流程。
    【W1 修复 2026-10-30】model 兜底顺序：显式参数 > ctx.model_cfg > payload.model（历史事件 model 全空，
    因降级点 ctx['model_cfg'] 常缺字段，而真实模型名就在 payload 里）。
    落盘: server/logs/fallback_events.jsonl  字段: ts/event/model/detail"""
    try:
        _mk = (ctx or {}).get('model_cfg') or {}
        _pm = (ctx or {}).get('payload') or {}
        _model = model or _mk.get('model') or _mk.get('name') or _pm.get('model') or ''
        # 【W1b 2026-10-30】补 request_id（取 ctx 内会话/轮次标识），降级事件可归因到具体窗
        _rid = (ctx or {}).get('_turn_id') or (ctx or {}).get('turn_id') or (ctx or {}).get('box_id') or ''
        rec = {'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'event': event,
               'model': _model, 'request_id': str(_rid)[:60], 'detail': str(detail)[:300]}
        _d = os.path.join(_DIR, '..', '..', '..', 'server', 'logs')
        with open(os.path.normpath(os.path.join(_d, 'fallback_events.jsonl')), 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
    except (OSError, TypeError, ValueError) as _sw:
        _log("[loop] swallow@L160: %r" % _sw)
        pass


def _sanitize_headers(headers):
    """修复 latin-1 编码失败的请求头（典型：掩码密钥 'Bearer ••••xxxx' 未被还原）。
    对不能 latin-1 编码的值：若是 Authorization，按尾4位从 api_keys.json 还原真实密钥；
    还原不了则该头丢弃并记日志，保证循环内上游调用不会 3 连败。"""
    import re as _re
    out = {}
    for k, v in (headers or {}).items():
        sv = str(v)
        try:
            sv.encode('latin-1')
            out[k] = sv
            continue
        except UnicodeEncodeError:
            pass
        if k.lower() == 'authorization':
            try:
                from model_config import find_key_by_tail
                m = _re.search(r'([0-9A-Za-z]{2,8})$', sv)
                tail = m.group(1) if m else sv[-4:]
                real = find_key_by_tail(tail)
                if real:
                    _log('sanitized masked Authorization header (tail=%s)' % tail)
                    sv = 'Bearer ' + real
            except Exception as _e:
                _log('auth header restore failed: %s' % _e)
        try:
            sv.encode('latin-1')
            out[k] = sv
        except UnicodeEncodeError:
            _log('dropped non-latin1 header: %s (len=%d)' % (k, len(sv)))
    return out


def _vision_collect_and_gates(ctx, payload):
    """【第8组·M1 2026-12-06 alpha】工具结果 images[] 统一收集 + 视觉能力闸门。

    设计：_call_upstream 是全部 12 个工具结果构造点+特殊路径的唯一出域咽喉，
    在此单点收口 = 零遗漏覆盖（逐构造点打补丁模式已被否决：漏一处的代价是静默吞图）。
    流程：
      1) 遍历 payload['messages']，把 tool 消息附带的 images（url/dataURL/本地路径）
         经 normalize_images 规范化（解析失败必须可见 [vision-error]）；
      2) Anthropic 线路：规范化条目写入 ctx['vision_pending_images']，
         由 to_anthropic_request 转 tool_result image block 直达模型；
      3) OpenAI 线路：紧跟该 tool 消息注入一条 user image_url parts 消息；
      4) 模型无视觉能力（fail-closed 探测）→ images 移除 + 模型可见占位文本，
         绝不静默丢图；本函数任何异常只降级为原行为并留日志，不影响主链路。
    """
    try:
        from vision_channel import (model_supports_vision, normalize_images,
                                    build_placeholder_text, load_image_b64)
    except ImportError as _ve:
        _log('[vision] 视觉通道组件加载失败（跳过，不注入）: %r' % _ve)
        return
    _msgs = payload.get('messages')
    if not isinstance(_msgs, list) or not _msgs:
        return
    _model = str(payload.get('model') or (ctx.get('model_cfg') or {}).get('model') or '')
    _sup, _why = model_supports_vision(_model)
    # 协议线路判定：Anthropic 线由适配层转 tool_result 图块；OpenAI 线注入 user 图消息
    # 【健壮性】server/common 与 engines/common 同名包冲突时（sys.path 顺序依赖），
    # 双路兜底：包内导入失败退直接模块名导入，再失败才判 None（当 OpenAI 线处理）。
    _is_ant = None
    try:
        from common.anthropic_adapter import is_anthropic_endpoint as _is_ant
    except ImportError:
        try:
            from anthropic_adapter import is_anthropic_endpoint as _is_ant
        except ImportError:
            _is_ant = None
    _fmt = str(payload.get('api_format') or (ctx.get('model_cfg') or {}).get('apiFormat') or '')
    _is_anth_line = (_fmt == 'anthropic') or (
        _fmt != 'openai' and _is_ant and _is_ant(ctx.get('target_url')))
    _pending = []        # anthropic 线：交适配层 tool_result image blocks
    _inject_user = []    # openai 线：[(插入位置, user 消息)]
    _any_hit = False
    for _idx, m in enumerate(_msgs):
        if not (isinstance(m, dict) and m.get('role') == 'tool' and m.get('images')):
            continue
        _any_hit = True
        imgs, errs = normalize_images(m.get('images'))
        notes = ['[vision-error] %s' % e for e in errs]
        if _sup:
            if _is_anth_line:
                _pending.extend(imgs)
                if imgs:
                    notes.append('[vision] %d 张图已随本结果注入（Anthropic tool_result 图块）'
                                 % len(imgs))
            else:
                parts = []
                for ent in imgs:
                    if ent['kind'] in ('url', 'dataurl'):
                        parts.append({'type': 'image_url',
                                      'image_url': {'url': ent.get('url') or ent.get('data')}})
                    else:
                        b64, mime, err = load_image_b64(ent)
                        if err:
                            notes.append('[vision-error] %s' % err)
                        else:
                            parts.append({'type': 'image_url',
                                          'image_url': {'url': 'data:%s;base64,%s' % (mime, b64)}})
                if parts:
                    _inject_user.append((_idx, {'role': 'user', 'content': (
                        [{'type': 'text', 'text': '[上述工具调用的图像结果如下]'}] + parts)}))
                    notes.append('[vision] %d 张图已随本结果注入（image_url user 消息）' % len(parts))
        else:
            notes.append(build_placeholder_text(
                '当前模型(%s)未确认具备视觉能力(%s)' % (_model or 'unknown', _why)))
        m['images'] = None   # 原始字段清除：图不再以裸字段随 payload 出域
        if notes:
            _c = str(m.get('content') or '')
            m['content'] = (_c + ('\n' if _c else '') + '\n'.join(notes))
    if not _any_hit:
        return
    for _pos, _um in reversed(_inject_user):
        _msgs.insert(_pos + 1, _um)
    if _pending:
        ctx['vision_pending_images'] = _pending
    _log('[vision] images[] 闸门: model=%s supports=%s/%s line=%s pending=%d inject_user=%d'
         % (_model or 'unknown', _sup, _why, 'anthropic' if _is_anth_line else 'openai',
            len(_pending), len(_inject_user)))


def _call_upstream(ctx, payload):
    """调用上游模型 API（非流式），返回响应 dict。异常时抛 RuntimeError。

    v2：接入双协议适配层（dual_protocol）。
    - 自动探测上游支持 Responses API 还是 Chat Completions（缓存 60s）
    - 支持上下文保留挡位：truncate 截断 / minimal 极简保留（带思考摘要）/ full 全保留
    - 双协议层异常时回退到内置 chat/completions 直连逻辑，保证可用性
    """
    # 【第8组·M1 2026-12-06 alpha】images[] 视觉闸（单点收口，先于一切出域路径）
    _vision_collect_and_gates(ctx, payload)
    try:
        from common.gateway import call_upstream as _dual_call
        return _dual_call(ctx, payload)
    except Exception as e:   # noqa: BLE001 适配层任何异常都回退直连，不影响主流程
        _log('dual_protocol fallback -> builtin chat: %r' % e)
        _fallback_log('layer1_dual_protocol_fallback', ctx, repr(e), model=(payload or {}).get('model') or '')

    url = ctx.get('target_url')

    # 【v5.1.3】Anthropic 协议直连兜底（dual_protocol 异常时仍可走）
    try:
        from common.anthropic_adapter import is_anthropic_endpoint as _al_is_anth
        if _al_is_anth(url):
            from common.anthropic_adapter import (
                to_anthropic_request as _al_to_anth, from_anthropic_response as _al_from_anth,
                anthropic_headers as _al_hdrs)
            _mk = ctx.get('model_cfg') or {}
            _k = _mk.get('apiKey') or _mk.get('key') or ctx.get('api_key') or ''
            _base = str(url or '').rstrip('/')
            _u = _base if _base.endswith('/v1/messages') or _base.endswith('/messages') else (_base + '/v1/messages')
            _p2 = dict(payload)
            _p2['stream'] = False
            _p2.pop('api_format', None)
            # 【第8组·M1 2026-12-06 alpha】透传 ctx 供 tool_result 图块消费
            _ap2 = _al_to_anth(_p2, ctx if isinstance(ctx, dict) else None)
            _hd2 = _al_hdrs(_k)
            if str(_k).startswith('eyJ'):
                _hd2['Authorization'] = 'Bearer ' + str(_k)
            _d2 = json.dumps(_ap2, ensure_ascii=True).encode('utf-8')
            _rq2 = urllib.request.Request(_u, data=_d2, method='POST')
            for _hk2, _hv2 in _hd2.items():
                try:
                    _rq2.add_header(_hk2, str(_hv2))
                except (TypeError, ValueError) as _he:  # 【修复 2026-09-22】关键路径：头设置失败会导致上游 401/400，必须留痕
                    _log('[WARN] retry add_header %s failed: %r' % (_hk2, _he))
            _op2 = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with _op2.open(_rq2, timeout=UPSTREAM_TIMEOUT) as _rp2:
                _b2 = _rp2.read().decode('utf-8', errors='replace')
            _log('anthropic fallback ok')
            _fallback_log('layer2_anthropic_fallback', ctx, 'ok', model=_ap2.get('model') or '')
            _r2 = _al_from_anth(json.loads(_b2), _ap2.get('model') or '')
            try:
                _m2 = ((_r2 or {}).get('choices') or [{}])[0].get('message') or {}
                _rc2 = str(_m2.get('reasoning_content') or '').strip()
                if _rc2:
                    _m2['_reasoning_hint'] = _rc2[:2000]
            except Exception as _sw:
                _log("[loop] swallow@L250: %r" % _sw)
                pass
            return _r2
    except urllib.error.HTTPError as _ah:
        _ab2 = ''
        try:
            _ab2 = _ah.read().decode('utf-8', errors='replace')[:300]
        except Exception as _sw:
            _log("[loop] swallow@L257: %r" % _sw)
            pass
        raise RuntimeError('anthropic upstream HTTP %s: %s' % (_ah.code, _ab2)) from _ah
    except Exception as _ae2:
        _log('anthropic fallback skip: %r' % _ae2)

    headers = _sanitize_headers(ctx.get('headers') or {})
    # 循环内必须非流式，避免 SSE 处理复杂化
    payload = dict(payload)
    payload['stream'] = False
    data = json.dumps(payload, ensure_ascii=True).encode('utf-8')
    last_err = None
    for attempt in range(3):
        req = urllib.request.Request(url, data=data, method='POST')
        for k, v in headers.items():
            try:
                req.add_header(k, str(v))
            except (TypeError, ValueError) as _he:  # 【修复 2026-09-22】关键路径：头设置失败会导致上游 401/400，必须留痕
                _log('[WARN] add_header %s failed: %r' % (k, _he))
        try:
            # 直连，不使用环境代理（loopback/内网及 API 直连都更可靠）
            # 【出域代理 Phase 3 2026-12-05】直连兜底线路前置闸（层1 dual_protocol 已在
            # 其 _post 内过闸，此处为 fallback 线路的同等防线）
            import util_http as _uh
            _why = _uh.gate(url, actor='agent_loop', channel='llm')
            if _why:
                raise urllib.error.URLError('egress blocked: %s' % _why)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with opener.open(req, timeout=UPSTREAM_TIMEOUT) as resp:
                body = resp.read().decode('utf-8', errors='replace')
            return json.loads(body)
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError) as e:
            # HTTPError 是上游明确返回错误（如 4xx/5xx）
            if isinstance(e, urllib.error.HTTPError):
                _body = ''
                try:
                    _body = e.read().decode('utf-8', errors='replace')[:800]
                except (OSError, AttributeError, ValueError) as _sw:
                    _log("[loop] swallow@L288: %r" % _sw)
                    pass
                _low = _body.lower()
                _risk = e.code in (400, 401, 403, 422, 429) and (
                    'high risk' in _low or 'considered high' in _low
                    or 'rejected because' in _low or 'risk control' in _low)
                # 【风控自愈】MiMo 等上游风控拒绝（high risk）：不抛错杀循环，
                # 降载重试——去掉 tools + 截短历史，让模型直接收口作答
                if _risk and attempt < 2:
                    _log('upstream high-risk rejection (attempt %d), mitigate & retry: %s'
                         % (attempt + 1, _body[:200]))
                    _fallback_log('risk_mitigation', ctx, 'tools dropped, history truncated')
                    try:
                        _p2 = dict(payload)
                        _p2.pop('tools', None)
                        _ms = list(_p2.get('messages') or [])
                        _sys = [m for m in _ms if isinstance(m, dict) and m.get('role') == 'system']
                        _rest = [m for m in _ms if not (isinstance(m, dict) and m.get('role') == 'system')]
                        _p2['messages'] = _sys + _rest[-12:]
                        data = json.dumps(_p2, ensure_ascii=True).encode('utf-8')
                    except (TypeError, ValueError, KeyError, AttributeError) as _me:
                        _log('risk mitigation build failed: %r' % _me)
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise RuntimeError('agent_loop upstream HTTP %s: %s' % (e.code, _body or e.reason)) from e
            last_err = e
            if attempt < 2:
                _log('upstream transient error (attempt %d): %s, retrying' % (attempt + 1, e))
                time.sleep(0.4 * (attempt + 1))
    raise RuntimeError('agent_loop upstream call failed after retries: %s' % last_err)


def _extract_message(resp):
    """从 OpenAI 兼容响应中取 message dict；取不到返回 None。"""
    if not isinstance(resp, dict):
        return None
    choices = resp.get('choices') or []
    if not choices:
        return None
    return (choices[0] or {}).get('message') or None


def _tc_name(tc):
    """取工具调用名（兼容标准格式与简化格式）"""
    if not isinstance(tc, dict):
        return ''
    fn = tc.get('function') or {}
    return fn.get('name') or tc.get('name') or ''


def _tc_schema_gate(name, args, call_id=''):
    """跨边界工具调用协议 schema 硬门（bravo 2026-12-06，事件/工具面接线增量车道）。

    暴露面：仅限蜂群（swarm_dispatch/collect）与 MCP 扩展工具——名字均为
    构造性 ASCII（MCP 规范 ^[a-zA-Z0-9_-]{1,64}$），存量中文名工具不走本门。
    返回 None=通过；str=违规原因（调用方转模型可读错误，不执行脏调用）。
    兼容 validate_tool_call 新旧两代签名（kwargs 优先，dict 形态 TypeError 兜底）；
    schema 库缺失时放行（对齐 protocol_schemas.validate 的降级哲学）。
    """
    try:
        from protocol_schemas import validate_tool_call as _vtc
    except Exception:
        return None
    _a = args if isinstance(args, dict) else {}
    try:
        try:
            _vtc(name=name, args=_a, call_id=call_id or None)  # 新签名（kwarg 形态）
        except TypeError:
            _vtc({'name': name, 'args': _a, 'call_id': call_id or None})  # 旧签名 dict
        return None
    except Exception as e:
        return str(e)[:200]


def _extract_tool_calls(message):
    """提取工具调用，返回【OpenAI 标准完整格式】（type:'function' + function:{name,arguments}）。

    【修复】之前返回简化格式 {id,name,arguments}，直接塞进下一轮 messages 后被
    上游 API 400 拒绝（tool_calls 必须是 function 类型对象）。
    下游 execute_tool_calls 同时兼容两种格式。
    """
    tcs = message.get('tool_calls') if isinstance(message, dict) else None
    if not isinstance(tcs, list):
        return []
    out = []
    for tc in tcs:
        if not isinstance(tc, dict):
            continue
        fn = tc.get('function') or {}
        out.append({
            'id': tc.get('id') or '',
            'type': 'function',
            'function': {'name': fn.get('name') or '', 'arguments': fn.get('arguments') or '{}'},
        })
    return out


def _engine_preferred_model(engine_id):
    """读取引擎 manifest 的 preferred_model（模型偏好配置，可为空）。"""
    try:
        mpath = os.path.join(os.path.dirname(_DIR), engine_id, 'manifest.json')
        with open(mpath, 'r', encoding='utf-8-sig') as f:
            m = json.load(f)
        pm = str(m.get('preferred_model') or '').strip()
        return pm or None
    except (OSError, ValueError, TypeError, AttributeError):
        return None


_reject_seq = 0
_fold_seq = 0  # 轮次折叠原文存档计数（v5.5.5 L2）
_fold_gen = 0  # E1 渐进折叠代数计数（三轮攻坚 alpha 2026-12-05）：每折叠一次+1，摘要按代渐进老化


def _reject_tool_results(results, cfg=None):
    """【工具结果打回】超大/失败的结果不进上下文，原文落盘存档，替换为短通知。
    好处：上下文立刻干净，不带错误的工具结果继续跑浪费 token；模型按通知换方法或分片查回原文。"""
    _cfg = dict(REJECT_DEFAULTS, **(cfg or {}))
    if not _cfg.get('enabled'):
        return results
    try:
        os.makedirs(_cfg['archive_dir'], exist_ok=True)
    except (OSError, TypeError, KeyError) as _ae:  # 【修复 2026-09-22】归档目录建失败 → 超大工具结果无处落盘，必须留痕
        _log('[WARN] reject_tool_results makedirs %s failed: %r'
             % (_cfg.get('archive_dir'), _ae))
    out = []
    _keep = int(_cfg.get('head_tail_keep') or 0)   # >0 时启用首尾保留截断（如 turbo=6000）
    for i, r in enumerate(results or []):
        if not isinstance(r, dict) or r.get('role') != 'tool':
            out.append(r)
            continue
        content = str(r.get('content') or '')
        # 轻量截断：超长但未到打回线 → 保留头尾+提示省略，省一轮"查档"来回
        if _keep and len(content) > _keep and len(content) <= int(_cfg.get('max_chars') or 20000):
            head = content[: _keep * 2 // 3]
            tail = content[-(_keep // 3):]
            cut = len(content) - len(head) - len(tail)
            out.append({'role': 'tool', 'tool_call_id': r.get('tool_call_id') or r.get('id') or '',
                        'content': '%s\n\n[...中间省略 %d 字符，如需完整内容用工具缩小范围重查...]' % (head, cut),
                        '_ok': r.get('_ok')})
            continue
        failed = (r.get('_ok') is False)
        _max = int(_cfg.get('max_chars') or 20000)
        too_long = len(content) > _max
        # 失败打回仅针对长失败内容；短失败通知（如 codex DEFERRED/REJECTED）原文放行，保留指令语义
        _fail_big = failed and _cfg.get('reject_failed') and len(content) > int(_cfg.get('min_fail_len') or 0)
        if not (too_long or _fail_big):
            out.append(r)
            continue
        reason = ('执行失败+超长(%d字符>上限%d)' % (len(content), _max) if (too_long and _fail_big)
                  else '超长(%d字符>上限%d)' % (len(content), _max) if too_long else '执行失败')
        # 原文落盘存档（JSON，含摘要），供模型按需分片查回
        arc_path = ''
        try:
            stamp = time.strftime('%Y%m%d_%H%M%S')
            global _reject_seq
            _reject_seq += 1
            safe_name = ''.join(ch if ch.isalnum() else '_' for ch in str(r.get('tool_name') or ''))[:40]
            arc_path = os.path.join(_cfg['archive_dir'], 'reject_%s_%d_%s_%d.json' % (stamp, i, safe_name or 'tool', _reject_seq))
            with open(arc_path, 'w', encoding='utf-8') as f:
                json.dump({'tool_name': r.get('tool_name') or '',
                           'tool_call_id': r.get('tool_call_id') or r.get('id') or '',
                           'ok': not failed, 'reason': reason, 'len': len(content),
                           'archived_at': time.strftime('%Y-%m-%d %H:%M:%S'), 'content': content},
                          f, ensure_ascii=False, indent=1)
        except Exception as e:
            _log('reject archive failed: %s' % e)
            arc_path = ''
        notice = str(_cfg.get('notice') or '').format(
            reason=reason, n=len(content), path=arc_path or '(存档写入失败，原文已丢弃)')
        _log('tool result rejected (%s), archived -> %s' % (reason, arc_path or 'N/A'))
        out.append({'role': 'tool', 'tool_call_id': r.get('tool_call_id') or r.get('id') or '',
                    'content': notice, '_ok': not failed})
    return out

# ===================== 轮次折叠（v5.4.6）=====================
# 上下文超窗口阈值时，把最早N轮 tool_call/result 成对替换为摘要，末2轮保护、
# 只在完整轮边界折叠（不产生 orphan tool_result）。开关 ZF_FOLD_HISTORY=0 关闭。
def _fold_history(messages, write_back=False):
    """【20261202 write_back】循环内调用传 write_back=True：折叠结果原地写回真源 messages，
    根除「只折叠发往上游的副本 → 真源不瘦身 → 每轮重复折叠+重复落盘存档」病灶。
    write_back=False 保持旧语义（纯函数），兼容既有调用方。"""
    if os.environ.get('ZF_FOLD_HISTORY', '1').strip() == '0':
        return messages
    try:
        _win = int(os.environ.get('ZF_CTX_WINDOW_CHARS', '240000'))
        _thr = float(os.environ.get('ZF_FOLD_THRESHOLD', '0.7'))
    except ValueError:
        _win, _thr = 240000, 0.7
    msgs = [m for m in (messages or []) if isinstance(m, dict)]
    # 【P3 预算修正 2026-12-06 alpha 上下文攻坚】旧码 str(list) 对 tool_calls/结构化 content
    # 只算 Python repr 长度，远小于上游实际序列化体积（JSON 引号/转义）→ 预算低估 →
    # 折叠触发滞后、逼近真窗口才折，突变截断风险。改按 JSON 序列化长度估（单条上限 60000
    # 防炸预算），序列化失败回退旧 str() 口径。开关 ZF_FOLD_BUDGET_JSON=0 回退旧行为。
    def _msg_len(m):
        try:
            if os.environ.get('ZF_FOLD_BUDGET_JSON', '1').strip() != '0':
                return (min(len(json.dumps(m.get('content', ''), ensure_ascii=False,
                                           default=str)), 60000)
                        + min(len(json.dumps(m.get('tool_calls') or [], ensure_ascii=False,
                                             default=str)), 60000))
        except Exception:
            pass
        return len(str(m.get('content', ''))) + len(str(m.get('tool_calls', '')))
    _total = sum(_msg_len(m) for m in msgs)
    if _total <= _win * _thr:
        return messages
    _PROTECT = 6  # 末2轮永不折叠
    _sys = [m for m in msgs if m.get('role') == 'system']
    _rest = [m for m in msgs if m.get('role') != 'system']
    _cut = len(_rest) - _PROTECT
    if _cut <= 4:
        return messages
    # 回退到最近的 user 边界，保证 tool_call/result 成对折叠
    while _cut > 0 and _rest[_cut].get('role') != 'user':
        _cut -= 1
    if _cut <= 0:
        # 【P3 兜底边界 2026-12-06 alpha 上下文攻坚】长跑智能体会话可在可折叠区没有任何
        # user 边界（连续工具循环/协作播报），旧码此处直接放弃 → 上下文只涨不折叠 →
        # 上游 400 拒收（实测病：纯工具长跑会话折叠从未触发）。兜底：允许保留段从
        # assistant 消息开切，只要不以孤立 tool 结果开头（tool 消息必须跟在其
        # assistant tool_calls 之后，配对完整；assistant 开头的消息序列上游接受）。
        _cut = len(_rest) - _PROTECT
        while _cut > 0 and _rest[_cut].get('role') == 'tool':
            _cut -= 1
        if _cut <= 0:
            return messages
        _log('[loop] fold boundary fallback: no user edge, cut at assistant (cut=%d)' % _cut)
    _old, _new = _rest[:_cut], _rest[_cut:]
    _tools_used = []
    for m in _old:
        if m.get('role') == 'assistant' and isinstance(m.get('tool_calls'), list):
            for tc in m['tool_calls']:
                _tools_used.append(str((tc.get('function') or {}).get('name') or '?'))
    # ---- L1 摘要生成（HPCD 升级）：默认走 context_distill.fact_card 结构化事实卡 ----
    # 按「价值模式」扫描被折叠消息【全文】，抽出路径/命令/退出码/数字/错误/决策/URL 高价值行；
    # 头部180字符盲截的盲区（事实在中后段即蒸发）被消除。开关 ZF_FOLD_FACTCARD=0
    # 或模块导入/调用失败 → 回退旧「头部片段」行为（下方分支原样保留，保证可回退）。
    _factcard = ''
    if os.environ.get('ZF_FOLD_FACTCARD', '1').strip() != '0':
        try:
            from engines.common.context_distill import fact_card as _fact_card
            _factcard = _fact_card(_old) or ''
        except Exception as _fc_e:
            _log('[loop] fact_card failed, fallback to head-frag: %r' % _fc_e)
            _factcard = ''
    if not _factcard:
        # 旧路径：头部片段盲截（回退语义，勿删——bravo 对照测试依赖此行为）
        _FRAG_LEN = int(os.environ.get('ZF_FOLD_FRAG_LEN', '180'))
        _FRAG_BUDGET = int(os.environ.get('ZF_FOLD_FRAG_BUDGET', '3600'))
        _frags, _fb = [], 0
        for m in _old:
            c = m.get('content')
            c = c if isinstance(c, str) else (json.dumps(c, ensure_ascii=False) if c else '')
            c = c.strip().replace('\n', ' ')
            if not c:
                continue
            role = m.get('role') or '?'
            frag = c[:_FRAG_LEN] + ('…' if len(c) > _FRAG_LEN else '')
            _cost = len(role) + len(frag) + 4
            if _fb + _cost > _FRAG_BUDGET:
                break
            _frags.append('[%s] %s' % (role, frag))
            _fb += _cost
    else:
        _frags = []
    # ---- P1 语义摘要（2026-12-05 alpha）：折叠时调系统内模型生成 ≤800字叙事性结构化摘要 ----
    # 成功→与事实卡【共存双保险】（摘要叙事连贯 + 事实卡保精确路径/数字/退出码）；失败→静默只留事实卡。
    # 有界阻塞：_call_llm(timeout=25, max_attempts=1)，每次折叠事件最多 +25s；开关 ZF_FOLD_SEMANTIC=0 整体禁用。
    _digest = ''
    if _old and os.environ.get('ZF_FOLD_SEMANTIC', '1').strip() != '0':
        try:
            from zf3d_commands import _call_llm as _sem_llm
            _feed = _factcard or u' ǀ '.join(_frags)
            _raw_head = u''
            for m in _old[:6]:
                _c = m.get('content')
                _c = _c if isinstance(_c, str) else (json.dumps(_c, ensure_ascii=False) if _c else '')
                _raw_head += _c[:500] + u'\n'
            _sem_prompt = (
                u'[上下文压缩任务，「简洁」规则不适用，只输出摘要正文不要客套。]\n'
                u'请把以下被折叠的智能体工作过程压缩为不超过800字的结构化摘要，'
                u'按顺序涵盖：任务背景→已做决策→涉及文件路径→关键数字与结论→下一步。\n'
                u'---事实卡---\n' + _feed[:4000] +
                u'\n---原文片段---\n' + _raw_head[:6000])
            _dtxt, _derr = _sem_llm(_sem_prompt, timeout=25, max_attempts=1,
                                    project_ctx=u'你是上下文压缩助手，只输出摘要正文。')
            if not _derr and _dtxt and _dtxt.strip():
                _digest = _dtxt.strip()[:800]
                _log('[loop] semantic digest ok (%d chars)' % len(_digest))
        except Exception as _sem_e:
            _log('[loop] semantic digest failed (keep factcard): %r' % _sem_e)
    # ---- P1 fact_share 读回侧（2026-12-06 alpha 上下文攻坚）：跨会话事实卡检索注入 ----
    # 痛点：fact_share 此前只有写侧（session_distill bridge 收口写卡），折叠时从不读回——
    # 历史会话结论卡躺在 fact_cards.jsonl 无法召回（对标 LangGraph Store put/search 闭环
    # 的 search 半边缺失）。方案：折叠时用本批执行过的工具名做关键词检索历史卡，注入 ≤2 条
    # （每卡 ≤400 字、总预算 ≤1200 字）。开关 ZF_FOLD_FACTSHARE=0 关闭；异常静默跳过。
    _fsh = ''
    if os.environ.get('ZF_FOLD_FACTSHARE', '1').strip() != '0':
        try:
            from fact_share import search as _fs_search  # server 根模块（与 compress_audit 同层）
            _kws = []
            for _t in dict.fromkeys(_tools_used):
                _t2 = str(_t).strip().lower()
                if len(_t2) >= 4 and _t2 not in _kws:
                    _kws.append(_t2)
            _seen_texts = set()
            _picked = []
            for _kw in _kws[:4]:
                for _card in _fs_search(_kw, limit=3):
                    _ct = str(_card.get('text') or '').strip()
                    if not _ct or _ct in _seen_texts:
                        continue
                    _seen_texts.add(_ct)
                    _picked.append(_ct[:400])
                    if len(_picked) >= 2:
                        break
                if len(_picked) >= 2:
                    break
            if _picked:
                _fsh = (u'\n[跨会话事实卡] 历史会话相关结论（fact_share 检索关键词: %s）：\n- '
                        % u','.join(_kws[:4])) + u'\n- '.join(_picked)
                if len(_fsh) > 1200:
                    _fsh = _fsh[:1200] + u'…'
                _log('[loop] fact_share recall ok (%d cards, %d chars)'
                     % (len(_picked), len(_fsh)))
        except Exception as _fs_e:
            _log('[loop] fact_share recall skipped: %r' % _fs_e)
            _fsh = ''
    # ---- L2 折叠原文落盘：原文写入 tool_result_archive，可用 search_archive 关键词找回 ----
    _arc_tip = ''
    _arch_on = os.environ.get('ZF_FOLD_ARCHIVE', '1').strip() != '0'
    if _arch_on:
        # fold 原文目录必须 == search_archive 检索目录，否则「关键词找回折叠原文」闭环断裂。
        # 单一真源优先取 search_archive.ARCHIVE_DIR（包路径优先，兼容裸名 import）；
        # 两者都失败时用与 search_archive 完全相同的算法兜底，
        # 绝不复用 REJECT_DEFAULTS['archive_dir']（那是项目根路径，与检索目录不同源）。
        _ad = ''
        for _imp in ('engines.common.search_archive', 'search_archive'):
            try:
                _ad = getattr(__import__(_imp, fromlist=['ARCHIVE_DIR']), 'ARCHIVE_DIR')
                break
            except Exception:
                continue
        if not _ad:
            _ad = os.path.normpath(os.path.join(_DIR, '..', '..', 'private', 'tool_result_archive'))
        try:
            os.makedirs(_ad, exist_ok=True)
            global _fold_seq
            _fold_seq += 1
            stamp = time.strftime('%Y%m%d_%H%M%S')
            dump = []
            for m in _old:
                c = m.get('content')
                c = c if isinstance(c, str) else (json.dumps(c, ensure_ascii=False) if c else '')
                dump.append({'role': m.get('role') or '?', 'content': c,
                             'tool_calls': m.get('tool_calls') or []})
            arc_path = os.path.join(_ad, 'fold_%s_%d.json' % (stamp, _fold_seq))
            with open(arc_path, 'w', encoding='utf-8') as f:
                json.dump({'tool': '_fold_history', 'reason': 'context_folded',
                           'archived_at': time.strftime('%Y-%m-%d %H:%M:%S'),
                           'len': sum(len(d['content']) for d in dump),
                           'content': json.dumps(dump, ensure_ascii=False),
                           'turns': dump},
                          f, ensure_ascii=False)
            _arc_tip = ('被折叠轮次的【完整原文】已存档（%s）；'
                        '如需精确细节，用 search_archive 按关键词检索存档原文，'
                        '或用 read_file 对该路径分片读取。' % arc_path)
        except Exception as _fe:
            _log('fold archive failed: %r' % _fe)
            _arc_tip = ''
    _sum = (u'[上下文折叠] 早期 %d 条消息已折叠，执行过的工具: %s。'
            % (len(_old), u','.join(dict.fromkeys(_tools_used)) or u'无'))
    if _digest:
        _sum += (u' 以下为被折叠内容的【语义摘要】（模型生成，叙事上下文）：' + _digest)
    if _factcard:
        _sum += (u' 以下为被折叠内容的【结构化事实卡】（全行扫描抽取，供精确回忆）：\n'
                 + _factcard)
    elif _frags:
        _sum += (u' 以下为被折叠内容的【头部片段】（仅供回忆，非完整）：'
                 + u' ǀ '.join(_frags))
    _sum += (u' ' + _arc_tip) if _arc_tip else u' 关键结论请写入 project_record 兜底。'
    if _fsh:
        _sum += _fsh
    # ===== C2 长任务计划钩子（alpha 2026-12-05 上下文攻坚·S2 治理）：折叠摘要带活跃计划 =====
    # 痛点：长任务跨折叠后，模型只见摘要不见「当前计划/下一步」，接力断链。
    # 契约（charlie 定稿 v1.0）：context_distill.plan_hook() -> str（无参，''=无活跃计划），
    # 为空/模块缺失/异常时走本地最小回退（直接读 long_plan 活跃计划概览）。
    # 双层全挂 → 静默跳过零影响。开关 ZF_FOLD_PLANHOOK=0 关闭。
    if os.environ.get('ZF_FOLD_PLANHOOK', '1').strip() != '0':
        _hook = ''
        try:
            from engines.common.context_distill import plan_hook as _plan_hook
            _hook = str(_plan_hook() or '').strip()
        except Exception as _ph_e:
            _log('[loop] plan_hook unavailable, local fallback: %r' % _ph_e)
            _hook = ''
        if not _hook:
            # 本地最小回退：不依赖 context_distill，直接读 long_plan 概览
            try:
                from tools.coding.backend import long_plan as _lp
                _plan = _lp.stats(plan_id='')
                if isinstance(_plan, dict) and not _plan.get('all_done', True):
                    _act = _plan.get('plan') or _plan.get('active') or _plan
                    _pid = str(_act.get('id') or _act.get('plan_id') or '')
                    if _pid:
                        _hook = (u'[活跃计划钩子] 长任务计划 %s（跨折叠勿丢）：'
                                 u'续做前先 long_plan(action=stats, plan_id=%s) 对齐进度，'
                                 u'按计划下一步推进，收口前 plan_batch(action=report) 回写。'
                                 % (_pid, _pid))
            except Exception as _lf_e:
                _log('[loop] plan hook fallback skipped: %r' % _lf_e)
        if _hook:
            _sum += u'\n' + _hook
            _log('[loop] plan hook injected (%d chars)' % len(_hook))
    # ===== D1 跨会话统一任务账本钩子（charlie 2026-12-05 上下文攻坚二轮）=====
    # 痛点：超长计划/任务清单/工单/蜂群四套存储各自为政，重启后的新会话不知
    # 全系统「还有哪些活没干完」，接力丢活（实战案例：重启后找不到 lp-20261205-205952）。
    # 契约（charlie 定稿 v1.0）：tools.coding.backend.task_ledger.handle({'action':'scan'})
    # 只读四源不写业务数据，快照落 server/data/task_ledger.json。
    # 引擎层无 tools ctx.get_db，DB 两源（清单/工单）在此跳过，独立 scan 全覆盖。
    # 输出经 bounded_read.clamp_text 有界（≤12行）。开关 ZF_TASK_LEDGER=0 关闭。
    # 双层全挂 → 静默跳过零影响。
    if os.environ.get('ZF_TASK_LEDGER', '1').strip() != '0':
        try:
            from tools.coding.backend import task_ledger as _tlr
            from tools.coding.backend.bounded_read import clamp_text as _lr_clamp
            _lctx = type('_Lctx', (), {'base_dir': os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))})()
            _lr = _tlr.handle({'action': 'scan'}, _lctx)
            if _lr.get('ok') and (_lr.get('summary') or {}).get('open_items'):
                _ls = _lr['summary']
                _lr_lines = [u'[跨会话任务账本] 全系统未完 %d 项/阻塞 %d 步——重启或新会话请先对账再开新工（task_ledger scan 看全量）：'
                             % (_ls.get('open_items', 0), _ls.get('blocked_steps', 0))]
                for _e in (_lr.get('open') or [])[:6]:
                    _lr_lines.append(u'  - %s:%s %s（done %d/%d）' % (
                        _e.get('source', ''), _e.get('id', ''),
                        str(_e.get('title', ''))[:40], _e.get('done', 0), _e.get('total', 0)))
                _sum += u'\n' + _lr_clamp(u'\n'.join(_lr_lines), max_lines=12,
                                          max_bytes=1200, label='task_ledger')
                _log('[loop] task_ledger injected (open=%s)' % _ls.get('open_items', 0))
        except Exception as _tl_e:
            _log('[loop] task_ledger skipped: %r' % _tl_e)
    # ===== D4「最近访问文件」注入钩子（charlie 2026-12-06 上下文攻坚）：折叠摘要尾部找回工作现场 =====
    # 对标 Anthropic compaction「压缩后携带最近访问的 5 个文件继续工作」。file_tracker 模块
    # 缺失/空记录/异常 → 静默跳过零影响；开关 ZF_FILE_TRACKER=0 关闭（与记录侧同一开关）。
    if os.environ.get('ZF_FILE_TRACKER', '1').strip() != '0':
        try:
            from tools.coding.backend import file_tracker as _ft2
            _recent = str(_ft2.recent_files(5) or '').strip()
            if _recent:
                _sum += u'\n' + _recent
                _log('[loop] recent-files injected (%d chars)' % len(_recent))
        except Exception as _rf_e:
            _log('[loop] recent-files skipped: %r' % _rf_e)
    _folded = _sys + [{'role': 'user', 'content': _sum}] + _new
    # ===== E1 渐进折叠 v2（2026-12-05 三轮攻坚 alpha）：递归折叠摘要渐进老化（Anthropic compaction 对标）=====
    # 痛点：二次折叠时旧「[上下文折叠]」摘要被当普通消息重新喂给 fact_card/语义摘要——
    # 摘要被二次消化 → 细节蒸发 → 叙事漂移 → L3 深度只剩模糊印象（多次折叠会话实测病）。
    # 方案：摘要不再无级压缩，走【渐进老化】——本函数跨次调用累计折叠代数（模块级 _fold_gen 计数），
    # 每代把上代摘要按 65% 线性收缩（L2 压缩），至 ≥3 代则锁定最小守护份额（不再收缩）。
    # 与 HPCD 分层兼容：代内抽取（fact_card）照旧；跨代只做比例收缩。开关 ZF_FOLD_PROG=0 关闭。
    if os.environ.get('ZF_FOLD_PROG', '1').strip() != '0':
        try:
            global _fold_gen
            _fold_gen += 1
            for _m in _folded:  # 只处理本代产出的折叠摘要段，不碰工具与用户原文
                if _m.get('role') == 'user' and isinstance(_m.get('content'), str) \
                        and _m['content'].startswith(u'[上下文折叠]'):
                    _c = _m['content']
                    _old_sum_len = len(_c)
                    _prev = _fold_gen - 1
                    if _prev <= 0:
                        pass  # 首代摘要原样保留（信息最全）
                    elif _prev >= 3:
                        pass  # ≥3 代：已锁最小守护份额，不再收缩
                    else:
                        _keep = max(200, int(len(_c) * (0.65 ** _prev)))
                        if _keep < len(_c):
                            # 【bravo 修复 2026-12-06】原码直呼 smart_clip 未导入，NameError 被
                            # 下方 except 静默吞掉 → 渐进收缩死代码（二代摘要实测 1854→1855 不缩）。
                            # 改局部导入 clip_text_smart（context_distill 姊妹函数），与 L886/L998 范式一致。
                            try:
                                from engines.common.context_distill import clip_text_smart as _cts
                            except Exception:
                                from context_distill import clip_text_smart as _cts
                            _c = _cts(_c, _keep)
                    _m['content'] = _c
            _log('[loop] E1 progressive fold: gen=%d' % _fold_gen)
        except Exception as _pg_e:
            _log('[loop] E1 progressive fold skipped: %r' % _pg_e)
    # 【P0#4 压缩审计 ZF_COMPRESS_AUDIT】折叠事件入账：折叠了多少/执行过哪些工具/是否带事实卡与语义摘要
    try:
        from compress_audit import log_event as _ca
        _ca('fold_history', engine='agent_loop', n_folded=len(_old), n_keep=len(_new),
            chars_before=int(_total), tools=sorted(set(_tools_used))[:12],
            factcard=bool(_factcard), digest=bool(_digest), archived=bool(_arc_tip),
            fold_gen=int(globals().get('_fold_gen', 0)))
    except Exception:
        pass
    # 【20261202 write_back】折叠结果原地写回真源：下次折叠基于已瘦身的列表，不重复折叠已折叠段。
    if write_back and isinstance(messages, list):
        try:
            messages[:] = _folded
        except Exception as _wb_e:
            _log('[loop] fold write_back failed: %r' % _wb_e)
    return _folded
# =================== 轮次折叠结束 ===================


# -*- coding: utf-8 -*-
# 拆分分段模块：由原 agent_loop.py 按行段【无改动】切分，由同名门面加载合并。
def _build_tool_pipeline(messages, hooks, tool_schemas, skill_wl=None):
    """S3 拆分自 run_agent_loop（纯搬家）：蜂群/MCP/sys_*/iApp 四层 schema 注入 + 执行包装链。
    返回最终执行器 _mcp_exec_wrap（最外层包装，含全部拦截）。"""
    # ===== 蜂群工具内核级注入：所有引擎通用（此前只挂在 codex_style，其他引擎看不到该工具）=====
    # [D4 2026-12-06 alpha] task=子智能体任务委派（同步单件+结论回传），加入内核注入清单
    _swarm_names = ('task', 'swarm_dispatch', 'swarm_collect', 'swarm_status')
    try:
        from engines.common.swarm_tools import get_schemas as _swarm_schemas
        _have = {s.get('function', {}).get('name') for s in (tool_schemas or []) if isinstance(s, dict)}
        _extra = [s for s in _swarm_schemas() if s.get('function', {}).get('name') not in _have]
        if _extra:
            tool_schemas = list(tool_schemas or []) + _extra
    except (ImportError, AttributeError, TypeError, ValueError, KeyError) as _sw_e:
        _log('[loop] swarm schema inject failed: %s' % _sw_e)

    # ===== 蜂巢使用指引内核级注入：所有引擎通用（提示词引导不再只写 codex_style）=====
    try:
        _swarm_hint = ("\n[蜂巢/蜂群并行] 当任务包含 3 个以上独立子任务（多文件分析、多个问题、"
                       "批量检查、并行草稿等），你必须优先调用 swarm_dispatch 把子任务并发派发"
                       "给后台蜂群，再用 swarm_collect(batch_id) 收集结果，而不是自己逐个完成。"
                       "蜂巢在后台用多个 LLM 并发跑子任务，更快更省。主动使用。"
                       "[task 子智能体] 单件子任务（调研/验证/分析）需要立即拿结论时，用 task(prompt) "
                       "同步委派给隔离子智能体（prompt 必须自包含），只回传结论摘要不污染主对话；"
                       "批量并发场景仍用 swarm_dispatch；子智能体不能再委派 task。\n")
        # 【fix2#192 2026-12-04 charlie】不再原地改写存量 system 消息（历史污染：提示词
        # 逐次膨胀+回写共享列表）。改为每 run 一次尾部追加 user 提示（严格上游 system
        # 必须居首，尾部 system 同样会被 400；user 提示零时序风险）。
        messages.append({'role': 'user', 'content': _swarm_hint.strip()})
    except Exception as _sw_e2:
        _log('[loop] swarm hint inject failed: %s' % _sw_e2)

    def _swarm_exec_wrap(tool_calls, _ctx):
        # 蜂群工具拦截执行；其余工具透传给引擎原执行器（并行工具也保留）
        swarm_tcs = [tc for tc in tool_calls if _tc_name(tc) in _swarm_names]
        rest = [tc for tc in tool_calls if _tc_name(tc) not in _swarm_names]
        out = []
        if rest:
            out.extend(hooks['exec'](rest, _ctx) or [])
        if swarm_tcs:
            from engines.common.swarm_tools import execute as _swarm_exec
            for tc in swarm_tcs:
                tc_id = tc.get('id') or ''
                args = tc.get('arguments') or tc.get('function', {}).get('arguments') or {}
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                _gate = _tc_schema_gate(_tc_name(tc), args, tc_id)
                if _gate:
                    out.append({'tool_call_id': tc_id, 'role': 'tool',
                                'content': '[schema] 跨边界工具调用被拒: %s' % _gate,
                                '_ok': False})
                    continue
                try:
                    ok, result = _swarm_exec(_tc_name(tc), args, _ctx)
                except Exception as e:
                    ok, result = False, 'swarm error: %s' % e
                out.append({'tool_call_id': tc_id, 'role': 'tool', 'content': result, '_ok': ok})
        return out
    # ===== MCP 工具 schema 注入 + 名称集合（供 _mcp_exec_wrap 分发）=====
    _mcp_names = set()
    try:
        from extensions import mcp as _mcp_mod
        _have_mcp = {s.get('function', {}).get('name') for s in (tool_schemas or []) if isinstance(s, dict)}
        _mcp_extra = [s for s in _mcp_mod.get_agent_tools()
                      if s.get('function', {}).get('name') not in _have_mcp]
        if _mcp_extra:
            tool_schemas = list(tool_schemas or []) + _mcp_extra
            _mcp_names = {s['function']['name'] for s in _mcp_extra}
            _log('[loop] mcp schema inject: %d tools' % len(_mcp_extra))
    except Exception as _mcp_e:
        _log('[loop] mcp schema inject failed: %s' % _mcp_e)

    # ===== MCP 执行分发（对齐大厂规格）：mcp_* 工具走 MCP 长连接通道 =====
    _swarm_orig_exec = _swarm_exec_wrap
    def _mcp_exec_wrap(tool_calls, _ctx):
        _mcp_tcs = [tc for tc in tool_calls if _tc_name(tc) in _mcp_names]
        _rest = [tc for tc in tool_calls if _tc_name(tc) not in _mcp_names]
        _out = list(_swarm_orig_exec(_rest, _ctx) or []) if _rest else []
        if _mcp_tcs:
            from extensions import mcp as _mcp_mod2
            for tc in _mcp_tcs:
                tc_id = tc.get('id') or ''
                _a = tc.get('arguments') or tc.get('function', {}).get('arguments') or {}
                if isinstance(_a, str):
                    try:
                        _a = json.loads(_a)
                    except ValueError:
                        _a = {}
                _gate = _tc_schema_gate(_tc_name(tc), _a, tc_id)
                if _gate:
                    _out.append({'tool_call_id': tc_id, 'role': 'tool',
                                 'content': '[schema] 跨边界工具调用被拒: %s' % _gate,
                                 '_ok': False})
                    continue
                try:
                    _r = _mcp_mod2.call_mcp_tool(_tc_name(tc), _a)
                    _ok, _c = True, json.dumps(_r, ensure_ascii=False)[:20000]
                except Exception as e:
                    _ok, _c = False, 'mcp error: %s' % e
                _out.append({'tool_call_id': tc_id, 'role': 'tool', 'content': _c, '_ok': _ok})
        return _out

    # ===== 总线工具执行分发（2026-12-05 alpha·扩展生态攻坚）：bus_* 动态/插件工具 =====
    _bus_names = set()
    _bus_exec = {}
    try:
        from extensions import bus as _bus_mod
        _have_all = {s.get('function', {}).get('name') for s in (tool_schemas or []) if isinstance(s, dict)}
        _bus_schemas, _bus_exec = _bus_mod.agent_tool_schemas(exclude=_have_all)
        if _bus_schemas:
            tool_schemas = list(tool_schemas or []) + _bus_schemas
            _bus_names = {s['function']['name'] for s in _bus_schemas}
            _log('[loop] bus schema inject: %d tools' % len(_bus_schemas))
    except Exception as _bus_e:
        _log('[loop] bus schema inject failed: %s' % _bus_e)
    # ===== 系统感知+操控工具注入（智能体OS·阶段A/C）：sys_* 工具所有引擎通用 =====
    _sys_names = set()
    _sys_exec_map = {}
    try:
        from engines.common.sys_tools import get_schemas as _sys_schemas
        from engines.common.sys_tools import execute as _sys_exec_a
        _sys_exec_map.update({n: _sys_exec_a for n in
                              ('sys_overview', 'sys_process_list', 'sys_disk', 'sys_net')})
    except Exception as _sys_e:
        _log('[loop] sys_tools load failed: %s' % _sys_e)
    try:
        from engines.common.sys_ui import get_schemas as _sysu_schemas
        from engines.common.sys_ui import execute as _sys_exec_u
        _sys_exec_map.update({n: _sys_exec_u for n in
                              ('sys_ui_foreground', 'sys_ui_windows', 'sys_ui_screen')})
    except Exception as _sysu_e:
        _log('[loop] sys_ui load failed: %s' % _sysu_e)
    try:
        from engines.common.sys_control import get_schemas as _sysc_schemas
        from engines.common.sys_control import execute as _sys_exec_c
        _sys_exec_map.update({n: _sys_exec_c for n in
                              ('sys_proc_kill', 'sys_service_control', 'sys_task_schedule', 'sys_reg')})
    except Exception as _sysc_e:
        _log('[loop] sys_control load failed: %s' % _sysc_e)
    try:
        from engines.common.sys_input import get_schemas as _sysi_schemas
        from engines.common.sys_input import execute as _sys_exec_i
        _sys_exec_map.update({n: _sys_exec_i for n in
                              ('sys_input_click', 'sys_input_type', 'sys_input_key', 'sys_input_scroll')})
    except Exception as _sysi_e:
        _log('[loop] sys_input load failed: %s' % _sysi_e)
    try:
        from engines.common.sys_hotkey import get_schemas as _sysh_schemas
        from engines.common.sys_hotkey import execute as _sys_exec_h
        _sys_exec_map.update({n: _sys_exec_h for n in
                              ('sys_hotkey_register', 'sys_hotkey_list', 'sys_hotkey_unregister')})
    except Exception as _sysh_e:
        _log('[loop] sys_hotkey load failed: %s' % _sysh_e)
    try:
        from engines.common.sys_macro import get_schemas as _sysm_schemas
        from engines.common.sys_macro import execute as _sys_exec_m
        _sys_exec_map.update({n: _sys_exec_m for n in
                              ('sys_macro_ctrl', 'sys_macro_add', 'sys_macro_list', 'sys_macro_run')})
    except Exception as _sysm_e:
        _log('[loop] sys_macro load failed: %s' % _sysm_e)
    try:
        from engines.common.sys_factory import get_schemas as _sysf_schemas
        from engines.common.sys_factory import execute as _sys_exec_f
        from engines.common.sys_factory import get_generated_schemas as _sysf_gen
        from engines.common.sys_factory import run_generated as _sys_exec_fg
        _sys_exec_map.update({n: _sys_exec_f for n in
                              ('sys_factory_make', 'sys_factory_list',
                               'sys_factory_toggle', 'sys_factory_delete')})
        # 工厂生成工具（fct_*）schema+执行器动态接入
        try:
            for _gs in _sysf_gen():
                _n = _gs.get('function', {}).get('name')
                if _n and _n not in _sys_exec_map:
                    _sys_exec_map[_n] = _sys_exec_fg
        except Exception as _sw:
            _log("[loop] swallow@L689: %r" % _sw)
            pass
    except Exception as _sysf_e:
        _log('[loop] sys_factory load failed: %s' % _sysf_e)
    try:
        from engines.common.sys_upgrade import get_schemas as _sysup_schemas
        from engines.common.sys_upgrade import execute as _sys_exec_up
        _sys_exec_map.update({n: _sys_exec_up for n in
                              ('sys_upgrade_status', 'sys_upgrade_apply',
                               'sys_upgrade_rollback')})
    except Exception as _sysup_e:
        _log('[loop] sys_upgrade load failed: %s' % _sysup_e)
    try:
        _have_sys = {s.get('function', {}).get('name') for s in (tool_schemas or []) if isinstance(s, dict)}
        _sys_extra = []
        for _mod_get in (_sys_schemas, _sysc_schemas, _sysu_schemas, _sysi_schemas,
                         _sysh_schemas, _sysm_schemas, _sysf_schemas,
                         _sysup_schemas, _sysf_gen):
            try:
                _sys_extra += [s for s in _mod_get()
                               if s.get('function', {}).get('name') not in _have_sys
                               and s.get('function', {}).get('name') not in
                               {x.get('function', {}).get('name') for x in _sys_extra}]
            except NameError:
                pass  # 某模块加载失败只跳过自己，不影响其余 sys_* 注入
            except Exception as _sw:
                _log("[loop] swallow@L714: %r" % _sw)
                pass
        if _sys_extra:
            tool_schemas = list(tool_schemas or []) + _sys_extra
            _sys_names = {s['function']['name'] for s in _sys_extra}
    except Exception as _sys_e:
        _log('[loop] sys_* schema inject failed: %s' % _sys_e)

    # ===== 系统感知/操控执行分发：sys_* 走统一通道（阶段A只读 + 阶段C dangerous）=====
    _mcp_orig_exec = _mcp_exec_wrap
    def _sys_exec_wrap(tool_calls, _ctx):
        _sys_tcs = [tc for tc in tool_calls if _tc_name(tc) in _sys_names]
        _rest = [tc for tc in tool_calls if _tc_name(tc) not in _sys_names]
        _out = list(_mcp_orig_exec(_rest, _ctx) or []) if _rest else []
        if _sys_tcs:
            for tc in _sys_tcs:
                tc_id = tc.get('id') or ''
                _a = tc.get('arguments') or tc.get('function', {}).get('arguments') or {}
                if isinstance(_a, str):
                    try:
                        _a = json.loads(_a)
                    except ValueError:
                        _a = {}
                try:
                    _exec = _sys_exec_map.get(_tc_name(tc))
                    ok, result = _exec(_tc_name(tc), _a, _ctx) if _exec else (False, 'no sys executor')
                except Exception as e:
                    ok, result = False, 'sys_tools error: %s' % e
                _out.append({'tool_call_id': tc_id, 'role': 'tool', 'content': result, '_ok': ok})
        return _out
    # 重绑定调用点：下游 while 循环统一调 _mcp_exec_wrap，此处让其落到最外层包装
    _mcp_exec_wrap = _sys_exec_wrap

    # ===== iApp 工具内核级注入（策划案 P1 可发现性载体，2026-11-11）=====
    # iapp_control 走 /api/iapp/dispatch 统一入口；写操作 confirmed 不取自模型参数：
    # 由 iapp_tools 层转 syscall 人工审批闸（iapp:<app>.<op>，fail-closed），人工放行后才置
    # confirmed=true 重发；dispatch 层协议闸仅作缺 confirmed 返回 need_confirm 引导的兜底。
    _iapp_names = set()
    try:
        from engines.common.iapp_tools import get_schemas as _iapp_schemas
        from engines.common.iapp_tools import execute as _iapp_exec
        _have_iapp = {s.get('function', {}).get('name') for s in (tool_schemas or []) if isinstance(s, dict)}
        _iapp_extra = [s for s in _iapp_schemas() if s.get('function', {}).get('name') not in _have_iapp]
        if _iapp_extra:
            tool_schemas = list(tool_schemas or []) + _iapp_extra
            _iapp_names = {s['function']['name'] for s in _iapp_extra}
    except Exception as _iapp_e:
        _log('[loop] iapp_tools load failed: %s' % _iapp_e)

    _sys_orig_exec = _mcp_exec_wrap
    def _iapp_exec_wrap(tool_calls, _ctx):
        _iapp_tcs = [tc for tc in tool_calls if _tc_name(tc) in _iapp_names]
        _rest = [tc for tc in tool_calls if _tc_name(tc) not in _iapp_names]
        _out = list(_sys_orig_exec(_rest, _ctx) or []) if _rest else []
        if _iapp_tcs:
            for tc in _iapp_tcs:
                tc_id = tc.get('id') or ''
                _a = tc.get('arguments') or tc.get('function', {}).get('arguments') or {}
                if isinstance(_a, str):
                    try:
                        _a = json.loads(_a)
                    except ValueError:
                        _a = {}
                try:
                    ok, result = _iapp_exec(_tc_name(tc), _a, _ctx)
                except Exception as e:
                    ok, result = False, 'iapp_tools error: %s' % e
                _out.append({'tool_call_id': tc_id, 'role': 'tool', 'content': result, '_ok': ok})
        return _out
    # 最外层包装：调用链 bus → iapp → sys → mcp → swarm → 引擎 hooks['exec']
    # （2026-12-05 alpha·扩展生态攻坚：总线工具（内核插件工具+动态注册）接入链头）
    _bus_orig_exec = _iapp_exec_wrap
    def _bus_exec_wrap(tool_calls, _ctx):
        _bus_tcs = [tc for tc in tool_calls if _tc_name(tc) in _bus_names]
        _rest = [tc for tc in tool_calls if _tc_name(tc) not in _bus_names]
        _out = list(_bus_orig_exec(_rest, _ctx) or []) if _rest else []
        for tc in _bus_tcs:
            tc_id = tc.get('id') or ''
            _a = tc.get('arguments') or tc.get('function', {}).get('arguments') or {}
            if isinstance(_a, str):
                try:
                    _a = json.loads(_a)
                except ValueError:
                    _a = {}
            try:
                _fn = _bus_exec.get(_tc_name(tc)) or (_bus_mod.call_tool if _bus_names else None)
                _r = _fn(_a)
                _ok, _c = True, (_r if isinstance(_r, str) else json.dumps(_r, ensure_ascii=False, default=str))[:20000]
            except Exception as e:
                _ok, _c = False, 'bus error: %s' % e
            _out.append({'tool_call_id': tc_id, 'role': 'tool', 'content': _c, '_ok': _ok})
        return _out

    # ===== 技能工具白名单执行闸门（2026-12-05 bravo·B2；同日 alpha 串扰根治·会话态版）=====
    # 语义（对标 Anthropic SKILL.md allowed-tools）：仅当本 run 命中技能且声明了 tools
    # 白名单时，约束【总线工具面】——集外 bus 工具调用 fail-closed 拦截（返回 tool
    # 消息保持协议完整，模型可改道）；系统核心工具（read_file/task_complete 等非
    # bus 工具）一律放行，绝不误伤主循环。
    # 【会话态根治 2026-12-05】白名单由 run_agent_loop 按本 run 会话键（_session_id/
    # _box_id）从 skill_router 会话态存储取出，经 skill_wl 参数冻结传入；数据流跟
    # 会话键走，他会话的 match 与本 run 完全隔离——彻底修复 alpha 探针
    # tmp/alpha-crossfeed-probe.py 复现的全局缓存串扰（旧版无参读全局缓存已废弃）。
    # ZF_SKILL_GATE=0 可整体关闭（默认开，无白名单时零开销直通）。
    _skill_orig_exec = _bus_exec_wrap
    def _skill_gate_wrap(tool_calls, _ctx):
        if os.environ.get('ZF_SKILL_GATE', '1').strip() == '0':
            return _skill_orig_exec(tool_calls, _ctx)
        _wl = skill_wl
        if _wl is None:
            return _skill_orig_exec(tool_calls, _ctx)
        _tcs = list(tool_calls or [])
        _pass, _blocked = [], []
        for _tc in _tcs:
            _n = _tc_name(_tc)
            if _n in _bus_names and _n not in _wl:
                _blocked.append(_tc)
            else:
                _pass.append(_tc)
        if not _blocked:
            return _skill_orig_exec(_tcs, _ctx)
        _log('[loop] skill-whitelist blocked: %s (allowed: %s)'
             % (','.join(_tc_name(_t) for _t in _blocked) or '-', ','.join(sorted(_wl)) or '-'))
        _out_b = [{'tool_call_id': _t.get('id') or '', 'role': 'tool', '_ok': False,
                   'content': ('blocked: 当前命中技能声明了工具白名单，工具 %s 不在其中；'
                               '请改用白名单内工具完成本步。' % _tc_name(_t))}
                  for _t in _blocked]
        return _out_b + list(_skill_orig_exec(_pass, _ctx) or [])
    return _skill_gate_wrap


def _build_hooks(engine_mod):
    """引擎钩子装配（20261202 提为可单测函数）：compact 公共名优先，私有名 _compact_messages 兜底。
    病灶史：codex_style 引擎只导出私有名，此前钩子恒 None → 循环内压缩空转从未生效。"""
    return {
        'compact': (getattr(engine_mod, 'compact_messages', None)
                    or getattr(engine_mod, '_compact_messages', None)),
        'schemas': getattr(engine_mod, 'get_tool_schemas', None),
        'exec': getattr(engine_mod, 'execute_tool_calls', None),
    }


def _build_turn_payload(engine_id, ctx, messages, hooks, tool_schemas):
    """单轮上游 payload 构建（20261123 B4 拆解：自 while 循环体纯搬家，
    test_agent_loop_e2e 双轮覆盖）。返回 (send_messages, payload)。
    【20261202 修复】compact 钩子探测补 _compact_messages 兜底（codex_style 引擎
    只导出私有名 _compact_messages，此前钩子恒 None 空转）；fold_history 传
    write_back=True 就地瘦身循环真源 messages，杜绝每轮重复折叠与重复落盘存档。"""
    # ===== 轮次折叠（v5.4.6）：上下文超 70% 窗口时把早期轮次折叠为摘要，末2轮保护 =====
    # 【20261202 write_back】先在【真源 messages】上折叠并原地回写（[:]):
    # 折叠是"有存档的有损瘦身"，只发生一次；存档拿到的是未压缩全文，search_archive 可完整找回。
    try:
        _fold_history(messages, write_back=True)
    except Exception as _fold_e:
        _log('[loop] fold_history failed: %r' % _fold_e)
    # =====【L1 双循环并轨+L3 token 口径 2026-12-06 bravo】HPCD 事实卡兜底压缩 =====
    # 并轨语义：生产主循环在轮次折叠（70% 窗口硬折叠）之后，若 token 口径预算
    # 仍超线（session_budget 60000 token 真源），追加一次 HPCD 事实卡压缩——
    # 与 loop_s 同一份实现（loop_features.hpcd_compress），特性不再分裂。
    # 开关 ZF_AL_HPCD=0 关闭（缺省开）；_lf 不可用/压缩失败=零行为变化（fail-open）。
    if _lf is not None and os.environ.get('ZF_AL_HPCD', '1').strip() != '0':
        try:
            _bc = _lf.budget_check(messages)
            if _bc.get('need_compact'):
                _sess = str(ctx.get('_session_id') or (ctx.get('payload') or {}).get('session_id') or '')
                _compacted, _ci = _lf.hpcd_compress(messages, session_id=_sess or None)
                if _ci:
                    messages[:] = _compacted
                    _log('[loop] HPCD budget-compact: %s' % {k: _ci.get(k) for k in (
                        'before_msgs', 'after_msgs', 'before_chars', 'after_chars')})
        except Exception as _hpcd_e:
            _log('[loop] hpcd budget-compact failed (degraded): %r' % _hpcd_e)
    # ===== C1 上下文水位线提示（alpha 2026-12-05 上下文攻坚·S1 治理）：模型主动收敛 =====
    # 此前模型全程不知上下文水位，只能等 70% 被动折叠后被动读摘要。
    # 现在每轮请求前按字符水位（与折叠同口径 ZF_CTX_WINDOW_CHARS）注入提示：
    # ≥soft% 提醒精简、≥hard% 促收口登记计划。开关 ZF_CTX_HINT=0 关闭；
    # 阈值 ZF_CTX_HINT_SOFT（默认 55）/ ZF_CTX_HINT_HARD（默认 80）可调。
    _hint = ''
    if os.environ.get('ZF_CTX_HINT', '1').strip() != '0':
        try:
            _win_chars = int(os.environ.get('ZF_CTX_WINDOW_CHARS', '240000'))
            _soft = int(os.environ.get('ZF_CTX_HINT_SOFT', '55'))
            _hard = int(os.environ.get('ZF_CTX_HINT_HARD', '80'))
            # 【L3 预算口径统一 2026-12-06 bravo】token 口径优先（util_ctx_token 分级
            # 加权估算，中文场景比字符口径准确 2~4 倍），对齐 session_budget 60000
            # token 预算线；估算器不可用时回退字符口径（原行为，零变化）。
            _tok = 0
            try:
                if _lf is not None:
                    _tok = int(_lf.tokens_est(messages))
            except Exception:
                _tok = 0
            if _tok > 0:
                _limit_tok = _lf.budget_limit_tokens()
                _pct = _tok * 100 // max(1, _limit_tok)
                _win_note = 'tokens %d/%d' % (_tok, _limit_tok)
            else:
                _ctx_chars = sum(len(str(m.get('content') or '')) + len(str(m.get('tool_calls') or ''))
                                 for m in messages if isinstance(m, dict))
                _pct = _ctx_chars * 100 // max(1, _win_chars)
                _win_note = 'chars %d/%d' % (_ctx_chars, _win_chars)
            if _pct >= _hard:
                _hint = (u'[ctx-budget:%d%%] 上下文水位很高（折叠已无法继续瘦身）。'
                         u'请立即收敛：不再展开新方向，输出阶段性结论，未竟事项用 long_plan 登记后交接收力。' % _pct)
            elif _pct >= _soft:
                _hint = (u'[ctx-budget:%d%%] 上下文水位偏高（到 70%% 将触发历史折叠）。'
                         u'请精简后续工具输出引用，避免重复读取大文件/大段粘贴。' % _pct)
            if _hint:
                _log('[loop] ctx watermark %d%% (soft=%d hard=%d, %s) -> hint injected'
                     % (_pct, _soft, _hard, _win_note))
        except Exception as _hint_e:
            _log('[loop] ctx hint failed (skip): %r' % _hint_e)
    # ===== 上游整形：compact 滑窗只作用于发往上游的副本，不回写真源 =====
    # （幂等轻量，每轮可重复；真源保持折叠后的完整语义，供预算快照/自评收口使用）
    if hooks['compact']:
        send_messages = hooks['compact']([dict(m) for m in messages])
    else:
        send_messages = messages

    payload = dict(ctx.get('payload') or {})
    # C1 收口：水位线 hint 只拼进发往上游的副本（新列表），绝不写回真源 messages
    # ——hint 是逐轮动态计算的瞬时提示，落真源会逐轮累积污染历史。
    if _hint:
        payload['messages'] = list(send_messages) + [{'role': 'user', 'content': _hint}]
    else:
        payload['messages'] = send_messages
    if tool_schemas:
        payload['tools'] = tool_schemas
    # 引擎模型偏好：manifest.preferred_model 优先于上层 payload 里的 model
    _m = _engine_preferred_model(engine_id)
    if _m:
        payload['model'] = _m
    return send_messages, payload


def run_agent_loop(engine_id, engine_mod, messages, ctx, on_event=None):
    """通用 agent 循环。返回 OpenAI 兼容响应 dict。"""
    # 【2026-12-04 delta·收口修复②】run 启动即清同 session/box 的残留停止键（防误停新任务）
    _clear_stale_stops(engine_id, ctx)
    # 每轮工具调用写入 app_logs（便于在日志面板排查引擎工具链问题）
    _log_box_id = ''
    try:
        # 【勿删】此 import 非装饰性：_dbw 在 _loop_db_log 中被实际调用（含 progress 中途文字落库链路的日志），误删会静默破坏落库
        from routes.mixin_base import db_write_log as _dbw
        _log_box_id = str((ctx.get('payload') or {}).get('_box_id') or '')

        def _loop_db_log(level, action, detail):
            try:
                _dbw(level, _log_box_id, action, '[%s] %s' % (engine_id, detail))
            except Exception as _sw:
                _log("[loop] swallow@L823: %r" % _sw)
                pass
    except Exception:
        def _loop_db_log(level, action, detail):
            pass
    _loop_db_log('info', 'engine-loop-start', 'agent循环启动 | messages=%d' % len(messages or []))

    # ===== C6 resume 指针生产化·接力注入（bravo 2026-12-05 组 e0c6）=====
    # 接力请求（首条 user 带【接力任务·勿再派发】）自动注入最近中断快照元信息，
    # 模型可 read_file 快照取 resume_messages 无缝续跑。非接力请求零开销跳过。
    try:
        _resume_inject_if_available(engine_id, messages)
    except Exception as _ri_sw:
        _log('[loop] resume inject guard: %r' % _ri_sw)

    # 【自评+接棒指令注入】主对话走 agent_loop 路径，此前从未注入【自评】【接棒】
    # 输出指令，导致 AI 不知道要输出该格式 → 解析/前端接棒按钮全链路空转。
    # 这里复用 score_parser.inject_instruction（幂等），并跳过蜂群/接力任务（防套娃）。
    try:
        import score_parser as _sp
        _first_user = next((str((m or {}).get('content') or '')
                            for m in (messages or [])
                            if isinstance(m, dict) and m.get('role') == 'user'), '')
        if '【接力任务·勿再派发】' not in _first_user:
            _sp.inject_instruction(messages)
    except Exception as _se:
        _loop_db_log('warn', 'selfeval-inject-failed', repr(_se))

    # 超速模式：剥离外围，只保留主链路
    _turbo = False  # 【永不降级】turbo 已下线，恒走完整链路

    # ===== 全量落库（方案A）：agent 循环每条消息实时写入 agent_turns 表 =====
    _turn_session = '' if _turbo else str(ctx.get('_session_id')
                        or ctx.get('_box_id')
                        or (ctx.get('payload') or {}).get('session_id') or '')
    _turn_turnno = int(time.time())  # 用启动时间戳作为本轮循环的批次号
    _turn_idx = 0
    _ext_used = 0  # 【P0#72 修复 2026-12-04】续命额度：本次任务调用的局部计数，每个新任务天然从 0 起

    def _persist(role, content):
        """把循环内产生的每条消息（assistant 工具调用 / tool 结果）实时落库。"""
        nonlocal _turn_idx
        _turn_idx += 1
        if not _turn_session:
            return
        # 【第12步·matrix 闭环钩子】经 routes/matrix_bridge.py 走门控流
        # （G1→教学→G2回归→自动回滚），异常降级 realtime 兜底。
        # 桥内部自行注入 matrix 路径；此处任何异常静默不影响主流程。
        try:
            _r = str(role or '')
            if _r in ('user', 'assistant'):
                from routes.matrix_bridge import paired_submit as _aps
                _aps(_turn_session, _r, str(content or ''))
        except Exception as _mb_e:  # 【fix2#194 2026-12-04 charlie】吞异常必须留痕，否则多窗矩阵桥断链无从排查
            _log('[WARN] matrix_bridge paired_submit failed (session=%s role=%s): %r' % (_turn_session, _r, _mb_e))
        try:
            from db import write_agent_turn as _wat
            _wat(_turn_session, _turn_turnno, role, str(content or ''), _log_box_id)
        except Exception as _pe:  # 【修复 2026-09-22】关键路径：消息落库失败必须留痕（否则对话历史无声丢失）
            _log('[WARN] persist agent_turn failed (session=%s role=%s): %r'
                 % (_turn_session, role, _pe))

    # 循环开始前，把用户最后的问题也落库（role=user）
    try:
        _last_user = next((m for m in reversed(messages or [])
                           if isinstance(m, dict) and m.get('role') == 'user'), None)
        if _last_user is not None:
            _persist('user', _last_user.get('content') or '')
    except Exception as _ue:  # 【修复 2026-09-22】用户消息提取失败留痕
        _log('[WARN] extract last user message failed: %r' % (_ue,))

    if hasattr(engine_mod, 'validate_messages'):
        messages = engine_mod.validate_messages(messages or [])
    messages = list(messages or [])

    hooks = _build_hooks(engine_mod)
    tool_schemas = hooks['schemas']() if hooks['schemas'] else None

    # ===== 技能会话态匹配（2026-12-05 bravo·跨会话串扰根治）=====
    # 本 run 的会话键：白名单数据流跟会话走（写侧=match 的 session_id/box_id；
    # 此处兜底自匹配一次，防「前端无会话参调 match」路径漏写）
    _sk_sess = str(ctx.get('_session_id') or '') or str((ctx.get('payload') or {}).get('session_id') or '')
    _sk_box = str(ctx.get('_box_id') or '')
    try:
        from extensions.skill_router import get_session_whitelist as _gsw
        from extensions.skill_router import has_session_match as _hsm
        _sk_key = '%s|%s' % (_sk_sess, _sk_box)
        if not _hsm(_sk_sess, _sk_box):
            _sk_last_user = ''
            try:
                _sk_last_user = next((str(m.get('content') or '') for m in reversed(messages or [])
                                      if isinstance(m, dict) and m.get('role') == 'user'), '')
            except Exception:
                pass
            if _sk_last_user:
                from extensions.skills import match as _sk_match
                _sk_match(_sk_last_user, session_id=_sk_sess, box_id=_sk_box)
        _skill_wl = _gsw(_sk_sess, _sk_box)
    except Exception as _sk_e:
        _log('[loop] skill session-match failed (fail-open): %r' % _sk_e)
        _skill_wl = None

    # ===== 工具管线装配（S3 拆分至 _build_tool_pipeline，纯搬家零逻辑改动）=====
    _mcp_exec_wrap = _build_tool_pipeline(messages, hooks, tool_schemas, skill_wl=_skill_wl)

    final_response = None
    # 【2026-12-04 delta·停止循环区】跨轮死循环签名检测（对齐 loop_s A1 经验）：
    # 主环此前只有单轮 probe-spam 熔断，模型跨轮反复"同一工具+同一参数"时只能
    # 烧满 50 轮预算。16 轮同签名先注入提醒促自纠，20 轮强制终止保底。
    _loop_sig_hist = {}
    _loop_sig_warned = False
    # 【2026-12-04 空答案/无效响应重试计数】修复"对话莫名停止无最终答案"：
    # 空回复/无效响应限时自动重试（最多2次），防止修复本身引入死循环
    _empty_retries = 0
    # 【A1】预算硬上限：本轮循环可用 token 预算（0=不启用），_spent 累计
    _budget = _budget_check()
    _spent = 0
    # 【v5.5.5 不中断改造】for→while：MAX_TURNS 到达且任务未完成时可延长轮数继续跑
    turn = 0
    _session_memory_inject(engine_id, messages)            # [C4] 新会话有界注入跨会话记忆
    _auto_resume_inject_if_available(engine_id, messages)  # [C6] 自动续跑检测（ZF_AUTO_RESUME=1 开）
    _ledger_onstart_inject(engine_id, messages)            # [E4] 新会话对账注入：全系统未完任务恢复指针
    while turn < MAX_TURNS:
        turn += 1
        # 【2026-12-04 delta·停止循环区】P0：主环停止通道检查（对齐 loop_s A10）。
        # 用户停止后立即安全退出：不调上游、不执行工具，已完成操作不受影响。
        if _stop_requested(engine_id, ctx):
            _loop_db_log('warn', 'engine-loop-stopped', 'agent循环被用户停止 | engine=%s turn=%d' % (engine_id, turn))
            log.info('[%s] run_agent_loop: stop requested at turn %d, exit safely' % (engine_id, turn))
            try:
                if on_event:
                    on_event({'type': 'loop_stopped', 'turn': turn, 'detail': '用户停止，循环已安全退出'})
            except Exception:
                pass
            _persist('assistant', '[系统] 已按用户要求停止本次任务循环（已执行的工具操作不受影响）。')
            return {'choices': [{'message': {'role': 'assistant', 'content': '[系统] 已按用户要求停止本次任务循环。'}, 'finish_reason': 'stop'}]}
        # 【A1】请求发出前先查预算：超限 → 收口快照 + 强制总结，不再调上游工具
        if _budget > 0 and _spent >= _budget:
            _snap = _budget_snapshot_save(engine_id, messages, _spent, _budget)
            _log('[%s] turn %d: token budget %d exhausted (spent %d), snapshot -> %s'
                 % (engine_id, turn, _budget, _spent, _snap or 'FAILED'))
            try:
                if on_event:
                    on_event({'type': 'budget_exhausted', 'turn': turn,
                              'spent': _spent, 'budget': _budget, 'snapshot': _snap})
            except Exception as _sw:
                _log("[loop] swallow@L906: %r" % _sw)
                pass
            messages.append({'role': 'user', 'content':
                '[agent_loop] TOKEN_BUDGET (%d) reached (spent %d). Tool calls are now disabled. '
                'Summarize what was done and answer directly.%s'
                % (_budget, _spent, (' 快照已落盘: %s' % _snap) if _snap else '')})
            payload = dict(ctx.get('payload') or {})
            payload['messages'] = messages
            payload.pop('tools', None)
            final_response = _call_upstream(ctx, payload)
            return final_response
        # 【断点策略已改】save 移到本轮工具执行+结果回填之后（见下方 save_ckpt_after_tools）：
        # 断点状态恒为"本轮工具已执行完"，重启续跑只重发上游请求，不会重复执行工具副作用。
        # ===== B4 拆解：compact 钩子/轮次折叠/tools+model 装配（纯搬家至 _build_turn_payload）=====
        send_messages, payload = _build_turn_payload(engine_id, ctx, messages, hooks, tool_schemas)

        if on_event:
            try:
                on_event({'type': 'loop_turn', 'turn': turn})
            except Exception as _sw:
                _log("[loop] swallow@L925: %r" % _sw)
                pass
        _log('[%s] turn %d: %d messages -> upstream' % (engine_id, turn, len(send_messages)))

        resp = _call_upstream(ctx, payload)
        # 【A1】累计本轮 usage
        _spent += _budget_usage(resp)
        # 【20261202】逐轮 token 观测（环形缓冲+JSONL+on_event('loop_usage')）
        _loop_metrics_record(engine_id, turn, resp, _spent, len(messages), on_event)
        message = _extract_message(resp)
        if message is None:
            # 【修复 2026-12-04 无效响应静默停止】此前原样 return resp → 上层取不到 content →
            # 前端收到空白，用户看到"对话莫名停止"。现改为：留痕+限时重试+超限占位错误文本。
            _err_txt = ''
            try:
                _e = (resp or {}).get('error') if isinstance(resp, dict) else None
                _err_txt = str((_e or {}).get('message') or _e or str(resp)[:300])
            except Exception:
                _err_txt = str(resp)[:300]
            _log('[%s] turn %d: invalid upstream response (%s)' % (engine_id, turn, _err_txt[:120]))
            try:
                if on_event:
                    on_event({'type': 'loop_invalid_response', 'turn': turn, 'error': _err_txt[:200]})
            except Exception as _sw:
                _log("[loop] swallow@L1017: %r" % _sw)
                pass
            if _empty_retries < 2 and turn < MAX_TURNS:
                _empty_retries += 1
                messages.append({'role': 'user', 'content':
                    '[系统提示] 上游模型返回了无效响应（%s）。请从中断处继续任务；'
                    '若确实无法继续，请用文字说明原因。' % _err_txt[:200]})
                _persist('user', messages[-1]['content'])
                continue
            _ph = ('[系统] 上游模型响应无效，已自动重试 %d 次仍失败：%s。'
                   '请重发消息重试；若反复出现请检查模型线路与密钥。'
                   % (_empty_retries + 1, _err_txt[:200]))
            resp = {'choices': [{'message': {'role': 'assistant', 'content': _ph}, 'finish_reason': 'stop'}],
                    'agent_loop_upstream_error': _err_txt[:500]}
            _persist('assistant', _ph)
            return resp

        tool_calls = _extract_tool_calls(message)

        # ===== 批量工具调用防护（v5.4.7）=====
        # 案例：glm-5.3-flash 曾在单条响应里输出 632 个 run_code（echo p1..p632 探测刷屏），
        # 循环照单全收导致刷屏失控。加两道闸：
        #  ① 单轮 tool_calls 数量上限（默认 16，超出截断并提示）
        #  ② 探测式刷屏熔断：先对【原始完整批次】做去重判定（先检测后截断），
        #     同名工具+参数去数字后高度雷同（如 echo p1..p632）→ 单轮判定即整批作废熔断
        _deferred_clamp_note = None
        if tool_calls:
            # 探测式刷屏检测：必须在截断【之前】用原始完整批次判定（v5.4.7b），
            # 否则截断后的前 16 个签名互不相同，uniq_ratio=1.0 永远不触发熔断。
            # 签名规则：同名工具 + 参数去掉数字后的"形状"，echo p1/p2/p3... 归为同类。
            import re as _re
            def _probe_sig(tc):
                _args = tc.get('arguments') or ''
                _shape = _re.sub(r'\d+', '#', _args)[:40]
                return (tc.get('name') or '', _shape)
            _total_calls = len(tool_calls)
            _sigs = [_probe_sig(tc) for tc in tool_calls]
            _uniq_ratio = (len(set(_sigs)) / float(len(_sigs))) if _sigs else 1.0
            _short_probe = all(len(tc.get('arguments') or '') <= 24 for tc in tool_calls)
            # 探测刷屏：数量多(>=8)、参数全部超短、去掉数字后高度雷同 → 整批作废熔断
            if _total_calls >= 8 and _short_probe and _uniq_ratio < 0.5:
                _log('[%s] turn %d: probe-spam detected (%d similar short tool_calls), circuit-break'
                     % (engine_id, turn, _total_calls))
                try:
                    on_event({'type': 'loop_probe_spam', 'turn': turn, 'count': _total_calls})
                except Exception as _sw:
                    _log("[loop] swallow@L966: %r" % _sw)
                    pass
                messages.append({'role': 'user', 'content':
                    ('[系统提示] 检测到你一次性发起了 %d 个高度相似的工具调用（疑似循环探测）。'
                     '这类调用已全部作废、不会执行。请停止重复调用工具，'
                     '改用一条能获取所需信息的完整命令（或直接读取文件/目录），'
                     '然后基于结果给出最终回答。') % _total_calls})
                _persist('user', messages[-1]['content'])
                continue
            # 数量截断：超限部分丢弃执行，assistant 消息只保留前 N 个 tool_call，
            # 并注入提示告知模型有调用被丢弃（避免模型基于缺失结果继续推理）
            _MAX_BATCH = 16
            if _total_calls > _MAX_BATCH:
                _dropped = _total_calls - _MAX_BATCH
                _log('[%s] turn %d: %d tool_calls exceed batch limit %d, keep first %d, drop %d'
                     % (engine_id, turn, _total_calls, _MAX_BATCH, _MAX_BATCH, _dropped))
                tool_calls = tool_calls[:_MAX_BATCH]
                try:
                    on_event({'type': 'loop_batch_clamped', 'turn': turn,
                              'total': _total_calls, 'kept': _MAX_BATCH, 'dropped': _dropped})
                except Exception as _sw:
                    _log("[loop] swallow@L986: %r" % _sw)
                    pass
                messages.append({'role': 'user', 'content':
                    ('[系统提示] 你本轮发起了 %d 个工具调用，超出单轮上限 %d 个。'
                     '其中后 %d 个已被丢弃、不会执行（工具结果也不会返回）。'
                     '请只针对已执行的前 %d 个调用的结果继续推理；'
                     '若还有其他操作必须做，请在后续轮次逐批发起，不要一次打包过多调用。')
                    % (_total_calls, _MAX_BATCH, _dropped, _MAX_BATCH)})
                # 【fix2#193 2026-12-04 charlie】顺序反转：先 pop 暂存，persist 延迟到
                # assistant 落库之后（与注入点同层）。原"先 persist 后 pop"使 agent_turns
                # 表序变成 user(溢出提示)→assistant(tool_calls)，与真实报文序（assistant→user）
                # 相反，审计/重放时序失真。
                _deferred_clamp_note = messages.pop()

        # ===== 截断保护：finish_reason=length 时本批 tool_call 可能是半截 JSON =====
        # 不执行、不回填（半截 arguments 执行会出错，回填会让下一轮请求被上游 400 拒绝）。
        # 改为作废本批工具调用，注入继续提示让模型从中断处续写。
        _finish_reason = ((resp.get('choices') or [{}])[0] or {}).get('finish_reason')
        if tool_calls and _finish_reason == 'length':
            _log('[%s] turn %d: response truncated (finish_reason=length) with %d tool_calls, discard and continue'
                 % (engine_id, turn, len(tool_calls)))
            try:
                on_event({'type': 'loop_truncated', 'turn': turn,
                          'detail': '输出被截断，含未完成工具调用，已作废并请求续写'})
            except Exception as _sw:
                _log("[loop] swallow@L1010: %r" % _sw)
                pass
            messages.append({
                'role': 'user',
                'content': ('[系统提示] 你的上一条回复因达到最大输出长度被截断，其中包含未完成的工具调用，已全部作废（不会执行）。'
                            '请从中断处继续：重新发起完整、合法的工具调用；若已无必要调用工具，则直接给出最终回答。'),
            })
            _persist('user', messages[-1]['content'])
            continue

        # 【2026-12-04 delta·停止循环区】task_complete 终止型拦截（对齐 loop_s A9 / L138 _STOP_TOOLS 契约）：
        # 主环此前对 task_complete 无任何特判——按普通工具执行完继续下一轮，终止完全依赖
        # 模型自觉不再发起调用（弱模型/提示注入异常时空转烧预算）。此处对齐精简环语义：
        # 批内含终止型工具时，本批工具仍照常执行（保留引擎侧统计/审计等既有副作用），
        # 执行完立即终止循环，最终答复 = task_complete.message（缺省回退模型本轮正文）。
        _terminal_hit = False
        _terminal_msg = ''
        for _tc in (tool_calls or []):
            if not isinstance(_tc, dict):
                continue
            _tfn = _tc.get('function') or {}
            _tnm = _tc.get('name') or _tfn.get('name') or ''
            if _tnm not in _TERMINAL_TOOLS:
                continue
            _terminal_hit = True
            try:
                _ta = _tc.get('arguments', _tfn.get('arguments'))
                if isinstance(_ta, str):
                    _ta = json.loads(_ta or '{}')
                if isinstance(_ta, dict):
                    _terminal_msg = str(_ta.get('message') or '')
            except Exception:
                _terminal_msg = ''
            break

        # 【2026-12-04 delta·停止循环区】跨轮死循环签名检测（对齐 loop_s A1 经验）：
        # 主环此前只有单轮 probe-spam 熔断；模型跨轮"同一工具+同一参数"空转时只能烧满
        # 预算。连续 16 轮同签名注入提醒促自纠，连续 20 轮强制终止保底。
        # 【L14 阈值可配统一 2026-12-06 bravo】原硬编码 16/20 与 loop_s 8/16 不一致；
        # 现在 ZF_LOOP_WARN/ZF_LOOP_FATAL（或档位 ZF_LOOP_PROFILE）显式设置时两循环
        # 读同一套阈值；未设置时保持本循环历史 16/20 → 零行为变化。
        _a1_warn, _a1_fatal = (_lf.a1_thresholds('agent_loop') if _lf is not None
                               else (int(os.environ.get('ZF_LOOP_WARN', '') or 16),
                                     int(os.environ.get('ZF_LOOP_FATAL', '') or 20)))
        _sig_parts = []
        for _tc in (tool_calls or []):
            if isinstance(_tc, dict):
                _tfn = _tc.get('function') or {}
                _sig_parts.append('%s:%s' % (
                    _tc.get('name') or _tfn.get('name') or '',
                    str(_tc.get('arguments', _tfn.get('arguments') or ''))[:200]))
        _sig = hash('|'.join(_sig_parts)) if _sig_parts else None
        if _sig is not None:
            if _loop_sig_hist.get('sig') == _sig:
                _loop_sig_hist['n'] += 1
            else:
                _loop_sig_hist = {'sig': _sig, 'n': 1}
            if _loop_sig_hist['n'] >= _a1_fatal:
                _loop_db_log('warn', 'engine-loop-stuck', '同签名死循环强制终止 | engine=%s turn=%d streak=%d' % (engine_id, turn, _loop_sig_hist['n']))
                _msg = ('[系统] 连续 %d 轮发起完全相同的工具调用（无实质进展），为保护预算已强制终止本次循环。'
                        '已执行的操作均已落库；请调整任务描述或分步重试。' % _loop_sig_hist['n'])
                _persist('assistant', _msg)
                return {'choices': [{'message': {'role': 'assistant', 'content': _msg}, 'finish_reason': 'stop'}]}
            if _loop_sig_hist['n'] >= _a1_warn and not _loop_sig_warned:
                _loop_sig_warned = True
                _warn = ('[系统提示] 你已连续 %d 轮发起与本轮完全相同的工具调用，未产生实质进展。'
                         '请立即改变方法：换一条实现路径、缩小问题范围，或直接给出最终回答；禁止盲目重复。'
                         % _loop_sig_hist['n'])
                messages.append({'role': 'user', 'content': _warn})
                _persist('user', _warn)

        if not tool_calls:
            # 最终回答，循环结束
            _content = str(message.get('content') or '')
            # 【修复 2026-12-04 空答案静默停止】thinking 模型只输出 reasoning / 上游异常时
            # content 可能为空，此前直接 return resp → 前端收到空白 → "对话莫名停止"。
            if not _content.strip():
                _rc = str(message.get('reasoning_content') or message.get('reasoning') or '')
                if _rc.strip():
                    # 思考内容兜底：模型只输出了 reasoning 没写正文，把 reasoning 当正文还给用户
                    _log('[%s] turn %d: empty content but reasoning %d chars, use as answer'
                         % (engine_id, turn, len(_rc)))
                    resp = {'choices': [{'message': {'role': 'assistant', 'content': _rc},
                                         'finish_reason': 'stop'}]}
                    _persist('assistant', _rc)
                    return resp
                if _empty_retries < 2 and turn < MAX_TURNS:
                    _empty_retries += 1
                    _log('[%s] turn %d: empty answer (retry %d/2)' % (engine_id, turn, _empty_retries))
                    try:
                        if on_event:
                            on_event({'type': 'loop_empty_answer', 'turn': turn, 'retry': _empty_retries})
                    except Exception as _sw:
                        _log("[loop] swallow@L1107: %r" % _sw)
                        pass
                    messages.append({'role': 'user', 'content':
                        '[系统提示] 你上一条回复没有任何正文内容（content 为空）。'
                        '请直接用文字输出最终回答或继续调用工具；不要只输出思考内容或空白。'})
                    _persist('user', messages[-1]['content'])
                    continue
                # 重试超限：生成可见的占位答案，绝不静默返回空白
                _fr = ((resp.get('choices') or [{}])[0] or {}).get('finish_reason') or 'none'
                _ph = ('[系统] 模型连续返回空回复（已自动重试 %d 次，engine=%s, turn=%d, finish_reason=%s）。'
                       '可能为思考模型未输出正文或上游服务异常，请重发消息重试；'
                       '若反复出现请检查模型线路。' % (_empty_retries, engine_id, turn, _fr))
                _log('[%s] turn %d: empty answer after %d retries, placeholder returned'
                     % (engine_id, turn, _empty_retries))
                resp = {'choices': [{'message': {'role': 'assistant', 'content': _ph},
                                     'finish_reason': 'stop'}]}
                _persist('assistant', _ph)
                return resp
            _log('[%s] turn %d: final answer (%d chars)' % (engine_id, turn, len(_content)))
            _persist('assistant', _content)
            return resp

        # ===== S3拆分：工具执行+审计+警报注入+蜂群来信（纯搬家至 _tools_phase，零逻辑改动）=====
        _abort = _tools_phase(engine_id, ctx, resp, message, tool_calls, hooks, turn, _log,
                              _mcp_exec_wrap, on_event, _turbo, _loop_db_log,
                              _turn_session, _persist, messages, _deferred_clamp_note)
        # 【2026-12-04 delta·停止循环区】task_complete 事后终局：本批工具（含 task_complete
        # 自身的引擎侧执行副作用）已全部完成，此处立即终止循环不再进入下一轮。
        # 监管者 abort 优先（保护机制让终局退出）。
        if _abort:
            return resp
        if _terminal_hit:
            _log('[%s] turn %d: task_complete intercepted -> graceful exit after tools' % (engine_id, turn))
            _loop_db_log('info', 'engine-loop-done', 'task_complete 终止 | engine=%s turn=%d' % (engine_id, turn))
            _persist('assistant', _terminal_msg)
            _session_memory_save(engine_id, _terminal_msg)  # [C4] 跨会话记忆沉淀（旁挂不阻断）
            return {'choices': [{'message': {'role': 'assistant',
                                             'content': _terminal_msg or (str(message.get('content') or '') or '[任务完成]')},
                                 'finish_reason': 'stop'}]}

        # ===== L4 周期 checkpoint（alpha 2026-12-06·组 g02）=====
        # 此处本轮工具已执行完（_tools_phase 返回、未 abort、非终局退出），messages 处于
        # 一致态——与既有断点契约同位（续跑只重发上游请求，不重复工具副作用）。旁挂零阻断。
        try:
            _periodic_checkpoint(engine_id, messages, _spent, _budget, turn)
        except Exception:
            pass
        # ===== v5.5.5 到达上限不直接强制收口：模型自评（完成/继续），可延长（拆分至 _max_turns_verdict）=====
        if turn == MAX_TURNS:
            _verdict_resp = _max_turns_verdict(engine_id, ctx, messages)
            _verdict = ''
            try:
                _verdict = str((((_verdict_resp or {}).get('choices') or [{}])[0].get('message') or {}).get('content') or '')
            except Exception as _sw:
                _log("[loop] swallow@L1040: %r" % _sw)
                pass
            # 【2026-12-04 delta·停止循环区】改用否定词感知解析（_parse_verdict_continue）：
            # 旧判定 `'继续' in v and '完成' not in v[:20]` 会把"尚未完成，还需继续"
            # 误判为完成强制收口，把"已完成，无需继续"误判为续命。
            if _parse_verdict_continue(_verdict):
                # 【P0#72 修复 2026-12-04】续命额度为本次任务调用的局部计数：
                # 每个新任务从 0 起（旧实现按会话累计不清零，同会话第二任务被秒收口）
                _max_ext = _max_extensions()
                if _ext_used < _max_ext:
                    _ext_used += 1
                    _log('[%s] turn %d: task incomplete, extended (+%d/%d extensions)'
                         % (engine_id, turn, _ext_used, _max_ext))
                    # ===== C5 续命 checkpoint（alpha 2026-12-05 上下文攻坚·S5 治理）=====
                    # 痛点：最长 50×6=300 轮的延长马拉松没有任何落盘锚点，中途崩溃=全部重来。
                    # 方案：每次续命即落一份续跑快照（复用 A1 预算快照格式，可直接作 messages 续跑），
                    # 崩溃后按快照文件接力，不用从头开始。开关 ZF_EXT_CHECKPOINT=0 关闭。
                    if os.environ.get('ZF_EXT_CHECKPOINT', '1').strip() != '0':
                        try:
                            _ck = _budget_snapshot_save(engine_id, messages, _spent, _budget, kind='extension')
                            _loop_db_log('info', 'loop-extension-checkpoint',
                                         '续命 #%d 快照 -> %s | engine=%s ext=%d/%d'
                                         % (_ext_used, _ck or 'FAILED', engine_id, _ext_used, _max_ext))
                        except Exception as _ck_e:
                            _log('[loop] extension checkpoint failed: %r' % _ck_e)
                    turn = 0  # 重置轮次计数，进入新一轮 MAX_TURNS 预算
                    continue
            _log('[%s] max turns reached, forced summary' % engine_id)
            return _verdict_resp

    # 理论上不会到这里；万一到了也不能静默返回空白（2026-12-04 空答案修复）
    return final_response or {'choices': [{'message': {'role': 'assistant', 'content': '[系统] agent_loop 异常退出且无最终答案，请重发消息重试。'}, 'finish_reason': 'stop'}]}


def _max_turns_verdict(engine_id, ctx, messages):
    """【S3拆分·纯搬家】到达 MAX_TURNS 时的自评收口：让模型自评任务是否完成。

    - 模型确认完成 → 正常总结收口（返回带总结的响应，内含完成提示）
    - 模型回答继续 → 调用方追加轮次预算继续跑（最多 MAX_EXTENSIONS 次，防真失控）
    【2026-12-04 P0#72】续命额度计数已移入 run_agent_loop 局部变量 _ext_used
    （原模块级 _LOOP_EXTENSIONS 新任务不清零 → 同会话后续任务被秒收口，已根治）。
    返回自评/总结响应 dict。
    """
    messages.append({'role': 'user', 'content':
        '[agent_loop] 已运行 %d 轮。请自评当前任务状态，只回答一个词：'
        '完成（任务已达成，给出最终总结）或 继续（任务未完成，说明还差什么，然后继续调用工具执行）。'
        % MAX_TURNS})
    payload = dict(ctx.get('payload') or {})
    payload['messages'] = messages
    payload.pop('tools', None)
    try:
        _verdict_resp = _call_upstream(ctx, payload)
    except Exception as _vu:
        # 【2026-12-04 delta·停止循环区】自评上游调用失败不得炸穿整个 run：
        # 此前收口瞬间网络抖动会把异常抛回 mixin_proxy → 回退透传（把原始 messages
        # 一次性发给上游），50 轮成果全部作废。此处降级为占位收口，保住已落库成果。
        log.warning('[%s] max_turns verdict upstream failed, degrade to placeholder: %r' % (engine_id, _vu))
        _fb = ('[系统] 任务已达 %d 轮上限，收口自评调用失败（网络/上游异常）。'
               '已执行的操作均已落库；请重发消息继续，或新开会话接力。' % MAX_TURNS)
        return {'choices': [{'message': {'role': 'assistant', 'content': _fb}, 'finish_reason': 'stop'}]}
    if not _verdict_resp:
        _fb = ('[系统] 任务已达 %d 轮上限，收口自评未返回有效内容。'
               '已执行的操作均已落库；请重发消息继续，或新开会话接力。' % MAX_TURNS)
        return {'choices': [{'message': {'role': 'assistant', 'content': _fb}, 'finish_reason': 'stop'}]}
    return _verdict_resp


def _tools_phase(engine_id, ctx, resp, message, tool_calls, hooks, turn, _log,
                  _mcp_exec_wrap, on_event, _turbo, _loop_db_log,
                  _turn_session, _persist, messages, _deferred_clamp_note):
    """【S3拆分·纯搬家】单轮工具阶段：进度落库/assistant入历史/引擎执行/审计/
    打回回填/监督师/蜂群来信。返回 True 表示引擎无执行器需中止（调用方 return resp）。"""
    # ===== 中途进度文字落库（手机峰控同步）=====
    # 有工具调用的轮次里，AI 附带的说明文字（content）就是电脑端 SSE 实时显示的
    # 「中途进度段落」。写入 chat_history（role='progress'），供手机端 chat_pull 增量拉取；
    # 落库失败静默忽略，不影响主流程。
    _mid_text = str(message.get('content') or '').strip()
    if _mid_text:
        try:
            import sqlite3 as _sq
            from config import DB_PATH as _dbp
            _conn2 = _sq.connect(_dbp, timeout=5)
            _conn2.execute(
                'INSERT INTO chat_history (session_id, role, content, created_at) VALUES (?,?,?,?)',
                (_turn_session, 'progress', _mid_text[:500], int(time.time() * 1000)))
            _conn2.commit()
            _conn2.close()
        except Exception as _sw:
            _log("[loop] swallow@L1097: %r" % _sw)
            pass

    # 有工具调用：先把 assistant 消息（含 tool_calls）入历史
    # 【修复 400】必须用 OpenAI 标准格式（type:'function' + function:{name,arguments}），
    # 之前直接放简化后的 tool_calls 列表，第二轮请求被上游 400 拒绝，
    # 导致 mixin_proxy 回退透传、前端执行 codex_* 工具报"未知工具"。
    messages.append({
        'role': 'assistant',
        'content': message.get('content') or '',
        'tool_calls': [
            {
                'id': tc.get('id') or '',
                'type': 'function',
                'function': {'name': tc.get('name') or '', 'arguments': tc.get('arguments') or '{}'},
            }
            for tc in tool_calls if isinstance(tc, dict)
        ],
    })
    _persist('assistant', json.dumps(messages[-1], ensure_ascii=False))

    # 截断分支的 user 提示延迟到此处注入（在 assistant 之后、tool 结果之前）
    if _deferred_clamp_note is not None:
        messages.append(_deferred_clamp_note)
        _persist('user', _deferred_clamp_note.get('content'))  # 【fix2#193】持久化与注入同层，表序=报文序
        _deferred_clamp_note = None

    # 交给引擎自己的执行器（审批/单步纪律由引擎决定）
    if not hooks['exec']:
        # 引擎没有执行器却返回了工具调用：直接终止，避免死循环
        _log('[%s] engine has no execute_tool_calls, abort' % engine_id)
        return True
    results = _mcp_exec_wrap(tool_calls, ctx) or []
    # ===== 监督师 post-hook：开关开启时静态规则检查；警报延迟到 tool 结果注入完之后再追加 =====
    # （OpenAI 协议要求 assistant(tool_calls) 后必须紧跟全部 tool 消息，中间不能夹 user 消息）
    _sv_alerts = []
    try:
        import supervisor as _sv
        # 轨迹记录（每轮，摘要级）：模型说的话摘要 + 调用的工具名，不含工具结果
        try:
            _sv_say = str(message.get('content') or '').strip()[:120]
            if _sv_say:
                _sv.record_trajectory(turn, '说: %s' % _sv_say)
            for _tc in tool_calls:
                _sv_name = str((_tc.get('function') or {}).get('name') or _tc.get('name') or '?')
                _sv.record_trajectory(turn, '调用工具: %s' % _sv_name)
        except Exception as _sw:
            _log("[loop] swallow@L1142: %r" % _sw)
            pass
        _sv_alerts = _sv.inspect(tool_calls, turn, engine_id, on_event, results=results) or []
    except Exception as _sv_e:
        try:
            log.info('[loop] supervisor hook failed (ignored): %s' % _sv_e)
        except Exception as _sw:
            _log("[loop] swallow@L1148: %r" % _sw)
            pass
    # 每轮工具调用写入 app_logs：工具名+参数摘要+结果摘要，便于排查
    # turbo 下跳过详细日志，但保留一行轮次痕迹（否则 turbo 慢时无法定位轮数失控）
    if _turbo:
        try:
            _loop_db_log('info', 'engine-tool-call',
                         'turbo turn %d tools=%s' % (turn, ','.join(
                             str(((tc.get('function') or {}).get('name')) or tc.get('name') or '?')
                             for tc in tool_calls)))
        except Exception as _sw:
            _log("[loop] swallow@L1158: %r" % _sw)
            pass
    if not _turbo:
        for _tc, _r in zip(tool_calls, results):
            try:
                _ok = bool(_r.get('_ok', True)) if isinstance(_r, dict) else True
                _loop_db_log('info' if _ok else 'error', 'engine-tool-call',
                             'turn %d 工具 %s(%s) -> %s | 结果: %s' % (
                                 turn, _tc.get('name', '?'), str(_tc.get('arguments', ''))[:150],
                                 'OK' if _ok else 'ERR',
                                 str((_r or {}).get('content', ''))[:200] if isinstance(_r, dict) else '?'))
            except Exception as _sw:
                _log("[loop] swallow@L1169: %r" % _sw)
                pass
            # 【审计钩子 2026-11-11】引擎链路工具级留痕（策划案 v2.1 P1，失败静默）
            try:
                from tool_audit_hook import audit_tool_call
                _tc_name = str(_tc.get('name', '?')) if isinstance(_tc, dict) else '?'
                _tc_args = str(_tc.get('arguments', ''))[:300] if isinstance(_tc, dict) else ''
                audit_tool_call(source='engine', tool_name=_tc_name,
                                args_summary=_tc_args, result_ok=_ok,
                                result_summary=str((_r or {}).get('content', ''))[:200] if isinstance(_r, dict) else '',
                                box_id=str(ctx.get('_box_id', '') or ''), turn=turn)
            except Exception as _sw:
                _log("[loop] swallow@L1180: %r" % _sw)
                pass
    else:
        # turbo 下也留一行审计（只记工具名，与策划案"turbo 降级对齐"一致）
        try:
            from tool_audit_hook import audit_tool_call
            for _tc in tool_calls:
                audit_tool_call(source='engine', tool_name=str(
                    ((_tc or {}).get('function') or {}).get('name') or (_tc or {}).get('name') or '?'
                ) if isinstance(_tc, dict) else '?', args_summary='<turbo>', result_ok=True, turn=turn)
        except Exception as _sw:
            _log("[loop] swallow@L1190: %r" % _sw)
            pass
    # 工具执行期间引擎累积的事件（audit/proposal 等）实时转发给前端
    _pending_events = ctx.pop('_tool_events', None) or []
    for ev in _pending_events:
        if on_event:
            try:
                on_event({'type': 'tool_event', 'turn': turn, 'kind': ev.get('kind'), 'data': ev.get('data')})
            except Exception as _sw:
                _log("[loop] swallow@L1198: %r" % _sw)
                pass
    # 工具名透传给打回器（存档文件名可读）；超大/失败结果打回：落盘存档+回填短通知
    for _tc, _r in zip(tool_calls, results):
        if isinstance(_r, dict) and isinstance(_tc, dict):
            _r.setdefault('tool_name', (_tc.get('function') or {}).get('name') or _tc.get('name') or '')
    # ===== D4 文件访问追踪（charlie 2026-12-06 上下文攻坚·S2 伴生，Anthropic compaction 对标）=====
    # 每轮工具结果回收时记录文件访问（read/write/search 类工具），供折叠摘要注入「最近访问文件」。
    # 任何异常静默吞掉（追踪层绝不影响主环）；开关 ZF_FILE_TRACKER=0 关闭。
    try:
        if os.environ.get('ZF_FILE_TRACKER', '1').strip() != '0':
            from tools.coding.backend import file_tracker as _ft
            for _tc, _r in zip(tool_calls, results):
                if isinstance(_tc, dict):
                    _fn = _tc.get('function')
                    _fn = _fn if isinstance(_fn, dict) else {}
                    _ftn = str(_fn.get('name') or _tc.get('name') or '')
                    if _ftn:
                        # arguments 兼容两种形态：OpenAI 嵌套（function.arguments JSON str）
                        # 与扁平 dict（tc.arguments 直接 dict，_extract_tool_calls 兼容态）
                        _fta = _fn.get('arguments')
                        if _fta is None:
                            _fta = _tc.get('arguments')
                        if isinstance(_fta, str):
                            try:
                                _fta = json.loads(_fta)
                            except Exception:
                                _fta = {}
                        _ft.record(_ftn, _fta if isinstance(_fta, dict) else {}, bool((_r or {}).get('_ok', True)) if isinstance(_r, dict) else True)
    except Exception as _ft_e:
        _log('[loop] file_tracker skipped: %r' % _ft_e)
    results = _reject_tool_results(results, None)  # turbo 已下线，恒走标准打回配置
    for r in results:
        if isinstance(r, dict) and r.get('role') == 'tool':
            entry = {'role': 'tool', 'tool_call_id': r.get('tool_call_id') or r.get('id') or '',
                     'content': str(r.get('content') or '')}
            messages.append(entry)
            _persist('tool', json.dumps(entry, ensure_ascii=False))
            if on_event:
                try:
                    on_event({'type': 'tool_result', 'turn': turn,
                              'tool_call_id': entry['tool_call_id'],
                              'tool_name': r.get('tool_name', ''),
                              'ok': bool(r.get('_ok', True)),
                              'preview': entry['content'][:200]})
                except Exception as _sw:
                    _log("[loop] swallow@L1218: %r" % _sw)
                    pass

    # ===== 监督师 LLM 巡检：每 10 轮把轻量轨迹交给 LLM 判定（同步、失败静默），警报同样延迟注入 =====
    try:
        import supervisor as _sv2
        _sv_task = str(ctx.get('_original_task') or '')
        if not _sv_task:
            # 退化：取 messages 里第一条 user 消息当任务目标
            for _m in messages:
                if isinstance(_m, dict) and _m.get('role') == 'user' and str(_m.get('content') or '').strip():
                    _sv_task = str(_m.get('content'))[:500]
                    break
        for _ltxt in _sv2.llm_watch(_sv_task, turn, engine_id, on_event):
            _sv_alerts.append(_ltxt)
    except Exception as _sv2_e:
        try:
            log.info('[loop] supervisor llm_watch failed (ignored): %s' % _sv2_e)
        except Exception as _sw:
            _log("[loop] swallow@L1236: %r" % _sw)
            pass

    # ===== 监督师警报注入：在全部 tool 消息追加完之后，避免违反消息顺序协议 =====
    for _alert_txt in _sv_alerts:
        try:
            messages.append({'role': 'user', 'content': _alert_txt})
            _persist('user', _alert_txt)
        except Exception as _sw:
            _log("[loop] swallow@L1244: %r" % _sw)
            pass

    # ===== 蜂群来信注入：不阻塞主脑，每轮检查小弟是否完成，完成后作为消息"送达" =====
    try:
        import dispatch_swarm as _dsw
        _mails = _dsw.poll_notifications()
        for _m in _mails:
            _txt = ('[蜂群来信] 批次 %s 已全部完成（成功 %d/%d，失败 %d）。'
                    '完整产出已落盘: %s 。请尽快调用 swarm_collect("%s", wait_sec=0) '
                    '读取小弟产出并纳入你的工作。' % (
                        _m['batch_id'], _m['done'] - _m['failed'], _m['total'],
                        _m['failed'], _m.get('saved_to') or '(落盘失败)', _m['batch_id']))
            if _m.get('failed_ids'):
                _txt += ' 失败小弟: %s（可用 swarm_status 查看失败原因）。' % ','.join(_m['failed_ids'])
            messages.append({'role': 'user', 'content': _txt})
            if on_event:
                try:
                    on_event({'type': 'tool_event', 'turn': turn, 'kind': 'swarm_mail',
                              'data': {'batch_id': _m['batch_id'], 'done': _m['done'], 'total': _m['total']}})
                except Exception as _sw:
                    _log("[loop] swallow@L1264: %r" % _sw)
                    pass
    except Exception as _swm_e:
        _log('[loop] swarm mail poll failed: %s' % _swm_e)


    return False  # 正常继续循环

