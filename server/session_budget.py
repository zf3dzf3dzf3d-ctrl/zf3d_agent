# -*- coding: utf-8 -*-
"""
session_budget.py - 会话级 token budget 会计（会话持久化攻坚 2026-12-06 bravo，组 collab_1796518691595_5b54）
ZF_SESS_BUDGET 开关（默认开，置 0/false/off 关闭回退现状）。

对标世界顶级：
- Anthropic context editing + 预算感知（Claude context awareness）：引擎知道自己还剩
  多少上下文预算，压缩触发点建立在可靠 token 估算上（而非撞窗硬失败）；
- Claude Code auto-compact 预警线：预算逼近上限→自动触发 HPCD 压缩，预算恢复；
- Codex resume：跨会话恢复后预算视角接续——新会话知道「继承了什么、还剩多少」。

与现状的关系：
- util_ctx_token（上午 P0-1 交付）提供了分级加权 token 估算器，但只是纯函数；
- loop_s HPCD 用字符口径（96000 chars）判断压缩；本模块补 token 口径预算闸 +
  会话预算账本（meta.budget）+ 恢复回填视图，三者构成完整 budget 闭环。

核心 API：
- update_budget(session_id, msgs)          全量估算写 meta.budget（心跳/快照点显式调）
- get_budget(session_id)                   读预算账本（无则 None）
- check_budget(session_id, msgs=None)      预算闸：{ok, tokens_est, limit, ratio, need_compact}
- budget_restore(session_id)               跨会话恢复回填：{ok, restored:{tokens_est, checkpoints,
                                           compacts, last_summary_head}, budget}——resume 后引擎
                                           拿它知道「我还剩多少预算、继承了几次压缩」。

降级纪律：全程吞异常返回 {'ok': False}，绝不影响主路径。
"""
import os
import json
import time
import sqlite3

_DEFAULT_LIMIT_TOKENS = 60000   # token 口径默认预算线（≈96000 中文字符场景；与 HPCD 字符闸双保险）


def _enabled():
    v = os.environ.get('ZF_SESS_BUDGET', '1').strip().lower()
    return v not in ('0', 'false', 'no', 'off')


def _limit_tokens():
    v = os.environ.get('ZF_SESS_BUDGET_TOKENS', '')
    try:
        return int(v) if v else _DEFAULT_LIMIT_TOKENS
    except Exception:
        return _DEFAULT_LIMIT_TOKENS


def _conn():
    """三级兜底（与 session_eventlog._conn 同款，修于 alpha 复审 2026-12-06 组 5b54）：
    ZF_SESS_CP_DB 覆盖（测试零生产污染）> db.get_db()（ATTACH 分库真源）
    > config.DB_CHAT_PATH / 直连 zf3d_chat.db。旧版 data/app.db 兜底已废弃（错库）。"""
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
    try:
        import util_ctx_token as ut
        return int(ut.estimate_messages_tokens(msgs))
    except Exception:
        n = 0
        for m in (msgs or []):
            if isinstance(m, dict):
                n += len(str(m.get('content') or ''))
        return n // 3


def update_budget(session_id, msgs, conn=None):
    """全量估算当前消息列表 tokens，写 meta.budget 账本。返回 {'ok', budget} 或错误。
    调用时机：checkpoint 快照点 / 消息落库钩子 / 恢复回填后——由上层显式调用。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    own = conn is None
    try:
        if own:
            conn = _conn()
        cur = conn.cursor()
        m, err = _meta_load(cur, session_id)
        if err:
            if own:
                conn.close()
            return {'ok': False, 'error': err}
        est = _tokens_est_of(msgs)
        b = m.get('budget') or {}
        saved = int(b.get('hpcd_saved_tokens') or 0)
        budget = {'tokens_est': est, 'msgs': len(msgs or []),
                  'limit': _limit_tokens(), 'ts': int(time.time() * 1000),
                  'hpcd_saved_tokens': saved}
        m['budget'] = budget
        _meta_save(conn, session_id, m)
        if own:
            conn.close()
        return {'ok': True, 'budget': budget}
    except Exception as e:
        if own:
            try:
                conn.close()
            except Exception:
                pass
        return {'ok': False, 'error': str(e)[:120]}


def get_budget(session_id):
    """读预算账本；无则 None（不抛异常）。"""
    if not _enabled():
        return None
    try:
        conn = _conn()
        cur = conn.cursor()
        m, err = _meta_load(cur, session_id)
        conn.close()
        if err:
            return None
        return m.get('budget')
    except Exception:
        return None


def check_budget(session_id, msgs=None):
    """预算闸判定。msgs 缺省时用账本存量（无账本返回 ok=True tokens_est=0 未知态）。
    返回 {'ok', 'tokens_est', 'limit', 'ratio', 'need_compact'}；need_compact=True 时
    上层应触发 HPCD 压缩（对标 CC auto-compact 预警线）。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        b = get_budget(session_id) or {}
        est = _tokens_est_of(msgs) if msgs is not None else int(b.get('tokens_est') or 0)
        limit = _limit_tokens()
        ratio = round(est / limit, 3) if limit else 0.0
        return {'ok': True, 'tokens_est': est, 'limit': limit, 'ratio': ratio,
                'need_compact': est >= limit}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


def update_budget_from_db(session_id, tail=200):
    """路由 defer 钩子路径：锁外从 chat_history 读最近 tail 条消息估算并写账本。
    与 update_budget 二选一——本函数零消息体参数传递（消息已在库里），适合
    api_dispatch_post 锁外 defer 场景。降级全吞异常。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        conn = _conn()
        cur = conn.cursor()
        cur.execute("SELECT role, content FROM chat_history WHERE session_id=? "
                    "ORDER BY id DESC LIMIT ?", (str(session_id), int(tail)))
        rows = cur.fetchall()
        conn.close()
        msgs = [{'role': r[0], 'content': r[1]} for r in reversed(rows)]
        return update_budget(session_id, msgs)
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}


def budget_restore(session_id):
    """跨会话恢复回填视图：resume/hydrate 后调用，引擎一次拿到接续预算全貌。
    返回 {'ok', 'restored':{tokens_est, checkpoints, compacts, last_summary_head},
          'budget', 'need_compact'}。checkpoints/compacts 与 alpha 的 meta 命名空间平级只读。"""
    if not _enabled():
        return {'ok': False, 'error': 'disabled'}
    try:
        conn = _conn()
        cur = conn.cursor()
        m, err = _meta_load(cur, session_id)
        conn.close()
        if err:
            return {'ok': False, 'error': err}
        cps = m.get('checkpoints') or []
        cmps = m.get('compacts') or []
        b = m.get('budget') or {}
        last_head = ''
        if cmps:
            last_head = str(cmps[-1].get('head') or '')[:200]
        restored = {
            'tokens_est': int(b.get('tokens_est') or 0),
            'checkpoints': len(cps),
            'compacts': len(cmps),
            'last_summary_head': last_head,
        }
        limit = _limit_tokens()
        return {'ok': True, 'restored': restored, 'budget': b,
                'need_compact': restored['tokens_est'] >= limit}
    except Exception as e:
        return {'ok': False, 'error': str(e)[:120]}
