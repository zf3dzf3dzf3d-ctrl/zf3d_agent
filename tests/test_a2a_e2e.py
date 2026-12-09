#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""debug_a2a_e2e.py — A2A 三层 E2E（隔离进程，不碰生产 8630，验后即删）。
A 层：dispatcher 注册表含 3 条 A2A 路由；
B 层：桩 handler 直调 domain_a2a 两 handler（真实 HTTP 语义：headers/rfile/_send_json）；
C 层：微型 HTTP 服务 + a2a_client 真实网络往返（discover/message/send/tasks 全生命周期）。"""
import io
import json
import os
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = r"E:\朱峰智能体无限\朱峰智能体无限_6.3.0"
sys.path.insert(0, os.path.join(ROOT, "server"))
os.chdir(os.path.join(ROOT, "server"))

PASS, FAIL = [], []


def ok(cond, name, detail=""):
    (PASS if cond else FAIL).append(name if cond else "%s :: %s" % (name, detail))


# ================= A 层：注册表断言 =================
import routes.domain_a2a  # noqa: F401 触发装饰器注册
import routes.dispatcher as D

all_keys = set()
for attr in dir(D):
    v = getattr(D, attr)
    if isinstance(v, dict):
        for k in v.keys():
            if isinstance(k, str) and ("/" in k or "well" in k.lower()):
                all_keys.add(k)
need = ["/.well-known/agent-card.json", "/a2a/agent-card.json", "/a2a/rpc"]
for p in need:
    ok(any(p == k or p in k or k in p for k in all_keys) or p in all_keys, "注册·" + p,
       "registry keys sample=%s" % sorted(list(all_keys))[:8])
print("[A] 注册表命中检查完成（keys 总数=%d）" % len(all_keys))

# ================= B 层：桩 handler 直调 =================
import a2a_server as A


class StubHandler:
    def __init__(self, body=b"", headers=None):
        self._body = body
        self.headers = headers or {}
        self.sent = []
        self.rfile = io.BytesIO(body)

    def _send_json(self, obj, code=200):
        self.sent.append((code, obj))


host_hdr = {"Host": "127.0.0.1:8721"}

stub = StubHandler(headers=host_hdr)
routes.domain_a2a._h_a2a_card(stub, "/.well-known/agent-card.json", {})
code, card = stub.sent[0]
ok(code == 200 and card.get("protocolVersion") == "0.3" and card.get("url") == "http://127.0.0.1:8721",
   "B层·card handler", json.dumps(card, ensure_ascii=False)[:150])

msg = json.dumps({"jsonrpc": "2.0", "id": "b1", "method": "message/send",
                  "params": {"message": {"role": "user", "parts": [{"kind": "text", "text": "桩测试"}]}}}).encode("utf-8")
stub = StubHandler(body=msg, headers=dict(host_hdr, **{"Content-Length": str(len(msg))}))
routes.domain_a2a._h_a2a_rpc(stub, "/a2a/rpc", {})
code, resp = stub.sent[0]
task = (resp.get("result") or {}).get("task") or {}
ok(code == 200 and task.get("status", {}).get("state") == "completed", "B层·rpc message/send", str(resp)[:150])
ok(((task.get("artifacts") or [{}])[0].get("parts") or [{}])[0].get("text", "").find("桩测试") >= 0,
   "B层·artifact 回显入站文本")

stub = StubHandler(body=b"{{{", headers=dict(host_hdr, **{"Content-Length": 3}))
routes.domain_a2a._h_a2a_rpc(stub, "/a2a/rpc", {})
ok((stub.sent[0][1].get("error") or {}).get("code") == -32700, "B层·坏JSON→-32700")

print("[B] 桩直调完成")

# ================= C 层：client↔server 真实网络往返 =================
import a2a_client as C

svc = A.A2AService()
BASE = "http://127.0.0.1:8722"


class MicroHandler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == "/.well-known/agent-card.json":
            self._send(A.build_agent_card("http://127.0.0.1:8722", registry_card={
                "name": "E2E对端", "version": "6.3.0", "capabilities": ["chat", "tools"]}))
        else:
            self._send({"err": "nf"}, 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        st, resp = A.handle_jsonrpc(self.rfile.read(n), svc)
        self._send(resp, st)


micro = ThreadingHTTPServer(("127.0.0.1", 8722), MicroHandler)
threading.Thread(target=micro.serve_forever, daemon=True).start()

disc = C.discover(BASE)
ok(disc.get("ok") and disc["card"].get("name") == "E2E对端", "C层·client discover", str(disc)[:150])

r = C.send_message(BASE, "客户端委托测试")
ok(r.get("ok"), "C层·client message/send", str(r)[:200])
tid = (r.get("result") or {}).get("task", {}).get("id")

r2 = C.get_task(BASE, tid)
ok(r2.get("ok") and (r2.get("result") or {}).get("id") == tid, "C层·client tasks/get", str(r2)[:150])

r3 = C.list_tasks(BASE, limit=10)
ok(r3.get("ok") and (r3.get("result") or {}).get("total", 0) >= 1, "C层·client tasks/list", str(r3)[:120])

r4 = C.cancel_task(BASE, tid)
ok(not r4.get("ok") and (r4.get("error") or {}).get("code") == A.ERR_TASK_NOT_CANCELABLE,
   "C层·completed任务cancel→-32002（协议错误透传）", str(r4)[:150])

t_work = svc.store.create({"role": "user", "parts": [{"kind": "text", "text": "w"}]})
r5 = C.cancel_task(BASE, t_work["id"])
ok(r5.get("ok") and (r5.get("result") or {}).get("status", {}).get("state") == "canceled",
   "C层·working任务cancel→canceled")

r6 = C.send_message(BASE, "", context_id=None, task_id="ghost-999")
ok(not r6.get("ok") and (r6.get("error") or {}).get("code") == A.ERR_TASK_NOT_FOUND,
   "C层·不存在taskId→-32001")

micro.shutdown()
print("A2A_E2E PASS=%d FAIL=%d" % (len(PASS), len(FAIL)))
for f in FAIL:
    print("  FAIL:", f)
sys.exit(1 if FAIL else 0)
