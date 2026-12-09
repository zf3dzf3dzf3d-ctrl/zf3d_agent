# -*- coding: utf-8 -*-
"""golf 前端巡检：node --check 全量语法扫描 + index.html script src 完整性"""
import os, subprocess, re, sys
sys.stdout.reconfigure(encoding='utf-8')
root = os.getcwd()
jsroot = os.path.join(root, 'public', 'js')
fails, oks = [], 0
for dp, dn, fn in os.walk(jsroot):
    for f in fn:
        if not f.endswith('.js'):
            continue
        p = os.path.join(dp, f)
        r = subprocess.run(['node', '--check', p], capture_output=True, text=True, shell=True)
        if r.returncode != 0:
            fails.append((p.replace(root + os.sep, ''), (r.stderr or '')[:150].replace('\n', ' | ')))
        else:
            oks += 1
print('NODE_CHECK_OK', oks, 'FAIL', len(fails))
for p, e in fails[:20]:
    print('FAIL:', p, '::', e)

html = open(os.path.join(root, 'public', 'index.html'), encoding='utf-8', errors='ignore').read()
srcs = re.findall(r'<script[^>]+src=["\']([^"\']+)["\']', html)
missing = []
for s in srcs:
    if s.startswith(('http://', 'https://', '//')):
        continue
    s = s.split('?')[0].split('#')[0].lstrip('/')
    fp = os.path.join(root, 'public', s.replace('/', os.sep))
    if not os.path.exists(fp):
        missing.append(s)
print('INDEX_SCRIPTS', len(srcs), 'MISSING', len(missing))
for m in missing[:20]:
    print('MISS:', m)
