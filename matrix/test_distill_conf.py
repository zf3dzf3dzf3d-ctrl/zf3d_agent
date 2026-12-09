# -*- coding: utf-8 -*-
"""审票测试：distill 置信门槛（bravo 审 alpha cf76b4f 时发现的口径冲突修复）。

判据：
  D1 历史兼容：无 conf 的 oracle 轨迹照常上纸（added 正常计数）。
  D2 门槛生效：conf=high 上纸；conf=low / conf=mid 被 skip 不上纸。
  D3 计数自洽：added + skipped == 底片内有效 llm_answer 轨迹数。
  D4 返回值兼容：仍含 added/updated 键（factory/run_mvp/society 调用方不炸）。
"""
import os
import sys
import shutil
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ifes import IFES
from paper import Paper
from distill_conf import distill

SB = os.path.join(tempfile.gettempdir(), "distill_conf_test_sandbox")
if os.path.exists(SB):
    shutil.rmtree(SB, ignore_errors=True)
os.makedirs(SB, exist_ok=True)

P = []


def check(name, ok, note=""):
    P.append((name, bool(ok), note))
    print(("PASS" if ok else "FAIL"), name, "|", note)


# ---- D1 历史 oracle 轨迹（无 conf）照常上纸 ----
efs1 = IFES(os.path.join(SB, "ifs1.jsonl"))
p1 = Paper(os.path.join(SB, "paper1.json"))
efs1.append("llm_answer", {"q": "什么是母体", "a": "记性超群的团队。"})  # 无 conf
r1 = distill(efs1, p1)
check("D1 历史无conf照常上纸", r1["added"] == 1 and p1.size() == 1,
      "added=%s size=%s" % (r1["added"], p1.size()))

# ---- D2 门槛：high 上纸，low/mid skip ----
efs2 = IFES(os.path.join(SB, "ifs2.jsonl"))
p2 = Paper(os.path.join(SB, "paper2.json"))
efs2.append("llm_answer", {"q": "q1", "a": "答1", "conf": "high"})
efs2.append("llm_answer", {"q": "q2", "a": "答2", "conf": "low"})
efs2.append("llm_answer", {"q": "q3", "a": "答3", "conf": "mid"})
efs2.append("llm_answer", {"q": "q4", "a": None, "conf": "high"})  # a 为 None 应跳过
r2 = distill(efs2, p2)
h1 = p2.lookup("q1")[1]   # lookup 返回 (answer, hit)，取第二位布尔作判据
h2 = p2.lookup("q2")[1]
h3 = p2.lookup("q3")[1]
check("D2 high上纸low/mid被skip",
      r2["added"] == 1 and r2["skipped"] == 2 and p2.size() == 1
      and h1 and not h2 and not h3,
      "added=%s skipped=%s size=%s h1=%s h2=%s h3=%s" % (r2["added"], r2["skipped"], p2.size(), h1, h2, h3))

# ---- D3 计数自洽：added(1) + skipped(2) == 有效轨迹数(3，None-a 已剔除) ----
check("D3 计数自洽", r2["added"] + r2["skipped"] == 3,
      "added+skipped=%d" % (r2["added"] + r2["skipped"]))

# ---- D4 返回值兼容 ----
check("D4 added/updated键在", "added" in r2 and "updated" in r2, str(sorted(r2.keys())))

shutil.rmtree(SB, ignore_errors=True)
fails = [x for x in P if not x[1]]
print("ALL_PASS" if not fails else "HAS_FAIL=%d" % len(fails), "| total=%d" % len(P))
sys.exit(0 if not fails else 1)
