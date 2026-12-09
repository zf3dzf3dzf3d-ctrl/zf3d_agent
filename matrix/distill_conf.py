# -*- coding: utf-8 -*-
"""置信度蒸馏工厂（旧 distill.py 契约的收养继任，20261129 charlie）。

历史：本函数原住在 distill.py；2026-11-28 commit 724b4c4 把 distill.py
整体重写为「精华册投影器」distill(paper_path, skill_path, ...)（只读路径），
但未迁移下游旧契约调用方，导致 factory/society/run_mvp/test_distill_conf
全链 TypeError（第二参 paper 对象被当路径 open）——与 code_paper v2 升级
同一模式的事故。本模块=从 git 741f0a2 原样回捞旧实现，独立成家：
  distill_conf.distill(efs_or_ifes, paper, since_seq=0) → {added,updated,skipped}
与精华册投影器（distill.distill，只读路径产画像）各司其职互不干扰。

设计文档蒸馏时序：轨迹→反思→洞察→纸更新（离线、廉价）。
MVP 用 oracle 教师口径（答过=正确，直接固化）；真 LLM 版在此处
先调 llm_reflect 做对错甄别，再上纸——接口已在 oracle_teacher.py 预留。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def distill(efs, paper, since_seq=0):
    """扫 EFS 底片，把 llm_answer 事件固化为纸规则。

    机制说明：MVP 中 oracle 必对，蒸馏器只做「经验固化」；真实版应
    只蒸馏答对(LLM 自评 correct)的应答。返回 {"added":x,"updated":y}。

    置信门槛（2026-11-27 审票 cf76b4f 与 llm_bridge 对齐）：
    llm_answer 事件带 conf 字段时，只固化 conf=high（与 llm_bridge
    在线沉淀门槛同口径）；low/mid 留在底片不上纸，防止低置信答案经
    蒸馏后门偷运上纸。无 conf 的历史 oracle 轨迹保持原行为，向后兼容。
    """
    added = 0
    updated = 0
    skipped = 0
    for ev in efs.replay():
        if ev["type"] != "llm_answer" or ev["seq"] <= since_seq:
            continue
        d = ev["data"]
        if d.get("a") is None:
            continue
        conf = d.get("conf")
        if conf is not None and conf != "high":
            skipped += 1
            continue
        res = paper.learn(d["q"], d["a"], source="llm")
        if res == "added":
            added += 1
        else:
            updated += 1
    return {"added": added, "updated": updated, "skipped": skipped}
