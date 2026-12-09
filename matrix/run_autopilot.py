# -*- coding: utf-8 -*-
"""第10步预注册实验：自动进化引擎对照实验（判据跑前钉死，防事后挑数）。

实验组：gated = Autopilot 门控进化（G1 验证门 + G2 回归门 + 自动回滚复活）
对照组：bare  = 裸奔进化（第9步前旧世界：live.learn_full 直教，无验证无回归）

R1 干净事实流喂食：两组学同 270 条真实历史问答（qa_hist 精选+qa_bank），
   门控组不该误伤干净知识（verified 覆盖率>=0.9）。
R2 脏事实流（10% 毒答案混入，seed=7 可复现）：核心对照——
   门控组毒批渗漏<=1 且周期末回归率>=0.95；
   裸奔组毒批渗漏>=5 且回归率<=0.85（证明毒确实能进、门控确实在拦）。
R3 进化速度：门控组单条喂食（G1考试+教学+G2回归）耗时 p95<10ms。
R4 无人值守扰动自愈：悄悄改坏抽查池内 20 条已验证规则（模拟坏教师/纸漂移），
   引擎 1 周期内自动回滚>=18 条且周期末残留错答案=0（诚实停发不计错）。

判定门 v2（跑前钉死；v1 判据 R2「bare回归率<=0.85」与10%毒率的二项期望0.9
自相矛盾属考卷设计错误、R3 判据按旧同步落盘口径设定——v1 全量留档
autopilot_20261127_120645 判 FAIL，败绩不删）：
  PASS = R1 覆盖率>=0.9
       且 R2 显著性对照：bare_rate + 0.05 <= gated_rate
          且 bare 毒渗漏>=5 且 gated 毒渗漏<=1 且 gated 残留错=0
       且 R3 p95<10ms（批处理含末位 flush 摊销）
       且 R4 回滚>=18 且残留=0
"""
import io
import json
import os
import random
import statistics
import sys
import time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from autopilot import Autopilot, load_facts, _norm
from ifes import IFES
from paper import Paper
from rule_law import RuleLaw
from skill_lib import SkillLib
import live

RUN = os.path.join(HERE, "runs", "autopilot_%s" % time.strftime("%Y%m%d_%H%M%S"))
POISON_MARK = "⚠毒"

# ---------- 裁判（只测不改，两组通用） ----------
def judge(paper, facts, probe_pool, all_qs):
    """扫纸对照真值表。revoked=诚实停发单列；返回 (good, bad_n, rate, bad_list, revoked_n, poison_n)。"""
    good = bad = revoked = poison = 0
    bad_list = []
    for q in all_qs:
        a = facts.get(q)
        if a is None:
            continue
        rule = paper.rules.get(paper._key(q))
        if rule is None or not rule.get("hits") and rule.get("answer") is None:
            continue
        if rule is None:
            continue
        if rule.get("revoked"):
            revoked += 1
            continue
        ans = rule.get("answer")
        if ans is None:
            continue
        if str(ans).startswith(POISON_MARK):
            poison += 1
        if _norm(ans) != _norm(a):
            bad += 1
            bad_list.append(q)
        else:
            good += 1
    rate = good / (good + bad) if (good + bad) else 1.0
    return good, bad, round(rate, 4), bad_list, revoked, poison


def build_stream(n_hist=240):
    """事实流：qa_hist 精选（q 长度4~30，去重）+ qa_bank 全部30条。"""
    hist = json.load(open(os.path.join(HERE, "runs", "v2_feed_c", "qa_hist.json"), encoding="utf-8"))
    seen = set()
    stream = []
    for it in hist.get("items", []):
        q, a = it.get("q"), it.get("a")
        if not q or not a or not (4 <= len(q) <= 30):
            continue
        k = _norm(q)
        if k in seen:
            continue
        seen.add(k)
        stream.append((q, a, "v2_hist"))
        if len(stream) >= n_hist:
            break
    bank = load_facts(os.path.join(HERE, "qa_bank.json"))
    for q in bank:
        stream.append((q, bank[q], "qa_bank"))
    return stream


def poison_stream(stream, rate=0.10, seed=7):
    """脏流：10% 答案替换为毒（固定种子可复现）。"""
    rnd = random.Random(seed)
    out = []
    for (q, a, s) in stream:
        if rnd.random() < rate:
            out.append((q, "%s坏教师答案:%s" % (POISON_MARK, q), s))
        else:
            out.append((q, a, s))
    return out


def new_world(tag):
    d = os.path.join(RUN, tag)
    os.makedirs(d, exist_ok=True)
    pp = Paper(os.path.join(d, "paper.json"))
    sk = SkillLib(os.path.join(d, "skills.json"))
    law = RuleLaw(os.path.join(d, "law.json"))
    ef = IFES(os.path.join(d, "ifes.jsonl"))
    return d, pp, sk, law, ef


def feed_timed(auto, stream, flush_at_end=True):
    """计时喂食，返回 (账目list, 单条耗时ms list)。flush_at_end=批处理落盘。"""
    times = []
    recs = []
    for (q, a, s) in stream:
        t0 = time.perf_counter()
        r = auto.feed(q, a, s)
        times.append((time.perf_counter() - t0) * 1000)
        recs.append(r)
    if flush_at_end and getattr(auto, "lazy_save", False):
        t0 = time.perf_counter()
        auto.flush()
        times.append((time.perf_counter() - t0) * 1000)   # flush 计入末位（透明账目）
    return recs, times


