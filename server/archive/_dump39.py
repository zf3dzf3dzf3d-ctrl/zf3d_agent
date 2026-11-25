# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\dom-topbar.js', encoding='utf-8').read()
for m in re.finditer(r'<button[^>]*>|<span[^>]*>|<div[^>]*id="[^"]*"', t):
    print(m.group(0)[:220])
