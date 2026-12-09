# -*- coding: utf-8 -*-
"""编辑精度内核测试套件（2026-12-05 攻坚战 bravo）。

覆盖：S1 精确回归 / S2 CRLF 归一 / S3 行尾空白容差 / H hint_line 锚定与漂移 /
D difflib 与缩进诊断 / mixed 行尾不归一 / handle 全链路 P0 回归。
"""
import io
import os
import tempfile

# 兼容双跑法：pytest 可收集（conftest 规则）；无 pytest 环境用 tmp/bravo-run-tests.py 直跑
try:
    import pytest  # noqa: F401
except ImportError:
    pytest = None

from tools.coding.backend import _editcore as ec
from tools.coding.backend import replace_text as rt


class FakeCtx:
    """selftest 同款 fake handler。"""

    def __init__(self):
        self.sent = None
        self.error = None
        self.project_dir = ''

    def send_json(self, obj):
        self.sent = obj

    def send_error(self, msg):
        self.error = msg


def _mktmp():
    """项目内 tmp/ 临时目录（项目外 tempdir 会触发 P0#8 路径守卫，守卫行为属正确）。"""
    d = os.path.join(os.path.abspath('.'), 'tmp', 'editcore-test')
    os.makedirs(d, exist_ok=True)
    return d


def _call(payload):
    ctx = FakeCtx()
    rt.handle(payload, ctx)
    return ctx


# ---------- S1 精确匹配回归 ----------

def test_s1_exact_basic():
    content = 'def foo():\n    return 1\n'
    plan = ec.plan_replace(content, 'return 1', False)
    assert plan['mode'] == 'exact' and plan['count'] == 1
    res, n, warn = ec.apply_plan(content, plan, 'return 42')
    assert res == 'def foo():\n    return 42\n' and n == 1


def test_s1_exact_multi_no_all():
    plan = ec.plan_replace('a-b-a', 'a', False)
    assert plan['mode'] == 'fail' and '2 locations' in plan['error']


def test_s1_exact_multi_with_all():
    plan = ec.plan_replace('a-b-a', 'a', True)
    assert plan['mode'] == 'exact'
    res, n, _ = ec.apply_plan('a-b-a', plan, 'x')
    assert res == 'x-b-x' and n == 2


# ---------- S2 CRLF 归一 ----------

def test_s2_crlf_lf_style_oldtext():
    """纯 CRLF 文件 + LF 风格 old_text → 自动归一命中，文件保持 CRLF。"""
    content = 'line1\r\nline2\r\nline3\r\n'
    plan = ec.plan_replace(content, 'line2\n', False)
    assert plan['mode'] == 'crlf'
    res, n, warn = ec.apply_plan(content, plan, 'LINE2\n')
    assert res == 'line1\r\nLINE2\r\nline3\r\n'
    assert n == 1 and 'CRLF' in warn


def test_s2_mixed_tolerant_via_rstrip():
    """mixed 行尾不做归一（红线）：LF 风格 old 走 S3 行锚定容差替换，未触部分逐字节保持。"""
    content = 'line1\r\nline2\nline3\r\n'
    plan = ec.plan_replace(content, 'line3\n', False)
    assert plan['mode'] == 'rstrip'
    res, n, _ = ec.apply_plan(content, plan, 'LINE3\n')
    assert res == 'line1\r\nline2\nLINE3\n' and n == 1
    assert 'line1\r\n' in res and 'line2\n' in res  # 未触部分字节保持


