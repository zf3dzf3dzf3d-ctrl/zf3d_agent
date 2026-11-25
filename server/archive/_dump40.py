# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 左上角新建对话按钮:搜含 "quick-create"/qc 前缀 id 的 DOM 创建 或 fixed left<60px top<80px 样式
t = io.open(js + r'\app-quick-create.js', encoding='utf-8').read()
for m in re.finditer(r"id=\\?\"(qc[A-Za-z]*|zfQC[A-Za-z]*)\"|class=\\?\"(qc[-a-z]*|zf-qc[-a-z]*)\"", t):
    print('QC-ID::', m.group(0))
print('===app-focus-mode zfBtnNewTop 上下文===')
t2 = io.open(js + r'\app-focus-mode.js', encoding='utf-8').read()
i = t2.find('zfBtnNewTop')
print(t2[max(0,i-600):i+900])
