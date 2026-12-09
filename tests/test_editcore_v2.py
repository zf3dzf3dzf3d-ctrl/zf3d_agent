# -*- coding: utf-8 -*-
"""编辑精度攻坚二期测试套件（2026-12-05 bravo）。

覆盖：对抗 CRLF 字节级×6（一期 tmp 探针正式化）/ F1 模糊匹配×5 /
F2 新鲜度检测×2 / F3 原子事务×4 / 多文件回归×1。
跑法：python tests\\run_tests.py
"""
import importlib.util
import os
import shutil
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, 'server'))

from tools.coding.backend import _editcore as ec
from tools.coding.backend import _readguard as rg
from tools.coding.backend import replace_text as rt

_TD = os.path.join(_ROOT, 'tmp', 'test-v2-work')


class _Ctx:
    project_dir = _ROOT
    project_dir_note = ''
    chat_id = 'test-v2'

    def __init__(self):
        self.sent = None

    def send_json(self, obj):
        self.sent = obj

    def send_error(self, msg):
        self.sent = {'ok': False, 'error': msg}


def _w(path, s):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(s)


def _r(path):
    with open(path, 'r', encoding='utf-8', newline='') as f:
        return f.read()


def _setup():
    os.makedirs(_TD, exist_ok=True)


def _teardown():
    shutil.rmtree(_TD, ignore_errors=True)


# ========== 对抗 CRLF 字节级（一期 tmp/bravo-adversarial-crlf.py 正式化）==========

def test_adv_crlf_whole_file():
    c = 'hello world\r\n'
    p = ec.plan_replace(c, 'hello world\n', False)
    r, n, w = ec.apply_plan(c, p, 'goodbye world\n')
    assert r == 'goodbye world\r\n'


def test_adv_crlf_mid_file():
    c = 'a\r\nb\r\nc\r\n'
    p = ec.plan_replace(c, 'b\n', False)
    r, n, w = ec.apply_plan(c, p, 'B\n')
    assert r == 'a\r\nB\r\nc\r\n'


def test_adv_crlf_inline_keep():
    c = 'x = 1\r\ny = 2\r\n'
    p = ec.plan_replace(c, 'x = 1', False)
    r, n, w = ec.apply_plan(c, p, 'x = 99')
    assert r == 'x = 99\r\ny = 2\r\n'


def test_adv_indent_diff_fails():
    c = 'f()\r\n  pass  \r\nend\r\n'
    p = ec.plan_replace(c, 'pass\n', False)
    assert p.get('mode') == 'fail'


def test_adv_rstrip_crlf_keep():
    c = 'f()\r\n  pass  \r\nend\r\n'
    p = ec.plan_replace(c, '  pass\n', False)
    r, n, w = ec.apply_plan(c, p, '  PASS')
    assert r == 'f()\r\n  PASS\r\nend\r\n'


def test_adv_cr_oldmac():
    c = 'one\rtwo\r'
    p = ec.plan_replace(c, 'two\n', False)
    r, n, w = ec.apply_plan(c, p, 'TWO\n')
    assert r == 'one\rTWO\r'


# ========== F1 模糊匹配（alpha 内核 + bravo 接线）==========

def test_f1_fuzzy_unique_hit():
    c = 'def foo():\n    compute_max(x, y)\n    return None\n'
    p = ec.plan_replace(c, 'compute_max(x, yy)\n    return None', False, threshold=0.90)
    assert p.get('mode') == 'fuzzy'
    r, n, w = ec.apply_plan(c, p, 'compute_max2(x, yy)\n    return None')
    assert 'compute_max2' in r and 'def foo():' in r


def test_f1_fuzzy_multi_candidate_fail():
    c = 'compute_max(x, y)\npad\ncompute_max(x, z)\n'
    p = ec.plan_replace(c, 'compute_max(x, w)\n', False, threshold=0.85)
    assert p.get('mode') == 'fail'


def test_f1_exact_priority():
    assert ec.plan_replace('abc\n', 'abc', False).get('mode') == 'exact'


def test_f1_threshold_gate():
    # 实测：'value_b=…' vs 'value_a=…' ratio=0.95（探针实证），故 0.90 放行；
    # 门控验证改用 ratio 低于阈值的场景：整行换掉大半（ratio≈0.6x）
    c = 'def handler_a(request, context, logger, cache):\n    return 200\n'
    p_loose = ec.plan_replace(c, 'def totally_different_name(alpha, beta):\n    return 500\n',
                              False, threshold=0.50)
    assert p_loose.get('mode') == 'fuzzy'
    p_strict = ec.plan_replace(c, 'def totally_different_name(alpha, beta):\n    return 500\n',
                               False, threshold=0.90)
    assert p_strict.get('mode') == 'fail'


