# -*- coding: utf-8 -*-
"""Mixin: 重启待办台账（restart_ledger）——"代码生效"可判定的 API 面。

GET  /api/restart-ledger          → 台账总览（pending/awaiting/stats/alert/强提醒文案）
POST /api/restart-ledger          → {action:'mark'|'confirm'|'dismiss', file, reason, evidence, id}
                                     confirm 强制：真重启已发生（BOOT_ID 差分）+ evidence 必填。
                                     needs_reboot=True 时调用方必须如实告知"尚未重启"，不许装成功。

本 mixin 只做参数搬运，业务规则全在 server/restart_ledger.py（可独立测试）。
"""

from routes._shared import *
from routes.mixin_base import MixinBase

from util_log import get_logger

log = get_logger('restart_ledger_api')


class MixinRestartLedger(MixinBase):

    def _handle_restart_ledger_get(self):
        """GET /api/restart-ledger"""
        try:
            from restart_ledger import get_status
            self._send_json(get_status())
        except Exception as e:
            log.error('[restart-ledger-api] GET failed: %s' % e)
            self._send_json({'ok': False, 'degraded': True, 'error': str(e)}, 500)

    def _handle_restart_ledger_post(self):
        """POST /api/restart-ledger {action:'mark'|'confirm'|'dismiss', ...}"""
        try:
            body = self._read_body()
        except Exception as e:
            self._send_json({'ok': False, 'error': 'bad body: %s' % e}, 400)
            return
        action = str(body.get('action') or '')
        file = body.get('file')
        reason = body.get('reason') or ''
        evidence = body.get('evidence')
        item_id = body.get('id')
        try:
            if action == 'mark':
                from restart_ledger import mark_reboot_required
                if not file:
                    self._send_json({'ok': False, 'error': 'file required'}, 400)
                    return
                src = str(body.get('source') or 'manual')
                r = mark_reboot_required(file, reason=reason, source=src)
                if r.get('ok'):
                    # mark 成功顺带回当前总览，调用方一次拿到 pending 数与 alert
                    from restart_ledger import get_status
                    st = get_status()
                    r['pending_count'] = st['stats']['pending_count']
                    r['alert'] = st['alert']
                    r['alert_message'] = st['alert_message']
                self._send_json(r)
                return
            if action == 'confirm':
                from restart_ledger import confirm_verified
                r = confirm_verified(file=file, id=item_id, evidence=evidence)
                # needs_reboot=True 用 409 语义（状态冲突：还没重启就想验证），
                # 但 body 里保留完整解释，AI 调用方读到 error 文案必须原样转告。
                code = 200 if r.get('ok') else (409 if r.get('needs_reboot') else 400)
                self._send_json(r, code)
                return
            if action == 'dismiss':
                from restart_ledger import dismiss_item
                r = dismiss_item(file=file, id=item_id, reason=reason,
                                 by=str(body.get('by') or 'user'))
                self._send_json(r, 200 if r.get('ok') else 400)
                return
            self._send_json({'ok': False, 'error': 'unknown action: %s' % action}, 400)
        except Exception as e:
            log.error('[restart-ledger-api] POST %s failed: %s' % (action, e))
            self._send_json({'ok': False, 'error': str(e)}, 500)
