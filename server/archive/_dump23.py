# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
base = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public'
js = os.path.join(base, 'js')
# CSS 里找左上角新建对话按钮样式（top:34/38px; left:10/12px 之类）
for sub in ['css', '']:
    d = os.path.join(base, sub)
    if not os.path.isdir(d):
        continue
    for root, _, fs in os.walk(d):
        for f in fs:
            if not f.endswith('.css'):
                continue
            t = io.open(os.path.join(root, f), encoding='utf-8', errors='ignore').read()
            for m in re.finditer(r'[^\{\}]{0,120}\{[^\{\}]*position:\s*(?:fixed|absolute);[^\{\}]*left:\s*(?:8|10|12|14|16)px[^\{\}]*\}', t):
                s = m.group(0)
                if 'top' in s and re.search(r'top:\s*(3[0-9]|4[0-9]|5[0-9]|6[0-9])px', s):
                    print('CSS', f, '::', s.replace('\n', ' ')[:300])
                    print('---')
# js 搜 dom-topbar 后插的左上角按钮（topbar-title 后面跟一个新建按钮）
t = io.open(os.path.join(js, 'dom-topbar.js'), encoding='utf-8').read()
for m in re.finditer(r'.{0,80}(topbar-new|zf-new|newChatBtn|id="zfNewChatBtn"|topbarLeftBtns).{0,160}', t):
    print('TB::', m.group(0).replace('\n', ' ')[:240])
