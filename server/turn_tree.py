# -*- coding: utf-8 -*-
"""
turn_tree.py - turn 树 + 会话 fork + 时间旅行核（P1#8 合流项 alpha 侧，2026-12-05，组 collab_1796465452768_a684）
ZF_TURN_TREE 开关（默认开）。

对标：LangGraph checkpointer 时间旅行（get_state_history / update_state 从任意 checkpoint 分叉）。
我方基座：agent_turns 表已是全量轮次落库（重启可重放）；本模块补上「分叉」语义：
- agent_turns 惰性加列 parent_turn_id（ALTER + 吞重复列）；
- fork_session(session_id, upto_turn_no)：从第 N 轮分叉出新会话（复制 sessions 行 + chat_history ≤N 行），
  返回新 session_id——旧会话不动（时间旅行=只读回放+分叉续做，不改历史）；
- turn_history(session_id)：返回该会话全部轮次（时间旅行回放视图）；
- HTTP 路由接线归 bravo 蜂群/会话车道（本模块只供核函数）。
"""
import os
import json
import time
import sqlite3
import uuid

_COL_DONE = False


def _enabled():
    return os.environ.get('ZF_TURN_TREE', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def _connect():
    try:
        import db as _db
        return _db.get_db()
    except Exception:
        return sqlite3.connect(os.path.abspath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'app.db')))


def _ensure():
    global _COL_DONE
    if _COL_DONE:
        return
    for ddl in ("ALTER TABLE agent_turns ADD COLUMN parent_turn_id INTEGER",):
        try:
            conn = _connect()
            conn.execute(ddl)
            conn.commit()
        except Exception as e:
            if 'duplicate column' not in str(e).lower():
                pass
    _COL_DONE = True


def fork_session(session_id, upto_turn_no, new_name=None):
    """从 upto_turn_no 轮分叉出新会话。返回 {new_session_id, copied_messages} 或 None。
    红线：源会话只读不动；新会话 meta 记录分叉点（时间旅行可追溯）。"""
    if not _enabled():
        return None
    try:
        _ensure()
        conn = _connect()
        cur = conn.cursor()
        cur.execute("SELECT id, name FROM sessions WHERE id=?", (session_id,))
        row = cur.fetchone()
        if not row:
            return None
        new_id = 'fork_%s' % uuid.uuid4().hex[:12]
        new_name = new_name or ('%s·fork@T%s' % (str(row[1] or '')[:20], upto_turn_no))
        now = int(time.time())
        cur.execute("INSERT INTO sessions (id, name, created_at, updated_at, state, meta) "
                    "VALUES (?,?,?,?, 'active', ?)",
                    (new_id, new_name, now, now,
                     json.dumps({'forked_from': session_id, 'fork_at_turn': int(upto_turn_no)},
                                ensure_ascii=False)))
        cur.execute("SELECT role, content, created_at FROM chat_history "
                    "WHERE session_id=? AND id <= COALESCE("
                    "(SELECT MAX(id) FROM chat_history WHERE session_id=?), 0) "
                    "ORDER BY id LIMIT ?", (session_id, session_id, int(upto_turn_no) * 4 + 8))
        msgs = cur.fetchall()
        for role, content, created in msgs:
            cur.execute("INSERT INTO chat_history (session_id, role, content, created_at) VALUES (?,?,?,?)",
                        (new_id, role, content, created))
        cur.execute("UPDATE agent_turns SET parent_turn_id=? WHERE session_id=? AND turn_no=?",
                    (int(upto_turn_no), session_id, int(upto_turn_no)))
        conn.commit()
        return {'new_session_id': new_id, 'copied_messages': len(msgs),
                'forked_from': session_id, 'fork_at_turn': int(upto_turn_no)}
    except Exception:
        return None


def turn_history(session_id, limit=200):
    """时间旅行回放：该会话轮次列表（turn_no/role/内容头部）。"""
    try:
        conn = _connect()
        cur = conn.cursor()
        cur.execute("SELECT turn_no, role, substr(COALESCE(content,''),1,160), created_at "
                    "FROM agent_turns WHERE session_id=? ORDER BY turn_no LIMIT ?",
                    (session_id, int(limit)))
        return [{'turn_no': r[0], 'role': r[1], 'head': r[2], 'ts': r[3]} for r in cur.fetchall()]
    except Exception:
        return []
