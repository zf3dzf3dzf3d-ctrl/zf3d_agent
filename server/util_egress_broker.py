# -*- coding: utf-8 -*-
"""util_egress_broker — 出域代理 broker（架构升级 Phase 1：进程隔离出网，2026-12-05）

【为什么要有它】
此前的出域模型是"进程内函数调用 + 事后文本扫描"：智能体代码与守卫住在同一个
Flask 进程里，守卫拦得住"正常代码"，拦不住同进程里的有意绕过。broker 把
「闸门判定」和「真实出网」都搬进独立进程：server 进程只拿到 broker 返回的
结果，本身不再直接发外网——不是"扫文本找违规"，而是"物理上没有直接出网能力"。
这是与 ZCode 类沙箱模型对齐的第一步（能力边界构造，而非事后执法）。

【闸语义零漂移】
broker 进程内不复刻任何守卫逻辑，直接复用全系统唯一出网收口
util_http.gate_and_open()（kill_switch → 能力策略 → egress_gate 敏感扫描 → urlopen，
fix3#P0-11）。闸行为与进程内路径逐字节一致；本模块不 import 任何执法原语，
不进入执法调用方清单（见 tests/test_enforcement_assets.py F1 扫描口径）。

【模式开关】ZF_EGRESS_BROKER（默认空 = 关闭，行为与既往完全一致）：
  空 / 0 / off      不走 broker（现状）
  1 / on / shadow   影子模式：broker 可用则走 broker；不可用自动拉起一次，
                    仍不可用回退进程内路径（可用性优先）
  required          强制模式：只走 broker；不可用直接拒绝（fail-closed）
切到 required 即完成"server 不直接出网"的架构收口——这一步由人工拍板。

【安全设计】
- 只绑 127.0.0.1，外部不可达；令牌经环境变量传给子进程（不落盘、不进日志），
  校验用 hmac.compare_digest 恒时比较
- 运行时文件（默认 system/egress_broker.json）只含 port/pid，不含令牌
- 请求/响应体上限 _MAX_BODY_BYTES（超限拒绝，防大响应顶爆内存）
- 无审批不新增任何"带数据离机"入口：broker 本身就是既有闸门的进程化载体

用法（broker 进程）：
    py server/util_egress_broker.py --serve

用法（server 侧 / 测试侧）：
    import util_egress_broker as b
    b.ensure_broker()                       # 拉起（幂等）
    r = b.fetch_via_broker('https://…')     # {'via_broker': True, 'status': 200, ...}
    b.stop_broker()
"""
import base64
import hmac
import http.client
import io
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
if _SERVER_DIR not in sys.path:
    sys.path.append(_SERVER_DIR)   # 尾插防劫持（与 util_http 同口径）

import util_log

log = util_log.get_logger('egress_broker')

_MAX_BODY_BYTES = 16 * 1024 * 1024     # 请求/响应体上限（16MB）
_BROKER_TIMEOUT = 120                  # broker 单请求硬超时（秒），大于常规业务 timeout
_IDLE_EXIT_SEC = 1800                  # 空闲自退出（30 分钟无任何请求）：server 重启后旧 broker
                                       # 成孤儿（新进程没有它的令牌，也不能去杀活实例），
                                       # 给它自然寿命，自行退出并清理 runtime
_DEFAULT_RUNTIME = os.path.join(os.path.dirname(_SERVER_DIR), 'system', 'egress_broker.json')
_LAST_HIT = time.time()                # 最近一次请求时间（空闲自退出用）


def _runtime_path():
    return os.environ.get('ZF_BROKER_RUNTIME') or _DEFAULT_RUNTIME


def _token():
    return os.environ.get('ZF_BROKER_TOKEN') or ''


def _const_time_eq(a, b):
    return hmac.compare_digest(str(a or '').encode('utf-8'), str(b or '').encode('utf-8'))


# ---------------------------------------------------------------- broker 进程侧

class _RedirectBlocked(Exception):
    """重定向目标被出域闸拦截（携原因，转成 blocked 判定回传客户端）。"""


