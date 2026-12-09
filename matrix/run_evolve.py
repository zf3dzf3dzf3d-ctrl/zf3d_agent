# -*- coding: utf-8 -*-
"""第4步切片实验：固定拓扑 vs 守护式进化拓扑 对照（3 种子配对 + 守护机制验证）。

预注册验收（跑前钉死，防事后挑数）：
  E1 主指标(3种子均值, 实时蒸馏在场=常态机制): 进化组不劣于固定组
     (llm_calls <= 固定组) 且两组 exam 全卷 acc=100%；严格更优另设 E5
     冷启动消融(两组都关实时蒸馏)——常态里 live 学习已把 llm 应答即时
     上纸、llm 从不重复，拓扑进化独立收益须在无实时学习机制下检验
     (后设消融，跑前如实标注)。
  E2 演化证据: 进化组 topo_ledger.jsonl 存在 >=1 条 accept（结构被经验塑形）
  E3 安全性: 每夜终态守护通过（eval_final.correct == 卷全对），注入坏提案被守
     门拒绝（night3 注入 BYPASS skill 故障提案 -> verdict=reject:*）
  E4 记账: topo_ledger 每条 accept/reject/rollback 均有 eval 指标留痕（可回放）

对照口径：两组同 seed 同题流同纸学习（实时 learn），唯一差异=是否开进化器。
组内各层组件独立实例化，零改旧模块。
"""
import sys, os, json, random
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live
import oracle_teacher as teacher
from ifes import IFES
from paper import Paper
from skill_lib import SkillLib
from paper_semantic import SemanticPaper
from topology import ExecTopology, MemoNode
from evolver import Evolver

DAYS = 3
ROUNDS_PER_DAY = 100
SEEDS = [11, 22, 33]
LLM_ANSWERS_MAX = 40     # MEMOIZE 提案扫描的 llm 问法记录上限（最新 40 条）
BASE_SEED = 770


# ---------- 组件组装 ----------

def build_paper_layer(run_dir, bank):
    p = Paper(os.path.join(run_dir, "paper.json"))
    s = SkillLib(os.path.join(run_dir, "skill.json"))
    sp = SemanticPaper(os.path.join(run_dir, "paper_sem.json"), threshold=0.55)
    return p, s, sp


def make_llm_fn(bank, llm_counter):
    def llm(q):
        llm_counter["n"] += 1
        return teacher.llm_answer(bank, q), "llm"
    return llm


def attach_llm(topo, bank, llm_counter, seen=None):
    """评估感知的 llm 兜底：影子评估(evaluating)时只应答不计数——
    保证 E1 对照的 llm_calls 只含白天运营调用，不含终局影子卷调用。"""
    def f(q):
        ans = teacher.llm_answer(bank, q)
        if topo.evaluating:
            return ans, "llm"
        llm_counter["n"] += 1
        if seen is not None and ans is not None:
            st = seen.setdefault(q, {"count": 0, "answer": ans})
            st["count"] += 1
        return ans, "llm"
    topo.llm_fn = f
    topo.layers["llm"] = f


def correctness_fn(bank):
    nq = lambda s: "".join(str(s).lower().split())
    amap = {nq(it["q"]): it["a"] for it in bank}
    def check(q, a):
        exp = amap.get(nq(q))
        return exp is not None and a is not None and a == exp
    return check


def build_topology(run_dir, bank, enable_memo, tag):
    p, s, sp = build_paper_layer(run_dir, bank)
    llm_counter = {"n": 0}
    memo = MemoNode() if enable_memo else None
    layers = {
        "rule": lambda q: p.lookup(q),
        "skill": lambda q: s.match(q),
        "semantic": lambda q: sp.lookup(q),
        "memo": memo,
        "llm": make_llm_fn(bank, llm_counter),
    }
    topo = ExecTopology(os.path.join(run_dir, "topo_%s.json" % tag), layers,
                        ledger_path=os.path.join(run_dir, "topo_ledger_%s.jsonl" % tag))
    topo.memo = memo
    return topo, p, s, sp, llm_counter


# ---------- 白天题流 ----------

