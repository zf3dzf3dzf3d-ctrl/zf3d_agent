# -*- coding: utf-8 -*-
"""第4步切片·拓扑进化器：夜间确定性优化器——提案、评估、接受/拒绝、守护回滚。

接棒点（README 第4步挂账）：真 AFlow 是「经验驱动树搜索+代码级验证」；
本切片落「守护式拓扑搜索」最小闭环：每夜用白天流量统计产变异提案，
在影子题流上评估候选拓扑，比现任好才接受，比现任差自动回滚。

设计原则：
  - 确定性零 LLM：提案来自流量统计（哪层吃得多则升位/加备忘），评估用
    固定影子卷，全部可复现。
  - 守护门：候选必须全过影子卷正确性，且不比现任差（准确率/时延双指标，
    时延容忍带宽 15%），否则拒绝或回滚。
  - MEMOIZE 的答案来源 = 白天 oracle 教师答案（教师口径即考题标准答案，
    memo 学的是教师口径，不是自己编）。
"""
import json
import os

import topology as topo_mod


class Evolver:
    """守护式拓扑搜索器。挂接 ExecTopology，夜里跑 night_evolve。"""

    def __init__(self, exec_topology, shadow_exam, correctness_fn):
        self.topo = exec_topology
        self.exam = shadow_exam          # 影子卷: list[{"q","expect"}]
        self.correctness_fn = correctness_fn   # (q, answer) -> bool

    # ---- 提案（确定性规则）----
    def propose(self, flow_stats):
        """按流量统计产变异提案。flow_stats: {layer: {"probed","answered","answers"}}"""
        proposals = []
        probes = {k: v.get("probed", 0) for k, v in flow_stats.items()}
        nodes = self.topo.nodes
        for i, name in enumerate(nodes):
            if name == "memo":
                continue
            # REORDER：某层被查得多且非末位，与后一位交换让它更早试查
            if i + 1 < len(nodes) and name != "memo":
                nxt = nodes[i + 1]
                if probes.get(name, 0) >= probes.get(nxt, 0) * 2 and probes.get(name, 0) >= 6:
                    new_nodes = self.topo.op_reorder(i)
                    if new_nodes:
                        proposals.append({"op": "REORDER", "at": i,
                                          "layer": name, "nodes": new_nodes})
        # BYPASS：被查得多但答题少（低效层）——probed>=10 且 answered/probed<0.1
        for name, st in flow_stats.items():
            if name in ("memo", "llm"):
                continue
            p = st.get("probed", 0)
            a = st.get("answered", 0)
            if p >= 10 and (a / p) < 0.1:
                new_state = self.topo.op_bypass(name)
                if new_state:
                    proposals.append({"op": "BYPASS", "layer": name, "state": new_state})
        # MEMOIZE：llm 兜底里重复 >=2 次的同问法，逐个提案（每夜最多 5 个，sorted 保序）
        llm = flow_stats.get("llm", {})
        answers = llm.get("answers", {})   # {q: {"count":n, "answer":a}}
        memoized = 0
        for q, st in sorted(answers.items()):
            if memoized >= 5:
                break
            if st.get("count", 0) < 2:
                continue
            if self.topo.memo is None or topo_mod._norm(q) in self.topo.memo.table:
                continue   # 已在 memo 表的问法不再重复提案
            proposals.append({"op": "MEMOIZE", "q": q, "a": st.get("answer")})
            memoized += 1
        # ---- v2 提案：真AFlow「加节点」——闲置层独奏探针（确定性，影子卷即证据）----
        # 白天流量永远探测不到未入管线的层（probes 只记管线内层），所以提案
        # 证据不能来自流量：遍历层注册表（而非 flow_stats），让所有「注册了
        # 但还没进管线」的层在影子卷上独奏一遍，能接住 ≥1 题（且答对）才
        # 值得提案转正；是否真的转正仍由守护门对全管线评估裁决。
        for name in self.topo.layers:
            if name in ("memo", "llm") or name in self.topo.nodes:
                continue   # 已在管线/非管线层不提案
            if not self.topo.op_add_node(name):
                continue   # 不可入管线（防御，正常不会走到）
            fn = self.topo.layers.get(name)
            solo_hits = 0
            for it in self.exam:
                try:
                    ans, hit = fn(it["q"])
                except Exception:
                    ans, hit = None, False
                if hit and ans is not None and self.correctness_fn(it["q"], ans):
                    solo_hits += 1
            if solo_hits > 0:
                proposals.append({"op": "ADD_NODE", "name": name,
                                  "solo_hits": solo_hits})
        # ---- v2 提案：真AFlow「换路径」PATH_SWAP——高命中层被压在深处 ----
        # 某层命中率高（answered/probed>=0.5 且 probed>=10）却排在第 2 位
        # 之后（前面≥2 层在白耗探查），提案把它跨位提到 1 号位（保守目标，
        # 不抢 memo 头位）；是否接受由守护门对全管线评估裁决。
        idx = {n: i for i, n in enumerate(nodes)}
        for name, st in flow_stats.items():
            if name in ("memo", "llm") or name not in idx:
                continue
            i = idx[name]
            p = st.get("probed", 0)
            a = st.get("answered", 0)
            if i >= 2 and p >= 10 and a >= p * 0.5:
                state = self.topo.op_path_swap(name, 1)
                if state:
                    proposals.append({"op": "PATH_SWAP", "layer": name,
                                      "to": 1, "state": state})
        return proposals

    # ---- 评估（影子卷上试跑候选）----
    def _eval_state(self, state):
        """临时切换到候选状态跑影子卷，返回指标后恢复现任。
        指标: correct/total, p50_latency_ms, hops_mean"""
        old_nodes = list(self.topo.nodes)
        old_byp = dict(self.topo.bypassed)
        self.topo.nodes = list(state["nodes"])
        self.topo.bypassed = dict(state["bypassed"])
        self.topo.evaluating = True
        try:
            lat_list = []
            hops_all = []
            correct = 0
            for item in self.exam:
                r = self.topo.decision(item["q"], dry_run=True)
                lat_list.append(r["latency_ms"])
                hops_all.append(r["hops"])
                if self.correctness_fn(item["q"], r["answer"]):
                    correct += 1
            lat_list.sort()
            n = len(lat_list) or 1
            p50 = lat_list[n // 2]
            return {"correct": correct, "total": len(self.exam),
                    "acc": correct / float(n), "p50_ms": round(p50, 4),
                    "hops_mean": round(sum(hops_all) / float(n), 3)}
        finally:
            self.topo.nodes = old_nodes
            self.topo.bypassed = old_byp
            self.topo.evaluating = False

    def _eval_current(self):
        return self._eval_state({"nodes": self.topo.nodes,
                                 "bypassed": self.topo.bypassed})

    # ---- 守护门与变异循环 ----
    LAT_BAND = 1.15      # 候选 p50 不慢于现任的 115%
    ACC_BAND = 0.98      # 候选 acc 不低于现任的 98%

    def _guard_pass(self, cand, cur):
        if cand["correct"] < cur["correct"]:
            return False, "correct_regression"
        if cand["acc"] + 1e-12 < cur["acc"] * self.ACC_BAND:
            return False, "acc_regression"
        if cand["p50_ms"] > cur["p50_ms"] * self.LAT_BAND + 1e-9:
            return False, "latency_regression"
        return True, "ok"

    def night_evolve(self, flow_stats, day, base_state=None, inject_faults=None):
        """一夜进化：提案->逐个评估->守护门->接受/拒绝；接受即落账，终态校验失败回滚。
        base_state: 兜底安全态（首轮失败时回这里），形如 {"nodes","bypassed"}。
        inject_faults: 注入故障提案清单（守护机制测试用，走完整评估-守护路径）。
        返回 {accepted:[], rejected:[], eval_cur, eval_final, mutations}"""
        accepted, rejected = [], []
        eval_cur = self._eval_current()
        all_proposals = list(inject_faults or []) + self.propose(flow_stats)
        for p in all_proposals:
            if p["op"] == "MEMOIZE":
                if self.topo.memo is not None:
                    self.topo.memo.compile(p["q"], p["a"])
                state = self.topo.op_memoize()
                if state is None:
                    continue
            elif p["op"] == "BYPASS":
                name = p.get("name")
                if not name or name not in self.topo.nodes:
                    continue
                # BYPASS 可从算子参数完整重建状态（旁路登记，节点序不变）
                state = p.get("state") or {
                    "nodes": p.get("nodes") or list(self.topo.nodes),
                    "bypassed": dict(self.topo.bypassed, **{name: True})}
            elif p["op"] in ("REORDER", "PATH_SWAP"):
                state = p.get("state") or (
                    {"nodes": p["nodes"], "bypassed": self.topo.bypassed}
                    if p.get("nodes") is not None else None)
                if state is None:   # 提案缺状态且算子无法重建 → 不可评估
                    continue
            elif p["op"] == "ADD_NODE":
                state = self.topo.op_add_node(p.get("name"),
                                              p.get("at", -1))
                if state is None:   # 算子拒绝（未注册/兜底层/已入管线）→ 不可评估
                    continue
            else:
                continue
            cand = self._eval_state(state)
            ok, why = self._guard_pass(cand, eval_cur)
            verdict = "accept" if ok else "reject:" + why
            self.topo.log_eval(p, verdict, {"cand": cand, "cur": eval_cur})
            if ok:
                self.topo.apply(state)           # apply 内部自动快照旧态
                self.topo.log_accept(p, state, cand)
                accepted.append(p)
                eval_cur = cand                  # 现任即最新接受态（贪心爬坡）
            else:
                self.topo.log_reject(p, cand)
                if p["op"] == "MEMOIZE" and self.topo.memo is not None:
                    # 拒绝的 MEMOIZE 撤回已编译的 memo 条目（不留休眠污染）
                    self.topo.memo.table.pop(topo_mod._norm(p["q"]), None)
                rejected.append(dict(p, why=why))
        # 终态守护：跑完一夜后现任必须仍不差于当日开局
        final = self._eval_current()
        if base_state is not None:
            base_eval = self._eval_state(base_state)
            ok, why = self._guard_pass(final, base_eval)
            if not ok:
                self.topo.nodes = list(base_state["nodes"])
                self.topo.bypassed = dict(base_state["bypassed"])
                self.topo._log("rollback", {"day": day, "reason": why,
                                            "final": final, "base": base_eval})
                self.topo.save()
                final = self._eval_current()
                return {"accepted": accepted, "rejected": rejected,
                        "eval_start": base_eval, "eval_final": final,
                        "rolled_back": why}
        self.topo.log_eval({"op": "NIGHT_END"}, "final", final)
        return {"accepted": accepted, "rejected": rejected,
                "eval_start": None, "eval_final": final, "rolled_back": None}
