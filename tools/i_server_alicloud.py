# -*- coding: utf-8 -*-
"""i服务器·阿里云直控工具（AI 自动控制服务器，用户零操作）
用法(python\\python.exe 运行):
  python tools/i_server_alicloud.py list                # 列出已登记服务器
  python tools/i_server_alicloud.py check               # 全部服务器在线探测(ping)
  python tools/i_server_alicloud.py info <id>           # 查某台 ECS 实例信息
  python tools/i_server_alicloud.py run <id> <命令>      # 云助手远程执行 PowerShell 并回传输出
  python tools/i_server_alicloud.py add <id> <名称> <IP> # 登记新服务器(阿里云ECS自动关联实例ID)
  python tools/i_server_alicloud.py del <id>            # 移除登记
  密钥: i密码保险库 private/vault/（Fernet加密+DPAPI本机绑定）条目 server/alicloud-ak
安全: AK 只存 private/（HTTP 不可直读、git 已忽略）；run 白名单见 CMD_WHITELIST_PREFIX
"""
import json, os, sys, time, hmac, hashlib, base64, uuid, subprocess, urllib.parse, urllib.request
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AK_PATH = os.path.join(ROOT, "private", "config", "alicloud_ak.json")
REG_PATH = os.path.join(ROOT, "private", "config", "i_server_registry.json")

# 远程命令白名单前缀（防误操作；新增高危命令需用户在对话中明确授权后改此处）
CMD_WHITELIST_PREFIX = ("Get-", "hostname", "systeminfo", "dir ", "type ", "netstat",
                        "wmic", "Test-", "Measure-", "Select-", "Import-Module", "Get-Virt",
                        "taskkill ")  # 用户令 2026-12-04 授权: taskkill 定向停朱峰6.1三进程(5260/9908/6616)，黑名单仍兜底禁IIS
# 用户令 2026-12-03: 服务器上有生产网站(C:\web + IIS www.zf3d.com/zf3d.com)，网站相关一律禁动
CMD_BLACKLIST = ("format ", "del /f /s /q c:", "rm -rf", "shutdown", "rd /s /q c:",
                 "iisreset", "appcmd", "stop-website", "stop-webapppool", "stop-iisservice",
                 "remove-website", "remove-webapppool", "del c:\\web", "rd c:\\web")

def load_ak():
    # 优先级: 环境变量(临时注入) > i密码保险库 server/alicloud-ak(加密真源) > 遗留明文文件 > 报错
    vid, vs = os.environ.get("ALICLOUD_AK_ID"), os.environ.get("ALICLOUD_AK_SECRET")
    if vid and vs:
        return vid, vs
    try:  # i密码保险库（用户令 2026-12-03：全局密码统一走 i密码，一处防护）
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from i_password import vault_get
        ent = vault_get("server/alicloud-ak")
        if ent:
            ak = json.loads(ent["secret"])
            return ak["access_key_id"], ak["access_key_secret"]
    except Exception:
        pass
    if os.path.exists(AK_PATH):  # 遗留兼容（现已迁入保险库，此路径通常不存在）
        with open(AK_PATH, "r", encoding="utf-8") as f:
            ak = json.load(f)
        return ak["access_key_id"], ak["access_key_secret"]
    print("NO_AK: 无环境变量 ALICLOUD_AK_ID/ALICLOUD_AK_SECRET，i密码保险库也无 server/alicloud-ak 条目")
    print("提示: python tools/i_password.py set server/alicloud-ak （stdin 传 JSON）")
    sys.exit(2)

def load_reg():
    if os.path.exists(REG_PATH):
        with open(REG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"servers": []}

def save_reg(reg):
    with open(REG_PATH, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=2)

def find_server(sid):
    reg = load_reg()
    for s in reg["servers"]:
        if s["id"] == sid:
            return s
    print("NOT_FOUND: 登记表中无 id=%s，先 add 登记" % sid)
    sys.exit(3)

def pct_encode(s):
    return urllib.parse.quote(s, safe="-_.~")

def rpc(ak_id, ak_secret, params, region="cn-guangzhou"):
    """阿里云 RPC 签名（HMAC-SHA1）GET 请求，返回解析后的 dict"""
    base = dict(params)
    base.update({"Format": "JSON", "Version": params.get("Version", "2014-05-26"),
                 "AccessKeyId": ak_id, "SignatureMethod": "HMAC-SHA1",
                 "Timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 "SignatureVersion": "1.0", "SignatureNonce": str(uuid.uuid4()),
                 "RegionId": region})
    qs = "&".join("%s=%s" % (pct_encode(k), pct_encode(str(v)))
                  for k, v in sorted(base.items()))
    stop = "GET&%2F&" + pct_encode(qs)
    sig = hmac.new((ak_secret + "&").encode(), stop.encode(), hashlib.sha1).digest()
    sign = urllib.parse.quote(base64.standard_b64encode(sig).decode(), safe="-_.~")
    url = "https://ecs.%s.aliyuncs.com/?%s&Signature=%s" % (region, qs, sign)
    # 【出域代理 Phase 2.5 2026-12-05】换唯一推荐入口 gated_urlopen：闸+broker
    from util_net_guard import gated_urlopen
    with gated_urlopen(url, timeout=30, actor='i_server_alicloud') as r:
        return json.loads(r.read().decode("utf-8"))

def ecs_rpc(ak_id, ak_secret, action, extra, region="cn-guangzhou"):
    p = {"Action": action, "Version": "2014-05-26"}
    p.update(extra)
    return rpc(ak_id, ak_secret, p, region)

