# -*- coding: utf-8 -*-
"""
domain_turn_tree.py - turn 树 + 会话 fork + 时间旅行 HTTP 接线
（P1#8 遗留收口，bravo 2026-12-06，组 collab_1796465452768_a684）

标准路由注册表接线（routes/dispatcher.py 装饰器姿势，签名 fn(handler, path, parsed)）：
  GET  /api/turn-tree/turns   时间旅行回放：某会话轮次列表 ?session_id=&limit=
  GET  /api/turn-tree/tree    树视图：该会话全部轮次 + fork 链元信息
  POST /api/turn-tree/fork    从某轮分叉新会话 {session_id, upto_turn_no, new_name?}

零侵入：不触碰 agent_loop.py；消费者逻辑全部在 server/turn_tree.py（alpha P1#8 已入库）。
模块被 import 时即完成注册（dispatcher._load_domains 加载本文件即生效）。

已知上游设计限制（本路由层不二次发明，如实透传）：
  fork_session 复制 chat_history 按 LIMIT upto*4+8 近似截取（chat_history 无 turn_no 列）；
  开关 ZF_TURN_TREE=0 时 fork 返回 ok:false（turn_tree._enabled 闸，默认开）。
"""
import json

from routes.dispatcher import route_get, route_post
from util_log import get_logger

log = get_logger('domain_turn_tree')


def _send(handler, obj, code=200):
    body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
    handler.send_response(code)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    handler.wfile.write(body)


def _query(parsed):
    """从 parsed 拿 query dict（键小写）。parsed 可能是 ParseResult 或 dict。"""
    try:
        from urllib.parse import parse_qs
        qs = getattr(parsed, 'query', '') or (parsed or {}).get('query', '')
        out = {}
        for k, v in (parse_qs(qs) or {}).items():
            out[k] = v[0] if v else ''
        return out
    except Exception:
        return {}


def _read_body(handler):
    """读 POST JSON body（容错：空/坏体返回 {}）。

    【协议类型安全 2026-12-06 alpha】缓存回退：POST 入口 _drain_body 已把流
    读走并缓存（_cached_raw_body/_body_consumed），keep-alive 下再裸读 rfile
    会永久阻塞（external_router.py 2026-11-23 同款先例）——优先取缓存。
    """
    try:
        n = int(handler.headers.get('Content-Length') or 0)
    except (TypeError, ValueError):
        n = 0
    if n <= 0 or n > 1 << 20:
        return {}
    cached = getattr(handler, '_cached_raw_body', None) \
        if getattr(handler, '_body_consumed', False) else None
    if isinstance(cached, bytes):
        try:
            return json.loads(cached.decode('utf-8') or '{}')
        except (ValueError, UnicodeDecodeError):
            return {}
    try:
        return json.loads(handler.rfile.read(n).decode('utf-8') or '{}')
    except (ValueError, UnicodeDecodeError):
        return {}


# ===== GET /api/turn-tree/turns =====
@route_get('/api/turn-tree/turns')
def _turns(handler, path, parsed):
    from turn_tree import turn_history
    q = _query(parsed)
    sid = (q.get('session_id') or '').strip()
    if not sid:
        return _send(handler, {'ok': False, 'err': 'session_id required'}, 400)
    try:
        limit = int(q.get('limit') or 200)
    except (TypeError, ValueError):
        limit = 200
    limit = max(1, min(500, limit))
    turns = turn_history(sid, limit=limit)
    _send(handler, {'ok': True, 'session_id': sid, 'total': len(turns), 'turns': turns})


# ===== GET /api/turn-tree/tree =====
@route_get('/api/turn-tree/tree')
def _tree(handler, path, parsed):
    """树视图 = 轮次全量 + fork 血统（sessions.meta.forked_from/fork_at_turn）。"""
    from turn_tree import turn_history, _enabled
    q = _query(parsed)
    sid = (q.get('session_id') or '').strip()
    if not sid:
        return _send(handler, {'ok': False, 'err': 'session_id required'}, 400)
    try:
        limit = int(q.get('limit') or 500)
    except (TypeError, ValueError):
        limit = 500
    limit = max(1, min(1000, limit))
    turns = turn_history(sid, limit=limit)
    # fork 血统：沿 meta.forked_from 向上爬（防环，最多 16 跳）
    lineage = []
    cur_sid = sid
    for _ in range(16):
        meta = _read_session_meta(cur_sid)
        if meta is None:
            break
        parent = str(meta.get('forked_from') or '')
        if not parent:
            break
        lineage.append({'session_id': cur_sid, 'forked_from': parent,
                        'fork_at_turn': meta.get('fork_at_turn')})
        cur_sid = parent
    _send(handler, {'ok': True, 'session_id': sid, 'tree_enabled': bool(_enabled()),
                    'total': len(turns), 'turns': turns, 'fork_lineage': lineage})


def _read_session_meta(sid):
    """读 sessions.meta（JSON dict），不存在返回 None。只读不写。"""
    try:
        from turn_tree import _connect
        conn = _connect()
        cur = conn.cursor()
        cur.execute("SELECT meta FROM sessions WHERE id=?", (str(sid),))
        row = cur.fetchone()
        if not row:
            return None
        try:
            return json.loads(row[0] or '{}')
        except (ValueError, TypeError):
            return {}
    except Exception:
        return None


# ===== POST /api/turn-tree/fork =====
@route_post('/api/turn-tree/fork')
def _fork(handler, path, parsed):
    from turn_tree import fork_session
    body = _read_body(handler)
    sid = str(body.get('session_id') or '').strip()
    if not sid:
        return _send(handler, {'ok': False, 'err': 'session_id required'}, 400)
    try:
        upto = int(body.get('upto_turn_no'))
    except (TypeError, ValueError):
        return _send(handler, {'ok': False, 'err': 'upto_turn_no(int) required'}, 400)
    if upto < 0:
        return _send(handler, {'ok': False, 'err': 'upto_turn_no must be >= 0'}, 400)
    new_name = str(body.get('new_name') or '').strip() or None
    if new_name and len(new_name) > 60:
        new_name = new_name[:60]
    r = fork_session(sid, upto, new_name=new_name)
    if r is None:
        # 可能：开关关 / 源会话不存在 / DB 异常——三者统一如实报，带提示
        return _send(handler, {'ok': False, 'err': 'fork failed (disabled by ZF_SESSION_TREE=0, session not found, or db error)',
                               'session_id': sid, 'upto_turn_no': upto}, 502)
    log.info('[turn-tree] fork %s@T%s -> %s (%s msgs)', sid, upto,
             r.get('new_session_id'), r.get('copied_messages'))
    _send(handler, {'ok': True, **r})
