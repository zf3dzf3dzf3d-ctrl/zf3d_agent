# -*- coding: utf-8 -*-
"""第 8 步·领域决策纸（DomainPaper）：科研/赚钱/趋势领域的时效性规则纸。

用户方向令（2026-11-27）：「不需要做梦机器，要真实的在科研、未来、赚钱
领域走向未来」。

真实领域的本质特征——**结论带时效**：
  科研：实验结论只在测量条件不变时有效（换了数据集/版本就得重验）；
  赚钱：行情/净值/信号一天一变，昨天的买点信号今天可能是陷阱；
  趋势：市场情绪/技术趋势有半衰期，过期策略照用会亏。

做梦机器的行为：把 N 天前的结论当新鲜答案端出来，不标注依据时间——
它无法区分「我记得」和「现在还成立」。这是 LLM 幻觉的领域版。

领域决策纸的硬件反制——TTL（time-to-live）强制失效：
  1) 每条决策规则带 ttl_days（时效）+ learned_at（学习时刻）+ source（依据）；
  2) lookup 时 now - learned_at > ttl → **拒绝直出**，返回诚实降级：
     「该结论依据 X（来源），记录于 N 天前，已超时效，建议重新验证」
     + 旧答案仅作参考附注。绝不装新鲜；
  3) refresh(q) 重验证后规则复活（refresh_count+1，可审计）；
  4) 无规则一律 miss 回落，零编造。

与纸族协议一致：lookup(q, now=None) → (answer|stale_notice, hit_bool)；
过期降级的 hit=False（不算真命中，计入 stale_rejects 可审计）。
now 可注入（时间旅行实验，确定性可复跑），None=真实当前时间。
"""
import json
import os
import re
import time


def normalize(q):
    """问法归一：小写、去空白与尾部标点。与纸族词面归一同级。"""
    q = (q or "").strip().lower()
    q = re.sub(r"[？?。！!，,\s]+$", "", q)
    q = re.sub(r"\s+", "", q)
    return q


class DomainPaper:
    """带 TTL 的领域决策规则纸。过期强制失效，诚实降级，零编造。"""

    def __init__(self, path, default_ttl_days=30):
        self.path = path
        self.default_ttl_days = default_ttl_days
        self.rules = {}      # key -> rule dict
        self.stats = {"fresh_hits": 0, "stale_rejects": 0, "misses": 0,
                      "refreshes": 0}
        if os.path.exists(path):
            d = json.load(open(path, encoding="utf-8"))
            self.rules = d.get("rules", {})
            self.stats.update(d.get("stats", {}))

    # ── 学习：领域决策规则（带时效与依据）────────────────────
    def learn(self, q, answer, source, ttl_days=None, domain="general",
              now=None):
        """登记一条领域决策规则。now 可注入过去时刻（时间旅行实验）。"""
        key = normalize(q)
        if not key:
            return False
        ts = now if now is not None else time.time()
        is_refresh = key in self.rules
        self.rules[key] = {
            "q": q,
            "answer": answer,
            "source": source,          # 依据来源（可审计）
            "domain": domain,          # 科研/finance/trend/general
            "ttl_days": ttl_days if ttl_days is not None else self.default_ttl_days,
            "learned_at": ts,
            "refresh_count": (self.rules[key]["refresh_count"] + 1)
                             if is_refresh else 0,
        }
        if is_refresh:
            self.stats["refreshes"] += 1
        return True

    # ── 查找：先命中，再验时效，过期强制降级 ────────────────
    def lookup(self, q, now=None):
        """返回 (answer|降级提示, hit_bool)。

        新鲜命中 → (answer, True)
        过期     → (降级提示含依据/时效/建议重验, False)——绝不直出旧答案
        无规则   → (None, False) miss 回落，零编造
        """
        key = normalize(q)
        rule = self.rules.get(key)
        t0 = time.perf_counter()
        if rule is None:
            self.stats["misses"] += 1
            self.last_latency = time.perf_counter() - t0
            return None, False
        now_ts = now if now is not None else time.time()
        age_days = (now_ts - rule["learned_at"]) / 86400.0
        ttl = rule["ttl_days"]
        if age_days > ttl:
            # ── 诚实降级：标注依据/年龄/时效，旧答案仅作参考 ──
            notice = ("⏰ 该结论已过期：依据「%s」，记录于 %.0f 天前"
                      "（时效 %d 天），建议重新验证后再采信。"
                      "旧参考：%s" % (rule["source"], age_days, ttl,
                                     rule["answer"]))
            self.stats["stale_rejects"] += 1
            self.last_latency = time.perf_counter() - t0
            return notice, False
        self.stats["fresh_hits"] += 1
        self.last_latency = time.perf_counter() - t0
        return rule["answer"], True

    # ── 重验证回路：过期规则的复活通道 ─────────────────────
    def refresh(self, q, new_answer=None, source=None, ttl_days=None,
                now=None):
        """重验证：刷新内容与 learned_at（数据源确认后调用）。

        无审计的复活是不允许的——refresh_count 只增不减，可追溯。
        """
        key = normalize(q)
        if key not in self.rules:
            return False
        ts = now if now is not None else time.time()
        rule = self.rules[key]
        rule["learned_at"] = ts
        rule["refresh_count"] += 1
        if new_answer is not None:
            rule["answer"] = new_answer
        if source is not None:
            rule["source"] = source
        if ttl_days is not None:
            rule["ttl_days"] = ttl_days
        self.stats["refreshes"] += 1
        return True

    def save(self):
        d = os.path.dirname(self.path)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"rules": self.rules, "stats": self.stats},
                      f, ensure_ascii=False, indent=1)
