# -*- coding: utf-8 -*-
"""
session_compact.py - 压缩摘要持久化层（会话持久化攻坚 2026-12-06 bravo，组 collab_1796518691595_5b54）
ZF_SESS_COMPACT 开关（默认开，置 0/false/off 关闭回退现状）。

对标世界顶级：
- Codex rollout：compaction 作为一等事件持久化进 rollout 文件，resume 时回放并注入摘要；
- Claude Code auto-compact：压缩后摘要成为新上下文种子（summary + 近期消息），压缩链可追溯；
- LangGraph summarization node：摘要状态与消息流分离持久化；
- Letta/MemGPT：对话历史外置归档 + 检索回灌。

与现状的关系（为什么要本模块）：
- loop_s._hpcd_compress（charlie 2026-12-05）目前是纯内存态压缩：折叠事实卡只存在于当轮
  msgs——压缩史不落库，重启/跨会话恢复后「这个会话被压缩过什么、折掉了什么」全丢；
- 本模块把每次 HPCD 压缩的摘要落双层（与任务要求的 SQLite/JSONL 双层持久化同构）：
  1) SQLite 层：sessions.meta.compacts（保最近 _KEEP 条，含摘要头+元数据）——resume picker 快查；
  2) JSONL 层：server/logs/session_compact.jsonl 追加全量（2MB 轮转 .old）——审计/回放/回灌；
- build_summary：无 LLM 依赖的确定性摘要（角色统计+逐条 head+工具调用清单），接口不变
  可后续无感升级 LLM 摘要。

核心 API：
- store_summary(session_id, summary, info, cut_msgs=None)  落摘要（双层，返回 {ok, entry}）
- get_summaries(session_id, limit=10)                      读 meta 层摘要列表
- latest_summary(session_id)                               最新一条（恢复回灌种子）
- build_summary(cut_msgs, info)                            从被折叠中段消息构建确定性摘要文本
- hpcd_persist_hook(session_id, info, cut_msgs=None)       loop_s._hpcd_compress 接线点（一行调用）
- hydrate_payload(session_id, k=3)                         压缩史回灌块（跨会话恢复注入 system 用）

降级纪律：任何异常静默吞掉返回 {'ok': False}，绝不影响对话/压缩主路径
（与 closure_gate/session_checkpoint 同款纪律）。
"""
import os
import json
import time
import sqlite3

_KEEP = 10                 # 每会话 meta 层保最近压缩摘要条数（与 checkpoints 同窗口 GC）
_HEAD_CHARS = 2000         # meta 层摘要头截断（全量在 JSONL 层）
_JSONL_MAX = 2 * 1024 * 1024   # 2MB 轮转（session_distill 同模式）

_LOG_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs')
_JSONL = os.path.join(_LOG_DIR, 'session_compact.jsonl')


def _enabled():
    v = os.environ.get('ZF_SESS_COMPACT', '1').strip().lower()
    return v not in ('0', 'false', 'no', 'off')


def _conn():
    """三级兜底（与 session_eventlog._conn 同款，修于 alpha 复审 2026-12-06 组 5b54）：
    ZF_SESS_CP_DB 覆盖（测试零生产污染）> db.get_db()（ATTACH 分库真源，生产 hook 落这里）
    > config.DB_CHAT_PATH / 直连 zf3d_chat.db。
    旧版兜底 data/app.db 已废弃——该库无 sessions/chat_history 表，生产 hook 会静默写错库。"""
    p = os.environ.get('ZF_SESS_CP_DB')
    if p:
        return sqlite3.connect(p, timeout=5)
    try:
        import db as _db
        return _db.get_db()
    except Exception:
        try:
            import config as _cfg
            return sqlite3.connect(_cfg.DB_CHAT_PATH, timeout=5)
        except Exception:
            return sqlite3.connect(os.path.abspath(os.path.join(
                os.path.dirname(os.path.abspath(__file__)), '..', 'private', 'db', 'zf3d_chat.db')))


def _meta_load(cur, sid):
    cur.execute("SELECT COALESCE(meta,'') FROM sessions WHERE id=?", (sid,))
    row = cur.fetchone()
    if not row:
        return None, 'session_not_found'
    try:
        m = json.loads(row[0]) if row[0] else {}
    except Exception:
        m = {}
    if not isinstance(m, dict):
        m = {}
    return m, None


def _meta_save(conn, sid, m):
    conn.execute("UPDATE sessions SET meta=? WHERE id=?",
                 (json.dumps(m, ensure_ascii=False), sid))
    conn.commit()


def _tokens_est_of(msgs):
    """token 估算：复用 util_ctx_token（上午 P0-1 交付），不可用降级 chars/3。"""
    try:
        import util_ctx_token as ut
        return int(ut.estimate_messages_tokens(msgs))
    except Exception:
        n = 0
        for m in (msgs or []):
            if isinstance(m, dict):
                n += len(str(m.get('content') or ''))
        return n // 3


def _append_jsonl(obj):
    """有界追加 JSONL（2MB 轮转 .old）。返回 True/False。"""
    try:
        os.makedirs(_LOG_DIR, exist_ok=True)
        if os.path.exists(_JSONL) and os.path.getsize(_JSONL) > _JSONL_MAX:
            old = _JSONL + '.old'
            if os.path.exists(old):
                try:
                    os.remove(old)
                except Exception:
                    pass
            os.replace(_JSONL, old)
        with open(_JSONL, 'a', encoding='utf-8') as f:
            f.write(json.dumps(obj, ensure_ascii=False) + '\n')
        return True
    except Exception:
        return False


