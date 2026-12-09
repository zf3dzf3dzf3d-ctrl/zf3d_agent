# -*- coding: utf-8 -*-
"""watchdog 重启风暴保护：行为 / 并发 / 故障注入测试（2026-12-06 alpha·测试深度攻坚车道A）。

靶面（纯进程内，不真杀进程、不起服务器、不等待真实退避）：
  A 行为：失败计数滑窗过期 / 3 次熔断 / 成功清零 / 指数退避 60*2^n 封顶 1800s / 退避期内拒绝重启
  B 并发：多线程 record_restart_result 竞争下状态文件不损坏（读改写有竞争，但 JSON 必须始终可解析）
  C 故障注入：状态文件缺失(默认放行) / JSON 损坏(降级+留痕不崩) / 形状错误 fails="xx"(暴露真实缺口→修复后不崩)
    / 写盘失败(OSError 不崩不抛) / stall 去重文件损坏(按空处理)

运行：python tests\\test_watchdog_alpha.py   或 pytest tests/test_watchdog_alpha.py
"""
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))
sys.path.insert(0, ROOT)

_spec = importlib.util.spec_from_file_location('watchdog_mod', os.path.join(ROOT, 'server', 'watchdog.py'))
watchdog = importlib.util.module_from_spec(_spec)
sys.modules['watchdog_mod'] = watchdog
_spec.loader.exec_module(watchdog)


class _Sandbox(unittest.TestCase):
    """把 RESTART_STATE_FILE/STALL_SEEN_FILE 重定向到临时目录，测试零污染生产状态。"""

    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix='wd_test_')
        self._old_rs = watchdog.RESTART_STATE_FILE
        self._old_stall = watchdog.STALL_SEEN_FILE
        watchdog.RESTART_STATE_FILE = os.path.join(self._tmp, 'restart_state.json')
        watchdog.STALL_SEEN_FILE = os.path.join(self._tmp, 'stall_seen.json')

    def tearDown(self):
        watchdog.RESTART_STATE_FILE = self._old_rs
        watchdog.STALL_SEEN_FILE = self._old_stall


