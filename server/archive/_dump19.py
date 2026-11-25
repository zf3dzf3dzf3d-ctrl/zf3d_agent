# -*- coding: utf-8 -*-
import io, sys
sys.stdout.reconfigure(encoding='utf-8')
t = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js\app-focus-mode.js', encoding='utf-8').read()
lines = t.splitlines()
print('TOTAL', len(lines))
for i in range(1, 80):
    print(i, ':', lines[i-1][:180])
