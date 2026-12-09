# -*- coding: utf-8 -*-
"""编辑精度三期 G2：_lintcheck 语法预检内核单测（bravo 2026-12-06）"""
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

from tools.coding.backend import _lintcheck as lc

PASS = 0
FAIL = 0


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('PASS', name)
    else:
        FAIL += 1
        print('FAIL', name, detail)


# ── 1. Python 语法门 ──────────────────────────────────────────
s, d = lc.syntax_check('def a():\n    return 1\n', 'x.py')
check('py.ok', s == 'ok', d)

s, d = lc.syntax_check('def a():\n    return 1  0\n', 'x.py')
check('py.broken', s == 'broken' and 'L2' in d, '%s|%s' % (s, d))

s, d = lc.syntax_check('def a(:\n', 'x.pyw')
check('py.broken.pyw', s == 'broken', d)

# ── 2. JS 语法门（node 可用则 ok/broken；不可用则 skip=放行不拦截）──────
s, d = lc.syntax_check('function a(){return 1;}\n', 'x.js')
check('js.ok_or_skip', s in ('ok', 'skip'), '%s|%s' % (s, d))
if s == 'broken':
    check('js.ok_should_not_broken', False, d)

s, d = lc.syntax_check('function a({\n', 'x.js')
check('js.broken_or_skip', s in ('broken', 'skip'), '%s|%s' % (s, d))
if s == 'broken':
    check('js.detail_nonempty', bool(d), d)

s, d = lc.syntax_check('const a=1;\n', 'x.mjs')
check('js.mjs_covered', s in ('ok', 'skip'), d)

# ── 3. 不适用扩展名：none 放行 ────────────────────────────────
for fn in ('x.json', 'x.yaml', 'x.md', 'x.txt', 'noext'):
    s, d = lc.syntax_check('anything', fn)
    check('none.%s' % fn, s == 'none', d)

# ── 4. decide 策略终审 ────────────────────────────────────────
w = lc.decide('warn', 'broken', 'L2: bad')
check('decide.warn.allow', w[0] is True and 'undo_last' in w[1], str(w))

w = lc.decide('auto_rollback', 'broken', 'L2: bad')
check('decide.auto.deny', w[0] is False and 'L2' in w[1], str(w))

for st in ('ok', 'none', 'skip'):
    w = lc.decide('warn', st, 'x')
    check('decide.pass.%s' % st, w[0] is True, str(w))
w = lc.decide('auto_rollback', 'none', '')
check('decide.auto.none_pass', w[0] is True, str(w))

# ── 5. 绝不抛异常（吞错返回 skip）────────────────────────────
s, d = lc.syntax_check(None, 'x.py')
check('robust.none_input', s in ('skip', 'broken'), '%s|%s' % (s, d))
s, d = lc.syntax_check('', 'x.py')
check('robust.empty', s == 'ok', d)  # 空文件是合法 py

print('SUMMARY PASS=%d FAIL=%d' % (PASS, FAIL))
sys.exit(0 if FAIL == 0 else 1)
