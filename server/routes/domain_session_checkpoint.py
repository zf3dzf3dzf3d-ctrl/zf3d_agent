# -*- coding: utf-8 -*-
"""
domain_session_checkpoint.py - 会话 checkpoint 快照/时间旅行回放/历史知识回灌 HTTP 接线
（P0-A2'/A3'/A4' bravo 车道，2026-12-06，组 collab_1796506458283_19e8）

标准路由注册表接线（routes/dispatcher.py 装饰器姿势，签名 fn(handler, path, parsed)）：
  GET  /api/session-checkpoint/status   开关与参数自描述（前端/AI 可发现）
  GET  /api/session-checkpoint/list     枚举某会话 checkpoint ?session_id=
  POST /api/session-checkpoint/snapshot 落一个快照 {session_id, reason?}
  GET  /api/session-checkpoint/view     回放视图 ?session_id=&cp_index=（时间旅行：给 cp_index 即该时刻截断）
  POST /api/session-checkpoint/hydrate  新会话知识回灌 {new_session_id, from_session_id?, limit_chars?}

消费者逻辑全部在 server/session_checkpoint.py（本文件零业务逻辑，纯接线）。
模块被 dispatcher._load_domains import 时即完成注册。
降级：ZF_SESS_CP=0 时各口返回 ok:false(disabled)，不 5xx。
"""
import json

from routes.dispatcher import route_get, route_post
from util_log import get_logger

import session_checkpoint as scp

log = get_logger('domain_session_checkpoint')


def _send(handler, obj, code=200):
    body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
    handler.send_response(code)
    handler.send_header('Content-Type', 'application/json; charset=utf-8')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    handler.wfile.write(body)


def _query(parsed):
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
    try:
        n = int(handler.headers.get('Content-Length') or 0)
    except (TypeError, ValueError):
        n = 0
    if n <= 0 or n > (1 << 20):
        return {}
    # 【协议类型安全 2026-12-06 alpha】缓存回退：POST 入口 _drain_body 已把流
    # 读走并缓存，keep-alive 下再裸读 rfile 会永久阻塞（external_router 同款先例）。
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


# ===== GET /api/session-checkpoint/status =====
@route_get('/api/session-checkpoint/status')
def _cp_status(handler, path, parsed):
    _send(handler, {'ok': True, 'enabled': scp._enabled(),
                    'keep_window': scp._KEEP, 'auto_every': scp._EVERY,
                    'env': {'switch': 'ZF_SESS_CP', 'db_override': 'ZF_SESS_CP_DB'},
                    'routes': ['status', 'list', 'snapshot', 'view', 'hydrate']})


# ===== GET /api/session-checkpoint/list?session_id= =====
@route_get('/api/session-checkpoint/list')
def _cp_list(handler, path, parsed):
    q = _query(parsed)
    sid = str(q.get('session_id') or '').strip()
    if not sid:
        return _send(handler, {'ok': False, 'err': 'session_id required'}, 400)
    cps = scp.list_checkpoints(sid)
    _send(handler, {'ok': True, 'session_id': sid, 'count': len(cps), 'checkpoints': cps})


# ===== POST /api/session-checkpoint/snapshot {session_id, reason?} =====
@route_post('/api/session-checkpoint/snapshot')
def _cp_snapshot(handler, path, parsed):
    body = _read_body(handler)
    sid = str(body.get('session_id') or '').strip()
    if not sid:
        return _send(handler, {'ok': False, 'err': 'session_id required'}, 400)
    reason = str(body.get('reason') or 'manual').strip()[:80]
    r = scp.snapshot_session(sid, reason=reason)
    if not r.get('ok'):
        code = 404 if r.get('error') == 'session_not_found' else 502
        return _send(handler, {'ok': False, 'err': r.get('error', 'unknown'),
                               'session_id': sid}, code)
    log.info('[sess-cp] snapshot %s reason=%s kept=%s', sid, reason, r.get('kept'))
    _send(handler, r)


# ===== GET /api/session-checkpoint/view?session_id=&cp_index= =====
@route_get('/api/session-checkpoint/view')
def _cp_view(handler, path, parsed):
    q = _query(parsed)
    sid = str(q.get('session_id') or '').strip()
    if not sid:
        return _send(handler, {'ok': False, 'err': 'session_id required'}, 400)
    cp_raw = str(q.get('cp_index') or '').strip()
    cp_index = None
    if cp_raw != '':
        try:
            cp_index = int(cp_raw)
        except ValueError:
            return _send(handler, {'ok': False, 'err': 'cp_index must be int'}, 400)
    try:
        limit = int(q.get('limit') or 500)
    except ValueError:
        limit = 500
    r = scp.resume_view(sid, cp_index=cp_index, limit=limit)
    if not r.get('ok'):
        code = 404 if r.get('error') in ('session_not_found', 'checkpoint_not_found') else 502
        return _send(handler, {'ok': False, 'err': r.get('error', 'unknown'),
                               'session_id': sid}, code)
    _send(handler, r)


# ===== POST /api/session-checkpoint/hydrate {new_session_id, from_session_id?, limit_chars?} =====
@route_post('/api/session-checkpoint/hydrate')
def _cp_hydrate(handler, path, parsed):
    body = _read_body(handler)
    nid = str(body.get('new_session_id') or '').strip()
    if not nid:
        return _send(handler, {'ok': False, 'err': 'new_session_id required'}, 400)
    fid = str(body.get('from_session_id') or '').strip() or None
    try:
        limit_chars = int(body.get('limit_chars') or 2000)
    except (TypeError, ValueError):
        limit_chars = 2000
    r = scp.hydrate_new_session(nid, from_session_id=fid, limit_chars=limit_chars)
    if not r.get('ok'):
        code = 404 if r.get('error') == 'session_not_found' else 502
        return _send(handler, {'ok': False, 'err': r.get('error', 'unknown'),
                               'new_session_id': nid}, code)
    log.info('[sess-cp] hydrate %s <- %s (%s chars, %s sources)', nid,
             r.get('from_session'), r.get('chars'), len(r.get('sources') or []))
    _send(handler, r)
