# -*- coding: utf-8 -*-
"""代理循环：先查纸→命中=纸决策（毫秒零LLM）→未命中→升级LLM→轨迹留档。

对应设计文档第二层运行时序；北极星指标=纸命中率（由 paper.stats 累计）。
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live
import oracle_teacher as teacher


class Agent:
    def __init__(self, efs, paper, bank=None):
        self.efs = efs
        self.paper = paper
        self.bank = bank if bank is not None else teacher.load_bank()

    def turn(self, q):
        """一轮交互：返回 (答案, 决策来源 'paper'|'llm')。"""
        self.efs.append("query", {"q": q})
        ans, hit = self.paper.lookup(q)
        if hit:
            self.efs.append("paper_hit", {"q": q, "a": ans})
            return ans, "paper"
        # 纸答不上 → 升级 LLM（MVP=oracle 教师桩；真 LLM 换此处实现）
        a = teacher.llm_answer(self.bank, q)
        self.efs.append("llm_answer", {"q": q, "a": a})
        self.paper.stats["llm_calls"] += 1
        self.paper.save()
        # 实时蒸馏：应答落底片的同一跳即上纸（不等夜间，对话即生长）
        live.learn_paper(self.paper, q, a)
        return a, "llm"
