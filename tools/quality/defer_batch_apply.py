# -*- coding: utf-8 -*-
"""bravo P2 defer 化改造 v2：行344 重试器之后的全部外链 script 加 defer（保序语义安全）
用法: defer_apply.py          → DRY RUN（只报告不写盘）
      defer_apply.py --apply  → 真写盘
"""
import io, sys, re, shutil
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

HTML = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0\public\index.html'
APPLY = '--apply' in sys.argv

lines = open(HTML, encoding='utf-8', errors='replace').read().split('\n')

BOUND_START = 344   # 此行（含）之前的保持同步（marked/hljs 重试器内联块依赖边界）
BOUND_END = 1011    # 此行（含）之后的不管（module boot）

changed, kept, already = [], [], []
for i, ln in enumerate(lines):
    row = i + 1
    # 完整外链标签行：<script src="..."></script>（可带已有 defer）
    m = re.match(r'^(\s*)<script\s+(src=["\'][^"\']+["\'])\s*(defer\s*)?></script>\s*$', ln)
    if m:
        indent, srcpart, has_defer = m.groups()
        if row < BOUND_START or row > BOUND_END:
            kept.append((row, ln.strip()[:70]))
            continue
        if has_defer:
            already.append(row)
            continue
        lines[i] = '%s<script %s defer></script>' % (indent, srcpart)
        src = re.search(r'src=["\']([^"\']+)', srcpart).group(1)
        changed.append((row, src))
        continue
    if '<script' in ln and 'src=' in ln:
        # 多属性标签（如 bundles 的 ui-fancy defer 版）——单行正则不中则人工看
        kept.append((row, 'MULTI-ATTR: ' + ln.strip()[:60]))

print('APPLY=%s' % APPLY)
print('将 defer 化: %d 个' % len(changed))
print('已带 defer 跳过: %d 个' % len(already))
print('保持同步/特殊: %d 个' % len(kept))
if kept:
    print('--- 保持同步名单（前40）---')
    for r, s in kept[:40]:
        print('  L%-5d %s' % (r, s))
print('--- defer 化名单（前10+后5）---')
for r, s in changed[:10] + [('...', '')] + changed[-5:]:
    if r != '...':
        print('  L%-5d %s' % (r, s))

if APPLY:
    shutil.copy2(HTML, HTML + '.bravo-defer-bak')
    open(HTML, 'w', encoding='utf-8', newline='').write('\n'.join(lines))
    print('=== 已写盘 %d 处，备份: index.html.bravo-defer-bak ===' % len(changed))
else:
    print('--- DRY RUN，未写盘 ---')
