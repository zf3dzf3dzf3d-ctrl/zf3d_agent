# -*- coding: utf-8 -*-
"""编程域教师桩：oracle 口径的「LLM 写代码」模拟 + 幻觉注入器。

与 oracle_teacher.py 同哲学：可行性实验关心机制闭环（查纸→未命中→
LLM 写码→执行验证→上纸），教师桩保证标准实现全对，排除干扰。
替换点：llm_code()。真 LLM 接入时，幻觉代码过不了 verify_code 门禁，
纸纯净度由污染注入实验（hallucinate）实证。

hallucinate() 是「真 LLM 幻觉」的机械模拟：返回篡改过的错误代码
（确定性破坏：改运算/漏 return），配合 run_code_paper 的注入实验，
证明蒸馏门禁能把幻觉 100% 拦在纸外。
"""
import json
import os
import random

_BANK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "code_bank.json")


def load_bank():
    with open(_BANK, "r", encoding="utf-8") as f:
        return json.load(f)["items"]


def build_kw_index(bank):
    """关键词实体索引（技能层检索用）：kw -> 标准签名。"""
    idx = {}
    for it in bank:
        sig = "".join(str(it["task"]).lower().split())
        for kw in it["keywords"]:
            idx[kw.strip()] = sig
    return idx


def llm_code(bank, desc):
    """oracle 教师：任意问法（标准描述或变体）都给标准实现+测试+规范任务名。

    返回 (code, tests, canonical_task)；题库外返回 (None, None, None)。
    canonical_task=规范任务名——变体剥壳归一的关键：学习时按规范签名入纸，
    与 lookup 的关键词→规范签名索引同口径（防变体重复规则，SkillLib 哲学）。
    """
    from code_paper import CodePaper
    key = CodePaper.sig_of(desc)
    for it in bank:
        if "".join(str(it["task"]).lower().split()) == key:
            return it["code"], it["tests"], it["task"]
    for it in bank:  # 变体：教师全知，靠关键词认出变体并给出规范名
        for kw in it["keywords"]:
            if kw.strip() and kw.strip() in str(desc):
                return it["code"], it["tests"], it["task"]
    return None, None, None


def hallucinate(bank, rng):
    """幻觉注入器：从题库随机取一题，返回 (desc, 错误代码, tests)。

    确定性破坏两种：A=末段 return 改 return None（漏具体返回——真 LLM
    常见幻觉形态）；B=删掉 return 行（漏返回）。
    tests 保持题库原样——教师知道测试，但幻觉代码必然跑不过。
    [v2 修正记录：v1 mode A 用 return 0，被 seed43 实证穿透门禁 1 例
    ——Python 语义 0==False 为 True，题库「质数」首个 return False
    被替换后仍碰巧全过弱测试。此为注入器破坏不彻底的 bug（违背自身
    「确定性破坏」设计意图），修为 return None（与全部 expect 不等价）。
    穿透事件本身作为「测试即真理的边界」如实写入 README 诚实边界。]
    """
    it = rng.choice(bank)
    lines = it["code"].split("\n")
    mode = rng.choice(["A", "B"])
    out = []
    for ln in lines:
        s = ln.strip()
        if mode == "A" and s.startswith("return "):
            indent = ln[:len(ln) - len(ln.lstrip())]
            out.append(indent + "return None  # hallucinated")
            mode = "done"
            continue
        if mode == "B" and s.startswith("return "):
            continue  # 删行
        out.append(ln)
    return it["task"], "\n".join(out), it["tests"]
