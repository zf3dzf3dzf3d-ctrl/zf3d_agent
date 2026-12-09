# -*- coding: utf-8 -*-
"""第二层·决策纸层·第三级形态：策略图（GPTSwarm 式可优化计算图）。

代理决策管线 = 计算图：节点是操作，边是信息流，边权=流量计数。
管线拓扑：entry→rule -(hit)→answer；rule 未命中→skill -(hit)→answer；
skill 未命中→llm→answer。
「图结构进化」（AFlow/GPTSwarm 语义）：夜间蒸馏快照各边流量占比——
高频路径（技能边）崛起、低频路径（LLM 边）萎缩，即纸的结构在被优化。
本 MVP 的进化=流量再分布（诚实边界：真 GPTSwarm 用优化器改图拓扑）。
"""
import json
import os

EDGES = ["entry->rule", "rule->answer", "rule->skill",
         "skill->answer", "skill->llm", "llm->answer"]


class PolicyGraph:
    def __init__(self, path):
        self.path = path
        self.weights = {e: 0 for e in EDGES}
        self.edge_log = []       # 夜间快照：各边流量占比（结构进化时间线）
        if os.path.exists(path):
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.weights = {e: d.get("weights", {}).get(e, 0) for e in EDGES}
            self.edge_log = d.get("edge_log", [])
        else:
            self.save()

    def flow(self, src, dst):
        self.weights["%s->%s" % (src, dst)] += 1

    def snapshot(self, day):
        total = sum(self.weights.values()) or 1
        share = {e: round(self.weights[e] / total, 4) for e in EDGES}
        self.edge_log.append({"day": day, "share": share})
        self.save()
        return share

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"weights": self.weights, "edge_log": self.edge_log},
                      f, ensure_ascii=False, indent=1)
