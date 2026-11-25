# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# quick-create 挂载与 UI 渲染段：找它画出的"＋新建对话"按钮位置
t = io.open(js + r'\app-quick-create.js', encoding='utf-8').read()
print('LEN', len(t))
# 打印头部 80 行注释说明
head = '\n'.join(t.splitlines()[:60])
print(head)
