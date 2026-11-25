# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 左上角：搜 index.html + 全 js 中含「新建对话」的中文（任意形式：提示、aria、button 文本）
files = ['index.html'] + [f for f in os.listdir(js) if f.endswith('.js')]
for f in files:
    p = os.path.join(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public', f)
    t = io.open(p, encoding='utf-8', errors='ignore').read()
    for i, l in enumerate(t.splitlines(), 1):
        if '新建对话' in l:
            print(f, i, ':', l.strip()[:200])
            print('-')
