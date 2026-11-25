# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 全 js 搜左上角悬浮按钮：含"新建对话"文字按钮或 title 属性，排除 quick-create/relay
for f in os.listdir(js):
    if not f.endswith('.js'):
        continue
    t = io.open(os.path.join(js, f), encoding='utf-8', errors='ignore').read()
    for m in re.finditer(r'.{0,140}(新建对话</button>|>＋\s*新建|新建对话</span>|id="btnNewChatBox"|zf-new-chat).{0,120}', t):
        s = m.group(0).replace('\n', ' ')
        print(f, '::', s[:260])
        print('---')
