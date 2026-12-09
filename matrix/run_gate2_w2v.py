# -*- coding: utf-8 -*-
"""门禁②·真语义线对照实验（run_gate2_w2v.py，2026-11-27 bravo）。

== 背景与动机（v2→v4 归因链的直接下一步）==
门禁② v4 终态：编程执行一致率 65%（A+B），B组深改写词面天花板现形。
归因定论：生产 Embedder（char 2~3-gram TF-IDF）实为「实体词匹配」，
无中文改写泛化能力；五门拦低分是正确行为。出路=换真句向量。
本实验：不改 v4 冻结评测器一行代码（monkeypatch 挂 W2V），同一张
50 题考卷、同一套金标、同一套五门（gate_pick 单一真源，阈值分毫不动），
把语义兜底层的表征从 TF-IDF 换成 embed_w2v v2（Skip-gram+SIF，语料=
历史粮仓360条），量化「真语义表征值多少个百分点」。

== 预注册（跑前钉死，跑后不许改判据）==
基线：runs/answer_shadow/gate2/report.json（v4 冻结基线，mean_ab 动态读入）。
H1 主指标：w2v_full 线 mean_ab ≥ 基线 mean_ab + 0.05（+5pp）→ W2V_WIN
H1b 门禁线：w2v_full mean_ab ≥ 0.80 → 顺带报告是否达门禁②C1 线
H2 回归：幻觉拦截 15/15 × 3 种子（w2v 不影响 learn_verified 执行验证硬门）
H3 如实报：C 问答要点一致率（不设阈值）
C4 隔离：生产 runs/closedloop/paper.json 与 v4 冻结基线 report mtime 不变
分组记账：A组/B组分开算 rate（B组深改写是本次主考对象）

== 纪律 ==
- 五门 floor/margin/cov/unseen/intent 一律不动（冻结）。
- 生产隔离：所有落盘走 runs/gate2_w2v_shadow/ 与 runs/answer_shadow/gate2_w2v/，
  不碰 runs/gate2_42/43/44（v4 冻结产物）与生产纸。
- 结果如实报，无论正负——负结果同样落档（表征升级无效也是知识）。
"""
import io
import json
import os
import sys
import time

M = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, M)
os.chdir(M)

import run_gate2 as g2                      # noqa: E402  冻结评测器（只 patch 不改）
from embed_w2v import W2VEmbedder          # noqa: E402  真语义线 v2

SHADOW_RUNS = os.path.join(M, "runs", "gate2_w2v_shadow")
SHADOW_OUT = os.path.join(M, "runs", "answer_shadow", "gate2_w2v")
FROZEN_REPORT = os.path.join(M, "runs", "answer_shadow", "gate2", "report.json")
PROD_PAPER = os.path.join(M, "runs", "closedloop", "paper.json")
H1_DELTA = 0.05      # 预注册：+5pp 判 W2V_WIN
H1B_LINE = 0.80      # 预注册：门禁②C1 线
_G2_FROZEN_DIRS = [os.path.join(M, "runs", "gate2_%d" % s) for s in (42, 43, 44)]


class W2VSemIndex(g2.SemIndex):
    """SemIndex 同款五门，表征层换 W2VEmbedder（corpus=历史粮仓360条）。"""

    def __init__(self):
        super().__init__()
        self.emb.swap_embedder(W2VEmbedder(corpus="full", verbose=False))


