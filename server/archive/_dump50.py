# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
# 左上角「新建对话」= QuickCreate 快速创建条的触发钮。在 app-quick-create.js 里找创建触发球的代码
t = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js\app-quick-create.js', encoding='utf-8').read()
# 找 DOM 元素创建（id 含 qc / zf）
for m in re.finditer(r"(?:id|className)\s*[:=]\s*['\"]([^'\"]{2,40})['\"]", t):
    v = m.group(1)
    if v not in ('open',):
        print('EL::', v)
