# -*- coding: utf-8 -*-
"""
server/plugin_sidecar_child.py - sidecar 子进程端（JSON-RPC 一行一 JSON 协议循环）

被父侧以 python -I -S 启动，从 stdin 读请求、stdout 写响应。
插件自带 sidecar.py（定义 call(method, params) -> dict）时懒加载；
插件代码崩溃不污染主进程（异常封装成 JSON-RPC error 回传）。
"""

import importlib.util
import json
import os
import sys
import traceback

PLUGIN_DIR = os.environ.get('ZF_SIDECAR_PLUGIN_DIR', os.getcwd())
PLUGIN_ID = os.environ.get('ZF_SIDECAR_PLUGIN_ID', 'unknown')
PROTOCOL = os.environ.get('ZF_SIDECAR_PROTOCOL', 'jsonrpc/1')


def _load_plugin():
    """加载插件 sidecar 入口：<插件目录>/sidecar.py 或 <插件目录>/PY/sidecar.py。"""
    candidates = [
        os.path.join(PLUGIN_DIR, 'sidecar.py'),
        os.path.join(PLUGIN_DIR, 'PY', 'sidecar.py'),
    ]
    path = None
    for cand in candidates:
        if os.path.isfile(cand):
            path = cand
            break
    if not path:
        return None, {'code': 'no_sidecar_entry',
                      'message': 'no sidecar.py in %s (or PY/)' % PLUGIN_DIR}
    try:
        spec = importlib.util.spec_from_file_location('zf_sidecar_plugin', path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod, None
    except Exception as e:
        return None, {'code': 'sidecar_load_error', 'message': str(e)}


def _respond(mid, result):
    data = json.dumps({'id': mid, 'result': result}, ensure_ascii=False)
    sys.stdout.buffer.write((data + '\n').encode('utf-8'))
    sys.stdout.buffer.flush()


def _respond_error(mid, error):
    data = json.dumps({'id': mid, 'error': error}, ensure_ascii=False)
    sys.stdout.buffer.write((data + '\n').encode('utf-8'))
    sys.stdout.buffer.flush()


def main():
    _respond('hello', {'protocol': PROTOCOL, 'plugin': PLUGIN_ID, 'ready': True})
    mod = None
    loaded = False
    while True:
        try:
            line = sys.stdin.buffer.readline()
            if not line:
                break
            req = json.loads(line.decode('utf-8', errors='replace'))
        except Exception as e:
            _respond_error('parse', {'code': 'bad_request', 'message': str(e)})
            continue
        mid = req.get('id', '')
        method = req.get('method', '')
        if method == 'shutdown':
            _respond(mid, {'bye': True})
            break
        if method == 'ping':
            _respond(mid, {'pong': True, 'loaded': loaded})
            continue
        try:
            if not loaded:
                mod, err = _load_plugin()
                if err:
                    _respond_error(mid, err)
                    continue
                loaded = True
            fn = getattr(mod, 'call', None)
            if not callable(fn):
                _respond_error(mid, {'code': 'no_call',
                                     'message': 'sidecar.py must define call(method, params)'})
                continue
            out = fn(method, req.get('params') or {})
            _respond(mid, out if out is not None else {})
        except Exception as e:
            _respond_error(mid, {'code': 'sidecar_call_error', 'message': str(e),
                                 'traceback': traceback.format_exc(limit=5)})


if __name__ == '__main__':
    main()
