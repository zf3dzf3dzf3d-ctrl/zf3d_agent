#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
a2a_client.py — A2A 出向客户端 · 2026-12-06 扩展生态与标准攻坚 bravo 车道

职责：本系统作为【客户端】访问远端 A2A 智能体——
  1. discover：GET /.well-known/agent-card.json 拉标准卡（可选同时拉旧版 agent.json 兜底）
  2. send_message：JSON-RPC 2.0 message/send 委托远端任务（同步等完成）
  3. get_task / list_tasks / cancel_task：任务生命周期操作
安全：
  - SSRF 闸：默认拒绝私网/环回之外目标?——不。本系统定位本机多智能体协作，
    主要场景恰是访问 127.0.0.1 局域智能体，故【允许私网】，仅强制 http/https
    scheme + 禁 file/ftp 等危险 scheme + 响应体大小上限 + 超时上限。
  - 不解析 HTML，不做任何 eval；响应一律 json.loads 白名单解析。
  - ZF_A2A_CLIENT_DISABLE=1 时整体禁用（逃生口）。
"""
import json
import os
import socket
import urllib.request
import urllib.error

A2A_TIMEOUT_DEFAULT = 15          # 秒；可用 ZF_A2A_TIMEOUT 覆盖（上限 60）
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


class A2AClientError(Exception):
    def __init__(self, kind, message, data=None):
        super().__init__(message)
        self.kind = kind          # config | scheme | network | http | protocol | timeout | disabled
        self.data = data or {}


def _timeout():
    try:
        return max(1, min(60, int(os.environ.get("ZF_A2A_TIMEOUT") or A2A_TIMEOUT_DEFAULT)))
    except Exception:
        return A2A_TIMEOUT_DEFAULT


def _check_url(url):
    if os.environ.get("ZF_A2A_CLIENT_DISABLE"):
        raise A2AClientError("disabled", "A2A client disabled by ZF_A2A_CLIENT_DISABLE")
    u = str(url or "").strip()
    low = u.lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        raise A2AClientError("scheme", "Only http/https URLs are allowed", data={"url": u[:200]})
    # 基本主机合法性（不解析 HTML，不做 DNS 以外的花活）
    try:
        from urllib.parse import urlparse
        p = urlparse(u)
        if not p.hostname:
            raise ValueError("no hostname")
        socket.getaddrinfo(p.hostname, None)   # 域名解析失败尽早暴露
    except A2AClientError:
        raise
    except Exception as e:
        raise A2AClientError("config", "Invalid A2A target: %s" % type(e).__name__, data={"url": u[:200]})
    return u


def _http_json(url, method="GET", body=None, headers=None):
    """带大小上限与超时的 JSON HTTP。返回 (status, dict)。"""
    url = _check_url(url)
    data = None
    hdrs = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=_timeout()) as resp:
            raw = resp.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise A2AClientError("protocol", "Response exceeds %d bytes" % MAX_RESPONSE_BYTES)
            status = resp.status
    except A2AClientError:
        raise
    except urllib.error.HTTPError as e:
        raise A2AClientError("http", "HTTP %s from %s" % (e.code, url[:120]), data={"status": e.code})
    except urllib.error.URLError as e:
        raise A2AClientError("network", "Network error: %s" % getattr(e, "reason", e), data={"url": url[:120]})
    except socket.timeout:
        raise A2AClientError("timeout", "Timed out after %ss" % _timeout(), data={"url": url[:120]})
    try:
        return status, json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise A2AClientError("protocol", "Response is not valid JSON", data={"url": url[:120]})


# ============================ 发现（§8.2） ============================
def discover(base_url, fetch_legacy=False):
    """拉远端 A2A AgentCard。

    返回 {'ok':True, 'card':{...}, 'url':wellknown_url}；
    404 且 fetch_legacy=True 时尝试旧版 /.well-known/agent.json（标记 legacy:true）。
    """
    base = str(base_url or "").rstrip("/")
    wk = base + "/.well-known/agent-card.json"
    try:
        status, card = _http_json(wk)
        if not isinstance(card, dict) or not card.get("name"):
            raise A2AClientError("protocol", "AgentCard missing required 'name'", data={"url": wk})
        return {"ok": True, "card": card, "url": wk, "legacy": False}
    except A2AClientError as e:
        if e.kind == "http" and e.data.get("status") == 404 and fetch_legacy:
            legacy_url = base + "/.well-known/agent.json"
            status, card = _http_json(legacy_url)
            return {"ok": True, "card": card, "url": legacy_url, "legacy": True}
        raise


# ============================ JSON-RPC 调用 ============================
def _rpc(base_url, method, params, req_id=1):
    base = str(base_url or "").rstrip("/")
    url = base + "/a2a/rpc"
    status, resp = _http_json(url, method="POST", body={
        "jsonrpc": "2.0", "id": req_id, "method": method, "params": params or {},
    })
    if not isinstance(resp, dict):
        raise A2AClientError("protocol", "Non-object JSON-RPC response", data={"url": url})
    if "error" in resp:
        err = resp["error"] or {}
        return {"ok": False, "error": {"code": err.get("code"), "message": err.get("message"),
                                       "data": err.get("data")}}
    return {"ok": True, "result": resp.get("result")}


def send_message(base_url, text, context_id=None, task_id=None, metadata=None):
    """委托远端：message/send（同步同轮完成语义）。"""
    params = {"message": {"role": "user",
                          "parts": [{"kind": "text", "text": str(text or "")},
                                    {"kind": "text", "text": ""}][:1]}}
    # 上面的 [:1] 保险：确保 parts 非空且只含主文本
    if context_id:
        params["contextId"] = context_id
    if task_id:
        params["taskId"] = task_id
    if metadata:
        params["metadata"] = metadata
    return _rpc(base_url, "message/send", params)


def get_task(base_url, task_id):
    return _rpc(base_url, "tasks/get", {"id": task_id})


def list_tasks(base_url, limit=50, page_token=None, context_id=None):
    params = {"limit": limit}
    if page_token:
        params["pageToken"] = page_token
    if context_id:
        params["contextId"] = context_id
    return _rpc(base_url, "tasks/list", params)


def cancel_task(base_url, task_id):
    return _rpc(base_url, "tasks/cancel", {"id": task_id})
