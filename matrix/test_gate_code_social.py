# -*- coding: utf-8 -*-
"""编程知识社会化传播门禁 · 单元测试（test_gate_code_social.py，alpha 2026-11-27）。

自写 runner（环境无 pytest，与 test_code_paper.py 同风格）。
预注册验收口径（先写测试后跑通，防过拟合）：
  S1 请教命中传播：A 纸有技能 → B 请教 → B 侧重验过门 → B 纸多了该技能
  S2 无测试拒传播：命中但无 tests → refused，不入 B 纸
  S3 坏代码拦传播：A 纸代码不过 B 侧测试 → blocked，B 纸纯净
  S4 全群不会：nobody_knows，边结算 fail
  S5 变体命中：B 换说法经 kw_index 接住
  S6 底片留证：code_share 事件 shared=True/False 全量留
  S7 边结算回调：成功 ok=True、拦截 ok=False
  S8 永不抛：烂输入全收（None纸/空群/烂task）
  S9 幂等重传：同技能二次传播=updated 不劣化
"""
import io
import json
import os
import sys
import tempfile

_MATRIX = os.path.dirname(os.path.abspath(__file__))
if _MATRIX not in sys.path:
    sys.path.insert(0, _MATRIX)

import gate_code_social as gs
from code_paper import CodePaper
from ifes import IFES

PASS = FAIL = 0
FAILS = []


def _ok(name, why=""):
    global PASS
    PASS += 1
    print("  PASS", name, why if why else "")


def _no(name, why=""):
    global FAIL
    FAIL += 1
    FAILS.append(name)
    print("  FAIL", name, why)


def _tmp(tag):
    return os.path.join(tempfile.gettempdir(), "gcs_%d_%s.json" % (os.getpid(), tag))


GOOD_CODE = "def func(a, b):\n    return a + b\n"
GOOD_TESTS = [{"args": [2, 3], "expect": 5}, {"args": [0, 0], "expect": 0}]
BAD_CODE = "def func(a, b):\n    return a - b\n"   # 乘法冒充加法同款：教师纸含坏实现


def _paper(path, desc, code, tests, learn=True):
    p = CodePaper(path)
    if learn:
        p.learn_verified(desc, code, tests)
    return p


