# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
base = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'

# 1. dom-topbar.js: settingsBtn 完整按钮 + 所有调用点
t = io.open(base + r'\dom-topbar.js', encoding='utf-8').read()
for m in re.finditer(r'<button[^>]*id="settingsBtn".*?</button>|<button[^>]*id="settingsBtn"[^>]*/?>', t, re.S):
    print('TOPBAR-BTN:', m.group(0)[:400])
for m in re.finditer(r'.{0,80}settingsBtn.{0,120}', t):
    print('TB-REF:', m.group(0)[:200])

# 2. 全 js 搜 settingsBtn 调用方
for root, _, fs in os.walk(base):
    for f in fs:
        if not f.endswith('.js'):
            continue
        tt = io.open(os.path.join(root, f), encoding='utf-8', errors='ignore').read()
        for mm in re.finditer(r".{0,90}getElementById\('settingsBtn'\).{0,140}", tt):
            print('CALLER', f, '::', mm.group(0)[:220].replace('\n', ' '))

# 3. app-focus-mode.js: zfBtnNewTop 上下文（左上角新建按钮?）
t2 = io.open(base + r'\app-focus-mode.js', encoding='utf-8').read()
idx = t2.find('zfBtnNewTop')
while idx != -1:
    print('FOCUS-CTX:', t2[max(0, idx-150):idx+200].replace('\n', ' ')[:340])
    idx = t2.find('zfBtnNewTop', idx+1)

# 4. 找顶栏左侧"新建对话/＋"按钮：搜 topbar 区域含 新建/plus 的行
for m in re.finditer(r'.{0,100}(新建对话|topbar-plus|id="btnNew[A-Za-z]*"|quickNewBtn).{0,140}', t):
    print('TB-NEW:', m.group(0)[:220])

# 5. 各 app 窗口头部结构（以 manga 为例，找 title bar / header / toolbar 渲染处）
t3 = io.open(base + r'\zf-app-manga.js', encoding='utf-8').read()
for m in re.finditer(r'.{0,60}(titlebar|title-bar|win-title|app-header|toolbar|headerHtml|<div class="zf-app).{0,160}', t3[:20000]):
    print('MANGA-HEAD:', m.group(0)[:200].replace('\n', ' '))
