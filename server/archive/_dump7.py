# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
base = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 1) dom-topbar.js 里找"新建"或 plus 按钮完整片段
t = io.open(base + r'\dom-topbar.js', encoding='utf-8').read()
for m in re.finditer(r'.{0,60}(新建|btnNew|newBtn|plusBtn|＋|\+ 新建).{0,160}', t):
    print('TB::', m.group(0)[:240])
print('=== quick-create 挂载点 ===')
t2 = io.open(base + r'\app-quick-create.js', encoding='utf-8').read()
for m in re.finditer(r'(getElementById\([^)]*\)|querySelector\([^)]*\))', t2):
    print('QC-mount:', m.group(0)[:100])
