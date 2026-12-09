# -*- coding: utf-8 -*-
"""决策纸层 v2（第 9 步）：持久化规法落地——deferred save + 底片账本重放重建。

接棒点（README 第8步 charlie 压测规法定案，此前只是结论未落码）：
- R1 读路径的答案在 dict：deferred save（学 N 条只落盘一次，内存实时生效不变）
- R2 崩溃窗口的答案在底片：append-only 账本 ledger + 进程B重放重建纸
- R3 兼容：默认 eager 路径字节级不变；ledger 功能 opt-in，旧 paper.json 完全兼容

预注册验收（跑前钉死，防事后挑数）：
  R1 deferred 均摊上纸延迟 @10k 规则 < eager 的 1/10（含内存实时生效）
  R2 kill -9 等价崩溃（学 N 条不 flush）后，进程B从底片账本重放重建：
     rules 全集+答案 100% 对账（重建≠丢失，是恢复）
  R3 eager 路径兼容：不传 ledger/defer 时行为与旧版一致（方法签名/返回值不变）
  R4 revoked 状态可重建：撤销后崩溃→重建→仍停发（法4「纸只划线不撕页」跨进程成立）

账本设计（append-only JSONL，与 ifes.py 同构）：
  paper_learn   {key,q,answer,source}  上纸即记（逐行 flush+fsync，崩溃窗口=底片兜底之根）
  paper_revoke  {key,reason,by}        法4撤销即记
  paper_restore {key}                  法4复活即记
"""
import json, os, time, atexit


