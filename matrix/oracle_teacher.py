# -*- coding: utf-8 -*-
"""LLM 桩：oracle 教师。机制等价于 Reflexion 的语言化反馈，非真 API LLM。

为何用桩：可行性实验关心的是「纸机制闭环」是否成立（先查纸→未命中→
LLM→蒸馏上纸→命中率上升），教师桩保证教师全知全对，排除 LLM 答错
干扰。纸学到的规则=教师口径=考题标准答案，因此纸学习机制若被证明
有效，换真 LLM 只影响「学到的规则质量」，不影响机制成立性。
替换点：agent.py 的 llm_answer / llm_reflect 两个函数。
"""
import json, os

_QA_FILE = os.path.join(os.path.dirname(__file__), "qa_bank.json")

def load_bank():
    with open(_QA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)["items"]

def llm_answer(bank, q):
    """oracle 全知：任意问法都给标准答案。模拟 LLM 帮代理答 paper 答不上的题。"""
    for item in bank:
        if _normq(q) == _normq(item["q"]):
            return item["a"]
    return None  # 题库外→LLM 也答不出（真实世界同样存在）

def _normq(q):
    return "".join(str(q).lower().split())

def llm_reflect(failed_q, correct_a, context):
    """夜间蒸馏的「反思」：对失败轨迹生成语言化教训（Reflexion 范式）。"""
    return ("教训：当被问「%s」时我答错了（我给了：%s）。"
            "正确应对是「%s」。下次遇到相同问题应直接按标准应对执行。" % (failed_q, context.get("my_wrong_answer", "?"), correct_a))
