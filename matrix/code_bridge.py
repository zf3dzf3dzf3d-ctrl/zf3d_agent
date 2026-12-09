# -*- coding: utf-8 -*-
"""编程域命中通道（if-else 双层智能·编程版，v2）。

if 纸命中 → 直接返回代码+测试（0 LLM、微秒级、算力脱离）
else → 返 layer="miss"，调用方升级真 LLM；修好的代码经执行验证门禁
（learn_verified）上纸——LLM 教一次，编程纸记一生。

v2：lookup 返回 (rule, is_variant)，本通道负责把 rule 摘成 code+tests。

红线（与 answer_bridge 同源）：
- 永不抛异常（输入任何脏东西都安全返回 miss）；
- 不替答：只给代码与测试，执行与验证归调用方；
- 只读纸：本通道不写任何状态。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def fix_or_none(code_paper, err_text, context=None, kw_index=None):
    """编程域 if-else 分流。

    返回 {"fix": code|None, "tests": [...] | None, "layer": "code_paper"|"miss",
          "variant": bool}。fix 为可执行代码文本（调用方自行 exec/验证）。
    """
    try:
        rule, is_var = code_paper.lookup(err_text, kw_index)
    except Exception:
        rule, is_var = None, False
    if rule is None:
        return {"fix": None, "tests": None, "layer": "miss", "variant": False}
    return {"fix": rule.get("code"), "tests": rule.get("tests"),
            "layer": "code_paper", "variant": bool(is_var)}