def test_s2_crlf_file_via_handle_roundtrip():
    """handle 全链路：CRLF 文件编辑后仍是纯 CRLF（round-trip 不变量）。"""
    d = _mktmp()
    p = os.path.join(d, 'win.py')
    with open(p, 'w', encoding='utf-8', newline='') as f:
        f.write('def a():\r\n    x = 1\r\n    return x\r\n')
    ctx = _call({'path': p, 'old_text': '    x = 1\n', 'new_text': '    x = 2\n'})
    assert ctx.error is None and ctx.sent and ctx.sent.get('ok') is True, (ctx.error, ctx.sent)
    raw = open(p, 'rb').read()
    assert b'x = 2' in raw
    body = raw.decode('utf-8')
    assert b'\r\r\n' not in raw  # 写盘零翻译：不得出现双 CR（newline='' 修复的回归锚）
    assert '\r\n' in body and body.count('\r\n') == 3  # 行尾保持 CRLF
    assert body.count('\n') == body.count('\r\n')  # 无裸 LF


# ---------- S3 行尾空白容差 ----------

def test_s3_trailing_ws_tolerance():
    """行尾空格差异（AI 从渲染输出复制的高频坑）→ 按行锚定替换成功。"""
    content = 'def f():\n    x = 1   \n    return x\n'  # x=1 行尾有 3 空格
    plan = ec.plan_replace(content, '    x = 1\n    return x', False)
    assert plan['mode'] == 'rstrip'
    res, n, warn = ec.apply_plan(content, plan, '    x = 99\n    return x')
    assert res == 'def f():\n    x = 99\n    return x\n' and n == 1


def test_s3_indent_diff_never_autofix():
    """前导缩进差异绝不自动放行（红线）：多行块缩进错位 → 明确失败+缩进嫌疑精确诊断。"""
    content = 'def f():\n        deep = 1\n'  # 文件 8 空格
    plan = ec.plan_replace(content, 'def f():\n    deep = 1\n', False)  # old 4 空格多行块
    assert plan['mode'] == 'fail'
    assert '缩进' in plan['error'] and '第2行' in plan['error']


# ---------- H hint_line ----------

def test_h_hint_anchor_disambiguates():
    """两处同名片段（相距10行），hint_line 锚定窗口内唯一处替换。"""
    content = 'fill(x)\n' + 'pad\n' * 10 + 'fill(x)\n'
    plan = ec.plan_replace(content, 'fill(x)', False, hint_line=1)
    assert plan['mode'] == 'anchored'
    res, n, warn = ec.apply_plan(content, plan, 'FILL(x)')
    assert res == 'FILL(x)\n' + 'pad\n' * 10 + 'fill(x)\n'
    assert '锚定' in warn


def test_h_hint_multi_in_window():
    content = 'fill(x)\nfill(x)\n'
    plan = ec.plan_replace(content, 'fill(x)', False, hint_line=1)
    assert plan['mode'] == 'fail' and '仍有' in plan['error']


def test_p2_astsym_symbol_edit():
    """【P2二期 alpha】AST 符号级编辑：定位/歧义拒绝/语法安全门/缩进保持/删除。"""
    import os
    from tools.coding.backend import _astsym as asy
    f = os.path.join(os.path.dirname(__file__), '..', 'tmp', 'astsym-unit.py')
    src = ('import os\n\n\n'
           '@staticmethod\ndef helper(x):\n'
           '    y = x * 2\n'
           '    return y\n'
           '\n\n'
           'class A:\n'
           '    def only(self):\n'
           '        return 1\n')
    io.open(f, 'w', newline='', encoding='utf-8').write(src)
    # 装饰器整块替换
    ok, msg, detail = asy.replace_symbol(f, 'helper',
                                         '@staticmethod\ndef helper(x):\n    return x * 3\n')
    assert ok and 'x * 3' in io.open(f, encoding='utf-8').read(), msg
    # 类内方法替换+缩进保持
    ok2, msg2, _ = asy.replace_symbol(f, 'only', 'def only(self):\n    return 42\n')
    t = io.open(f, encoding='utf-8').read()
    assert ok2 and '        return 42' in t, msg2          # 缩进 8 列保持
    # 歧义/缺失/坏语法全部明确拒绝
    ok3, m3, _ = asy.replace_symbol(f, 'ghost', 'x = 1')
    assert not ok3 and '未找到' in m3
    before = io.open(f, encoding='utf-8').read()
    ok4, m4, _ = asy.replace_symbol(f, 'only', 'def only(self:\n    broken((((')
    assert not ok4 and '语法损坏' in m4 and io.open(f, encoding='utf-8').read() == before
    # 删除
    ok5, m5, _ = asy.replace_symbol(f, 'helper', '')
    assert ok5 and 'helper' not in io.open(f, encoding='utf-8').read()


