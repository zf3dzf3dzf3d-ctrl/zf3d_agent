# 【盘符治理 2026-12-05 alpha】旧版指向 5.1.2 旧安装，改为可用 env 覆盖的查看工具
import os, sys
p = os.environ.get('ZF_VIEW_GUARD_TARGET') or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), 'network_guard.py')
with open(p, 'r', encoding='utf-8-sig') as f:
    lines = f.read().split('\n')
print(f'总行数: {len(lines)}')
# 打印 40 行以后（前面 import 已看过）
for i, l in enumerate(lines):
    if i >= 25:
        print(f'{i+1:4d}: {l}')
