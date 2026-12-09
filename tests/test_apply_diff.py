# -*- coding: utf-8 -*-
"""test_apply_diff.py —— unified diff 宽容应用内核测试（2026-12-06 编辑精度四期 alpha·G1）。

覆盖：解析（header剥离/空/损坏/多文件拒绝/\\ No newline 容忍）、
锚定四级（exact/exact@window/norm/fuzzy）、@@漂移自愈、多hunk offset累积、
CRLF保真、原子性（任一hunk失败整体失败）、真实Python文件语义级编辑（Aider场景模拟）。
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tools', 'coding', 'backend'))

from apply_diff import parse_udiff, apply_udiff, apply_udiff_text, DiffError


def test_parse_strips_headers():
    """git diff 全 header（diff --git/index/---/+++）被剥离，hunk 正常解析。"""
    d = ('diff --git a/foo.py b/foo.py\n'
         'index abc..def 100644\n'
         '--- a/foo.py\n'
         '+++ b/foo.py\n'
         '@@ -1,3 +1,3 @@\n'
         ' x\n'
         '-y\n'
         '+Y\n'
         ' z\n')
    hunks = parse_udiff(d)
    assert len(hunks) == 1
    h = hunks[0]
    assert h['old_start'] == 1 and h['old_count'] == 3
    assert h['new_start'] == 1 and h['new_count'] == 3
    assert [t for t, _, _ in h['lines']] == [' ', '-', '+', ' ']
    assert h['lines'][2][1] == 'Y'


def test_parse_empty_rejected():
    for bad in ('', '   ', '\n\n'):
        try:
            parse_udiff(bad)
            assert False, 'should raise: %r' % bad
        except DiffError as e:
            assert '为空' in str(e) or 'hunk' in str(e)


def test_parse_no_hunk_rejected():
    try:
        parse_udiff('--- a/f\n+++ b/f\nhello world\n')
        assert False, 'should raise'
    except DiffError as e:
        assert '@@' in str(e)


def test_parse_corrupt_line_rejected():
    try:
        parse_udiff('@@ -1,1 +1,1 @@\nthis line has no prefix marker\n')
        assert False, 'should raise'
    except DiffError as e:
        assert '损坏' in str(e)


def test_parse_multi_file_rejected():
    d = ('--- a/f1\n+++ b/f1\n@@ -1,1 +1,1 @@\n-x\n+y\n'
         '--- a/f2\n+++ b/f2\n@@ -1,1 +1,1 @@\n-a\n+b\n')
    try:
        parse_udiff(d)
        assert False, 'should raise'
    except DiffError as e:
        assert '多个文件' in str(e) or '分别' in str(e)


def test_parse_no_newline_marker_tolerated():
    d = '@@ -1,2 +1,2 @@\n-a\n+A\n b\n\\ No newline at end of file\n'
    hunks = parse_udiff(d)
    assert len(hunks) == 1 and len(hunks[0]['lines']) == 3


def test_apply_exact():
    content = 'def foo():\n    return 1\n\ndef bar():\n    return 2\n'
    d = '@@ -1,4 +1,4 @@\n def foo():\n-    return 1\n+    return 42\n \n def bar():\n     return 2\n'
    nc, rep = apply_udiff(content, d)
    assert nc == 'def foo():\n    return 42\n\ndef bar():\n    return 2\n'
    assert rep[0]['method'] == 'exact' and rep[0]['similarity'] == 1.0


def test_apply_drift_line_no_self_heal():
    """@@ 声明第1行，锚定区实际在第3-4行 —— 行号漂移由上下文锚定自愈（Aider 核心哲学）。"""
    content = 'a\nb\nc\nX\nY\n'
    d = '@@ -1,2 +1,2 @@\n-c\n+C2\n X\n Y\n'
    nc, rep = apply_udiff(content, d)
    assert nc == 'a\nb\nC2\nX\nY\n'
    assert rep[0]['at_line'] == 3  # 实际锚定位置，非 @@ 声明位置


def test_apply_crlf_fidelity():
    """纯 CRLF 文件 × LF 风格 diff → 输出保持 CRLF（行尾忠实红线）。"""
    content = 'def a():\r\n    pass\r\n'
    d = '@@ -1,2 +1,3 @@\n def a():\n+    x = 1\n     pass\n'
    nc, _ = apply_udiff(content, d)
    assert nc == 'def a():\r\n    x = 1\r\n    pass\r\n'
    assert '\r\n' in nc and nc.count('\r\n') == 3


def test_apply_multi_hunk_offset_accumulates():
    """两 hunk：hunk1 净增 1 行 → hunk2 的 @@ 中心自动 +offset（漂移补偿）。"""
    content = 'l1\nl2\nl3\nl4\nl5\nl6\nl7\nl8\n'
    d = ('@@ -1,2 +1,3 @@\n'
         ' l1\n'
         '+NEW1\n'
         ' l2\n'
         '@@ -4,2 +5,2 @@\n'
         ' l4\n'
         '-l5\n'
         '+L5x\n'
         ' l6\n')
    nc, rep = apply_udiff(content, d)
    assert nc == 'l1\nNEW1\nl2\nl3\nl4\nL5x\nl6\nl7\nl8\n', repr(nc)
    assert len(rep) == 2
    assert rep[0]['method'] == 'exact' and rep[1]['method'] == 'exact'


def test_apply_fuzzy_anchor():
    """锚定区有微小差异（行尾空白）→ norm 层兜住；不写文件级差异太大时 fuzzy 兜。"""
    # norm：行尾尾随空白差异
    content = 'def a():   \n    pass\n'
    d = '@@ -1,2 +1,2 @@\n def a():\n-    pass\n+    return 0\n'
    nc, rep = apply_udiff(content, d)
    assert nc == 'def a():   \n    return 0\n'
    assert rep[0]['method'] == 'norm'


def test_apply_fuzzy_similarity_layer():
    """flex 层：锚定区有轻微缩进差异 → -行 strip 全等 + context 半数一致放行（Aider flexible）。"""
    content = 'if True:\n        x = 1\n        y = 2\n'
    d = '@@ -1,3 +1,3 @@\n if True:\n    x = 1\n-    y = 2\n+    y = 3\n'
    nc, rep = apply_udiff(content, d)
    # 缩进差异（8空格 vs 4空格）→ flex 层命中（-行 strip 后全等，context 行 strip 后全等）
    assert 'y = 3' in nc, repr(nc)
    assert rep[0]['method'] == 'flex', rep
    # context 行保留文件原行（最小干预：8 空格缩进不被改写）
    assert '        x = 1' in nc, repr(nc)


def test_apply_fail_below_threshold():
    """锚定区面目全非 → 抛 DiffError（原子性，绝不硬套）。"""
    content = 'totally\nunrelated\ncontent\n'
    d = '@@ -1,3 +1,3 @@\n def foo():\n-    return 1\n+    return 2\n     pass\n'
    try:
        apply_udiff(content, d)
        assert False, 'should raise'
    except DiffError as e:
        assert '锚定失败' in str(e) and '相似度' in str(e)


def test_apply_multi_hunk_atomic_fail():
    """hunk1 可锚定、hunk2 失败 → 整体抛错（无部分应用产物泄漏语义：纯函数无副作用）。"""
    content = 'a\nb\nkeep\n'
    d = ('@@ -1,2 +1,2 @@\n-a\n+A\n b\n'
         '@@ -3,1 +3,1 @@\n-ghost_line_that_never_exists\n+zzz\n')
    try:
        apply_udiff(content, d)
        assert False, 'should raise'
    except DiffError as e:
        assert 'hunk 2/2' in str(e)


def test_apply_window_disambiguation():
    """同锚定序列出现 2 次 → 多命中回退 @@ 窗口消歧，选距声明行最近窗口内的命中。"""
    content = 'x\ny\nz\nMID\nx\ny\nz\n'
    d = '@@ -5,3 +5,3 @@\n x\n-y\n+Y2\n z\n'
    nc, rep = apply_udiff(content, d)
    # 两个候选窗口（1-3 / 5-7），@@ 声明第5行 → 窗口中心偏后，应命中第二个
    assert nc.count('Y2') == 1 and nc.split('\n')[5] == 'Y2', repr(nc)
    assert rep[0]['method'] == 'exact@window'


def test_apply_pure_insert_and_delete():
    content = 'one\nthree\n'
    d_ins = '@@ -1,1 +1,2 @@\n one\n+two\n'
    nc1, _ = apply_udiff(content, d_ins)
    assert nc1 == 'one\ntwo\nthree\n'
    d_del = '@@ -1,2 +1,1 @@\n one\n-two\n three\n' if False else '@@ -1,3 +1,2 @@\n one\n-two\n three\n'
    nc2, _ = apply_udiff(nc1, d_del)
    assert nc2 == 'one\nthree\n'


def test_apply_real_python_semantic_edit():
    """Aider 场景模拟：模型对真实 py 文件给 git diff（含函数上下文），宽容应用后文件仍是合法 Python。"""
    real = ('import os\n\n\ndef compute(a, b):\n'
            '    """Sum two numbers."""\n'
            '    total = a + b\n'
            '    return total\n\n\ndef main():\n'
            '    print(compute(1, 2))\n\n\n'
            'if __name__ == "__main__":\n    main()\n')
    d = ('@@ -4,6 +4,7 @@\n'
         ' def compute(a, b):\n'
         '     """Sum two numbers."""\n'
         '     total = a + b\n'
         '+    if total < 0:\n'
         '+        total = 0\n'
         '     return total\n')
    nc, rep = apply_udiff(real, d)
    import ast
    ast.parse(nc)  # 语义级验证：应用后仍是合法 Python
    assert 'total = 0' in nc and 'return total' in nc
    assert rep[0]['method'] == 'exact'
    # 行尾无变化（输入 LF → 输出 LF）
    assert '\r' not in nc


def test_apply_convenience_wrapper():
    content = 'a\nb\n'
    d = '@@ -1,2 +1,2 @@\n-a\n+A\n b\n'
    assert apply_udiff_text(content, d) == 'A\nb\n'
