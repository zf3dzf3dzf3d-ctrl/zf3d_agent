# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# app-batch-questions.js: 找「新建对话按钮旁边」的挂载目标（说明那个按钮的 id/selector）
t = io.open(js + r'\app-batch-questions.js', encoding='utf-8').read()
for m in re.finditer(r'.{0,200}(新建对话按钮|mountBatch|insertBefore|insertAdjacentElement|nextSibling).{0,200}', t):
    print('BQ::', m.group(0).replace('\n', ' ')[:380])
    print('---')
