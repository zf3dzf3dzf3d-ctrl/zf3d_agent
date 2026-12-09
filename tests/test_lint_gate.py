# -*- coding: utf-8 -*-
"""test_lint_gate.py —— auto_lint 反思语法门（四期 G2/G4 alpha）E2E 测试。

架构契约（本套件同时固化两层防线）：
- 【写前门·py】preflight（py fail-closed）/ _astsym（symbol new_code 校验）——破损 py 永不落盘，
  无论 lint_policy 是什么（preflight rejected / 语法损坏已拒绝落盘）。
- 【写后门·js】JS 无写前门（preflight 只检 py）→ G2 lint gate 是 JS 的唯一防线：
  warn=落盘+warning 告警；auto_rollback=落盘后发现破损→undo 恢复原字节+ok:false。
- lint 门自身故障（skip）永不拦截正常编辑。
"""
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'server'))

GOOD_PY = 'value = 1\n'
GOOD_JS = 'var x = 1;\n'
BAD_JS = 'function {(('  # node --check 必挂

_need_node = None


def _node_ok():
    global _need_node
    if _need_node is None:
        from tools.coding.backend import _lintcheck
        _need_node = bool(_lintcheck._probe_node())
    return _need_node


class _Ctx:
    project_dir = ROOT
    chat_id = 'test_lint'

    def __init__(self):
        self.json = None
        self.err = None

    def send_json(self, obj):
        self.json = obj

    def send_error(self, msg):
        self.err = str(msg)


def _handle(body):
    from tools.coding.backend.replace_text import handle
    ctx = _Ctx()
    handle(body, ctx)
    return ctx


def _mkfile(content, suffix='.py'):
    fd, path = tempfile.mkstemp(suffix=suffix, dir=ROOT)
    os.close(fd)
    with open(path, 'w', encoding='utf-8', newline='') as f:
        f.write(content)
    time.sleep(0.02)
    return path


def _rel(path):
    return os.path.relpath(path, ROOT)


def _read(path):
    with open(path, 'r', encoding='utf-8') as f:
        return f.read()


# ---------- 写前门契约：py 破损永不落盘（与 lint_policy 无关） ----------

def test_p1_sr_py_broken_blocked_before_write():
    """S/R 破损 py：preflight 写前拦截（fail-closed），文件字节不变。"""
    path = _mkfile(GOOD_PY)
    try:
        ctx = _handle({'old_text': 'value = 1', 'new_text': 'def broken(:\n    pass',
                       'path': _rel(path), 'backup': False, 'lint_policy': 'warn'})
        assert ctx.err is None and ctx.json['ok'] is False, ctx.json
        assert 'preflight rejected' in ctx.json.get('error', ''), ctx.json
        assert _read(path) == GOOD_PY
    finally:
        os.remove(path)


def test_p2_symbol_py_broken_blocked_by_astsym():
    """symbol 破损 new_code：_astsym 输入校验拒绝落盘（任何 policy）。"""
    path = _mkfile('def target():\n    return 1\n')
    try:
        ctx = _handle({'symbol': {'path': _rel(path), 'name': 'target',
                                  'new_code': 'def target(:\n    return 2\n'},
                       'lint_policy': 'warn'})
        assert ctx.err is None and ctx.json['ok'] is False, ctx.json
        assert '语法损坏' in ctx.json.get('message', ''), ctx.json
        assert _read(path) == 'def target():\n    return 1\n'
    finally:
        os.remove(path)


# ---------- 写后门·JS：G2 反思循环真实战场 ----------

def test_w1_sr_js_warn():
    """S/R 破损 JS + warn：写前门放行（只检py）→ 落盘成功 + path_warning 告警（二期F2既定字段）。"""
    if not _node_ok():
        print('SKIP: node unavailable')
        return
    path = _mkfile(GOOD_JS, suffix='.js')
    try:
        ctx = _handle({'old_text': 'var x = 1;', 'new_text': BAD_JS,
                       'path': _rel(path), 'backup': False, 'lint_policy': 'warn'})
        assert ctx.err is None and ctx.json['ok'] is True, (ctx.err, ctx.json)
        assert 'path_warning' in ctx.json and '语法' in ctx.json['path_warning'], ctx.json
        assert BAD_JS in _read(path)  # warn 不回滚，破损在盘上但已告警
    finally:
        os.remove(path)


