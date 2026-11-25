# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\zf-app-dock.js', encoding='utf-8').read()
# 找窗口创建函数名与头部 DOM 模板
for m in re.finditer(r'function\s+(\w*[Oo]pen\w*|\w*[Ww]in\w*)\s*\(', t):
    print('FN:', m.group(1), 'at', t[:m.start()].count('\n') + 1)
i = t.find('zf-appwin')
print(t[max(0, i-200):i+2200])
