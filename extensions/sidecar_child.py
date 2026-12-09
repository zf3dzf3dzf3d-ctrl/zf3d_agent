# -*- coding: utf-8 -*-
"""sidecar_child.py —— 侧车子进程端（宿主 extensions/plugin_sidecar.py 的对端）。

JSON 行协议：request {id, method, params} / response {id, result} / {id, error} / 事件 {event, data}
白名单 ctx（对标 MV3 manifest permissions 的运行时强制）：id/log/tool/store/event/config；
白名单外（route/ui/schedule/http/kernel）访问即 PermissionError。
"""
import io
import os
import json
import sys
import time
import importlib.util
import threading

_PLUGIN_DIR = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else '.')

ALLOWED = {'id', 'log', 'tool', 'store', 'event', 'config'}

_tools = {}
_tools_callable = {}
_log_buffer = []
_log_lock = threading.Lock()


def _log(msg):
    with _log_lock:
        _log_buffer.append('%s %s' % (time.strftime('%H:%M:%S'), str(msg)[:300]))
        if len(_log_buffer) > 200:
            del _log_buffer[:50]


class _PermError(PermissionError):
    """白名单越界错误：继承内置 PermissionError，插件端 try PermissionError 可捕获。"""


class _LogProxy:
    def info(self, m):
        _log('INFO ' + str(m))

    def warn(self, m):
        _log('WARN ' + str(m))

    def error(self, m):
        _log('ERR ' + str(m))


class _ToolPanel:
    def register(self, tool_def):
        if not isinstance(tool_def, dict) or not tool_def.get('name'):
            raise ValueError('tool_def 必须含 name')
        _tools[tool_def['name']] = {k: v for k, v in tool_def.items() if k != 'exec'}
        _tools_callable[tool_def['name']] = tool_def.get('exec')

    def unregister(self, name):
        _tools.pop(name, None)
        _tools_callable.pop(name, None)


class _StorePanel:
    """v1：插件目录内 .sidecar-store.json 本地持久化（不回传宿主，天然隔离）。"""

    def _path(self):
        return os.path.join(_PLUGIN_DIR, '.sidecar-store.json')

    def get(self, key, default=None):
        try:
            with io.open(self._path(), encoding='utf-8') as f:
                return json.load(f).get(key, default)
        except Exception:
            return default

    def set(self, key, value):
        d = {}
        try:
            with io.open(self._path(), encoding='utf-8') as f:
                d = json.load(f)
        except Exception:
            d = {}
        d[key] = value
        with io.open(self._path(), 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        return True


class _EventPanel:
    """本地订阅表 + 事件回传宿主走 _send。宿主 emit_event 时投递到本地订阅。"""

    def __init__(self):
        self._subs = {}

    def on(self, name, fn):
        self._subs.setdefault(str(name), []).append(fn)

    def emit(self, name, data=None):
        _send({'event': {'name': str(name), 'data': data}})


class _ConfigPanel:
    """只读配置面：读插件目录 config.json（无则空），拒绝任意路径。"""

    def __init__(self):
        self._data = None

    def _load(self):
        if self._data is None:
            try:
                with io.open(os.path.join(_PLUGIN_DIR, 'config.json'), encoding='utf-8') as f:
                    self._data = json.load(f)
            except Exception:
                self._data = {}
        return self._data

    def get(self, key, default=None):
        return self._load().get(key, default)


class SidecarCtx:
    """白名单 ctx 面板。__getattr__ 拦截：白名单外抛 PermissionError。"""

    ALLOWED = ALLOWED

    def __init__(self, pid):
        self.id = pid
        self.log = _LogProxy()
        self.tool = _ToolPanel()
        self.store = _StorePanel()
        self.event = _EventPanel()
        self.config = _ConfigPanel()

    def __getattr__(self, name):
        raise _PermError("sidecar ctx 白名单外: %s（允许: %s）" % (name, ','.join(sorted(ALLOWED))))


ctx = None


def _load_plugin(pid):
    """加载插件 entry.py，调 setup(ctx)。"""
    global ctx
    ctx = SidecarCtx(pid)
    try:
        with io.open(os.path.join(_PLUGIN_DIR, 'manifest.json'), encoding='utf-8-sig') as f:
            manifest = json.load(f)
    except Exception as e:
        raise RuntimeError('manifest 读取失败: %s' % e)
    entry_py = (manifest.get('entry') or {}).get('py') if isinstance(manifest.get('entry'), dict) else None
    if not entry_py:
        raise RuntimeError('manifest 缺 entry.py，非可侧车化插件')
    entry_path = os.path.join(_PLUGIN_DIR, entry_py)
    if not os.path.isfile(entry_path):
        raise RuntimeError('entry 不存在: %s' % entry_py)
    spec = importlib.util.spec_from_file_location('zf_sidecar_plugin_%s' % pid.replace('.', '_'), entry_path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    if hasattr(mod, 'setup'):
        mod.setup(ctx)
    return {'tools': sorted(_tools.keys())}


def _call_tool(name, args):
    fn = _tools_callable.get(name)
    if fn is None:
        raise KeyError('sidecar 无此工具: %s' % name)
    r = fn(args)
    return r if r is not None else {'ok': True}


def _dispatch_event(name, data):
    subs = ctx.event._subs.get(str(name), []) if ctx else []
    for fn in subs:
        try:
            fn(data)
        except Exception as e:
            _log('event-fn-err %r' % e)
    return {'delivered': len(subs)}


def _send(obj):
    try:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False, default=repr) + '\n')
        sys.stdout.flush()
    except Exception:
        pass


def main():
    while True:
        line = sys.stdin.readline()
        if not line:
            break
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        rid = msg.get('id')
        method = msg.get('method')
        params = msg.get('params') or {}
        try:
            if method == 'hello':
                r = _load_plugin(params.get('pid') or 'unknown')
            elif method == 'list_tools':
                r = {'tools': dict(_tools)}
            elif method == 'call_tool':
                r = _call_tool(params.get('name'), params.get('args') or {})
            elif method == 'emit_event':
                r = _dispatch_event(params.get('event'), params.get('data'))
            elif method == 'teardown':
                r = {'ok': True}
            else:
                raise KeyError('未知方法: %s' % method)
            if rid is not None:
                _send({'id': rid, 'result': r})
        except _PermError as e:
            if rid is not None:
                _send({'id': rid, 'error': {'type': 'PermissionError', 'message': str(e)}})
        except Exception as e:
            if rid is not None:
                _send({'id': rid, 'error': {'type': e.__class__.__name__, 'message': str(e)[:500]}})


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        _log('fatal %r' % e)