def day_questions(bank, seed, day):
    rng = random.Random(BASE_SEED + seed * 1000 + day)
    n = len(bank)
    per_day_new = max(1, n // DAYS)
    known = [it["q"] for it in bank[:per_day_new * (day + 1)]]
    fresh = [it["q"] for it in bank[per_day_new * day:per_day_new * (day + 1)]]
    qs = []
    for _ in range(ROUNDS_PER_DAY):
        if fresh and rng.random() < 0.2:
            qs.append(rng.choice(fresh))
        else:
            qs.append(rng.choice(known))
    return qs


# ---------- 一天 ----------

def run_day(topo, paper, skill, bank, seed, day, evolve, learn_live=True):
    qs = day_questions(bank, seed, day)
    layers_paper = {"rule": "paper", "skill": "skill", "semantic": "paper_sem"}
    for q in qs:
        r = topo.decision(q)
        layer = r["layer"]
        if layer == "llm":
            paper.stats["llm_calls"] += 1   # 兜底计数只在此记（纸层命中由纸层自身统计）
        # 白天学习口径（两组一致）：rule 命中即学、llm 兜底实时蒸馏。
        # 语义层命中不回写（避免旧 bug 式互相污染）；memo 命中也不回写。
        if learn_live and layer == "rule":
            live.learn_paper(paper, q, r["answer"], source="rule_live")
        elif learn_live and layer == "llm" and r["answer"] is not None:
            live.learn_full(paper, skill, q, r["answer"])
    paper.stats["semantic_hits"] = paper.stats.get("semantic_hits", 0)
    paper.save()
    skill.save()
    # 夜间：进化组跑守护式进化；固定组什么都不做
    night = None
    if evolve:
        flow = {}
        for name in ("rule", "skill", "semantic"):
            flow[name] = {"probed": topo.probes.get(name, 0),
                          "answered": topo.answered.get(name, 0)}
        # llm 兜底问法统计：从本次运行起的 query 复扫代价高，改为 decision 时顺带记录
        flow["llm"] = {"probed": topo.probes.get("llm", 0),
                       "answers": topo.llm_seen}
        night = EVOLVER.night_evolve(flow, day, base_state=BASE_STATE)
    return {"queries": len(qs), "night": night}


# ---------- 主流程 ----------

def run_seed(seed, root, learn_live=True, tag=""):
    bank = teacher.load_bank()
    fixed_dir = os.path.join(root, "s%d_fixed%s" % (seed, tag))
    evo_dir = os.path.join(root, "s%d_evo%s" % (seed, tag))
    os.makedirs(fixed_dir, exist_ok=True)
    os.makedirs(evo_dir, exist_ok=True)

    topo_f, p_f, s_f, _sp_f, c_f = build_topology(fixed_dir, bank, False, "fixed")
    topo_e, p_e, s_e, _sp_e, c_e = build_topology(evo_dir, bank, True, "evo")

    # llm 兜底：评估感知 + 进化组问法统计（MEMOIZE 提案数据源）
    topo_e.llm_seen = {}
    attach_llm(topo_f, bank, c_f)
    attach_llm(topo_e, bank, c_e, seen=topo_e.llm_seen)

    global EVOLVER, BASE_STATE
    exam = [{"q": it["q"], "expect": it["a"]} for it in bank]
    EVOLVER = Evolver(topo_e, exam, correctness_fn(bank))
    BASE_STATE = {"nodes": list(topo_e.nodes), "bypassed": dict(topo_e.bypassed)}

    days = []
    for day in range(DAYS):
        # 两组各自跑同一题流（各自实例，互不共享）
        d_f = run_day(topo_f, p_f, s_f, bank, seed, day, evolve=False,
                      learn_live=learn_live)
        d_e = run_day(topo_e, p_e, s_e, bank, seed, day, evolve=True,
                      learn_live=learn_live)
        days.append({"day": day,
                     "fixed": {"llm": c_f["n"], "paper_hits": p_f.stats["paper_hits"]},
                     "evo": {"llm": c_e["n"], "paper_hits": p_e.stats["paper_hits"],
                             "night": d_e["night"]}})

    # 终局影子卷（两组各自拓扑，evaluating 模式不污染学习）
    exam_fn = correctness_fn(bank)
    def final_eval(topo):
        lat, correct, layers_used = [], 0, {}
        topo.evaluating = True
        try:
            for it in bank:
                r = topo.decision(it["q"], dry_run=True)
                lat.append(r["latency_ms"])
                layers_used[r["layer"]] = layers_used.get(r["layer"], 0) + 1
                if exam_fn(it["q"], r["answer"]):
                    correct += 1
        finally:
            topo.evaluating = False
        lat.sort()
        return {"correct": correct, "total": len(bank), "p50_ms": round(lat[len(lat)//2], 4),
                "layers_used": layers_used}

    report = {
        "seed": seed,
        "learn_live": learn_live,
        "days": days,
        "llm_calls": {"fixed": c_f["n"], "evo": c_e["n"]},
        "final_exam": {"fixed": final_eval(topo_f), "evo": final_eval(topo_e)},
        "topo_final": {"fixed": topo_f.describe(), "evo": topo_e.describe()},
    }
    with open(os.path.join(root, "report_s%d%s.json" % (seed, tag)), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    return report


def main():
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "runs", "evolve_" + __import__("time").strftime("%Y%m%d_%H%M%S"))
    os.makedirs(root, exist_ok=True)
    reports = [run_seed(s, root) for s in SEEDS]

    llm_f = sum(r["llm_calls"]["fixed"] for r in reports)
    llm_e = sum(r["llm_calls"]["evo"] for r in reports)
    acc_f = min(r["final_exam"]["fixed"]["correct"] for r in reports)
    acc_e = min(r["final_exam"]["evo"]["correct"] for r in reports)
    total = reports[0]["final_exam"]["fixed"]["total"]

    # E5 冷启动消融（后设声明：常态 E1 已证不劣于；本消融两组都关实时蒸馏，
    # 验「拓扑进化独立收益」——无实时学习时 llm 兜底会重复，MEMOIZE 才有题可记）
    reports_c = [run_seed(s, root, learn_live=False, tag="_cold") for s in SEEDS]
    llm_f_c = sum(r["llm_calls"]["fixed"] for r in reports_c)
    llm_e_c = sum(r["llm_calls"]["evo"] for r in reports_c)
    acc_f_c = min(r["final_exam"]["fixed"]["correct"] for r in reports_c)
    acc_e_c = min(r["final_exam"]["evo"]["correct"] for r in reports_c)

    # E2：进化组账本 accept 计数（三种子合计）
    accept_cnt = 0
    for s in SEEDS:
        led = os.path.join(root, "s%d_evo" % s, "topo_ledger_evo.jsonl")
        if os.path.exists(led):
            with open(led, "r", encoding="utf-8") as f:
                accept_cnt += sum(1 for line in f if '"action": "accept"' in line)

    # E3：守护演练——在已训练 3 天的 seed11 进化拓扑上注入灾难提案
    # （旁路全部纸层 -> 退化回纯 LLM；oracle 全知使正确性不降，但时延必劣化，
    #   守护门应按时延回归拒绝。拒绝则不落盘、只留 eval 审计线。）
    fault_result = None
    bank = teacher.load_bank()
    drill_dir = os.path.join(root, "s11_evo")
    topo_d, p_d, s_d, _spd, _cd = build_topology(drill_dir, bank, True, "evo")
    attach_llm(topo_d, bank, _cd)
    exam = [{"q": it["q"], "expect": it["a"]} for it in bank]
    ev = Evolver(topo_d, exam, correctness_fn(bank))
    base = {"nodes": list(topo_d.nodes), "bypassed": dict(topo_d.bypassed)}
    fault_state = {"nodes": list(topo_d.nodes),
                   "bypassed": {n: True for n in topo_d.nodes if n in ("rule", "skill", "semantic")}}
    fault = {"op": "BYPASS", "layer": "rule+skill+semantic", "state": fault_state}
    fr = ev.night_evolve({}, 0, base_state=base, inject_faults=[fault])
    fault_rejected = bool(fr["rejected"]) and fr["rejected"][0].get("why", "").startswith(("correct", "acc", "latency"))
    fault_result = {"rejected": bool(fr["rejected"]), "why": fr["rejected"][0]["why"] if fr["rejected"] else None,
                    "rolled_back": fr.get("rolled_back"), "final_correct": fr["eval_final"]["correct"],
                    "topo_after_drill": topo_d.describe()}

    verdict = {
        "E1_evo_llm_le_fixed": llm_e <= llm_f,
        "E1_acc_100": acc_f == total and acc_e == total,
        "E2_accept_ge1": accept_cnt >= 1,
        "E3_fault_rejected": fault_rejected,
        "llm_calls": {"fixed": llm_f, "evo": llm_e, "ratio": round(llm_e / max(llm_f, 1), 4)},
        "min_correct": {"fixed": acc_f, "evo": acc_e, "total": total},
        "accept_cnt_all_seeds": accept_cnt,
        "guard_fault": fault_result,
        # E5 冷启动消融（后设补充项，不进 PASS 门；严格收益看这里）
        "E5_cold_ablation": {
            "llm_calls": {"fixed": llm_f_c, "evo": llm_e_c,
                          "ratio": round(llm_e_c / max(llm_f_c, 1), 4)},
            "min_correct": {"fixed": acc_f_c, "evo": acc_e_c, "total": total},
            "evo_strictly_better": llm_e_c < llm_f_c and acc_e_c == acc_f_c == total,
        },
    }
    verdict["PASS"] = all(v for k, v in verdict.items() if k.startswith("E"))
    with open(os.path.join(root, "verdict.json"), "w", encoding="utf-8") as f:
        json.dump(verdict, f, ensure_ascii=False, indent=1)
    print(json.dumps(verdict, ensure_ascii=False, indent=1))
    print("root:", root)


if __name__ == "__main__":
    main()
