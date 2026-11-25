# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 左上角新建对话:搜"dock 左上"或 app-dock.js 全部 button/id
t = io.open(js + r'\zf-app-dock.js', encoding='utf-8').read()
for m in re.finditer(r'<button[^>]*>|id="[A-Za-z]+"|新建|新建对话', t[:30000]):
    s = m.group(0)
    if '新建' in s or 'button' in s:
        print(s[:180])
print('=== dock file len ===', len(t))
