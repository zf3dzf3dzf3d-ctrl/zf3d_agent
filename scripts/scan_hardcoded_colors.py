# -*- coding: utf-8 -*-
"""统计 logpanel.css / growth-panel.css 中全部硬编码色值频次，为映射表定标"""
import re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

FILES = [
    r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0\public\css\logpanel.css',
    r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0\public\css\growth-panel.css',
]
COLOR = re.compile(r'(#[0-9a-fA-F]{3,8}\b|rgba?\([^)]+\)|hsla?\([^)]+\))')

for fp in FILES:
    with open(fp, 'r', encoding='utf-8', errors='replace') as f:
        src = f.read()
    lines = src.count('\n') + 1
    freq = {}
    for m in COLOR.finditer(src):
        c = m.group(1).lower().replace(' ', '')
        freq[c] = freq.get(c, 0) + 1
    # var() 已引用的变量也统计（看已染比例）
    vars_used = set(re.findall(r'var\(\s*(--[\w-]+)', src))
    print(f"== {fp.split(chr(92))[-1]}: {lines} 行, 硬编码色 {sum(freq.values())} 处 / {len(freq)} 种, 已引用变量 {len(vars_used)} 种 ==")
    for c, n in sorted(freq.items(), key=lambda kv: -kv[1]):
        print(f"  {c}: {n}")
