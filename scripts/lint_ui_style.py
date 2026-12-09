# -*- coding: utf-8 -*-
"""
lint_ui_style.py — UI 样式防回潮 lint（2026-12-01 P3 新增）
用法：python scripts/lint_ui_style.py
检查项：
  1) font-size < 10px（清单 P0 毛病：禁止回潮）——项目文件必须 0 处
     （排除：tmp_* 草稿、python/ 第三方包、node_modules、.git、private、server、canvas）
  2) !important 每文件阈值告警（当前 >40 处告警，试点削减推进后逐步收紧）
退出码：0=通过，1=发现违规。可挂进提交前检查或定时巡检。
"""
import os, re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {'.git', 'node_modules', 'private', 'server', 'canvas', 'backup', 'python'}
IMP_WARN = 40

viol_font = []
imp_stats = []
for dirpath, dirnames, filenames in os.walk(ROOT):
    dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
    for fn in filenames:
        if not fn.endswith(('.css', '.js', '.html')):
            continue
        if fn.startswith('tmp_'):
            continue
        full = os.path.join(dirpath, fn)
        rel = os.path.relpath(full, ROOT)
        if rel.startswith('python' + os.sep):
            continue
        try:
            with open(full, 'r', encoding='utf-8', errors='replace') as f:
                for i, line in enumerate(f, 1):
                    for m in re.finditer(r'font-size\s*:\s*([0-9]*\.?[0-9]+)px', line, re.IGNORECASE):
                        if float(m.group(1)) < 10:
                            viol_font.append(f'{rel}:{i}: {m.group(0)}')
                    n_imp = len(re.findall(r'!important', line, re.IGNORECASE))
                    if n_imp:
                        imp_stats.append((rel, n_imp))
        except OSError:
            pass

imp_by_file = {}
for rel, n in imp_stats:
    imp_by_file[rel] = imp_by_file.get(rel, 0) + n

print('== 检查 1：font-size < 10px ==')
if viol_font:
    for v in viol_font:
        print('  [FAIL]', v)
    print(f'  共 {len(viol_font)} 处违规')
else:
    print('  [PASS] 0 处（P0 已清零，未回潮）')

print('\n== 检查 2：!important 阈值（>' + str(IMP_WARN) + ' 告警）==')
warned = [(r, n) for r, n in sorted(imp_by_file.items(), key=lambda kv: -kv[1]) if n > IMP_WARN]
total = sum(imp_by_file.values())
if warned:
    for r, n in warned:
        print(f'  [WARN] {r}: {n}')
else:
    print('  [PASS] 全部文件 ≤', IMP_WARN)
print(f'  全项目 !important 总数：{total}')

sys.exit(1 if viol_font else 0)
