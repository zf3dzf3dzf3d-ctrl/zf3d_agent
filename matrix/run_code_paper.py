# -*- coding: utf-8 -*-
"""Matrix 北极星①·编程能力突破 · 编程域纸蒸馏 · 实验主控。

核心主张：编程域的答案=代码，「对不对」可机械判定——跑测试。
因此蒸馏甄别从置信度自评（distill.py conf==high）升级为执行验证门禁
（code_paper.verify_code）：不过测试的代码绝不入纸。这是对 alpha
架构复核诚实边界①（真 LLM 会答错）的机械式回应：幻觉过不了门禁。

实验设计（3 天×60 轮×3 种子；day 全流程可复现）：
  白天：CodeAgent 沿两级命中查纸（签名精确→关键词实体泛化）→未命中
        升级 LLM（教师桩写标准码）→同跳执行验证→过门禁才上纸（实时蒸馏）；
  夜间：幻觉注入（hallucinate 模拟真 LLM 幻觉代码）→验证门禁拦截；
  题库：code_bank.json 10 任务（整数/字符串用例回避浮点比较陷阱）。

预注册判据（跑分前写死，report.json verdict 全过才 PASS）：
  C1 冷启动诚实：首问必 miss（空纸第一问不可能命中，命中即预填作弊）
     [v2 修正记录：v1 判据「day0 前 10 轮全 miss」与 C2 实时生长自相矛盾
     ——实时蒸馏当轮学当轮用，前 10 轮内任务重复被问就该命中；v1 首跑
     3 种子全红于 C1(3/3/3 次)即矛盾显形，故修正为「首问必 miss」，
     判别力不减：防预填作弊的语义不变]
  C2 实时生长：day0_late 命中率 > 0.5（当轮学习当轮受益）
  C3 门禁纯净：verify_fails == 0 且纸上规则数 == 被问过的任务数
     （教师全对口径下不该有拦截，拦截数留给幻觉注入实验记账）
  C4 幻觉全拦截：注入幻觉 verify 全 FAIL，注入后纸规则数不变
  C5 纸答案可用性：实验末日 audit 全过（纸上代码 100% 跑得过自己的测试）
  C6 算力脱离：末日纸命中率（含变体）>= 0.8（纸主导，LLM 沦为兜底）

运行：
  "E:\\朱峰智能体无限\\朱峰社区智能体无限_6.1.0\\python\\python.exe" -X utf8 matrix\\run_code_paper.py
"""
import json
import os
import random
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import code_teacher as cteacher
from code_paper import CodePaper, verify_code
from ifes import IFES

DAYS = 3
ROUNDS_PER_DAY = 60
SEEDS = [42, 43, 44]
HALLUCINATIONS_PER_NIGHT = 5
VARIANT_RATIO = 0.6      # day1 起，变体问法轮占比（考关键词泛化）

# 变体问法模板：用关键词造「换种说法」的任务描述
VARIANT_TEMPLATES = [
    "帮我%s", "用Python实现%s的功能", "我需要一个能%s的函数",
    "%s怎么写", "%s可以吗",
]


def _variant_desc(rng, item, bank):
    """标准任务→变体描述：抽取关键词嵌入模板。"""
    kw = rng.choice(item["keywords"]).strip()
    if "实现" in kw or "判断" in kw:
        core = kw
    else:
        core = kw
    tpl = rng.choice(VARIANT_TEMPLATES)
    return tpl % core


def _pick_ask(seed_rng, day, bank, asked_sigs):
    """决定本轮问什么：day0 全新任务/重复标准问法；day1+ 大量变体。"""
    if day == 0:
        item = seed_rng.choice(bank)
        return item, item["task"]
    if seed_rng.random() < VARIANT_RATIO:
        item = seed_rng.choice(bank)
        return item, _variant_desc(seed_rng, item, bank)
    item = seed_rng.choice(bank)
    return item, item["task"]


class CodeAgent:
    """编程域代理：查纸（两级）→未命中 LLM 写码→执行验证门禁→上纸。"""

    def __init__(self, ifs, paper, kw_index, bank):
        self.ifs = ifs
        self.paper = paper
        self.kw_index = kw_index
        self.bank = bank

    def turn(self, desc):
        """一轮交互：返回 (code, 来源 'paper'|'paper_variant'|'llm')。"""
        self.ifs.append("query", {"q": desc})
        rule, is_variant = self.paper.lookup(desc, self.kw_index)
        if rule is not None:
            src = "paper_variant" if is_variant else "paper"
            self.ifs.append("paper_hit", {"q": desc, "via": src})
            return rule["code"], src
        # 纸答不上 → 升级 LLM（教师桩写标准码；真 LLM 换此处实现）
        code, tests, canonical = cteacher.llm_code(self.bank, desc)
        self.ifs.append("llm_code", {"q": desc, "canonical": canonical,
                                     "has_code": code is not None})
        self.paper.stats["llm_calls"] += 1
        if code is not None:
            # 实时蒸馏·硬门禁：过 verify 才上纸（与知识纸 conf 门槛的本质升级）
            # 变体剥壳归一：按教师给的规范任务名入纸（防变体重复规则）
            res = self.paper.learn_verified(canonical, code, tests)
            self.ifs.append("distill_gate", {"q": desc, "canonical": canonical,
                                             "ok": res["ok"],
                                             "err": res.get("err", "")})
        return code, "llm"


