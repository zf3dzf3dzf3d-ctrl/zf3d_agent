# -*- coding: utf-8 -*-
"""编程纸三件套预注册验收（切片1·v2 口径；判据跑前钉死，防事后挑数）。

v2 变更：code_paper 升级为「答案=代码，门禁=执行验证」（verify_code 硬门禁，
err_sig/revoke/flush/ledger 被 sig_of/learn_verified/save 取代），本测试随之
v2 化重写；判据风格沿用切片1（跑前钉死）。

T1 签名归一：同任务→同 sig；异任务→异 sig；空→空
T2 执行验证门禁：好代码上纸 added；坏代码拒收 verify_fails；同任务重学 updated
T3 精确命中与变体命中：精确 sig 直达；kw_index 变体泛化（Voyager 式）
T4 纸纯净审计：audit 全过（纸上代码都可执行）
T5 持久化：save→重开→规则与 stats 完整
T6 蒸馏对账：底片合格/幻觉/无测试 → added=1 skipped=2 分类留痕
T7 桥安全：fix_or_none 命中返 code+tests；miss/脏输入永不抛
T8 性能：2000 规则查纸 <5ms
"""
import json
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from code_paper import CodePaper, verify_code
from code_distill import distill_code
from code_bridge import fix_or_none

PASS = []
FAIL = []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append((name, detail))
    print(("  PASS " if cond else "  FAIL ") + name + (" | " + detail if detail else ""))


class FakeEFS:
    def __init__(self, events):
        self._ev = events

    def replay(self):
        return list(self._ev)


TASK_A = "计算两个整数的和"
CODE_A = "def func(a, b):\n    return a + b"
TESTS_A = [{"args": [1, 2], "expect": 3}, {"args": [-5, 5], "expect": 0}]

TASK_B = "判断整数是否为偶数"
CODE_B = "def func(x):\n    return x % 2 == 0"
TESTS_B = [{"args": [4], "expect": True}, {"args": [7], "expect": False}]

CODE_BAD = "def func(a, b):\n    return a - b  # hallucinated"
CODE_A2 = "def func(a,b):\n    return a+b"  # T2c 重学更新版（无空格）


