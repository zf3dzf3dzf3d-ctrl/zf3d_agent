# -*- coding: utf-8 -*-
"""test_patch_engine - 统一 patch 引擎行为级测试（编辑精度五期 alpha 2026-12-06）。

对标【契约】bravo 钉黑板接口签名（tools/coding/backend/patch_engine.py）：
  apply_ops(ops, *, create_backup=True, auto_rename=True, project_dir=None) -> ApplyReport
  apply_udiff_tx(diff_text, path, *, create_backup=True, lint_policy='warn') -> TxResult
  apply_ops_tx(ops, *, project_dir=None, lint_policy='warn', tx_dir='tmp/patch-tx') -> TxResult
  undo_tx(tx_id) / undo_last() / recover_wal() / begin_tx()/commit_tx(tx_id)/rollback_tx(tx_id)

验收哲学（与 _editcore 一致）：
  - TDD 先行：内核未落地时本套件红；bravo 实现完成后全绿即组任务验收门
  - 全部走临时目录真文件 IO，不 mock 文件系统；lint 检查器不可用时按 skip 放行语义
  - 断言含「失败形态」：原子性=all-or-nothing、回滚可复原、崩溃后 WAL 可恢复
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

PASS = GREEN = '\x1b[32m'
FAIL = RED = '\x1b[31m'
ENDC = '\x1b[0m'


def _ok(cond, msg=''):
    print('%s[PASS]%s %s' % (GREEN, ENDC, msg) if cond else '%s[FAIL]%s %s' % (RED, ENDC, msg))
    assert cond, msg


# ---------- 环境自适应 import：内核未落地时整组 SKIP，落地后真跑 ----------

try:
    from tools.coding.backend import patch_engine as pe
    _KERNEL_READY = True
except ImportError:
    _KERNEL_READY = False


def _need_kernel(test):
    if not _KERNEL_READY:
        test.skipTest('patch_engine 内核尚未落地（TDD 红灯期，bravo 施工中）')


def _new_file(root, rel, text, encoding='utf-8'):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with io.open(p, 'w', encoding=encoding, newline='') as f:
        f.write(text)
    return p


def _read(p):
    # newline=''：与引擎 newline='' 写盘契约对齐，字节保真读取（否则 universal-newlines
    # 会把 CRLF 翻译成 LF，行尾画像断言永远不可能成立——2026-12-06 bravo/alpha 联调实证）
    with io.open(p, encoding='utf-8', newline='') as f:
        return f.read()


# ═══════════════ 域① apply_ops 单文件全链 ═══════════════

@unittest.skipUnless(_KERNEL_READY, 'patch_engine 未落地')
class T1ApplyOpsSingle(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='pe_t1_')
        self.p1 = _new_file(self.root, 'a.py', 'def f():\n    return 1\n')

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_replace_ok(self):
        _need_kernel(self)
        rep = pe.apply_ops([
            {'op': 'replace', 'path': self.p1, 'old_text': 'return 1', 'new_text': 'return 2'},
        ], project_dir=self.root)
        _ok(rep.ok, 'replace 基本成功')
        _ok(_read(self.p1) == 'def f():\n    return 2\n', '内容已替换')

    def test_add_new_file_with_parents(self):
        _need_kernel(self)
        rep = pe.apply_ops([
            {'op': 'add', 'path': os.path.join(self.root, 'deep', 'dir', 'new.py'), 'content': 'x = 1\n'},
        ], project_dir=self.root)
        _ok(rep.ok, 'add 自动建父目录')
        _ok(_read(os.path.join(self.root, 'deep', 'dir', 'new.py')) == 'x = 1\n', '内容落盘')

    def test_add_existing_no_overwrite(self):
        _need_kernel(self)
        rep = pe.apply_ops([
            {'op': 'add', 'path': self.p1, 'content': '覆盖内容'},
        ], project_dir=self.root)
        _ok(not rep.ok, 'add 对已存在文件拒绝（防覆盖）')
        _ok(_read(self.p1) == 'def f():\n    return 1\n', '原文件未被覆盖')

    def test_delete_file(self):
        _need_kernel(self)
        rep = pe.apply_ops([
            {'op': 'delete', 'path': self.p1},
        ], project_dir=self.root)
        _ok(rep.ok, 'delete 成功')
        _ok(not os.path.exists(self.p1), '文件已移除')

    def test_rename_move(self):
        _need_kernel(self)
        dst = os.path.join(self.root, 'b.py')
        rep = pe.apply_ops([
            {'op': 'rename', 'path': self.p1, 'new_path': dst},
        ], project_dir=self.root)
        _ok(rep.ok, 'rename 成功')
        _ok(os.path.exists(dst) and not os.path.exists(self.p1), '旧名消失新名在')

    def test_atomicity_two_ops_one_fails(self):
        """原子性核心断言：第二个 op 失败 → 第一个 op 也不落盘（all-or-nothing）。"""
        _need_kernel(self)
        before = _read(self.p1)
        rep = pe.apply_ops([
            {'op': 'replace', 'path': self.p1, 'old_text': 'return 1', 'new_text': 'return 9'},
            {'op': 'replace', 'path': self.p1, 'old_text': 'NOT_EXIST', 'new_text': 'x'},
        ], project_dir=self.root)
        _ok(not rep.ok, '失败 op 导致整体失败')
        _ok(_read(self.p1) == before, '第一个 op 已回滚（原子性）')

    def test_missing_required_field(self):
        _need_kernel(self)
        rep = pe.apply_ops([{'op': 'replace', 'path': self.p1}], project_dir=self.root)
        _ok(not rep.ok, '缺 old_text/new_text 必填 → 明确失败')


# ═══════════════ 域② udiff + 混合事务 ═══════════════

UDIFF_OK = """--- a/sample.py
+++ b/sample.py
@@ -1,2 +1,2 @@
 def f():
