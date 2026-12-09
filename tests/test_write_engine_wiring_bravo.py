# -*- coding: utf-8 -*-
"""write 通道统一接线回归测试（bravo·组4cac 2026-12-06）

覆盖 write.py -> patch_engine.apply_ops_tx 统一接线的六场景：
S1 新建文件走引擎（engine_tx 返回 + 内容落盘）
S2 已存在 UTF-8 文件改写走引擎
S3 GBK 老文件走原链路（编码保真，不转码）
S4 LF 内容写 CRLF 文件字节精确（eol_normalize=False 不做画像回写）
S5 破损 js 在 warn 政策下放行（lint 门不误伤 write 通道）
S6 引擎写盘进 _editjournal + undo_last_edit 字节复原（缺陷1修复闭环）
"""
import os
import sys
import io
import tempfile
import shutil
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.coding.backend import write as wmod                                  # noqa: E402
from tools.coding.backend import _editjournal as _ej                            # noqa: E402


class TWriteEngineWiring(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='wew_b_')

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def W(self, path, content):
        return wmod._write_file(path, content, project_dir=self.root, lint_policy='warn')

    def test_s1_new_file_via_engine(self):
        p = os.path.join(self.root, 'new_mod.py')
        r = self.W(p, 'v = 1\n')
        self.assertIsNone(r.get('error'))
        self.assertTrue(r.get('engine_tx'), '新建文件应返回 engine_tx')
        with io.open(p, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'v = 1\n')

    def test_s2_existing_utf8_via_engine(self):
        p = os.path.join(self.root, 'exist_utf8.py')
        with io.open(p, 'w', encoding='utf-8', newline='') as f:
            f.write('# hello\nx = 10\n')
        r = self.W(p, '# hello\nx = 20\n')
        self.assertIsNone(r.get('error'))
        self.assertTrue(r.get('engine_tx'))
        with io.open(p, encoding='utf-8') as f:
            self.assertEqual(f.read(), '# hello\nx = 20\n')

    def test_s3_gbk_stays_legacy_chain(self):
        p = os.path.join(self.root, 'gbk_legacy.txt')
        with io.open(p, 'w', encoding='gbk', newline='') as f:
            f.write('中文内容版本一\n')
        r = self.W(p, '中文内容版本二\n')
        self.assertIsNone(r.get('error'))
        self.assertIsNone(r.get('engine_tx'), 'GBK 文件不得走引擎（防恒 utf-8 转码）')
        with io.open(p, 'r', encoding='gbk', newline='') as f:
            self.assertEqual(f.read(), '中文内容版本二\n')

    def test_s4_lf_content_byte_exact_on_crlf_file(self):
        p = os.path.join(self.root, 'crlf_legacy.py')
        with io.open(p, 'w', encoding='utf-8', newline='') as f:
            f.write('a = 1\r\nb = 2\r\n')
        r = self.W(p, 'a = 9\nb = 8\n')
        self.assertIsNone(r.get('error'))
        self.assertTrue(r.get('engine_tx'))
        with io.open(p, 'rb') as f:
            raw = f.read()
        self.assertEqual(raw, b'a = 9\nb = 8\n', 'LF 内容必须字节精确落地（不被 CRLF 画像化）')

    def test_s5_broken_js_warn_policy_passes(self):
        p = os.path.join(self.root, 't.js')
        r = self.W(p, 'function broken( {}\n')
        self.assertIsNone(r.get('error'))
        self.assertTrue(r.get('engine_tx'))

    def test_s6_engine_write_journal_undo_chain(self):
        p = os.path.join(self.root, 'undo_probe.py')
        self.W(p, 'first = 1\n')
        self.W(p, 'second = 2\n')
        hist = _ej.history(p)
        self.assertGreaterEqual(len(hist), 1, '引擎写盘应登记 _editjournal（缺陷1修复）')
        _ej.undo_last_edit(p)
        with io.open(p, encoding='utf-8', newline='') as f:
            self.assertEqual(f.read(), 'first = 1\n', 'undo_last_edit 应字节复原')


if __name__ == '__main__':
    unittest.main(verbosity=2)
