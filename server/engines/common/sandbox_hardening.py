# -*- coding: utf-8 -*-
"""sandbox_hardening.py - OS 沙箱加固·第二层（bravo 2026-12-06，组 collab_1796518631898_5d9d）

定位（与既有设施的关系，防重复造轮子）
------------------------------------
M1.0 已实测选型 AppContainer（docs/沙箱技术验证-M1.0-20261124.md）：AC 档由
engines/common/sandbox.py 落地（alpha 车道）；写保护 ACL 由 util_acl.py 落地（M1.6）。
本模块补的是 M1.0 报告明确遗留的两块：

1.【强制出网代理】"网络走强制代理"的 OS 级收口：
   AppContainer 断外网后，靠回环豁免只通本机——此时子进程的一切出网必须走本机
   代理。本模块起一个只绑 127.0.0.1 的正向代理（HTTP/HTTPS CONNECT），
   每一条出网请求（GET/POST absolute-URI、CONNECT 目标）在放行前过
   util_http.gate()（kill_switch → 能力策略 → egress_gate 敏感扫描，闸语义
   零漂移），被闸即 403。子进程 env 注入 HTTP_PROXY/HTTPS_PROXY 后，
   curl/git/pip/node/requests/urllib 等语言无关地全部被迫经闸出网——
   对标 Claude Code proxy sandboxing / E2B egress proxy 的世界级形态。
   局限（如实记录）：CONNECT 隧道建立后为 socket 直通（TLS 内内容不检视，
   MITM 需证书体系，列入 M2）；GET/POST 明文出网逐步可切 broker 物理隔离。

2.【启动链 ACL 布防】util_acl.ensure() 此前只在 run_checks 测试链被调用，
   生产启动链无人布置。本模块在服务启动后台线程幂等 ensure（fail-open：
   ACL 布置失败不阻塞业务，记日志留痕——它对正常会话无影响，只是少一层
   OS 级写保护；AC 档启用时 sandbox.py 侧会 fail-closed 复检）。

用法
----
    from engines.common import sandbox_hardening as sh
    sh.startup_hardening()          # 启动链后台线程：拉代理 + ACL 布防（幂等）
    sh.egress_proxy_env()           # {'HTTP_PROXY':…,'HTTPS_PROXY':…,'NO_PROXY':…} 或 {}
    sh.proxy_status()               # 诊断：代理端口/闸统计/ACL 状态

环境开关
--------
    ZF_EGRESS_PROXY=1/on     强制拉起（默认：仅沙箱档 job/docker/ac 自动拉起；
                             off 档不拉——宿主与子进程共享网络面，代理无隔离意义）
    ZF_EGRESS_PROXY=0/off    禁用（不拉代理、env 注入返回空）
    ZF_EGRESS_PROXY_LOOPBACK_PORTS=8630,8000-8999
                             回环目标端口白名单（默认空=回环目标一律拒绝经代理）

零第三方依赖；代理线程全部 daemon 化，不阻塞关停。
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import os
import socket
import socketserver
import ssl
import sys
import threading
import urllib.parse

_IS_NT = (os.name == 'nt')
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.append(_HERE)   # 尾插防劫持（与 util_http 同口径）

# ---------------------------------------------------------------- 环境开关

def _flag(name, default):
    v = (os.environ.get(name) or '').strip().lower()
    if v in ('0', 'off', 'false', 'no'):
        return False
    if v in ('1', 'on', 'true', 'yes'):
        return True
    return default


def _sandbox_on():
    """当前是否处于任一沙箱档（job/docker/ac）。读档失败按未启用（不影响显式开关）。"""
    try:
        from engines.common.sandbox import sandbox_mode
        return (sandbox_mode() or 'off') != 'off'
    except Exception:
        return False


def _proxy_enabled():
    """代理是否应拉起：显式开关 > 仅沙箱档自动 > 关。

    （2026-12-06 bravo 加固：旧默认 `_IS_NT` 即 Windows 全量拉起，与本模块头
    文档「仅沙箱档自动」不符——off 档宿主与子进程共享网络面，代理无隔离意义
    反而多开一个本机监听面。代码对齐文档：默认只在 job/docker/ac 档拉起。）"""
    return _flag('ZF_EGRESS_PROXY', _IS_NT and _sandbox_on())

# ---------------------------------------------------------------- 闸门接入

_gate_stats = {'allow': 0, 'blocked': 0, 'err': 0}
_stats_lock = threading.Lock()

# 私网/链路本地段：沙箱子进程不得借代理探测内网或云元数据端点（SSRF 借道面）
# 逃生口：ZF_EGRESS_PROXY_ALLOW_PRIVATE=1（用户显式信任内网场景）

# 请求体/响应体封顶（与 broker 16MB 同口径）
_MAX_BODY_BYTES = 16 * 1024 * 1024
_MAX_RESP_BYTES = 16 * 1024 * 1024
# CONNECT 隧道空闲超时秒数（防沙箱子进程遗留僵尸隧道占线程）
_TUNNEL_IDLE_TIMEOUT = 120

# 上游 TLS：系统默认校验上下文（不降级、不跳过证书校验）
_SSL_CTX = ssl.create_default_context()


def _load_private_nets():
    import ipaddress
    return tuple(ipaddress.ip_network(c) for c in (
        '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16',
        '169.254.0.0/16', 'fe80::/10', 'fc00::/7'))


_PRIVATE_NETS = _load_private_nets()


def _check_and_resolve(host):
    """DNS pinning 前半：把 host 解析成 IP 列表并逐个安全审查（世界级 SSRF 防线）。

    防 DNS-rebinding TOCTOU（Chromium net-jail / OWASP SSRF 防范清单同款）：
    解析结果交由连接侧使用，连接侧只连已验证 IP、全程不再第二次解析——
    「T1 解析返回公网 IP 过检 → T2 连接时 DNS 换答案指向内网/169.254.169.254」
    的 rebinding 攻击由此失效。

    返回 (ip_list, None)=通过；([], 拒绝原因)=违规/失败（fail-closed）。
    逃生口 ZF_EGRESS_PROXY_ALLOW_PRIVATE=1（用户显式信任内网场景）。
    127.0.0.1/::1/localhost 不做私网审查（本机服务合法），但连接侧须另过
    回环端口白名单（ZF_EGRESS_PROXY_LOOPBACK_PORTS，默认空=全拒）。"""
    try:
        if _flag('ZF_EGRESS_PROXY_ALLOW_PRIVATE', False):
            infos = socket.getaddrinfo(host, None)
            return [i[4][0] for i in infos], None
        h = (host or '').strip('[]').lower()
        if h in ('127.0.0.1', '::1', 'localhost'):
            return ['127.0.0.1' if h == 'localhost' else h], None
        out = []
        for i in socket.getaddrinfo(h, None):
            try:
                a = ipaddress.ip_address(i[4][0])
            except ValueError:
                return [], '解析结果非 IP（fail-closed）: %r' % (i[4][0],)
            if a.is_loopback:
                out.append(str(a))
                continue
            for net in _PRIVATE_NETS:
                if a in net:
                    return [], ('私网/链路本地地址禁止借代理出网（SSRF 防线）: '
                                '%s -> %s' % (host, a))
            if a.is_private or a.is_link_local or a.is_reserved \
                    or a.is_multicast or a.is_unspecified:
                return [], '非公网地址拒绝（SSRF 防线）: %s -> %s' % (host, a)
            out.append(str(a))
        if not out:
            return [], '解析为空（fail-closed）'
        return out, None
    except Exception as e:
        return [], 'DNS 解析失败（fail-closed）: %s: %r' % (host, e)


def _loopback_port_ok(port):
    """回环目标端口白名单（opt-in）。ZF_EGRESS_PROXY_LOOPBACK_PORTS='8630,8000-8999'。
    默认空=回环目标经代理一律拒绝——防沙箱子进程经代理自由探测本机其他服务
    （数据库/管理面板/本代理自身）。公网目标不受此限。"""
    spec = (os.environ.get('ZF_EGRESS_PROXY_LOOPBACK_PORTS') or '').strip()
    if not spec:
        return False
    for seg in spec.replace('，', ',').split(','):
        seg = seg.strip()
        if seg.isdigit() and int(seg) == port:
            return True
        if '-' in seg:
            try:
                lo, hi = seg.split('-', 1)
                if int(lo) <= port <= int(hi):
                    return True
            except ValueError:
                continue
    return False


def _gate(url):
    """过全系统唯一出网收口 util_http.gate。返回 why（None=放行）。
    闸模块缺失时 fail-closed（代理是授权类设施：闸不可用即拒绝出网）。"""
    try:
        import util_http
        return util_http.gate(url, actor='sandbox_egress_proxy', channel='net')
    except Exception as _e:
        with _stats_lock:
            _gate_stats['err'] += 1
        return 'egress 闸不可用，fail-closed 拒绝: %r' % (_e,)


def _stat(ok):
    with _stats_lock:
        _gate_stats['allow' if ok else 'blocked'] += 1

# ---------------------------------------------------------------- 正向代理

_HOP_HEADERS = {'proxy-connection', 'proxy-authorization', 'proxy-authenticate',
                'connection', 'keep-alive', 'te', 'trailers', 'upgrade'}


class _ProxyHandler:
    """混入 BaseHTTPRequestHandler 的处理逻辑（独立成类便于测试）。"""

    server_version = 'ZFSandboxEgressProxy/1.0'

    def _blocked(self, why):
        body = json.dumps({'blocked': True, 'why': str(why)[:300]},
                          ensure_ascii=False).encode('utf-8')
        self.send_response(403)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _do_forward(self):
        # absolute-URI（正向代理形态）：整条 URL 过闸 → 已验证 IP 直连（DNS pinning）
        url = self.path
        try:
            parts = urllib.parse.urlsplit(url)
            host = (parts.hostname or '').lower()
            port = parts.port or (443 if parts.scheme == 'https' else 80)
        except Exception:
            host, port = '', 0
        if not host:
            _stat(False)
            return self._blocked('无法从请求行解析目标主机: %r' % (url[:200],))
        addrs, why = _check_and_resolve(host)
        if why:
            _stat(False)
            return self._blocked(why)
        try:
            is_loop = any(ipaddress.ip_address(a).is_loopback for a in addrs)
        except ValueError:
            is_loop = False
        if is_loop and not _loopback_port_ok(port):
            _stat(False)
            return self._blocked('回环目标端口不在白名单（ZF_EGRESS_PROXY_LOOPBACK_PORTS）: %s:%d' % (host, port))
        why = _gate(url)
        if why:
            _stat(False)
            return self._blocked(why)
        _stat(True)
        # Host 从请求行 URL 派生（防 Host 头伪造绕闸/串 vhost）；hop-by-hop 头与
        # 代理凭证仍滤除（代理不向上游转发 proxy-authorization）
        headers = {k: v for k, v in self.headers.items()
                   if k.lower() not in _HOP_HEADERS
                   and k.lower() not in ('host', 'content-length')}
        if (self.headers.get('Transfer-Encoding') or '').strip().lower() == 'chunked':
            return self._blocked('不支持 chunked 请求体（请用 Content-Length）')
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            return self._blocked('Content-Length 非法')
        if length > _MAX_BODY_BYTES:
            return self._blocked('请求体超限（%d > %d）' % (length, _MAX_BODY_BYTES))
        data = self.rfile.read(length) if length > 0 else None
        path = parts.path or '/'
        if parts.query:
            path += '?' + parts.query
        last_err = None
        for ip in addrs:   # 只连已验证 IP：全链路不再二次解析 DNS
            conn = None
            try:
                if (parts.scheme or 'http') == 'https':
                    # TLS：TCP 连已验证 IP，证书/SNI 仍按原域名校验（防证书主机名失配）
                    raw = socket.create_connection((ip, port), timeout=120)
                    tls = _SSL_CTX.wrap_socket(raw, server_hostname=host)
                    conn = http.client.HTTPConnection(host, port, timeout=120)
                    conn.sock = tls   # 接管已验证 socket，connect() 不再被调用
                else:
                    conn = http.client.HTTPConnection(ip, port, timeout=120)
                conn.putrequest(self.command, path,
                                skip_host=True, skip_accept_encoding=True)
                conn.putheader('Host',
                               host if port in (80, 443) else '%s:%d' % (host, port))
                for k, v in headers.items():
                    conn.putheader(k, v)
                if data is not None:
                    conn.putheader('Content-Length', str(len(data)))
                conn.endheaders(data)   # message_body 位置参数（无 body 传 None）
                resp = conn.getresponse()
                payload = resp.read(_MAX_RESP_BYTES)   # 16MB 封顶（与 broker 同口径）
                self.send_response(resp.status)
                ct = resp.headers.get('Content-Type')
                if ct:
                    self.send_header('Content-Type', ct)
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
                return
            except (OSError, http.client.HTTPException) as e:
                last_err = e   # happy-eyeballs 式：依次试下一已验证 IP
            finally:
                try:
                    if conn is not None:
                        conn.close()
                except Exception:
                    pass
        self._blocked('上游请求失败: %r' % (last_err,))

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PATCH = _do_forward

    def do_CONNECT(self):
        # CONNECT host:port → 过闸+已验证 IP 直连（DNS pinning）→ 双向隧道
        # （隧道建立后 TLS 内容不检视，见模块头局限；MITM 证书体系属 M2）
        try:
            host, port_s = self.path.rsplit(':', 1)
            port = int(port_s)
        except (ValueError, AttributeError):
            return self._blocked('CONNECT 请求行格式非法: %r' % (self.path[:200],))
        host = host.strip('[]').lower()
        if not (0 < port < 65536):
            return self._blocked('CONNECT 端口越界: %d' % port)
        addrs, why = _check_and_resolve(host)
        if why:
            _stat(False)
            return self._blocked(why)
        try:
            is_loop = any(ipaddress.ip_address(a).is_loopback for a in addrs)
        except ValueError:
            is_loop = False
        if is_loop and not _loopback_port_ok(port):
            _stat(False)
            return self._blocked('回环目标端口不在白名单（ZF_EGRESS_PROXY_LOOPBACK_PORTS）: %s:%d' % (host, port))
        why = _gate('https://%s/' % host)
        if why:
            _stat(False)
            return self._blocked(why)
        _stat(True)
        remote = None
        last = None
        for ip in addrs:   # 只连已验证 IP：防 rebinding 二次解析借道
            try:
                remote = socket.create_connection((ip, port), timeout=15)
                break
            except OSError as e:
                last = e
        if remote is None:
            return self._blocked('隧道目标不可达: %r' % (last,))
        self.send_response(200, 'Connection Established')
        self.end_headers()
        _pump_both(self.connection, remote)
        try:
            remote.close()
        except OSError:
            pass


def _pump_both(a, b):
    """双向泵：两条 daemon 线程互拷字节，任一端断开/空闲超时即收敛。

    （2026-12-06 bravo 加固：recv 挂 120s 空闲超时——旧版无超时，沙箱子进程
    断开后遗留半开隧道会永久占用 ThreadingMixIn 线程，可被用于线程耗尽。）"""
    def _one(src, dst):
        try:
            src.settimeout(_TUNNEL_IDLE_TIMEOUT)
            while True:
                chunk = src.recv(65536)
                if not chunk:
                    break
                dst.sendall(chunk)
        except OSError:
            pass
        finally:
            try:
                dst.shutdown(socket.SHUT_WR)
            except OSError:
                pass
    threading.Thread(target=_one, args=(a, b), daemon=True).start()
    _one(b, a)   # 当前线程跑反方向，避免每连接 2 线程闲置


class _ThreadedProxy(socketserver.ThreadingMixIn, socketserver.TCPServer):
    daemon_threads = True
    allow_reuse_address = True


_proxy_server = None
_proxy_thread = None
_proxy_lock = threading.Lock()


def ensure_proxy():
    """拉起本机正向代理（幂等）。返回 {'ok', 'port'/'err'}。绝不抛异常。"""
    global _proxy_server, _proxy_thread
    if not _proxy_enabled():
        return {'ok': False, 'err': 'ZF_EGRESS_PROXY=off 或非 Windows'}
    with _proxy_lock:
        if _proxy_server is not None:
            return {'ok': True, 'port': _proxy_server.server_address[1]}
        try:
            from http.server import BaseHTTPRequestHandler

            class _H(_ProxyHandler, BaseHTTPRequestHandler):
                def log_message(self, fmt, *args):   # 静默：代理高频，不刷日志
                    pass

            _proxy_server = _ThreadedProxy(('127.0.0.1', 0), _H)
            _proxy_thread = threading.Thread(
                target=_proxy_server.serve_forever,
                name='zf-egress-proxy', daemon=True)
            _proxy_thread.start()
            port = _proxy_server.server_address[1]
            # 两车道汇合点（alpha sandbox_ac.ac_env_patch 契约）：宿主侧公布代理端口，
            # AC 档子进程自动接入强制代理漏斗（setdefault 语义，不覆盖显式值）
            os.environ['ZF_AC_BROKER_PORT'] = str(port)
            try:
                from util_log import get_logger
                get_logger('sandbox_hardening').info(
                    '[沙箱加固] 本机出网代理已拉起 127.0.0.1:%s（全部出网过 util_http.gate）', port)
            except Exception:
                pass
            return {'ok': True, 'port': port}
        except Exception as e:
            _proxy_server = None
            return {'ok': False, 'err': repr(e)}


def proxy_port():
    """当前代理端口（未拉起返回 None）。"""
    if _proxy_server is not None:
        return _proxy_server.server_address[1]
    return None


def egress_proxy_env(extra_no_proxy=''):
    """给沙箱子进程注入的强制代理 env。代理未拉起返回 {}（不假装注入）。
    NO_PROXY 保持本机服务（127.0.0.1/localhost）直连——回环不出机，无泄露面。
    兼容性（2026-12-06）：util_egress_broker 走回环直连，其流量天然在 NO_PROXY
    白名单内；两条出网链路（代理闸/broker 物理隔离）互不干扰，可叠加生效。"""
    port = proxy_port()
    if port is None:
        return {}
    no_proxy = '127.0.0.1,localhost,::1' + (',' + extra_no_proxy if extra_no_proxy else '')
    return {'HTTP_PROXY': 'http://127.0.0.1:%d' % port,
            'HTTPS_PROXY': 'http://127.0.0.1:%d' % port,
            'http_proxy': 'http://127.0.0.1:%d' % port,
            'https_proxy': 'http://127.0.0.1:%d' % port,
            'NO_PROXY': no_proxy,
            'no_proxy': no_proxy}

# ---------------------------------------------------------------- 启动链 ACL

_acl_state = {'done': False, 'ok': None, 'detail': ''}


def _ensure_acl_once():
    """幂等布置 M1.6 写保护 ACL（util_acl.ensure 自带状态签名跳过）。"""
    try:
        import util_acl
        r = util_acl.ensure()
        _acl_state['ok'] = bool(r.get('ok'))
        _acl_state['detail'] = ('applied' if r.get('applied') else
                                ('skipped(签名一致)' if r.get('skipped') else str(r.get('err'))))
    except Exception as e:
        _acl_state['ok'] = False
        _acl_state['detail'] = repr(e)
    _acl_state['done'] = True


_start_lock = threading.Lock()
_start_requested = False


def startup_hardening():
    """启动链挂接点：后台线程拉代理 + ACL 布防。幂等（含并发）、绝不抛异常、不阻塞启动。

    （2026-12-06 bravo：加锁防并发竞态——旧版 check-then-set 无锁，多模块同时
    首调会拉起多个布防线程；下游 ensure_proxy/_ensure_acl_once 虽各自幂等兜底，
    竞态本身可避免。）"""
    global _start_requested
    if _start_requested:
        return
    with _start_lock:
        if _start_requested:
            return
        _start_requested = True

    def _bg():
        try:
            if _proxy_enabled():
                ensure_proxy()
            _ensure_acl_once()
        except Exception:
            pass   # 布防线绝不影响主进程启动

    threading.Thread(target=_bg, name='zf-sandbox-hardening', daemon=True).start()


def proxy_status():
    """诊断：代理/闸统计/ACL 状态/档位。只读诊断，不拉起代理（副作用零）。

    （2026-12-06 bravo 纯化：旧版调 ensure_proxy() 会在诊断时顺手拉起代理，
    诊断查询产生监听面副副作用；现只报实况，需要拉代理请显式 ensure_proxy()。）"""
    try:
        from engines.common.sandbox import sandbox_mode as _sm
        mode = _sm()
    except Exception:
        mode = '?'
    port = proxy_port()
    return {
        'proxy': ({'ok': True, 'port': port} if port is not None
                  else {'ok': False, 'err': '未拉起（显式 ensure_proxy() 启动）'}),
        'proxy_enabled': _proxy_enabled(),
        'gate_stats': dict(_gate_stats),
        'acl': dict(_acl_state),
        'sandbox_mode': mode,
    }
