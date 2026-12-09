# -*- coding: utf-8 -*-
"""编辑精度三期 G3/G4 行为级测试（bravo 2026-12-06）
G3: write.py JS 语法门（warn 默认告警不拦写 / auto_rollback 破损拒写）
G4: edit_symbol.py 写后语法门（warn 附 lint_warning / auto_rollback 回滚恢复备份）
"""
import io
import os
import sys
import glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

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


GOOD_JS = 'function hi(){ return 1; }\n'
BAD_JS = 'function hi({\n'
GOOD_PY = 'x = 1\n'


def _cleanup():
    for pat in ('tmp/zf_g3_*.js', 'tmp/zf_g4_*.py', 'tmp/zf_g4_*.py.bak',
                'tmp/zf_g3_*.js.bak'):
        for f in glob.glob(pat):
            try:
                os.remove(f)
            except OSError:
                pass


def main():
    _cleanup()
    os.makedirs('tmp', exist_ok=True)

    from tools.coding.backend.write import _write_file
    from tools.coding.backend.edit_symbol import edit_symbol_core

    # ── G3: write_file JS 门 ─────────────────────────────
    p = 'tmp/zf_g3_ok.js'
    r = _write_file(p, GOOD_JS, ROOT)
    check('g3.ok_js.write', 'error' not in r, str(r))
    check('g3.ok_js.no_warn', not r.get('path_warning'), str(r.get('path_warning')))

    p = 'tmp/zf_g3_bad.js'
    r = _write_file(p, BAD_JS, ROOT)  # 默认 warn：写入成功+告警
    check('g3.bad_warn.written', 'error' not in r, str(r))
    check('g3.bad_warn.warning', '语法预检告警' in (r.get('path_warning') or ''), str(r.get('path_warning')))

    r = _write_file(p, BAD_JS, ROOT, lint_policy='auto_rollback')  # 破损拒写
    check('g3.bad_auto.rejected', 'error' in r, str(r))
    check('g3.bad_auto.gate', r.get('syntax_gate') == 'broken', str(r))

    p = 'tmp/zf_g3_py.py'
    r = _write_file(p, GOOD_PY, ROOT)  # py 家族照走 _preflight，不受影响
    check('g3.py.unaffected', 'error' not in r, str(r))

    p = 'tmp/zf_g3_junk.json'
    r = _write_file(p, '{not json', ROOT)  # 无检查器扩展名放行
    check('g3.noneext.pass', 'error' not in r, str(r))

    # ── G4: edit_symbol 写后门（白盒兜底测试）───
    # 语义：core 有写前 new_code 硬门（破损不落盘），G4 写后门兜底「写前门 skip 放行」残余风险。
    # 测试法：monkeypatch 写前门 _syntax_ok 恒 (True,'')，模拟写前门被绕过，验证写后门接住。
    import tools.coding.backend.edit_symbol as es

    p = 'tmp/zf_g4_t.py'
    with open(p, 'w', encoding='utf-8') as f:
        f.write('class A:\n    def m(self):\n        return 1\n')

    orig_gate = es._syntax_ok
    GOOD = 'class A:\n    def m(self):\n        return 42\n'
    BAD = 'class A(:\n    def m(self):\n        return 9\n'

    r = es.edit_symbol_core(p, 'replace', 'A', GOOD)
    check('g4.replace.ok', r.get('ok') is True, str(r))
    check('g4.replace.no_warn', not r.get('lint_warning'), str(r.get('lint_warning')))

    es._syntax_ok = lambda src: (True, '')  # 模拟写前门 skip 放行
    try:
        r = es.edit_symbol_core(p, 'replace', 'A', BAD)  # warn：落盘成功+告警
        check('g4.bad_warn.ok', r.get('ok') is True, str(r))
        check('g4.bad_warn.warning', '语法预检告警' in (r.get('lint_warning') or ''), str(r.get('lint_warning')))

        # 重置文件为好内容（warn 路径按设计留了破损文件在盘；写前 locate 门需要可解析源）
        with open(p, 'w', encoding='utf-8') as f:
            f.write('class A:\n    def m(self):\n        return 1\n')

        r = es.edit_symbol_core(p, 'replace', 'A', BAD, lint_policy='auto_rollback')
        check('g4.bad_auto.fail', r.get('ok') is False, str(r))
        check('g4.bad_auto.rolled', r.get('rolled_back') is True, str(r))
        after = open(p, encoding='utf-8').read()
        check('g4.bad_auto.no_broken', 'class A(:' not in after, after[-80:])
    finally:
        es._syntax_ok = orig_gate

    # _astsym 转发兼容（真实入口 replace_symbol 返回元组；位置参数兼容=不抛 TypeError）
    from tools.coding.backend._astsym import replace_symbol
    try:
        rt = replace_symbol(p, 'A', GOOD, None)
        check('g4.astsym.compat', isinstance(rt, tuple) and rt[0] is True, str(rt))
    except TypeError as e:
        check('g4.astsym.compat', False, 'TypeError: %s' % e)

    _cleanup()
    print('SUMMARY PASS=%d FAIL=%d' % (PASS, FAIL))
    sys.exit(0 if FAIL == 0 else 1)


if __name__ == '__main__':
    main()