def build_summary(cut_msgs, info=None):
    """从被折叠的中段消息构建确定性摘要文本（无 LLM 依赖，O(n) 单遍）。
    结构：总览行 → 角色统计 → 逐条 head（≤160 字）→ 工具调用清单。
    后续可替换为 LLM 摘要（调用方接口不变）。"""
    try:
        msgs = [m for m in (cut_msgs or []) if isinstance(m, dict)]
        if not msgs:
            return ''
        roles = {}
        tools = []
        lines = []
        for m in msgs:
            role = str(m.get('role') or '?')
            roles[role] = roles.get(role, 0) + 1
            content = str(m.get('content') or '')
            # 工具调用提取（OpenAI 形态 tool_calls / 自研形态 tool_name）
            for tc in (m.get('tool_calls') or []):
                try:
                    tools.append(str(((tc.get('function') or {}).get('name')) or '?'))
                except Exception:
                    pass
            if m.get('tool_name'):
                tools.append(str(m.get('tool_name')))
            head = content[:160].replace('\n', ' ')
            if head:
                lines.append('%s: %s' % (role, head))
        stat = ' '.join('%s=%d' % (k, v) for k, v in sorted(roles.items()))
        out = ['[compact %s] 折叠 %d 条(%s)' % (
            time.strftime('%m-%d %H:%M'), len(msgs), stat)]
        if tools:
            out.append('工具: %s' % ','.join(tools[:20]))
        out.extend(lines[:40])   # 摘要行数封顶，防超长消息串爆摘要
        if len(lines) > 40:
            out.append('...(另有 %d 条略)' % (len(lines) - 40))
        if info:
            out.append('压缩元数据: before=%s after=%s' % (
                info.get('before_msgs'), info.get('after_msgs')))
        return '\n'.join(out)
    except Exception:
        return ''


def store_summary(session_id, summary, info=None, cut_msgs=None):
    """落一次压缩摘要（双层）：meta.compacts 头部 + JSONL 全量。返回 {'ok', 'entry'} 或错误。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        ts = int(time.time() * 1000)
        entry = {
            'ts': ts,
            'before_msgs': int((info or {}).get('before_msgs') or 0),
            'after_msgs': int((info or {}).get('after_msgs') or 0),
            'before_tokens': int((info or {}).get('before_tokens') or 0),
            'after_tokens': int((info or {}).get('after_tokens') or 0),
            'head': str(summary or '')[:_HEAD_CHARS],
            'ref': {'file': 'session_compact.jsonl', 'ts': ts},
        }
        # JSONL 全量层（先落，失败不阻断 meta 层）
        _append_jsonl({'ts': ts, 'session_id': str(session_id),
                       'summary': str(summary or ''), 'info': dict(info or {})})
        # SQLite meta 层
        conn = _conn()
        cur = conn.cursor()
        m, err = _meta_load(cur, session_id)
        if err:
            conn.close()
            return {'ok': False, 'error': err}
        lst = m.get('compacts') or []
        lst.append(entry)
        while len(lst) > _KEEP:
            lst.pop(0)
        m['compacts'] = lst
        _meta_save(conn, session_id, m)
        conn.close()
        # 【事件流接线 alpha 2026-12-06 组 collab_1796528977293_9982】
        # 压缩史进哈希链：meta 层落库成功后同步落一条 compact 事件——
        # 跨重启后事件流自含完整压缩史（meta 被误清/DB 被归档时事件流仍有底账）。
        # 全降级：事件流缺席/关闭绝不影响压缩主路径（双层设计纪律）。
        try:
            import session_eventlog as _ev
            _ev.log_event(str(session_id), 'compact', {
                'ts': ts, 'before_msgs': entry['before_msgs'],
                'after_msgs': entry['after_msgs'],
                'before_tokens': entry['before_tokens'],
                'after_tokens': entry['after_tokens'],
                'head': entry['head'][:200],
                'ref': entry.get('ref')})
        except Exception:
            pass
        return {'ok': True, 'entry': entry, 'kept': len(lst)}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


def get_summaries(session_id, limit=10):
    """读 meta 层摘要列表（最新在后）。失败返回 []。"""
    if not _enabled():
        return []
    try:
        conn = _conn()
        cur = conn.cursor()
        m, err = _meta_load(cur, session_id)
        conn.close()
        if err:
            return []
        lst = m.get('compacts') or []
        return lst[-int(limit):] if limit else lst
    except Exception:
        return []


def latest_summary(session_id):
    """最新一条摘要 entry（恢复回灌种子）；无则 None。"""
    lst = get_summaries(session_id, limit=1)
    return lst[-1] if lst else None


def hpcd_persist_hook(session_id, info, cut_msgs=None):
    """loop_s._hpcd_compress 接线点（一行调用，全降级）：
        session_compact.hpcd_persist_hook(sid, info, cut_msgs)
    info 传 _hpcd_compress 返回的 info；cut_msgs 传被折叠的中段消息切片。
    内部：build_summary → store_summary；info 无 tokens 时自动补估算。"""
    if not _enabled():
        return
    try:
        info = dict(info or {})
        if 'before_tokens' not in info:
            info['before_tokens'] = int(info.get('before_chars') or 0) // 3
        if 'after_tokens' not in info:
            info['after_tokens'] = int(info.get('after_chars') or 0) // 3
        summary = build_summary(cut_msgs, info)
        if summary:
            store_summary(session_id, summary, info)
    except Exception:
        pass


def hydrate_payload(session_id, k=3):
    """压缩史回灌块：最近 k 次压缩摘要串联文本（跨会话恢复注入 system 用）。
    返回 '' 或文本块。供 session_checkpoint.hydrate_new_session 的 sources 机制拼接。"""
    try:
        lst = get_summaries(session_id, limit=int(k))
        if not lst:
            return ''
        parts = []
        for e in lst:
            parts.append(str(e.get('head') or ''))
        return '\n---\n'.join(parts)
    except Exception:
        return ''
