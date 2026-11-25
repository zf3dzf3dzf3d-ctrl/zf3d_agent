# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\zf-app-dock.js', encoding='utf-8').read()
# 打印 openAppWindow（创建 App 窗口）完整函数：定位窗口头部 DOM 与 opts 签名
m = re.search(r'function openAppWindow[\s\S]{0,5000}', t)
print(m.group(0)[:4500] if m else 'openAppWindow NOT FOUND')
