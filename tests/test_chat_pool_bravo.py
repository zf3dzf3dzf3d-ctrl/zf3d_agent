# -*- coding: utf-8 -*-
"""chat_pool 行为/并发/故障注入测试（2026-12-06 bravo·测试深度攻坚车道B）。

三组靶面（纯进程内，不开端口、不连 provider、不依赖外部服务）：
  A 行为：Slot 事件缓冲 seq 单调 / chunk 合并窗口冲刷保序 / reset 代次 / 快照剥离
  B 并发：多线程 emit 竞争（seq 无重无缺）/ 并发 flush 死锁检测 / 普通 Lock 不可重入协议守护
  C 故障注入：孤儿收割 / 幂等索引豁免窗 / 配置文件丢失降级 / _emit 代次守卫丢弃旧代事件

运行：python\python.exe tests\test_chat_pool_bravo.py   或 pytest tests/test_chat_pool_bravo.py
"""
import os
import sys
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))
sys.path.insert(0, ROOT)

import chat_pool  # noqa: E402


class SlotBehavior(unittest.TestCase):
    """A 组：行为测试。"""

    def setUp(self):
        self.slot = chat_pool.Slot('box-test')
        self._saved_win = chat_pool._cfg.get('sse_coalesce_ms', 0)
        chat_pool._cfg['sse_coalesce_ms'] = 0  # 默认关合并窗口，行为可预期

    def tearDown(self):
        chat_pool._cfg['sse_coalesce_ms'] = self._saved_win

    def test_t1_emit_seq_monotonic(self):
        for i in range(3):
            self.slot.emit('chunk', {'text': 'x%d' % i})
        seqs = [ev['seq'] for ev in self.slot.events]
        self.assertEqual(seqs, [1, 2, 3], 'seq 必须从 1 单调递增')

    def test_t2_control_flush_keeps_chunk_order(self):
        chat_pool._cfg['sse_coalesce_ms'] = 50
        turn = {'turn_id': 'tpT2', 'state': 'running'}
        self.slot.turn = turn
        self.slot.emit('chunk', {'text': 'AAA'})
        # 合并窗口内 chunk 挂起，不立即落 events
        pend = getattr(self.slot, '_pend_chunk', None)
        self.assertIsNotNone(pend, '窗口内 chunk 应挂起待合并')
        # 控制事件走模块级 _emit：先冲刷挂起 chunk 再落 done（保序）
        chat_pool._emit(self.slot, turn, 'done', {'ok': True})
        kinds = [ev['kind'] for ev in self.slot.events]
        self.assertEqual(kinds, ['chunk', 'done'], 'done 前必须先冲刷挂起 chunk')
        self.assertIn('AAA', str(self.slot.events[0].get('text', '')), 'chunk 文本不得丢失')

    def test_t3_reset_for_turn_bumps_gen(self):
        self.slot.emit('chunk', {'text': 'x'})
        old_gen = self.slot.gen
        self.slot.emit('chunk', {'text': 'pend'})  # 可能挂起
        with self.slot.lock:
            self.slot.reset_for_turn_locked()
        self.assertEqual(self.slot.events, [])
        self.assertEqual(self.slot.next_seq, 1)
        self.assertEqual(self.slot.gen, old_gen + 1, '代次号必须 +1（F5 防旧游标）')
        self.assertIsNone(getattr(self.slot, '_pend_chunk', None), '跨轮挂起 chunk 必须清空（防串字）')

    def test_t4_snapshot_turn_strips_and_nones(self):
        self.assertIsNone(self.slot.snapshot_turn(), '空闲槽位快照应为 None')
        turn = {'turn_id': 'tpT4', 'state': 'running',
                'cancel_evt': threading.Event(), 'secret_obj': object(),
                'provider': 'p', 'model': 'm'}
        self.slot.turn = turn
        snap = self.slot.snapshot_turn()
        self.assertIsInstance(snap, dict)
        self.assertNotIn('cancel_evt', snap, '内部对象必须剥离')
        self.assertNotIn('secret_obj', snap)
        self.assertEqual(snap.get('turn_id'), 'tpT4')