class Paper:
    def __init__(self, path, ledger=None, defer_save=False):
        self.path = path
        self.rules = {}      # trigger_key -> {"answer","source","hits","learned_at","revoked"?}
        self.stats = {"paper_hits": 0, "llm_calls": 0}
        self.ledger_path = ledger
        self.defer_save = bool(defer_save)
        self._dirty = 0
        self._ledger_f = None
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                d = self._load(f)
            self.rules = d.get("rules", {})
            self.stats = d.get("stats", self.stats)
        else:
            self.save()
        if ledger:
            self._ledger_f = open(ledger, "a", encoding="utf-8")
            atexit.register(self._close_ledger)

    def _load(self, f):
        try:
            return json.load(f)
        except Exception:
            return {"rules": {}, "stats": {"paper_hits": 0, "llm_calls": 0}}

    def lookup(self, q):
        """查纸。命中→(answer, True)；未命中或已撤销→(None, False)。"""
        key = self._key(q)
        r = self.rules.get(key)
        if r is not None and not r.get("revoked"):
            r["hits"] += 1
            self.stats["paper_hits"] += 1
            return r["answer"], True
        return None, False

    def knows(self, q):
        """只读探针：该题当前是否可答（未撤销才算懂）。供社会路由感知遗忘——
        路由纸从「谁见过该题」升级为「谁现在还懂该题」（gate3b 扰动基准的修复）。"""
        r = self.rules.get(self._key(q))
        return r is not None and not r.get("revoked")

    def learn(self, q, answer, source="llm"):
        """上纸：内存即时生效；落盘走 deferred（R1）或 eager（默认兼容旧版）；
        ledger 存在时上纸事件逐行落底片（R2 崩溃兜底之根）。"""
        key = self._key(q)
        existed = key in self.rules
        self.rules[key] = {
            "answer": answer,
            "source": source,
            "hits": self.rules[key]["hits"] if existed else 0,
            "learned_at": time.time(),
        }
        self._ledger("paper_learn", {"key": key, "q": q, "answer": answer, "source": source})
        if self.defer_save:
            self._dirty += 1
        else:
            self.save()
        return "updated" if existed else "added"

    # ---- 法4 撤销/复活：底片同步记账（R4 可重建的前提）----
    def revoke(self, key_or_q, reason="manual", by="human"):
        """按 key 或原问法撤销：划线保留，立即停发，账本留痕。返回 True=已撤销。"""
        key = self._key(key_or_q)
        r = self.rules.get(key)
        if r is None or "revoked" in r:
            return False
        r["revoked"] = {"reason": reason, "by": by, "ts": time.time()}
        self._ledger("paper_revoke", {"key": key, "reason": reason, "by": by})
        if not self.defer_save:
            self.save()
        return True

    def restore(self, key_or_q):
        """复活：摘除撤销标记。返回 True=已复活。"""
        r = self.rules.get(self._key(key_or_q))
        if r is None or "revoked" not in r:
            return False
        del r["revoked"]
        self._ledger("paper_restore", {"key": self._key(key_or_q)})
        if not self.defer_save:
            self.save()
        return True

    def _ledger(self, etype, data):
        if self._ledger_f is not None:
            self._ledger_f.write(json.dumps({"type": etype, "data": data, "ts": time.time()},
                                            ensure_ascii=False) + "\n")
            self._ledger_f.flush()
            try:
                os.fsync(self._ledger_f.fileno())   # 逐事件 fsync：kill -9 级崩溃也不丢
            except OSError:
                pass

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"rules": self.rules, "stats": self.stats},
                      f, ensure_ascii=False, indent=1)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        for i in range(5):                # Windows 占用重试（杀毒/索引/并发读瞬间锁文件）
            try:
                os.replace(tmp, self.path)  # 原子替换：永无 0 字节截断窗口（2026-11-27 事故复盘）
                break
            except OSError:
                if i == 4:
                    raise
                time.sleep(0.05 * (i + 1))
        self._dirty = 0

    def flush(self):
        """deferred 模式下把内存纸落盘（会话级/批量/退出钩子调用点）。"""
        if self._dirty > 0:
            self.save()

    def _key(self, q):
        """归一化触发词：小写去空白（与 v1 一致）。"""
        return "".join(str(q).lower().split())

    def size(self):
        return len(self.rules)

    def hit_rate(self):
        t = self.stats["paper_hits"] + self.stats["llm_calls"]
        return round(self.stats["paper_hits"] / t, 4) if t else 0.0

    def _close_ledger(self):
        if self._ledger_f is not None:
            self._ledger_f.close()
            self._ledger_f = None

    # ============ 第 9 步：底片→纸重建（进程B入口）============
    @staticmethod
    def rebuild_from_ledger(ledger_path, paper_path, stats=None):
        """底片账本重放 → 全新纸实例。返回 (paper, n_learn, n_revoke, n_restore)。

        语义：纸 JSON 是 checkpoint，账本按序重放覆盖——账本事件是最后真相
        （learn 后 revoke 的规则重建后仍 revoked，R4）。
        """
        p = Paper(paper_path)          # 以纸 checkpoint 为底（含历史规则与 revoked）
        n = [0, 0, 0]
        if not os.path.exists(ledger_path):
            return p, 0, 0, 0
        with open(ledger_path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue   # 半截行（进程A崩溃瞬间截断）：跳过，append-only 兜底语义
                t = ev.get("type")
                d = ev.get("data") or {}
                if t == "paper_learn":
                    key = d.get("key")
                    if not key:
                        continue
                    existed = key in p.rules
                    old_revoked = p.rules[key].get("revoked") if existed else None
                    old_lineage = p.rules[key].get("lineage") if existed else None
                    p.rules[key] = {
                        "answer": d.get("answer"),
                        "source": d.get("source", "llm"),
                        "hits": p.rules[key].get("hits", 0) if existed else 0,
                        "learned_at": ev.get("ts", time.time()),
                    }
                    if old_revoked is not None:
                        # 【修复 2026-12-05】learn 重放不解除划线：只有 paper_restore
                        # 事件能复活（法4 跨进程语义）。历史数据里撤销曾绕过账本
                        # （rule_law 直改），不保留会因重放旧 learn 复活已划线规则。
                        p.rules[key]["revoked"] = old_revoked
                    if old_lineage is not None:
                        # 【修复 2026-12-05】谱系同划线：learn 重放不抹前世（法2
                        # 纸上不留无主之墨），否则追平重放会把 supersede 谱系洗掉。
                        p.rules[key]["lineage"] = old_lineage
                    n[0] += 1
                elif t == "paper_revoke":
                    r = p.rules.get(d.get("key"))
                    if r is not None and "revoked" not in r:
                        r["revoked"] = {"reason": d.get("reason", "replay"),
                                        "by": d.get("by", "replay"),
                                        "ts": ev.get("ts", time.time())}
                        n[1] += 1
                elif t == "paper_restore":
                    r = p.rules.get(d.get("key"))
                    if r is not None and "revoked" in r:
                        del r["revoked"]
                        n[2] += 1
        return p, n[0], n[1], n[2]
