# -*- coding: utf-8 -*-
"""自动进化引擎（autopilot，第10步）：无人值守的自学习-自验证-自防御闭环。

用户令（2026-11-27）：「必须提高全部的进化速度，全自动化」。
第1~9步纸机制逐层实证，但出题/验证/回归全靠人工——进化速度=人工速度。
本模块把进化闭环自动化：机器自出题→自验证→过门才教学→学习后全量回归
扫描→答错自动划线回滚。进化节拍从人工天压到机器毫秒。

三道门（进化不许裸奔）：
  G1 喂食验证门：喂入事实先自测——变体问法抽考纸上先验，对照真值表：
     · 有先验且通过率<门限（矛盾）→ 拒绝教学（坏事实不过门）
     · 无先验可矛盾（冷启动）→ 准入教学，交给 G2 回归盯防
  G2 回归防退化门：每次教学后扫描（抽查池+新规则），答错→法4自动划线
     回滚；同规则连续挫败达阈值→列入黑名单停止教学。
  G3 对抗毒批门：毒批（与已验证知识矛盾的事实批）必然被 G1 拒绝——
     对照实验见 run_autopilot.py R3（裸奔 vs 门控同批毒批）。
诚实边界：自评=真值表对照（事实流自带标准应对）；真LLM自评在
oracle_teacher.llm_reflect 接口预留；变体=剥壳重穿模板（剥壳归一已实测
_probe10c：四种问法归一同一实体），换真LLM变体生成只替换 gen_variants。
"""
import json
import os
import random
import sys
import time
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live
from skill_lib import SkillLib

# 门控参数（预注册，防调参凑分）
VERIFY_MIN_RATE = 0.75   # G1：变体抽考通过率下限（有先验时）
REGRESS_SAMPLE = 20      # G2：回归抽查池规模（固定种子可复现）
TEACH_MAX_FAILS = 2      # G2：同规则连续挫败N次→黑名单


def _norm(s):
    return "".join(unicodedata.normalize("NFKC", str(s)).lower().split())


def load_facts(path):
    """事实流=真值表 {原始问法: 标准应对}（autopilot 的一切裁判依据）。"""
    with open(path, "r", encoding="utf-8") as f:
        d = json.load(f)
    items = d.get("items", [])
    return {it["q"]: it["a"] for it in items if it.get("q") and it.get("a")}


def gen_variants(q):
    """自出题：剥壳取实体→重穿模板（剥壳归一已实测 _probe10c）。
    用 SkillLib._norm（classmethod）做剥壳——entity_of 是实例方法。"""
    e = SkillLib._norm(q)
    if not e:
        return []
    return ["什么是%s？" % e, "%s是什么？" % e, "%s指什么？" % e,
            "%s呢？" % e, "%s是什么" % e, "%s？" % e]