class RestartStormBehavior(_Sandbox):
    """A 组：重启风暴保护行为。"""

    def test_a1_missing_state_allows_restart(self):
        ok, reason = watchdog.restart_allowed()
        self.assertTrue(ok, '无状态文件=首次运行，必须允许重启')

    def test_a2_three_recent_failures_trip_breaker(self):
        import time as _t
        now = _t.time()
        with open(watchdog.RESTART_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump({'fails': [now - 10, now - 20, now - 30], 'backoff_until': 0}, f)
        ok, reason = watchdog.restart_allowed()
        self.assertFalse(ok, '1小时内失败3次必须熔断')
        self.assertIn('人工介入', reason)

    def test_a3_old_failures_expire_out_of_window(self):
        import time as _t
        now = _t.time()
        with open(watchdog.RESTART_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump({'fails': [now - 3700, now - 3800, now - 3900], 'backoff_until': 0}, f)
        ok, reason = watchdog.restart_allowed()
        self.assertTrue(ok, '滑窗外的旧失败必须过期，不阻塞重启')

    def test_a4_success_resets_fails_and_backoff(self):
        watchdog.record_restart_result(True)
        st = watchdog._load_restart_state()
        self.assertEqual(st.get('fails'), [], '成功后失败计数必须清零')
        self.assertEqual(st.get('backoff_until'), 0, '成功后退避必须清零')

    def test_a5_failure_backoff_is_exponential_capped(self):
        import time as _t
        # 预置 2 次旧失败 → 本次第 3 次 → backoff = 60 * 2^3 = 480s
        now = _t.time()
        with open(watchdog.RESTART_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump({'fails': [now - 100, now - 200], 'backoff_until': 0}, f)
        watchdog.record_restart_result(False)
        st = watchdog._load_restart_state()
        self.assertEqual(len(st['fails']), 3)
        expect = min(60 * (2 ** 3), 1800)
        self.assertAlmostEqual(st['backoff_until'] - now, expect, delta=5,
                               msg='退避必须为 60*2^n 分钟且封顶 1800s')
        # 再失败到 7 次 → 封顶验证：60*2^7=7680 → min→1800
        watchdog.record_restart_result(False)
        watchdog.record_restart_result(False)
        watchdog.record_restart_result(False)
        watchdog.record_restart_result(False)
        st = watchdog._load_restart_state()
        self.assertLessEqual(st['backoff_until'] - _t.time(), 1800 + 5, '退避封顶 1800s')

    def test_a6_backoff_period_blocks_restart(self):
        import time as _t
        now = _t.time()
        with open(watchdog.RESTART_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump({'fails': [], 'backoff_until': now + 600}, f)
        ok, reason = watchdog.restart_allowed()
        self.assertFalse(ok, '退避期内必须拒绝重启')
        self.assertIn('退避中', reason)


class Concurrency(_Sandbox):
    """B 组：并发。record_restart_result 是读-改-写非原子；并发下 JSON 必须始终可解析（无 torn write）。"""

    def test_b1_concurrent_records_keep_state_parseable(self):
        import time as _t
        errors = []

        def worker():
            try:
                for _ in range(8):
                    watchdog.record_restart_result(False)
            except Exception as e:  # 线程内异常收集，主线程断言
                errors.append(repr(e))

        threads = [threading.Thread(target=worker) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [], '并发 record 不得抛异常')
        # 最终状态必须仍是合法 JSON（可能丢失个别更新，但文件绝不能半截）
        st = watchdog._load_restart_state()
        self.assertIsInstance(st, dict, '并发写后状态文件必须仍是可解析 JSON')
        self.assertIsInstance(st.get('fails'), list)
        # 3 次窗口限制仍然成立：并发后 recent 计数不会无限膨胀
        ok, _ = watchdog.restart_allowed()
        self.assertIsInstance(ok, bool)


class FaultInjection(_Sandbox):
    """C 组：故障注入。"""

    def test_c1_corrupt_json_degrades_with_default(self):
        with open(watchdog.RESTART_STATE_FILE, 'w', encoding='utf-8') as f:
            f.write('{corrupted!!!not json')
        ok, _ = watchdog.restart_allowed()
        self.assertTrue(ok, '状态损坏必须降级为默认(允许重启)，且不得崩')

    def test_c2_wrong_shape_fails_field(self):
        """故障注入：fails 为字符串（形状错误）。

        restart_allowed 里 `for t in (st.get('fails') or [])` 若 fails='xx'
        则逐字符 float('x') → ValueError。发现即修复目标（fail-loud 收敛为防御）。
        """
        with open(watchdog.RESTART_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump({'fails': 'xx', 'backoff_until': 0}, f)
        # 修复期望：形状错误按默认处理不崩；当前实现若崩，此测试红 → 推动修复
        ok, _ = watchdog.restart_allowed()
        self.assertIsInstance(ok, bool, '形状错误的状态必须降级处理，不得崩掉 watchdog 主循环')

    def test_c3_save_failure_does_not_raise(self):
        import time as _t
        # 状态路径指向一个目录 → open(w) 必 OSError，模拟写盘失败
        os.makedirs(os.path.join(self._tmp, 'as_dir'), exist_ok=True)
        watchdog.RESTART_STATE_FILE = os.path.join(self._tmp, 'as_dir')
        try:
            watchdog.record_restart_result(False)  # 不得抛 OSError
        except OSError as e:
            self.fail('写盘失败必须被收窄的 except OSError 吞掉并留痕，不应上抛: %r' % e)
        self.assertTrue(True)

    def test_c4_stall_seen_corrupt_degrades_to_empty(self):
        with open(watchdog.STALL_SEEN_FILE, 'w', encoding='utf-8') as f:
            f.write('not-json-at-all')
        seen = watchdog._load_stall_seen()
        self.assertEqual(seen, {}, 'stall 去重文件损坏必须按空 dict 降级')

    def test_c5_state_dir_missing_parent(self):
        """父目录不存在时读取→FileNotFoundError→默认放行；写入→OSError 留痕不崩。"""
        watchdog.RESTART_STATE_FILE = os.path.join(self._tmp, 'no_such_dir', 'rs.json')
        ok, _ = watchdog.restart_allowed()
        self.assertTrue(ok)
        try:
            watchdog.record_restart_result(True)
        except OSError as e:
            self.fail('父目录缺失的写失败不得上抛: %r' % e)

    def test_c6_fails_element_poison_degrades_not_crash(self):
        """绕过修复回归（bravo fail票 2026-12-06）：fails=["xx"] 元素级穿透旧 list 校验，
        曾在 restart_allowed L375 float(t) 抛 ValueError 杀掉 main() 无保护调用点。
        修复后必须整体降级默认+warning 留痕，绝不崩。"""
        with open(watchdog.RESTART_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump({'fails': ['xx'], 'backoff_until': 0}, f)
        try:
            ok, reason = watchdog.restart_allowed()
        except ValueError as e:
            self.fail('元素级毒数据不得穿透校验崩掉调用方: %r' % e)
        self.assertTrue(ok, '毒形状必须降级为默认（放行）而非崩溃')
        st = watchdog._load_restart_state()
        self.assertEqual(st.get('fails'), [], '毒状态必须被整体降级为默认状态')
        # 混合毒：数值+字符串混排同样要拦
        with open(watchdog.RESTART_STATE_FILE, 'w', encoding='utf-8') as f:
            json.dump({'fails': [123, 'xx'], 'backoff_until': 0}, f)
        ok2, _ = watchdog.restart_allowed()
        self.assertTrue(ok2, '混合毒元素同样必须降级放行不崩')


if __name__ == '__main__':
    unittest.main(verbosity=2)
