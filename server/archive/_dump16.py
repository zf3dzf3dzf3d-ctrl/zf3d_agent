# -*- coding: utf-8 -*-
import io, sys, re
sys.stdout.reconfigure(encoding='utf-8')
t = io.open(r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\server\_served_index.html', encoding='utf-8', errors='ignore').read()
print('LEN', len(t))
for m in re.finditer(r'.{0,160}(新建对话|settingsBtn|btnNewTop|zfBtnNewTop|topbar).{0,180}', t):
    print('>>', m.group(0).replace('\n', ' ')[:300])
    print('---')
