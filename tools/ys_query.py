# -*- coding: utf-8 -*-
"""查询云助手命令执行结果（复用 i_server_alicloud.py 的签名逻辑，不重复下发命令）
用法: python tools/ys_query.py <CommandId> [轮询秒数=90]
"""
import json, os, sys, time, base64

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import i_server_alicloud as A  # 复用 rpc / load_ak / find_server，不改动原工具


def main():
    if len(sys.argv) < 2:
        print("用法: python tools/ys_query.py <CommandId> [轮询秒数=90]")
        sys.exit(1)
    cid = sys.argv[1]
    poll_s = int(sys.argv[2]) if len(sys.argv) > 2 else 90
    ak_id, ak_secret = A.load_ak()
    deadline = time.time() + poll_s
    while True:
        r = A.rpc(ak_id, ak_secret, {"Action": "DescribeInvocationResults", "Version": "2014-05-26",
                                     "RegionId": "cn-guangzhou",
                                     "InstanceId": "i-7xvgafg98s40f6bnt93o",
                                     "PageSize": 10})
        inv = r.get("Invocation") or {}
        out = inv.get("InvocationResults") or {}
        lst = out.get("InvocationResult") or []
        # 优先找目标 InvokeId，找不到就取最新一条
        it = next((x for x in lst if x.get("InvokeId") == cid), lst[0] if lst else None)
        if lst:
            it = lst[0]
            status = it.get("InvocationStatus")
            print("状态: %s  退出码: %s" % (status, it.get("ExitCode")))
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
        if time.time() >= deadline:
            print("TIMEOUT: %d秒未取到结果 (InvokeId=%s 可稍后重查)" % (poll_s, cid))
            return
        time.sleep(5)


if __name__ == "__main__":
    main()
