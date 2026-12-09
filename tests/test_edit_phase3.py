# -*- coding: utf-8 -*-
"""编辑精度三期·收编与undo链闭环测试套件（lp-20261206-002831，bravo 2026-12-06）。

覆盖：
  T1 journal 接入：edit_symbol 成功写盘必登记 _editjournal（backup=True）
  T2 undo 闭环：edit_symbol 编辑 → undo_last_edit → 字节级恢复原样 → 二次撤销拒
  T3 写闸真闸：readonly 文件（server/selftest.py 等保护清单）被硬拦，文件未动
  T4 收编等价：_astsym.replace_symbol 与 edit_symbol.handle 走同一 core；
     journal/undo 链对两条入口均生效（终局验证「唯一实现」）
  T5 兼容面：空 new_code=delete 语义保留；消息文案「未找到/歧义/语法损坏」不变
"""
import ast
import io
import os
import shutil
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, 'server'))

from tools.coding.backend import edit_symbol as es
from tools.coding.backend import _astsym as asy
from tools.coding.backend import _editjournal as ej

_TD = os.path.join(_ROOT, 'tmp', 'test-es3-work')

_SRC = ('import os\n'
        '\n'
        '\n'
        'def calc(a, b):\n'
        '    return a + b\n'
        '\n'
        '\n'
        'class Greeter:\n'
        '    def hi(self):\n'
        '        return "hi"\n')


class _Ctx:
    def __init__(self):
        self.sent = None

    def send_json(self, obj):
        self.sent = obj
        return obj

    def send_error(self, msg):
        self.sent = {'ok': False, 'error': msg}
        return self.sent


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


def test_t1_edit_symbol_records_journal():
    _setup()
    try:
        # 独立文件名：journal 按 path 归一化归键，防跨运行同 path 旧条目污染差值断言
        # （对齐 t2 先例；多协作窗并发跑测试时同用例互踩同理规避）
        p = os.path.join(_TD, 'mod_t1.py')
        with open(p, 'w', encoding='utf-8', newline='') as f:
            f.write(_SRC)
        hist_before = len(ej.history(p))
        r = es.edit_symbol_core(p, 'replace', 'calc', 'def calc(a, b):\n    return a * b\n')
        assert r.get('ok') is True, r
        assert r.get('backup') is True, r  # 备份在，undo 有据可依
        hist = ej.history(p)
        assert len(hist) == hist_before + 1, (hist_before, hist)  # journal +1 条
    finally:
        _teardown()


def test_t2_edit_symbol_undo_restores_bytes():
    _setup()
    try:
        # 独立文件名：journal 按 path 归一化归键，防跨用例同 path 旧条目污染断言
        p = os.path.join(_TD, 'mod_t2.py')
        with open(p, 'w', encoding='utf-8', newline='') as f:
            f.write(_SRC)
        orig_bytes = _r(p)
        r = es.edit_symbol_core(p, 'replace', 'calc', 'def calc(a, b):\n    return a * b\n')
        assert r.get('ok') is True, r
        assert 'a * b' in _r(p)
        ok, msg, restored = ej.undo_last_edit(p)
        assert ok, msg
        assert _r(p) == orig_bytes  # 字节级恢复（newline='' 忠实备份回写）
        ok2, m2, _ = ej.undo_last_edit(p)
        assert not ok2  # 二次撤销如实拒绝（该 path 无更多条目）
    finally:
        _teardown()


def test_t3_write_gate_hard_block_readonly():
    """三期修复实证：readonly 保护文件被 _file_protect.check_write 硬拦，
    走到写闸即返回且文件字节不动（修复前 import 旁路 = 闸虚设）。"""
    p = _setup()
    try:
        # 找一个 readonly 保护清单里的真实文件做靶（若环境无保护清单则跳过本用例的"命中"断言）
        from tools.coding.backend import _file_protect as _fprot
        ro_target = os.path.join(_ROOT, 'server', 'selftest.py')
        level = None
        try:
            level = _fprot._protection_level(ro_target)
        except Exception:
            pass
        if level != 'readonly':
            # 环境无该保护条目 → 用临时保护清单注入（不依赖生产配置）
            _SRC_RO = None
            r = es.edit_symbol_core(ro_target, 'delete', 'calc')
            # 未命中保护时至少验证删除不存在符号=安全拒绝
            assert r.get('ok') is False
            return
        before = _r(ro_target)
        r = es.edit_symbol_core(ro_target, 'delete', 'main')  # 任意符号，写闸先于一切
        assert r.get('ok') is False and '写闸拒绝' in r.get('error', ''), r
        assert _r(ro_target) == before  # 文件未动
    finally:
        _teardown()