def main():
    print("[S1] 请教命中传播")
    try:
        pa = _paper(_tmp("a1"), "计算两数之和", GOOD_CODE, GOOD_TESTS)
        pb = CodePaper(_tmp("b1"))
        r = gs.peer_ask_code(pb, {"A": pa}, "计算两数之和")
        ok = r["verify_ok"] and pb.sig_of("计算两数之和") in pb.rules
        (_ok if ok else _no)("S1a B纸学到技能", str(r))
        # 学到的代码真跑
        rule = pb.rules[pb.sig_of("计算两数之和")]
        ok2 = gs.verify_code(rule["code"], rule["tests"])[0]
        (_ok if ok2 else _no)("S1b B纸代码可执行")
    except Exception as e:
        _no("S1 异常", repr(e))

    print("[S2] 无测试拒传播（单教师群→miss，账本记 no_tests，不入纸）")
    try:
        pa = CodePaper(_tmp("a2"))
        pa.rules[pa.sig_of("黑盒任务")] = {"desc": "黑盒任务", "code": GOOD_CODE,
                                           "tests": [], "hits": 0, "learned_at": 0}
        pb = CodePaper(_tmp("b2"))
        r = gs.peer_ask_code(pb, {"A": pa}, "黑盒任务")
        ok = (r["action"] in ("miss", "refused")
              and pb.sig_of("黑盒任务") not in pb.rules)
        (_ok if ok else _no)("S2a 拒传播且不入纸", str(r))
        ok2 = gs.share_stats()["no_tests"] >= 1
        (_ok if ok2 else _no)("S2b 账本记 no_tests")
    except Exception as e:
        _no("S2 异常", repr(e))

    print("[S3] 坏代码拦传播（模拟教师纸被覆盖污染——撞车史实证场景）")
    try:
        pa = CodePaper(_tmp("a3"))
        pa.rules[pa.sig_of("两数求和")] = {  # 绕过源头门禁：直接塞坏代码（模拟覆盖事故）
            "desc": "两数求和", "code": BAD_CODE, "tests": GOOD_TESTS,
            "hits": 0, "learned_at": 0}
        pg = CodePaper(_tmp("a3g"))  # 好教师：拦截后 fallthrough 应问到他
        pg.learn_verified("两数求和", GOOD_CODE, GOOD_TESTS)
        pb = CodePaper(_tmp("b3"))
        r = gs.peer_ask_code(pb, {"A": pa, "G": pg}, "两数求和")
        ok = (r["found"] and r["verify_ok"] and r["action"] == "added"
              and pb.sig_of("两数求和") in pb.rules
              and r.get("blocked_peers") == [{"peer": "A", "err": r["blocked_peers"][0]["err"] if r.get("blocked_peers") else ""}])
        (_ok if ok else _no)("S3a 拦A后fallthrough问G成功",
                             str((r.get("blocked_peers"), r["action"])))
        ok2 = gs.share_stats()["verify_blocked"] >= 1
        (_ok if ok2 else _no)("S3b 账本记 verify_blocked")
        r_all_bad = gs.peer_ask_code(CodePaper(_tmp("b3x")),
                                     {"A": pa}, "两数求和")
        ok3 = (r_all_bad["action"] == "miss" and not r_all_bad["found"]
               and [b["peer"] for b in r_all_bad.get("blocked_peers", [])] == ["A"])
        (_ok if ok3 else _no)("S3c 全坏教师群→miss带拦截证据",
                              str(r_all_bad.get("blocked_peers")))
    except Exception as e:
        _no("S3 异常", repr(e))

    print("[S4] 全群不会")
    try:
        pe = CodePaper(_tmp("e4"))
        pb = CodePaper(_tmp("b4"))
        settles = []
        r = gs.peer_ask_code(pb, {"E": pe}, "没人会的任务",
                             on_settle=lambda s, ok: settles.append((s, ok)))
        ok = (not r["found"] and r["action"] == "miss"
              and settles == [(None, False)])
        (_ok if ok else _no)("S4a miss+结算fail", str(r))
    except Exception as e:
        _no("S4 异常", repr(e))

    print("[S5] 变体命中")
    try:
        pa = _paper(_tmp("a5"), "计算两数之和", GOOD_CODE, GOOD_TESTS)
        pb = CodePaper(_tmp("b5"))
        kw = {"两数": pb.sig_of("计算两数之和")}
        r = gs.peer_ask_code(pb, {"A": pa}, "两数相加怎么写", kw_index=kw)
        ok = (r["found"] and r["variant"] and r["verify_ok"]
              and pb.sig_of("计算两数之和") in pb.rules)
        (_ok if ok else _no)("S5a kw_index变体传播", str(r))
    except Exception as e:
        _no("S5 异常", repr(e))

    print("[S6] 底片留证")
    try:
        d = tempfile.mkdtemp()
        ifs_b = IFES(os.path.join(d, "ifes_b.jsonl"))
        pa = _paper(_tmp("a6"), "计算两数之和", GOOD_CODE, GOOD_TESTS)
        pb = CodePaper(_tmp("b6"))
        gs.peer_ask_code(pb, {"A": pa}, "计算两数之和", ifs=ifs_b, my_sid="B")
        pb2 = CodePaper(_tmp("b6x"))
        r2 = gs.peer_ask_code(pb2, {"A": pa}, "两数求和", ifs=ifs_b, my_sid="B")  # miss
        evs = [e for e in ifs_b.replay("code_share")]
        ok = (len(evs) == 2 and evs[0]["data"].get("shared") is True
              and evs[1]["data"].get("shared") is False
              and evs[0]["data"].get("from") == "A"
              and evs[0]["data"].get("to") == "B")
        (_ok if ok else _no)("S6a code_share全量留证", str(evs)[:200])
    except Exception as e:
        _no("S6 异常", repr(e))

    print("[S7] 边结算回调（好教师True/污染教师False）")
    try:
        pa = _paper(_tmp("a7"), "计算两数之和", GOOD_CODE, GOOD_TESTS)
        pz = CodePaper(_tmp("z7"))
        pz.rules[pz.sig_of("计算两数之和")] = {  # 覆盖污染同款
            "desc": "计算两数之和", "code": BAD_CODE, "tests": GOOD_TESTS,
            "hits": 0, "learned_at": 0}
        settles = []
        gs.peer_ask_code(CodePaper(_tmp("b7a")), {"A": pa}, "计算两数之和",
                         on_settle=lambda s, ok: settles.append((s, ok)))
        gs.peer_ask_code(CodePaper(_tmp("b7z")), {"Z": pz}, "计算两数之和",
                         on_settle=lambda s, ok: settles.append((s, ok)))
        ok = settles == [("A", True), ("Z", False)]
        (_ok if ok else _no)("S7a 成功/拦截分别结算", str(settles))
    except Exception as e:
        _no("S7 异常", repr(e))

    print("[S8] 永不抛")
    try:
        r1 = gs.peer_ask_code(None, {}, "x")
        r2 = gs.peer_ask_code(CodePaper(_tmp("b8")), {}, "x")
        r3 = gs.peer_ask_code(CodePaper(_tmp("b8")), {"A": None}, "")
        r4 = gs.peer_ask_code(CodePaper(_tmp("b8")), {"A": "not_a_paper"}, "x")
        ok = all(isinstance(x, dict) and "action" in x
                 for x in (r1, r2, r3, r4))
        (_ok if ok else _no)("S8a 烂输入全收", str([r1, r2, r3, r4])[:200])
    except Exception as e:
        _no("S8 异常", repr(e))

    print("[S9] 幂等重传（二次请教 self_known 短路）")
    try:
        pa = _paper(_tmp("a9"), "计算两数之和", GOOD_CODE, GOOD_TESTS)
        pb = CodePaper(_tmp("b9"))
        r1 = gs.peer_ask_code(pb, {"A": pa}, "计算两数之和")
        r2 = gs.peer_ask_code(pb, {"A": pa}, "计算两数之和")
        ok = (r1["action"] == "added" and r2["action"] == "known"
              and r2["from"] == "self" and len(pb.rules) == 1)
        (_ok if ok else _no)("S9a added→known短路", str((r1["action"], r2["action"])))
    except Exception as e:
        _no("S9 异常", repr(e))

    print("\n===== gate_code_social 预注册验收: %d PASS / %d FAIL =====" % (PASS, FAIL))
    if FAILS:
        print("  FAIL:", ", ".join(FAILS))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