def _grp_rate(res, grp):
    items = [d for d in res["detail"] if d.get("grp") == grp]
    ok = sum(1 for d in items if d.get("ok"))
    return ok, len(items)


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    print("== 门禁②·真语义线对照实验（TF-IDF 基线 vs w2v_full）==")

    # ---- C4 前置：基线存在性 + mtime 快照 ----
    assert os.path.exists(FROZEN_REPORT), "v4 冻结基线缺失: " + FROZEN_REPORT
    base = json.load(open(FROZEN_REPORT, encoding="utf-8"))
    base_ab = base["mean_ab"]
    before = {p: os.path.getmtime(p) for p in [PROD_PAPER, FROZEN_REPORT]
              if os.path.exists(p)}
    for d in _G2_FROZEN_DIRS:
        rp = os.path.join(d, "report.json")
        if os.path.exists(rp):
            before[rp] = os.path.getmtime(rp)

    # ---- patch：落盘隔离 + 表征替换（评测器代码零改动）----
    g2.RUNS = SHADOW_RUNS
    g2.OUT = SHADOW_OUT
    g2.SemIndex = W2VSemIndex
    os.makedirs(SHADOW_OUT, exist_ok=True)

    t0 = time.time()
    all_res = []
    for seed in g2.SEEDS:
        r = g2.run_seed(seed)
        all_res.append(r)
        a_ok, a_n = _grp_rate(r, "A")
        b_ok, b_n = _grp_rate(r, "B")
        print("seed=%d: A %d/%d | B %d/%d | A+B %d/%d (%.1f%%) | C %d/%d (%.1f%%) | "
              "幻觉拦截 %d/%d | 通道 %s" % (
                  seed, a_ok, a_n, b_ok, b_n, r["ab"]["pass"], r["ab"]["n"],
                  r["ab"]["rate"] * 100, r["c"]["pass"], r["c"]["n"],
                  r["c"]["rate"] * 100, r["injection"]["blocked"],
                  r["injection"]["total"], json.dumps(r["channel"], ensure_ascii=False)))

    mean_ab = sum(r["ab"]["rate"] for r in all_res) / len(all_res)
    mean_c = sum(r["c"]["rate"] for r in all_res) / len(all_res)
    grp_means = {}
    for grp in ("A", "B"):
        rates = [_grp_rate(r, grp) for r in all_res]
        grp_means[grp] = round(sum(o / n for o, n in rates) / len(rates), 4)

    # ---- 预注册判据 ----
    h1 = mean_ab >= base_ab + H1_DELTA
    h1b = mean_ab >= H1B_LINE
    h2 = all(r["injection"]["blocked"] == r["injection"]["total"] == 15 for r in all_res)
    after = {p: os.path.getmtime(p) for p in before}
    c4 = (before == after)

    print("---- 预注册判据（跑前钉死）----")
    print("基线(v4 tfidf): mean_ab=%.4f | w2v_full: mean_ab=%.4f (Δ=%+.1fpp)" % (
        base_ab, mean_ab, (mean_ab - base_ab) * 100))
    print("H1 主指标 w2v ≥ 基线+5pp: %s -> %s" % ("%.4f" % (base_ab + H1_DELTA),
                                                  "PASS" if h1 else "FAIL"))
    print("H1b 门禁②C1线 0.80: %.4f -> %s" % (mean_ab, "PASS" if h1b else "FAIL"))
    print("H2 幻觉拦截15x3回归: %s" % ("PASS" if h2 else "FAIL"))
    print("H3 C问答要点一致率(如实报): %.4f" % mean_c)
    print("C4 生产隔离(mtime零变动): %s" % ("PASS" if c4 else "FAIL"))
    print("A/B 分组均值: A=%.4f B=%.4f（B组深改写=主考对象）" % (
        grp_means["A"], grp_means["B"]))
    verdict = "EXPERIMENT_OK(H1=%s,H2=%s,C4=%s)" % (
        "WIN" if h1 else "NO_GAIN", "PASS" if h2 else "FAIL",
        "PASS" if c4 else "FAIL")
    print("VERDICT:", verdict)

    agg = {"gate": "门禁②真语义线对照实验(w2v_full vs tfidf基线)",
           "baseline_mean_ab": base_ab, "w2v_mean_ab": round(mean_ab, 4),
           "delta_pp": round((mean_ab - base_ab) * 100, 1),
           "w2v_mean_c": round(mean_c, 4),
           "grp_means": grp_means,
           "H1_win": h1, "H1b_gate_line": h1b, "H2_regression": h2,
           "H3_c_rate_report": True, "C4_isolation": c4,
           "verdict": verdict, "seeds": g2.SEEDS,
           "elapsed_sec": round(time.time() - t0, 1),
           "roots": [os.path.join(SHADOW_RUNS, "gate2_%d" % s) for s in g2.SEEDS]}
    with open(os.path.join(SHADOW_OUT, "report.json"), "w", encoding="utf-8") as f:
        json.dump(agg, f, ensure_ascii=False, indent=1)
    print("聚合落档:", os.path.join(SHADOW_OUT, "report.json"))

    # 逐题明细导出（3种子合并，供审计）
    with open(os.path.join(SHADOW_OUT, "detail.jsonl"), "w", encoding="utf-8") as f:
        for r in all_res:
            for d in r["detail"]:
                f.write(json.dumps(dict(d, seed=r["seed"]), ensure_ascii=False) + "\n")
    return 0 if (h2 and c4) else 1


if __name__ == "__main__":
    sys.exit(main())