class IdempotencyAndGuard(unittest.TestCase):
    """C 组：幂等索引 / 代次守卫 / 配置降级（模块全局操作，测后恢复）。"""

    def setUp(self):
        self._saved = (dict(chat_pool._turns), dict(chat_pool._recent_done),
                       chat_pool._CFG_PATH, chat_pool._cfg_mtime)

    def tearDown(self):
        chat_pool._turns.clear()
        chat_pool._turns.update(self._saved[0])
        chat_pool._recent_done.clear()
        chat_pool._recent_done.update(self._saved[1])
        chat_pool._CFG_PATH = self._saved[2]
        chat_pool._cfg_mtime = self._saved[3]

    def test_t5_alloc_turn_id_unique(self):
        ids = {chat_pool._alloc_turn_id('') for _ in range(200)}
        self.assertEqual(len(ids), 200, '并发预演：200 次铸造必须全唯一')

    def test_t6_seen_turn_id_three_states(self):
        tid = 'tpT6-seen'
        self.assertFalse(chat_pool._seen_turn_id(tid), '陌生 id 不可见')
        chat_pool._turns[tid] = 'box-x'
        self.assertTrue(chat_pool._seen_turn_id(tid), '在册 id 可见')
        del chat_pool._turns[tid]
        chat_pool._recent_done[tid] = time.time()  # 豁免窗内
        self.assertTrue(chat_pool._seen_turn_id(tid), '豁免窗内迟到重试可见')
        chat_pool._recent_done[tid] = time.time() - 10 ** 6  # TTL 外
        self.assertFalse(chat_pool._seen_turn_id(tid), '豁免窗过期后不可见')

    def test_t7_reap_orphan_marks_and_unindexes(self):
        cur = {'turn_id': 'tpT7-old', 'cancel_evt': threading.Event()}
        chat_pool._turns['tpT7-old'] = 'box-y'
        chat_pool._reap_orphan(cur, 'box-y', 'tpT7-new')
        self.assertTrue(cur.get('superseded'), '孤儿必须标记 superseded')
        self.assertTrue(cur['cancel_evt'].is_set(), '必须置取消事件')
        self.assertNotIn('tpT7-old', chat_pool._turns, '孤儿幂等索引必须摘除')
        self.assertIn('tpT7-old', chat_pool._recent_done, '必须记豁免窗防迟到重试误杀')

    def test_t8_cfg_missing_falls_back_to_default(self):
        chat_pool._CFG_PATH = os.path.join(ROOT, 'zf-trash', 'no_such_cfg_%d.json' % time.time())
        chat_pool._cfg_mtime = 0.0
        c = chat_pool.cfg()
        self.assertIsInstance(c, dict)
        self.assertEqual(c.get('max_slots'), chat_pool.DEFAULT_CFG['max_slots'],
                        '配置丢失必须降级到内置默认值，不许崩')


