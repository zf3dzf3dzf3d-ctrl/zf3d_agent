# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
# 左上角新建对话：搜全 js 含「新建对话」title 的元素创建（含 img/svg 图标按钮、快捷键提示）
for f in os.listdir(js):
    if not f.endswith('.js'):
        continue
    t = io.open(os.path.join(js, f), encoding='utf-8', errors='ignore').read()
    for m in re.finditer(r'.{0,200}title="新建对话".{0,300}', t):
        print(f, '::', m.group(0).replace('\n', ' ')[:460])
        print('---')
