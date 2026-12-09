# -*- coding: utf-8 -*-
"""三库集成冒烟测试：DAG 依赖链 × 打扰预算 × 节假日排除 组合场景。
接线前行为级验证——模拟 schedule.py 接线后的典型运行序列（不 import schedule.py 本身，
保持与 bravo 车道写撞隔离）。"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'tools', 'coding', 'backend'))
import datetime
import task_dag
from notify_budget import BudgetBook
from holiday_calendar import HolidayCalendar
import unittest


def T(name, running=False, ec=None, depends_on=None, mode=None):
    return {'name': name, 'running': running, 'last_exit_code': ec,
            'depends_on': depends_on or [], 'depends_mode': mode}


class TestPipelineChain(unittest.TestCase):
    """A→B→C 串行链（Celery chain 语义）：A 成功后 B 可跑，B 成功后 C 可跑。"""

    def setUp(self):
        self.m = {
            'A': T('A', ec=0),
            'B': T('B', depends_on=['A']),
            'C': T('C', depends_on=['B']),
        }

    def test_b_blocked_until_a_success(self):
        # A 刚启动 running
        self.m['A'] = T('A', running=True)
        ok, _ = task_dag.deps_satisfied(self.m['B'], self.m)
        self.assertFalse(ok)
        # A 失败
        self.m['A'] = T('A', ec=1)
        ok, _ = task_dag.deps_satisfied(self.m['B'], self.m)
        self.assertFalse(ok)
        # A 成功
        self.m['A'] = T('A', ec=0)
        ok, r = task_dag.deps_satisfied(self.m['B'], self.m)
        self.assertTrue(ok)
        # B 执行中时 C 仍阻塞
        self.m['B'] = T('B', running=True, depends_on=['A'])
        ok, _ = task_dag.deps_satisfied(self.m['C'], self.m)
        self.assertFalse(ok)
        # B 成功 → C 解锁
        self.m['B'] = T('B', ec=0, depends_on=['A'])
        ok, _ = task_dag.deps_satisfied(self.m['C'], self.m)
        self.assertTrue(ok)

    def test_chain_acyclic_guard(self):
        task_dag.assert_acyclic(list(self.m.values()))  # 无环不抛


class TestBudgetXPipeline(unittest.TestCase):
    """管线跑完后发通知：预算超限 → 通知被拦（D5 典型场景：20 个任务同时失败）。"""

    def test_flood_suppressed(self):
        budget = BudgetBook(window_secs=3600, max_tokens=3)
        results = []
        for i in range(5):  # 模拟 5 个失败任务同时要 push
            ok, reason = budget.allow('push', now_ms=1000 + i)
            results.append((ok, reason))
        self.assertEqual([ok for ok, _ in results], [True, True, True, False, False])
        self.assertEqual(results[3][1], 'budget-exhausted:3-in-window')
        # 独立通道（email）不受影响
        ok, _ = budget.allow('email', now_ms=1005)
        self.assertTrue(ok)

    def test_peek_before_send(self):
        budget = BudgetBook(window_secs=60, max_tokens=2)
        budget.allow('push', now_ms=1000)
        budget.allow('push', now_ms=2000)
        # 接线层模式：先 peek 判拥挤，再决定 allow
        self.assertEqual(budget.peek('push', now_ms=3000), 2)
        ok, _ = budget.allow('push', now_ms=3000)
        self.assertFalse(ok)


class TestCalendarXPipeline(unittest.TestCase):
    """节假日报表任务：触发日命中排除日 → 跳过（Quartz Calendar 语义）。"""

    def setUp(self):
        # 周末 + 圣诞(周五) + 元旦排除
        self.cal = HolidayCalendar(excluded_dates=['2026-12-25', '2027-01-01'],
                                   weekly_off=[5, 6])

    def test_daily_report_skips_weekend_and_holiday(self):
        # 2026-12-25(周五,排除日) 26(周六,周休) 27(周日,周休) 28(周一,正常)
        runs = ['2026-12-25', '2026-12-26', '2026-12-27', '2026-12-28']
        fired = [d for d in runs if not self.cal.is_excluded(d)]
        self.assertEqual(fired, ['2026-12-28'])

    def test_fanout_budget_combo(self):
        """周一恢复日：积压 10 个日报任务全部触发成功 → push 汇总通知 1 条（预算内）。"""
        budget = BudgetBook(window_secs=3600, max_tokens=20)
        fired = sum(1 for _ in range(10) if budget.allow('notify', now_ms=1)[0])
        self.assertEqual(fired, 10)  # 预算 20 内全放行


if __name__ == '__main__':
    unittest.main(verbosity=2)
