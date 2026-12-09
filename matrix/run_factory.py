# -*- coding: utf-8 -*-
"""Matrix 第三步·纸蒸馏工厂 · 实验主控。

实验设计（3 天×150 轮×3 种子，题库逐日开放 1/3=环境漂移扰动；实时化 v3）：
  白天：FactoryAgent 沿计算图决策 rule→skill→llm，逐跳记策略图；
  学习：live.learn_full 在每轮 LLM 应答的同一跳即时上纸（用户令：能力实时
  产生，保存在每时每刻与机器的对话之中）；
  夜间：night_shift 仅兜底巡检（幂等重扫），账目新增=0 即实时化审计证据。
  变体问法（考技能层泛化）：旧题重述（「X呢」「什么是X」等），占 50%。
验收（report.json verdict 全过才算 PASS，均基于种子均值；实时化 v3 口径）：
  ① day0 即时脱离：day0 脱离率 ≥ 0.5（纸当轮长出当轮受益；旧定时器口径下
    day0=0%，此检查必 FAIL——是实时化的判别性证据）
  ② 零夜间依赖：三夜兜底巡检新增规则/实体合计=0（学习全部实时完成）
  ③ 技能层净贡献：技能命中总数>0（变体问法被泛化技能接住）
  ④ 纸持续主导：末日脱离率 ≥ 0.8（rule+skill 占绝对多数，LLM 沦为兜底）
诚实边界：oracle 教师桩口径；实体抽取为确定性剥壳（非语义向量）。
"""
import json
import os
import random
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import oracle_teacher as teacher
from factory import FactoryAgent, night_shift
from ifes import IFES
from paper import Paper
from policy_graph import PolicyGraph
from skill_lib import SkillLib

DAYS = 3
ROUNDS_PER_DAY = 150
NEW_RATIO = 0.25          # 新题轮占比（环境漂移扰动）
VARIANT_RATIO = 0.5       # 变体问法轮占比（考技能层泛化）
SEEDS = [42, 43, 44]      # 3 种子重复实验，均值曲线做验收

# 变体问法模板：对题库标准问法做「重述」——专门考技能层的泛化能力
VARIANT_TEMPLATES = [
    "%s呢", "%s吗", "什么是%s", "%s指什么",
]


def _variant(q):
    """标准问法→变体问法（剥壳归一后应回到同一实体）。"""
    core = str(q).rstrip("？?。")
    return random.choice(VARIANT_TEMPLATES) % core


