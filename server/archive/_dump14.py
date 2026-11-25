# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
t = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js\app-quick-create.js', encoding='utf-8').read()
lines = t.splitlines()
for i, l in enumerate(lines, 1):
    if ('新建' in l or '＋' in l or '+' in l) and ('button' in l.lower() or 'btn' in l.lower() or 'id=' in l or 'left:' in l or 'innerHTML' in l):
        print(i, ':', l.strip()[:200])
