# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\app-chatmgr.js', encoding='utf-8').read()
lines = t.splitlines()
for j in range(20, 80):
    print(j+1, ':', lines[j][:170])
