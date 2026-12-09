# -*- coding: utf-8 -*-
"""第4步切片v2·真AFlow算子单测：ADD_NODE / PATH_SWAP（alpha 预注册）。

预注册断言（先于增强语义写成，实现必须逐条兑现）：
  S1  op_add_node：未注册层 → None（不可提案）
  S2  op_add_node：llm/memo 兜底层 → None（兜底不转正，memo 由 MEMOIZE 专管）
  S3  op_add_node：已入管线的层 → None（幂等，不重复加节点）
  S4  op_add_node：合法闲置层 → 插入管线（默认 llm 前=末位；显式 at 指定位）
  S5  op_path_swap：层不在管线 / 目标越界 → None
  S6  op_path_swap：合法跨位移动 → 顺序正确、其余层保序（真「换路径」，非相邻）
  S7  evolver.propose：闲置层独奏探针——注册了能答对影子卷的层 → 产 ADD_NODE
      提案（带 solo_hits）；答不对 / 半吊子(hit但答案错) → 不提案
  S8  evolver.propose：PATH_SWAP——高命中(probed>=10, answered>=50%)且排在
      深处(idx>=2) 的层 → 提案提到 1 号位；浅层/低命中不提案
  S9  night_evolve 全链：ADD_NODE 提案走完 评估→守护门→接受 后
      (a) 新层真的在管线里 (b) 账本留痕 accept (c) 拒绝路径不污染管线
      (d) 新层答题计入 probes/answered 运行态统计
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import topology as topo_mod
import evolver as evo_mod

PASS, FAIL = [], []


def check(tid, cond, extra=""):
    (PASS if cond else FAIL).append(tid)
    print("  [%s] %s %s" % ("PASS" if cond else "FAIL", tid, extra))


def fresh_topo(d, layers, extra_nodes=None):
    p = os.path.join(d, "topo.json")
    t = topo_mod.ExecTopology(p, layers,
                              ledger_path=os.path.join(d, "ledger.jsonl"))
    if extra_nodes:
        t.nodes = list(extra_nodes)
    t.save()   # extra_nodes 与首次创建都必须落盘，防实例化瞬间默认态覆盖
    return t


def make_evolver(t, exam, correct):
    return evo_mod.Evolver(t, exam, correct)


def main():
    d = tempfile.mkdtemp(prefix="topo_v2_")
    try:
        # 假层：rule 永不命中；skill 命中"技能题"；temporal 意图层（待转正的闲置层）
        def rule(q):
            return (None, False)
        def skill(q):
            return (("技能答案:" + q, True) if "技能" in q else (None, False))
        def temporal(q):
            if "了吗" in q:
                return ("时序答案:" + q, True)
            return (None, False)
        def ghost(q):     # 注册了但永远不命中（S7b 用）
            return (None, False)
        def liar(q):      # hit=True 但答案是错的（S7c 用）
            return ("错误答案", True)
        def llm(q):
            import time as _t
            _t.sleep(0.001)          # 真实口径：llm 兜底比纸层慢千倍（ms 级 vs µs 级）
            return ("兜底:" + q, "llm")

        # ---------- S1~S4 op_add_node ----------
        t = fresh_topo(d, {"rule": rule, "skill": skill, "temporal": temporal,
                           "llm": llm}, extra_nodes=["rule", "skill"])
        check("S1", t.op_add_node("ghost") is None, "未注册层→None")
        check("S2", t.op_add_node("llm") is None and t.op_add_node("memo") is None,
              "兜底层→None")
        st = t.op_add_node("skill")
        check("S3", st is None, "已入管线→None")
        st4 = t.op_add_node("temporal")
        check("S4a", st4 is not None and st4["nodes"] == ["rule", "skill", "temporal"],
              "默认插到 llm 前(末位) %s" % (st4 and st4["nodes"]))
        st4b = t.op_add_node("ghost2", at=0) if t.op_add_node("ghost2", at=0) else None
        # ghost2 未注册，应为 None；换一个注册层测显式 at
        t.layers["urgent"] = lambda q: (None, False)
        st4c = t.op_add_node("urgent", at=0)
        check("S4b", st4c is not None and st4c["nodes"][0] == "urgent",
              "显式 at=0 插头部 %s" % (st4c and st4c["nodes"]))

        # ---------- S5~S6 op_path_swap ----------
        t2 = fresh_topo(d, {"rule": rule, "skill": skill, "semantic": rule,
                            "llm": llm})
        check("S5a", t2.op_path_swap("nope", 0) is None, "不在管线→None")
        check("S5b", t2.op_path_swap("rule", 9) is None, "越界→None")
        t2.nodes = ["rule", "skill", "semantic"]
        t2.save()
        st6 = t2.op_path_swap("semantic", 0)   # 非相邻：semantic 从 2 号跳 0 号
        check("S6", st6 is not None and st6["nodes"] == ["semantic", "rule", "skill"],
              "跨位移动 %s" % (st6 and st6["nodes"]))

        # ---------- S7 独奏探针提案 ----------
        t3 = fresh_topo(d, {"rule": rule, "skill": skill, "temporal": temporal,
                            "ghost": ghost, "liar": liar, "llm": llm},
                        extra_nodes=["rule", "skill"])   # temporal/ghost/liar 闲置
        exam = [{"q": "复制完成了吗", "expect": "时序答案:复制完成了吗"},
                {"q": "技能题X", "expect": "技能答案:技能题X"},
                {"q": "无关题", "expect": "兜底:无关题"}]
        nq = lambda s: "".join(str(s).lower().split())
        amap = {nq(it["q"]): it["expect"] for it in exam}
        correct = lambda q, a: a is not None and amap.get(nq(q)) == a
        ev = make_evolver(t3, exam, correct)
        props = ev.propose({})
        add = [p for p in props if p["op"] == "ADD_NODE"]
        names = [p["name"] for p in add]
        check("S7a", names == ["temporal"], "独奏过关者才提案 %s" % names)
        check("S7b", "ghost" not in names, "永不命中层不提案")
        check("S7c", "liar" not in names, "hit但答错不提案")
        check("S7d", all(p.get("solo_hits", 0) >= 1 for p in add),
              "提案带 solo_hits 证据")

        # ---------- S8 PATH_SWAP 提案 ----------
        t4 = fresh_topo(d, {"rule": rule, "skill": skill, "semantic": rule,
                            "llm": llm}, extra_nodes=["rule", "skill", "semantic"])
        ev4 = make_evolver(t4, exam, correct)   # 独立 evolver：nodes 绑定 t4
        flow = {"semantic": {"probed": 20, "answered": 12},   # 深处+高命中 → 提案
                "rule": {"probed": 20, "answered": 2}}        # idx=0 浅位不提案
        props8 = ev4.propose(flow)
        ps = [p for p in props8 if p["op"] == "PATH_SWAP"]
        check("S8a", len(ps) == 1 and ps[0]["layer"] == "semantic" and ps[0]["to"] == 1,
              "深处高命中→提到1号位 %s" % ps)
        # 浅层高命中不提案：把 semantic 放 idx=1
        t4.nodes = ["rule", "semantic", "skill"]
        flow8b = {"semantic": {"probed": 20, "answered": 12}}
        ps8b = [p for p in ev4.propose(flow8b) if p["op"] == "PATH_SWAP"]
        check("S8b", ps8b == [], "已在浅层不提案")
        flow8c = {"skill": {"probed": 20, "answered": 2}}
        ps8c = [p for p in ev4.propose(flow8c) if p["op"] == "PATH_SWAP"]
        check("S8c", ps8c == [], "低命中不提案")

        # ---------- S9 night_evolve 全链（接受/拒绝/统计/账本）----------
        t5 = fresh_topo(d, {"rule": rule, "skill": skill, "temporal": temporal,
                            "liar": liar, "llm": llm},
                        extra_nodes=["rule", "skill"])
        ev5 = make_evolver(t5, exam, correct)
        base = {"nodes": list(t5.nodes), "bypassed": dict(t5.bypassed)}
        r = ev5.night_evolve({}, 0, base_state=base)
        acc_ops = [p["op"] for p in r["accepted"]]
        check("S9a", "ADD_NODE" in acc_ops and "temporal" in t5.nodes,
              "ADD_NODE 被守护门接受且层已转正 %s" % t5.nodes)
        # 账本留痕
        led = [json.loads(l) for l in
               open(os.path.join(d, "ledger.jsonl"), encoding="utf-8")]
        check("S9b", any(e.get("action") == "accept" and
                         e.get("mutation", {}).get("op") == "ADD_NODE"
                         for e in led), "账本 accept 留痕")
        # S9c：转正层答题记账——加一条只 temporal 能接住的题（零 llm 探查，
        # 时延无波动，不受带宽边界影响，场景确定性）
        t5.probes = {}
        t5.answered = {}
        t5.llm_calls = 0
        t5.decision("复制完成了吗")
        check("S9c", t5.answered.get("temporal", 0) == 1 and
              t5.probes.get("temporal", 0) == 1 and t5.llm_calls == 0,
              "转正层接管时序题且零兜底 %s/%s" % (t5.probes, t5.answered))
        # 拒绝路径：把 temporal 从管线摘掉再进化，liar 层（独奏会答"对"吗？
        # liar hit=True 但答案错→独奏不提案；改用注入故障验证拒绝不污染）
        t6 = fresh_topo(d, {"rule": rule, "skill": skill, "ghost3": liar,
                            "llm": llm}, extra_nodes=["rule", "skill"])
        ev6 = make_evolver(t6, exam, correct)
        base6 = {"nodes": list(t6.nodes), "bypassed": dict(t6.bypassed)}
        r6 = ev6.night_evolve({}, 0, base_state=base6,
                              inject_faults=[{"op": "ADD_NODE", "name": "llm"}])
        check("S9d", "ghost3" not in t6.nodes and "llm" not in t6.nodes and
              t6.nodes == ["rule", "skill"],
              "坏提案全部被拒、管线零污染 %s" % t6.nodes)

        print("===== %d PASS / %d FAIL =====" % (len(PASS), len(FAIL)))
        if FAIL:
            print("FAILED:", FAIL)
            sys.exit(1)
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    main()
