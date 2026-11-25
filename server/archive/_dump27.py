# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
p = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js\dom-topbar.js'
t = io.open(p, encoding='utf-8').read()
# 打印 topbar 左侧（logo 区）片段：找 topbar-left/logo/brand
for m in re.finditer(r'.{0,120}(topbar-logo|topbar-title|topbar-left|brand|左上|logo区).{0,240}', t):
    print('>>', m.group(0).replace('\n', ' ')[:360])
    print('---')
