# -*- coding: utf-8 -*-
"""
remote_access_proxy.py —— 远程访问 token 鉴权反代（作战计划③，alpha 2026-11-28）
零依赖纯标准库，独立脚本不碰 server/ 核心。

用法：
    python scripts/remote_access_proxy.py [--port 8631] [--upstream 127.0.0.1:8630] [--lan]

- token 文件落 private/keys/remote_access_token.txt（600 意图权限），无则自动生成 secrets.token_urlsafe(32)。
- 校验方式：?token=xxx 或 Authorization: Bearer xxx（二选一，均支持）。
- 无 token / 错 token → 401 JSON（不回显服务器内部信息）。
- 校验通过后原样透传 HTTP(S) 到 upstream，保留 method/headers/body/query。
- 默认只绑 127.0.0.1（本机自测安全）；要给局域网/手机访问必须显式 --lan。
- 防开放代理（SSRF）：只代理到固定 upstream，忽略客户端传入的任何目标地址。
- WebSocket 不在本脚本范围（如需后续课题另行扩展）。

审计要点：
- token 比较用 hmac.compare_digest（防时序侧信道）。
- 不落日志 token 明文。
"""
import argparse
import hmac
import http.client
import os
import secrets
import socketserver
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PROJ_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN_PATH = os.path.join(PROJ_ROOT, "private", "keys", "remote_access_token.txt")

# ---- token 管理 ----

def load_or_create_token() -> str:
    if os.path.isfile(TOKEN_PATH):
        with open(TOKEN_PATH, "r", encoding="utf-8") as f:
            tok = f.read().strip()
        if tok:
            return tok
    tok = secrets.token_urlsafe(32)
    os.makedirs(os.path.dirname(TOKEN_PATH), exist_ok=True)
    with open(TOKEN_PATH, "w", encoding="utf-8") as f:
        f.write(tok)
    try:  # Windows 下 chmod 无 POSIX 语义，失败不影响
        os.chmod(TOKEN_PATH, 0o600)
    except OSError:
        pass
    return tok


def _extract_token(handler) -> str:
    q = urllib.parse.parse_qs(urllib.parse.urlparse(handler.path).query)
    tok = (q.get("token") or [""])[0]
    if not tok:
        auth = handler.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            tok = auth[7:].strip()
    return tok


def _strip_auth(path_qs: str) -> str:
    """从 URL 里剥掉 ?token= 再转发，避免 token 泄漏进上游日志。"""
    u = urllib.parse.urlparse(path_qs)
    q = urllib.parse.parse_qsl(u.query, keep_blank_values=True)
    q = [(k, v) for k, v in q if k != "token"]
    return urllib.parse.urlunparse((u.scheme, u.netloc, u.path, u.params, urllib.parse.urlencode(q), u.fragment))


class ProxyHandler(BaseHTTPRequestHandler):
    upstream_host = "127.0.0.1"
    upstream_port = 8630
    access_token = ""
    protocol_version = "HTTP/1.1"
    server_version = "ZFRemoteGate/1.0"

    # 静音默认访问日志（不打印 token / 不刷屏）
    def log_message(self, fmt, *args):
        pass

    def _deny(self, code=401, why="unauthorized"):
        body = ('{"ok":false,"error":"%s"}' % why).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):    self._proxy()
    def do_POST(self):   self._proxy()
    def do_PUT(self):    self._proxy()
    def do_DELETE(self): self._proxy()
    def do_PATCH(self):  self._proxy()
    def do_HEAD(self):   self._proxy()
    def do_OPTIONS(self): self._proxy()

    def _proxy(self):
        tok = _extract_token(self)
        if not tok or not hmac.compare_digest(tok, self.access_token):
            self._deny(401, "unauthorized")
            return
        # 挑 path 里 ?token= 剥掉再透传；Bearer 头原样带走
        fwd = _strip_auth(self.path)
        conn_cls = http.client.HTTPSConnection if getattr(self.server, "upstream_https", False) else http.client.HTTPConnection
        try:
            conn = conn_cls(self.upstream_host, self.upstream_port, timeout=30)
            # 原样转发头（去掉 hop-by-hop）
            headers = {}
            for k, v in self.headers.items():
                if k.lower() in ("host", "connection", "keep-alive", "proxy-authenticate",
                                 "proxy-authorization", "te", "trailers", "transfer-encoding", "upgrade"):
                    continue
                headers[k] = v
            headers.setdefault("Host", "%s:%d" % (self.upstream_host, self.upstream_port))
            body = None
            length = self.headers.get("Content-Length")
            if length:
                body = self.rfile.read(int(length))
            conn.request(self.command, fwd, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            self.send_response(resp.status, resp.reason)
            for k, v in resp.getheaders():
                if k.lower() in ("connection", "keep-alive", "transfer-encoding", "content-length"):
                    continue
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD" and data:
                self.wfile.write(data)
        except (ConnectionError, TimeoutError, OSError) as e:
            self._deny(502, "upstream unreachable: %s" % type(e).__name__)
        finally:
            try:
                conn.close()
            except Exception:
                pass


class GateServer(ThreadingHTTPServer):
    daemon_threads = True


def main():
    ap = argparse.ArgumentParser(description="ZF remote access auth-gated reverse proxy")
    ap.add_argument("--port", type=int, default=8631, help="代理监听端口（默认 8631）")
    ap.add_argument("--upstream", default="127.0.0.1:8630", help="上游 zf 服务地址")
    ap.add_argument("--lan", action="store_true", help="对局域网开放（默认仅 127.0.0.1）")
    ap.add_argument("--print-token", action="store_true", help="启动时打印 token（仅本机调试）")
    args = ap.parse_args()

    token = load_or_create_token()
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    up_host, _, up_port = args.upstream.rpartition(":")
    if not up_host:
        up_host, up_port = "127.0.0.1", args.upstream

    ProxyHandler.access_token = token
    ProxyHandler.upstream_host = up_host
    ProxyHandler.upstream_port = int(up_port)

    srv = GateServer((host, args.port), ProxyHandler)
    srv.upstream_https = up_port == "443"
    print("[remote-gate] listening on http://%s:%d -> upstream %s:%s" % (host, args.port, up_host, up_port))
    print("[remote-gate] bind=%s (lan=%s)" % (host, args.lan))
    print("[remote-gate] token file: %s" % TOKEN_PATH)
    if args.print_token:
        print("[remote-gate] token: %s" % token)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[remote-gate] bye")


if __name__ == "__main__":
    main()
