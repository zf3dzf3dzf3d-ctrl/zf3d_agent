# -*- coding: utf-8 -*-
"""规法层四法度测试：信任分级/谱系留痕/冲突挂起+人工改判/撤销不停删。"""
import os
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

import live
from paper import Paper
from rule_law import RuleLaw

run_dir = os.path.join(BASE, "runs",
                       "law_" + time.strftime("%Y%m%d_%H%M%S"))
os.makedirs(run_dir, exist_ok=True)
paper = Paper(os.path.join(run_dir, "paper.json"))
skill = __import__("skill_lib").SkillLib   # 【F821 修复 2026-12-02】去掉死条件里的未定义名 SkillLib（if False 恒假，静态分析如实报 F821）
skill = skill(os.path.join(run_dir, "skill.json"))
law = RuleLaw(os.path.join(run_dir, "law.json"))

checks = []


def ck(name, ok):
    checks.append((name, bool(ok)))


# 法1a：新规则直接上纸
v1 = live.learn_full(paper, skill, "什么是纸", "纸是心智内核", "llm_live", law)
ck("① fresh 新规上纸", v1["rule"] == "fresh" and v1["entity"] is True)

# 法1b：低信任冲突 → pending，纸与技能库都不被污染
v2 = live.learn_full(paper, skill, "什么是纸", "胡说八道", "factory", law)
key = paper._key("什么是纸")
ck("① 低信任冲突→pending", v2["rule"] == "pending")
ck("③ 纸不被污染", paper.rules[key]["answer"] == "纸是心智内核")
ck("③ 技能库不被污染", len(law.pending) == 1 and skill.size() == 1)

# 法1c：高信任覆盖 → supersede + 谱系留痕
v3 = live.learn_full(paper, skill, "什么是纸",
                     "纸：人类可读的经验载体", "prior", law)
ck("① 高信任覆盖→supersede", v3["rule"] == "supersede")
ck("② 谱系留痕(旧值在档)", paper.rules[key].get("lineage")
   and paper.rules[key]["lineage"][-1]["answer"] == "纸是心智内核")

# 法3：人工改判挂起冲突（人工有权接受低信任内容=最终裁量权）
rec = law.review_pending(paper, 0, accept=True, reviewer="human_test")
ck("③ 挂起人工改判", rec and rec["verdict"] == "review_accepted")
ck("③ 改判生效上纸", paper.rules[key]["answer"] == "胡说八道")
ck("② 改判谱系接续", paper.rules[key]["lineage"][-1]["by"] == "review:human_test")
ck("① 人工签字高信任", __import__("rule_law").trust_of("review:human_test") == 9)

# 法4：撤销不停删——划线保留、立即停发、可复活
law.revoke(paper, "什么是纸", reason="测试撤销", by="human_test")
ck("④ 撤销标记在档", "revoked" in paper.rules[key])
ans, hit = paper.lookup("什么是纸")
ck("④ 撤销立即停发", hit is False)
ck("④ 历史不撕页", paper.rules[key]["answer"] == "胡说八道")
law.restore(paper, "什么是纸")
ans2, hit2 = paper.lookup("什么是纸")
ck("④ 复活后再服务", hit2 is True and ans2 == "胡说八道")

# 幂等：同答案重复实时蒸馏 → accepted，不产生新挂起
v4 = live.learn_full(paper, skill, "什么是纸", "胡说八道", "llm_live", law)
ck("幂等同答确认", v4["rule"] == "accepted" and len(law.pending) == 0)

# 裁决总账完整性：fresh+pending+supersede+review+revoke 全留痕
verdicts = {j["verdict"] for j in law.judgments}
ck("② 裁决总账全留痕",
   {"fresh", "pending", "supersede", "review_accepted",
    "revoked", "accepted"} <= verdicts)

passed = all(ok for _, ok in checks)
print("=" * 58)
print("规法层（Rule Law）四法度测试")
print("=" * 58)
for name, ok in checks:
    print("%s %s" % ("✅" if ok else "❌", name))
print("-" * 58)
print("判定:", "PASS" if passed else "FAIL",
      "| 裁决账目:", len(law.judgments), "条")
sys.exit(0 if passed else 1)
