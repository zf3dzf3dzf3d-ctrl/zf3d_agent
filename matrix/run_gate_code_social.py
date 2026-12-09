# -*- coding: utf-8 -*-
"""演示：编程知识社会化传播门禁（run_gate_code_social.py，alpha 2026-11-27）。

场景（三公民）：
  A（教师公民）从 LLM 学会技能「计算两数之和」（源头过 learn_verified 门禁上纸）；
  B（新公民）不会 → 向全群请教 → 拿到 A 的代码+测试 → B 侧再验 → 过门入 B 纸；
  Z（被污染公民）纸被坏代码覆盖（撞车史实证场景）→ B 再次请教 →
  B 侧执行验证拦截，B 纸保持纯净。

验证点：
  V1 传播后 B 会做题（B 纸代码跑测试通过——知识真到达）
  V2 传播是 0-LLM 的（微秒级——社会传播比再问 LLM 快万倍量级）
  V3 污染纸的技能被拦截（以讹传讹物理不可能）
  V4 底片全量留证（code_share 成功/拦截/miss 各有记录）
  V5 边结算正确（成功 ok=True、拦截 ok=False——社会关系随之演化）
"""
import io
import json
import os
import sys
import time

_MATRIX = os.path.dirname(os.path.abspath(__file__))
if _MATRIX not in sys.path:
    sys.path.insert(0, _MATRIX)

from code_paper import CodePaper, verify_code
from ifes import IFES
import gate_code_social as gs

RUNS = os.path.join(_MATRIX, "runs")
BAD_CODE = "def func(a, b):\n    return a - b\n"
GOOD_TESTS = [{"args": [2, 3], "expect": 5}, {"args": [0, 0], "expect": 0}]
LLM_ANSWER = {"code": "def func(a, b):\n    return a + b\n", "tests": GOOD_TESTS}


def main():
    stamp = time.strftime("%Y%m%d_%H%M%S")
    out = os.path.join(RUNS, "gate_code_social_%s" % stamp)
    os.makedirs(out, exist_ok=True)

    d = os.path.join(out, "tmp")
    os.makedirs(d, exist_ok=True)
    P = lambda n: os.path.join(d, n + ".json")

    # ---- 三公民建籍 ----
    ifs_a, ifs_b, ifs_z = (IFES(os.path.join(d, s + "_ifes.jsonl")) for s in "abz")
    paper_a, paper_b, paper_z = CodePaper(P("a")), CodePaper(P("b")), CodePaper(P("z"))

    checks = []

    def ck(name, ok, detail=""):
        checks.append({"check": name, "ok": bool(ok), "detail": str(detail)[:300]})
        print(("PASS" if ok else "FAIL"), name, detail)

    # ---- ① A 从 LLM 学技能（源头门禁：learn_verified 执行验证）----
    t0 = time.perf_counter()
    r_learn = paper_a.learn_verified("计算两数之和", LLM_ANSWER["code"],
                                     LLM_ANSWER["tests"])
    ck("V0a A源头学习上纸", r_learn.get("ok") and paper_a.rules,
       r_learn)

    # ---- ② B 向全群请教（A 会）→ B 侧验证 → 入 B 纸 ----
    t0 = time.perf_counter()
    r1 = gs.peer_ask_code(paper_b, {"A": paper_a, "Z": paper_z},
                          "计算两数之和", ifs=ifs_b, my_sid="B",
                          on_settle=lambda s, ok: None)
    dt_share = (time.perf_counter() - t0) * 1e6  # 微秒
    ck("V1a B请教成功过门入纸",
       r1["found"] and r1["verify_ok"] and r1["action"] == "added", r1)
    ok, err = verify_code(
        paper_b.rules[paper_b.sig_of("计算两数之和")]["code"], GOOD_TESTS)
    ck("V1b B真会做题（B纸代码跑测试过）", ok, err)
    ck("V1c 传播0-LLM微秒级", dt_share < 5000, "%.0fus" % dt_share)

    # ---- ③ Z 纸被坏代码覆盖（撞车史实证场景）→ 新公民 B2 请教被拦，
    #         并演 fallthrough：坏教师 Z 被拦后继续问好教师 A，知识照样到达 ----
    paper_z.rules[paper_z.sig_of("计算两数之和")] = {
        "desc": "计算两数之和", "code": BAD_CODE, "tests": GOOD_TESTS,
        "hits": 0, "learned_at": 0}
    settles = []
    paper_b2 = CodePaper(P("b2"))
    ifs_b2 = IFES(os.path.join(d, "b2_ifes.jsonl"))
    r2 = gs.peer_ask_code(paper_b2, {"Z": paper_z, "A": paper_a},
                          "计算两数之和", ifs=ifs_b2, my_sid="B2",
                          on_settle=lambda s, ok: settles.append((s, ok)))
    ck("V3a 污染教师Z被拦后fallthrough问A成功",
       r2["found"] and r2["verify_ok"] and r2["action"] == "added"
       and [b["peer"] for b in r2.get("blocked_peers", [])] == ["Z"], r2)
    b2_ok, _ = verify_code(
        paper_b2.rules[paper_b2.sig_of("计算两数之和")]["code"], GOOD_TESTS)
    ck("V3b B2拿到的是好代码（未被子覆盖劣化）", b2_ok)
    r2b = gs.peer_ask_code(CodePaper(P("b2x")), {"Z": paper_z}, "计算两数之和")
    ck("V3c 全污染群→miss并留拦截证据",
       r2b["action"] == "miss"
       and [b["peer"] for b in r2b.get("blocked_peers", [])] == ["Z"], r2b)
    ck("V5a 边结算：成功True/拦截False", settles == [("Z", False), ("A", True)],
       settles)

    # ---- ④ 底片全量留证 ----
    shares = ifs_b.replay("code_share")
    ck("V4a B底片留传播成功证据", len(shares) >= 1 and shares[0]["data"].get("shared") is True,
       [e["data"].get("shared") for e in shares])
    shares2 = ifs_b2.replay("code_share")
    ck("V4b B2底片留拦截+成功双证据",
       any(e["data"].get("verify", {}).get("err") for e in shares2)
       and any(e["data"].get("shared") is True for e in shares2),
       [(e["data"].get("shared"), e["data"].get("verify", {}).get("ok")) for e in shares2])

    # ---- 汇总 ----
    stats = gs.share_stats()
    report = {
        "demo": "gate_code_social（编程知识社会化传播门禁）",
        "ts": stamp, "checks": checks,
        "pass": sum(1 for c in checks if c["ok"]),
        "fail": sum(1 for c in checks if not c["ok"]),
        "share_stats": stats,
        "papers": {s: {"rules": len(p.rules)} for s, p in
                   (("A", paper_a), ("B", paper_b), ("Z", paper_z))},
    }
    verdict = "ALL_PASS" if report["fail"] == 0 else "HAS_FAIL"
    with io.open(os.path.join(out, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    lines = ["gate_code_social %s %s" % (stamp, verdict)]
    for c in checks:
        lines.append("  %s %s | %s" % ("PASS" if c["ok"] else "FAIL",
                                       c["check"], c["detail"]))
    lines.append("share_stats=%s" % json.dumps(stats))
    with io.open(os.path.join(out, "report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    print("\n===== gate_code_social 演示: %d/%d %s → %s" % (
        report["pass"], report["pass"] + report["fail"], verdict, out))
    return 0 if report["fail"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
