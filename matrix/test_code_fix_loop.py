# -*- coding: utf-8 -*-
"""编程域修复闭环预注册验收（切片2·v2；判据跑前钉死，防事后挑数）。

T1 采集源：record_fix 写 code_fix 自增；None 不记；脏输入不抛；verify 证据入库
T2 纸命中零升级：已学任务 repair 直接返 code+tests，llm_fn 调用计数=0，底片记 code_hit
T3 变体命中：不同说法+kw_index → 命中且 variant=True（技能层泛化）
T4 miss→LLM(v2)→验证→上纸→再犯命中（越用越聪明全闭环）
T5 幻觉拦截：坏代码 verify 拦截——layer=llm、sinked=False、底片留证、纸纯净
T6 v1 文本修法兼容：返 (文本,conf) → 留底片不上纸（不可验证不入纸）
T7 桥安全：None纸/None query/llm炸/返None/返垃圾/空串 → 全 miss 永不抛
T8 夜间对账：合格1+幻觉1+无测试1 → added=1, skipped=2（分类留痕）
T9 性能：2000 规则命中 <5ms

测试数据全部真异类任务+可执行测试，不用伪标签。
"""
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from code_paper import CodePaper
from code_fix_loop import record_fix, repair, night_distill, code_stats

PASS = []
FAIL = []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append((name, detail))
    print(("  PASS " if cond else "  FAIL ") + name + (" | " + detail if detail else ""))


class FakeIFES:
    """底片桩：与 ifes.IFES 同构（append/replay）。"""

    def __init__(self):
        self._ev = []
        self._n = 0

    def append(self, etype, data):
        ev = {"seq": self._n, "type": etype, "data": data, "ts": time.time()}
        self._ev.append(ev)
        self._n += 1
        return ev["seq"]

    def replay(self, etype=None):
        return [e for e in self._ev if etype is None or e["type"] == etype]


# 真异类任务（可执行验证）
TASK_EVEN = "判断一个整数是否为偶数"
CODE_EVEN = "def func(x):\n    return x % 2 == 0"
TESTS_EVEN = [{"args": [4], "expect": True}, {"args": [7], "expect": False}]

TASK_SUM = "计算两个整数的和"
CODE_SUM = "def func(a, b):\n    return a + b"
TESTS_SUM = [{"args": [1, 2], "expect": 3}, {"args": [-5, 5], "expect": 0}]

TASK_UP = "把字符串转为大写"
CODE_UP = "def func(s):\n    return s.upper()"
TESTS_UP = [{"args": ["abc"], "expect": "ABC"}]

# 幻觉代码：语法对但语义错（跑不过测试）——真 LLM 常见幻觉形态
CODE_BAD = "def func(a, b):\n    return a - b  # hallucinated"


