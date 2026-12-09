# -*- coding: utf-8 -*-
"""domain_lab —— 进化实验室 /api/lab/* 路由接线件（T2 公约 domain_*）。

20261123 B3 样板：自 api_dispatch_get.py if-elif 链迁出（逻辑零改动），
route_get 精确注册三路径，dispatcher 在链首优先分发。
"""

def _dbg(where, e):
    """受控调试钩子【吞异常治理 2026-12-02 bravo】：默认 no-op（行为等价 pass）；
    设 ZF_DEBUG=1 时打印被吞掉的异常，供排查。不引入日志洪水。
    【吞异常治理 2026-12-06 charlie】logging 自带 handler 异常隔离（不向调用方抛），
    去 try 直调。【拷贝同步 2026-12-07 delta】全路由 72 份受控钩子对齐唯一真源 _shared.py。"""
    import os
    if os.environ.get("ZF_DEBUG"):
        log.info(f"[zf-dbg] {where}: {type(e).__name__}: {e}")

import glob
import json
import os
import sys
from urllib.parse import parse_qs

from routes.dispatcher import route_get

from util_log import get_logger

log = get_logger('domain_lab')
_LAB_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', 'evolution_lab'))


def _evolution():
    sys.path.insert(0, _LAB_DIR)
    from evolution import Evolution
    return Evolution()


@route_get(('/api/lab/status', '/api/lab/curve', '/api/lab/journal'))
def handle_lab(handler, path, parsed):
    try:
        _evo = _evolution()
        if path == '/api/lab/status':
            st = {}
            try:
                _p = os.path.join(_LAB_DIR, 'runner_state.json')
                if os.path.isfile(_p):
                    with open(_p, encoding='utf-8') as _f:
                        st = json.loads(_f.read())
            except Exception as e:  # 吞异常治理 2026-12-02 bravo
                _dbg("server/routes/domain_lab.py:L36", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
            handler._send_json({'ok': True, 'state': st, 'stats': _evo.stats()})
        elif path == '/api/lab/curve':
            handler._send_json({'ok': True, 'curve': _evo.curve()})
        else:
            _qs = parse_qs(parsed.query or '')
            _r = (_qs.get('round') or [''])[0]
            _f = os.path.join(_LAB_DIR, 'journal', 'round_%s.md' % _r.zfill(4)) if _r else None
            if _f and os.path.isfile(_f):
                with open(_f, encoding='utf-8') as _fh:
                    handler._send_json({'ok': True, 'content': _fh.read()})
            else:
                _files = sorted(glob.glob(os.path.join(_LAB_DIR, 'journal', 'round_*.md')))
                handler._send_json({'ok': True, 'rounds': [os.path.basename(x) for x in _files]})
    except Exception as e:
        handler._send_json({'ok': False, 'error': str(e)}, 500)
    return True
