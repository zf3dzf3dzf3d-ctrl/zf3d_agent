# -*- coding: utf-8 -*-
"""Mixin: 密码库（/api/vault/*）—— 网站账号密码加密存储，AI 自动登录取号。"""

def _dbg(where, e):
    """受控调试钩子【吞异常治理 2026-12-02 bravo】：默认 no-op（行为等价 pass）；
    设 ZF_DEBUG=1 时打印被吞掉的异常，供排查。不引入日志洪水。
    【吞异常治理 2026-12-06 charlie】logging 自带 handler 异常隔离（不向调用方抛），
    去 try 直调。【拷贝同步 2026-12-07 delta】全路由 72 份受控钩子对齐唯一真源 _shared.py。"""
    import os
    if os.environ.get("ZF_DEBUG"):
        log.info(f"[zf-dbg] {where}: {type(e).__name__}: {e}")

import json

import vault


from util_log import get_logger

log = get_logger('vault')
def mask_password(pwd):
    """非回环响应脱敏：只留末四位。"""
    pwd = str(pwd or '')
    return '****' + pwd[-4:] if len(pwd) >= 4 else '****'


class MixinVault:
    # ===== GET /api/vault/list | /api/vault/get?site=&username= =====
    def _handle_vault_get(self, path, parsed):
        from urllib.parse import parse_qs
        if path == '/api/vault/list':
            try:
                # 【渗透整改 2026-12-01 V5】站点键名清单只在回环返回；
                # 远程只回计数——键名清单可被用作 /api/vault/get 的爆破字典
                remote = self.client_address[0] if getattr(self, 'client_address', None) else ''
                _loop = remote in ('127.0.0.1', '::1', '::ffff:127.0.0.1')
                items = vault.list_items()
                if _loop:
                    self._send_json({'ok': True, 'items': items,
                                     'encrypted': vault.has_cryptography()})
                else:
                    self._send_json({'ok': True, 'items': [], 'count': len(items),
                                     'encrypted': vault.has_cryptography()})
            except Exception as e:
                self._send_json({'ok': False, 'err': str(e)}, 500)
            return
        if path == '/api/vault/get':
            # P0 整改：明文密码只允许本机回环取用；远程一律脱敏（只回末四位）
            # 【审计#19 2026-12-04】明文直出补二次验证：回环也必须过 zf_auth
            # token 门（前端带 Cookie 自动通过），响应加 no-store 防缓存留存明文。
            try:
                from security import check_request_token
                if not check_request_token(self):
                    return  # 校验失败时已自行发送 403
            except Exception as e:
                _dbg("server/routes/mixin_vault.py:L48", e)
                self._send_json({'ok': False, 'err': 'token 校验不可用，拒绝返回明文密码'}, 403)
                return
            remote = self.client_address[0] if getattr(self, 'client_address', None) else ''
            qs = parse_qs(parsed.query or '')
            r = vault.get_item((qs.get('site') or [''])[0],
                               (qs.get('username') or [''])[0] or None)
            if r.get('ok') and remote not in ('127.0.0.1', '::1', '::ffff:127.0.0.1'):
                # 修复脱敏顺序 bug：必须先算掩码再清空明文（原顺序掩码永远为 ****）
                r['password_masked'] = mask_password(r.get('password'))
                r['password'] = ''
            if not r.get('ok'):
                # 【渗透整改 2026-12-01 V5】未命中统一随机延时，抹平命中/未命中时序差，
                # 防"404 vs 200"键名探测 oracle 被自动化爆破
                try:
                    import time as _t
                    import random as _rd
                    _t.sleep(0.05 + _rd.random() * 0.15)
                except Exception as e:  # 吞异常治理 2026-12-02 bravo
                    _dbg("server/routes/mixin_vault.py:L51", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
            self._send_json(r, 200 if r.get('ok') else 404,
                            extra_headers=[('Cache-Control', 'no-store')])
            return
        self._send_json({'ok': False, 'err': 'unknown vault path'}, 404)

    # ===== POST /api/vault/save | /api/vault/delete =====
    def _handle_vault_post(self, body):
        try:
            data = body if isinstance(body, dict) else json.loads(body or b'{}')
        except Exception:
            data = {}
        action = data.get('action')
        if action == 'save':
            r = vault.save_item(data.get('site'), data.get('username'),
                                data.get('password'), data.get('note', ''))
            self._send_json(r, 200 if r.get('ok') else 400)
            return
        if action == 'delete':
            r = vault.delete_item(data.get('site'), data.get('username'))
            self._send_json(r)
            return
        self._send_json({'ok': False, 'err': 'unknown vault action'}, 400)
