# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
for f in os.listdir(js):
    if not f.endswith('.js'):
        continue
    t = io.open(os.path.join(js, f), encoding='utf-8', errors='ignore').read()
    for m in re.finditer(r'.{0,140}新建对话.{0,160}', t):
        print(f, ':', m.group(0).replace('\n', ' ')[:300])
        print('---')
