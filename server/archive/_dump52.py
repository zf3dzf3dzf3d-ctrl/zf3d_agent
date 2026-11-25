# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\app-focus-mode.js', encoding='utf-8').read()
lines = t.splitlines()
print('=== focus-mode 12-70 行 ===')
for j in range(11, 70):
    print(j+1, ':', lines[j][:170])
print()
print('=== zfBtnNewTop 点击绑定 ===')
for m in re.finditer(r'.{0,100}zfBtnNewTop.{0,300}', t):
    s = m.group(0)
    if 'click' in s or 'onclick' in s or 'addEventListener' in s or 'on(' in s:
        print(s.replace('\n', ' ')[:380])
