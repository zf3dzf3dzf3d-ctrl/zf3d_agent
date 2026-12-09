# -*- coding: utf-8 -*-
"""锐评 P1 修复：备份/日志垃圾清理脚本
默认 dry-run 只统计；--apply 才真删。
规则：
- 删 .bak.时间戳 / .old / .old.时间戳 / .bak（2026-12-02 之前的，今天的保留——对应改动可能未 commit）
- 删 3 天前的 .log（服务器可能占用新日志，旧的先清）
- 永不触碰 .git/ python/ node_modules/
"""
import os
import sys
import time

ROOT = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0'
TODAY_PREFIX = '.bak.20261202'          # 今天的改动备份保留
SKIP_TOP = {'.git', 'python', 'node_modules'}
NOW = time.time()
THREE_DAYS = 3 * 86400

apply_mode = '--apply' in sys.argv
will_del = []
kept_today = []
log_will = []

for dp, _, fns in os.walk(ROOT):
    rel = os.path.relpath(dp, ROOT)
    if rel.split(os.sep)[0] in SKIP_TOP:
        continue
    for fn in fns:
        low = fn.lower()
        p = os.path.join(dp, fn)
        try:
            mtime = os.path.getmtime(p)
            sz = os.path.getsize(p)
        except Exception:
            continue
        if low == '.gitignore':
            continue
        is_bak = low.endswith('.bak') or '.bak.' in low
        is_old = low.endswith('.old') or '.old.' in low
        if is_bak or is_old:
            if TODAY_PREFIX in low:
                kept_today.append(os.path.relpath(p, ROOT))
                continue
            will_del.append((os.path.relpath(p, ROOT), sz))
        elif low.endswith('.log') and (NOW - mtime) > THREE_DAYS:
            log_will.append((os.path.relpath(p, ROOT), sz))

total = sum(s for _, s in will_del) + sum(s for _, s in log_will)
print('mode=%s  bak/old 待删=%d 个  log(>3天) 待删=%d 个  合计 %.1f MB  今天保留备份=%d 个'
      % ('APPLY' if apply_mode else 'DRY-RUN', len(will_del), len(log_will),
         total / 1048576, len(kept_today)))
print('保留的今日备份:', *kept_today[:10], sep='\n  ')
if not apply_mode:
    print('\n(预览模式，加 --apply 执行删除)')
    sys.exit(0)

err = 0
for rel, _ in will_del + log_will:
    try:
        os.remove(os.path.join(ROOT, rel))
    except Exception as e:
        err += 1
        print('FAIL', rel, e)
print('删除完成，失败 %d 个' % err)
