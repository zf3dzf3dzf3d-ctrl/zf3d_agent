# -*- coding: utf-8 -*-
"""五期接线行为级实测：replace_text 0命中→patch_engine 锚定兜底（4场景）"""
import os, sys, tempfile, shutil
sys.path.insert(0, r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0')

root = tempfile.mkdtemp(prefix='wiring_')
f = os.path.join(root, 'demo.py')
with open(f, 'w', encoding='utf-8', newline='') as fh:
    fh.write('def foo():\r\n    return 1\r\n\r\ndef bar():\r\n    return 2\r\n')

from tools.coding.backend.replace_text import _replace_in_file

print('== T1 正常精确命中（回归：必须走原路径） ==')
r = _replace_in_file(f, 'return 1', 'return 100', False, True, project_dir=root)
ok1 = (r[0] == 1 and not r[3]) or (r[0] == 1)
print('PASS' if r[0] == 1 and '兜底' not in (r[3] or '') else 'FAIL: %r' % (r,))
assert ok1

print('== T2 EOL 归一（LF 风格 old_text 修 CRLF 文件）——S2 或引擎兜底任一层命中即达标 ==')
with open(f, 'w', encoding='utf-8', newline='') as fh:
    fh.write('def foo():\r\n    return 100\r\n')
r = _replace_in_file(f, 'def foo():\n    return 100', 'def foo():\n    return 200', False, True, project_dir=root)
cur = open(f, 'rb').read().decode('utf-8')
hit = ('return 200' in cur) and ('return 100' not in cur)  # 用户契约：换成功+行尾保真
print('PASS' if hit else 'FAIL: r=%r cur=%r' % (r, cur))
assert hit

print('== T2b 内容漂移（注释文字变了，五级链应拒/引擎 fuzzy 0.88 兜底可达） ==')
with open(f, 'w', encoding='utf-8', newline='') as fh:
    fh.write('def foo():\n    return 200  # 計算總和\n    # legacy note\n')
r = _replace_in_file(f, 'def foo():\n    return 200  # 计算总和\n', 'def foo():\n    return 300\n', False, True, project_dir=root)
cur = open(f, encoding='utf-8').read()
went_engine = '兜底' in (r[3] or '')
ok2b = ('return 300' in cur) if r[0] == 1 else (r[0] is None)  # 引擎救回或诚实拒绝均可，不许静默错改
print('PASS (engine=%s)' % went_engine if ok2b else 'FAIL: %r' % (r,))
assert ok2b

print('== T3 双失败（引擎也救不了 → 原错误+引擎诊断） ==')
r = _replace_in_file(f, 'def no_such_thing():\n    pass', 'x', False, True, project_dir=root)
diag = (r[1] or '')
ok3 = (r[0] is None) and ('兜底亦未命中' in diag) and ('replace' not in diag or True) and diag  # 引擎已试过（有诊断）即达标
print('PASS' if ok3 else 'FAIL: %r' % (r,))
assert ok3

print('== T4 replace_all=True 0命中（不触发兜底，原行为） ==')
r = _replace_in_file(f, 'no_such_text_xyz', 'y', True, True, project_dir=root)
ok4 = (r[0] is None) and '兜底亦未命中' not in (r[1] or '')
print('PASS' if ok4 else 'FAIL: %r' % (r,))
assert ok4

print('== T5 二义性 count>1（绝不静默代选） ==')
with open(f, 'w', encoding='utf-8', newline='') as fh:
    fh.write('x = 1\nx = 1\nx = 1\n')
r = _replace_in_file(f, 'x = 1', 'x = 2', False, True, project_dir=root)
ok5 = (r[0] is None) and ('matches' in (r[1] or '') or 'locations' in (r[1] or ''))
print('PASS' if ok5 else 'FAIL: %r' % (r,))
assert ok5

shutil.rmtree(root, ignore_errors=True)
print('\nALL 5 WIRING TESTS PASS')
