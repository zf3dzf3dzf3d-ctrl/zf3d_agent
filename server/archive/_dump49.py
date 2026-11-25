# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 左上角快捷条触发钮：搜 index.html 内的「快速创建球」或 index.html 中 quickBar 触发按钮 id
t = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\index.html', encoding='utf-8', errors='ignore').read()
for m in re.finditer(r'.{0,120}(quickBar|quick-bar|QuickBar|快速创建|速记球|快捷创建).{0,180}', t):
    print('IDX::', m.group(0).replace('\n', ' ')[:300])
    print('-')