def main():
    tmp = tempfile.mkdtemp(prefix="code_paper_test_")
    try:
        # ---------- T1 签名归一 ----------
        print("[T1] 签名归一化")
        s1 = CodePaper.sig_of(TASK_A)
        s1b = CodePaper.sig_of("计算 两个整数 的和 ")  # 空白差异归一
        check("T1a 同任务→同签名", s1 == s1b and s1 != "")
        check("T1b 异任务→异签名", CodePaper.sig_of(TASK_B) != s1)
        check("T1c 空串→空签名，None→none", CodePaper.sig_of("") == ""
              and CodePaper.sig_of(None) == "none")

        # ---------- T2 执行验证门禁 ----------
        print("[T2] 执行验证门禁")
        cp = CodePaper(os.path.join(tmp, "cp.json"))
        r1 = cp.learn_verified(TASK_A, CODE_A, TESTS_A)
        check("T2a 好代码上纸 added", r1.get("ok") and r1.get("action") == "added")
        r2 = cp.learn_verified(TASK_A, CODE_BAD, TESTS_A)
        check("T2b 坏代码拒收", not r2.get("ok") and "verify_fails" in cp.stats)
        r3 = cp.learn_verified(TASK_A, CODE_A2, TESTS_A)
        check("T2c 同任务重学 updated", r3.get("ok") and r3.get("action") == "updated")
        rule, var = cp.lookup(TASK_A)
        check("T3a 精确命中", rule is not None and var is False
              and rule["code"] == CODE_A2)

        # ---------- T3 命中与变体 ----------
        print("[T3] 精确命中与变体命中")
        cp.learn_verified(TASK_B, CODE_B, TESTS_B)
        kw = {"求和": CodePaper.sig_of(TASK_A), "偶数": CodePaper.sig_of(TASK_B)}
        rv, varv = cp.lookup("帮我求和两个数", kw)
        check("T3b 变体说法经关键词命中", rv is not None and varv is True
              and rv["code"] == CODE_A2)

        # ---------- T4 纸纯净审计 ----------
        print("[T4] 纸纯净审计")
        total, passed = cp.audit()
        check("T4a 纸上全部代码可执行", total == 2 and passed == 2,
              "%d/%d" % (passed, total))
        check("T4b verify_code 直查", verify_code(CODE_B, TESTS_B)[0] is True
              and verify_code(CODE_BAD, TESTS_A)[0] is False)

        # ---------- T5 持久化 ----------
        print("[T5] 持久化")
        cp.save()
        cp2 = CodePaper(cp.path)
        check("T5a 规则完整", len(cp2.rules) == 2)
        check("T5b stats 完整", cp2.stats.get("paper_learns", 0) >= 2
              and cp2.stats.get("verify_fails", 0) >= 1)

        # ---------- T6 蒸馏对账 ----------
        print("[T6] 蒸馏对账")
        evs = [
            {"seq": 1, "type": "code_fix", "data": {"task": "把字符串转为大写",
             "code": "def func(s):\n    return s.upper()",
             "tests": [{"args": ["ab"], "expect": "AB"}]}},
            {"seq": 2, "type": "code_fix", "data": {"task": TASK_A,
             "code": CODE_BAD, "tests": TESTS_A}},
            {"seq": 3, "type": "code_fix", "data": {"task": "修除零",
             "code": "分母判空"}},
            {"seq": 4, "type": "code_hit", "data": {"task": TASK_A}},
        ]
        cp6 = CodePaper(os.path.join(tmp, "cp6.json"))
        acc = distill_code(FakeEFS(evs), cp6)
        check("T6a added=1 skipped=2", acc["added"] == 1 and acc["skipped"] == 2,
              str(acc))
        check("T6b skip 分类留痕", acc["skip_reasons"]["verify_fail"] == 1
              and acc["skip_reasons"]["no_tests"] == 1)
        rule6, _ = cp6.lookup("把字符串转为大写")
        check("T6c 合格任务上纸", rule6 is not None)
        check("T6d code_hit 轻事件不被扫", acc["added"] == 1)

        # ---------- T7 桥安全 ----------
        print("[T7] 桥安全")
        o1 = fix_or_none(cp, TASK_A)
        check("T7a 命中返代码+测试", o1["layer"] == "code_paper"
              and o1["fix"] == CODE_A2 and o1["tests"] == TESTS_A)
        ok = True
        try:
            o2 = fix_or_none(cp, "从没学过的任务")
            o3 = fix_or_none(None, TASK_A)
            o4 = fix_or_none(cp, None)
            o5 = fix_or_none("垃圾对象", TASK_A)
            ok = (o2["layer"] == "miss" and o3["layer"] == "miss"
                  and o4["layer"] == "miss" and o5["layer"] == "miss")
        except Exception as e:
            ok = False
            print("    异常泄漏: %r" % e)
        check("T7b miss与脏输入永不抛", ok)

        # ---------- T8 性能 ----------
        print("[T8] 规模性能")
        cp8 = CodePaper(os.path.join(tmp, "cp8.json"))
        for i in range(2000):
            cp8.learn_verified("合成任务 %d 号" % i,
                               "def func(x):\n    return %d" % i,
                               [{"args": [0], "expect": i}])
        t0 = time.perf_counter()
        f8, h8 = fix_or_none(cp8, "合成任务 1999 号")["fix"], None
        r8 = fix_or_none(cp8, "合成任务 1999 号")
        dt = (time.perf_counter() - t0) * 1000
        check("T8a 2000规则查纸<5ms", r8["layer"] == "code_paper" and dt < 5.0,
              "%.3fms" % dt)

        # ---------- 汇总 ----------
        print("\n===== 编程纸预注册验收(v2): %d PASS / %d FAIL =====" % (len(PASS), len(FAIL)))
        if FAIL:
            for n, d in FAIL:
                print("  FAIL:", n, d)
            return 1
        return 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
