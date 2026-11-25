# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
base = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(base + r'\dom-topbar.js', encoding='utf-8').read()
# 找设置按钮和新建按钮的 HTML 片段
for m in re.finditer(r'.{0,80}(settingsBtn|btnNewChat|newChat|quickCreate|新建对话).{0,120}', t):
    print('---')
    print(m.group(0)[:220])
print('===QC===')
t2 = io.open(base + r'\app-quick-create.js', encoding='utf-8').read()
for m in re.finditer(r'.{0,60}(settingsBtn|btnNewChat|新建|绑定|addEventListener).{0,120}', t2):
    print('---')
    print(m.group(0)[:200])