def test_f1_fuzzy_false_conservative():
    _setup()
    try:
        f1 = os.path.join(_TD, 'f1.py')
        _w(f1, 'value_a = compute(x)\n')
        ctx = _Ctx()
        rt.handle({'path': f1, 'old_text': 'value_b = compute(x)\n',
                   'new_text': 'value_c = compute(x)\n', 'fuzzy': False,
                   'backup': False}, ctx)
        assert ctx.sent.get('ok') is False
        assert _r(f1) == 'value_a = compute(x)\n'
    finally:
        _teardown()


# ========== F2 新鲜度检测 ==========

def test_f2_external_change_warns():
    _setup()
    try:
        f2 = os.path.join(_TD, 'f2.txt')
        _w(f2, 'hello world\n')
        rg.should_serve_content(f2, 1, False, 't2')  # 模拟读侧登记
        _w(f2, 'hello world CHANGED\n')              # 外部改动
        fw = rg.freshness_warn(f2)
        assert fw is not None and '新鲜度' in fw
    finally:
        _teardown()


def test_f2_no_registration_silent():
    fw = rg.freshness_warn(os.path.join(_TD, 'never-read-%d.txt' % os.getpid()))
    assert fw is None


# ========== F3 多文件原子事务 ==========

def test_f3_atomic_fail_rolls_back_all():
    _setup()
    try:
        fa, fb = os.path.join(_TD, 'a.txt'), os.path.join(_TD, 'b.txt')
        _w(fa, 'AAA\n')
        _w(fb, 'BBB\n')
        ctx = _Ctx()
        rt.handle({'paths': [fa, fb], 'old_text': 'BB\n', 'new_text': 'XX\n',
                   'atomic': True, 'backup': False}, ctx)
        s = ctx.sent
        assert s.get('ok') is False and s.get('atomic') is True
        assert sorted(s.get('rolled_back', [])) == sorted([fa, fb])
        assert _r(fa) == 'AAA\n' and _r(fb) == 'BBB\n'  # 原字节恢复，无半成品
    finally:
        _teardown()


def test_f3_atomic_partial_fail_rolls_back():
    _setup()
    try:
        fa, fb = os.path.join(_TD, 'a.txt'), os.path.join(_TD, 'b.txt')
        _w(fa, 'P1\n')
        _w(fb, 'P2\n')
        ctx = _Ctx()
        rt.handle({'paths': [fa, fb], 'old_text': 'P', 'new_text': 'Q',
                   'atomic': True, 'backup': False}, ctx)
        assert ctx.sent.get('ok') is True
        assert _r(fa) == 'Q1\n' and _r(fb) == 'Q2\n'
        # 部分失败场景：fa 无目标 → 全回滚
        _w(fa, 'AAA\n')
        _w(fb, 'P2\n')
        rt.handle({'paths': [fa, fb], 'old_text': 'P', 'new_text': 'Q',
                   'atomic': True, 'backup': False}, ctx)
        assert ctx.sent.get('ok') is False
        assert _r(fa) == 'AAA\n' and _r(fb) == 'P2\n'
    finally:
        _teardown()


def test_f3_atomic_success_applies_all():
    _setup()
    try:
        fa, fb = os.path.join(_TD, 'a.txt'), os.path.join(_TD, 'b.txt')
        _w(fa, 'K1\n')
        _w(fb, 'K2\n')
        ctx = _Ctx()
        rt.handle({'paths': [fa, fb], 'old_text': 'K', 'new_text': 'Q',
                   'atomic': True, 'backup': False}, ctx)
        assert ctx.sent.get('ok') is True
        assert _r(fa) == 'Q1\n' and _r(fb) == 'Q2\n'
    finally:
        _teardown()


def test_f3_non_atomic_regression_ok_all_semantics():
    _setup()
    try:
        fa, fb = os.path.join(_TD, 'a.txt'), os.path.join(_TD, 'b.txt')
        _w(fa, 'K1\n')
        _w(fb, 'K2\n')
        ctx = _Ctx()
        rt.handle({'paths': [fa, fb], 'old_text': 'K', 'new_text': 'M',
                   'backup': False}, ctx)
        assert ctx.sent.get('ok') is True
        assert _r(fa) == 'M1\n' and _r(fb) == 'M2\n'
    finally:
        _teardown()


# ========== alpha _astsym 后端共存验证（replace_text symbol 动作）==========

def test_astsym_backend_via_replace_text_symbol_action():
    _setup()
    try:
        fs = os.path.join(_TD, 'sym.py')
        _w(fs, 'def alpha_fn():\n    return 1\n\n\ndef beta_fn():\n    return 2\n')
        ctx = _Ctx()
        rt.handle({'path': fs, 'symbol': {'name': 'alpha_fn',
                                          'new_code': 'def alpha_fn():\n    return 42'}}, ctx)
        sent = ctx.sent
        # symbol 分支经 ctx.send_json 或 send_error 均可回执，此处断言落盘结果
        out = _r(fs)
        assert 'return 42' in out and 'def beta_fn():' in out, (sent, out)
    finally:
        _teardown()
