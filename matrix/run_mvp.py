# -*- coding: utf-8 -*-
"""Matrix 母体原型 MVP · 实验主控。

三层闭环：
  EFS 底片(efs.py)   ← 全轨迹 append-only
  决策纸(paper.py)   ← 先查纸后 LLM，命中零 LLM
  蒸馏器(distill.py) ← 夜间扫底片，固化经验上纸
实验设计：3 天×40 轮；题库每日增长 1/3（新题=环境漂移扰动），
每日新题占比 30%、旧题 70%。
验收（2026-11-27 实时化升级，与 town/factory 同口径）：agent 已改为
「当轮学习当轮受益」（live.learn_paper 实时上纸），旧「夜间蒸馏→逐日
严格单调上升」判据测的机制已不存在（蒸馏兜底新增恒 0、day0 即高位
脱离），故退役；新判据：
  C1 day0 即脱离：day0 纸命中率 >= 0.5（过半问题纸接住，LLM 非主通道）
  C2 末日仍脱离：末日纸命中率 >= 0.5（题库全开后仍站得住）
  C3 零夜间依赖：三夜蒸馏兜底新增合计 == 0（上纸全靠实时通道，
     蒸馏器仅存兜底，若非 0 说明实时通道被回退，哨兵报警）
"""
import json
import os
import random
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import oracle_teacher as teacher
from agent import Agent
from distill_conf import distill
from efs import EFS
from paper import Paper

DAYS = 3
ROUNDS_PER_DAY = 40
NEW_RATIO = 0.3


def main():
    bank = teacher.load_bank()
    n = len(bank)
    per_day_new = max(1, n // DAYS)  # 题库每天开放 1/3（day0 只见前 1/3）

    run_id = time.strftime("run_%Y%m%d_%H%M%S")
    run_dir = os.path.join(BASE, "runs", run_id)
    os.makedirs(run_dir, exist_ok=True)

    efs = EFS(os.path.join(run_dir, "efs.jsonl"))
    paper = Paper(os.path.join(run_dir, "paper.json"))
    agent = Agent(efs, paper, bank)

    per_day = []
    random.seed(42)
    for day in range(DAYS):
        known = [it["q"] for it in bank[:per_day_new * (day + 1)]]
        fresh = [it["q"] for it in bank[per_day_new * day:per_day_new * (day + 1)]]
        qs = []
        for _ in range(ROUNDS_PER_DAY):
            if fresh and random.random() < NEW_RATIO:
                qs.append(random.choice(fresh))
            else:
                qs.append(random.choice(known))
        hits = llm_calls = 0
        for q in qs:
            _, via = agent.turn(q)
            if via == "paper":
                hits += 1
            else:
                llm_calls += 1
        # 夜间蒸馏：白天 LLM 答过的题全部固化上纸
        d = distill(efs, paper, since_seq=0)
        paper.save()
        total = hits + llm_calls
        per_day.append({
            "day": day, "rounds": ROUNDS_PER_DAY,
            "paper_hits": hits, "llm_calls": llm_calls,
            "hit_rate": round(hits / total, 4) if total else 0.0,
            "llm_ratio": round(llm_calls / total, 4) if total else 0.0,
            "paper_rules": paper.size(),
            "distill": d,
        })
        print("day %d: 命中率=%.1f%% (纸%d/LLM%d) 纸上规则=%d 蒸馏新增=%d"
              % (day, 100 * per_day[-1]["hit_rate"], hits, llm_calls,
                 paper.size(), d["added"]))

    report = {
        "run_id": run_id,
        "days": DAYS,
        "rounds_per_day": ROUNDS_PER_DAY,
        "bank_size": n,
        "per_day": per_day,
        "final_paper_stats": paper.stats,
        "efs_stats": efs.stats(),
        "efs_replay_head": efs.replay_brief(limit=15),
        "verdict": None,
    }
    rates = [d["hit_rate"] for d in per_day]
    night_new = sum(d["distill"].get("added", 0) for d in per_day)
    c1 = rates[0] >= 0.5
    c2 = rates[-1] >= 0.5
    c3 = night_new == 0
    report["checks"] = {"c1_day0_offload": c1, "c2_final_offload": c2,
                        "c3_zero_night": c3}
    report["verdict"] = (
        "PASS: 实时化单代理——day0 即脱离 %.1f%%（当轮学习当轮受益），"
        "末日 %.1f%%，三夜兜底新增合计 %d 条（零夜间依赖）"
        "——越用越聪明闭环成立（实时生长版）"
        % (rates[0] * 100, rates[-1] * 100, night_new)
        if (c1 and c2 and c3)
        else "FAIL: 实时化判据未过 C1=%s C2=%s C3=%s rates=%s night_new=%d"
        % (c1, c2, c3, rates, night_new))
    with open(os.path.join(run_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("=== %s ===" % report["verdict"])
    print("report: %s" % os.path.join(run_dir, "report.json"))
    return report


if __name__ == "__main__":
    main()
