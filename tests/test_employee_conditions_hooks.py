#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B 轨条件触发 + 失败钩子链行为级测试（二期攻坚 2026-12-06 bravo，组 collab_1796506375482_1f9f）。

真实 _scan_once / _mark_run 真跑：临时 TIMERS_PATH + monkeypatch _dispatch_timer 捕获派发、
_append_exec_log 静音（防污染生产执行日志）。覆盖：
- 条件不满足 → 本轮跳过（不派发不标 last_run，cond_skipped 计数）
- 条件满足 → 正常派发
- 失败钩子 → on_failure.retry_timer_id 目标的 next_retry_at 被置位持久化
"""

import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))
import employee_scheduler as es  # noqa: E402

PASS = 0
FAIL = 0


def ok(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print('  FAIL %s %s' % (name, detail))


_tmp = os.path.join(tempfile.gettempdir(), 'emp_timers_cond_test.json')
es.load_timers = lambda: json.load(open(_tmp, 'r', encoding='utf-8'))
es.save_timers = lambda timers: json.dump(timers, open(_tmp, 'w', encoding='utf-8'), ensure_ascii=False)
es._append_exec_log = lambda recs: None  # 静音：防污染生产执行日志
DISPATCHED = []
es._dispatch_timer = lambda t: (DISPATCHED.append(t['id']), 'fake:%s' % t['id'])[1]

now = time.time()
_lt = time.localtime(now - 120)
T = '%02d:%02d' % (_lt.tm_hour, _lt.tm_min)

tmpdir = tempfile.mkdtemp()
flag = os.path.join(tmpdir, 'flag.txt')
with open(flag, 'w', encoding='utf-8') as f:
    f.write('x')

# ── T1-T3 条件门禁：file_not_exists 指向已存在文件 → 不满足 → 跳过 ──
timers = [{'id': 1, 'name': 'cond', 'enabled': True, 'box_id': 'b',
           'task_prompt': 'p', 'last_run': None,
           'schedule': {'type': 'daily', 'time': T, 'condition': {'type': 'file_not_exists', 'path': flag}}}]
json.dump(timers, open(_tmp, 'w', encoding='utf-8'), ensure_ascii=False)
DISPATCHED.clear()
d, df = es._scan_once(now, cap=10)
ok('T01 条件不满足不派发', d == 0 and len(DISPATCHED) == 0, 'd=%s' % d)
ok('T02 cond_skipped 计数=1', es._last_scan_stats['cond_skipped'] == 1, str(es._last_scan_stats))
ok('T03 last_run 未标（保持 due）', not es.load_timers()[0].get('last_run'))

# 条件状态基线已持久化（回写 condition_state）
ok('T04 condition_state 已回写', 'condition_state' in es.load_timers()[0], str(es.load_timers()[0].get('condition_state')))

# ── T5 条件满足后正常派发 ──
os.remove(flag)
DISPATCHED.clear()
d, df = es._scan_once(now, cap=10)
ok('T05 条件满足即派发', d == 1 and DISPATCHED == [1], 'd=%s disp=%s' % (d, DISPATCHED))

# ── T6-T8 失败钩子链：A 失败 → B.next_retry_at 被置位 ──
timers = [
    {'id': 10, 'name': 'A', 'enabled': True, 'box_id': 'b', 'task_prompt': 'p',
     'last_run': None, 'schedule': {'type': 'daily', 'time': T, 'max_retries': 1},
     'hooks': {'on_failure': {'retry_timer_id': 20}}},
    {'id': 20, 'name': 'B', 'enabled': True, 'box_id': 'b', 'task_prompt': 'p',
     'last_run': None, 'schedule': {'type': 'daily', 'time': T}},
]
json.dump(timers, open(_tmp, 'w', encoding='utf-8'), ensure_ascii=False)
DISPATCHED.clear()
es._scan_once(now, cap=10)
ok('T6 A 已派发', 10 in DISPATCHED)
es._mark_run(10, False, 'boom')  # A 失败（max_retries=1 → fc=1>=1 熔断路径也带钩子）
tB = [t for t in es.load_timers() if t['id'] == 20][0]
ok('T7 钩子拉起 B：next_retry_at 已置未来', (tB.get('next_retry_at') or 0) > time.time() * 1000,
   str(tB.get('next_retry_at')))
tA = [t for t in es.load_timers() if t['id'] == 10][0]
ok('T8 A 熔断停用', tA.get('enabled') is False, tA.get('last_status', ''))

os.remove(_tmp)
print('TOTAL PASS=%d FAIL=%d' % (PASS, FAIL))
sys.exit(0 if FAIL == 0 else 1)
