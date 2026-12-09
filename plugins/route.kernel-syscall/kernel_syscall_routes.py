# -*- coding: utf-8 -*-
"""【fix2#14 2026-12-04 charlie】syscall 审批授权管理端点（插件模块，零改 protected 文件）。

问题真源：revoke(tool)/revoke_all() 在 syscall.py L173-184 已实现（P1#14 落码），
但全库 grep 零调用方——授权可批准却无法从管理面收回，误批/泄批无法止损。
本模块注册：
  GET  /api/kernel/syscall-approvals          -> {ok, approvals:[{tool,ts,ttl,left_sec}]}
  POST /api/kernel/syscall-revoke {tool}      -> {ok, revoked}
  POST /api/kernel/syscall-revoke-all {}      -> {ok, count}
仅本机管理面（127.0.0.1）可调。"""
from routes.dispatcher import route_get, route_post


def _local_only(handler):
    try:
        ip = str(handler.client_address[0] or '')
    except Exception:
        ip = ''
    if ip not in ('127.0.0.1', '::1', 'localhost'):
        try:
            handler._send_json({'ok': False, 'error': 'local only'}, 403)
        except Exception:
            pass
        return False
    return True


@route_get('/api/kernel/syscall-approvals')
def _h_approvals(handler, path, parsed):
    if not _local_only(handler):
        return None
    # 【fix3#14 修正 2026-12-05 charlie】fix2 引用了不存在的 approved_list（幻觉名，
    # import 即炸）。按 syscall.py 真实结构（_APPROVED={tool: ts}，TTL=_approve_ttl()）
    # 锁内快照读取，响应形状与模块头 docstring 承诺一致 {tool,ts,ttl,left_sec}。
    try:
        import time as _t
        from engines.common import syscall
        with syscall._APPROVE_LOCK:
            items = sorted(syscall._APPROVED.items())
        ttl = syscall._approve_ttl()
        now = _t.time()
        approvals = [{'tool': t, 'ts': ts, 'ttl': ttl,
                      'left_sec': max(0, int(ttl - (now - ts)))} for t, ts in items]
        return handler._send_json({'ok': True, 'approvals': approvals})
    except Exception as e:
        return handler._send_json({'ok': False, 'error': str(e)[:200]})


@route_post('/api/kernel/syscall-revoke')
def _h_revoke(handler, path, parsed):
    if not _local_only(handler):
        return None
    body = handler._read_json() if hasattr(handler, '_read_json') else {}
    tool = str((body or {}).get('tool') or '').strip()
    if not tool:
        return handler._send_json({'ok': False, 'error': 'tool required'})
    try:
        from engines.common.syscall import revoke
        return handler._send_json({'ok': True, 'tool': tool, 'revoked': bool(revoke(tool))})
    except Exception as e:
        return handler._send_json({'ok': False, 'error': str(e)[:200]})


@route_post('/api/kernel/syscall-revoke-all')
def _h_revoke_all(handler, path, parsed):
    if not _local_only(handler):
        return None
    try:
        from engines.common.syscall import revoke_all
        return handler._send_json({'ok': True, 'count': int(revoke_all())})
    except Exception as e:
        return handler._send_json({'ok': False, 'error': str(e)[:200]})
