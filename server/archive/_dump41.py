# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(js + r'\app-quick-create.js', encoding='utf-8').read()
# qc 悬浮球定位与创建
for m in re.finditer(r'.{0,60}(qc-mainrow|qc-plus|qcFab|qc-fab|qc-wrap).{0,300}', t[:8000]):
    print('>>', m.group(0).replace('\n', ' ')[:360])
    print('-')
# 找创建入口事件绑定（＋按钮 onclick）
i = t.find('qc-plus')
print(t[max(0,i-300):i+500])
