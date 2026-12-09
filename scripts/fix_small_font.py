# -*- coding: utf-8 -*-
"""P0 修复：所有项目文件 font-size <10px 一律提升到 10px（只动匹配值，不动行内其他内容）
排除：tmp_* 草稿、python/ 第三方包、node_modules、.git、private、server
"""
import os, re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0'
SKIP_DIRS = {'.git', 'node_modules', 'private', 'server', 'canvas', 'backup'}
PATTERN = re.compile(r'font-size\s*:\s*([0-9]*\.?[0-9]+)px', re.IGNORECASE)

changed = []
for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
    for fn in filenames:
        if not fn.endswith(('.css', '.js', '.html')):
            continue
        if fn.startswith('tmp_'):
            continue
        full = os.path.join(dirpath, fn)
        rel = os.path.relpath(full, ROOT)
        if rel.startswith(('python' + os.sep, 'python\\')):
            continue
        try:
            with open(full, 'r', encoding='utf-8', errors='replace') as f:
                src = f.read()
        except OSError:
            continue
        n = [0]
        def repl(m):
            v = float(m.group(1))
            if v < 10:
                n[0] += 1
                return m.group(0).replace(m.group(1), '10')
            return m.group(0)
        out = PATTERN.sub(repl, src)
        if n[0]:
            with open(full, 'w', encoding='utf-8', newline='') as f:
                f.write(out)
            changed.append((rel, n[0]))

print(f"FILES CHANGED: {len(changed)}, TOTAL REPLACED: {sum(c for _, c in changed)}")
for rel, c in sorted(changed, key=lambda x: -x[1]):
    print(f"  {rel}: {c} 处")
