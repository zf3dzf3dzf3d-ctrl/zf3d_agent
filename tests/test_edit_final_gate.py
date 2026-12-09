# -*- coding: utf-8 -*-
"""终局代码审查修复的行为级验证（bravo 2026-12-06）：edit_symbol 行尾忠实 + journal 句柄。"""
import io, os, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'server'))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.coding.backend import edit_symbol as es
from tools.coding.backend import _editjournal as ej

PASS, FAIL = 0, 0
def chk(cond, name):
    global PASS, FAIL
    if cond: PASS += 1; print('PASS %s' % name)
    else: FAIL += 1; print('FAIL %s' % name)

_TDS = []
def tdir():
    d = tempfile.mkdtemp(prefix='rv_final_', dir=os.path.join(os.getcwd(), 'tmp'))
    _TDS.append(d); return d

def teardown():
    import shutil
    for d in _TDS:
        shutil.rmtree(d, ignore_errors=True)

SRC_LF = 'def a():\n    return 1\n\n\ndef b():\n    return 2\n'
SRC_CRLF = SRC_LF.replace('\n', '\r\n')
SRC_MIX = 'def a():\n    return 1\r\n\r\n\r\ndef b():\n    return 2\n'  # CRLF 块 + LF 块

# T1 CRLF replace：整文件保持纯 CRLF，无 \r\r\n
d = tdir(); p = os.path.join(d, 'm.py')
io.open(p, 'w', encoding='utf-8', newline='').write(SRC_CRLF)
r = es.edit_symbol_core(p, 'replace', 'a', 'def a():\n    return 99\n')
out = io.open(p, 'rb').read()
chk(r.get('ok') and out.count(b'\r\n') == 6 and out.count(b'\r\r') == 0
    and b'99' in out and out.count(b'\n') == 6, 'T1 CRLF replace 纯CRLF保持无双CR (%d)' % out.count(b'\r\n'))

# T2 CRLF append：新成员 CRLF，整文件纯 CRLF（append 目标必须是 class）
d = tdir(); p = os.path.join(d, 'm.py')
io.open(p, 'w', encoding='utf-8', newline='').write('class K:\r\n    def m(self):\r\n        return 1\r\n')
r = es.edit_symbol_core(p, 'append', 'K', 'def m2(self):\n        return 7\n')
out = io.open(p, 'rb').read()
chk(r.get('ok') and out.count(b'\r\r') == 0 and out.count(b'\n') == out.count(b'\r\n')
    and b'm2' in out, 'T2 CRLF append 纯CRLF保持')

# T3 CRLF delete：吸收 CRLF 空行（修复前 '\r' 空行永不命中）；余 2 行 → 2 个 CRLF
d = tdir(); p = os.path.join(d, 'm.py')
io.open(p, 'w', encoding='utf-8', newline='').write(SRC_CRLF)
r = es.edit_symbol_core(p, 'delete', 'a')
out = io.open(p, 'rb').read()
chk(r.get('ok') and out.count(b'\r\n') == 2 and out.count(b'\n') == 2,
    'T3 CRLF delete 吸收空行+纯CRLF (%d)' % out.count(b'\r\n'))

# T4 mixed 保真：编辑 CRLF 段符号 a，其后 CRLF 空行段保真（编辑区外 CRLF 必须原样保留）
d = tdir(); p = os.path.join(d, 'm.py')
io.open(p, 'w', encoding='utf-8', newline='').write(SRC_MIX)
before = io.open(p, 'rb').read()
r = es.edit_symbol_core(p, 'replace', 'a', 'def a():\n    return 42\n')
out = io.open(p, 'rb').read()
# mixed：编辑区外 CRLF 保留（a 块后的空行段 \r\n）+ b 块 LF 尾不变
chk(r.get('ok') and out.count(b'\r\n') == 2 and b'42' in out and b'return 2\n' in out,
    'T4 mixed replace 保真不统一')

# T5 journal 句柄释放：undo 恢复成功（句柄泄漏时 Windows os.replace 可能被阻断）
d = tdir(); p = os.path.join(d, 'm.py')
io.open(p, 'w', encoding='utf-8', newline='').write(SRC_LF)
orig = io.open(p, 'rb').read()
r = es.edit_symbol_core(p, 'replace', 'a', 'def a():\n    return 5\n')
ok_u, m_u, _ = ej.undo_last_edit(p)
chk(r.get('ok') and ok_u and io.open(p, 'rb').read() == orig, 'T5 undo 句柄修复后恢复字节级')

# T6 journal 故障不阻断主链路（monkeypatch record_edit 抛异常）
d = tdir(); p = os.path.join(d, 'm.py')
io.open(p, 'w', encoding='utf-8', newline='').write(SRC_LF)
_orig_rec = ej.record_edit
ej.record_edit = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('boom'))
try:
    r = es.edit_symbol_core(p, 'replace', 'a', 'def a():\n    return 6\n')
finally:
    ej.record_edit = _orig_rec
chk(r.get('ok') and b'6' in io.open(p, 'rb').read(), 'T6 journal 故障 fail-open 主链路成功')

# T7 undo 跨盘过桥路径仍通（备份在 C 盘回收区，目标在项目盘——修复后句柄即释）
d = tdir(); p = os.path.join(d, 'm2.py')
io.open(p, 'w', encoding='utf-8', newline='').write(SRC_LF)
orig2 = io.open(p, 'rb').read()
r = es.edit_symbol_core(p, 'replace', 'b', 'def b():\n    return 8\n')
ok_u2, m_u2, _ = ej.undo_last_edit(p)
chk(r.get('ok') and ok_u2 and io.open(p, 'rb').read() == orig2, 'T7 跨盘 undo 过桥真实路径')

teardown()
print('SUMMARY PASS=%d FAIL=%d' % (PASS, FAIL))
if FAIL:  # runner 收集模式下不得 sys.exit（会杀掉统一 runner 进程，汇总行被截断）
    raise AssertionError('final gate failed: %d' % FAIL)
