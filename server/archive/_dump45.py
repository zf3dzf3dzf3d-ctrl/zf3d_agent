# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 修正路径：全 js 搜「新建对话」任意出现
for f in os.listdir(js):
    if not f.endswith('.js'):
        continue
    t = io.open(os.path.join(js, f), encoding='utf-8', errors='ignore').read()
    for i, l in enumerate(t.splitlines(), 1):
        if '新建对话' in l:
            print(f, i, ':', l.strip()[:200])
            print('-')
