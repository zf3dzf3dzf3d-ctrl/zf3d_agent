# -*- coding: utf-8 -*-
"""编程域夜间蒸馏：扫 IFES 底片 code_fix 事件 → 编程纸上账（v2）。

v2 口径（对齐 code_paper v2「答案=代码，门禁=执行验证」）：
- 硬门禁=learn_verified：verify 不过的代码绝不入纸；
- 无测试的旧形态文本修法（v1 遗留）不可验证 → 不上纸（诚实留底片）；
- learn_verified 内部重验一次（防底片数据陈旧/被篡改，双保险）；
- skip 分类留痕 skip_reasons：no_code / no_tests / verify_fail。
返回 {"added":x,"updated":y,"skipped":z,"skip_reasons":{...}}。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def distill_code(efs, code_paper, since_seq=0):
    """扫 EFS/IFES 底片，把合格的 code_fix 事件固化为编程纸规则。"""
    added = updated = skipped = 0
    reasons = {"no_code": 0, "no_tests": 0, "verify_fail": 0}
    for ev in efs.replay():
        if ev.get("type") != "code_fix" or ev.get("seq", 0) < since_seq:
            continue
        d = ev.get("data", {})
        code = d.get("code")
        if code is None:
            skipped += 1
            reasons["no_code"] += 1
            continue
        tests = d.get("tests")
        if not tests:
            skipped += 1
            reasons["no_tests"] += 1  # 旧形态文本修法：不可验证不入纸
            continue
        task = d.get("task") or d.get("err") or ""  # 兼容 v1 遗留事件
        res = code_paper.learn_verified(task, code, tests)
        if res.get("ok"):
            if res.get("action") == "updated":
                updated += 1
            else:
                added += 1
        else:
            skipped += 1
            reasons["verify_fail"] += 1
    return {"added": added, "updated": updated, "skipped": skipped,
            "skip_reasons": reasons}
