# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
base = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public'
# 全 public 搜「新建对话」按钮文本出现处
for sub in ['', 'js']:
    d = os.path.join(base, sub)
    for f in os.listdir(d):
        if not f.endswith(('.js', '.html')):
            continue
        t = io.open(os.path.join(d, f), encoding='utf-8', errors='ignore').read()
        for m in re.finditer(r'.{0,120}新建对话.{0,140}', t):
            print(f, '::', m.group(0).replace('\n', ' ')[:240])
