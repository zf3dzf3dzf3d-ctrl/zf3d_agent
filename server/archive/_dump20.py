# -*- coding: utf-8 -*-
import io, sys
sys.stdout.reconfigure(encoding='utf-8')
# 1. quick-create.js 头部说明：确认左上角按钮是否由它绘制
t = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js\app-quick-create.js', encoding='utf-8').read()
lines = t.splitlines()
for i in range(1, 40):
    print('QC', i, ':', lines[i-1][:160])
# 2. focus-mode 中 zfBtnNewTop 的点击绑定行
for i, l in enumerate(io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js\app-focus-mode.js', encoding='utf-8').read().splitlines(), 1):
    if 'zfBtnNewTop' in l:
        print('FM', i, ':', l.strip()[:180])
