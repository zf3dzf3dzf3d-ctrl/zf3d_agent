# -*- coding: utf-8 -*-
"""母体合体路由器（matrix_router.py）——alpha 第 9 步主刀。

用户方向令：「不需要做梦机器，要真实的在科研、未来、赚钱领域走向未来」。

## 为什么需要这一步
第 1~8 步长出了五种纸：规则纸（paper.py 词面）、技能库（skill_lib.py 变体）、
语义纸（paper_semantic.py 四门兜底）、时序纸（temporal_paper.py 形态门控）、
领域纸（domain_paper.py TTL 门控）。它们各自为战、各自 lookup，宿主（agent/live/
真实对话窗）不知道「一句话该问哪张纸、按什么顺序问、过期了怎么办」。

matrix_router.py = 母体的**合体入口**：一条问句进来，统一调度五纸管线，
产出统一 verdict：{q, answer, layer, hit, honest, latency_ms}。

## 管线设计（跑前钉死，防事后挑路）
L1 时序纸  temporal.lookup(q, ctx) ——形态门控：非时序形态内部零开销跳过；
L2 领域纸  domain.lookup(q, now)   ——新鲜度门控：过期→诚实降级，绝不直出；
L3 规则纸  paper.lookup(q)         ——词面精确 O(1)，毫秒零 LLM；
L4 技能库  skill.match(q)          ——剥壳归一接变体问法；
L5 语义纸  semantic.lookup(q)      ——四门语义兜底（floor/margin/cov/unseen+意图门）。
全 miss → layer=miss（零编造，回落宿主 LLM，母体只声明「纸层接不住」）。

## 统一 verdict 契约
  layer ∈ temporal|domain|paper|skill|semantic|miss
  hit=True 才算命中（有过期降级 notice 时 hit=False、degraded=True——
  诚实降级不是命中，旧答案只作参考附注，这正是第 8 步反做梦机器纪律）。

## 学习出口
learn(q, a, source, ttl_days) 一站式分发：带 ttl_days 的知识进领域纸（受
新鲜度管辖，不许绕道词面纸）；时序形态事实进时序纸 slot；普通知识进
规则纸+技能库双份。单一出口保证纸无「出身」之分（呼应第 7 步双通道规法）。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from paper import Paper
from skill_lib import SkillLib
from paper_semantic import SemanticPaper
from temporal_paper import TemporalPaper
from domain_paper import DomainPaper

HIT_LAYERS = ("temporal", "domain", "paper", "skill", "semantic")


class MatrixRouter:
    """五纸合体调度器：route() 查纸管线，learn() 分发上纸，report() 统计。"""

    def __init__(self, run_dir):
        os.makedirs(run_dir, exist_ok=True)
        self.run_dir = run_dir
        self.temporal = TemporalPaper(os.path.join(run_dir, "router_temporal.json"))
        self.domain = DomainPaper(os.path.join(run_dir, "router_domain.json"))
        self.paper = Paper(os.path.join(run_dir, "router_paper.json"))
        self.skill = SkillLib(os.path.join(run_dir, "router_skills.json"))
        self.semantic = SemanticPaper(os.path.join(run_dir, "router_semantic.json"))
        self.verdicts = []
        self.stats = {"by_layer": {}, "honest_degraded": 0, "honest_miss": 0}

    # ── 查纸管线 L1~L5 ────────────────────────────────────────
    def route(self, q, ctx=None, now=None):
        """一条问句 → 五纸管线 → 统一 verdict（跑前钉死的顺序，不动态挑路）。"""
        t0 = time.perf_counter()
        verdict = {"q": q, "answer": None, "layer": "miss",
                   "hit": False, "degraded": False}

        # L1 时序纸：内部形态门控，非时序形态零开销跳过
        ta, thit = self.temporal.lookup(q, ctx or {})
        if thit:
            verdict.update(answer=ta, layer="temporal", hit=True)
        else:
            # L2 领域纸：新鲜度门控（过期→降级 notice + hit=False）
            da, dhit = self.domain.lookup(q, now=now)
            if dhit:
                verdict.update(answer=da, layer="domain", hit=True)
            elif da is not None:
                # 过期降级：answer=诚实降级 notice，hit=False，绝不冒充新鲜
                verdict.update(answer=da, layer="domain", hit=False, degraded=True)

        if not verdict["hit"] and not verdict["degraded"]:
            # L3 规则纸
            pa, phit = self.paper.lookup(q)
            if phit:
                verdict.update(answer=pa, layer="paper", hit=True)
            else:
                # L4 技能库（变体问法）
                sa, _sn = self.skill.match(q)
                if sa is not None:
                    verdict.update(answer=sa, layer="skill", hit=True)
                else:
                    # L5 语义纸兜底（内部四门）
                    sea, ssrc = self.semantic.lookup(q)
                    if ssrc in ("exact", "semantic"):
                        verdict.update(answer=sea, layer="semantic", hit=True)

        verdict["latency_ms"] = round((time.perf_counter() - t0) * 1000, 3)
        self.verdicts.append(verdict)
        self.stats["by_layer"][verdict["layer"]] = \
            self.stats["by_layer"].get(verdict["layer"], 0) + 1
        if verdict["degraded"]:
            self.stats["honest_degraded"] += 1
        if verdict["layer"] == "miss":
            self.stats["honest_miss"] += 1
        return verdict

    # ── 学习出口（分发上纸）───────────────────────────────────
    def learn(self, q, a, source="router", ttl_days=None):
        """一站式分发上纸。返回实际落纸层名。"""
        if ttl_days is not None:
            # 领域知识：只进领域纸（受新鲜度管辖，不许绕道词面纸）
            self.domain.learn(q, a, source=source, ttl_days=ttl_days)
            return "domain"
        intent, slot, _m = self.temporal.detect(q)
        if intent is not None and slot is not None:
            self.temporal.learn_slot(slot, slot, source=source)
            return "temporal"
        self.paper.learn(q, a, source=source)
        self.skill.add_entity(q, a, source=source)
        return "paper+skill"

    # ── 落盘与统计 ────────────────────────────────────────────
    def save_all(self):
        self.temporal.save()
        self.domain.save()
        self.paper.save()
        self.skill.save()
        self.semantic.save()
        with open(os.path.join(self.run_dir, "router_state.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"stats": self.stats,
                       "verdicts": self.verdicts[-500:]},
                      f, ensure_ascii=False, indent=1)

    def report(self):
        n = max(len(self.verdicts), 1)
        by = self.stats["by_layer"]
        hits = sum(v for k, v in by.items() if k in HIT_LAYERS)
        return {"total": len(self.verdicts), "by_layer": by,
                "honest_degraded": self.stats["honest_degraded"],
                "honest_miss": self.stats["honest_miss"],
                "offload_rate": round(hits / n, 4)}
