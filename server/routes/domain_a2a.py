#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
domain_a2a.py — A2A 协议 HTTP 路由薄壳 · 2026-12-06 扩展生态与标准攻坚 bravo 车道

职责（薄壳，零业务逻辑）：
  GET  /.well-known/agent-card.json → 标准 AgentCard（A2A v0.3 §8.2 发现）
  GET  /a2a/agent-card.json         → 同上（well-known 点号路径部分网关不转发时的备用路径）
  POST /a2a/rpc                     → JSON-RPC 2.0 入口（message/send 等九方法）
全部逻辑在 server/a2a_server.py（纯逻辑核心，tests/test_a2a.py 单测覆盖）。
"""
import a2a_server as _a2a
from routes.dispatcher import route_get, route_post

_service_singleton = None
_service_lock = __import__("threading").Lock()


def _svc():
    """进程级单例 A2AService（懒构建，线程安全）。"""
    global _service_singleton
    with _service_lock:
        if _service_singleton is None:
            _service_singleton = _a2a.A2AService()
        return _service_singleton


def _base_url(handler):
    """从请求 Host 头推导对外可达 base URL（A2A 卡 url 字段要求绝对地址）。"""
    host = (handler.headers.get("Host") or "").strip() or "127.0.0.1"
    return "http://%s" % host


@route_get(["/.well-known/agent-card.json", "/a2a/agent-card.json"])
def _h_a2a_card(self, path, parsed):
    try:
        card = _a2a.build_agent_card(_base_url(self))
        self._send_json(card)
    except Exception as e:
        self._send_json({"ok": False, "err": str(e)}, 500)
    return


@route_post("/a2a/rpc")
def _h_a2a_rpc(self, path, parsed):
    try:
        n = int(self.headers.get("Content-Length") or 0)
        # 【协议类型安全 2026-12-06 alpha】缓存回退：do_POST._drain_body 已把流
        # 读走并缓存（_cached_raw_body/_body_consumed），keep-alive 下再裸读
        # rfile 会永久阻塞（external_router.py 2026-11-23 同款先例）。
        body = getattr(self, "_cached_raw_body", None) \
            if getattr(self, "_body_consumed", False) else None
        if not isinstance(body, bytes):
            body = self.rfile.read(n) if n > 0 else b"{}"
        status, resp = _a2a.handle_jsonrpc(body, _svc())
        self._send_json(resp, status)
    except Exception as e:
        self._send_json({"jsonrpc": "2.0", "id": None,
                         "error": {"code": -32603, "message": "Internal error: %s" % type(e).__name__}}, 500)
    return


@route_get("/api/protocol/schemas")
def _h_protocol_schemas(self, path, parsed):
    """【协议统一 schema 2026-12-06 alpha】JSON Schema 单一真源导出端点。

    GET /api/protocol/schemas            → {ok, protocol_version, schemas: {kind: schema}}
    GET /api/protocol/schemas?kind=xxx   → 单个协议对象的 Draft 2020-12 schema
    供前端表单生成 / 外部 SDK / 插件开发 Lint 使用。
    防御式解析：query 直接从 self.path 取（不依赖 dispatcher parsed 内部结构）。
    """
    try:
        import protocol_schemas as _ps
        from urllib.parse import urlsplit, parse_qs
        kind = ""
        try:
            q = parse_qs(urlsplit(self.path).query)
            kind = (q.get("kind") or [""])[0].strip()
        except Exception:
            kind = ""
        if kind:
            sch = _ps.json_schema(kind)
            if "error" in sch:
                self._send_json({"ok": False, "err": sch["error"]}, 404)
            else:
                self._send_json({"ok": True, "protocol_version": _ps.ZF_PROTOCOL_VERSION,
                                 "kind": kind, "schema": sch})
            return
        _api_schemas = {}
        try:
            import protocol_api_routes as _par
            _api_schemas = _par.api_route_json_schemas()
        except Exception:
            _api_schemas = {}  # 导出失败不拖垮协议浏览器主响应
        self._send_json({"ok": True,
                         "protocol_version": _ps.ZF_PROTOCOL_VERSION,
                         "a2a_protocol_version": _ps.A2A_PROTOCOL_VERSION,
                         "schemas": _ps.all_json_schemas(),
                         "api_routes": _api_schemas})
    except Exception as e:
        self._send_json({"ok": False, "err": str(e)[:200]}, 500)
    return
