# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 左上角新建对话按钮：搜 index.html + css 中含 topbar 高度(34px?)下方 left:~12px 的固定元素（可能由 dom-topbar.js 渲染）。直接打印 dom-topbar.js 全文太长已被拦；用正则找它 html 变量里的所有元素标签
t = io.open(os.path.join(js, 'dom-topbar.js'), encoding='utf-8').read()
i = t.find('var html')
seg = t[i:i+3500]
print(seg)
