# -*- coding: utf-8 -*-
import io, sys
sys.stdout.reconfigure(encoding='utf-8')
base = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
t = io.open(base + r'\dom-topbar.js', encoding='utf-8').read()
for i, l in enumerate(t.splitlines(), 1):
    if ('settingsBtn' in l) or ('设置' in l and ('button' in l or 'btn' in l or 'onclick' in l)) or ('id=' in l and 'Btn' in l):
        print('TOPBAR', i, l.strip()[:160])
t2 = io.open(base + r'\app-quick-create.js', encoding='utf-8').read()
for i, l in enumerate(t2.splitlines(), 1):
    if ('id=' in l and 'btn' in l.lower()) or ('新建' in l) or ('topbar' in l.lower()) or ('setupQuickCreate' in l):
        print('QC', i, l.strip()[:160])
