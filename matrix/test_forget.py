# -*- coding: utf-8 -*-
"""test_forget.py —— 纸遗忘优化器预注册断言（跑前钉死，防事后挑数）。

T1 高命中保护   P1：hits>=3 的规则零误伤
T2 新鲜保护     P2：24h 内新学的规则零误伤
T3 冷规则划线   最冷者入选；且 revoke 账本留痕（纸只划线不撕页）
T4 比例上限     P3：30 活跃规则 budget=6，revoked_n<=6
T5 已撤销跳过   P4：先手动 revoke 的不再被碰（already 计数正确）
T6 复活数据完整 restore 后 answer/hits/learned_at 俱在——遗忘≠删除（永不丢失）
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from paper import Paper
from forget import optimize

NOW = 1_800_000_000.0   # 固定 now：确定性口径


def _mk(tmp, n, hits=0, age_s=90 * 86400):
    """建临时纸：n 条规则，统一 hits 与年龄（默认又冷又少=候选）。"""
    p = Paper(os.path.join(tmp, "paper.json"))
    for i in range(n):
        q = "冷规则%03d" % i
        p.learn(q, "答%d" % i, source="test")
        r = p.rules[p._key(q)]
        r["hits"] = hits
        r["learned_at"] = NOW - age_s
    return p


def test_forget():
    import tempfile
    results = []

    # ---- T1 高命中保护 ----
    with tempfile.TemporaryDirectory() as tmp:
        p = _mk(tmp, 10, hits=5)          # 全部高命中
        rep = optimize(p, now=NOW)
        assert rep["protected_hits"] == 10, "T1a 保护计数=%d" % rep["protected_hits"]
        assert rep["revoked_n"] == 0, "T1b 高命中不应被遗忘"
        results.append("T1 高命中保护 PASS")

    # ---- T2 新鲜保护 ----
    with tempfile.TemporaryDirectory() as tmp:
        p = _mk(tmp, 10, hits=0, age_s=60)   # 全部刚学 60s
        rep = optimize(p, now=NOW)
        assert rep["protected_fresh"] == 10, "T2a 新鲜计数=%d" % rep["protected_fresh"]
        assert rep["revoked_n"] == 0, "T2b 新规则不应被遗忘"
        results.append("T2 新鲜保护 PASS")

    # ---- T3 冷规则划线 + 账本留痕 ----
    with tempfile.TemporaryDirectory() as tmp:
        p = _mk(tmp, 10, hits=1, age_s=90 * 86400)   # 10 条全冷 → budget=int(10*0.2)=2
        ledger = os.path.join(tmp, "ledger.jsonl")
        p.ledger_path = ledger
        p._ledger_f = open(ledger, "a", encoding="utf-8")
        try:
            rep = optimize(p, now=NOW)
        finally:
            p._close_ledger()            # 先关句柄：防 Windows 临时目录清理 WinError 32
        assert rep["budget"] == 2, "T3-0 budget=%d 期望 2" % rep["budget"]
        assert rep["revoked_n"] == 2, "T3a 冷规则应入选 2 条，实得 %d" % rep["revoked_n"]
        assert all("answer_kept" in x for x in rep["revoked"]), "T3b 报告应声明保留"
        # 账本应有 paper_revoke 事件
        with open(ledger, "r", encoding="utf-8") as f:
            body = f.read()
        assert "paper_revoke" in body, "T3c 账本无 revoke 留痕"
        assert "forget_optimize" in body, "T3d 账本无原因标注"
        results.append("T3 冷规则划线+账本留痕 PASS")

    # ---- T4 比例上限 ----
    with tempfile.TemporaryDirectory() as tmp:
        p = _mk(tmp, 30)                  # 30 条全冷
        rep = optimize(p, now=NOW)        # budget = int(30*0.2) = 6
        assert rep["budget"] == 6, "T4a budget=%d 期望 6" % rep["budget"]
        assert rep["revoked_n"] == 6, "T4b 实忘=%d 期望 6" % rep["revoked_n"]
        # 最冷优先：hits 全为 0 时 score 全 0，按 key 字典序取前 6（冷规则000~005）
        keys = {x["key"] for x in rep["revoked"]}
        expect = {p._key("冷规则%03d" % i) for i in range(6)}
        assert keys == expect, "T4c 稳定排序偏离"
        results.append("T4 比例上限 PASS")

    # ---- T5 已撤销跳过 ----
    with tempfile.TemporaryDirectory() as tmp:
        p = _mk(tmp, 10)
        assert p.revoke(p._key("冷规则000"), reason="manual", by="test"), "T5a 前置撤销失败"
        rep = optimize(p, now=NOW)
        assert rep["already_revoked"] == 1, "T5b already=%d" % rep["already_revoked"]
        keys = {x["key"] for x in rep["revoked"]}
        assert p._key("冷规则000") not in keys, "T5c 已撤销者被重复处理"
        results.append("T5 已撤销跳过 PASS")

    # ---- T6 复活数据完整（遗忘≠删除）----
    with tempfile.TemporaryDirectory() as tmp:
        p = _mk(tmp, 5)
        rep = optimize(p, now=NOW)
        assert rep["revoked_n"] >= 1, "T6a 无遗忘发生"
        k = rep["revoked"][0]["key"]
        # 划线后停发
        ans, hit = p.lookup(k.replace(" ", "") if False else k)
        assert hit is False, "T6b 划线后仍应答=停发失效"
        # 复活后完整
        assert p.restore(k), "T6c 复活失败"
        r = p.rules[k]
        assert r.get("answer") and "learned_at" in r and "hits" in r, "T6d 数据残缺"
        ans2, hit2 = p.lookup(k)
        assert hit2 and ans2 == r["answer"], "T6e 复活后应答异常"
        results.append("T6 复活数据完整 PASS")

    return results


if __name__ == "__main__":
    out = test_forget()
    print("\n".join(out))
    print("VERDICT=PASS (%d/%d)" % (len(out), 6))
