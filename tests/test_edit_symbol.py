# -*- coding: utf-8 -*-
"""edit_symbol（F4 AST 结构化编辑）测试套件。"""
import os
import shutil
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, 'server'))

from tools.coding.backend import edit_symbol as es

_TD = os.path.join(_ROOT, 'tmp', 'test-es-work')

_SRC = (
    'import os\n'
    '\n'
    '\n'
    '@decorator\n'
    'def target_fn(a, b):\n'
    '    return a + b\n'
    '\n'
    '\n'
    'def other_fn():\n'
    '    pass\n'
    '\n'
    '\n'
    'class MyClass:\n'
    '    def method_a(self):\n'
    '        return 1\n'
    '\n'
    '    def method_b(self):\n'
    '        return 2\n'
)


class _Ctx:
    def __init__(self):
        self.sent = None

    def send_json(self, obj):
        self.sent = obj


def _setup():
    os.makedirs(_TD, exist_ok=True)
    p = os.path.join(_TD, 'mod.py')
    with open(p, 'w', encoding='utf-8', newline='') as f:
        f.write(_SRC)
    return p


def _teardown():
    shutil.rmtree(_TD, ignore_errors=True)


def _r(p):
    with open(p, 'r', encoding='utf-8', newline='') as f:
        return f.read()


def test_es_replace_whole_block_including_decorator():
    p = _setup()
    try:
        ctx = _Ctx()
        es.handle({'path': p, 'operation': 'replace', 'symbol': 'target_fn',
                   'new_code': 'def target_fn(a, b, c=0):\n    return a + b + c'}, ctx)
        assert ctx.sent.get('ok') is True, ctx.sent
        out = _r(p)
        assert 'def target_fn(a, b, c=0):' in out
        assert '@decorator' not in out  # decorator 随旧块被换（整块语义）
        assert 'def other_fn():' in out  # 他块无恙
        import ast
        ast.parse(out)  # 结构完整
    finally:
        _teardown()


def test_es_delete_absorbs_blank_tail():
    p = _setup()
    try:
        ctx = _Ctx()
        es.handle({'path': p, 'operation': 'delete', 'symbol': 'other_fn'}, ctx)
        assert ctx.sent.get('ok') is True
        out = _r(p)
        assert 'other_fn' not in out
        assert '\n\n\n\n' not in out  # 不留疮疤
        import ast
        ast.parse(out)
    finally:
        _teardown()


def test_es_append_method_to_class():
    p = _setup()
    try:
        ctx = _Ctx()
        es.handle({'path': p, 'operation': 'append', 'symbol': 'MyClass',
                   'new_code': 'def method_c(self):\n        return 3'}, ctx)
        assert ctx.sent.get('ok') is True
        out = _r(p)
        assert 'def method_c(self):' in out
        import ast
        ast.parse(out)
        # 验证类内缩进正确（4空格）
        for ln in out.split('\n'):
            if 'def method_c' in ln:
                assert ln.startswith('    def method_c')
    finally:
        _teardown()


def test_es_rejects_bad_syntax():
    p = _setup()
    try:
        ctx = _Ctx()
        es.handle({'path': p, 'operation': 'replace', 'symbol': 'target_fn',
                   'new_code': 'def broken(:\n    pass'}, ctx)
        assert ctx.sent.get('ok') is False
        assert '语法' in ctx.sent.get('error', '')
        assert _r(p) == _SRC  # 原文件未被破坏
    finally:
        _teardown()


def test_es_rejects_unknown_symbol_with_diagnosis():
    p = _setup()
    try:
        ctx = _Ctx()
        es.handle({'path': p, 'operation': 'delete', 'symbol': 'nope_fn'}, ctx)
        assert ctx.sent.get('ok') is False
        assert '未找到' in ctx.sent.get('error', '')
        assert 'target_fn' in ctx.sent.get('error', '')  # 诊断清单里有现有符号
    finally:
        _teardown()


def test_es_bad_operation_rejected():
    ctx = _Ctx()
    es.handle({'path': 'x.py', 'operation': 'insert', 'symbol': 'f'}, ctx)
    assert ctx.sent.get('ok') is False