def test_p2_editjournal_undo():
    """【P2二期 alpha】undo 编辑历史：撤销恢复原字节、二次撤销拒绝、readguard 指纹联动。"""
    import os
    from tools.coding.backend import replace_text as rt
    from tools.coding.backend import _editjournal as ej
    from tools.coding.backend import _readguard as rg
    import uuid
    f = os.path.join(os.path.dirname(__file__), '..', 'tmp', 'undo-unit-%s.py' % uuid.uuid4().hex[:8])
    orig = 'def calc(a, b):\n    return a + b\n'
    io.open(f, 'w', newline='', encoding='utf-8').write(orig)
    rg.forget_path(f)
    try:
        r, err, bk, warn, _srb = rt._replace_in_file(f, 'a + b', 'a * b', False, True, '.',
                                                      None, None, 0.90, None, 'warn')
        assert r == 1 and not err, (r, err)
        ok, msg, _ = ej.undo_last_edit(f)
        assert ok and io.open(f, encoding='utf-8').read() == orig, msg
        ok2, m2, _ = ej.undo_last_edit(f)
        assert not ok2  # 二次撤销如实拒绝（唯一文件名隔离 journal 残留，防并发/跨轮污染）
        ok3, m3, _ = ej.replace_symbol if False else (True, '', None)  # 占位防误删
    finally:
        try:
            os.remove(f)
        except OSError:
            pass


def test_p2_fuzzy_gate_indent_redline():
    """【P2二期 alpha】模糊层一期红线闸：缩进嫌疑绝不 fuzzy 改写（落 D 诊断）。"""
    content = 'def f():\n    return 1\n\n\ndef g():\n        return 2\n'
    plan = ec.plan_replace(content, 'def g():\n    return 2\n', False)
    # g 的 old（4空格）vs 内容（8空格）→ _indent_suspect 命中 → 不进 F 层 → D 诊断
    assert plan['mode'] == 'fail' and '缩进' in plan['error'], plan
    # 无缩进嫌疑的 typo 近缺失 → fuzzy 放行
    plan2 = ec.plan_replace(content, 'def f():\n    return 1+\n', False)
    assert plan2['mode'] == 'fuzzy', plan2



    """hint 指错位置但全文有命中 → 报漂移+真实行号，绝不误替换。"""
    content = 'fill(x)\n' + 'pad\n' * 20 + 'fill(x)\n'
    plan = ec.plan_replace(content, 'fill(x)', False, hint_line=10)
    assert plan['mode'] == 'fail'
    assert '漂移' in plan['error'] and '第1,22行' in plan['error']


# ---------- D 诊断 ----------

def test_d_zero_hit_similar_block():
    """【P2契约更新 2026-12-06 alpha】唯一高相似近缺失（typo）→ fuzzy 层放行替换；
    低于阈值 → 仍落 D 诊断 fail（最相似片段提示，绝不改写）。"""
    content = 'def alpha():\n    return compute(alpha)\n\ndef beta():\n    return compute(beta)\n'
    plan = ec.plan_replace(content, 'def beta():\n    return comput(beta)', False)
    assert plan['mode'] == 'fuzzy', plan          # P2: 唯一近似(≥0.90) → fuzzy 放行
    assert plan['ratio'] >= 0.9 and plan['span_ln'] == 4  # 块首行=第4行 def beta():
    res, n, warn = ec.apply_plan(content, plan, 'def beta():\n    return compute(beta)')
    assert n == 1 and 'def beta():\n    return compute(beta)' in res, res
    assert 'def alpha():' in res and res.count('def beta') == 1  # 其余区零扰动
    plan2 = ec.plan_replace(content, 'def beta():\n    return comput(beta)', False,
                            threshold=0.99)
    assert plan2['mode'] == 'fail' and '最相似片段' in plan2['error']  # 低阈命中→D诊断