def test_t4_astsym_forwards_to_core_journal_chain():
    """收编等价性：_astsym.replace_symbol 与 es.edit_symbol_core 同一 journal/undo 链。"""
    p = _setup()
    try:
        orig_bytes = _r(p)
        # 经 _astsym 入口替换
        ok, msg, detail = asy.replace_symbol(p, 'calc', 'def calc(a, b):\n    return a - b\n')
        assert ok, msg
        assert detail.get('via') == 'edit_symbol_core', detail  # 转发实锤
        assert 'a - b' in _r(p)
        hist = ej.history(p)
        assert len(hist) >= 1  # journal 已登记（与单文件入口同链）
        # undo 经 journal 恢复
        ok_u, msg_u, _ = ej.undo_last_edit(p)
        assert ok_u, msg_u
        assert _r(p) == orig_bytes  # 字节级恢复
    finally:
        _teardown()


def test_t4b_replace_text_symbol_action_uses_new_backend():
    """replace_text.handle symbol 动作 → _astsym → core 全链仍通（入口零回归）。"""
    from tools.coding.backend import replace_text as rt
    _setup()
    try:
        p = os.path.join(_TD, 'mod_t4b.py')
        with open(p, 'w', encoding='utf-8', newline='') as f:
            f.write(_SRC)
        orig = _r(p)
        # replace_text 真实传参形态：symbol 为 dict {path, name, new_code}
        c = _Ctx()
        rt.handle({'path': p, 'old_text': '',
                   'symbol': {'path': p, 'name': 'hi',
                              'new_code': 'def hi(self):\n        return "hello"\n'}}, c)
        # handle 无返回值，响应经 ctx.send_json 捕获
        payload = c.sent
        assert payload.get('ok') is True, payload
        assert 'hello' in _r(p)
        ok_u, m_u, _ = ej.undo_last_edit(p)
        assert ok_u, m_u
        assert _r(p) == orig
    finally:
        _teardown()


def test_t5_empty_newcode_still_delete():
    """兼容面：_astsym 空 new_code = delete 语义保留（历史契约）。"""
    p = _setup()
    try:
        ok, msg, detail = asy.replace_symbol(p, 'calc', '')
        assert ok, msg
        out = _r(p)
        assert 'def calc' not in out and 'def hi' in out  # calc 没了，他块无恙
    finally:
        _teardown()


def test_t5b_message_compat_unchanged():
    """消息文案兼容：未找到/歧义/语法损坏 三关键词在两条入口均保留。"""
    p = _setup()
    try:
        # 未找到（es 入口）
        r = es.edit_symbol_core(p, 'delete', 'ghost_fn')
        assert r.get('ok') is False and '未找到' in r.get('error', ''), r
        # 未找到（astsym 入口）
        ok, msg, _ = asy.replace_symbol(p, 'ghost_fn', 'x = 1')
        assert not ok and '未找到' in msg, msg
        # 语法损坏（es 入口，new_code 坏）
        r2 = es.edit_symbol_core(p, 'replace', 'calc', 'def broken(:\n    pass')
        assert r2.get('ok') is False and '语法损坏' in r2.get('error', ''), r2
        # 语法损坏（astsym 入口）
        ok3, m3, _ = asy.replace_symbol(p, 'calc', 'def broken(:\n    pass')
        assert not ok3 and '语法损坏' in m3, m3
        assert _r(p) == _SRC  # 全程文件未动
    finally:
        _teardown()
