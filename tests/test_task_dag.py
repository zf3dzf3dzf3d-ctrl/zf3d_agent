# -*- coding: utf-8 -*-
"""task_dag 单元测试：依赖状态机/三档模式/环检测/超时（对标 Celery canvas+Airflow 语义）"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'tools', 'coding', 'backend'))
import task_dag
import unittest


def T(name, running=False, ec=None, depends_on=None, mode=None, since=0, timeout=0):
    return {'name': name, 'running': running, 'last_exit_code': ec,
            'depends_on': depends_on or [], 'depends_mode': mode,
            'depends_since_ms': since, 'depends_timeout_secs': timeout}


class TestDepState(unittest.TestCase):
    def test_states(self):
        self.assertEqual(task_dag.dep_state(T('a', running=True)), 'running')
        self.assertEqual(task_dag.dep_state(T('a', ec=None)), 'pending')
        self.assertEqual(task_dag.dep_state(T('a', ec=0)), 'success')
        self.assertEqual(task_dag.dep_state(T('a', ec=2)), 'failed')

    def test_looping_task_semantics(self):
        """【E2E 实证修正用例】常驻循环任务：running 不压制 ec 判定——
        依赖成功=最近一次执行成功（ec==0），而非任务停止。"""
        self.assertEqual(task_dag.dep_state(T('a', running=True, ec=0)), 'success')
        self.assertEqual(task_dag.dep_state(T('a', running=True, ec=2)), 'failed')
        # 从未执行过的运行中任务仍算 running（防 B 在 A 首轮前抢跑）
        self.assertEqual(task_dag.dep_state(T('a', running=True, ec=None)), 'running')


class TestDepsSatisfied(unittest.TestCase):
    def test_no_deps(self):
        ok, r = task_dag.deps_satisfied(T('x'), {})
        self.assertTrue(ok)
        self.assertEqual(r, 'no-deps')

    def test_bad_mode_fail_closed(self):
        ok, r = task_dag.deps_satisfied(T('x', depends_on=['a'], mode='weird'),
                                        {'a': T('a', ec=0)})
        self.assertFalse(ok)
        self.assertTrue(r.startswith('bad-mode:'))

    def test_missing_dep_fail_closed(self):
        ok, r = task_dag.deps_satisfied(T('x', depends_on=['ghost']), {})
        self.assertFalse(ok)
        self.assertEqual(r, 'dep-missing:ghost')

    def test_all_success_waits_running(self):
        m = {'a': T('a', running=True), 'b': T('b', ec=0)}
        ok, r = task_dag.deps_satisfied(T('x', depends_on=['a', 'b']), m)
        self.assertFalse(ok)
        self.assertIn('a=running', r)

    def test_all_success_failed_never_met(self):
        m = {'a': T('a', ec=3)}
        ok, r = task_dag.deps_satisfied(T('x', depends_on=['a']), m)
        self.assertFalse(ok)

    def test_all_success_met(self):
        m = {'a': T('a', ec=0), 'b': T('b', ec=0)}
        ok, r = task_dag.deps_satisfied(T('x', depends_on=['a', 'b']), m)
        self.assertTrue(ok)
        self.assertEqual(r, 'deps-met')

    def test_any_success(self):
        m = {'a': T('a', ec=1), 'b': T('b', ec=0)}
        ok, r = task_dag.deps_satisfied(T('x', depends_on=['a', 'b'],
                                          mode='any_success'), m)
        self.assertTrue(ok)

    def test_all_done_failed_counts(self):
        m = {'a': T('a', ec=5)}
        ok, r = task_dag.deps_satisfied(T('x', depends_on=['a'], mode='all_done'), m)
        self.assertTrue(ok)

    def test_all_done_pending_not_met(self):
        m = {'a': T('a', ec=None)}
        ok, r = task_dag.deps_satisfied(T('x', depends_on=['a'], mode='all_done'), m)
        self.assertFalse(ok)


class TestTimedOut(unittest.TestCase):
    def test_no_timeout_config(self):
        self.assertFalse(task_dag.timed_out(T('x', since=1), now_ms=10**12))

    def test_timeout_fires(self):
        now = 10**12
        self.assertTrue(task_dag.timed_out(
            T('x', since=now - 61_000, timeout=60), now_ms=now))

    def test_timeout_not_yet(self):
        now = 10**12
        self.assertFalse(task_dag.timed_out(
            T('x', since=now - 59_000, timeout=60), now_ms=now))


class TestAcyclic(unittest.TestCase):
    def test_acyclic_ok(self):
        ts = [T('a', ec=0), T('b', depends_on=['a']), T('c', depends_on=['b'])]
        task_dag.assert_acyclic(ts)  # 不抛即过

    def test_two_node_cycle_rejected(self):
        ts = [T('a', depends_on=['b']), T('b', depends_on=['a'])]
        with self.assertRaises(ValueError) as ctx:
            task_dag.assert_acyclic(ts)
        self.assertIn('cycle', str(ctx.exception))

    def test_self_loop_rejected(self):
        with self.assertRaises(ValueError):
            task_dag.assert_acyclic([T('a')], extra_edges=[('a', 'a')])

    def test_extra_edge_closes_cycle(self):
        ts = [T('a'), T('b', depends_on=['a'])]
        with self.assertRaises(ValueError):
            task_dag.assert_acyclic(ts, extra_edges=[('a', 'b')])


if __name__ == '__main__':
    unittest.main(verbosity=2)
