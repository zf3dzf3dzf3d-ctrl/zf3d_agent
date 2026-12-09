# -*- coding: utf-8 -*-
"""纸蒸馏工厂（落地路线第 3 步）：夜间批量把底片轨迹升华为纸的三级形态。

夜间流水线（对齐设计文档：ExpeL 洞察提取 + Voyager 技能库 + AFlow 结构搜索）：
  ① 规则固化（第 1 步已有）：llm_answer 轨迹→规则表精确条目；
  ② 技能编译（本步新增）：llm_answer 的 (q,a) 抽实体→技能库实体索引
     （ExpeL 式「从轨迹提取可泛化洞察」，Voyager 式「固化为可执行技能」）；
  ③ 图进化（本步新增）：策略图边权流量快照（AFlow 式「结构被经验塑形」）。

白天管线 FactoryAgent：entry→rule→skill→llm 四节点计算图，
先规则（精确）再技能（泛化）后 LLM（兜底），逐跳记录进策略图。
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live
import oracle_teacher as teacher
from distill_conf import distill


class FactoryAgent:
    """决策管线代理：rule(精确)→skill(泛化)→llm(兜底)，全跳记策略图与底片。"""

    def __init__(self, ifs, paper, skill, graph, bank):
        self.ifs = ifs
        self.paper = paper
        self.skill = skill
        self.graph = graph
        self.bank = bank

    def turn(self, q):
        """一轮交互：返回 (答案, 来源 'rule'|'skill'|'llm')。"""
        self.ifs.append("query", {"q": q})
        self.graph.flow("entry", "rule")

        ans, hit = self.paper.lookup(q)
        if hit:
            self.graph.flow("rule", "answer")
            self.ifs.append("rule_hit", {"q": q, "a": ans})
            return ans, "rule"

        self.graph.flow("rule", "skill")
        s_ans, s_name = self.skill.match(q)
        if s_ans is not None:
            self.graph.flow("skill", "answer")
            self.ifs.append("skill_hit", {"q": q, "a": s_ans, "skill": s_name})
            # 泛化命中也顺手固化成精确规则（下次同问法直走 rule，更快）
            self.paper.learn(q, s_ans, source="skill")
            return s_ans, "skill"

        self.graph.flow("skill", "llm")
        a = teacher.llm_answer(self.bank, q)
        self.graph.flow("llm", "answer")
        self.ifs.append("llm_answer", {"q": q, "a": a})
        self.paper.stats["llm_calls"] += 1
        self.paper.save()
        # 实时蒸馏：应答落底片的同一跳，规则+技能同时长上纸（不等夜间）
        live.learn_full(self.paper, self.skill, q, a)
        return a, "llm"


def night_shift(ifs, paper, skill, graph, day, since_seq=0):
    """夜间兜底巡检（原「夜间蒸馏工厂」，实时化后退化为幂等兜底）。

    live.learn_full 已在应答瞬间把 llm_answer 上纸；此处重扫只是
    幂等覆盖，账目 added=0 即「实时化生效」的审计证据。三道工序
    结构保留：兜底规则固化+兜底实体编译+图进化日快照。
    """
    # ① 规则固化
    rules = distill(ifs, paper, since_seq=since_seq)
    # ② 技能编译：实体索引增量
    ent_added = 0
    for ev in ifs.replay():
        if ev["type"] != "llm_answer" or ev["seq"] <= since_seq:
            continue
        d = ev["data"]
        if d.get("a") is not None and skill.add_entity(d["q"], d["a"]):
            ent_added += 1
    skill.save()
    # ③ 图进化快照
    share = graph.snapshot(day)
    return {"rules": rules, "entities_added": ent_added, "share": share}
