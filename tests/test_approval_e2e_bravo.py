#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""审批票据×状态机 E2E 探针（bravo 车道 2026-12-06）
真跑 loop_s.request_approval 阻塞等待 + resolve_approval 票据闸门全链路：
  E1 错凭证决议被拒(状态机仍 pending)
  E2 绑定不符(run_id)决议被拒
  E3 正确凭证+绑定决议通过 → 阻塞线程拿到 'approved'
  E4 事件流含 approval_request(带ticket)/approval_resolved
  E5 list_approvals 脱敏(args 原文不出接口, 有 args_len+ticket)
  E6 二次决议幂等拒绝（状态机层）
跑法: python tests\test_approval_e2e_bravo.py → ALL_PASS
"""
import os
import sys
import time
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))
import loop_s  # noqa: E402

# ---- 测试脚手架：替身 run/_emit/get_run（单测状态机，不起真循环）----
_events = []
RUN = {'run_id': 'loop_s_77_1700000000000', 'status': 'running'}
loop_s._emit = lambda r, t, d=None: _events.append((t, d))
loop_s.get_run = lambda rid: RUN if rid == RUN['run_id'] else None

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS' if cond else 'FAIL'), '-', name)


def wait_pending(timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        items = loop_s.list_approvals(status='pending')
        if items:
            return items[0]
        time.sleep(0.05)
    return None


# ---- 场景1：错凭证 ----
res = {}


def waiter1():
    res['r'] = loop_s.request_approval(
        RUN, {'function': {'name': 'run_code',
                           'arguments': '{"code":"print(1)"}'}}, {})


th = threading.Thread(target=waiter1)
th.start()
it = wait_pending()
check('E1-pre approval created with ticket', bool(it) and bool(it.get('ticket')))
ok, a = loop_s.resolve_approval(it['req_id'], 'approve', '', ticket='0123456789abcdef')
check('E1 wrong ticket rejected, still pending',
      ok is False and a is None
      and loop_s.list_approvals(status='pending')[0]['req_id'] == it['req_id'])

# ---- 场景2：绑定不符（run_id 声明错） ----
ok, a = loop_s.resolve_approval(it['req_id'], 'approve', '',
                                ticket=it['ticket'],
                                bind={'run_id': 'loop_s_99_1', 'tool': 'run_code'})
check('E2 bind run_id mismatch rejected', ok is False and a is None)

# ---- 场景3：正确凭证+绑定 → 线程拿到 approved ----
ok, a = loop_s.resolve_approval(it['req_id'], 'approve', 'looks good',
                                ticket=it['ticket'],
                                bind={'run_id': RUN['run_id'], 'tool': 'run_code'})
check('E3 correct ticket+bind resolved approved',
      ok is True and bool(a) and a['status'] == 'approved')
th.join(timeout=3)
check('E3b blocked thread returned approved', res.get('r') == 'approved')

# ---- E4 事件流 ----
types = [t for t, _ in _events]
req_ev = next((d for t, d in _events if t == 'approval_request'), {})
check('E4 events approval_request(with ticket)+approval_resolved',
      'approval_request' in types and 'approval_resolved' in types
      and bool(req_ev.get('ticket')))

# ---- E5 列表脱敏 ----
items = loop_s.list_approvals()
mine = next((x for x in items if x['req_id'] == it['req_id']), {})
check('E5 list redacts raw args, keeps args_len+ticket',
      'args' not in mine and 'args_len' in mine and bool(mine.get('ticket')))

# ---- E6 二次决议幂等 ----
ok, a = loop_s.resolve_approval(it['req_id'], 'reject', '', ticket=it['ticket'])
check('E6 second resolve idempotent-rejected', ok is False)

fails = [n for n, okk in RESULTS if not okk]
print('TOTAL %d / FAIL %d' % (len(RESULTS), len(fails)))
print('ALL_PASS' if not fails else 'FAILED: %s' % fails)
sys.exit(0 if not fails else 1)
