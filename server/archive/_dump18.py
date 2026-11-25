# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 找渲染「顶部 ＋新建对话」按钮的代码（按钮文字/图标＋），定位文件与行号
for f in os.listdir(js):
    if not f.endswith('.js'):
        continue
    p = os.path.join(js, f)
    t = io.open(p, encoding='utf-8', errors='ignore').read()
    for i, l in enumerate(t.splitlines(), 1):
        if ('新建对话' in l or '新建对话' in l) and ('<' in l) and ('button' in l.lower() or 'span' in l.lower() or 'div' in l.lower()):
            print(f, i, ':', l.strip()[:200])
