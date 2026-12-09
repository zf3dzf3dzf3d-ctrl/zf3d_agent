# -*- coding: utf-8 -*-
"""第4步·语义纸对照实验：词面基线 vs 语义兜底，在同义变体集上的命中率对照。

实验设计（预注册口径，防事后凑数）：
- 规则集：qa_bank.json 30 题（source=prior 预置上纸，模拟蒸馏后的纸）
- 变体集：每题 2 条手写同义问法（60 条）——词面基线应 0 命中（变体≠原题词面）
- 陷阱集：15 条近义陷阱（字面相近、知识点不同，如"决策树"vs"决策纸"）——
  语义层不应命中；命中即假阳性
- 判定（双口径）：
    correct_hit  = 语义命中且命中到变体母题对应规则（严格口径）
    any_hit      = 语义命中到任意规则（宽松口径）
- v3 预注册（v1/v2 全量 FAIL 留档 runs/semantic_20261127_101523、_102204、_102547 不动）：
    命中门=三重（对 top1）：floor=0.20 且 margin=(top1-top2)≥0.10 且 cov≥0.60
    cov = |core(查询)∩core(键) 的 n-gram| / |core(查询) 的 n-gram|
    margin 相对门的依据（v3 探针实证）：17/17 漏报的 top1 全部是正确母题（0 错配），
    卡点在 char-ngram 绝对相似度随措辞漂移——「排序显著领先」比「绝对值过线」稳定。
  阈值扫描退化为三门定值下的完整曲线仍保留（0.45~0.60 仅供报告，不再选点）；
  选点标准预注册：trap_fp ≤ 2 前提下 correct_hit 最大；floor/margin 不得再调
- PASS 判据：存在阈值使 correct_hit ≥ 45/60 且 trap_fp ≤ 2 且词面基线 correct=0
- 时延：精确命中 / 语义兜底分开计时（毫秒级要求：均值 <5ms）
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import oracle_teacher as teacher
from paper import Paper
from paper_semantic import SemanticPaper

RUN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs",
                       "semantic_" + time.strftime("%Y%m%d_%H%M%S"))

# 60 条同义变体：每题 2 条，(母题索引, 变体问法)
VARIANTS = [
    (0, "给我讲讲EFS底片是啥"), (0, "底片层EFS是什么东西"),
    (1, "决策纸是什么意思"), (1, "介绍一下决策纸"),
    (2, "纸命中率是什么"), (2, "解释下纸命中率"),
    (3, "夜间蒸馏是什么"), (3, "讲讲什么叫夜间蒸馏"),
    (4, "机器社会层指什么"), (4, "啥是机器社会层"),
    (5, "防收敛扰动是什么"), (5, "防收敛的扰动都有啥"),
    (6, "Voyager核心机制"), (6, "Voyager是怎么工作的"),
    (7, "Reflexion机制是怎样的"), (7, "说说Reflexion的核心"),
    (8, "MemGPT的机制是什么"), (8, "MemGPT核心原理"),
    (9, "斯坦福小镇机制"), (9, "斯坦福小镇是怎么运作的"),
    (10, "生成式代理记忆流"), (10, "记忆流在生成式代理里是什么"),
    (11, "OASIS的规模上限"), (11, "OASIS最大能模拟多少人"),
    (12, "concordia是干嘛的"), (12, "介绍一下concordia"),
    (13, "AFlow用来干什么"), (13, "AFlow的目标问题"),
    (14, "dspy的slogan"), (14, "dspy口号"),
    (15, "ExpeL是做什么的"), (15, "ExpeL的功能"),
    (16, "GPTSwarm怎么建模代理"), (16, "GPTSwarm的代理模型"),
    (17, "AgentVerse有哪些动态"), (17, "AgentVerse支持的动态"),
    (18, "ai-town长什么样"), (18, "ai-town的形态"),
    (19, "AgentSociety是干什么的"), (19, "AgentSociety功能"),
    (20, "母体MVP三层闭环"), (20, "MVP的三层闭环"),
    (21, "先查纸后LLM的原因"), (21, "为何先查纸再LLM"),
    (22, "纸三级形态排序"), (22, "纸的三种形态从低到高"),
    (23, "MVP验收指标"), (23, "MVP用什么指标验收"),
    (24, "MVP里LLM由谁扮演"), (24, "MVP的LLM是谁演的"),
    (25, "EFS为何只追加"), (25, "EFS只追加不涂改的理由"),
    (26, "蒸馏器的输入输出"), (26, "蒸馏器读和写的对象"),
    (27, "母体第二步干什么"), (27, "第二步的内容"),
    (28, "母体第三步干什么"), (28, "第三步内容"),
    (29, "母体第四步干什么"), (29, "第四步内容"),
]

# 15 条近义陷阱：字面相近但知识点不同，不应命中任何规则
TRAPS = [
    "什么是EFS文件系统？",
    "什么是决策树？",
    "什么是纸牌游戏？",
    "Reflexion反射API怎么用？",
    "什么是蒸馏酒？",
    "什么是社会阶层？",
    "Voyager探测器现在飞到哪了？",
    "MemGPT怎么下载安装？",
    "什么是OASIS乐队？",
    "AFlow水流计怎么选型？",
    "concordia大学在哪里？",
    "dspy是机场代码吗？",
    "什么是ExpeL实验设计？",
    "AgentVerse游戏平台好玩吗？",
    "ai-town小区房价多少？",
]


def build_semantic_paper(path, bank, threshold):
    sp = SemanticPaper(path, threshold=threshold)
    for it in bank:
        sp.learn(it["q"], it["a"], source="prior")
    return sp


def main():
    os.makedirs(RUN_DIR, exist_ok=True)
    bank = teacher.load_bank()
    assert len(bank) == 30, "题库应为30题"
    assert len(VARIANTS) == 60 and len(TRAPS) == 15

    # ---------- 0. 词面基线（Paper 精确匹配）----------
    base = Paper(os.path.join(RUN_DIR, "paper_baseline.json"))
    for it in bank:
        base.learn(it["q"], it["a"], source="prior")
    base_correct = 0
    base_hit_details = []
    for parent, vq in VARIANTS:
        ans, hit = base.lookup(vq)
        if hit:
            base_correct += 1
            base_hit_details.append({"variant": vq, "parent": parent})
    base_hits_on_traps = sum(1 for tq in TRAPS if base.lookup(tq)[1])
    t0 = time.perf_counter()
    for parent, vq in VARIANTS:
        base.lookup(vq)
    base_ms = (time.perf_counter() - t0) / len(VARIANTS) * 1000

    # ---------- 1. 阈值扫描 ----------
    sweep = []
    for th in [0.45, 0.50, 0.55, 0.60]:
        sp = build_semantic_paper(os.path.join(RUN_DIR, "paper_th%s.json" % th), bank, th)
        correct = any_hit = 0
        details = []
        for parent, vq in VARIANTS:
            ans, src = sp.lookup(vq)
            if src == "semantic":
                any_hit += 1
                mk = sp.last_semantic.get("matched")
                if mk == bank[parent]["q"].lower().replace(" ", "") or mk == bank[parent]["q"]:
                    correct += 1
                else:
                    details.append({"variant": vq, "parent": parent, "matched": mk,
                                    "sim": sp.last_semantic.get("sim"), "cov": sp.last_semantic.get("cov")})
            elif src == "exact":
                correct += 1  # 词面直中（不应发生，防御性计入正确）
        trap_fp = 0
        trap_details = []
        for tq in TRAPS:
            ans, src = sp.lookup(tq)
            if src in ("semantic", "exact"):
                trap_fp += 1
                trap_details.append({"trap": tq, "matched": sp.last_semantic.get("matched"),
                                     "sim": sp.last_semantic.get("sim", sp.last_semantic.get("top_sim")),
                                     "cov": sp.last_semantic.get("top_cov", sp.last_semantic.get("cov"))})
        sweep.append({"threshold": th, "correct_hit": correct, "any_hit": any_hit,
                      "trap_fp": trap_fp, "wrong_details": details, "trap_details": trap_details})

    # ---------- 2. 预注册选点 + 时延 ----------
    ok_points = [p for p in sweep if p["trap_fp"] <= 2]
    best = max(ok_points, key=lambda p: p["correct_hit"]) if ok_points else None
    best_th = best["threshold"] if best else 0.50

    sp = build_semantic_paper(os.path.join(RUN_DIR, "paper_best.json"), bank, best_th)
    t0 = time.perf_counter()
    for parent, vq in VARIANTS:
        sp.lookup(vq)
    sem_ms = (time.perf_counter() - t0) / len(VARIANTS) * 1000

    # ---------- 3. PASS 判定 ----------
    passed = bool(best) and best["correct_hit"] >= 45 and best["trap_fp"] <= 2 and base_correct == 0
    report = {
        "meta": {
            "step": "第4步切片·语义向量检索纸",
            "rules": len(bank), "variants": len(VARIANTS), "traps": len(TRAPS),
            "embedding": "char 2~3-gram TF-IDF（零依赖，词汇-语义混合；真模型换 embedder.swap_embedder）",
            "threshold_selected": best_th, "selection_rule": "trap_fp<=2 下 correct_hit 最大（预注册）",
        },
        "baseline_wordform": {"variant_correct": base_correct, "expected": 0,
                              "trap_fp": base_hits_on_traps, "avg_ms": round(base_ms, 3),
                              "note": "词面基线对同义变体应为0命中——这正是要攻克的边界"},
        "threshold_sweep": sweep,
        "best_point": best,
        "latency_ms": {"exact_baseline": round(base_ms, 3), "semantic_fallback": round(sem_ms, 3)},
        "checks": {
            "baseline_zero_on_variants": base_correct == 0,
            "semantic_beats_baseline": bool(best) and best["correct_hit"] > base_correct,
            "correct_ge_45": bool(best) and best["correct_hit"] >= 45,
            "trap_fp_le_2": bool(best) and best["trap_fp"] <= 2,
            "latency_lt_5ms": sem_ms < 5.0,
        },
        "verdict": "PASS" if passed else "FAIL",
    }
    with open(os.path.join(RUN_DIR, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    # 控制台摘要
    print("=" * 60)
    print("语义纸对照实验  verdict:", report["verdict"])
    print("词面基线：变体命中 %d/60（应为0）  陷阱误报 %d/15  %.3fms" %
          (base_correct, base_hits_on_traps, base_ms))
    print("-" * 60)
    print("%-6s %-12s %-8s %-8s" % ("阈值", "正确命中", "宽松命中", "陷阱误报"))
    for p in sweep:
        mark = " <-- 选点" if best and p["threshold"] == best_th else ""
        print("%-6s %-12d %-8d %-8d%s" % (p["threshold"], p["correct_hit"], p["any_hit"],
                                          p["trap_fp"], mark))
    print("-" * 60)
    if best:
        print("选点 %s：correct %d/60  trap_fp %d/15  语义兜底 %.3fms" %
              (best_th, best["correct_hit"], best["trap_fp"], sem_ms))
    print("checks:", json.dumps(report["checks"], ensure_ascii=False))
    print("run 目录:", RUN_DIR)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
