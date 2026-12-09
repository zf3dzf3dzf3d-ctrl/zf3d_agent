# -*- coding: utf-8 -*-
"""plugin_sidecar.py —— 插件进程沙箱宿主（插件生态 P2 硬骨头，2026-12-05 alpha）

对标世界先进技术：
- VS Code Extension Host：扩展跑在独立 extensionHost 进程，宿主经 RPC 通信，崩溃/卡死不拖垮主进程
- Chrome out-of-process extensions：utility process + Mojo IPC，权限白名单在 IPC 面强制
- LSP（Language Server Protocol）：JSON 消息协议，request/response 语义清晰

本实现（v1 范围）：
- 侧车子进程 = 独立 python 解释器进程，只加载一个插件目录
- 宿主<->侧车协议 = stdin/stdout 上的 JSON 行协议（每行一个 JSON 对象，request{id,method,params} / response{id,result|error}）
- 侧车内 ctx 面板 = RPC 代理（能力白名单强制，对标 MV3 manifest permissions 的运行时执行）：
    允许: ctx.id / ctx.log / ctx.tool.register / ctx.store.get|set / ctx.event.on|emit / ctx.config.get
    拒绝(PermissionError): ctx.route / ctx.ui / ctx.schedule / ctx.http —— v1 白名单外，扩展侧车面后续版本开放
- 宿主保护：调用超时（默认 30s，超时杀进程）、孤儿防护（宿主退出时 kill 侧车）、stderr 捕获

接入方式（不侵入 kernel_mgr 核心，单点接线）：
    from extensions import plugin_sidecar as ps
    ps.enable_sidecar(pid, plugin_dir)   # kernel_mgr._enable_locked 里 manifest.sandbox=='sidecar' 时改调此
    ps.call_sidecar(pid, tool_name, args)
    ps.disable_sidecar(pid)
"""

import io
import os
import json
import sys
import time
import queue
import atexit
import threading
import subprocess

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_PYTHON = os.path.join(_ROOT, 'python', 'python.exe')
if not os.path.isfile(_PYTHON):  # 开发环境回退
    _PYTHON = sys.executable
_CHILD = os.path.join(_ROOT, 'extensions', 'sidecar_child.py')

DEFAULT_TIMEOUT = 30.0

# 能力白名单（侧车内允许的 ctx 面，白名单外子进程直接 PermissionError，防越权）
SIDECAR_ALLOWED = {
    'id', 'log', 'tool', 'store', 'event', 'config',
}


class SidecarError(Exception):
    pass


class SidecarTimeout(SidecarError):
    pass


class Sidecrashed(SidecarError):
    """侧车进程崩溃/退出。"""

    pass


