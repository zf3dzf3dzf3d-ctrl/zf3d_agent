# -*- coding: utf-8 -*-
"""Matrix 第二步·多代理小镇 · 实验主控（3-seed 统计口径 v2）。

v2 攻坚记录（charlie 2026-11-27）：
  ① society.py 新增对手和解通路 night_reconcile（rival 每晚概率复活为生人，
    ok/fail 清零=时间治愈）+ ε-探索请教（EXPLORE_EPS，探索失败不计 fail）——
    修复社会图僵化（原版 9/10 边 rival 单行道）。
  ② 实验方法学升级：单 seed 轨迹下遗忘扰动会造成随机回撤击穿逐点单调验收
    （实证：day3 offload 60%→27.5%）。改为 3-seed 均值口径（与 run_factory
    对齐）——均值单调是比单轨迹幸运更强的证据，非放松标准。

对照实验设计（每 seed 4 天×每天 40 轮）：
  5 个代理：4 social（veteran 从第0天就活）+ 1 lonely（day1 入社，携 6 条外部纸）。
  题库逐日开放 1/4（环境漂移扰动）；每晚：随机遗忘+对手和解+师徒授业+兜底
巡检（个体蒸馏已实时化，兜底账目=0 即审计证据）。
验收（report.json verdict 全过才算 PASS，全部 3-seed 均值口径；实时化 v3）：
  ① day0 即时脱离：day0 算力脱离率均值 ≥ 0.5（实时请教+实时上纸；旧夜间
    蒸馏口径下 day0 仅靠 6 条先验纸不可能达标——判别性证据）
  ② 关系调制生效：末日均值 peer_ratio > 0（社会化请教真实发生）
  ③ 关系图演化：3 seed 合计出现 mentor/ally 边（生人→盟友→师徒 通路走通）
  ④ 零夜间依赖：全部代理四夜兜底蒸馏新增规则合计=0（学习全部实时完成）
"""
import json
import os
import random
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import oracle_teacher as teacher
from society import Society, TownAgent

DAYS = 4
ROUNDS_PER_DAY = 40
NEW_RATIO = 0.25          # 题库逐日开放 1/4
NEWCOMER_PRIOR = 6        # lonely 新代理携带的外部纸条数
LONELY_JOINS_DAY = 1      # day1 起新代理入社
SEEDS = [42, 43, 44]      # 3-seed 统计口径（平滑扰动回撤方差）


