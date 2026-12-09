# -*- coding: utf-8 -*-
"""
test_protocol_schemas.py — 协议统一 schema 库测试（alpha 2026-12-06）
跑法：python\python.exe tests\test_protocol_schemas.py
零 pytest 依赖（对齐项目回归测试传统），全断言 + 退出码。
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "server"))

import protocol_schemas as ps

PASS = 0
FAIL = 0
FAILS = []


def ok(cond, name):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  PASS %s" % name)
    else:
        FAIL += 1
        FAILS.append(name)
        print("  FAIL %s" % name)


print("== 1. 蜂群任务校验 ==")
# 1.1 合法任务 + extra 字段保留
t = ps.validate("swarm_task", {"goal": "干活", "lane": "x1", "deadline": 99})
d = ps.dump("swarm_task", t)
ok(d.get("goal") == "干活" and d.get("lane") == "x1", "extra字段保留(lane)")
ok(d.get("depends_on") == [], "depends_on默认[]")

# 1.2 空 goal 拒绝（含 loc）
try:
    ps.validate("swarm_task", {"goal": ""})
    ok(False, "空goal应拒绝")
except ps.SchemaViolation as e:
    ok(e.errors[0]["loc"] == "goal", "空goal拒绝且loc=goal")
    ok(e.to_rpc_error()["code"] == -32602, "SchemaViolation→-32602")

# 1.3 track 形态闸（自定义轨道放行、非法字符拒）
ok(ps.validate("swarm_task", {"goal": "x", "track": "my-lane_2"}).track == "my-lane_2",
   "自定义track放行")
try:
    ps.validate("swarm_task", {"goal": "x", "track": "坏轨①"})
    ok(False, "非法track应拒绝")
except ps.SchemaViolation:
    ok(True, "非法track拒绝")

# 1.4 批量门 + 上限
tasks = ps.validate_swarm_tasks([{"goal": "a"}, {"goal": "b", "extra": 1}])
ok(len(tasks) == 2 and tasks[1].get("extra") == 1, "批量门+extra保留")
try:
    ps.validate_swarm_tasks([])
    ok(False, "空批应拒绝")
except ps.SchemaViolation:
    ok(True, "空批拒绝")
try:
    ps.validate_swarm_tasks([{"goal": "x"}] * 1001)
    ok(False, "超限批应拒绝")
except ps.SchemaViolation:
    ok(True, "超限批(>1000)拒绝")

print("== 2. 插件 manifest ==")
# 2.1 合法存量 manifest（extra ignore+保留 via allow? PluginManifest=LegacyTolerant）
m = ps.validate("plugin_manifest", {"id": "route.games", "type": "tool",
                                    "name": "games", "custom_field": {"a": 1}})
ok(m.id == "route.games" and m.type == "tool", "合法manifest过")
# 2.2 坏 type 拒绝
try:
    ps.validate("plugin_manifest", {"id": "x.y", "type": "alien"})
    ok(False, "坏type应拒绝")
except ps.SchemaViolation as e:
    ok("type" in e.errors[0]["loc"], "坏type拒绝")
# 2.3 非 semver version 拒绝
try:
    ps.validate("plugin_manifest", {"id": "x.y", "type": "tool", "version": "v1"})
    ok(False, "坏version应拒绝")
except ps.SchemaViolation:
    ok(True, "非semver version拒绝")
# 2.4 spec 4 拒载 / spec 2,3 放行
for spec, expect_ok in ((1, True), (2, True), (3, True), (4, False)):
    try:
        ps.validate("plugin_manifest", {"id": "x.y", "type": "tool", "spec": spec})
        ok(expect_ok, "spec=%s 放行" % spec)
    except ps.SchemaViolation:
        ok(not expect_ok, "spec=%s 拒载" % spec)

print("== 3. 版本协商（semver） ==")
ok(ps.check_version_compatibility("1.5.0")[0] is True, "同主版本1.5.0兼容")
ok(ps.check_version_compatibility("2.0.0")[0] is False, "跨主版本2.0.0拒")
ok(ps.check_version_compatibility("abc")[0] is False, "非semver拒")
try:
    ps.migrate_payload({"a": 1}, "2.0.0")
    ok(False, "跨主版本迁移应抛")
except ps.ProtocolVersionError as e:
    ok(e.to_rpc_error()["code"] == -32001, "ProtocolVersionError→-32001")
out, ws = ps.migrate_payload({"a": 1}, "1.1.0")
ok(out == {"a": 1} and ws, "同主版本未知版透传+告警")
out, ws = ps.migrate_payload({"a": 1}, "1.0.0")
ok(out == {"a": 1} and not ws, "identity迁移无告警")

print("== 4. A2A params（经 a2a_server 映射） ==")
import a2a_server as a2a
good = {"message": {"role": "user", "parts": [{"kind": "text", "text": "hi"}]}}
ok(a2a.validate_message_params(good).get("role") == "user", "A2A合法params过")
for bad, name in (
    ({"message": {"role": "robot", "parts": [{"kind": "text"}]}}, "坏role"),
    ({"message": {"role": "user", "parts": []}}, "空parts"),
    ({"message": {"role": "user", "parts": [{"kind2": "x"}]}}, "part缺kind"),
    ({"no_message": 1}, "缺message"),
):
    try:
        a2a.validate_message_params(bad)
        ok(False, "%s应拒绝" % name)
    except a2a.RpcError as e:
        ok(e.code == -32602, "%s→-32602(非-32603) %s" % (name, e.code))

print("== 5. JSON-RPC handle_jsonrpc 错误映射 ==")
svc = a2a.A2AService()
# 5.0 id 类型闸（bravo 靶②）
for bad_id, name in (({"a": 1}, "id对象"), ([1], "id数组"), (1.5, "id浮点"), (True, "id布尔")):
    body = json.dumps({"jsonrpc": "2.0", "id": bad_id, "method": "message/send",
                       "params": good}).encode()
    st, resp = a2a.handle_jsonrpc(body, svc)
    ok(resp and resp["error"]["code"] == -32600, "%s→-32600" % name)
# 5.0b 合法 id 通过闸（string/int/null 直达分发）
for gid in ("s1", 42, None):
    body = json.dumps({"jsonrpc": "2.0", "id": gid, "method": "message/send",
                       "params": good}).encode()
    st, resp = a2a.handle_jsonrpc(body, svc)
    ok(resp is None or "error" not in resp or resp["error"]["code"] != -32600,
       "合法id %r 不被闸拦" % gid)
# 5.0c notification 成功不回响应（bravo fresh 探针①）
body = json.dumps({"jsonrpc": "2.0", "id": None, "method": "message/send",
                   "params": good}).encode()
st, resp = a2a.handle_jsonrpc(body, svc)
ok(resp is None, "notification成功→不回响应")
# 5.0d 非 message 方法 params 容器错 → -32602 非 -32603（bravo fresh 探针②）
body = json.dumps({"jsonrpc": "2.0", "id": "tg1", "method": "tasks/get",
                   "params": ["not", "a", "dict"]}).encode()
st, resp = a2a.handle_jsonrpc(body, svc)
ok(resp and resp["error"]["code"] == -32602,
   "tasks/get params=list→-32602非-32603 got:%s" % (resp and resp.get("error", {}).get("code")))
# 5.0e params=None 穿过容器闸进 schema 门（message/send 缺 message → -32602 带 message 字样，
# 而非容器闸的 "params must be an object"——证明容器闸没误杀合法 None 形态）
body = json.dumps({"jsonrpc": "2.0", "id": "pn1", "method": "message/send",
                   "params": None}).encode()
st, resp = a2a.handle_jsonrpc(body, svc)
ok(resp and resp["error"]["code"] == -32602
   and "message" in resp["error"]["message"],
   "params=None过容器闸,schema门拒缺message")
# 5.1 坏 params → -32602
body = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "message/send",
                   "params": {"message": {"role": "bad", "parts": []}}}).encode()
svc = a2a.A2AService()
st, resp = a2a.handle_jsonrpc(body, svc)
ok(resp["error"]["code"] == -32602, "坏params→-32602")
ok(resp["id"] == 7, "错误响应带原id")

# 5.2 直接抛 SchemaViolation → -32602 映射层（防御层测试）
class _BoomSvc:
    def METHODS(self):
        return {"message/send": lambda p, r: (_ for _ in ()).throw(
            ps.SchemaViolation("swarm_task", [{"loc": "goal", "type": "missing",
                                               "msg": "Field required", "input": ""}]))}
st, resp = a2a.handle_jsonrpc(
    json.dumps({"jsonrpc": "2.0", "id": None, "method": "message/send",
                "params": {}}).encode(), _BoomSvc())
ok(resp is None, "notification(id=None)+schema错→不回响应")
class _BoomSvc2(_BoomSvc):
    def METHODS(self):
        return {"message/send": lambda p, r: (_ for _ in ()).throw(
            ps.SchemaViolation("x", [{"loc": "", "type": "t", "msg": "m", "input": ""}]))}
st, resp = a2a.handle_jsonrpc(
    json.dumps({"jsonrpc": "2.0", "id": "abc", "method": "message/send",
                "params": {}}).encode(), _BoomSvc2())
ok(resp["error"]["code"] == -32602 and resp["id"] == "abc", "schema错→-32602带id")

print("== 6. JSON Schema 导出 ==")
sch = ps.json_schema("swarm_task")
ok(sch.get("$schema", "").endswith("2020-12/schema"), "Draft2020-12")
ok(sch.get("x-zf-protocol-version") == ps.ZF_PROTOCOL_VERSION, "schema带协议版本")
all_s = ps.all_json_schemas()
ok(len(all_s) >= 9, "全量导出≥9个kind")
ok("SwarmTask" in json.dumps(all_s["swarm_batch"]) or "goal" in
   json.dumps(all_s["swarm_batch"]), "batch schema含task定义")

print("== 7. manifest 读取器（BOM 容错） ==")
with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False,
                                 encoding="utf-8-sig") as f:
    json.dump({"id": "bom.test", "type": "tool"}, f, ensure_ascii=False)
    tmp = f.name
data, err = ps.load_manifest(tmp)
ok(err == "" and data.get("id") == "bom.test", "BOM manifest容错读取")
os.unlink(tmp)
data, err = ps.load_manifest("Z:/不存在/manifest.json")
ok(data is None and "io error" in err, "io错误归一")

print("== 8. 事件包络/工具调用门 ==")
ev = ps.validate_event({"type": "swarm.done", "payload": {"b": "1"},
                        "ts": 1.5, "seq": 3, "source": "kernel"})
ok(ev["type"] == "swarm.done", "事件包络过")
try:
    ps.validate_event({"type": "bad type!", "ts": -1, "seq": -2})
    ok(False, "坏事件应拒绝")
except ps.SchemaViolation:
    ok(True, "坏事件拒绝")
tc = ps.validate_tool_call({"name": "web_search", "args": {"q": 1}})
ok(tc["name"] == "web_search", "工具调用门过")
try:
    ps.validate_tool_call({"name": "bad name!"})
    ok(False, "坏工具名应拒绝")
except ps.SchemaViolation:
    ok(True, "坏工具名拒绝")

print("== 9. 存量 manifest 全量回放（防误杀） ==")
import glob
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
mfiles = glob.glob(os.path.join(root, "plugins", "*", "manifest.json"))
pass_n, skip_n, fail_n = 0, 0, 0
for p in mfiles:
    data, err = ps.load_manifest(p)
    if err or not isinstance(data, dict):
        skip_n += 1  # 读取失败 = 非JSON manifest（历史遗留目录），非schema误杀
        continue
    try:
        ps.validate("plugin_manifest", data)
        pass_n += 1
    except ps.SchemaViolation as e:
        fail_n += 1
        print("    MISKILL: %s → %s" % (os.path.basename(os.path.dirname(p)),
                                        e.errors[0]))
ok(fail_n == 0, "存量manifest零误杀(%d过/%d跳过)" % (pass_n, skip_n))

print("== 10. 存量蜂群形态回放 ==")
legacy = [{"goal": "查资料", "context": "abc", "track": "auto"},
          {"goal": "写代码", "lane": "deep", "depends_on": [1], "foo": "bar"}]
tasks = ps.normalize_swarm_tasks(legacy)
ok(tasks[1].get("foo") == "bar" and tasks[1]["depends_on"] == [1], "存量蜂群全兼容")

print("")
print("TOTAL: %d PASS / %d FAIL" % (PASS, FAIL))
if FAILS:
    print("FAILED:", FAILS)
sys.exit(1 if FAIL else 0)
