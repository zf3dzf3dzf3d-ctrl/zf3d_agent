# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\zf-app-dock.js', encoding='utf-8').read()
print('HEAD 2500:')
print(t[:2500])
