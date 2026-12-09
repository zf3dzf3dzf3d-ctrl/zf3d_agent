# -*- coding: utf-8 -*-
"""golf 前端巡检补遗：巨石 TOP15 + vendor 摘要（写入报告用）"""
import os, sys
sys.stdout.reconfigure(encoding='utf-8')
root = os.getcwd()
jsroot = os.path.join(root, 'public', 'js')
rows = []
vend = []
for dp, dn, fn in os.walk(jsroot):
    rel = os.path.relpath(dp, jsroot)
    for f in fn:
        if not f.endswith('.js'):
            continue
        p = os.path.join(dp, f)
        n = sum(1 for _ in open(p, encoding='utf-8', errors='ignore'))
        sz = os.path.getsize(p)
        rows.append((n, sz, os.path.relpath(p, root)))
        if rel.lower().startswith('vendor'):
            vend.append((sz, os.path.relpath(p, root)))
rows.sort(reverse=True)
print('== TOP15 巨石 ==')
for n, sz, p in rows[:15]:
    print(f'{n:>6}L {sz:>8}B {p}')
vend.sort(reverse=True)
print('== vendor %d 件 总计 %.1f MB ==' % (len(vend), sum(s for s, _ in vend) / 1048576))
for s, p in vend[:8]:
    print(f'{s:>9}B {p}')
