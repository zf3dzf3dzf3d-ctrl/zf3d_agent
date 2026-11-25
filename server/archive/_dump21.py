# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
t = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js\app-quick-create.js', encoding='utf-8').read()
# 找 UI 入口：创建按钮/浮动按钮/快捷条
for m in re.finditer(r'.{0,120}(快捷条|悬浮|fab|floatBtn|quickBtn|快捷球|速记球|createBtn|触发|入口|top-left|左上).{0,140}', t):
    print('>>', m.group(0).replace('\n', ' ')[:240])
    print('---')
