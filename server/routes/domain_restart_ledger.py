# -*- coding: utf-8 -*-
"""restart-ledger 路由接线（v44 修复 2026-12-09 echo）。

【病根】routes/mixin_restart_ledger.py 的 MixinRestartLedger 类早已实现
_handle_restart_ledger_get/post，但只挂进了 Handler MRO、从未在分发表
注册 /api/restart-ledger URL 映射 → GET/POST 一律落到静态分支返回 404
（v43 沙箱实证；前端 app-restart-banner.js 因此拿不到台账总览）。

【修法】按 routes/dispatcher.py 的 @route_get/@route_post 装饰器接线
（domain_* 标准模式），业务规则仍以 server/restart_ledger.py 为唯一真源，
本文件只做参数搬运。在 routes/dispatcher.py::_load_domains() 挂载。
"""
import json

from routes.dispatcher import route_get, route_post
from util_log import get_logger

log = get_logger('restart_ledger_api')


def _read_body_json(handler):
    """读请求体 JSON；解析失败抛 ValueError（调用方统一 400）。"""
    raw = handler._read_body()
    if not raw:
        return {}
    if isinstance(raw, (bytes, bytearray)):
        raw = raw.decode('utf-8', 'replace')
    if isinstance(raw, str):
        raw = raw.strip()
        if not raw:
            return {}
        return json.loads(raw)
    return raw


@route_get('/api/restart-ledger')
def _get_restart_ledger(handler, path, parsed):
    """GET /api/restart-ledger → 台账总览（pending/awaiting/stats/alert）。"""
    try:
        from restart_ledger import get_status
        handler._send_json(get_status())
    except Exception as e:
        log.error('[restart-ledger-api] GET failed: %s' % e)
        handler._send_json({'ok': False, 'degraded': True, 'error': str(e)}, 500)


@route_post('/api/restart-ledger')
def _post_restart_ledger(handler, path, parsed):
    """POST /api/restart-ledger {action:'mark'|'confirm'|'dismiss', ...}"""
    try:
        body = _read_body_json(handler)
    except Exception as e:
        handler._send_json({'ok': False, 'error': 'bad body: %s' % e}, 400)
        return
    action = str(body.get('action') or '')
    file = body.get('file')
    reason = body.get('reason') or ''
    evidence = body.get('evidence')
    item_id = body.get('id')
    try:
        if action == 'mark':
            from restart_ledger import mark_reboot_required, get_status
            if not file:
                handler._send_json({'ok': False, 'error': 'file required'}, 400)
                return
            src = str(body.get('source') or 'manual')
            r = mark_reboot_required(file, reason=reason, source=src)
            if r.get('ok'):
                r2 = dict(get_status())
                r2.setdefault('marked', r)
                handler._send_json(r2)
                return
            handler._send_json(r, 400)
            return
        if action == 'confirm':
            from restart_ledger import confirm_reboot_verified
            r = confirm_reboot_verified(file=file, id=item_id, evidence=evidence)
            code = 200 if r.get('ok') else (409 if r.get('needs_reboot') else 400)
            handler._send_json(r, code)
            return
        if action == 'dismiss':
            from restart_ledger import dismiss_item
            r = dismiss_item(file=file, id=item_id, reason=reason,
                             by=str(body.get('by') or 'user'))
            handler._send_json(r, 200 if r.get('ok') else 400)
            return
        handler._send_json({'ok': False, 'error': 'unknown action: %s' % action}, 400)
    except Exception as e:
        log.error('[restart-ledger-api] POST %s failed: %s' % (action, e))
        handler._send_json({'ok': False, 'error': str(e)}, 500)
