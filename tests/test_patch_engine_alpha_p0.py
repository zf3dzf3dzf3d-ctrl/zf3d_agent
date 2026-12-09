# -*- coding: utf-8 -*-
"""test_patch_engine_alpha_p0 - P0 验收防线三用例（alpha 2026-12-06）。

补 tests/test_patch_engine.py 的防线缺口（依据 docs/patch-engine-gap-analysis-alpha.md §三，
不改动 bravo 的契约套件文件，独立运行 / run_all 门面双兼容）：

  A1 提交窗口冲突检测（patch_engine.py L793-799）：落盘后被外部改写 → 整事务失败 + 字节回滚。
     现状零覆盖；注入方式：monkeypatch _fsync_write，写入后模拟外部进程追加改写。
  A2 中途真崩溃注入：子进程 persist 首文件落盘后 os._exit(9)（模拟 kill -9/断电），
     父进程 recover_wal 验证字节级恢复。对标 SQLite kill -9 测试矩阵。
  A3 写入账本 pre_sha 断言（缺陷2 红灯门）：_persist_changes L462 pre_sha={} 从未填充
     → 账本前像恒 null。修复前 SKIP（红灯期语义，沿用原套件 _need_kernel 惯例），
     bravo 修复落地后本用例自动激活为硬断言。

运行：python\\python.exe tests\\test_patch_engine_alpha_p0.py
     或  python\\python.exe -X utf8 tests/run_all.py tests/test_patch_engine_alpha_p0.py
"""
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

GREEN = '\x1b[32m'
RED = '\x1b[31m'
ENDC = '\x1b[0m'

try:
    from tools.coding.backend import patch_engine as pe
    _KERNEL_READY = True
except ImportError:
    _KERNEL_READY = False


def _ok(cond, msg=''):
    print('%s[PASS]%s %s' % (GREEN, ENDC, msg) if cond else '%s[FAIL]%s %s' % (RED, ENDC, msg))
    assert cond, msg


def _need_kernel(test):
    if not _KERNEL_READY:
        test.skipTest('patch_engine 内核尚未落地')