def cmd_list(reg):
    print("已登记服务器 %d 台:" % len(reg["servers"]))
    for s in reg["servers"]:
        print("  [%s] %s  %s  实例=%s  机器=%s  用途=%s" % (
            s["id"], s["name"], s["ip"], s.get("ecs_id", "-"), s.get("hostname", "-"), s.get("role", "-")))

def cmd_add(reg, argv):
    if len(argv) < 5:
        print("用法: add <id> <名称> <IP> [实例ID] [用途]"); sys.exit(1)
    sid, name, ip = argv[2], argv[3], argv[4]
    item = {"id": sid, "name": name, "ip": ip,
            "ecs_id": argv[5] if len(argv) > 5 else "",
            "role": argv[6] if len(argv) > 6 else "",
            "added": datetime.now().strftime("%Y-%m-%d %H:%M")}
    reg["servers"] = [s for s in reg["servers"] if s["id"] != sid]
    reg["servers"].append(item)
    save_reg(reg)
    print("OK_ADDED: %s (%s, %s)" % (sid, name, ip))

def cmd_del(reg, argv):
    if len(argv) < 3:
        print("用法: del <id>"); sys.exit(1)
    before = len(reg["servers"])
    reg["servers"] = [s for s in reg["servers"] if s["id"] != argv[2]]
    save_reg(reg)
    print("OK_DELETED: %s (%d -> %d 台)" % (argv[2], before, len(reg["servers"])))

def cmd_check(reg):
    for s in reg["servers"]:
        r = subprocess.run(["ping", "-n", "1", "-w", "2000", s["ip"]],
                           capture_output=True, text=True,
                           encoding="gbk", errors="replace")
        ok = "TTL=" in (r.stdout or "")
        print("  [%s] %s (%s): %s" % (s["id"], s["name"], s["ip"],
              "在线" if ok else "不通/超时"))

def cmd_info(ak_id, ak_secret, sid):
    s = find_server(sid)
    if not s.get("ecs_id"):
        print("NO_ECS_ID: %s 未关联阿里云实例ID(info/run 需要阿里云ECS); 其他云服务器可先 check ping" % sid)
        return
    d = ecs_rpc(ak_id, ak_secret, "DescribeInstances",
                {"InstanceIds": '["%s"]' % s["ecs_id"]})
    inst = (d.get("Instances", {}).get("Instance") or [None])[0]
    if not inst:
        print("NOT_FOUND: 实例 %s 查不到" % s["ecs_id"]); return
    print("实例: %s (%s)" % (inst.get("InstanceName"), inst.get("InstanceId")))
    print("状态: %s  IP: %s" % (inst.get("Status"),
          (inst.get("PublicIpAddress", {}).get("IpAddress") or ["-"])[0]))
    print("规格: %s  系统: %s" % (inst.get("InstanceType"), inst.get("OSName")))
    print("到期: %s" % inst.get("ExpiredTime"))

def cmd_run(ak_id, ak_secret, sid, command):
    s = find_server(sid)
    low = command.lower().lstrip()
    if low.startswith(CMD_BLACKLIST):
        print("BLOCKED: 命中黑名单"); sys.exit(4)
    if not (low.startswith(tuple(w.lower() for w in CMD_WHITELIST_PREFIX))):
        print("BLOCKED_NOT_WHITELIST: 只读白名单外命令需用户对话明确授权，授权后由 AI 把命令前缀加入 CMD_WHITELIST_PREFIX 再执行")
        sys.exit(5)
    if not s.get("ecs_id"):
        print("NO_ECS_ID: %s 未关联阿里云实例(run 走云助手需要 ECS); 其他云走后续 SSH 通道" % sid)
        sys.exit(3)
    # 实测 2026-12-03: RunCommand 直发即可, CommandContent 传明文(勿 base64), 轮询用返回的 InvokeId
    d = ecs_rpc(ak_id, ak_secret, "RunCommand",
                {"InstanceId.1": s["ecs_id"], "Type": "RunPowerShellScript",
                 "CommandContent": command,
                 "Timeout": "60"})
    cid = d.get("InvokeId") or d.get("CommandId") or ""
    print("INVOKED: %s (命令已下发,等待执行)" % cid)
    return cid

def main():
    argv = sys.argv
    if len(argv) < 2:
        print(__doc__); sys.exit(1)
    op = argv[1]
    reg = load_reg()
    if op == "list":
        cmd_list(reg); return
    if op == "add":
        cmd_add(reg, argv); return
    if op == "del":
        cmd_del(reg, argv); return
    if op == "check":
        cmd_check(reg); return
    ak_id, ak_secret = load_ak()
    if op == "info":
        cmd_info(ak_id, ak_secret, argv[2]); return
    if op == "run":
        cid = cmd_run(ak_id, ak_secret, argv[2], argv[3])
        for _ in range(15):
            time.sleep(4)
            r = ecs_rpc(ak_id, ak_secret, "DescribeInvocationResults",
                        {"InvokeId": cid})
            inv = r.get("Invocation") if isinstance(r.get("Invocation"), dict) else {}
            out = inv.get("InvocationResults") or r.get("InvocationResults") or {}
            lst = out.get("InvocationResult") or []
            if lst:
                it = lst[0]
                print("状态: %s  退出码: %s" % (it.get("InvocationStatus"), it.get("ExitCode")))
                if it.get("ErrorInfo"):
                    print("ErrorInfo:", it.get("ErrorInfo"))
                raw = it.get("Output", "") or ""
                try:
                    txt = base64.b64decode(raw).decode("utf-8", "replace")
                except Exception:
                    txt = raw
                print("--- 输出 ---")
                print(txt)
                return
        print("TIMEOUT: 60秒内未取到结果,可稍后重查"); return
    print("未知命令: %s" % op); sys.exit(1)

if __name__ == "__main__":
    main()
