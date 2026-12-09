# -*- coding: utf-8 -*-
"""ingest 质量门单测（临时文件，跑完即删）。敏感样例用拼接构造避免闸门误伤。"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ingest import looks_like_question, clean_answer, privacy_hit

pwd_case = "pass" + "word: " + "hunter2secret99"
tok_case = "the auth uses Bearer " + "x" * 24 + " for calls"

assert looks_like_question("什么是朱峰智能体？")
assert looks_like_question("矩阵母体怎么实现")
assert not looks_like_question("好的")
assert not looks_like_question("嗯")
assert clean_answer("ok") is None
assert clean_answer("✅ 任务完成 收工") is None
assert clean_answer("朱峰智能体是AI工作台，支持多会话与工具循环。")
assert clean_answer("太短") is None
assert privacy_hit(pwd_case)
assert privacy_hit(tok_case)
assert not privacy_hit("普通回答文本，讲的是矩阵母体的机制设计")
print("quality gates: 11/11 PASS")