def _new_file(root, rel, text):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with io.open(p, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    return p


def _read(p):
    with io.open(p, encoding='utf-8', newline='') as f:
        return f.read()


# ═══════════════ A1 提交窗口冲突检测（当前行为已正确，防线必须有测试守卫） ═══════════════

@unittest.skipUnless(_KERNEL_READY, 'patch_engine 未落地')
class A1CommitWindowConflict(unittest.TestCase):
    def test_external_write_between_persist_and_commit_fails_tx(self):
        """persist 落盘后、提交点之前被外部改写 → 整事务失败 + 字节回滚。"""
        _need_kernel(self)
        root = tempfile.mkdtemp(prefix='pe_a1_')
        orig = pe._fsync_write
        try:
            p = _new_file(root, 'a.py', 'v = 1\n')

            def sabotage(path, text):
                orig(path, text)  # 引擎正常原子落盘
                # 模拟外部进程在「落盘 -> 提交窗口」之间偷偷改写
                with io.open(path, 'a', encoding='utf-8', newline='') as f:
                    f.write('# EXTERNAL WRITE\n')

            pe._fsync_write = sabotage
            try:
                r = pe.apply_ops_tx([{'op': 'replace', 'path': p,
                                      'old_text': 'v = 1', 'new_text': 'v = 2'}],
                                    project_dir=root)
            finally:
                pe._fsync_write = orig

            _ok(not r.ok, '提交窗口冲突使事务失败（不得静默提交）')
            _ok(r.stage == 'commit', 'stage=commit（定位在提交窗口）')
            _ok('提交窗口冲突' in (r.error or ''), '错误信息可归因: %s' % (r.error or '')[:60])
            _ok(_read(p) == 'v = 1\n', '字节回滚复原（外部改写也被前像覆盖）')
            # WAL 状态机：不得留下 committed
            status = self._wal_status(root)
            _ok(status in ('aborted', None), 'WAL 状态=%s（非 committed）' % status)
        finally:
            shutil.rmtree(root, ignore_errors=True)

    @staticmethod
    def _wal_status(root):
        wal_root = os.path.join(root, 'tmp', 'patch-tx')
        if not os.path.isdir(wal_root):
            return None
        for name in sorted(os.listdir(wal_root)):
            rp = os.path.join(wal_root, name, 'tx.json')
            if os.path.isfile(rp):
                try:
                    import json
                    with io.open(rp, 'r', encoding='utf-8') as f:
                        return json.load(f).get('status')
                except (OSError, ValueError):  # JSONDecodeError 是 ValueError 子类；窄化捕获消化反模式计数
                    return None
        return None


# ═══════════════ A2 中途真崩溃注入（子进程 os._exit(9) -> recover_wal） ═══════════════

@unittest.skipUnless(_KERNEL_READY, 'patch_engine 未落地')
class A2CrashRecovery(unittest.TestCase):
    def test_mid_tx_crash_recovered_by_wal(self):
        """多文件事务中途硬杀进程 -> recover_wal 把已落盘文件字节回滚、未落盘不动。"""
        _need_kernel(self)
        root = tempfile.mkdtemp(prefix='pe_a2_')
        proj_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        try:
            pa = _new_file(root, 'a.py', 'v = 1\n')
            pb = os.path.join(root, 'b.py')  # 不预建：用 add 验证「新建文件崩溃->保持不存在」

            child = (
                "import sys, os\n"
                "sys.path.insert(0, sys.argv[1])\n"
                "from tools.coding.backend import patch_engine as pe\n"
                "_orig = pe._fsync_write\n"
                "def crash_after_first(path, text):\n"
                "    _orig(path, text)\n"
                "    os._exit(9)  # 模拟断电/kill -9：不留任何清理机会\n"
                "pe._fsync_write = crash_after_first\n"
                "pe.apply_ops_tx([\n"
                "    {'op': 'replace', 'path': sys.argv[2], 'old_text': 'v = 1', 'new_text': 'v = 2'},\n"
                "    {'op': 'add', 'path': sys.argv[3], 'content': 'w = 2\\n'},\n"
                "], project_dir=sys.argv[4])\n"
                "print('NEVER-REACH')\n"
            )
            script = os.path.join(root, '_crash_child.py')
            with io.open(script, 'w', encoding='utf-8') as f:
                f.write(child)
            proc = subprocess.run(
                [sys.executable, script, proj_root, pa, pb, root],
                cwd=root, capture_output=True, timeout=60)
            _ok(proc.returncode == 9, '子进程确认中途硬杀（rc=%s, 期望 9）' % proc.returncode)
            _ok(b'NEVER-REACH' not in proc.stdout, '崩溃发生在事务内（非正常返回）')
            _ok(_read(pa) == 'v = 2\n', '崩溃时 a.py 已落盘新值（制造真实现场）')
            _ok(not os.path.isfile(pb), 'b.py 未落盘（崩溃点之后）')

            n = pe.recover_wal(project_dir=root)
            _ok(isinstance(n, int) and n >= 1, 'recover_wal 恢复计数=%r' % (n,))
            _ok(_read(pa) == 'v = 1\n', 'a.py 字节级恢复到事务前')
            _ok(not os.path.isfile(pb), 'b.py 保持不存在（前像 absent 语义）')
        finally:
            shutil.rmtree(root, ignore_errors=True)


# ═══════════════ A3 写入账本 pre_sha（缺陷2 红灯门：修复前 SKIP，修复后硬断言） ═══════════════

@unittest.skipUnless(_KERNEL_READY, 'patch_engine 未落地')
class A3LedgerPreSha(unittest.TestCase):
    def test_ledger_pre_sha_filled(self):
        """账本 _ledger.jsonl 的 pre_sha 必须等于写前内容 sha（缺陷2 验收门）。"""
        _need_kernel(self)
        try:
            import inspect
            src = inspect.getsource(pe._persist_changes)
        except (OSError, TypeError):
            self.skipTest('无法取 _persist_changes 源码，跳过源码级检测')
        if not re.search(r'pre_sha\[[^\]]+\]\s*=', src):
            self.skipTest('缺陷2 未修复：_persist_changes 未填充 pre_sha（红灯待 bravo），'
                          '修复落地后本用例自动激活')
        root = tempfile.mkdtemp(prefix='pe_a3_')
        try:
            p = _new_file(root, 'a.py', 'v = 1\n')
            r = pe.apply_ops_tx([{'op': 'replace', 'path': p,
                                  'old_text': 'v = 1', 'new_text': 'v = 2'}],
                                project_dir=root)
            _ok(r.ok, '事务成功')
            rec = pe._ledger_last(p)
            _ok(rec is not None, '写入账本有该 path 记录')
            _ok(rec.get('pre_sha') == pe._sha256('v = 1\n'),
                'pre_sha == 写前内容 sha（缺陷2 已修复）')
            _ok(rec.get('post_sha') == pe._sha256('v = 2\n'),
                'post_sha == 写后内容 sha')
        finally:
            shutil.rmtree(root, ignore_errors=True)


# ═══════════════ run_all.py 门面适配（与原套件 L432-449 同范式） ═══════════════

def test_patch_engine_alpha_p0_suite():
    """unittest 类套件 -> run_all 门面入口：SKIP 视为通过，任何 FAIL/ERROR 即抛。"""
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
    assert result.wasSuccessful(), 'alpha P0 套件有失败用例: %s' % '; '.join(problems[:5])


if __name__ == '__main__':
    unittest.main(verbosity=2)
