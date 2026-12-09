# -*- coding: utf-8 -*-
"""forget.py —— 纸遗忘优化器（三永不·永不丢失之二三：压缩精华+自动遗忘优化）。

用户战略令（2026-11-28，全局/用户战略令-三永不-20261128）：
矩阵母体要 ①压缩所有历史数据、提取精华 ②筛选机制全自动实时更新母体数据
③全自动遗忘优化现存记忆。本件=③的确定性落地（①②的筛选口径即本件
的打分公式），给决策纸做「冷规则划线」。

核心哲学对齐：遗忘=revoke（划线保留，底片/账本俱在，可 restore 复活）
——纸只划线不撕页，遗忘是「停发」不是「删除」，永不丢失。

筛选口径（Least-Useful-First，确定性零 LLM 零随机）：
    score = hits * exp(-age / HALF_LIFE)      （越冷越先划线）
    冷 = 命中少且学得久；热 = 命中多或刚学（受保护）。

保护栏（防误伤）：
    P1 高命中保护：hits >= protect_hits 不遗忘
    P2 新鲜保护：age < protect_age_s 不遗忘
    P3 比例上限：单轮至多遗忘 int(活跃规则数 * max_ratio) 条
    P4 已 revoked 跳过（不重复划线，不占预算）

对齐既有口径：max_ratio 默认 0.2 与 society 四扰动①「夜间随机遗忘 20%」
同源；被遗忘的规则不夜间复活——靠未来真实对话重学（learn 覆盖即重学）。
"""
import json
import math
import os
import time

DEFAULT_PROTECT_HITS = 3      # P1：命中 >=3 视为活跃知识
DEFAULT_PROTECT_AGE_S = 24 * 3600   # P2：学后 24h 内不遗忘
DEFAULT_MAX_RATIO = 0.2       # P3：单轮至多 20%
HALF_LIFE_S = 30 * 86400      # 半衰期 30 天：age=30d 时 recency 权重=0.5


def optimize(paper, protect_hits=DEFAULT_PROTECT_HITS,
             protect_age_s=DEFAULT_PROTECT_AGE_S,
             max_ratio=DEFAULT_MAX_RATIO,
             now=None, report_dir=None):
    """扫决策纸，把冷规则划线（revoke）。返回报告 dict（可落 runs/）。

    report_dir 传路径时把报告 JSON 落盘（含被遗忘 key 清单，供审计/复活）。
    确定性：同纸同参数同 now → 同结果（测试可预注册断言）。
    """
    now = time.time() if now is None else now
    candidates = []           # (score, key) 冷度升序
    protected_hits = 0        # P1 保护数
    protected_fresh = 0       # P2 保护数
    already = 0               # P4 已撤销数
    active = 0                # 活跃规则数（未撤销）
    for key, r in paper.rules.items():
        if r.get("revoked"):
            already += 1
            continue
        active += 1
        age = now - r.get("learned_at", now)
        if r.get("hits", 0) >= protect_hits:
            protected_hits += 1
            continue
        if age < protect_age_s:
            protected_fresh += 1
            continue
        score = r.get("hits", 0) * math.exp(-age / HALF_LIFE_S)
        candidates.append((score, key))
    candidates.sort(key=lambda t: (t[0], t[1]))   # 最冷优先；同分按 key 字典序（稳定）
    budget = int(active * max_ratio)
    to_revoke = candidates[:budget]
    revoked = []
    for score, key in to_revoke:
        if paper.revoke(key, reason="forget_optimize", by="forget.py"):
            revoked.append({"key": key, "score": round(score, 6), "answer_kept": True})
    report = {
        "ts": now,
        "active": active,
        "already_revoked": already,
        "protected_hits": protected_hits,
        "protected_fresh": protected_fresh,
        "candidates": len(candidates),
        "budget": budget,
        "revoked": revoked,
        "revoked_n": len(revoked),
        "philosophy": "revoke-only (paper keeps every line; restore to revive)",
    }
    if report_dir:
        os.makedirs(report_dir, exist_ok=True)
        with open(os.path.join(report_dir, "forget_report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    return report
