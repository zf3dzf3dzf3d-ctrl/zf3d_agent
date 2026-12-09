# -*- coding: utf-8 -*-
"""tests/test_approval_patrol.py — audit_watchdog 审批域巡检段测试（2026-12-06 alpha 车道）

覆盖分支矩阵：
  T1 compile 自检双态：ok + 语法瘫痪 error 告警
  T2 stats 接口缺失 → 防御性降级（ledger_checked=False，零攻击告警）
  T3 stats 正常 → 账本对账恒等式过 + 棘轮首拍落盘 + 攻击增量 warn
  T4 爆破式增量（≥5）升级 error
  T5 棘轮防洗白：攻击计数下降 → 零新告警且棘轮不回撤
  T6 账本破衡 → approval_ledger_imbalance error 告警
  T7 stats 接口抛异常 → 有痕降级（run_once 不崩）
  T8 compile 瘫痪 + stats 异常双故障 → run_once 不崩、ok=True
  T9 回归：主链校验段不受审批段影响（verify/checkpoint 照常）
"""
import os
import sys
import shutil
import tempfile
import types
import unittest
from unittest import mock

_SERVER = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_SERVER, 'server'))

import audit_watchdog  # noqa: E402


class ApprovalPatrolTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix='alpha_wd_test_')
        # 隔离：状态/旁路流/compile 自检目标全部指向临时目录
        self._p_state = mock.patch.object(audit_watchdog, '_STATE_PATH',
                                          os.path.join(self._tmp, 'state.json'))
        self._p_taint = mock.patch.object(audit_watchdog, '_TAINT_LOG',
                                          os.path.join(self._tmp, 'taint.jsonl'))
        self._p_base = mock.patch.object(audit_watchdog, '_BASE', self._tmp)
        # 隔离审计链写入：测试期间任何 record 不落生产链
        self._p_rec = mock.patch.object(audit_watchdog.audit_chain, 'record')
        # 告警拦截：真 _signal 会写旁路流+主链，测试统一拦截并记录
        self._signals = []
        self._p_sig = mock.patch.object(
            audit_watchdog, '_signal',
            side_effect=lambda a, l, d: self._signals.append((a, l, d)))
        for p in (self._p_state, self._p_taint, self._p_base,
                  self._p_rec, self._p_sig):
            p.start()
        # 造合法副本供 compile 自检：approval_ticket.py（我的巡检段）
        # + audit_chain.py（0a 段既有自检也读 _BASE，不拷会误报瘫痪）
        for _name in ('approval_ticket.py', 'audit_chain.py'):
            src = os.path.join(_SERVER, 'server', _name)
            with open(src, encoding='utf-8') as f:
                body = f.read()
            with open(os.path.join(self._tmp, _name), 'w',
                      encoding='utf-8') as f:
                f.write(body)
        self._p_mod = None

    def tearDown(self):
        for p in (self._p_state, self._p_taint, self._p_base,
                  self._p_rec, self._p_sig):
            p.stop()
        if self._p_mod:
            self._p_mod.stop()
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _set_stats(self, fake_mod):
        """注入/移除 fake approval_ticket 模块（含 stats_snapshot）。"""
        if self._p_mod:
            self._p_mod.stop()
            self._p_mod = None
        if fake_mod is not None:
            self._p_mod = mock.patch.object(audit_watchdog, '_approval_mod',
                                            fake_mod)
            self._p_mod.start()

    @staticmethod
    def _fake_stats(**kw):
        return types.SimpleNamespace(stats_snapshot=lambda: dict(kw))

    # ---------- T1 compile 双态 ----------
    def test_t1_compile_ok_and_broken(self):
        r = audit_watchdog.run_once(reason='t1a')
        self.assertEqual(r.get('approval_module_health'), 'ok')
        self.assertTrue(r['approval']['compile_ok'])
        self.assertFalse(self._signals)  # 无告警
        # 写坏语法文件 → 瘫痪检测
        with open(os.path.join(self._tmp, 'approval_ticket.py'), 'w',
                  encoding='utf-8') as f:
            f.write('def broken(:\n')
        self._signals.clear()
        r2 = audit_watchdog.run_once(reason='t1b')
        self.assertEqual(r2.get('approval_module_health'), 'broken')
        acts = [s[0] for s in self._signals]
        self.assertIn('approval_module_syntax_broken', acts)
        lv = [s[1] for s in self._signals
              if s[0] == 'approval_module_syntax_broken']
        self.assertEqual(lv, ['error'])

    # ---------- T2 stats 缺失降级 ----------
    def test_t2_stats_missing_degrades(self):
        # v2 适配（bravo 2026-12-06）：原 _set_stats(None) 在 fake=None 时根本
        # 不打补丁、留下真模块——真模块现已实现 stats_snapshot（接口就绪），
        # 降级模拟失效。改注入无属性裸对象=「无 stats 接口」语义不变。
        self._set_stats(object())
        r = audit_watchdog.run_once(reason='t2')
        self.assertTrue(r['approval']['compile_ok'])
        self.assertFalse(r['approval']['ledger_checked'])
        self.assertEqual(r['approval']['attack_delta'], 0)
        self.assertFalse(self._signals)

    # ---------- T3 正常 stats：恒等式 + 首拍棘轮 ----------
    def test_t3_stats_normal_ledger_and_ratchet(self):
        self._set_stats(self._fake_stats(
            issued_total=10, active_tickets=3, sealed_total=7,
            bad_credential_count=2, replay_block_count=0,
            bind_mismatch_count=0))
        r = audit_watchdog.run_once(reason='t3')
        self.assertTrue(r['approval']['ledger_checked'])
        self.assertEqual(r['approval']['ledger']['issued_total'], 10)
        # 首拍攻击增量 2 → warn 告警 + 棘轮落盘
        acts = {s[0]: s[1] for s in self._signals}
        self.assertEqual(acts.get('approval_attack_surface'), 'warn')
        st = audit_watchdog._load_state()
        self.assertEqual(st.get('approval.attack.ratchet'), 2)
        last = st.get('approval.last_stats') or {}
        self.assertEqual(last.get('attacks_cumulative'), 2)

    # ---------- T4 爆破升级 error ----------
    def test_t4_burst_escalates_error(self):
        self._set_stats(self._fake_stats(
            issued_total=5, active_tickets=5, sealed_total=0,
            bad_credential_count=7, replay_block_count=0,
            bind_mismatch_count=0))
        r = audit_watchdog.run_once(reason='t4')
        acts = {s[0]: s[1] for s in self._signals}
        self.assertEqual(acts.get('approval_attack_surface'), 'error')
        self.assertGreaterEqual(r['approval']['attack_delta'], 5)

    # ---------- T5 棘轮防洗白 ----------
    def test_t5_ratchet_no_whitewash(self):
        self._set_stats(self._fake_stats(
            issued_total=4, active_tickets=4, sealed_total=0,
            bad_credential_count=5, replay_block_count=0,
            bind_mismatch_count=0))
        audit_watchdog.run_once(reason='t5a')
        # 攻击计数下降（模拟外力篡改 stats）→ 不得产生新告警、棘轮不回撤
        self._set_stats(self._fake_stats(
            issued_total=4, active_tickets=4, sealed_total=0,
            bad_credential_count=1, replay_block_count=0,
            bind_mismatch_count=0))
        self._signals.clear()
        r2 = audit_watchdog.run_once(reason='t5b')
        self.assertFalse([s for s in self._signals
                          if s[0] == 'approval_attack_surface'])
        st = audit_watchdog._load_state()
        self.assertEqual(st.get('approval.attack.ratchet'), 5)
        self.assertEqual(r2['approval']['attack_delta'], 0)

    # ---------- T6 账本破衡 ----------
    def test_t6_ledger_imbalance(self):
        self._set_stats(self._fake_stats(
            issued_total=10, active_tickets=3, sealed_total=6,
            bad_credential_count=0, replay_block_count=0,
            bind_mismatch_count=0))
        r = audit_watchdog.run_once(reason='t6')
        acts = {s[0]: s[1] for s in self._signals}
        self.assertEqual(acts.get('approval_ledger_imbalance'), 'error')

    # ---------- T7 stats 异常有痕降级 ----------
    def test_t7_stats_raises_no_crash(self):
        boom = types.SimpleNamespace(
            stats_snapshot=lambda: (_ for _ in ()).throw(RuntimeError('boom')))
        self._set_stats(boom)
        r = audit_watchdog.run_once(reason='t7')
        self.assertTrue(r.get('ok'))

    # ---------- T8 双故障不崩 ----------
    def test_t8_double_fault_no_crash(self):
        with open(os.path.join(self._tmp, 'approval_ticket.py'), 'w',
                  encoding='utf-8') as f:
            f.write('def broken(:\n')
        boom = types.SimpleNamespace(
            stats_snapshot=lambda: (_ for _ in ()).throw(RuntimeError('boom')))
        self._set_stats(boom)
        r = audit_watchdog.run_once(reason='t8')
        self.assertTrue(r.get('ok'))
        self.assertEqual(r.get('approval_module_health'), 'broken')

    # ---------- T9 回归：主链段不受影响 ----------
    def test_t9_regression_main_verify(self):
        r = audit_watchdog.run_once(reason='t9')
        self.assertTrue(r.get('ok'))
        self.assertIn('verify', r)
        self.assertIn('checkpoint', r)


if __name__ == '__main__':
    unittest.main(verbosity=2)
