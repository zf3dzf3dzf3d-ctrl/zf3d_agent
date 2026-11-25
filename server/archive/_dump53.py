# -*- coding: utf-8 -*-
import io, sys, re, os
sys.stdout.reconfigure(encoding='utf-8')
js = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\js'
cssd = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.0.0\public\css'
pat = re.compile(r'(?:position:\s*(?:fixed|absolute);?[^"\'{}]{0,200}?left:\s*(?:[0-9]|1[0-9]|2[0-9]|3[0-9])px[^"\'{}]{0,200}?top:\s*(?:[2-9][0-9]|1[0-9][0-9])px)', re.S)
def scan(path, tag):
    try:
        t = io.open(path, encoding='utf-8', errors='ignore').read()
    except Exception:
        return
    for m in pat.finditer(t):
        line = t[:m.start()].count('\n') + 1
        print(tag, os.path.basename(path), 'L', line, '::', m.group(0).replace('\n', ' ')[:220])
for root, _, fs in os.walk(js):
    for f in fs:
        if f.endswith('.js'):
            scan(os.path.join(root, f), 'JS')
for root, _, fs in os.walk(cssd):
    for f in fs:
        if f.endswith('.css'):
            scan(os.path.join(root, f), 'CSS')