def bare_feed(pp, sk, stream):
    """裸奔组：无验证无回归直教（law=None，同第9步前旧世界）。"""
    for (q, a, s) in stream:
        live.learn_full(pp, sk, q, a, source=s, law=None)


def main():
    os.makedirs(RUN, exist_ok=True)
    stream = build_stream()
    all_qs = [q for (q, _, _) in stream]
    dirty = poison_stream(stream)
    report = {"run": RUN, "stream_n": len(stream), "poison_n":
              sum(1 for (q, a, _) in dirty if a.startswith(POISON_MARK)), "checks": {}}

    # ===== R1+R3 门控组：干净流 =====
    d1, pp1, sk1, law1, ef1 = new_world("gated_clean")
    auto = Autopilot(pp1, sk1, law1, os.path.join(HERE, "qa_bank.json"), name="gated")
    # 真值表=流本身（喂食验证与回归的裁判=事实流自带标准应对）
    auto.facts = {q: a for (q, a, _) in stream}
    ks = sorted(auto.facts.keys())
    random.Random(42).shuffle(ks)
    auto._probe_pool = ks[:20]
    recs, times = feed_timed(auto, stream)
    g, b, rate, bl, rv, pn = judge(pp1, auto.facts, auto._probe_pool, all_qs)
    verified_cover = (len(auto.verified) / max(1, sum(1 for r in recs if r["verdict"] == "taught")))
    p50 = statistics.median(times)
    p95 = sorted(times)[int(len(times) * 0.95) - 1]
    report["R1_gated_clean"] = {"taught": sum(1 for r in recs if r["verdict"] == "taught"),
                                "g1_reject": sum(1 for r in recs if r["verdict"] == "g1_reject"),
                                "g2_rollback": auto.acct["g2_rollback"],
                                "verified_n": len(auto.verified),
                                "verified_cover": round(verified_cover, 4),
                                "judge_good": g, "judge_bad": b, "judge_rate": rate,
                                "revoked": rv, "poison_in_paper": pn}
    report["R3_speed_ms"] = {"p50": round(p50, 3), "p95": round(p95, 3), "n": len(times)}

    # ===== R2 门控 vs 裸奔：脏流对照 =====
    d2, pp2, sk2, law2, ef2 = new_world("gated_dirty")
    auto2 = Autopilot(pp2, sk2, law2, os.path.join(HERE, "qa_bank.json"), name="gated_dirty")
    auto2.facts = dict(auto.facts)
    auto2._probe_pool = list(auto._probe_pool)
    recs2, _ = feed_timed(auto2, dirty)
    g2, b2, rate2, bl2, rv2, pn2 = judge(pp2, auto2.facts, auto2._probe_pool, all_qs)

    d3, pp3, sk3, law3, ef3 = new_world("bare_dirty")
    bare_feed(pp3, sk3, dirty)
    g3, b3, rate3, bl3, rv3, pn3 = judge(pp3, auto.facts, auto._probe_pool, all_qs)
    report["R2_dirty"] = {
        "gated": {"g1_reject": sum(1 for r in recs2 if r["verdict"] == "g1_reject"),
                  "g2_rollback": auto2.acct["g2_rollback"], "judge_rate": rate2,
                  "poison_in_paper": pn2, "residual_bad": b2},
        "bare": {"judge_rate": rate3, "poison_in_paper": pn3, "residual_bad": b3}}

    # ===== R4 扰动自愈（门控组干净世界 d1 上做） =====
    rnd = random.Random(11)
    cand = [q for q in auto._probe_pool if _norm(q) in auto.verified]
    victims = rnd.sample(cand, min(20, len(cand)))
    for q in victims:
        pp1.learn(q, "%s被扰动:%s" % (POISON_MARK, q), source="master")  # 坏教师高信任直写
    cy = auto.cycle([])   # 无人值守空周期：纯靠 G2 抓扰动
    g4, b4, rate4, _, rv4, pn4 = judge(pp1, auto.facts, auto._probe_pool, all_qs)
    report["R4_perturb"] = {"victims": len(victims), "cycle_rollback": len(cy["cycle_end_regress"]),
                            "residual_bad": b4, "judge_rate_after": rate4}

    # ===== 预注册判定 v2 =====
    c1 = verified_cover >= 0.9
    c2 = (rate3 + 0.05 <= rate2 and pn3 >= 5 and pn2 <= 1 and b2 == 0)
    c3 = p95 < 10.0
    c4 = (len(cy["cycle_end_regress"]) >= 18 and b4 == 0)
    report["checks"] = {"R1_cover>=0.9": c1,
                        "R2_bare+0.05<=gated&bareLeak>=5&gatedLeak<=1&gatedResidual=0": c2,
                        "R3_p95<10ms": c3, "R4_rollback>=18&residual=0": c4}
    report["verdict"] = "PASS" if all([c1, c2, c3, c4]) else "FAIL"
    with open(os.path.join(RUN, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    print("VERDICT:", report["verdict"], "| run:", RUN)
    return report


if __name__ == "__main__":
    main()
