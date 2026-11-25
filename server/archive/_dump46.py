# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\app-batch-questions.js', encoding='utf-8').read()
# 批量按钮往哪个选择器旁边插（即左上角新建对话按钮的 selector）
idx = t.find('往新建对话按钮旁边')
seg = t[idx:idx+1200]
print(seg)