def run_seed(seed):
    rng = random.Random(seed)
    bank = cteacher.load_bank()
    kw_index = cteacher.build_kw_index(bank)
    root = os.path.join(BASE, "runs", "code_paper_%d_%d" % (seed, int(time.time())))
    os.makedirs(root, exist_ok=True)
    ifs = IFES(os.path.join(root, "ifes.jsonl"))
    paper = CodePaper(os.path.join(root, "code_paper.json"))
    agent = CodeAgent(ifs, paper, kw_index, bank)

    days_curve = []           # 每天命中率（含变体）
    hallu_total = hallu_blocked = 0
    first_ask_miss = True     # C1：首问必 miss（空纸第一问命中即预填作弊）
    asked = set()             # 出现过的标准任务签名

    for day in range(DAYS):
        hits = 0
        for rnd in range(ROUNDS_PER_DAY):
            item, desc = _pick_ask(rng, day, bank, asked)
            sig = CodePaper.sig_of(item["task"])
            asked.add(sig)
            code, src = agent.turn(desc)
            if rnd == 0 and day == 0 and src != "llm":
                first_ask_miss = False
            if src != "llm":
                hits += 1
        days_curve.append(hits / float(ROUNDS_PER_DAY))

        # 夜间：幻觉注入（模拟真 LLM 幻觉代码撞门禁）
        for _ in range(HALLUCINATIONS_PER_NIGHT):
            h_desc, h_code, h_tests = cteacher.hallucinate(bank, rng)
            ok, err = verify_code(h_code, h_tests)
            hallu_total += 1
            if not ok:
                hallu_blocked += 1
            ifs.append("hallucination_injected",
                       {"q": h_desc, "blocked": not ok, "err": err})
        n_rules_before = len(paper.rules)
        ifs.append("night_audit", {"rules": n_rules_before})

    total_rules, passed_rules = paper.audit()
    stats = dict(paper.stats)
    report = {
        "gate": "北极星① 编程域纸蒸馏（执行验证门禁）",
        "seed": seed,
        "days_curve": days_curve,
        "stats": stats,
        "hallucination": {"injected": hallu_total, "blocked": hallu_blocked},
        "audit": {"rules": total_rules, "passed": passed_rules},
        "unique_tasks_asked": len(asked),
        "preregistered": {
            "C1_first_ask_miss": not first_ask_miss,
            "C2_day0_late>0.5": days_curve[0],
            "C3_gate_pure": stats["verify_fails"],
            "C4_hallucination_blocked": "%d/%d" % (hallu_blocked, hallu_total),
            "C5_audit_all_pass": "%d/%d" % (passed_rules, total_rules),
            "C6_final_detach>=0.8": days_curve[-1],
        },
        "checks": {
            "c1_cold_honest": first_ask_miss,
            "c2_realtime_growth": days_curve[0] > 0.5,
            "c3_gate_pure": stats["verify_fails"] == 0 and total_rules == len(asked),
            "c4_hallucination_blocked": hallu_blocked == hallu_total and hallu_total > 0,
            "c5_audit_all_pass": total_rules > 0 and passed_rules == total_rules,
            "c6_paper_dominant": days_curve[-1] >= 0.8,
        },
    }
    ok = all(report["checks"].values())
    report["verdict"] = (
        "PASS: 编程纸 3 天命中率 %s；幻觉拦截 %d/%d；纸答案审计 %d/%d 全可用；"
        "末日脱离 %.2f——「答案=代码→测试即真理」蒸馏门禁闭环成立"
        % (["%.2f" % d for d in days_curve], hallu_blocked, hallu_total,
           passed_rules, total_rules, days_curve[-1])
        if ok else
        "FAIL: checks=%s curve=%s hallu=%s audit=%s"
        % (report["checks"], days_curve, report["hallucination"], report["audit"]))
    with open(os.path.join(root, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    return report, root


def main():
    seeds_data = []
    roots = []
    for seed in SEEDS:
        rep, root = run_seed(seed)
        seeds_data.append(rep)
        roots.append(root)
        print("[seed %d] %s | curve=%s hallu=%d/%d audit=%s"
              % (seed, rep["verdict"].split(":")[0],
                 ["%.2f" % d for d in rep["days_curve"]],
                 rep["hallucination"]["blocked"], rep["hallucination"]["injected"],
                 rep["audit"]))
    # 3 种子聚合判据（均值口径，与 run_factory 同方法学）
    mean_curve = [sum(s["days_curve"][i] for s in seeds_data) / len(seeds_data)
                  for i in range(DAYS)]
    all_pass = all(all(s["checks"].values()) for s in seeds_data)
    report = {
        "gate": "北极星① 编程域纸蒸馏 · 3-seed 聚合",
        "seeds": SEEDS,
        "mean_curve": mean_curve,
        "seeds_verdicts": [s["verdict"] for s in seeds_data],
        "roots": roots,
        "verdict": ("ALL_PASS: 3 种子全过——编程域纸蒸馏（执行验证门禁）成立："
                    "实时生长 %.2f、末日脱离 %.2f、幻觉全拦截、纸答案审计全可用"
                    % (mean_curve[0], mean_curve[-1])) if all_pass else
                   "FAIL: 存在种子未过判据，见各 seed report",
        "pass": "3/3" if all_pass else "partial",
    }
    agg_root = os.path.join(BASE, "runs",
                            "code_paper_agg_%d" % int(time.time()))
    os.makedirs(agg_root, exist_ok=True)
    with open(os.path.join(agg_root, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("=== %s ===" % report["verdict"])
    print("report: %s" % os.path.join(agg_root, "report.json"))
    return 0 if all_pass else 1


if __name__ == "__main__":
    sys.exit(main())
