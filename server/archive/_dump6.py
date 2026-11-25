# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
base = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'

# 1. dom-topbar.js 全文中 settingsBtn 完整按钮 HTML 及左上角 logo/title 附近是否有新建按钮
t = io.open(base + r'\dom-topbar.js', encoding='utf-8').read()
m = re.search(r'<button[^>]*id="settingsBtn"[^>]*>', t)
print('settingsBtn tag:', m.group(0) if m else 'NOT FOUND')

# 2. 全 js 搜：左上角新建按钮（可能在 zf-logo/title 上绑了点击，或独立 btnNewTop）
pat = re.compile(r'.{0,100}(zfBtnNewTop|btnNewChatTop|topbar-new|newChatTop|左上角|新建对话按钮).{0,140}')
for root, _, fs in os.walk(base):
    for f in fs:
        if not f.endswith('.js'):
            continue
        tt = io.open(os.path.join(root, f), encoding='utf-8', errors='ignore').read()
        for mm in pat.finditer(tt):
            print(f, '::', mm.group(0)[:200].replace('\n', ' '))

# 3. 各 app 内齿轮入口现状
pat2 = re.compile(r'.{0,80}(设置齿轮|gearBtn|⚙|openSettingsPanel).{0,120}')
for f in ['zf-app-manga.js', 'zf-app-news.js', 'zf-app-music.js', 'zf-app-video.js', 'zf-app-notes.js', 'zf-app-calc.js', 'zf-app-hardware.js', 'zf-app-dock.js']:
    tt = io.open(os.path.join(base, f), encoding='utf-8', errors='ignore').read()
    hits = pat2.findall(tt)
    print('APP', f, 'hits:', len(hits))
    for h in hits[:5]:
        print('   ', h[:140])
