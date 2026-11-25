# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# dom-topbar.js 完整内容已确认含 settingsBtn(隐藏)。找左上角新建对话:可能是 dom-topbar.js 内 id="zfBtnNewChatTop" 或 dock 上
t = io.open(js + r'\dom-topbar.js', encoding='utf-8').read()
print('== dom-topbar.js buttons ==')
for m in re.finditer(r'<button[^>]*>', t):
    print(m.group(0)[:200])
