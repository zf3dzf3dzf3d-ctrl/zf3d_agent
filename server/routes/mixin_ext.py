# -*- coding: utf-8 -*-
"""Mixin: 扩展子系统挂钩（/api/ext/* → extensions.dispatch）"""

def _dbg(where, e):
    """受控调试钩子【吞异常治理 2026-12-02 bravo】：默认 no-op（行为等价 pass）；
    设 ZF_DEBUG=1 时打印被吞掉的异常，供排查。不引入日志洪水。
    【吞异常治理 2026-12-06 charlie】logging 自带 handler 异常隔离（不向调用方抛），
    去 try 直调。【拷贝同步 2026-12-07 delta】全路由 72 份受控钩子对齐唯一真源 _shared.py。"""
    import os
    if os.environ.get("ZF_DEBUG"):
        log.info(f"[zf-dbg] {where}: {type(e).__name__}: {e}")

from routes._shared import *
from routes.mixin_base import MixinBase


from util_log import get_logger

log = get_logger('ext')
class MixinExt(MixinBase):
    def _handle_ext(self, method='GET', path='/api/ext'):
        """把 /api/ext/* 转发给 extensions 子系统（GET 读 / POST 写统一入口）。"""
        try:
            body = {}
            if method == 'POST':
                try:
                    body = self._read_body()
                except Exception:
                    body = {}
            from extensions import dispatch as _ext_dispatch
            _ext_dispatch(self, method, path, body)
        except Exception as e:
            traceback.print_exc()
            try:
                self._send_json({'ok': False, 'error': str(e)}, 500)
            except Exception as e:  # 吞异常治理 2026-12-02 bravo
                _dbg("server/routes/mixin_ext.py:L23", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
