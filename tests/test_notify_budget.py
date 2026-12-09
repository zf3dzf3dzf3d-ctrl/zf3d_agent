# -*- coding: utf-8 -*-
"""notify_budget 单元测试：滑动窗口/上限/Key容量/复位"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'tools', 'coding', 'backend'))
from notify_budget import BudgetBook
import unittest


class TestBudget(unittest.TestCase):
    def test_allow_consumes(self):
        b = BudgetBook(window_secs=60, max_tokens=3)
        self.assertEqual(b.allow('push', now_ms=1000)[1], 'ok')
        self.assertEqual(b.allow('push', now_ms=2000)[1], 'ok')
        self.assertEqual(b.allow('push', now_ms=3000)[1], 'ok')
        ok, reason = b.allow('push', now_ms=4000)
        self.assertFalse(ok)
        self.assertEqual(reason, 'budget-exhausted:3-in-window')

    def test_window_slides(self):
        b = BudgetBook(window_secs=60, max_tokens=2)
        self.assertTrue(b.allow('push', now_ms=1000)[0])
        self.assertTrue(b.allow('push', now_ms=2000)[0])
        ok, reason = b.allow('push', now_ms=3000)
        self.assertFalse(ok)
        # 62s 后最早的记录滑出窗口
        ok, reason = b.allow('push', now_ms=62_000)
        self.assertTrue(ok)
        self.assertEqual(reason, 'ok')

    def test_keys_independent(self):
        b = BudgetBook(window_secs=60, max_tokens=1)
        self.assertTrue(b.allow('push', now_ms=1000)[0])
        self.assertTrue(b.allow('email', now_ms=1000)[0])
        self.assertFalse(b.allow('push', now_ms=1500)[0])

    def test_empty_key_rejected(self):
        ok, reason = BudgetBook().allow('', now_ms=1000)
        self.assertFalse(ok)
        self.assertEqual(reason, 'no-key')

    def test_key_cap(self):
        b = BudgetBook(max_keys=2, max_tokens=10)
        self.assertTrue(b.allow('k1', now_ms=1000)[0])
        self.assertTrue(b.allow('k2', now_ms=1000)[0])
        ok, reason = b.allow('k3', now_ms=1000)
        self.assertFalse(ok)
        self.assertEqual(reason, 'key-cap-full')

    def test_peek_no_consume(self):
        b = BudgetBook(window_secs=60, max_tokens=5)
        b.allow('push', now_ms=1000)
        self.assertEqual(b.peek('push', now_ms=2000), 1)
        self.assertEqual(b.peek('push', now_ms=3000), 1)
        # peek 不消耗，仍可放行
        self.assertTrue(b.allow('push', now_ms=4000)[0])

    def test_reset(self):
        b = BudgetBook(window_secs=60, max_tokens=1)
        b.allow('push', now_ms=1000)
        b.reset('push')
        self.assertTrue(b.allow('push', now_ms=2000)[0])


if __name__ == '__main__':
    unittest.main(verbosity=2)
