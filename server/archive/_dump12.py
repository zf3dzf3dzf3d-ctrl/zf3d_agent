# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 1. batch-questions 找它插到哪个按钮旁
t = io.open(js + r'\app-batch-questions.js', encoding='utf-8').read()
for m in re.finditer(r'.{0,120}(getElementById|querySelector)\([^)]*\).{0,100}', t[:6000]):
    s = m.group(0)
    if 'mount' in s or 'insert' in s or 'Btn' in s or 'btn' in s:
        print('BQ::', s.replace('\n', ' ')[:220])
# 2. 找左上角新建按钮：搜 title="新建对话" 的按钮 id
for f in os.listdir(js):
    if not f.endswith('.js'):
        continue
    tt = io.open(os.path.join(js, f), encoding='utf-8', errors='ignore').read()
    for m in re.finditer(r'<button[^>]*(?:id="([^"]*)")[^>]*title="[^"]*新建[^"]*"', tt):
        print('NEWBTN', f, 'id=', m.group(1))
# 3. index.html 里搜画布左上角悬浮按钮区（minimap/canvasHint 附近）
t2 = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\index.html', encoding='utf-8', errors='ignore').read()
for m in re.finditer(r'.{0,150}(canvasHint|quick-create|QuickCreate\(|qc-wrap).{0,150}', t2):
    print('IDX::', m.group(0).replace('\n', ' ')[:280])
