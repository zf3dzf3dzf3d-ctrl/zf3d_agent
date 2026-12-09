#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tests/test_a2a.py — A2A 协议实现单测 · 2026-12-06 bravo 车道
覆盖：AgentCard 形状 / message 校验 / 任务生命周期 / JSON-RPC 错误表 / 表裁剪 / 终态续聊 / client scheme 闸
运行：python tests/test_a2a.py  （零第三方依赖，纯断言）
"""
import json
import os
import sys

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "server"))
if _SERVER not in sys.path:
    sys.path.insert(0, _SERVER)

import a2a_server as A          # noqa: E402
import a2a_client as C          # noqa: E402

PASS = []
FAIL = []


def ok(cond, name, detail=""):
    if cond:
        PASS.append(name)
    else:
        FAIL.append("%s :: %s" % (name, detail))


def run_rpc(service, payload, raw=False):
    body = payload if raw else json.dumps(payload).encode("utf-8")
    status, resp = A.handle_jsonrpc(body, service)
    return status, resp


# ---------- 1. AgentCard 形状 ----------
card = A.build_agent_card("http://127.0.0.1:8630/", registry_card={
    "name": "测试智能体", "version": "6.3.0", "host": "127.0.0.1",
    "ports": {"api": 8630}, "capabilities": ["chat", "tools", "discover_agents"],
})
ok(card["protocolVersion"] == "0.3", "card.protocolVersion")
ok(card["name"] == "测试智能体", "card.name")
ok(card["url"] == "http://127.0.0.1:8630", "card.url 尾斜杠剥离")
ok(card["preferredTransport"] == "JSONRPC", "card.preferredTransport")
ok(card["capabilities"]["streaming"] is False, "card.streaming 诚实声明")
ok(card["capabilities"]["pushNotifications"] is False, "card.push 诚实声明")
ok(len(card["skills"]) == 2 and card["skills"][0]["id"] == "zf-core-chat", "card.skills 映射")
ok(isinstance(card["securitySchemes"], dict), "card.securitySchemes")

try:
    A.build_agent_card("")
    ok(False, "card 空base_url应抛", "no raise")
except ValueError:
    ok(True, "card 空base_url应抛")

# ---------- 2. message/send 校验 ----------
svc = A.A2AService()
for name, params in [
    ("缺params", None),
    ("缺message", {}),
    ("message非dict", {"message": "x"}),
    ("坏role", {"message": {"role": "admin", "parts": [{"kind": "text", "text": "a"}]}}),
    ("空parts", {"message": {"role": "user", "parts": []}}),
    ("part缺kind", {"message": {"role": "user", "parts": [{"text": "a"}]}}),
]:
    st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 1, "method": "message/send",
                             "params": params if params is not None else {}})
    err = resp.get("error") or {}
    ok(err.get("code") == A.ERR_INVALID_PARAMS, "校验·" + name, str(err))

# ---------- 3. message/send 主流程（echo handler） ----------
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": "r1", "method": "message/send",
                         "params": {"message": {"role": "user",
                                                "parts": [{"kind": "text", "text": "你好A2A"}]}}})
result = resp.get("result") or {}
task = result.get("task") or {}
ok(st == 200 and resp.get("id") == "r1", "send.http200+id回显", str(resp)[:120])
ok(task.get("status", {}).get("state") == "completed", "send.task completed", str(task.get("status")))
ok(len(task.get("history", [])) == 2, "send.history 2条(user+agent)")
ok(len(task.get("artifacts", [])) == 1, "send.artifact 落1件")
ok(bool(task.get("contextId")), "send.contextId 生成")
tid1, ctx1 = task["id"], task["contextId"]

# ---------- 4. tasks/get · list · cancel ----------
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 2, "method": "tasks/get", "params": {"id": tid1}})
ok((resp.get("result") or {}).get("id") == tid1, "tasks/get 命中")
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 3, "method": "tasks/get", "params": {"id": "nope"}})
ok((resp.get("error") or {}).get("code") == A.ERR_TASK_NOT_FOUND, "tasks/get 不存在→-32001")

# 再造 2 个任务测分页
for i in range(2):
    run_rpc(svc, {"jsonrpc": "2.0", "id": 10 + i, "method": "message/send",
                  "params": {"message": {"role": "user", "parts": [{"kind": "text", "text": "m%d" % i}]}}})
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 4, "method": "tasks/list", "params": {"limit": 2}})
lst = resp.get("result") or {}
ok(len(lst.get("tasks", [])) == 2 and bool(lst.get("nextPageToken")), "tasks/list 分页", str(lst.get("total")))
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 5, "method": "tasks/list",
                         "params": {"limit": 50, "pageToken": lst["nextPageToken"]}})
ok(len((resp.get("result") or {}).get("tasks", [])) == 1, "tasks/list 第二页")

st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 6, "method": "tasks/cancel", "params": {"id": tid1}})
ok((resp.get("error") or {}).get("code") == A.ERR_TASK_NOT_CANCELABLE, "completed任务cancel→-32002")

# working 中间态任务可 cancel
t_work = svc.store.create({"role": "user", "parts": [{"kind": "text", "text": "w"}]})
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 7, "method": "tasks/cancel", "params": {"id": t_work["id"]}})
ok((resp.get("result") or {}).get("status", {}).get("state") == "canceled", "working任务cancel→canceled")

# ---------- 5. 终态任务续聊（新任务保留 contextId） ----------
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 8, "method": "message/send",
                         "params": {"taskId": tid1,
                                    "message": {"role": "user", "parts": [{"kind": "text", "text": "续聊"}]}}})
t2 = (resp.get("result") or {}).get("task") or {}
ok(t2.get("id") != tid1 and t2.get("contextId") == ctx1, "终态续聊→新任务同contextId", str(t2.get("contextId")))

# ---------- 6. 不支持能力：诚实错误码 ----------
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 9, "method": "message/stream",
                         "params": {"message": {"role": "user", "parts": [{"kind": "text", "text": "s"}]}}})
ok((resp.get("error") or {}).get("code") == A.ERR_UNSUPPORTED_OPERATION, "stream→-32004")
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 10, "method": "tasks/pushNotificationConfig/set", "params": {}})
ok((resp.get("error") or {}).get("code") == A.ERR_PUSH_NOT_SUPPORTED, "push set→-32003")
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 11, "method": "tasks/pushNotificationConfig/get", "params": {}})
ok((resp.get("error") or {}).get("code") == A.ERR_PUSH_NOT_SUPPORTED, "push get→-32003")
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 12, "method": "agent/getAuthenticatedExtendedCard", "params": {}})
ok((resp.get("error") or {}).get("code") == A.ERR_EXTENDED_CARD_NOT_CONFIGURED, "extended card→-32007")
st, resp = run_rpc(svc, {"jsonrpc": "2.0", "id": 13, "method": "foo/bar", "params": {}})
ok((resp.get("error") or {}).get("code") == A.ERR_METHOD_NOT_FOUND, "未知方法→-32601")

# ---------- 7. 协议层错误 ----------
st, resp = run_rpc(None, b"not-json{{{", raw=True)
ok((resp.get("error") or {}).get("code") == A.ERR_PARSE_ERROR, "坏JSON→-32700")
st, resp = run_rpc(None, b'{"id":1,"method":"x"}', raw=True)
ok((resp.get("error") or {}).get("code") == A.ERR_INVALID_REQUEST, "非2.0→-32600")

# ---------- 8. 表裁剪（max_tasks=3） ----------
small = A.A2AService(task_store=A.A2ATaskStore(max_tasks=3))
for i in range(5):
    run_rpc(small, {"jsonrpc": "2.0", "id": 20 + i, "method": "message/send",
                    "params": {"message": {"role": "user", "parts": [{"kind": "text", "text": "t%d" % i}]}}})
ok(small.store.size() == 3, "表裁剪 max=3 保持3", str(small.store.size()))

# ---------- 9. 线程安全烟雾（并发创建） ----------
import threading
conc = A.A2AService()
def _worker():
    for _ in range(20):
        run_rpc(conc, {"jsonrpc": "2.0", "id": 1, "method": "message/send",
                       "params": {"message": {"role": "user", "parts": [{"kind": "text", "text": "c"}]}}})
ths = [threading.Thread(target=_worker) for _ in range(4)]
[t.start() for t in ths]
[t.join() for t in ths]
ok(conc.store.size() == 80, "并发80任务全落表", str(conc.store.size()))

# ---------- 10. client scheme 闸 ----------
try:
    C._check_url("file:///C:/Windows/system.ini")
    ok(False, "client file://应拒", "no raise")
except C.A2AClientError as e:
    ok(e.kind == "scheme", "client file://应拒(kind=scheme)")
try:
    C._check_url("ftp://x")
    ok(False, "client ftp://应拒", "no raise")
except C.A2AClientError as e:
    ok(e.kind == "scheme", "client ftp://应拒")
os.environ["ZF_A2A_CLIENT_DISABLE"] = "1"
try:
    C._check_url("http://127.0.0.1:8630")
    ok(False, "disable开关应拒", "no raise")
except C.A2AClientError as e:
    ok(e.kind == "disabled", "disable开关应拒")
del os.environ["ZF_A2A_CLIENT_DISABLE"]

# ---------- 汇总 ----------
print("PASS=%d FAIL=%d" % (len(PASS), len(FAIL)))
for f in FAIL:
    print("  FAIL:", f)
sys.exit(1 if FAIL else 0)