def main():
    tmp = tempfile.mkdtemp(prefix="code_fix_loop_test_")
    try:
        # ---------- T1 采集源 ----------
        print("[T1] code_fix 采集源")
        ifs = FakeIFES()
        s1 = record_fix(ifs, TASK_EVEN, CODE_EVEN, tests=TESTS_EVEN,
                        verify={"ok": True, "err": ""}, source="human")
        s2 = record_fix(ifs, TASK_SUM, CODE_SUM, tests=TESTS_SUM, source="llm")
        check("T1a 合格经历留底片", s1 is not None)
        check("T1b seq 自增", s2 is not None and s2 > s1)
        check("T1c code=None 不记", record_fix(ifs, TASK_UP, None) is None)
        check("T1d ifs=None 安全", record_fix(None, TASK_UP, CODE_UP) is None)
        check("T1e verify 证据入库",
              ifs.replay("code_fix")[0]["data"]["verify"]["ok"] is True)

        # ---------- T2 纸命中零升级 ----------
        print("[T2] 纸命中零升级")
        cp = CodePaper(os.path.join(tmp, "cp.json"))
        cp.learn_verified(TASK_EVEN, CODE_EVEN, TESTS_EVEN)
        calls = {"n": 0}

        def llm_spy(*a, **k):
            calls["n"] += 1
            return (CODE_SUM, TESTS_SUM)

        ifs2 = FakeIFES()
        r = repair(cp, TASK_EVEN, llm_fn=llm_spy, ifs=ifs2)
        check("T2a 命中返代码+测试",
              r["layer"] == "code_paper" and r["fix"] == CODE_EVEN
              and r["tests"] == TESTS_EVEN)
        check("T2b 零 LLM 调用", calls["n"] == 0)
        check("T2c 底片记 code_hit 轻事件",
              len(ifs2.replay("code_hit")) == 1
              and len(ifs2.replay("code_fix")) == 0)

        # ---------- T3 变体命中 ----------
        print("[T3] 变体命中（技能层泛化）")
        kw = {"偶数": CodePaper.sig_of(TASK_EVEN)}
        r3 = repair(cp, "帮我判断这个数是不是偶数", llm_fn=llm_spy, ifs=ifs2,
                    kw_index=kw)
        check("T3a 变体说法命中", r3["layer"] == "code_paper"
              and r3["variant"] is True and calls["n"] == 0)

        # ---------- T4 miss→LLM(v2)→上纸→再犯命中 ----------
        print("[T4] miss→升级→验证→上纸→再犯命中")
        cp4 = CodePaper(os.path.join(tmp, "cp4.json"))
        ifs4 = FakeIFES()
        r4 = repair(cp4, TASK_SUM, llm_fn=llm_spy, ifs=ifs4)
        check("T4a 升级修到且上纸", r4["layer"] == "llm" and r4["sinked"] is True
              and r4["verify"]["ok"] is True)
        check("T4b 底片留证", r4["ev_seq"] is not None)
        r4b = repair(cp4, "计算两个整数的和", llm_fn=llm_spy, ifs=ifs4)
        check("T4c 再犯直接命中（越用越聪明）",
              r4b["layer"] == "code_paper" and r4b["fix"] == CODE_SUM
              and calls["n"] == 1)

        # ---------- T5 幻觉拦截 ----------
        print("[T5] 幻觉拦截（执行验证硬门禁）")
        cp5 = CodePaper(os.path.join(tmp, "cp5.json"))
        ifs5 = FakeIFES()

        def llm_bad(*a, **k):
            return (CODE_BAD, TESTS_SUM)

        r5 = repair(cp5, TASK_SUM, llm_fn=llm_bad, ifs=ifs5)
        check("T5a 幻觉代码被拦(诚实降级miss+不上纸)",
              r5["layer"] == "miss" and r5["sinked"] is False
              and r5["verify"]["ok"] is False)
        check("T5b 底片留证（拦了什么可审计）",
              r5["ev_seq"] is not None
              and ifs5.replay("code_fix")[0]["data"]["verify"]["ok"] is False)
        rule5, _ = cp5.lookup(TASK_SUM)
        check("T5c 纸保持纯净", rule5 is None)

        # ---------- T6 v1 文本修法兼容 ----------
        print("[T6] v1 文本修法兼容")
        cp6 = CodePaper(os.path.join(tmp, "cp6.json"))
        ifs6 = FakeIFES()

        def llm_v1(*a, **k):
            return ("分母判空后再除", "high")

        r6 = repair(cp6, "除零错误怎么修", llm_fn=llm_v1, ifs=ifs6)
        check("T6a 留底片但不上纸（不可验证）",
              r6["layer"] == "llm" and r6["sinked"] is False
              and r6["ev_seq"] is not None)
        _, h6 = cp6.lookup("除零错误怎么修")
        check("T6b 纸没进", not h6)

        # ---------- T7 桥安全 ----------
        print("[T7] 桥安全（脏输入永不抛）")
        ok = True
        try:
            rs = [
                repair(None, TASK_EVEN, llm_fn=llm_spy),
                repair(cp6, None, llm_fn=llm_spy),
                repair(cp6, TASK_UP, llm_fn=None, ifs=ifs6),
                repair(cp6, TASK_UP, llm_fn=lambda *a: (_ for _ in ()).throw(RuntimeError("炸")), ifs=ifs6),
                repair(cp6, TASK_UP, llm_fn=lambda *a: None, ifs=ifs6),
                repair(cp6, TASK_UP, llm_fn=lambda *a: 12345, ifs=ifs6),
            ]
            ok = all(isinstance(x, dict) and x["layer"] == "miss" for x in rs)
        except Exception as e:
            ok = False
            print("    异常泄漏: %r" % e)
        check("T7 六种脏输入全部安全降级 miss 且永不抛", ok)

        # ---------- T8 夜间对账 ----------
        print("[T8] 采集→夜间蒸馏全链对账")
        cp8 = CodePaper(os.path.join(tmp, "cp8.json"))
        ifs8 = FakeIFES()
        record_fix(ifs8, TASK_UP, CODE_UP, tests=TESTS_UP)  # 合格
        record_fix(ifs8, TASK_SUM, CODE_BAD, tests=TESTS_SUM,
                   verify={"ok": False, "err": "case"})  # 幻觉
        record_fix(ifs8, "修除零", "分母判空", conf="high")  # v1 遗留无测试
        # since_seq 语义=严格大于（0 号事件需传 -1 才入账）
        acc = night_distill(ifs8, cp8, since_seq=-1)
        check("T8a 账目 added=1 skipped=2",
              acc["added"] == 1 and acc["skipped"] == 2, str(acc))
        check("T8b skip 分类留痕",
              acc["skip_reasons"]["verify_fail"] == 1
              and acc["skip_reasons"]["no_tests"] == 1)
        rule8, _ = cp8.lookup(TASK_UP)
        check("T8c 合格任务上纸可查", rule8 is not None)

        # ---------- T9 性能 ----------
        print("[T9] 性能（2000 规则命中 <5ms）")
        cp9 = CodePaper(os.path.join(tmp, "cp9.json"))
        tasks = ["合成任务变体 %d 号：计算第 %d 项" % (i, i) for i in range(2000)]
        for i, t in enumerate(tasks):
            cp9.learn_verified(t, "def func(x):\n    return %d" % i,
                               [{"args": [0], "expect": i}])
        probe = tasks[-1]
        t0 = time.perf_counter()
        r9 = repair(cp9, probe)
        dt_ms = (time.perf_counter() - t0) * 1000
        check("T9a 2000 规则命中路径 <5ms（实测 %.3fms）" % dt_ms,
              r9["layer"] == "code_paper" and dt_ms < 5.0)

        # ---------- 汇总 ----------
        print("")
        n_p, n_f = len(PASS), len(FAIL)
        print("==== 编程域修复闭环（切片2·v2）验收：%d PASS / %d FAIL ====" % (n_p, n_f))
        if FAIL:
            for name, _ in FAIL:
                print("  FAIL -> " + name)
        return 0 if n_f == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    code = main()
    print("EXIT_CODE=%d" % code)
    sys.exit(code)
