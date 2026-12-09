# -*- coding: utf-8 -*-
"""verify_hook_610.py —— 6.1.0 生产钩子链验收脚本（charlie 2026-11-27）。
复刻 api_dispatch_post.py 钩子段（bb130e4 版）同一 cwd/sys.path 环境，
全链实测：import 解析→门控入队→taught→零兜底零错误。ALIVE=链活，DEAD=死链。
跑法：6.1.0 python verify_hook_610.py（任何 cwd 均可，脚本内自切 6.1.0 根）。
"""
import json
import os
import sys
import time

os.chdir(r"E:\朱峰智能体无限\朱峰社区智能体无限_6.1.0")   # 模拟 6.1.0 server cwd
print("cwd:", os.getcwd())

# ==== 原样复刻 api_dispatch_post.py 969-985 钩子段（bb130e4）====
try:
    import sys as _sys2, os as _os2
    _mx2 = r"E:\朱峰智能体无限\朱峰智能体无限_6.2.0\matrix"
    if _mx2 not in _sys2.path:
        _sys2.path.insert(0, _mx2)
    import matrix_bridge as _mb
    print("IMPORT_OK ->", _mb.__file__)
    r1 = _mb.paired_submit("hook-test-sess", "user", "六点一小一测试问法：纸系统的介质是什么")
    r2 = _mb.paired_submit("hook-test-sess", "assistant", "六点一小一测试答案：纯文本文件")
    print("paired_submit:", r1, r2)
    st = _mb.stats()
    print("bridge_stats:", json.dumps(st, ensure_ascii=False))
    import autopilot_loop as al
    al.flush(timeout=10)
    st2 = _mb.stats()
    print("after_flush:", json.dumps(st2, ensure_ascii=False))
    print("al_stats:", json.dumps(al.stats(), ensure_ascii=False)[:400])
    ok = (st2.get("enqueued_gated", 0) >= 1
          and st2.get("errors", 0) == 0
          and st2.get("fallback_dropped", 0) == 0)
    print("HOOK_CHAIN:", "ALIVE" if ok else "DEAD")
except Exception as e:
    import traceback
    traceback.print_exc()
    print("HOOK_CHAIN: DEAD_BY_EXC", e)
