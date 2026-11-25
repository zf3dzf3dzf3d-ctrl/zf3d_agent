# -*- coding: utf-8 -*-
import io, sys
sys.stdout.reconfigure(encoding='utf-8')
base = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
print('===== dom-topbar.js =====')
print(io.open(base + r'\dom-topbar.js', encoding='utf-8', errors='ignore').read())
print('===== app-quick-create.js (first 120 lines) =====')
print('\n'.join(io.open(base + r'\app-quick-create.js', encoding='utf-8', errors='ignore').read().splitlines()[:120]))
print('===== panel-settings.js lines 20-60 (settingsBtn) =====')
print('\n'.join(io.open(base + r'\panel-settings.js', encoding='utf-8', errors='ignore').read().splitlines()[19:60]))