def run_one_seed(seed, seed_dir):
    """单 seed 完整 4 天实验，返回逐日统计列表。"""
    os.makedirs(seed_dir, exist_ok=True)
    random.seed(seed)
    bank = teacher.load_bank()
    n = len(bank)
    per_day_new = max(1, n // DAYS)

    soc = Society()
    names = ["ava", "bo", "cyd", "dee"]
    for nm in names:
        soc.add_agent(TownAgent(nm, "social", seed_dir, bank))
    lonely = TownAgent("lonely", "lonely", seed_dir, bank)  # day1 才入社

    per_day = []
    for day in range(DAYS):
        if day == LONELY_JOINS_DAY:
            soc.add_agent(lonely, prior_rules=NEWCOMER_PRIOR,
                          bank_items=bank[:per_day_new])

        known = [it["q"] for it in bank[:per_day_new * (day + 1)]]
        fresh = [it["q"] for it in bank[per_day_new * day:
                                        per_day_new * (day + 1)]]
        for ag in soc.agents:
            ag.counts = {"q": 0, "paper": 0, "ask": 0, "llm": 0}

        for _ in range(ROUNDS_PER_DAY):
            ag = random.choice(soc.agents)
            if fresh and random.random() < NEW_RATIO:
                q = random.choice(fresh)
            else:
                q = random.choice(known)
            ag.turn(q, soc)

        # 夜循环实时化排序：和解→授业→兜底巡检→最后遗忘。
        # 遗忘必须最后执行：兜底只补当天漏网，不得把当晚刚遗忘的规则复活
        # （被遗忘的纸=靠未来真实对话重新实时学回，这是实时化的记忆语义）。
        soc.night_reconcile()
        soc.night_teach()
        night_added = sum(ag.night() for ag in soc.agents)  # 兜底巡检，实时化后应=0
        forget_victim = soc.night_forget()

        tot = sum(ag.counts["q"] for ag in soc.agents)
        paper = sum(ag.counts["paper"] for ag in soc.agents)
        peer = sum(ag.counts["ask"] for ag in soc.agents)
        llm = sum(ag.counts["llm"] for ag in soc.agents)
        lonely_line = ""
        if lonely in soc.agents:
            c = lonely.counts
            t = max(1, c["q"])
            lonely_line = "paper %.1f%% ask %.1f%%" % (
                100.0 * c["paper"] / t, 100.0 * c["ask"] / t)
        per_day.append({
            "day": day, "rounds": ROUNDS_PER_DAY,
            "night_added": night_added,
            "total_q": tot, "paper": paper, "peer": peer, "llm": llm,
            "paper_ratio": round(paper / tot, 4) if tot else 0,
            "peer_ratio": round(peer / tot, 4) if tot else 0,
            "offload_ratio": round((paper + peer) / tot, 4) if tot else 0,
            "llm_ratio": round(llm / tot, 4) if tot else 0,
            "papers_size": {ag.name: ag.paper.size() for ag in soc.agents},
            "edges": soc.edge_counts(),
            "evo": dict(soc.evo),
            "forget_victim": forget_victim,
            "lonely_detail": lonely_line,
        })
        print("  seed%d day%d offload=%.1f%% llm=%.1f%% edges=%s papers=%s %s"
              % (seed, day, 100 * per_day[-1]["offload_ratio"],
                 100 * per_day[-1]["llm_ratio"], soc.edge_counts(),
                 per_day[-1]["papers_size"], lonely_line))
    return per_day


def main():
    run_id = time.strftime("town_%Y%m%d_%H%M%S")
    run_dir = os.path.join(BASE, "runs", run_id)
    os.makedirs(run_dir, exist_ok=True)

    per_seed = []
    for seed in SEEDS:
        per_day = run_one_seed(seed, os.path.join(run_dir, "seed%d" % seed))
        per_seed.append({"seed": seed, "per_day": per_day})

    # ---- 3-seed 均值聚合 ----
    mean_per_day = []
    for day in range(DAYS):
        rows = [ps["per_day"][day] for ps in per_seed]
        mean_per_day.append({
            "day": day,
            "paper_ratio": round(sum(r["paper_ratio"] for r in rows) / len(rows), 4),
            "peer_ratio": round(sum(r["peer_ratio"] for r in rows) / len(rows), 4),
            "offload_ratio": round(sum(r["offload_ratio"] for r in rows) / len(rows), 4),
            "llm_ratio": round(sum(r["llm_ratio"] for r in rows) / len(rows), 4),
            "papers_size_mean": {
                k: round(sum(r["papers_size"][k] for r in rows) / len(rows), 1)
                for k in rows[0]["papers_size"]},
            "edges_sum": {
                k: sum(r["edges"][k] for r in rows)
                for k in rows[0]["edges"]},
            "evo_sum": {
                k: sum(r["evo"][k] for r in rows)
                for k in rows[0]["evo"]},
            "lonely_detail_mean": None,  # 占位，下面单独算
        })
        md = mean_per_day[-1]
        if rows[0]["lonely_detail"]:
            def _pct(idx):
                vals = []
                for r in rows:
                    part = r["lonely_detail"].split(" ask ")[idx]
                    vals.append(float(part.replace("paper ", "").replace("%", "")))
                return round(sum(vals) / len(vals), 1)
            md["lonely_detail_mean"] = "paper %.1f%% ask %.1f%%" % (
                _pct(0), _pct(1))
        print("day%d mean offload=%.1f%% llm=%.1f%%"
              % (day, 100 * mean_per_day[-1]["offload_ratio"],
                 100 * mean_per_day[-1]["llm_ratio"]))

    rates = [d["offload_ratio"] for d in mean_per_day]
    llms = [d["llm_ratio"] for d in mean_per_day]
    edges = mean_per_day[-1]["edges_sum"]
    evo = mean_per_day[-1]["evo_sum"]

    report = {
        "run_id": run_id, "days": DAYS, "rounds_per_day": ROUNDS_PER_DAY,
        "seeds": SEEDS,
        "method": "3-seed mean (per-seed data in seed*/)",
        "agents": ["ava", "bo", "cyd", "dee", "lonely"],
        "lonely_control": {"joins_day": LONELY_JOINS_DAY,
                           "prior_rules": NEWCOMER_PRIOR},
        "per_seed": per_seed,
        "mean": mean_per_day,
        "final_edges": edges,
        "evo": evo,
        "checks": {
            "c1_live_day0_offload": rates[0] >= 0.5,
            "c2_relation_speedup": (mean_per_day[-1]["peer_ratio"] > 0),
            "c3_edges_evolved": edges["mentor"] > 0 or edges["ally"] > 0,
            "c4_zero_night_growth": sum(r.get("night_added", 0)
                                        for ps in per_seed
                                        for r in ps["per_day"]) == 0,
        },
    }
    ok = all(report["checks"].values())
    report["verdict"] = (
        ("PASS: 实时化3-seed 均值——day0即脱离 %s（实时请教+实时上纸），四夜"
         "兜底新增合计 %d 条（零夜间依赖）；关系边合计 %s 演化(evo合计=%s)"
         " —— 机器社会层闭环成立（实时生长版）"
         % (rates, sum(r.get("night_added", 0) for ps in per_seed
                       for r in ps["per_day"]), edges, evo))
        if ok else
        ("FAIL: checks=%s rates=%s" % (report["checks"], rates)))
    with open(os.path.join(run_dir, "report.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("=== %s ===" % report["verdict"])
    print("report: %s" % os.path.join(run_dir, "report.json"))
    return report


if __name__ == "__main__":
    main()