class Concurrency(unittest.TestCase):
    """B 组：并发测试。"""

    def setUp(self):
        self.slot = chat_pool.Slot('box-conc')
        self._saved_win = chat_pool._cfg.get('sse_coalesce_ms', 0)

    def tearDown(self):
        chat_pool._cfg['sse_coalesce_ms'] = self._saved_win

    def test_t9_multithread_emit_no_loss_no_dup(self):
        threads = []
        for _ in range(8):
            t = threading.Thread(target=lambda: [self.slot.emit('chunk', {'text': 'a'})
                                                 for _ in range(100)])
            threads.append(t)
            t.start()
        for t in threads:
            t.join(timeout=10)
            self.assertFalse(t.is_alive(), 'emit 竞争 10s 未结束=锁异常')
        seqs = [ev['seq'] for ev in self.slot.events]
        self.assertEqual(len(seqs), 800, '800 次 emit 一条不许丢')
        self.assertEqual(len(set(seqs)), 800, 'seq 不许重复')
        self.assertEqual(sorted(seqs), list(range(1, 801)), 'seq 必须 1..800 连续')

    def test_t10_concurrent_flush_no_deadlock_text_conserved(self):
        chat_pool._cfg['sse_coalesce_ms'] = 50
        chars = 'abcd'
        stop = threading.Event()

        def worker(idx):
            ch = chars[idx]
            for _ in range(100):
                self.slot.emit('chunk', {'text': ch})

        def flusher():
            while not stop.is_set():
                self.slot.flush_coalesce(force=True)

        ws = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        fs = [threading.Thread(target=flusher) for _ in range(2)]
        for t in fs:
            t.start()
        for t in ws:
            t.start()
        for t in ws:
            t.join(timeout=10)
            self.assertFalse(t.is_alive(), 'worker 10s 未结束=死锁/丢锁')
        stop.set()
        self.slot.flush_coalesce(force=True)
        for t in fs:
            t.join(timeout=5)
            self.assertFalse(t.is_alive(), 'flusher 5s 未退出=死锁')
        total = sum(len(ev.get('text') or '') for ev in self.slot.events
                    if ev['kind'] == 'chunk')
        self.assertEqual(total, 400, '合并/冲刷全并发下文本必须守恒（4×100 字符）')

    def test_t11_plain_lock_non_reentrant_protocol(self):
        """锁协议守护：文档约定 cond=Condition(普通 Lock) 不可重入——升级成 RLock 会静默改变语义。"""
        got = self.slot.lock.acquire(blocking=False)
        self.assertTrue(got, '空闲锁必须可获取')
        self.slot.lock.release()
        with self.slot.lock:
            again = self.slot.lock.acquire(blocking=False)
            if again:
                self.slot.lock.release()
            self.assertFalse(again, '必须是普通 Lock（不可重入）——若换成 RLock 本测试红')

    def test_t12_multi_slot_isolation(self):
        s2 = chat_pool.Slot('box-conc2')
        self.slot.emit('chunk', {'text': 'a'})
        s2.emit('chunk', {'text': 'b'})
        self.assertEqual([ev['seq'] for ev in self.slot.events], [1])
        self.assertEqual([ev['seq'] for ev in s2.events], [1])
        self.assertIsNot(self.slot.lock, s2.lock, '槽位锁必须彼此独立')


class EmitGuardAndSnapshot(unittest.TestCase):
    """C 组续：_emit 代次守卫 + 快照烟测。"""

    def setUp(self):
        self.slot = chat_pool.Slot('box-guard')
        self._saved_win = chat_pool._cfg.get('sse_coalesce_ms', 0)
        chat_pool._cfg['sse_coalesce_ms'] = 0

    def tearDown(self):
        chat_pool._cfg['sse_coalesce_ms'] = self._saved_win

    def test_t13_emit_drops_superseded_turn_events(self):
        old_turn = {'turn_id': 'tpT13-old', 'state': 'running'}
        self.slot.turn = {'turn_id': 'tpT13-new', 'state': 'running'}  # 已换代
        chat_pool._emit(self.slot, old_turn, 'chunk', {'text': 'stale'})
        self.assertEqual(self.slot.events, [], '旧代次事件必须静默丢弃（无人订阅）')
        cur = self.slot.turn
        chat_pool._emit(self.slot, cur, 'chunk', {'text': 'fresh'})
        self.assertEqual(len(self.slot.events), 1, '当前代次事件必须落缓冲')

    def test_t14_snapshots_safe_on_synthetic_state(self):
        chat_pool._slots['box-guard'] = self.slot
        try:
            act = chat_pool.active_snapshot()
            st = chat_pool.status_snapshot()
            self.assertIsInstance(act, (list, dict))
            self.assertIsInstance(st, dict)
        finally:
            chat_pool._slots.pop('box-guard', None)


if __name__ == '__main__':
    unittest.main(verbosity=2)
