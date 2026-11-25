# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 找左上角「新建对话」按钮（fixed 定位 top:~topbar, left small）：
for f in os.listdir(js):
    if not f.endswith('.js'):
        continue
    t = io.open(os.path.join(js, f), encoding='utf-8', errors='ignore').read()
    for m in re.finditer(r'position:\s*fixed;[^"\']*left:\s*(?:8|10|12|16|20)px[^"\']*top:\s*(?:3[0-9]|4[0-9]|5[0-9])px', t):
        idx = m.start()
        print('===', f, 'at', t[:idx].count('\n') + 1)
        print(t[max(0, idx - 400):idx + 300].replace('\n', ' ')[:600])
