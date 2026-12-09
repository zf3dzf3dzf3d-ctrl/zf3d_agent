# -*- coding: utf-8 -*-
"""golf 值守轮2：public/css 77 文件健康巡检（前端领地增量，零写操作只读巡检）"""
import os, re, io, json

CSS_DIR = os.path.join('public', 'css')
results = []
dup_rules_total = 0
total_lines = 0
issues = []

for fn in sorted(os.listdir(CSS_DIR)):
    if not fn.endswith('.css'):
        continue
    path = os.path.join(CSS_DIR, fn)
    raw = io.open(path, 'r', encoding='utf-8', errors='replace').read()
    lines = raw.count('\n') + 1
    total_lines += lines
    size = os.path.getsize(path)
    # BOM 检查
    bom = io.open(path, 'rb').read(3) == b'\xef\xbb\xbf'
    # 简易规则块统计：selector { ... }
    blocks = re.findall(r'([^{}]+)\{([^{}]*)\}', raw)
    # 重复选择器检测（同文件内完全相同的选择器出现>1次）
    sel_count = {}
    for sel, body in blocks:
        s = ' '.join(sel.split())
        if s:
            sel_count[s] = sel_count.get(s, 0) + 1
    dups = {k: v for k, v in sel_count.items() if v > 1}
    dup_rules_total += sum(v - 1 for v in dups.values())
    # !important 密度
    important = raw.count('!important')
    results.append({
        'file': fn, 'lines': lines, 'size': size, 'bom': bom,
        'rules': len(blocks), 'dup_selectors': len(dups),
        'important': important
    })
    if bom:
        issues.append(f"[BOM] {fn}")
    if lines > 3000:
        issues.append(f"[巨石>3000行] {fn} ({lines}行)")

results.sort(key=lambda r: -r['lines'])
print(f"CSS_TOTAL_FILES={len(results)} TOTAL_LINES={total_lines} BOM_ISSUES={sum(1 for i in issues if '[BOM]' in i)}")
print(f"DUP_SELECTORS_TOTAL={dup_rules_total} IMPORTANT_TOTAL={sum(r['important'] for r in results)}")
print("--- TOP10 BY LINES ---")
for r in results[:10]:
    print(f"{r['file']}: {r['lines']}行 {r['size']}B rules={r['rules']} dup={r['dup_selectors']} !imp={r['important']}")
print("--- ISSUES ---")
for i in issues[:20]:
    print(i)
if not issues:
    print("NO_ISSUES")
# 重复选择器最严重的文件明细（top3文件的前5个重复项）
print("--- DUP DETAIL (top files) ---")
for r in results[:3]:
    path = os.path.join(CSS_DIR, r['file'])
    raw = io.open(path, 'r', encoding='utf-8', errors='replace').read()
    blocks = re.findall(r'([^{}]+)\{([^{}]*)\}', raw)
    sel_count = {}
    for sel, body in blocks:
        s = ' '.join(sel.split())
        if s:
            sel_count.setdefault(s, []).append(' '.join(body.split())[:40])
    dups = {k: v for k, v in sel_count.items() if len(v) > 1}
    for k, v in list(dups.items())[:5]:
        bodies = set(v)
        tag = 'IDENTICAL(完全相同体)' if len(bodies) == 1 else 'varying(体不同)'
        print(f"{r['file']} | {k[:60]} x{len(v)} | {tag}")
