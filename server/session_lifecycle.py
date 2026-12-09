# -*- coding: utf-8 -*-
"""
session_lifecycle.py - 会话状态机 + TTL 自动归档（P1#9，2026-12-05 alpha，组 collab_1796465452768_a684）
ZF_SESS_LIFECYCLE 开关（默认开）；TTL 小时数 ZF_SESS_TTL_HOURS（默认 72）；扫描间隔分钟 ZF_SESS_SWEEP_MIN（默认 30）。

对标：LangGraph thread 状态机 + 工业会话治理（idle TTL → archived）。
设计：
- sessions 表惰性加列 state/meta（ALTER + 吞 duplicate column，jobs 表同款先例）；
- sweep()：updated_at 超 TTL 的 active 会话 → chat_history 行搬家到 chat_history_archive（表已存在）
  → sessions.state='archived'，meta 记账；单轮上限 50 会话/每会话 5000 行（护栏）；
- start_timer()：守护线程周期 sweep；模块级单例防重复启动；一切异常吞掉不影响服务。
- 台账 server/logs/session_lifecycle.jsonl（2MB 轮转）。
"""
import os
import json
import time
import sqlite3
import threading

_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs', 'session_lifecycle.jsonl')
_LOG_MAX = 2 * 1024 * 1024
_TIMER_STARTED = False
_TIMER_LOCK = threading.Lock()
_DB_PATH = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'app.db'))


def _enabled():
    return os.environ.get('ZF_SESS_LIFECYCLE', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def _ttl_hours():
    try:
        return max(1, int(os.environ.get('ZF_SESS_TTL_HOURS', '72')))
    except Exception:
        return 72


def _log(op, **fields):
    rec = {'ts': round(time.time(), 3), 'op': op}
    rec.update(fields)
    try:
        line = json.dumps(rec, ensure_ascii=False, default=str) + '\n'
        with open(_LOG, 'a', encoding='utf-8') as f:
            f.write(line)
        if os.path.getsize(_LOG) > _LOG_MAX:
            old = _LOG + '.old'
            if os.path.exists(old):
                try:
                    os.remove(old)
                except Exception:
                    pass
            os.replace(_LOG, old)
    except Exception:
        pass


def _connect():
    # 走 db.py 的统一连接（分库路由/锁纪律都在里面），失败回退直连
    try:
        import db as _db
        return _db.get_db()
    except Exception:
        return sqlite3.connect(_DB_PATH)


def ensure_columns(cursor=None):
    """sessions 表惰性加列 state/meta；duplicate column 吞掉（先例：jobs 旧表迁移）。"""
    for ddl in ("ALTER TABLE sessions ADD COLUMN state TEXT DEFAULT 'active'",
                "ALTER TABLE sessions ADD COLUMN meta TEXT"):
        try:
            if cursor is not None:
                cursor.execute(ddl)
            else:
                conn = _connect()
                conn.execute(ddl)
                conn.commit()
        except Exception as e:
            if 'duplicate column' not in str(e).lower():
                _log('ensure_col_err', err=str(e)[:120])


def sweep():
    """一轮归档扫描：返回归档会话数。护栏上限 50 会话。"""
    if not _enabled():
        return 0
    try:
        ensure_columns()
        conn = _connect()
        cur = conn.cursor()
        cutoff = int(time.time()) - _ttl_hours() * 3600
        cur.execute("SELECT id, name FROM sessions "
                    "WHERE (state IS NULL OR state='active') AND COALESCE(updated_at, created_at, 0) < ? "
                    "LIMIT 50", (cutoff,))
        rows = cur.fetchall()
        n = 0
        for sid, name in rows:
            try:
                cur.execute("SELECT COUNT(*) FROM chat_history WHERE session_id=?", (sid,))
                cnt = cur.fetchone()[0]
                if cnt:
                    cur.execute(
                        "INSERT INTO chat_history_archive (session_id, session_name, role, content, created_at) "
                        "SELECT session_id, ?, role, content, created_at FROM chat_history WHERE session_id=? LIMIT 5000",
                        (str(name or ''), sid))
                    cur.execute("DELETE FROM chat_history WHERE session_id=? AND id NOT IN "
                                "(SELECT id FROM chat_history WHERE session_id=? ORDER BY id DESC LIMIT 5000)", (sid, sid))
                cur.execute("UPDATE sessions SET state='archived', meta=? WHERE id=?",
                            (json.dumps({'archived_at': round(time.time(), 3), 'rows': int(cnt)},
                                        ensure_ascii=False), sid))
                _log('ARCHIVE', session=sid, name=str(name or '')[:40], rows=int(cnt))
                n += 1
            except Exception as e:
                _log('archive_err', session=sid, err=str(e)[:120])
        conn.commit()
        return n
    except Exception as e:
        _log('sweep_err', err=str(e)[:120])
        return 0


def _loop():
    while True:
        try:
            sweep()
        except Exception:
            pass
        try:
            time.sleep(max(5, int(os.environ.get('ZF_SESS_SWEEP_MIN', '30'))) * 60)
        except Exception:
            time.sleep(1800)


def start_timer():
    """启动守护扫描线程（模块级单例）。"""
    global _TIMER_STARTED
    if not _enabled() or _TIMER_STARTED:
        return
    with _TIMER_LOCK:
        if _TIMER_STARTED:
            return
        try:
            t = threading.Thread(target=_loop, name='sess-lifecycle', daemon=True)
            t.start()
            _TIMER_STARTED = True
            _log('TIMER_START', ttl_hours=_ttl_hours())
        except Exception:
            pass


def stats():
    """状态概览（自检/审计用）：各 state 会话计数 + 近 20 条台账。"""
    out = {'states': {}, 'recent': []}
    try:
        ensure_columns()
        conn = _connect()
        cur = conn.cursor()
        cur.execute("SELECT COALESCE(state,'active'), COUNT(*) FROM sessions GROUP BY 1")
        out['states'] = {k: int(v) for k, v in cur.fetchall()}
    except Exception:
        pass
    try:
        with open(_LOG, encoding='utf-8') as f:
            lines = f.readlines()[-20:]
        out['recent'] = [json.loads(x) for x in lines if x.strip()]
    except Exception:
        pass
    return out
