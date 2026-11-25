# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# zf-app-dock.js: 找 dock 内每个 App 窗口头部（title bar）渲染——这是要把设置/新建塞进去的地方
t = io.open(js + r'\zf-app-dock.js', encoding='utf-8').read()
for m in re.finditer(r'.{0,100}(win-header|app-win-title|dock-win-head|titleBar|窗口标题栏|gear|⚙|设置按钮).{0,200}', t):
    print('DOCK::', m.group(0).replace('\n', ' ')[:300])
    print('---')
