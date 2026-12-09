# -*- coding: utf-8 -*-
"""i内核 API 域（charlie 2026-12-03 用户夜令：图标可见/可用/可派多个）

i-kernel-poc.exe（Rust ITP-0.1 stdio JSON 行协议守护进程）的进程管理器：
  POST /api/ikernel/spawn   {label?}                 -> 拉起一个内核实例（多实例隔离）
  GET  /api/ikernel/list                        -> 全部实例状态（pid/uptime/calls/alive）
  POST /api/ikernel/call    {instance,type,params} -> 向指定实例发 ITP 消息并回传响应（IPC 桥）
  GET  /api/ikernel/tools?instance=              -> 转发 tools/list
  GET  /api/ikernel/health?instance=             -> 转发 health
  POST /api/ikernel/stop    {instance}           -> shutdown 优雅停（超时 kill 兜底）

设计要点：
- 内核 exe 真源：i-kernel-poc/target/release/i-kernel-poc.exe（cargo build --release 产物）
- 每实例一把请求锁：ITP-0.1 P0 串行请求-响应（一写一读），防两请求串帧
- stdin 断开内核自动退出（Rust 端 EOF break），管理器 poll() 判活
- 服务器进程退出时 atexit 兜底收尸，防孤儿内核
"""
import atexit
import json
import os
import subprocess
import threading
import time

from routes.dispatcher import route_get, route_post
from routes._shared import *  # noqa: F401,F403

from util_log import get_logger

log = get_logger('domain_ikernel')

_BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_KERNEL_EXE = os.path.join(_BASE, 'i-kernel-poc', 'target', 'release', 'i-kernel-poc.exe')

_lock = threading.Lock()
_instances = {}  # instance_id -> _KernelHandle
_seq = 0         # spawn 序号（label 默认命名用）

_CALL_TIMEOUT = 10.0   # 单条 ITP 消息往返超时（秒）
MAX_INSTANCES = 16     # 防失控上限


class _KernelHandle:
    """一个内核实例的句柄：进程 + 串行 IO 锁。"""

    def __init__(self, label):
        self.label = label
        self.booted_at = time.time()
        self.io_lock = threading.Lock()
        self.proc = subprocess.Popen(
            [_KERNEL_EXE],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding='utf-8', bufsize=1,
            cwd=_BASE,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0,
        )
        self.instance_id = None  # initialize 握手后回填

    def alive(self):
        return self.proc.poll() is None

    def request(self, msg_type, params=None, timeout=_CALL_TIMEOUT):
        """发一条 ITP-0.1 消息并等响应（串行锁内一写一读）。进程死了抛 RuntimeError。"""
        if not self.alive():
            raise RuntimeError(f'内核实例已退出（exit={self.proc.poll()}）')
        seq_id = f'rq{int(time.time() * 1000)}-{threading.get_ident()}'
        frame = json.dumps({'id': seq_id, 'type': msg_type, 'params': params or {}}, ensure_ascii=False)
        with self.io_lock:
            try:
                self.proc.stdin.write(frame + '\n')
                self.proc.stdin.flush()
            except (OSError, ValueError) as e:
                raise RuntimeError(f'内核 stdin 写入失败（进程可能已死）：{e}')
            deadline = time.time() + timeout
            while time.time() < deadline:
                line = self.proc.stdout.readline()
                if not line:
                    raise RuntimeError('内核 stdout 关闭（进程意外退出）')
                line = line.strip()
                if not line:
                    continue
                try:
                    resp = json.loads(line)
                except ValueError:
                    continue  # 非法帧跳过（内核保证 stdout 只出 JSON 行，此为双保险）
                if resp.get('id') == seq_id:
                    return resp
            raise TimeoutError(f'内核响应超时（>{timeout}s，type={msg_type}）')

    def stop(self):
        """优雅停：shutdown 帧 → 等退出 → kill 兜底。"""
        try:
            if self.alive():
                try:
                    self.request('shutdown', timeout=2.0)
                except Exception:
                    pass
            if self.alive():
                self.proc.kill()
            self.proc.wait(timeout=3)
        except Exception:
            try:
                self.proc.kill()
            except Exception:
                pass


def _cleanup_all():
    """服务器退出兜底收尸，防孤儿内核进程。"""
    with _lock:
        for h in list(_instances.values()):
            try:
                h.stop()
            except Exception:
                pass
        _instances.clear()


atexit.register(_cleanup_all)


def _get(instance):
    with _lock:
        h = _instances.get(str(instance or ''))
    if not h:
        raise KeyError(f'实例不存在：{instance}')
    return h


