# -*- coding: utf-8 -*-
"""run_forget.py —— 纸遗忘优化器端到端演示（三永不·永不丢失：压缩精华+自动遗忘）。

场景：一页 30 条规则的纸——10 热（高频命中）、5 新（刚学）、15 冷（低频老旧）。
跑 optimize（确定性，now 注入），验证：
  E1 热规则零误伤（高命中全保护）
  E2 新规则零误伤（新鲜全保护）
  E3 只从冷规则集合里划线，且受 20% 预算约束
  E4 报告落盘 runs/forget_demo/，被遗忘 key 可逐条 restore 复活（数据不丢）
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from paper import Paper
from forget import optimize

RUN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs", "forget_demo")
NOW = time.time()


def main():
    os.makedirs(RUN_DIR, exist_ok=True)
    ppath = os.path.join(RUN_DIR, "paper.json")
    if os.path.exists(ppath):
        os.remove(ppath)               # 演示可重跑
    p = Paper(ppath)

    hot, fresh, cold = [], [], []
    for i in range(10):                # 10 热：命中 5~14，学于 60~90 天前
        q = "热知识%02d" % i
        p.learn(q, "热答%02d" % i, source="demo")
        r = p.rules[p._key(q)]
        r["hits"] = 5 + i
        r["learned_at"] = NOW - (60 + i) * 86400
        hot.append(p._key(q))
    for i in range(5):                 # 5 新：刚学几分钟
        q = "新知识%02d" % i
        p.learn(q, "新答%02d" % i, source="demo")
        p.rules[p._key(q)]["learned_at"] = NOW - 300
        fresh.append(p._key(q))
    for i in range(15):                # 15 冷：命中 0~1，学于 90~180 天前
        q = "冷知识%02d" % i
        p.learn(q, "冷答%02d" % i, source="demo")
        r = p.rules[p._key(q)]
        r["hits"] = i % 2
        r["learned_at"] = NOW - (90 + i * 6) * 86400
        cold.append(p._key(q))

    assert p.size() == 30, "建纸应有 30 条，实得 %d" % p.size()
    rep = optimize(p, now=NOW, report_dir=RUN_DIR)

    rk = {x["key"] for x in rep["revoked"]}
    checks = [
        ("E1 热规则零误伤", not (rk & set(hot))),
        ("E2 新规则零误伤", not (rk & set(fresh))),
        ("E3a 只从冷集合划线", rk <= set(cold)),
        ("E3b 预算约束(<=20%)", rep["revoked_n"] <= int(30 * 0.2)),
        ("E4a 报告落盘", os.path.exists(os.path.join(RUN_DIR, "forget_report.json"))),
    ]

    # E4b 逐条复活，数据不丢（永不丢失实证）
    revived = 0
    for x in rep["revoked"]:
        if p.restore(x["key"]):
            r = p.rules[x["key"]]
            if r.get("answer") and "hits" in r:
                revived += 1
    checks.append(("E4b 全部可复活且数据完整", revived == rep["revoked_n"]))

    print("纸规模: %d 条（热10/新5/冷15）" % p.size())
    print("保护: 高命中 %d + 新鲜 %d" % (rep["protected_hits"], rep["protected_fresh"]))
    print("候选: %d 条 | 预算: %d 条 | 实忘: %d 条" % (rep["candidates"], rep["budget"], rep["revoked_n"]))
    print("冷名单前3:", [x["key"] for x in rep["revoked"][:3]])
    for name, ok in checks:
        print(("PASS " if ok else "FAIL ") + name)
    ok_all = all(ok for _, ok in checks)
    print("VERDICT=" + ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
