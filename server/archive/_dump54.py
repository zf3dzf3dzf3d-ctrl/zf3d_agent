# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 左上角「新建对话」按钮：搜 index.html + 全 js 中带 +/＋ 且绑定 createChatBox 或 QuickCreate.open 的按钮
t = io.open(js + r'\app-quick-create.js', encoding='utf-8').read()
# 它的触发方式：搜快捷键/双击/触发球
for m in re.finditer(r'.{0,140}(keydown|addEventListener\(.click|dblclick|Ctrl|Alt|快捷键|双击画布|longpress).{0,200}', t):
    s = m.group(0).replace('\n', ' ')
    if 'qc' in s or 'Quick' in s or 'create' in s.lower():
        print('TRG::', s[:320])
        print('-')
