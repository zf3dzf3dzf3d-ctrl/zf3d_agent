# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 左上角新建对话：zf-app-dock.js 中 dock 图标（macOS dock）—「i聊天」就是新建对话入口？
t = io.open(js + r'\zf-app-dock.js', encoding='utf-8').read()
# 找 dock 栏按钮数组定义（图标+title）
for m in re.finditer(r'\{[^{}]{0,80}(title|label|name)[^{}]{0,80}(i聊天|漫画|新闻|新建)[^{}]{0,120}\}', t):
    print('DOCK-ITEM::', m.group(0).replace('\n', ' ')[:260])
# 找 dock 渲染 HTML
i = t.find('dock-item')
print('=== dock-item 首次出现 ===')
print(t[max(0,i-300):i+1500])