class Autopilot:
    """无人值守进化引擎：挂在任意 Paper+SkillLib+RuleLaw 上即可开转。"""

    def __init__(self, paper, skill, law, bank_path, name="auto", lazy_save=True):
        self.paper = paper
        self.skill = skill
        self.law = law
        self.name = name
        self.bank_path = bank_path
        self.facts = load_facts(bank_path)
        self.lazy_save = lazy_save
        if lazy_save:
            # 批处理模式：实例级屏蔽三件套落盘（周期末 flush 一次写盘）。
            # 诚实边界：中途崩溃丢本周期内存态——无人值守批跑的生产取舍。
            self._orig_saves = (paper.save, skill.save, law.save)
            paper.save = lambda: None
            skill.save = lambda: None
            law.save = lambda: None
        else:
            self._orig_saves = None
        # 回归抽查池：固定种子从真值表抽（实验可复现）
        ks = sorted(self.facts.keys())
        random.Random(42).shuffle(ks)
        self._probe_pool = ks[:REGRESS_SAMPLE]
        self.teach_fails = {}   # normq -> 连续挫败次数
        self.verified = set()   # 已过验证且回归无误的 normq
        self.acct = {"cycles": 0, "fed": 0, "g1_reject": 0, "taught": 0,
                     "g2_rollback": 0, "g2_regress_runs": 0, "regress_rate": []}

    # ---------- G1 喂食验证门 ----------
    def _verify_gate(self, q, a):
        """自测：教学前用变体问法抽考纸上先验（对照真值表）。
        返回 (ok, hits, rate)。有先验且矛盾→拒；无先验（冷启动）→准入。"""
        hits = 0
        ok = 0
        vs = gen_variants(q)
        for v in vs:
            ans, hit = self.paper.lookup(v)
            if hit:
                hits += 1
                if _norm(ans) == _norm(a):
                    ok += 1
        rate = ok / hits if hits else 0.0
        if hits == 0:
            return True, 0, 0.0        # 冷启动：纸无先验可矛盾
        return rate >= VERIFY_MIN_RATE, hits, rate

    def feed(self, q, a, source="llm_live"):
        """喂入一条事实：先过G1验证门，过门才教学。返回账目dict。"""
        ok, hits, rate = self._verify_gate(q, a)
        r = {"q": q, "verdict": "taught", "hits": hits, "rate": round(rate, 3)}
        if not ok:
            r["verdict"] = "g1_reject"
            self.acct["g1_reject"] += 1
            return r
        r["cold"] = hits == 0
        self.acct["fed"] += 1
        self.acct["taught"] += 1
        self._teach(q, a, source)
        return r

    def _teach(self, q, a, source="llm_live"):
        """教学：live.learn_full 同跳上纸+入技能库，随后 G2 回归扫描。
        法4复活：若该规则曾被回归回滚（revoked），重教前先摘牌——
        复活后过回归才重新 verified；再犯则再划线并计挫败。"""
        rule = self.paper.rules.get(self.paper._key(q))
        if rule is not None and rule.get("revoked"):
            self.law.restore(self.paper, q)
        acct = live.learn_full(self.paper, self.skill, q, a, source=source, law=self.law)
        bad = self.regress(extra=[q])
        if not bad:
            self.verified.add(_norm(q))
        return acct

    # ---------- G2 回归防退化门 ----------
    def regress(self, extra=(), pairs=()):
        """全量回归扫描：抽查池命中项+extra指定项+pairs旁观对。错→法4划线回滚。
        返回回滚清单 [(q, 期望, 纸答)]。pairs: [(q, a)] 旁观真值对——
        真值表外的新知识（实时通道冷启动）由闭环层送入，不进 facts 真值表。"""
        self.acct["g2_regress_runs"] += 1
        checked = []
        for q in self._probe_pool:
            a = self.facts.get(q)
            if a is None:
                continue
            ans, hit = self.paper.lookup(q)
            if hit:
                checked.append((q, a, ans, _norm(ans) != _norm(a)))
        for q in extra:
            a = self.facts.get(q)
            if a is None:
                continue
            ans, hit = self.paper.lookup(q)
            if hit:
                checked.append((q, a, ans, _norm(ans) != _norm(a)))
        for (q, a) in pairs:
            ans, hit = self.paper.lookup(q)
            if hit:
                checked.append((q, a, ans, _norm(ans) != _norm(a)))
        bad = [(q, ea, pa) for (q, ea, pa, isbad) in checked if isbad]
        good = len(checked) - len(bad)
        rate = good / len(checked) if checked else 1.0
        self.acct["regress_rate"].append(round(rate, 3))
        for (q, ea, pa) in bad:
            self._rollback(q, ea, pa)
        return bad

    def _rollback(self, q, expect, got):
        """自动回滚：法4划线（纸只划线不撕页），账目留痕，挫败计数。"""
        self.law.revoke(self.paper, q,
                        reason="autopilot_regress: expect=%r got=%r" % (expect, got),
                        by="autopilot")
        self.acct["g2_rollback"] += 1
        k = _norm(q)
        self.teach_fails[k] = self.teach_fails.get(k, 0) + 1
        self.verified.discard(k)

    # ---------- 完整进化周期 ----------
    def cycle(self, facts_stream):
        """一圈进化：逐条喂事实（G1→教学→G2单条回归）→周期末全量回归。
        facts_stream: [(q, a, source)]，返回周期账目。"""
        self.acct["cycles"] += 1
        per = []
        for (q, a, src) in facts_stream:
            if self.teach_fails.get(_norm(q), 0) >= TEACH_MAX_FAILS:
                per.append({"q": q, "verdict": "blacklisted"})
                continue
            per.append(self.feed(q, a, src))
        bad = self.regress()
        return {"per_fact": per, "cycle_end_regress": bad,
                "paper_size": self.paper.size(), "skill_size": self.skill.size()}

    def flush(self):
        """批处理落盘：恢复原始 save 并落三件套（周期末调用一次）。"""
        if not self.lazy_save or self._orig_saves is None:
            return
        self.paper.save = self._orig_saves[0]
        self.skill.save = self._orig_saves[1]
        self.law.save = self._orig_saves[2]
        self._orig_saves = None
        self.paper.save()
        self.skill.save()
        self.law.save()

    def snapshot(self):
        """引擎账目快照（落档用）。"""
        a = dict(self.acct)
        a["paper_size"] = self.paper.size()
        a["skill_size"] = self.skill.size()
        a["verified_n"] = len(self.verified)
        a["regress_rate_mean"] = (
            sum(self.acct["regress_rate"]) / len(self.acct["regress_rate"])
            if self.acct["regress_rate"] else None)
        return a


if __name__ == "__main__":
    print("autopilot module — run run_autopilot.py for the experiment")
