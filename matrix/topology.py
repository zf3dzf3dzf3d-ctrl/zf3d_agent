# -*- coding: utf-8 -*-
"""第4步切片·拓扑变异图搜索：可执行策略拓扑 + 变异算子 + 拓扑账本。

攻克的诚实边界（README 第3步留档）：第3步的「图进化」=流量再分布，
真 GPTSwarm/AFlow 用优化器改图拓扑（加节点/换路径）——本模块把决策
管线做成**可变异的一等对象**：

  拓扑 = 纸层节点序列（按序试查，命中即答）+ 固定 llm 兜底节点
  初始序列 ["rule","skill","semantic"]，与第3步 FactoryAgent 同构。

四变异算子（预注册，全部确定性零 LLM）：
  REORDER  swap 相邻两层         ——「换路径」
  BYPASS   旁路某层（保留不删）   ——「换路径」
  MEMOIZE  加 memo 精确备忘节点插入头部 ——「加节点」
  RESTORE  恢复被旁路层          ——反向探索

六变异算子（v2，2026-11-27 alpha 增补，落实「真AFlow」挂账）：
  ADD_NODE   把注册表中已存在但未入管线的层转正插入管线 ——「加节点」
             （提案证据=影子卷独奏探针：该层能答对≥1题才提案）
  PATH_SWAP  高命中层跨位移动（非相邻），真「换路径」  ——「换路径」

守护纪律（母体法脉）：
  - 拓扑账本 topo_ledger.jsonl append-only：accept/reject/rollback 全留痕
  - 每次接受前自动快照旧序列入账（可回滚）；rollback 同步记账
  - 变异本体永远不直接污染纸层数据（paper/skill/semantic 零改动）
"""
import json
import os
import time


def _norm(q):
    """与 paper._key 同口径：小写去空白。"""
    return "".join(str(q).lower().split())


class MemoNode:
    """备忘纸节点：llm 高频问法的精确 key→答案直出表（进化期「加节点」的实体）。"""

    def __init__(self):
        self.table = {}   # norm_q -> answer
        self.hits = 0

    def compile(self, q, answer):
        self.table[_norm(q)] = answer

    def lookup(self, q):
        a = self.table.get(_norm(q))
        if a is not None:
            self.hits += 1
        return a, a is not None


