# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\app-quick-create.js', encoding='utf-8').read()
# qcQuickBar 的定位样式 + 它由哪个触发器唤出（挂载在哪个按钮上）
for m in re.finditer(r'#qcQuickBar\s*\{[^}]{0,400}', t):
    print('BAR-CSS::', m.group(0).replace('\n', ' ')[:400])
# 找触发按钮：搜 quickBar 显示逻辑或绑定
for m in re.finditer(r'.{0,120}(qcQuickBar.{0,40}(style\.|classList|display)|triggerBtn|qcTrigger|唤出|呼出).{0,200}', t):
    print('TRG::', m.group(0).replace('\n', ' ')[:320])
    print('-')