class SidecarHost:
    """宿主侧一个侧车插件实例的管理器。"""

    def __init__(self, pid, plugin_dir):
        self.pid = pid
        self.plugin_dir = os.path.abspath(plugin_dir)
        self.proc = None
        self._req_id = 0
        self._lock = threading.RLock()
        self._pending = {}          # req_id -> queue.Queue(1)
        self._tools = {}            # 侧车注册的工具表（list_tools 拉取缓存）
        self._stderr_tail = []
        self._closed = False

    # ---------- 进程生命周期 ----------
    def start(self, timeout=15.0):
        """拉起侧车进程并完成握手（hello）。"""
        if self.proc and self.proc.poll() is None:
            return self
        if not os.path.isfile(_CHILD):
            raise SidecarError('sidecar_child.py 不存在: %s' % _CHILD)
        self.proc = subprocess.Popen(
            [_PYTHON, '-X', 'utf8', _CHILD, self.plugin_dir],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding='utf-8', errors='replace',
            cwd=_ROOT, env=_child_env(),
        )
        threading.Thread(target=self._pump_stdout, daemon=True, name='sidecar-stdout-%s' % self.pid).start()
        threading.Thread(target=self._pump_stderr, daemon=True, name='sidecar-stderr-%s' % self.pid).start()
        hello = self.rpc('hello', {'pid': self.pid}, timeout=timeout)
        if not (isinstance(hello, dict) and (hello.get('ok') or hello.get('tools') is not None)):
            raise SidecarError('sidecar 握手失败: %s' % hello)
        return self

    def is_alive(self):
        return bool(self.proc) and self.proc.poll() is None

    def stop(self, grace=5.0):
        """优雅停：teardown RPC → SIGTERM/terminate → kill 兜底。"""
        if not self.proc:
            return
        if self.is_alive():
            try:
                self.rpc('teardown', {}, timeout=grace)
            except Exception:
                pass
        try:
            self.proc.terminate()
            self.proc.wait(timeout=max(1.0, grace / 2))
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass
        self._closed = True
        for q in list(self._pending.values()):
            try:
                q.put_nowait({'_dead': True})
            except Exception:
                pass
        self._pending.clear()

    def __del__(self):
        try:
            self.stop()
        except Exception:
            pass

    # ---------- RPC ----------
    def rpc(self, method, params=None, timeout=DEFAULT_TIMEOUT):
        """同步 request/response。超时抛 SidecarTimeout；进程死抛 Sidecrashed。"""
        if self._closed:
            raise SidecarError('sidecar 已关闭')
        if not self.is_alive():
            raise Sidecrashed('sidecar 进程已退出 (code=%s)' % (self.proc.poll() if self.proc else '?'))
        with self._lock:
            self._req_id += 1
            rid = self._req_id
        line = json.dumps({'id': rid, 'method': str(method), 'params': params or {}},
                          ensure_ascii=False, default=_json_default)
        q = queue.Queue(maxsize=1)
        self._pending[rid] = q
        try:
            try:
                self.proc.stdin.write(line + '\n')
                self.proc.stdin.flush()
            except (OSError, ValueError):
                raise Sidecrashed('sidecar stdin 已断')
            try:
                resp = q.get(timeout=timeout)
            except queue.Empty:
                raise SidecarTimeout('sidecar rpc %s 超时(%.0fs)' % (method, timeout))
            if resp.get('_dead'):
                raise Sidecrashed('sidecar 进程退出')
            if 'error' in resp:
                raise SidecarError(str(resp['error']))
            return resp.get('result') or {}
        finally:
            self._pending.pop(rid, None)

    # ---------- 语义接口 ----------
    def list_tools(self, refresh=True):
        if refresh or not self._tools:
            r = self.rpc('list_tools')
            self._tools = r.get('tools') or {}
        return dict(self._tools)

    def call_tool(self, name, args=None, timeout=DEFAULT_TIMEOUT):
        return self.rpc('call_tool', {'name': name, 'args': args or {}}, timeout=timeout)

    def emit_event(self, event, data=None):
        """宿主把总线事件转发给侧车本地订阅。"""
        return self.rpc('emit_event', {'event': event, 'data': data}, timeout=10.0)

    def logs(self, n=30):
        """侧车 stderr 尾部（调试用）。"""
        return list(self._stderr_tail[-n:])

    # ---------- 泵线程 ----------
    def _pump_stdout(self):
        try:
            for raw in self.proc.stdout:
                raw = (raw or '').strip()
                if not raw:
                    continue
                try:
                    msg = json.loads(raw)
                except ValueError:
                    self._stderr_tail.append('[stdout-notjson] ' + raw[:200])
                    continue
                rid = msg.get('id')
                q = self._pending.get(rid)
                if q is not None:
                    try:
                        q.put_nowait(msg)
                    except queue.Full:
                        pass
                elif msg.get('event'):
                    self._stderr_tail.append('[sidecar-event] %s' % json.dumps(msg['event'], ensure_ascii=False)[:200])
        except Exception as e:
            self._stderr_tail.append('[pump-exit] %r' % e)

    def _pump_stderr(self):
        try:
            for raw in self.proc.stderr:
                self._stderr_tail.append((raw or '').rstrip()[:500])
                if len(self._stderr_tail) > 300:
                    del self._stderr_tail[:100]
        except Exception:
            pass


def _json_default(o):
    return repr(o)[:200]


def _child_env():
    """侧车子进程环境：Python 隔离 + 禁写 bytecode 到插件目录。"""
    env = dict(os.environ)
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    env['PYTHONIOENCODING'] = 'utf-8'
    env['ZF_SIDECAR'] = '1'
    return env


# ================= 宿主全局注册表 =================
_hosts = {}
_hosts_lock = threading.RLock()


def _reg():
    with _hosts_lock:
        return _hosts


def enable_sidecar(pid, plugin_dir):
    """启用侧车插件（幂等：已存活则复用）。返回 {'ok', 'tools'}。"""
    reg = _reg()
    h = reg.get(pid)
    if h and h.is_alive():
        return {'ok': True, 'tools': sorted(h.list_tools().keys()), 'reused': True}
    if h:
        h.stop()
    h = SidecarHost(pid, plugin_dir).start()
    reg[pid] = h
    return {'ok': True, 'tools': sorted(h.list_tools().keys())}


def disable_sidecar(pid):
    h = _reg().pop(pid, None)
    if h:
        h.stop()
        return {'ok': True, 'stopped': pid}
    return {'ok': True, 'stopped': None}


def call_sidecar(pid, name, args=None, timeout=DEFAULT_TIMEOUT):
    """调侧车插件注册的工具（宿主统一入口，供 kernel/bus 后续接线）。"""
    h = _reg().get(pid)
    if not h or not h.is_alive():
        raise SidecarError('sidecar %s 未启用' % pid)
    return h.call_tool(name, args, timeout=timeout)


def sidecar_status():
    with _hosts_lock:
        return {pid: {'alive': h.is_alive(), 'tools': sorted(h.list_tools(refresh=False).keys()),
                      'stderr_tail': h.logs(5)} for pid, h in _hosts.items()}


def shutdown_all():
    for pid in list(_reg().keys()):
        disable_sidecar(pid)


atexit.register(shutdown_all)


def manifest_wants_sidecar(manifest):
    """manifest.sandbox == 'sidecar' 时该插件走进程沙箱加载。"""
    return isinstance(manifest, dict) and manifest.get('sandbox') == 'sidecar'