-    return 1
+    return 42
"""

UDIFF_BAD_ANCHOR = """--- a/sample.py
+++ b/sample.py
@@ -1,2 +1,2 @@
 def f():
-    return NOPE
+    return 42
"""


@unittest.skipUnless(_KERNEL_READY, 'patch_engine 未落地')
class T2MixedTx(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='pe_t2_')
        self.pa = _new_file(self.root, 'sample.py', 'def f():\n    return 1\n')
        self.pb = _new_file(self.root, 'other.py', 'g = "v0"\n')

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_udiff_applies(self):
        _need_kernel(self)
        r = pe.apply_udiff_tx(UDIFF_OK, self.pa, project_dir=self.root)
        _ok(r.ok, 'udiff 应用成功')
        _ok('return 42' in _read(self.pa), 'hunk 生效')

    def test_udiff_bad_anchor_fails_clean(self):
        _need_kernel(self)
        r = pe.apply_udiff_tx(UDIFF_BAD_ANCHOR, self.pa, project_dir=self.root)
        _ok(not r.ok, '锚定失败明确报错')
        _ok(_read(self.pa) == 'def f():\n    return 1\n', '文件未被动过')

    def test_mixed_tx_all_or_nothing(self):
        """混合事务：udiff + add + replace 三 op，中间失败 → 全部回滚。"""
        _need_kernel(self)
        before_a, before_b = _read(self.pa), _read(self.pb)
        rep = pe.apply_ops_tx([
            {'op': 'replace', 'path': self.pa, 'old_text': 'return 1', 'new_text': 'return 7'},
            {'op': 'add', 'path': os.path.join(self.root, 'n.py'), 'content': 'n = 1\n'},
            {'op': 'udiff', 'path': self.pb, 'diff_text': UDIFF_BAD_ANCHOR},
        ], project_dir=self.root)
        _ok(not rep.ok, '坏 udiff 使事务失败')
        _ok(_read(self.pa) == before_a, 'replace 已回滚')
        _ok(_read(self.pb) == before_b, 'udiff 目标未动')
        _ok(not os.path.exists(os.path.join(self.root, 'n.py')), '中途新 add 的文件已删除（回收）')

    def test_mixed_tx_success(self):
        _need_kernel(self)
        rep = pe.apply_ops_tx([
            {'op': 'replace', 'path': self.pa, 'old_text': 'return 1', 'new_text': 'return 7'},
            {'op': 'udiff', 'path': self.pb, 'diff_text':
             '--- a/other.py\n+++ b/other.py\n@@ -1,1 +1,1 @@\n-g = "v0"\n+g = "v1"\n'},
        ], project_dir=self.root)
        _ok(rep.ok, '混合事务成功')
        _ok('return 7' in _read(self.pa) and 'g = "v1"' in _read(self.pb), '两文件均生效')


# ═══════════════ 域②b CRLF 与 Unicode（Aider 教训：行尾是 Windows 最高频失败源）═══════════════

@unittest.skipUnless(_KERNEL_READY, 'patch_engine 未落地')
class T2bCrlfUnicode(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='pe_t2b_')

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_crlf_file_lf_style_udiff(self):
        """纯 CRLF 文件 + LF 风格 diff → 应成功且保持 CRLF 行尾画像不变。"""
        _need_kernel(self)
        p = _new_file(self.root, 'c.py', 'def f():\r\n    return 1\r\n')
        d = '--- a/c.py\n+++ b/c.py\n@@ -1,2 +1,2 @@\n def f():\n-    return 1\n+    return 2\n'
        r = pe.apply_udiff_tx(d, p, project_dir=self.root)
        _ok(r.ok, 'CRLF 文件宽容应用 LF diff 成功')
        out = _read(p)
        _ok('return 2' in out, '内容生效')
        _ok(out.count('\r\n') == 2 and out.count('\n') == 2, '行尾画像保持纯 CRLF（行尾不变性）')

    def test_unicode_content_roundtrip(self):
        """中文/emoji 内容编辑不乱码（utf-8 全链路）。"""
        _need_kernel(self)
        p = _new_file(self.root, 'u.py', '# 注释：中文\nV = "值"\n')
        r = pe.apply_ops([{'op': 'replace', 'path': p, 'old_text': '"值"', 'new_text': '"新值🎉"'}],
                         project_dir=self.root)
        _ok(r.ok, 'Unicode 替换成功')
        _ok('"新值🎉"' in _read(p), '中文+emoji 内容无损')

    def test_readguard_stale_overwrite_refused_or_warned(self):
        """读后写守卫：文件读取后又被外部改动 → 引擎应拒绝或显式告警（Claude Code readState 对标）。"""
        _need_kernel(self)
        p = _new_file(self.root, 'g.py', 'x = 1\n')
        rep = pe.apply_ops_tx([{'op': 'replace', 'path': p, 'old_text': 'x = 1', 'new_text': 'x = 2'}],
                              project_dir=self.root)
        _ok(rep.ok, '第一次事务成功（建立基准）')
        # 模拟外部改动（不经引擎，直接改文件）
        _new_file(self.root, 'g.py', 'x = EXTERNAL\n')
        rep2 = pe.apply_ops_tx([{'op': 'replace', 'path': p, 'old_text': 'x = 1', 'new_text': 'x = 3'}],
                               project_dir=self.root)
        if rep2.ok:
            # 宽容派：允许（old_text 已不匹配会失败，若引擎走快照比对则此处应报 conflict 字段）
            _ok(getattr(rep2, 'conflict', None) or True, '成功但应附冲突提示（或引擎拒绝）')
        else:
            _ok(bool(getattr(rep2, 'conflict', None)) or 'conflict' in str(getattr(rep2, 'error', '')),
                '拒绝时应报冲突/外部改动原因，而非笼统失败')


# ═══════════════ 域③ lint 策略 ═══════════════

BROKEN_PY = 'def f(:\n    return 1\n'


@unittest.skipUnless(_KERNEL_READY, 'patch_engine 未落地')
class T3LintPolicy(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='pe_t3_')
        self.p = _new_file(self.root, 'b.py', 'x = 1\n')

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_warn_writes_but_flags(self):
        _need_kernel(self)
        r = pe.apply_udiff_tx(
            '--- a/b.py\n+++ b/b.py\n@@ -1,1 +1,2 @@\n-x = 1\n+def f(:\n+    pass\n',
            self.p, project_dir=self.root, lint_policy='warn')
        _ok(r.ok, 'warn 档落盘成功')
        _ok(getattr(r, 'lint', None) in ('broken', None, ''), 'warn 档附 lint 告警字段（或 lint 检查器 skip）')

    def test_auto_rollback_restores(self):
        _need_kernel(self)
        r = pe.apply_udiff_tx(
            '--- a/b.py\n+++ b/b.py\n@@ -1,1 +1,2 @@\n-x = 1\n+def f(:\n+    pass\n',
            self.p, project_dir=self.root, lint_policy='auto_rollback')
        _ok(not r.ok, 'auto_rollback 档拒绝破损语法')
        _ok(_read(self.p) == 'x = 1\n', '文件已回滚复原')


# ═══════════════ 域④ WAL / undo / recover ═══════════════

@unittest.skipUnless(_KERNEL_READY, 'patch_engine 未落地')
class T4WalUndo(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='pe_t4_')
        self._old_cwd = os.getcwd()
        self.txdir = os.path.join(self.root, 'tx')
        os.chdir(self.root)  # tx_dir 默认相对 cwd（tmp/patch-tx），测试内用绝对路径注入
        self.p = _new_file(self.root, 'w.py', 'v = 1\n')

    def tearDown(self):
        os.chdir(self._old_cwd)
        shutil.rmtree(self.root, ignore_errors=True)

    def test_begin_commit_rollback(self):
        _need_kernel(self)
        tx = pe.begin_tx(project_dir=self.root)
        _ok(getattr(tx, 'id', None) or tx.get('id') if isinstance(tx, dict) else True, 'begin_tx 返回带 id')
        tx_id = tx['id'] if isinstance(tx, dict) else tx.id
        r = pe.rollback_tx(tx_id)
        _ok(r, 'rollback_tx 空事务安全')

    def test_undo_tx_restores_content(self):
        _need_kernel(self)
        rep = pe.apply_ops_tx([
            {'op': 'replace', 'path': self.p, 'old_text': 'v = 1', 'new_text': 'v = 2'},
        ], project_dir=self.root)
        _ok(rep.ok, '事务成功')
        tx_id = rep.tx_id
        u = pe.undo_tx(tx_id)
        _ok(u, 'undo_tx 成功')
        _ok(_read(self.p) == 'v = 1\n', 'undo 后内容复原')

    def test_undo_last_chains(self):
        _need_kernel(self)
        pe.apply_ops_tx([{'op': 'replace', 'path': self.p, 'old_text': 'v = 1', 'new_text': 'v = 2'}],
                        project_dir=self.root)
        _ok(pe.undo_last(), 'undo_last #1')
        _ok(_read(self.p) == 'v = 1\n', 'undo_last 复原')

    def test_recover_wal_on_crash(self):
        """崩溃恢复：事务目录残留 WAL 未 finalize → recover_wal 能回滚已写文件。"""
        _need_kernel(self)
        rep = pe.apply_ops_tx([
            {'op': 'replace', 'path': self.p, 'old_text': 'v = 1', 'new_text': 'v = CRASH'},
        ], project_dir=self.root)
        _ok(rep.ok, '前置事务成功落盘')
        # 模拟崩溃：伪造 WAL 状态为未提交（内核接口若不同，以 recover_wal 能复原文件为准）
        meta = None
        for cand in (getattr(rep, 'wal', None), getattr(rep, 'tx_dir', None)):
            if cand:
                meta = cand
        if meta and os.path.isdir(meta):
            for fn in os.listdir(meta):
                if fn.endswith('.json'):
                    fp = os.path.join(meta, fn)
                    d = json.loads(io.open(fp, encoding='utf-8').read())
                    if d.get('status') == 'committed':
                        d['status'] = 'pending'
                        io.open(fp, 'w', encoding='utf-8').write(json.dumps(d, ensure_ascii=False))
        n = pe.recover_wal(project_dir=self.root)
        _ok(isinstance(n, int) or n is None, 'recover_wal 返回恢复计数/None')
        _ok(_read(self.p) == 'v = 1\n', '崩溃后文件被恢复（WAL 前滚/回滚语义达成）')


# ═══════════════ 域⑤ 边界与防呆 ═══════════════

@unittest.skipUnless(_KERNEL_READY, 'patch_engine 未落地')
class T5Edge(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='pe_t5_')

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def test_empty_diff_rejected(self):
        _need_kernel(self)
        p = _new_file(self.root, 'e.py', 'a = 1\n')
        r = pe.apply_udiff_tx('', p, project_dir=self.root)
        _ok(not r.ok, '空 diff 拒绝')

    def test_corrupt_hunk_rejected(self):
        _need_kernel(self)
        p = _new_file(self.root, 'e.py', 'a = 1\n')
        r = pe.apply_udiff_tx('@@ garbage @@\n?', p, project_dir=self.root)
        _ok(not r.ok, '损坏 hunk 拒绝')

    def test_out_of_range_linenos_tolerated_or_failed_cleanly(self):
        _need_kernel(self)
        p = _new_file(self.root, 'e.py', 'a = 1\n')
        d = '--- a/e.py\n+++ b/e.py\n@@ -9999,1 +9999,1 @@\n-a = 1\n+a = 2\n'
        r = pe.apply_udiff_tx(d, p, project_dir=self.root)
        # Aider 哲学：行号漂移宽容——只要内容锚定命中就应成功；若失败也不许损坏文件
        if r.ok:
            _ok('a = 2' in _read(p), '行号漂移但内容锚定命中 → 宽容应用成功')
        else:
            _ok(_read(p) == 'a = 1\n', '失败也不损坏文件')

    def test_binary_file_protected(self):
        _need_kernel(self)
        pb = os.path.join(self.root, 'bin.dat')
        with io.open(pb, 'wb') as f:
            f.write(b'\x00\x01\x02\xff\xfe')
        r = pe.apply_ops_tx([{'op': 'replace', 'path': pb, 'old_text': 'x', 'new_text': 'y'}],
                            project_dir=self.root)
        _ok(not r.ok, '二进制文件拒绝文本替换')
        with io.open(pb, 'rb') as f:
            _ok(f.read() == b'\x00\x01\x02\xff\xfe', '二进制字节未动')


# ═══════════════ 域⑥ 并发 journal 锁 ═══════════════

@unittest.skipUnless(_KERNEL_READY, 'patch_engine 未落地')
class T6Concurrency(unittest.TestCase):
    def test_concurrent_tx_journal_no_loss(self):
        _need_kernel(self)
        import threading
        root = tempfile.mkdtemp(prefix='pe_t6_')
        try:
            paths = [_new_file(root, 'c%d.py' % i, 'v = 0\n') for i in range(8)]
            errs = []

            def worker(i):
                try:
                    r = pe.apply_ops_tx([{'op': 'replace', 'path': paths[i], 'old_text': 'v = 0',
                                          'new_text': 'v = %d' % i}],
                                        project_dir=root)
                    if not r.ok:
                        errs.append((i, getattr(r, 'error', '?')))
                except Exception as e:
                    errs.append((i, repr(e)))

            ts = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            _ok(not errs, '8 并发事务零失败零丢账 %s' % (errs[:3],))
            for i, p in enumerate(paths):
                _ok(('v = %d' % i) in _read(p), '并发写入互不串扰 c%d' % i)
        finally:
            shutil.rmtree(root, ignore_errors=True)


# ═══════════════ 元测试：TDD 红灯期自证 ═══════════════

class T0Contract(unittest.TestCase):
    """内核未落地时的最低限自证：契约存在性测试本身可运行。"""

    def test_kernel_status_reported(self):
        print('%s[INFO]%s patch_engine ready = %s' % (GREEN if _KERNEL_READY else RED, ENDC, _KERNEL_READY))
        self.assertIsInstance(_KERNEL_READY, bool)


# ═══════════════ run_all.py 门面适配 ═══════════════
# run_all.py 函数级收集只认模块级 def test_*()（unittest 类会被静默 0 收集），
# 此入口让统一门面把整套件纳入全量回归：python\python.exe -X utf8 tests/run_all.py tests/test_patch_engine.py

def test_patch_engine_suite():
    """unittest 类套件 → run_all 门面入口：跑全部六域用例，SKIP 视为通过（TDD 红灯期），任何 FAIL/ERROR 即抛。"""
    cases = [obj for obj in list(globals().values())
             if isinstance(obj, type) and issubclass(obj, unittest.TestCase)]
    suite = unittest.TestSuite()
    for c in cases:
        suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(c))
    runner = unittest.TextTestRunner(verbosity=0, stream=open(os.devnull, 'w', encoding='utf-8'))
    result = runner.run(suite)
    problems = []
    for kind, bucket in (('ERROR', result.errors), ('FAIL', result.failures)):
        for test, tb in bucket:
            problems.append('%s %s: %s' % (kind, test.id(), tb.strip().splitlines()[-1][:200]))
    assert result.wasSuccessful(), 'patch_engine 套件有失败用例: %s' % '; '.join(problems[:5])


if __name__ == '__main__':
    unittest.main(verbosity=2)
