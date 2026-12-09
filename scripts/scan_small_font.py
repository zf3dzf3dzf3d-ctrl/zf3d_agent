# -*- coding: utf-8 -*-
"""全盘扫描 font-size < 10px（CSS 规则 + JS/HTML 内联），输出 file:line:px 清单"""
import os, re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0'
SKIP_DIRS = {'.git', 'node_modules', 'private', 'server', '.bak', 'backup', 'canvas'}
PATTERN = re.compile(r'font-size\s*:\s*([0-9]*\.?[0-9]+)px', re.IGNORECASE)

hits = []
for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
    for fn in filenames:
        if not fn.endswith(('.css', '.js', '.html')):
            continue
        full = os.path.join(dirpath, fn)
        try:
            with open(full, 'r', encoding='utf-8', errors='replace') as f:
                for i, line in enumerate(f, 1):
                    for m in PATTERN.finditer(line):
                        v = float(m.group(1))
                        if v < 10:
                            rel = os.path.relpath(full, ROOT)
                            hits.append((rel, i, v, line.strip()[:120]))
        except OSError:
            pass

print(f"TOTAL: {len(hits)} hits\n")
by_file = {}
for rel, i, v, _ in hits:
    by_file.setdefault(rel, []).append((i, v))

print("== BY FILE ==")
for rel, lst in sorted(by_file.items(), key=lambda kv: -len(kv[1])):
    print(f"{rel}: {len(lst)} hits -> lines {sorted(set(x[0] for x in lst))}")

print("\n== DETAIL ==")
for rel, i, v, line in hits:
    print(f"{rel}:{i}: {v}px | {line}")
