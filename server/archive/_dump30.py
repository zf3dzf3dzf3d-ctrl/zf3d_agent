# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
t = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js\app-focus-mode.js', encoding='utf-8').read()
lines = t.splitlines()
# zfBtnNewTop 所在行前后上下文 + 点击绑定
for i, l in enumerate(lines, 1):
    if 'zfBtnNewTop' in l:
        print('== line', i, '==')
        for j in range(max(0, i-15), min(len(lines), i+10)):
            print(j+1, ':', lines[j][:170])
        print()
# 找该按钮所在容器/工具条定位
for m in re.finditer(r'.{0,80}(zf-toolbar|zf-top-tools|zf-float|左上).{0,160}', t[:15000]):
    print('CTX::', m.group(0).replace('\n', ' ')[:240])