def test_d_indent_suspect_single_line():
    content = 'CONFIG_TIMEOUT = 30\n'
    plan = ec.plan_replace(content, '    CONFIG_TIMEOUT = 30', False)
    assert plan['mode'] == 'fail'
    assert '缩进' in plan['error'] and '第1行' in plan['error']


# ---------- 编码 / handle P0 回归 ----------

def test_p0_zero_match_never_ok():
    """P0 回归（selftest 同款）：零匹配不得假成功。"""
    d = _mktmp()
    p = os.path.join(d, 'a.txt')
    with open(p, 'w', encoding='utf-8') as f:
        f.write('hello world')
    ctx = _call({'path': p, 'old_text': '不存在xyzq', 'new_text': 'y'})
    assert ctx.error or (ctx.sent or {}).get('ok') is not True


def test_handle_multi_match_error_not_ok():
    d = _mktmp()
    p = os.path.join(d, 'b.txt')
    with open(p, 'w', encoding='utf-8') as f:
        f.write('a-b-a')
    ctx = _call({'path': p, 'old_text': 'a', 'new_text': 'x'})
    assert (ctx.sent or {}).get('ok') is False
    assert '2 locations' in str(ctx.sent.get('error', '')) or ctx.error


def test_handle_success_payload_fields():
    d = _mktmp()
    p = os.path.join(d, 'c.txt')
    # 【alpha 反通报后加固】newline='' 写 LF 字节 + newline='' 读回断言字节级——杜绝通用换行模式洗白磁盘污染
    with open(p, 'w', encoding='utf-8', newline='') as f:
        f.write('one\ntwo\n')
    ctx = _call({'path': p, 'old_text': 'two', 'new_text': 'TWO'})
    sent = ctx.sent or {}
    assert sent.get('ok') is True and sent.get('replacements') == 1
    assert sent.get('backup_path')  # 默认有备份
    with open(p, 'rb') as f:
        assert f.read() == b'one\nTWO\n'  # LF 文件编辑后必须保持 LF（写盘零翻译）


def test_handle_hint_line_via_body():
    """hint_line 从 body 透传全链路：两处命中+行号锚 → 只改锚定处。"""
    d = _mktmp()
    p = os.path.join(d, 'd.txt')
    body_text = 'fill(x)\n' + 'x\n' * 10 + 'fill(x)\n'
    with open(p, 'w', encoding='utf-8', newline='') as f:
        f.write(body_text)
    ctx = _call({'path': p, 'old_text': 'fill(x)', 'new_text': 'FILL(x)', 'hint_line': 12})
    assert ctx.error is None and (ctx.sent or {}).get('ok') is True, (ctx.error, ctx.sent)
    expect = 'fill(x)\n' + 'x\n' * 10 + 'FILL(x)\n'  # 读写零翻译后行尾保持 LF（旧期望值系写侧翻译产物已废）
    with open(p, encoding='utf-8', newline='') as f:
        assert f.read() == expect


def test_roundtrip_preserves_nonreplaced_parts():
    """替换后未命中部分逐字节不变（无损编辑不变量）。"""
    content = 'α β γ\r\nkeep me  \r\nδ ε ζ\r\n'
    plan = ec.plan_replace(content, 'α β γ\n', False)
    res, n, _ = ec.apply_plan(content, plan, 'A B C\n')
    assert 'keep me  ' in res and 'δ ε ζ' in res
    assert res.endswith('ζ\r\n')
