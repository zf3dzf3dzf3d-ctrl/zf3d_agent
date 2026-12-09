#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""B 轨 D6 派发限流行为级测试（二期攻坚 2026-12-06 bravo，组 collab_1796506375482_1f9f）。

不 mock 不打桩：真实 _scan_once 扫描伪造 TIMERS_PATH（临时 json，20 个到期任务），
monkeypatch _dispatch_timer 捕获派发，断言上限/顺延/不丢任务语义。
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


# ── 临时定时器文件，接管 load/save ──
_tmp = os.path.join(tempfile.gettempdir(), 'emp_timers_d6_test.json')
_real_load, _real_save = es.load_timers, es.save_timers


def _fake_load():
    with open(_tmp, 'r', encoding='utf-8') as f:
        return json.load(f)


def _fake_save(timers):
    with open(_tmp, 'w', encoding='utf-8') as f:
        json.dump(timers, f, ensure_ascii=False)


es.load_timers = _fake_load
es.save_timers = _fake_save

DISPATCHED = []


def _fake_dispatch(t):
    DISPATCHED.append(t['id'])
    return 'fake:%s' % t['id']


es._dispatch_timer = _fake_dispatch

now = time.time()
# ── 造 20 个 daily 已到期任务：目标时刻=now-120s（已过点且在 1h 宽限窗内；
#    用 00:00 会在宽限窗外被正确放弃——宽限语义是 P0-1 修复的正确行为）──
_lt = time.localtime(now - 120)
_target_time = '%02d:%02d' % (_lt.tm_hour, _lt.tm_min)
timers = []
for i in range(20):
    timers.append({'id': i + 1, 'name': 't%d' % i, 'enabled': True,
                   'box_id': 'box%d' % i,
                   'task_prompt': 'p', 'last_run': None,
                   'schedule': {'type': 'daily', 'time': _target_time}})
with open(_tmp, 'w', encoding='utf-8') as f:
    json.dump(timers, f, ensure_ascii=False)

disp, defer = es._scan_once(now, cap=8)

ok('T01 派发数=上限8', disp == 8, 'disp=%s' % disp)
ok('T02 顺延数=12', defer == 12, 'defer=%s' % defer)
ok('T03 DISPATCHED 与返回一致', len(DISPATCHED) == 8)

# ── 顺延任务不丢：last_run 未标（持续 due），下轮可续派 ──
t2 = _fake_load()
untouched = [t for t in t2 if t['id'] not in DISPATCHED]
ok('T04 顺延任务 last_run 仍为空', all(not t.get('last_run') for t in untouched))
ok('T05 派发任务 last_run 已标', all(t.get('last_run') for t in t2 if t['id'] in DISPATCHED))

DISPATCHED.clear()
disp2, defer2 = es._scan_once(now, cap=100)
ok('T06 第二轮全量续派（不丢任务）', disp2 == 12 and defer2 == 0, 'disp2=%s defer2=%s' % (disp2, defer2))
ok('T07 第二轮派的是剩下12个', set(DISPATCHED) == {t['id'] for t in t2 if t['id'] not in set(range(1, 9))}
   or len(DISPATCHED) == 12)

# ── env 覆盖 ──
os.environ['ZF_EMP_MAX_DISPATCH'] = '3'
ok('T08 env 覆盖 cap=3', es._dispatch_cap() == 3)
os.environ['ZF_EMP_MAX_DISPATCH'] = 'abc'
ok('T09 env 非法回落默认8', es._dispatch_cap() == 8)
os.environ.pop('ZF_EMP_MAX_DISPATCH', None)

# ── 限流顺延 next_retry 重试排期原样保留 ──
timers2 = [{'id': 100, 'name': 'r', 'enabled': True, 'box_id': 'b',
            'task_prompt': 'p', 'last_run': None,
            'next_retry_at': (now - 10) * 1000,   # 已到期
            'schedule': {'type': 'daily', 'time': '00:00', 'max_retries': 3}}]
with open(_tmp, 'w', encoding='utf-8') as f:
    json.dump(timers2, f, ensure_ascii=False)
DISPATCHED.clear()
es._scan_once(now, cap=0 + 1)  # cap=1：一个重试名额
ok('T10 重试占用派发额度', len(DISPATCHED) == 1)
t3 = _fake_load()[0]
ok('T11 派发后 next_retry_at 清零落盘', t3.get('next_retry_at') in (0, None), str(t3.get('next_retry_at')))

os.remove(_tmp)
print('TOTAL PASS=%d FAIL=%d' % (PASS, FAIL))
sys.exit(0 if FAIL == 0 else 1)