class ExecTopology:
    """可执行拓扑：节点序列 + 层注册表 + 账本。decision() 即一次全管线决策。"""

    def __init__(self, path, layers, ledger_path=None):
        self.path = path
        self.layers = layers          # name -> callable(q)->(answer, hit)
        self.nodes = ["rule", "skill", "semantic"]   # 初始序列（与第3步同构）
        self.probes = {}              # 运行态统计：各层被试查次数（不落盘）
        self.answered = {}            # 运行态统计：各层实际答题次数（不落盘）
        self.memo = layers.get("memo")               # MemoNode 实例（MEMOIZE 用）
        self.llm_fn = layers["llm"]                  # 固定兜底
        self.bypassed = {}            # name -> True（旁路登记，恢复用）
        self.evaluating = False       # 影子评估中（评估期 llm 兜底不得学习/计数）
        self.ledger_path = ledger_path
        self._ledger_f = None
        if ledger_path:
            self._ledger_f = open(ledger_path, "a", encoding="utf-8")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.nodes = d.get("nodes", self.nodes)
            self.bypassed = d.get("bypassed", {})
            self.memo_table = d.get("memo_table", {})
            if self.memo is not None:
                self.memo.table = dict(self.memo_table)
        else:
            self.save()

    # ---- 决策 ----
    def decision(self, q, dry_run=False):
        """按序试查各层→命中即答；全 miss→llm 兜底。
        返回 {q,answer,layer,correct_hint,hops,latency_ms}。dry_run 只测不记。"""
        import time as _t
        t0 = _t.perf_counter()
        hops = 0
        for name in self.nodes:
            if self.bypassed.get(name):
                continue
            if not dry_run:
                self.probes[name] = self.probes.get(name, 0) + 1
            hops += 1
            if name == "memo":
                ans, hit = (self.memo.lookup(q) if self.memo else (None, False))
            else:
                ans, hit = self.layers[name](q)
            if hit and ans is not None:
                if not dry_run:
                    self.answered[name] = self.answered.get(name, 0) + 1
                lat = (_t.perf_counter() - t0) * 1000.0
                return {"q": q, "answer": ans, "layer": name,
                        "hops": hops, "latency_ms": round(lat, 4)}
        if not dry_run:
            self.probes["llm"] = self.probes.get("llm", 0) + 1
        ans, layer = self.llm_fn(q)      # 固定兜底（不计时延口径差异，如实并入总时延）
        hops += 1
        lat = (_t.perf_counter() - t0) * 1000.0
        return {"q": q, "answer": ans, "layer": layer,
                "hops": hops, "latency_ms": round(lat, 4)}

    # ---- 变异算子 ----
    def op_reorder(self, i):
        """swap nodes[i] 与 nodes[i+1]。返回新序列（apply 前可先评估）。"""
        if i < 0 or i + 1 >= len(self.nodes):
            return None
        n = list(self.nodes)
        n[i], n[i + 1] = n[i + 1], n[i]
        return n

    def op_bypass(self, name):
        if name in ("memo",) or name not in self.nodes:
            return None
        b = dict(self.bypassed)
        b[name] = True
        return {"nodes": list(self.nodes), "bypassed": b}

    def op_restore(self, name):
        if name not in self.bypassed:
            return None
        b = dict(self.bypassed)
        del b[name]
        return {"nodes": list(self.nodes), "bypassed": b}

    def op_memoize(self):
        n = list(self.nodes)
        if "memo" not in n:
            n.insert(0, "memo")      # 加节点：插头部（最快路径）
        return {"nodes": n, "bypassed": dict(self.bypassed)}

    # ---- 真AFlow算子v2（README 第4步挂账：加节点/换路径而不只是流量再分布）----
    def op_add_node(self, name, at=-1):
        """ADD_NODE：把注册表里已存在但未入管线的层转正插入 nodes。
        at=-1 插到 llm 兜底之前（保守位）；显式 at 指定索引。
        已在管线或未注册 → None（不可提案）。"""
        if name not in self.layers or name in self.nodes or name in ("memo", "llm"):
            return None
        n = list(self.nodes)
        if at < 0 or at > len(n):
            at = len(n)
        n.insert(at, name)
        return {"nodes": n, "bypassed": dict(self.bypassed)}

    def op_path_swap(self, name, to_idx):
        """PATH_SWAP：把层 name 跨位移动到 to_idx（真「换路径」，非相邻，
        与 REORDER 相邻交换互补）。目标越界/层不在管线 → None。"""
        if name not in self.nodes:
            return None
        n = list(self.nodes)
        if to_idx < 0 or to_idx >= len(n):
            return None
        n.remove(name)
        n.insert(to_idx, name)
        return {"nodes": n, "bypassed": dict(self.bypassed)}

    def apply(self, state):
        """应用候选拓扑状态 {nodes, bypassed}（评估通过后调用，自动先快照）。"""
        self._snapshot_old()
        self.nodes = list(state["nodes"])
        self.bypassed = dict(state["bypassed"])
        self.save()

    def rollback(self, reason="guard"):
        """守护回滚：恢复到最近一次快照。"""
        if not self._last_snapshot:
            return False
        self.nodes = list(self._last_snapshot["nodes"])
        self.bypassed = dict(self._last_snapshot["bypassed"])
        self._log("rollback", {"reason": reason,
                               "to_nodes": self.nodes, "to_bypassed": self.bypassed})
        self.save()
        return True

    # ---- 快照与账本 ----
    _last_snapshot = None

    def _snapshot_old(self):
        self._last_snapshot = {"nodes": list(self.nodes),
                               "bypassed": dict(self.bypassed)}

    def _log(self, action, payload):
        if self._ledger_f is None:
            return
        rec = {"ts": time.time(), "action": action}
        rec.update(payload)
        self._ledger_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self._ledger_f.flush()
        os.fsync(self._ledger_f.fileno())

    def log_eval(self, mutation, verdict, eval_metrics):
        self._log("eval", {"mutation": mutation, "verdict": verdict,
                           "metrics": eval_metrics})

    def log_accept(self, mutation, state, eval_metrics):
        self._log("accept", {"mutation": mutation, "state": state,
                             "metrics": eval_metrics})

    def log_reject(self, mutation, eval_metrics):
        self._log("reject", {"mutation": mutation, "metrics": eval_metrics})

    def save(self):
        d = {"nodes": self.nodes, "bypassed": self.bypassed,
             "memo_table": (self.memo.table if self.memo is not None else {})}
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)

    def describe(self):
        parts = []
        for n in self.nodes:
            parts.append(("[%s]" % n) if self.bypassed.get(n) else n)
        return " -> ".join(parts) + " -> llm"