def _err(handler, e, code):
    handler._send_json({'ok': False, 'error': str(e).replace("'", '')}, code)


@route_post('/api/ikernel/spawn')
def _post_spawn(handler, path, parsed):
    global _seq
    try:
        body = handler._read_json()
    except Exception:
        body = {}
    _jchk = handler._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
    if _jchk:
        return
    _jchk = handler._require_json()  # fix3#83: JSON解析失败直接400，杜绝空参走默认动作
    if _jchk:
        return
    with _lock:
        alive_n = sum(1 for h in _instances.values() if h.alive())
        if alive_n >= MAX_INSTANCES:
            handler._send_json({'ok': False, 'error': f'实例数已达上限 {MAX_INSTANCES}'}, 400)
            return
        _seq += 1
        label = str(body.get('label') or f'内核-{_seq}')
        try:
            h = _KernelHandle(label)
        except Exception as e:
            handler._send_json({'ok': False, 'error': f'内核拉起失败：{e}'}, 500)
            return
        # 握手拿 instance_id（内核侧自生成 ik-<ts>-<pid>）
        try:
            resp = h.request('initialize', {'sessionId': 'manager'}, timeout=5.0)
        except Exception as e:
            try:
                h.stop()
            except Exception:
                pass
            handler._send_json({'ok': False, 'error': f'内核握手失败：{e}'}, 500)
            return
        iid = (resp.get('data') or {}).get('instance_id') or f'ik-unknown-{_seq}'
        h.instance_id = iid
        _instances[iid] = h
    handler._send_json({'ok': True, 'instance': iid, 'label': label,
                        'pid': h.proc.pid, 'data': resp.get('data')})
    return


@route_get('/api/ikernel/list')
def _get_list(handler, path, parsed):
    items = []
    with _lock:
        for iid, h in list(_instances.items()):
            uptime = time.time() - h.booted_at
            calls = None
            alive = h.alive()
            if alive:
                try:
                    r = h.request('health', timeout=3.0)
                    d = r.get('data') or {}
                    calls = d.get('calls')
                    uptime = (d.get('uptime_ms') or 0) / 1000.0
                except Exception:
                    alive = False
            items.append({'instance': iid, 'label': h.label, 'pid': h.proc.pid,
                          'alive': alive, 'uptime_s': round(uptime, 1), 'calls': calls})
    handler._send_json({'ok': True, 'total': len(items), 'instances': items})
    return


@route_post('/api/ikernel/call')
def _post_call(handler, path, parsed):
    try:
        body = handler._read_json()
    except Exception:
        handler._send_json({'ok': False, 'error': '请求体解析失败'}, 400)
        return
    iid = str(body.get('instance') or '')
    msg_type = str(body.get('type') or 'tools/call')
    params = body.get('params') or {}
    try:
        h = _get(iid)
        resp = h.request(msg_type, params)
    except KeyError as e:
        _err(handler, e, 404)
        return
    except TimeoutError as e:
        _err(handler, e, 504)
        return
    except RuntimeError as e:
        _err(handler, e, 502)
        return
    handler._send_json({'ok': True, 'resp': resp})
    return


@route_get('/api/ikernel/tools')
def _get_tools(handler, path, parsed):
    from urllib.parse import parse_qs
    qs = parse_qs(parsed.query or '')
    iid = (qs.get('instance') or [''])[0]
    try:
        h = _get(iid)
        resp = h.request('tools/list')
    except KeyError as e:
        _err(handler, e, 404)
        return
    except Exception as e:
        _err(handler, e, 502)
        return
    handler._send_json({'ok': True, 'resp': resp})
    return


@route_get('/api/ikernel/health')
def _get_health(handler, path, parsed):
    from urllib.parse import parse_qs
    qs = parse_qs(parsed.query or '')
    iid = (qs.get('instance') or [''])[0]
    try:
        h = _get(iid)
        resp = h.request('health')
    except KeyError as e:
        _err(handler, e, 404)
        return
    except Exception as e:
        _err(handler, e, 502)
        return
    handler._send_json({'ok': True, 'resp': resp})
    return


@route_post('/api/ikernel/stop')
def _post_stop(handler, path, parsed):
    try:
        body = handler._read_json()
    except Exception:
        body = {}
    iid = str(body.get('instance') or '')
    with _lock:
        h = _instances.pop(iid, None)
    if not h:
        handler._send_json({'ok': False, 'error': f'实例不存在：{iid}'}, 404)
        return
    h.stop()
    handler._send_json({'ok': True, 'stopped': iid, 'exit': h.proc.poll()})
    return
