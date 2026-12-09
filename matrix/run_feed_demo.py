# -*- coding: utf-8 -*-
"""喂食实验（feed demo）：外部语料 → live.learn_full → 纸+技能库即时生效。

用户令（2026-11-27）：「我感觉我们是不是可以喂他们数据了」。
本实验实证：喂食入口已就绪——语料经 learn_full 同跳上纸（规则表）+
入技能库（实体索引），原问法纸命中、变体问法技能命中，全程零 LLM。
沙箱目录 runs/feed_demo_*，不触碰任何主档。
"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ifes import IFES
from paper import Paper
from skill_lib import SkillLib
import live

RUN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs",
                   "feed_demo_" + time.strftime("%Y%m%d_%H%M%S"))
os.makedirs(RUN, exist_ok=True)

ifes = IFES(os.path.join(RUN, "ifes.jsonl"))
paper = Paper(os.path.join(RUN, "paper.json"))
skill = SkillLib(os.path.join(RUN, "skills.json"))

# ---- 喂食：3 条真实语料（人类对话语境，非题库内） ----
corpus = [
    ("什么是朱峰智能体？",
     "朱峰智能体无限：多会话AI工作台，画布上N个智能体窗口并行协作，支持工具循环、流水线编排与协作小组。"),
    ("什么是协作小组？",
     "协作小组：多个AI会话通过collab协议组成小组，用say/ack/inject/review/done报话纪律互审交付。"),
    ("什么是画布流水线？",
     "画布流水线：用mermaid流程图把真实AI对话节点编排成管线，上游完成后自动汇流到下游归总。"),
]
feed_log = []
for q, a in corpus:
    acct = live.learn_full(paper, skill, q, a, source="human_feed")
    ifes.append("feed", {"q": q, "acct": acct})
    feed_log.append((q, acct))

# ---- 探针：原问法应纸命中；变体问法应技能命中；全程零LLM ----
def ask(q):
    ans, hit = paper.lookup(q)
    if hit:
        return ans, "paper"
    ans, _ = skill.match(q)
    if ans:
        return ans, "skill"
    return None, "LLM(未命中)"

probes = [
    ("什么是朱峰智能体？",   "paper"),   # 原问法
    ("朱峰智能体是什么？",   "skill"),   # 变体：倒装
    ("朱峰智能体呢？",       "skill"),   # 变体：语气词
    ("画布流水线是什么？",   "skill"),   # 变体：倒装
    ("协作小组指什么？",     "skill"),   # 变体：指什么壳
]
rows, pass_n = [], 0
for q, want in probes:
    ans, via = ask(q)
    ok = (ans is not None) and via == want
    pass_n += ok
    rows.append((q, want, via, "PASS" if ok else "FAIL"))

# ---- 账目 ----
acct = {
    "fed": len(corpus),
    "paper_rules": paper.size(),
    "skill_entities": skill.size(),
    "ifes_events": ifes.size(),
    "ifes_types": ifes.stats(),
    "probes_pass": "%d/%d" % (pass_n, len(probes)),
    "llm_calls": sum(1 for _, v in ((q, ask(q)[1]) for q, _ in probes) if v.startswith("LLM")),
    "run": RUN,
}
print("=" * 56)
print("喂食实验（外部语料 -> live.learn_full 即时上纸）")
print("=" * 56)
for q, a in feed_log:
    print("  喂: %s  -> rule=%s entity=%s" % (q, a["rule"], a["entity"]))
print("-" * 56)
for q, want, via, verdict in rows:
    print("  探 %-14s 期望%-6s 实际%-6s %s" % (q, want, via, verdict))
print("-" * 56)
print("账目: 喂%d条 -> 纸规则%d 技能实体%d 底片事件%d %s"
      % (acct["fed"], acct["paper_rules"], acct["skill_entities"],
         acct["ifes_events"], acct["ifes_types"]))
print("探针: %s  LLM调用: %d (喂后全部纸/技能消化)" % (acct["probes_pass"], acct["llm_calls"]))
print("verdict:", "PASS" if pass_n == len(probes) and acct["llm_calls"] == 0 else "FAIL")
print("run 目录:", RUN)
with open(os.path.join(RUN, "report.json"), "w", encoding="utf-8") as f:
    json.dump(acct, f, ensure_ascii=False, indent=1)