def test_w2_sr_js_auto_rollback_restores_bytes():
    """S/R 破损 JS + auto_rollback：落盘后反思门拦截 → undo（备份恢复）原字节 + ok:false。"""
    if not _node_ok():
        print('SKIP: node unavailable')
        return
    path = _mkfile(GOOD_JS, suffix='.js')
    try:
        ctx = _handle({'old_text': 'var x = 1;', 'new_text': BAD_JS,
                       'path': _rel(path), 'backup': True, 'lint_policy': 'auto_rollback'})
        assert ctx.err is None, ctx.err
        assert ctx.json['ok'] is False and ctx.json.get('syntax_rollback') is True, ctx.json
        assert _read(path) == GOOD_JS  # 字节级恢复
    finally:
        os.remove(path)


def test_w3_sr_clean_js_no_warning():
    """S/R 正常 JS：lint 门 ok → 零告警零拦截。"""
    if not _node_ok():
        print('SKIP: node unavailable')
        return
    path = _mkfile(GOOD_JS, suffix='.js')
    try:
        ctx = _handle({'old_text': 'var x = 1;', 'new_text': 'var y = 2;',
                       'path': _rel(path), 'backup': False})
        assert ctx.err is None and ctx.json['ok'] is True, (ctx.err, ctx.json)
        assert 'warning' not in ctx.json, ctx.json
        assert _read(path) == 'var y = 2;\n'
    finally:
        os.remove(path)


def test_w4_udiff_js_auto_rollback():
    """udiff 通道破损 JS + auto_rollback：反思门回滚。"""
    if not _node_ok():
        print('SKIP: node unavailable')
        return
    path = _mkfile(GOOD_JS, suffix='.js')
    try:
        d = '@@ -1,1 +1,2 @@\n var x = 1;\n+function {(('
        ctx = _handle({'udiff': True, 'diff': d, 'path': _rel(path),
                       'backup': True, 'lint_policy': 'auto_rollback'})
        assert ctx.err is None, ctx.err
        assert ctx.json['ok'] is False and ctx.json.get('syntax_rollback') is True, ctx.json
        assert _read(path) == GOOD_JS
    finally:
        os.remove(path)


def test_w5_udiff_js_warn():
    """udiff 通道破损 JS + warn：落盘 + warning。"""
    if not _node_ok():
        print('SKIP: node unavailable')
        return
    path = _mkfile(GOOD_JS, suffix='.js')
    try:
        d = '@@ -1,1 +1,2 @@\n var x = 1;\n+function {(('
        ctx = _handle({'udiff': True, 'diff': d, 'path': _rel(path),
                       'backup': False, 'lint_policy': 'warn'})
        assert ctx.err is None and ctx.json['ok'] is True, (ctx.err, ctx.json)
        assert 'warning' in ctx.json, ctx.json
    finally:
        os.remove(path)


# ---------- symbol 分支 lint 门（ok 路径 + 门故障兜底） ----------

def test_w6_symbol_clean_no_warning():
    """symbol 正常新代码：零告警 + 内容落盘。"""
    path = _mkfile('def target():\n    return 1\n')
    try:
        ctx = _handle({'symbol': {'path': _rel(path), 'name': 'target',
                                  'new_code': 'def target():\n    return 42\n'}})
        assert ctx.err is None, ctx.err
        assert ctx.json['ok'] is True and 'warning' not in ctx.json, ctx.json
        assert 'return 42' in _read(path)
    finally:
        os.remove(path)


def test_w9_non_py_never_blocked():
    """非 py/js 文件（none）：任何策略下永不拦截、无 warning。"""
    path = _mkfile('hello world\n', suffix='.txt')
    try:
        ctx = _handle({'old_text': 'hello', 'new_text': 'garbage((',
                       'path': _rel(path), 'backup': False, 'lint_policy': 'auto_rollback'})
        assert ctx.err is None and ctx.json['ok'] is True, (ctx.err, ctx.json)
        assert 'warning' not in ctx.json, ctx.json
    finally:
        os.remove(path)


def test_w10_gate_failure_never_blocks():
    """语法门自身故障（mock 崩溃）→ 编辑照常成功（绝不因检查能力缺失拦截）。"""
    import tools.coding.backend._lintcheck as lc
    path = _mkfile(GOOD_PY)
    orig = lc.syntax_check
    try:
        lc.syntax_check = lambda *a, **k: (_ for _ in ()).throw(RuntimeError('mock boom'))
        ctx = _handle({'old_text': 'value = 1', 'new_text': 'value = 2',
                       'path': _rel(path), 'backup': False})
        assert ctx.err is None and ctx.json['ok'] is True, (ctx.err, ctx.json)
    finally:
        lc.syntax_check = orig
        os.remove(path)
