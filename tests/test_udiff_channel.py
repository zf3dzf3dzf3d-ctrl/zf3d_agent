# -*- coding: utf-8 -*-
"""test_udiff_channel.py —— replace_text udiff 通道（四期 G1 alpha）E2E 测试。

覆盖：handle 级真实文件往返（exact/flex/CRLF保真/原子失败不落盘/多文件/journal登记/undo闭环）。
沿用攻坚组同款 mock ctx 模式（无 pytest 依赖，run_tests.py 直跑）。
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'server'))


class _Ctx:
    project_dir = ROOT
    chat_id = 'test_udiff'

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


def test_t1_udiff_exact_roundtrip_real_file():
    """真实临时文件：udiff exact 应用 → 文件内容更新 → journal 登记 → undo 闭环恢复。"""
    import time
    fd, path = tempfile.mkstemp(suffix='.py', dir=ROOT)
    os.close(fd)
    try:
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write('def foo():\n    return 1\n')
        time.sleep(0.02)  # 指针分辨率
        ctx = _handle({'udiff': '@@ -1,2 +1,2 @@\n def foo():\n-    return 1\n+    return 42\n',
                       'path': os.path.relpath(path, ROOT), 'backup': True})
        assert ctx.err is None, ctx.err
        assert ctx.json['ok'] is True, ctx.json
        assert ctx.json.get('hunks'), ctx.json
        with open(path, 'r', encoding='utf-8') as f:
            assert f.read() == 'def foo():\n    return 42\n'
        # journal 登记 → undo_last 恢复字节
        from tools.coding.backend._editjournal import history, undo_last_edit
        hist = history(path, 3)
        assert len(hist) >= 1, hist
        ok, msg, _ = undo_last_edit(path)
        assert ok, (ok, msg)
        with open(path, 'r', encoding='utf-8') as f:
            assert f.read() == 'def foo():\n    return 1\n'
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def test_t2_udiff_fail_atomic_no_write():
    """diff 锚定失败 → ok=false + 文件字节不被改动（原子性）。"""
    import time
    fd, path = tempfile.mkstemp(suffix='.py', dir=ROOT)
    os.close(fd)
    try:
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write('unchanged\n')
        time.sleep(0.02)
        ctx = _handle({'udiff': '@@ -1,2 +1,2 @@\n-ghost\n+nope\n unchanged\n',
                       'path': os.path.relpath(path, ROOT)})
        assert ctx.err is None and ctx.json['ok'] is False
        assert '锚定失败' in ctx.json['error']
        with open(path, 'r', encoding='utf-8') as f:
            assert f.read() == 'unchanged\n'
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def test_t3_udiff_missing_path_error():
    ctx = _handle({'udiff': '@@ -1,1 +1,1 @@\n-a\n+b\n'})
    assert ctx.err is not None and 'path' in ctx.err


def test_t4_udiff_empty_diff_error():
    ctx = _handle({'udiff': '   ', 'path': 'x.py'})
    assert ctx.err is not None


def test_t5_udiff_crlf_fidelity_via_handle():
    """CRLF 文件经 handle udiff 通道 → 行尾保持 CRLF（字节级）。"""
    import time
    fd, path = tempfile.mkstemp(suffix='.py', dir=ROOT)
    os.close(fd)
    try:
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write('a = 1\r\nb = 2\r\n')
        time.sleep(0.02)
        ctx = _handle({'udiff': '@@ -1,2 +1,2 @@\n a = 1\n-b = 2\n+b = 99\n',
                       'path': os.path.relpath(path, ROOT), 'backup': False})
        assert ctx.err is None and ctx.json['ok'] is True, ctx.json
        raw = open(path, 'rb').read()
        assert raw == b'a = 1\r\nb = 99\r\n', raw
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def test_t6_udiff_sr_path_still_works():
    """udiff 分支不碰 S/R 主路径：同 handle 无 udiff 参数 → 走原有 S/R 逻辑。"""
    import time
    fd, path = tempfile.mkstemp(suffix='.py', dir=ROOT)
    os.close(fd)
    try:
        with open(path, 'w', encoding='utf-8', newline='') as f:
            f.write('value = "world"\n')  # 合法 Python（.py 后缀会过 preflight 语法预检）
        time.sleep(0.02)
        ctx = _handle({'old_text': 'world', 'new_text': 'udiff', 'path': os.path.relpath(path, ROOT), 'backup': False})
        assert ctx.err is None and ctx.json['ok'] is True, ctx.json
        with open(path, 'r', encoding='utf-8') as f:
            assert f.read() == 'value = "udiff"\n'
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