class _GatedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """重定向逐跳过闸（broker 模式差异化收紧点，Phase 2 2026-12-05）。

    进程内 urlopen 跟随重定向不逐跳过闸（现状口径）；broker 经 install_opener
    注入本处理器：每一跳新 URL 在跟随前再过一次唯一收口 util_http.gate——
    「入口干净、跳板带毒」的经典绕过在 broker 路径被关死。跳板拦截以
    blocked 判定回传（而非 4xx），与入口拦截同语义。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            import util_http
            why = util_http.gate(newurl, actor='egress_broker', channel='net')
        except ImportError:
            why = None   # 闸模块缺失：broker 进程内与 util_http 同口径放行留痕
        if why:
            raise _RedirectBlocked('重定向跳板被出域闸拦截: %s' % why)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _FetchHandler(BaseHTTPRequestHandler):
    """只说 JSON 的极简 handler：/ping 健康检查、/fetch 出网代理、/fetch-stream 流式代理。"""

    server_version = 'ZFEgressBroker/1'
    # HTTP/1.1 必须声明：/fetch-stream 的手工 chunked 分帧只在 1.1 语义下被客户端解码
    # （1.0 下 http.client 忽略 Transfer-Encoding，分帧会裸露到读缓冲）。本 handler 的
    # 全部响应均带 Content-Length（_send_json/send_error）或 chunked（流式），满足 1.1。
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):   # 覆盖默认 stderr 噪声，走统一日志
        log.debug('broker http: ' + (fmt % args))

    def _deny(self, code, err):
        self._send_json({'ok': False, 'err': err}, code)

    def _send_json(self, obj, code=200):
        payload = json.dumps(obj, ensure_ascii=False).encode('utf-8')
        if len(payload) > _MAX_BODY_BYTES:
            self.send_error(413, 'broker response too large')
            return
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def _authed(self):
        tok = _token()
        if not tok:
            return False   # 未配置令牌 = broker 拒绝一切（fail-closed，不该出现）
        return _const_time_eq(self.headers.get('X-ZF-Broker-Token'), tok)

    def do_GET(self):
        globals()['_LAST_HIT'] = time.time()
        if not self._authed():
            self._deny(401, 'broker 令牌缺失或不匹配')
            return
        if self.path == '/ping':
            self._send_json({'ok': True, 'pid': os.getpid()})
            return
        self._deny(404, '未知路径')

    def do_POST(self):
        globals()['_LAST_HIT'] = time.time()
        if not self._authed():
            self._deny(401, 'broker 令牌缺失或不匹配')
            return
        if self.path not in ('/fetch', '/fetch-stream'):
            self._deny(404, '未知路径')
            return
        try:
            n = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            self._deny(400, 'Content-Length 非法')
            return
        if n <= 0 or n > _MAX_BODY_BYTES:
            self._deny(400 if n <= 0 else 413, '请求体为空或超限（上限 %d 字节）' % _MAX_BODY_BYTES)
            return
        try:
            req = json.loads(self.rfile.read(n).decode('utf-8'))
        except (ValueError, UnicodeDecodeError) as e:
            self._deny(400, '请求体不是合法 JSON: %s' % e)
            return
        if self.path == '/fetch-stream':
            # 【Phase 4 流式原型 2026-12-05】闸判定 + 分块转发（SSE 打字机语义由此保留）
            self._do_fetch_stream(req)
        else:
            self._send_json(self._do_fetch(req))

    def _do_fetch(self, req):
        """在 broker 进程内复用唯一出网收口：闸门判定与真实出网都在这里发生。"""
        import util_http
        url = str(req.get('url') or '')
        if not url:
            return {'ok': False, 'err': '缺少 url'}
        try:
            timeout = min(_BROKER_TIMEOUT, max(1.0, float(req.get('timeout') or 30)))
        except (TypeError, ValueError):
            timeout = 30.0
        actor = str(req.get('actor') or 'egress_broker')[:80]
        channel = str(req.get('channel') or 'net')[:20]
        data = base64.b64decode(req['data_b64']) if req.get('data_b64') else None
        extra_headers = req.get('headers') or {}
        try:
            import urllib.request as _ur
            import urllib.error as _ue
            # 【递归死锁修复 2026-12-05】此处绝不可调 gate_and_open（其 client 分支在
            # broker 子进程内会再次 fetch_via_broker：探测到自己 'auth' → required 模式
            # 无回落 → RuntimeError → 500，required 全量出网瘫痪）。改为与 _in_process_
            # fallback 同构：入口闸 util_http.gate + 原生 urlopen（已装逐跳闸 opener）。
            _why = util_http.gate(url, actor=actor, channel=channel)
            if _why:
                return {'ok': False, 'blocked': True, 'status': 0,
                        'reason': '【fix3#P0-11 出域闸拦截】%s' % _why}
            r = _ur.Request(url, data=data)
            for k, v in extra_headers.items():
                r.add_header(str(k)[:100], str(v)[:500])
            if req.get('no_proxy'):
                # 直连语义（模型 API 等）：与 no-proxy opener 同，忽略系统代理
                _opener = _ur.build_opener(_ur.ProxyHandler({}))
                resp = _opener.open(r, timeout=timeout)
            else:
                resp = _ur.urlopen(r, timeout=timeout)
        except ValueError as e:
            # util_http 约定：闸门拦截抛 ValueError → 原样回传判定，不重试
            return {'ok': False, 'blocked': True, 'status': 0, 'reason': str(e)[:300]}
        except _RedirectBlocked as e:
            # 重定向跳板被闸（逐跳过闸）：与入口拦截同语义回传
            return {'ok': False, 'blocked': True, 'status': 0, 'reason': str(e)[:300]}
        except _ue.HTTPError as e:
            # 源站 4xx/5xx：urlopen 语义是抛 HTTPError，按内容回传、由客户端 BrokerResponse
            # 重建同型异常——调用方的既有异常处理路径在两种路径下完全一致
            try:
                ebody = e.read(_MAX_BODY_BYTES + 1)
            except OSError:
                ebody = b''
            return {'ok': True, 'http_error': True, 'status': int(e.code),
                    'reason': str(e.reason)[:200],
                    'headers': {k: v for k, v in (e.headers or {}).items()},
                    'body_b64': base64.b64encode(ebody[:_MAX_BODY_BYTES]).decode('ascii'),
                    'truncated': len(ebody) > _MAX_BODY_BYTES}
        except _ue.URLError as e:
            # 【网络错误同语义回传 2026-12-05】源站连接重置/DNS/超时等网络层失败原先
            # 未捕获 → 子进程崩溃、连接裸断，服务端只见 "Remote end closed"（影子模式
            # 被服务端回落进程内掩盖，required 模式直接瘫痪）。现按 urlopen 语义回传
            # net_error，客户端重建同型 URLError。
            return {'ok': False, 'net_error': True, 'status': 0,
                    'reason': str(e)[:300]}
        except (OSError, http.client.HTTPException) as e:
            # RemoteDisconnected 等裸 HTTPException 不总是包成 URLError（同时继承
            # BadStatusLine），按网络层同口径回传，杜绝子进程未捕获崩溃
            return {'ok': False, 'net_error': True, 'status': 0,
                    'reason': ('%s: %s' % (type(e).__name__, e))[:300]}
        try:
            with resp:
                body = resp.read(_MAX_BODY_BYTES + 1)
            over = len(body) > _MAX_BODY_BYTES
            hdrs = {k: v for k, v in resp.headers.items()} if getattr(resp, 'headers', None) else {}
            return {'ok': True, 'status': int(resp.status if hasattr(resp, 'status') else resp.getcode()),
                    'headers': hdrs, 'body_b64': base64.b64encode(body[:_MAX_BODY_BYTES]).decode('ascii'),
                    'truncated': over}
        except OSError as e:
            return {'ok': False, 'status': 0, 'reason': '读取响应失败: %s' % e}

    def _do_fetch_stream(self, req):
        """【Phase 4 流式原型 2026-12-05】闸判定后分块转发源站响应。

        帧协议：成功 = HTTP 200 + octet-stream + 手工 chunked 分帧（每块前 16 进制
        长度行），末尾 0 终止帧；失败（闸拦/网络层/源站 4xx5xx）= application/json
        单帧（客户端按 Content-Type 区分并重建同型异常）。中途源站断开 = 直接断开
        客户端连接（read 抛错即传输中断语义）。由此 SSE 打字机的增量读取语义在
        broker 路径得以保留（此前 /fetch 整段缓冲会等到响应结束才返回）。"""
        import util_http
        url = str(req.get('url') or '')
        if not url:
            self._send_json({'ok': False, 'err': '缺少 url'})
            return
        try:
            timeout = min(_BROKER_TIMEOUT, max(1.0, float(req.get('timeout') or 30)))
        except (TypeError, ValueError):
            timeout = 30.0
        actor = str(req.get('actor') or 'egress_broker')[:80]
        channel = str(req.get('channel') or 'net')[:20]
        data = base64.b64decode(req['data_b64']) if req.get('data_b64') else None
        extra_headers = req.get('headers') or {}
        try:
            import urllib.request as _ur
            import urllib.error as _ue
            _why = util_http.gate(url, actor=actor, channel=channel)
            if _why:
                self._send_json({'ok': False, 'blocked': True,
                                 'reason': '【fix3#P0-11 出域闸拦截】%s' % _why})
                return
            r = _ur.Request(url, data=data)
            for k, v in extra_headers.items():
                r.add_header(str(k)[:100], str(v)[:500])
            if req.get('no_proxy'):
                # 直连语义：同 _do_fetch
                _opener = _ur.build_opener(_ur.ProxyHandler({}))
                resp = _opener.open(r, timeout=timeout)
            else:
                resp = _ur.urlopen(r, timeout=timeout)
        except ValueError as e:
            self._send_json({'ok': False, 'blocked': True, 'reason': str(e)[:300]})
            return
        except _RedirectBlocked as e:
            self._send_json({'ok': False, 'blocked': True, 'reason': str(e)[:300]})
            return
        except _ue.HTTPError as e:
            self._send_json({'ok': True, 'http_error': True, 'status': int(e.code),
                             'reason': str(e.reason)[:200],
                             'headers': {k: v for k, v in (e.headers or {}).items()},
                             'body_b64': base64.b64encode(b'').decode('ascii')})
            return
        except (OSError, http.client.HTTPException) as e:
            self._send_json({'ok': False, 'net_error': True, 'status': 0,
                             'reason': ('%s: %s' % (type(e).__name__, e))[:300]})
            return
        status = int(resp.status if hasattr(resp, 'status') else resp.getcode())
        _dbg_stream = os.environ.get('ZF_BROKER_DEBUG') == '1'
        _t0 = time.time()
        if _dbg_stream:
            log.info('[stream] 闸过、源站头已到 (%.3fs)', time.time() - _t0)
        self.send_response(200)
        self.send_header('Content-Type', 'application/octet-stream')
        self.send_header('X-ZF-Broker-Status', str(status))
        self.send_header('Transfer-Encoding', 'chunked')
        self.end_headers()
        if _dbg_stream:
            log.info('[stream] 响应头已发客户端 (%.3fs)', time.time() - _t0)
        try:
            with resp:
                _i = 0
                while True:
                    # read1 而非 read：BufferedReader.read(n) 会读满 n 或 EOF 才返回，
                    # 源站保持连接（流式常态）时等于永久阻塞；read1 有数据即返回
                    chunk = resp.read1(8192)
                    if not chunk:
                        if _dbg_stream:
                            log.info('[stream] 源站 EOF (%.3fs)', time.time() - _t0)
                        break
                    _i += 1
                    self.wfile.write(b'%x\r\n' % len(chunk) + chunk + b'\r\n')
                    self.wfile.flush()
                    if _dbg_stream:
                        log.info('[stream] 块%d %dB 已发客户端 (%.3fs)', _i, len(chunk),
                                 time.time() - _t0)
            self.wfile.write(b'0\r\n\r\n')
            if _dbg_stream:
                log.info('[stream] 终止帧已发 (%.3fs)', time.time() - _t0)
        except (OSError, http.client.HTTPException):
            # 源站中途断开：尽力补终止帧后断客户端（read 抛错即传输中断）
            try:
                self.wfile.write(b'0\r\n\r\n')
            except OSError:
                pass


def _serve():
    runtime = _runtime_path()
    if not _token():
        print('[egress-broker] 缺少 ZF_BROKER_TOKEN，拒绝启动（fail-closed）', file=sys.stderr)
        sys.exit(2)
    # 重定向逐跳过闸：注入本进程默认 opener，gate_and_open 内的 urlopen 跟随
    # 重定向时会逐跳过闸（对入口调用流零改动）
    urllib.request.install_opener(urllib.request.build_opener(_GatedRedirectHandler()))
    srv = ThreadingHTTPServer(('127.0.0.1', 0), _FetchHandler)   # 只绑回环，端口内核随机

    def _parent_alive(pid):
        """Windows 下探测父进程是否还活着（不发送信号的零副作用探测）。"""
        try:
            out = subprocess.run(['tasklist', '/FI', 'PID eq %d' % pid, '/NH'],
                                 capture_output=True, text=True, timeout=10,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
            return str(pid) in (out.stdout or '')
        except (OSError, subprocess.SubprocessError):
            return True   # 探测失败按活着处理（误杀活 broker 比留一个孤儿更糟）

    def _lifetime_watch():
        """孤儿自清理双保险：
        ① 父进程死亡（server 重启）：60 秒内自退——required 模式切换的前置条件；
        ② 空闲超时（_IDLE_EXIT_SEC）：父进程探测不可用时的兜底。"""
        parent = os.environ.get('ZF_BROKER_PARENT_PID')
        while True:
            time.sleep(60)
            if parent:
                try:
                    if not _parent_alive(int(parent)):
                        log.info('broker 父进程 %s 已退出，60 秒内自清（孤儿自清理①）', parent)
                        srv.shutdown()
                        return
                except (ValueError, OSError):
                    pass   # 父 PID 非法：退回纯空闲策略
            if time.time() - _LAST_HIT > _IDLE_EXIT_SEC:
                log.info('broker 空闲超过 %d 秒，自退出（孤儿自清理②）', _IDLE_EXIT_SEC)
                srv.shutdown()
                return

    threading.Thread(target=_lifetime_watch, name='broker-lifetime-exit', daemon=True).start()
    port = srv.server_address[1]
    tmp = runtime + '.tmp.%d' % os.getpid()
    os.makedirs(os.path.dirname(runtime), exist_ok=True)
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump({'port': port, 'pid': os.getpid(),
                   'started': time.strftime('%Y-%m-%d %H:%M:%S')}, f)
    os.replace(tmp, runtime)
    log.info('出域 broker 已启动 127.0.0.1:%d（pid %d，runtime %s）', port, os.getpid(), runtime)
    try:
        srv.serve_forever()
    finally:
        try:
            if os.path.exists(runtime):
                with open(runtime, encoding='utf-8') as f:
                    if json.load(f).get('pid') == os.getpid():
                        os.remove(runtime)
        except (OSError, ValueError):
            pass   # 清理失败无害：runtime 里有过期 pid 时客户端会自行拉起新 broker
        log.info('出域 broker 已退出（pid %d）', os.getpid())


# ---------------------------------------------------------------- 客户端侧

_broker_lock = threading.Lock()
_broker_cache = None                   # {'port', 'pid', 'token'} 仅内存，令牌不落盘


def _mode():
    return (os.environ.get('ZF_EGRESS_BROKER') or '').strip().lower()


def _broker_enabled():
    return _mode() not in ('', '0', 'off')


def _runtime_alive(rt):
    """runtime 文件里的 broker 是否真的活着（端口可连 + 令牌对得上才叫活着）。"""
    try:
        with open(rt, encoding='utf-8') as f:
            info = json.load(f)
        return _ping(info.get('port'), _broker_cache.get('token') if _broker_cache else None)
    except (OSError, ValueError):
        return None


def _ping(port, token, timeout=3.0):
    """健康探测。返回 dict=活着；None=端口不通（实例已死）；'auth'=活着但令牌不匹配。"""
    import urllib.request as _ur
    import urllib.error as _ue
    req = _ur.Request('http://127.0.0.1:%d/ping' % int(port))
    req.add_header('X-ZF-Broker-Token', token or '')
    try:
        with _ur.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read(4096).decode('utf-8'))
    except _ue.HTTPError as e:
        if e.code == 401:
            return 'auth'   # 端口活着、令牌不对：他进程实例，不能动它的 runtime
        log.debug('broker ping HTTP %s（port=%s）', e.code, port)
        return None
    except (OSError, ValueError) as e:
        log.debug('broker ping 失败（port=%s）: %s', port, e)
        return None


def ensure_broker():
    """拉起 broker（幂等）。成功返回 {'ok': True, 'port', 'pid'}；失败返回 {'ok': False, 'err'}。"""
    global _broker_cache
    with _broker_lock:
        rt = _runtime_path()
        # 已有健康实例（本进程拉起的）：直接复用
        if _broker_cache and _ping(_broker_cache['port'], _broker_cache['token']):
            return {'ok': True, 'port': _broker_cache['port'], 'pid': _broker_cache['pid']}
        # 别的进程拉起的实例活着，但本进程没有它的令牌 → 无法复用（令牌只经环境传递），
        # 也绝不能动它的 runtime（'auth' 表示端口活着，只是令牌不对）
        try:
            if os.path.exists(rt):
                with open(rt, encoding='utf-8') as f:
                    info = json.load(f)
                probe = _ping(info.get('port'), None)
                if probe is None:
                    os.remove(rt)      # 端口不通：过期 runtime，清掉重拉
                elif probe == 'auth':
                    return {'ok': False, 'err': '已有他进程 broker 在跑但缺令牌'
                                                '（令牌只经环境变量传递，不落盘）'}
        except (OSError, ValueError) as e:
            log.debug('broker runtime 处理: %s', e)
        tok = secrets.token_urlsafe(32)
        env = dict(os.environ)
        env['ZF_BROKER_TOKEN'] = tok
        env['ZF_BROKER_PARENT_PID'] = str(os.getpid())   # 父进程死亡监视（孤儿 60s 自灭）
        try:
            flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            # ZF_BROKER_DEBUG=1 时子进程输出落盘（流式/闸链路取证用；平时 DEVNULL）
            if os.environ.get('ZF_BROKER_DEBUG') == '1':
                dbg_out = open(_runtime_path() + '.debug.log', 'ab')
                p = subprocess.Popen([sys.executable, os.path.abspath(__file__), '--serve'],
                                     env=env, creationflags=flags,
                                     stdout=dbg_out, stderr=subprocess.STDOUT)
            else:
                p = subprocess.Popen([sys.executable, os.path.abspath(__file__), '--serve'],
                                     env=env, creationflags=flags,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError as e:
            return {'ok': False, 'err': '拉起 broker 进程失败: %s' % e}
        # 等子进程绑端口落 runtime（最多 ~8s）；先查退出再等文件，坏路径场景秒速报错
        for _ in range(40):
            time.sleep(0.2)
            if p.poll() is not None:
                return {'ok': False, 'err': 'broker 进程提前退出 rc=%s（看服务日志）' % p.returncode}
            try:
                with open(rt, encoding='utf-8') as f:
                    info = json.load(f)
                if _ping(info.get('port'), tok):
                    _broker_cache = {'port': info['port'], 'pid': info['pid'], 'token': tok}
                    return {'ok': True, 'port': info['port'], 'pid': info['pid']}
            except (OSError, ValueError):
                continue
        try:
            p.terminate()
        except OSError:
            pass
        return {'ok': False, 'err': 'broker 启动超时（8s 内未就绪）'}


def stop_broker():
    """停掉本进程拉起的 broker 并清 runtime（测试/收尾用）。"""
    global _broker_cache
    with _broker_lock:
        if _broker_cache:
            try:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(_broker_cache['pid']), '/F'],
                                   capture_output=True, timeout=10,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
                else:
                    os.kill(_broker_cache['pid'], 15)
            except (OSError, subprocess.SubprocessError) as e:
                log.debug('停 broker: %s', e)
            _broker_cache = None
        try:
            os.remove(_runtime_path())
        except OSError:
            pass
        return {'ok': True}


def _in_process_fallback(url, data, headers, timeout, actor, channel, no_proxy=False):
    """broker 不可用时的进程内兜底：仍走唯一出网收口 util_http，但 allow_broker=False
    防止「回退→又进 broker→又回退」递归环（闸门语义与既往逐字节一致）。
    no_proxy=True 时与 no-proxy opener 同语义：忽略系统代理直连。"""
    import urllib.request as _ur
    import util_http
    r = _ur.Request(url, data=data)
    for k, v in (headers or {}).items():
        r.add_header(str(k)[:100], str(v)[:500])
    if no_proxy:
        # 直连面（模型 API 等）在回退路径保持"忽略系统代理"的原语义
        _opener = _ur.build_opener(_ur.ProxyHandler({}))
        _why = util_http.gate(url, actor=actor, channel=channel)
        if _why:
            raise ValueError('【fix3#P0-11 出域闸拦截】%s' % _why)
        resp = _opener.open(r, timeout=timeout)
    else:
        resp = util_http.gate_and_open(r, timeout=timeout, actor=actor, channel=channel,
                                       allow_broker=False)
    return {'via_broker': False, 'resp': resp}


class BrokerResponse(io.BufferedIOBase):
    """把 broker 返回的字节包装成 urlopen 风格响应：read/status/headers/info/上下文管理。

    4xx/5xx 时按 urlopen 语义抛 HTTPError（调用方的既有异常处理路径不变）。"""

    def __init__(self, url, payload):
        body = base64.b64decode(payload.get('body_b64') or '')
        self.status = int(payload.get('status') or 0)
        self.reason = payload.get('reason') or ''
        self._buf = io.BytesIO(body)
        import email.message
        self.headers = email.message.Message()
        for k, v in (payload.get('headers') or {}).items():
            try:
                self.headers[k] = str(v)
            except (UnicodeEncodeError, ValueError):
                pass
        self.url = url
        if payload.get('http_error'):
            import urllib.error as _ue
            raise _ue.HTTPError(url, self.status, self.reason or 'HTTP Error %d' % self.status,
                                self.headers, io.BytesIO(body))

    def read(self, n=-1):
        return self._buf.read(n)

    def getcode(self):
        return self.status

    def info(self):
        return self.headers

    def getheaders(self):
        return list(self.headers.items())

    def close(self):
        self._buf.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


class BrokerStreamResponse(io.BufferedIOBase):
    """流式路径的增量读 shim：read(N) 透传 chunked 解码后的源站字节，
    status/headers 从 broker 响应头还原。close() 同时回收底层连接。
    【实现注记】流式路径走裸 http.client 而非 urllib——实测 urllib 的响应包装
    在跨 chunk 边界会漏帧尾（framing 泄漏到读缓冲），裸 client 解码正确。"""

    def __init__(self, resp, conn=None):
        self._resp = resp
        self._conn = conn
        self.status = int(resp.headers.get('X-ZF-Broker-Status') or 0)
        self.headers = resp.headers

    def read(self, n=-1):
        # 【防御性实现 2026-12-05】n=-1 时不可直接透传 _resp.read(-1)：HTTP/1.1 keep-alive
        # 下 chunked 解码器在部分边界状态会无限等待（实测挂死）。改为有界 read1 循环——
        # 有数据即返回、EOF（0 终止帧）才收束，语义等价且永不越出本连接状态。
        if n is not None and n < 0:
            parts = []
            while True:
                chunk = self._resp.read1(65536)
                if not chunk:
                    break
                parts.append(chunk)
            return b''.join(parts)
        return self._resp.read(n)

    def getcode(self):
        return self.status

    def info(self):
        return self.headers

    def close(self):
        try:
            self._resp.close()
        finally:
            if self._conn is not None:
                self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def fetch_via_broker(url, *, data=None, headers=None, timeout=30, actor='util_http',
                     channel='net', stream=False, no_proxy=False):
    """按模式出网。返回 dict：
    {'via_broker': True, 'resp': BrokerResponse | BrokerStreamResponse}
    {'via_broker': False, 'resp': <urlopen 原生响应>} 影子回退进程内
    闸门拦截在两种路径下都抛 ValueError（与 util_http 约定一致）；
    stream=True 走分块转发端点（增量读取，SSE 打字机语义保留）；
    no_proxy=True 直连语义（与 no-proxy opener 同：忽略系统代理，模型 API 直连面用）。"""
    mode = _mode()
    if not _broker_enabled():
        return _in_process_fallback(url, data, headers, timeout, actor, channel,
                                    no_proxy=no_proxy)
    st = ensure_broker()
    if not st.get('ok'):
        if mode == 'required':
            # 【异常族归一 2026-12-05】URLError(OSError) 而非 RuntimeError：出网失败在
            # 调用方既有 except 口径里就是 OSError 族（agent_loop 等），可优雅回落
            raise urllib.error.URLError(
                'ZF_EGRESS_BROKER=required 且 broker 不可用，拒绝出网: %s' % st.get('err'))
        log.warning('broker 不可用（%s），回退进程内出网', st.get('err'))
        return _in_process_fallback(url, data, headers, timeout, actor, channel)
    payload = {'url': url, 'timeout': timeout, 'actor': actor, 'channel': channel,
               'no_proxy': bool(no_proxy)}
    if data:
        payload['data_b64'] = base64.b64encode(data).decode('ascii')
    if headers:
        payload['headers'] = {str(k): str(v) for k, v in headers.items()}
    body = json.dumps(payload).encode('utf-8')
    endpoint = '/fetch-stream' if stream else '/fetch'
    hdrs = {'Content-Type': 'application/json', 'X-ZF-Broker-Token': _broker_cache['token']}
    if stream:
        # 【流式客户端走裸 http.client】urllib 响应包装跨 chunk 边界漏帧尾（见 shim 注记）
        conn = http.client.HTTPConnection('127.0.0.1', st['port'], timeout=_BROKER_TIMEOUT)
        try:
            conn.request('POST', endpoint, body=body, headers=hdrs)
            resp = conn.getresponse()
        except (OSError, http.client.HTTPException) as e:
            conn.close()
            if mode == 'required':
                # 异常族归一：URLError(OSError) 与 urlopen 网络失败同族
                raise urllib.error.URLError(
                    'broker 请求失败（required 模式拒绝出网）: %s' % e)
            log.warning('broker 请求失败（%s），回退进程内出网', e)
            return _in_process_fallback(url, data, headers, timeout, actor, channel)
        if 'json' in (resp.getheader('Content-Type') or ''):
            # 错误单帧：按 /fetch 同语义转换后回收连接
            verdict = json.loads(resp.read(_MAX_BODY_BYTES).decode('utf-8'))
            conn.close()
        else:
            return {'via_broker': True, 'resp': BrokerStreamResponse(resp, conn)}
    else:
        import urllib.request as _ur
        req = _ur.Request('http://127.0.0.1:%d%s' % (st['port'], endpoint), data=body,
                          method='POST')
        req.add_header('Content-Type', 'application/json')
        req.add_header('X-ZF-Broker-Token', _broker_cache['token'])
        try:
            resp = _ur.urlopen(req, timeout=_BROKER_TIMEOUT)
        except (OSError, http.client.HTTPException) as e:
            if mode == 'required':
                # 异常族归一：URLError(OSError) 与 urlopen 网络失败同族
                raise urllib.error.URLError(
                    'broker 请求失败（required 模式拒绝出网）: %s' % e)
            log.warning('broker 请求失败（%s），回退进程内出网', e)
            return _in_process_fallback(url, data, headers, timeout, actor, channel)
        with resp:
            verdict = json.loads(resp.read(_MAX_BODY_BYTES).decode('utf-8'))
    if verdict.get('blocked'):
        raise ValueError('【出域闸拦截·broker】%s' % verdict.get('reason'))
    if verdict.get('net_error'):
        # 网络层失败：按 urlopen 原生语义重建 URLError（调用方既有 except 口径不变）
        import urllib.error as _ue
        raise _ue.URLError(verdict.get('reason') or 'broker 网络错误')
    if not verdict.get('ok'):
        raise ValueError('【broker 出网失败】%s' % verdict.get('reason'))
    return {'via_broker': True, 'resp': BrokerResponse(url, verdict)}


if __name__ == '__main__':
    if '--serve' in sys.argv:
        _serve()
    else:
        print('用法: py server/util_egress_broker.py --serve（由 ensure_broker 拉起，勿手工直启）')
        sys.exit(2)
