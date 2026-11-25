# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\zf-app-dock.js', encoding='utf-8').read()
# 找窗口头部渲染：每个 App 打开的窗口（header + 关闭钮）
for kw in ['openApp', 'openWin', 'winHead', 'header', '关闭', 'close-btn', 'win-title']:
    for m in re.finditer(r'.{0,80}' + kw + r'.{0,180}', t):
        s = m.group(0).replace('\n', ' ')
        print(kw, '::', s[:240])
        print('-')
    print('======')
