# -*- coding: utf-8 -*-
"""实时蒸馏器（live distill）：知识在对话的每一刻即时长上纸。

用户令（2026-11-27）：能力应实时产生，不是定时器——它保存在每时每刻
与机器的对话之中。本模块把原「夜间批量蒸馏」前移到「应答产生的瞬间」：
LLM/同伴答案落底片的同一跳，规则表+技能库即时更新，下一轮问法立即受益。
夜间工序（night_shift/night）退化为幂等兜底巡检：实时已上纸的内容
重复 learn 只会幂等覆盖，夜间账目 added=0 即「实时化生效」的审计证据。
"""
import time


def learn_paper(paper, q, a, source="llm_live"):
    """规则表即时上纸。返回 "added"|"updated"|None（a 为空则不上纸）。"""
    if a is None:
        return None
    return paper.learn(q, a, source=source)


def learn_skill(skill, q, a, source="llm_live"):
    """技能库实体即时入索引（并落盘）。返回 True=新增实体。"""
    if a is None:
        return False
    ok = skill.add_entity(q, a, source=source)
    if ok:
        skill.save()
    return ok


def learn_full(paper, skill, q, a, source="llm_live", law=None):
    """一次应答的完整实时蒸馏：规则+技能同跳生效。返回账目 dict。

    law 传入 RuleLaw 实例时走规法仲裁：挂起(pending)的冲突答案
    不上纸、也不进技能库（防低信任内容从技能后门污染变体问法）。
    """
    if a is None:
        return {"rule": None, "entity": False, "ts": time.time()}
    if law is not None:
        r = law.adjudicate(paper, q, a, source).get("verdict")
        on_paper = r in ("fresh", "accepted", "supersede")
    else:
        r = learn_paper(paper, q, a, source)
        on_paper = r is not None
    s = learn_skill(skill, q, a, source) if on_paper else False
    return {"rule": r, "entity": s, "ts": time.time()}