def run_one(seed, run_dir):
    """单种子完整实验。返回逐日统计列表。"""
    bank = teacher.load_bank()
    n = len(bank)
    per_day_new = max(1, n // DAYS)

    ifs = IFES(os.path.join(run_dir, "ifes.jsonl"))
    paper = Paper(os.path.join(run_dir, "paper.json"))
    skill = SkillLib(os.path.join(run_dir, "skill.json"))
    graph = PolicyGraph(os.path.join(run_dir, "graph.json"))
    agent = FactoryAgent(ifs, paper, skill, graph, bank)

    per_day = []
    night_added = 0
    random.seed(seed)
    since_seq = ifs.size()
    for day in range(DAYS):
        known = [it["q"] for it in bank[:per_day_new * (day + 1)]]
        fresh = [it["q"] for it in bank[per_day_new * day:per_day_new * (day + 1)]]
        qs = []
        for _ in range(ROUNDS_PER_DAY):
            if fresh and random.random() < NEW_RATIO:
                qs.append(random.choice(fresh))   # 新题（漂移扰动）
            elif random.random() < VARIANT_RATIO:
                # 变体问法（考技能层泛化）：旧题重述，剥壳归一应回同一实体
                qs.append(_variant(random.choice(known)))
            else:
                qs.append(random.choice(known))   # 旧题复现
        counts = {"rule": 0, "skill": 0, "llm": 0}
        for q in qs:
            src = agent.turn(q)[1]
            counts["rule" if src == "rule" else ("skill" if src == "skill" else "llm")] += 1
        total = float(ROUNDS_PER_DAY)
        per_day.append({
            "day": day,
            "rule_hits": counts["rule"],
            "skill_hits": counts["skill"],
            "llm_calls": counts["llm"],
            "detach_rate": round((counts["rule"] + counts["skill"]) / total, 4),
            "llm_ratio": round(counts["llm"] / total, 4),
            "skill_ratio": round(counts["skill"] / total, 4),
        })
        night = night_shift(ifs, paper, skill, graph, day, since_seq=since_seq)
        night_added += night["rules"]["added"] + night["entities_added"]
        since_seq = ifs.size()
    return per_day, night_added


def main():
    bank = teacher.load_bank()
    run_id = time.strftime("factory_%Y%m%d_%H%M%S")
    root = os.path.join(BASE, "runs", run_id)
    os.makedirs(root, exist_ok=True)

    seeds_data = []
    for seed in SEEDS:
        sd = os.path.join(root, "seed%d" % seed)
        os.makedirs(sd, exist_ok=True)
        per_day, night_added = run_one(seed, sd)
        seeds_data.append({"seed": seed, "per_day": per_day,
                           "night_added": night_added,
                           "skill_total": sum(d["skill_hits"] for d in per_day),
                           "skill_entities": SkillLib(
                               os.path.join(sd, "skill.json")).size(),
                           "paper_rules": Paper(
                               os.path.join(sd, "paper.json")).size(),
                           "edge_share_skill_llm": [s["share"]["skill->llm"]
                                                    for s in PolicyGraph(
                               os.path.join(sd, "graph.json")).edge_log]})

    # 3 种子均值曲线
    mean = {}
    for k in ("detach_rate", "llm_ratio", "skill_ratio"):
        mean[k] = [round(sum(s["per_day"][d][k] for s in seeds_data) / len(seeds_data), 4)
                   for d in range(DAYS)]
    mean_skill_llm = [round(sum(s["edge_share_skill_llm"][d] for s in seeds_data) / len(seeds_data), 4)
                      for d in range(DAYS)]
    detaches = mean["detach_rate"]
    llms = mean["llm_ratio"]

    report = {
        "run_id": run_id, "days": DAYS, "rounds_per_day": ROUNDS_PER_DAY,
        "seeds": SEEDS, "method": "3-seed mean (per-seed data in seed*/)",
        "per_seed": seeds_data,
        "mean": {"detach_rates": detaches, "llm_ratios": llms,
                 "skill_ratios": mean["skill_ratio"],
                 "edge_share_skill_llm": mean_skill_llm},
        "skill_total_hits": sum(s["skill_total"] for s in seeds_data),
        "checks": {
            "c1_live_day0_detach": detaches[0] >= 0.5,
            "c2_zero_night_growth": sum(s["night_added"]
                                        for s in seeds_data) == 0,
            "c3_skill_net": report_skill_net(seeds_data),
            "c4_paper_dominant": detaches[-1] >= 0.8,
        },
    }
    ok = all(report["checks"].values())
    report["verdict"] = (
        "PASS: 实时化3种子均值——day0即脱离 %s（当轮学习当轮受益），三夜兜底"
        "新增合计 %d 条（零夜间依赖）；技能层净命中 %d 次；末日脱离率 %.2f "
        "纸主导——纸三级形态+实时生长闭环成立"
        % (detaches, sum(s["night_added"] for s in seeds_data),
           report["skill_total_hits"], detaches[-1])
        if ok else
        "FAIL: checks=%s mean_detaches=%s" % (report["checks"], detaches))
    with open(os.path.join(root, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("=== %s ===" % report["verdict"])
    print("report: %s" % os.path.join(root, "report.json"))
    return report


def report_skill_net(seeds_data):
    return sum(s["skill_total"] for s in seeds_data) > 0


if __name__ == "__main__":
    main()
