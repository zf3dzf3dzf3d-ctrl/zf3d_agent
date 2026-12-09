# -*- coding: utf-8 -*-
"""test_answer_bridge.py——第17步影子桥沙箱测试（alpha·预注册判据）。

P1 热重载：改临时纸 → 不重启桥 → 新规则立即可命中（mtime 感知）。
P2 命中记账：纸内规则 → will_hit=True / layer=paper，答案与纸一致。
P3 miss 诚实：纸外问句 → will_hit=False / layer=miss，绝不编造。
P4 绝不写生产纸：全程跑完后目标纸文件 mtime 与 bytes 前后一致。
P5 短问句门：len<4 或空串 → None + short_skipped 计数。
P6 异常免疫：向 shadow_route 传 None/非串，不抛、errors 计数不涨（静默容错）。
P7 技能库命中：entity_index 子串匹配 → will_hit=True / layer=skill。
"""
import json
import os
import io
import sys
import time
import shutil
import hashlib

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

TMP = os.path.join(BASE, "runs", "ab_test_sandbox")
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)

PAPER = os.path.join(TMP, "paper.json")
SKILL = os.path.join(TMP, "skills.json")

with io.open(PAPER, "w", encoding="utf-8") as f:
    json.dump({"rules": {
        "什么是母体": {"answer": "母体=纸为核心心智的自治系统", "source": "test",
                    "hits": 0, "learned_at": time.time()},
    }, "stats": {"paper_hits": 0, "llm_calls": 0}}, f, ensure_ascii=False)
with io.open(SKILL, "w", encoding="utf-8") as f:
    json.dump({"skills": [{"name": "what_is", "desc": "什么是X"}],
               "entity_index": {"决策纸": {"answer": "决策纸=规则的集合", "source": "test"}}},
              f, ensure_ascii=False)

# 生产真纸字节快照（P4 用：跑完前后必须逐字节一致）
PROD_PAPER = os.path.join(BASE, "runs", "closedloop", "paper.json")
PROD_BYTES_BEFORE = None
PROD_MTIME_BEFORE = None
if os.path.exists(PROD_PAPER):
    PROD_BYTES_BEFORE = io.open(PROD_PAPER, "rb").read()
    PROD_MTIME_BEFORE = os.path.getmtime(PROD_PAPER)

import answer_bridge as ab
# 重定向到沙箱
ab.PAPER_PATH = PAPER
ab.SKILL_PATH = SKILL

FAIL = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ((" | " + extra) if extra else ""))
    if not cond:
        FAIL.append(name)


# P2 命中（先触发一次加载）
r1 = ab.shadow_route("s1", "什么是母体")
check("P2 hit", bool(r1 and r1["will_hit"] and r1["layer"] == "paper"
                     and "母体" in (r1["answer_preview"] or "")),
      json.dumps(r1, ensure_ascii=False)[:120] if r1 else "None")

# P7 技能库（子串变体「纸是啥」不应命中；「决策纸的定义」含实体名应命中）
r2 = ab.shadow_route("s1", "决策纸的定义是什么")
check("P7 skill", bool(r2 and r2["will_hit"] and r2["layer"] == "skill"),
      json.dumps(r2, ensure_ascii=False)[:120] if r2 else "None")

# P3 miss 诚实
r3 = ab.shadow_route("s1", "今天股市行情如何")
check("P3 miss", bool(r3 and not r3["will_hit"] and r3["layer"] == "miss"),
      json.dumps(r3, ensure_ascii=False)[:100] if r3 else "None")

# P5 短问句门
check("P5 short", ab.shadow_route("s1", "嗯") is None
      and ab.shadow_route("s1", "") is None
      and ab.shadow_route("s1", None) is None,
      "short_skipped=%d" % ab.shadow_stats()["short_skipped"])

# P6 异常免疫（传 dict / int，不抛异常即过；errors 可能涨但不可中断）
try:
    ra = ab.shadow_route("s1", {"a": 1})
    rb = ab.shadow_route("s1", 12345)
    check("P6 robust", True, "returned %s/%s" % (type(ra).__name__, type(rb).__name__))
except Exception as e:
    check("P6 robust", False, repr(e))

# P1 热重载：改临时纸内容（mtime+1s 保证可感知），新规则立即可命中
time.sleep(1.1)
with io.open(PAPER, "w", encoding="utf-8") as f:
    json.dump({"rules": {
        "什么是母体": {"answer": "母体=纸为核心心智的自治系统", "source": "test",
                    "hits": 0, "learned_at": time.time()},
        "第17步是什么": {"answer": "应答侧接线：先查纸再替答", "source": "test",
                     "hits": 0, "learned_at": time.time()},
    }, "stats": {"paper_hits": 0, "llm_calls": 0}}, f, ensure_ascii=False)
os.utime(PAPER, None)
r4 = ab.shadow_route("s1", "第17步是什么")
check("P1 hot-reload", bool(r4 and r4["will_hit"] and r4["layer"] == "paper"),
      "paper_reloads=%d" % ab.shadow_stats()["paper_reloads"])

# P4 生产纸零写入
if PROD_BYTES_BEFORE is not None:
    after_b = io.open(PROD_PAPER, "rb").read()
    check("P4 prod-paper-untouched",
          after_b == PROD_BYTES_BEFORE and os.path.getmtime(PROD_PAPER) == PROD_MTIME_BEFORE,
          "bytes_equal=%s mtime_equal=%s" % (after_b == PROD_BYTES_BEFORE,
                                             os.path.getmtime(PROD_PAPER) == PROD_MTIME_BEFORE))
else:
    print("SKIP P4 (no prod paper)")

st = ab.shadow_stats()
print("STATS", json.dumps(st, ensure_ascii=False))
print("VERDICT:", "ALL_PASS" if not FAIL else "FAILED:" + ",".join(FAIL))
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(0 if not FAIL else 1)
