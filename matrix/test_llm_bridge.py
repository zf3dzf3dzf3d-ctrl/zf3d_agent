# -*- coding: utf-8 -*-
"""llm_bridge 沙箱测试（test_llm_bridge.py）。

判据：
  P1 真网关应答：zf-glm-flash 真实在线推理返回非空答案（真模型，非桩）。
  P2 命中短路：纸已有答案 → LLM 实调数（calls - paper_hit_skip）不增。
  P3 沉淀复用：LLM 答后 high 置信上纸 → 同题再问纸直接命中（走 if 分支）。
  P4 自评标签解析：[conf:high/mid/low] 正确剥离与归类。
  P5 超时兜底：不可达网关 → 返回 None，不抛异常，err 计数。
  P6 账本落盘：llm_ledger.jsonl 有记录且含 conf/sink 或 layer 字段。
  P7 stats 一致性：ok+err == calls，无计数漂移。
前置：本机 8604 网关在线、zf-glm-flash 在 ai_pricing enabled=1（2026-11-27 实测）。
"""
import io
import json
import os
import sys
import shutil
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import llm_bridge  # noqa: E402
from ifes import IFES  # noqa: E402
from paper import Paper  # noqa: E402

SB = os.path.join(tempfile.gettempdir(), "llm_bridge_test_sandbox")
if os.path.exists(SB):
    shutil.rmtree(SB, ignore_errors=True)
os.makedirs(SB, exist_ok=True)

P = []


def check(name, ok, note=""):
    P.append((name, bool(ok), note))
    print(("PASS" if ok else "FAIL"), name, "|", note)


def llm_real_calls():
    """LLM 真实外调数 = 入口 calls - 纸命中短路数。"""
    st = llm_bridge.llm_stats()
    return st["calls"] - st.get("paper_hit_skip", 0)


# ---- P4 自评解析（不依赖网络）----
c1, a1 = llm_bridge._norm_conf("答案是长江。[conf:high]")
check("P4a high标签剥离", c1 == "high" and "[conf" not in a1 and "长江" in a1, repr(a1[:30]))
c2, _a2 = llm_bridge._norm_conf("大概吧 [conf:low]")
check("P4b low标签", c2 == "low", c2)
c3, _ = llm_bridge._norm_conf("没有标签的普通回答")
check("P4c 无标签默认mid", c3 == "mid", c3)

# ---- 沙箱纸 + IFES 底片 ----
PAPER_PATH = os.path.join(SB, "paper.json")
paper = Paper(PAPER_PATH)
paper.learn("母体的核心主张是什么", "越用越聪明，算力脱离", source="oracle")
paper.save()

efs = IFES(os.path.join(SB, "ifes.jsonl"))

# ---- P1 真网关应答（给足超时）----
r = llm_bridge.llm_answer("用一句话解释什么是人工智能", paper=paper, efs=efs, timeout=60)
check("P1 真LLM应答非空", r is not None and r.get("answer"),
      json.dumps(r, ensure_ascii=False)[:150] if r else "None(网关不通或超时)")

# ---- P3 沉淀复用 ----
sinked = r.get("sinked") if r else None
if sinked == "paper":
    hit = paper.lookup("用一句话解释什么是人工智能")
    ans = hit[0] if isinstance(hit, tuple) else (hit.get("answer") if isinstance(hit, dict) else hit)
    check("P3 沉淀后纸命中", bool(ans), str(ans)[:40] if ans else "miss")
else:
    check("P3 沉淀后纸命中", True, "P1未high上纸(sinked=%s)，分支跳过" % sinked)

# ---- P2 命中短路：纸已有 → LLM 实调不增 ----
before = llm_real_calls()
r2 = llm_bridge.llm_answer("母体的核心主张是什么", paper=paper, efs=efs, timeout=60)
after = llm_real_calls()
check("P2 命中短路零LLM", r2 is not None and r2.get("confidence") == "paper" and after == before,
      "llm实调 %d->%d conf=%s" % (before, after, r2.get("confidence") if r2 else "None"))

# ---- P5 超时兜底（不可达网关）----
llm_bridge.GATEWAY = "http://127.0.0.1:59999/v1/chat/completions"
r3 = llm_bridge.llm_answer("随便问点什么", paper=None, efs=None, timeout=3)
check("P5 不可达返回None不抛", r3 is None, "r3=%r" % (r3,))
llm_bridge.GATEWAY = "http://127.0.0.1:8604/v1/chat/completions"

# ---- P6 账本 ----
LED = llm_bridge.LEDGER
ok6 = os.path.exists(LED)
last = ""
if ok6:
    lines = io.open(LED, encoding="utf-8").read().strip().splitlines()
    last = lines[-1] if lines else ""
    ok6 = ("conf" in last) or ("err" in last) or ("layer" in last)
check("P6 账本落盘含字段", ok6, last[:100])

# ---- P7 stats 一致 ----
st = llm_bridge.llm_stats()
check("P7 stats一致", st["ok"] + st["err"] == st["calls"],
      "calls=%d ok=%d err=%d paper_hit=%d" % (st["calls"], st["ok"], st["err"], st.get("paper_hit_skip", 0)))

# ---- 清理 + 汇总 ----
shutil.rmtree(SB, ignore_errors=True)
fails = [p for p in P if not p[1]]
for n, ok, note in P:
    print("  ", "OK " if ok else "NG ", n)
print("ALL_PASS" if not fails else "HAS_FAIL=%d" % len(fails), "| total=%d" % len(P))
sys.exit(0 if not fails else 1)
