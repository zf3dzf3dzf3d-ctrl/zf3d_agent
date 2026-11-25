# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\app-batch-questions.js', encoding='utf-8').read()
# 批量按钮挂到哪个按钮旁边：找 mount 入口附近的 selector
idx = t.find('等 App 就绪后往新建对话按钮旁边')
print(t[idx:idx+900])
