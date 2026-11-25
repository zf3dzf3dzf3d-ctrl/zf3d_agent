# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
# index.html 里搜 dock/画布左上角区域相关容器
t = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\server\_served_index.html', encoding='utf-8', errors='ignore').read()
for m in re.finditer(r'.{0,100}(dock-area|zf-dock|appDock|dockBar|左上|top-left|leftTop).{0,200}', t):
    print('>>', m.group(0).replace('\n', ' ')[:280])
    print('---')
# 找所有容器 div id
for m in re.finditer(r'<div[^>]*id="(?!zf|edge)[^"]{2,40}"[^>]*class="[^"]*"', t):
    print('DIV::', m.group(0)[:180])
