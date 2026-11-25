# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
p = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\index.html'
t = io.open(p, encoding='utf-8').read()
# 找顶栏区域：topbar 渲染位置 & 左上角新建对话按钮（含＋/新建对话 title）
for m in re.finditer(r'.{0,150}(id="btnNewChat|新建对话"|title="新建|topbar-title|injectTopbar|renderTopbar).{0,180}', t):
    print('IDX::', m.group(0).replace('\n', ' ')[:300])
    print('---')
