#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""审批票据强化测试（bravo 车道 2026-12-06）——12 断言
跑法: python tests\\test_approval_ticket_bravo.py  → ALL_PASS / 退出码非0
覆盖: 签发凭证/脱敏探视/凭证不符/绑定不符(两向)/一次性消费/重放拦截/
      过期拒绝/未知票据/legacy兼容/会话提取/封存修剪
审计桩: 注入 FakeAudit 替身，不污染真实审计链文件。
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))
import approval_ticket as at  # noqa: E402


class FakeAudit:
    """审计替身：记录 record() 调用，替代真实 audit_chain。"""

    def __init__(self):
        self.records = []

    def record(self, kind, action, detail=None, actor='system', level='info'):
        self.records.append({'kind': kind, 'action': action,
                             'level': level, 'detail': detail})


FAKE = FakeAudit()
at._audit = FAKE  # 注入替身（降级分支的另一路径由模块内部 warning 覆盖）

RESULTS = []


def check(name, cond):
    RESULTS.append((name, bool(cond)))
    print(('PASS' if cond else 'FAIL'), '-', name)


# ---- 清场 ----
at._TICKETS.clear()
at._SEALED.clear()
FAKE.records.clear()

# A1 签发：16位hex凭证、不等于req_id、有过期时间
t1, exp1 = at.issue('apr_1_100', 'loop_s_7_123', 'run_code', 'print(1)')
check('A1 issue returns 16-hex credential != req_id with expiry',
      isinstance(t1, str) and len(t1) == 16 and t1 != 'apr_1_100'
      and exp1 > time.time())

# A2 活票据探视：吐 ticket/args_hash，绝不吐 nonce/args 原文
pv = at.peek('apr_1_100')
check('A2 peek active redacts nonce & raw args',
      bool(pv) and pv.get('ticket') == t1 and bool(pv.get('args_hash'))
      and 'nonce' not in pv and 'args' not in pv)

# A3 凭证不符：拒绝 + warn 审计
ok, why, snap = at.check_and_consume('apr_1_100', 'deadbeef00000000', 'approve')
check('A3 bad credential rejected + audit warn',
      ok is False and snap is None
      and any(r['action'] == 'ticket_bad_credential' and r['level'] == 'warn'
              for r in FAKE.records))

# A4 绑定不符（run_id 不一致）
ok, why, _ = at.check_and_consume('apr_1_100', t1, 'approve',
                                  bind={'run_id': 'loop_s_99_999',
                                        'tool': 'run_code'})
check('A4 bind run_id mismatch rejected',
      ok is False and why == 'bind mismatch: run_id')

# A5 绑定不符（tool 不一致）
ok, why, _ = at.check_and_consume('apr_1_100', t1, 'approve',
                                  bind={'run_id': 'loop_s_7_123',
                                        'tool': 'net'})
check('A5 bind tool mismatch rejected',
      ok is False and why == 'bind mismatch: tool')

# A6 正确消费：绑定齐全通过 + 封存 + consume 审计 + 封存视图无 args_hash
ok, why, snap = at.check_and_consume('apr_1_100', t1, 'approve',
                                     bind={'run_id': 'loop_s_7_123',
                                           'tool': 'run_code'})
sealed_view = at.peek('apr_1_100')
check('A6 consume ok + sealed one-time + audit consume',
      ok is True and bool(snap) and snap.get('tool') == 'run_code'
      and bool(sealed_view) and sealed_view.get('status') == 'approved'
      and 'args_hash' not in (sealed_view or {})
      and any(r['action'] == 'ticket_consume' for r in FAKE.records))

# A7 重放拦截：票据已消费，二次决议（凭证正确）也拒绝
ok, why, snap = at.check_and_consume('apr_1_100', t1, 'reject')
check('A7 replay blocked (one-time semantics)',
      ok is False and 'already consumed' in why and snap is None
      and any(r['action'] == 'ticket_replay_block' for r in FAKE.records))

# A8 过期拒绝
t2, _ = at.issue('apr_2_200', 'loop_s_8_456', 'net', 'GET x')
at._TICKETS['apr_2_200']['expires_at'] = time.time() - 1
ok, why, snap = at.check_and_consume('apr_2_200', t2, 'approve')
check('A8 expired rejected + audit',
      ok is False and why == 'ticket expired' and snap is None
      and any(r['action'] == 'ticket_expired_reject' for r in FAKE.records))

# A9 未知票据
ok, why, _ = at.check_and_consume('apr_nope_0', 'whatever', 'approve')
check('A9 unknown req_id rejected', ok is False and why == 'unknown req_id')

# A10 legacy 兼容：bind=None 跳过绑定复核（旧调用方零改动可用）
t3, _ = at.issue('apr_3_300', 'loop_s_9_789', 'write_file', 'data')
ok, why, snap = at.check_and_consume('apr_3_300', t3, 'reject', bind=None)
check('A10 legacy bind=None consume ok', ok is True
      and snap.get('session') == 'loop_s_9')

# A11 会话提取语义
check('A11 session derived from run_id prefix',
      at._session_of('loop_s_42_111222') == 'loop_s_42'
      and at._session_of('weird_run') == 'weird_run')

# A12 封存修剪 + 观测
for i in range(500):
    at._SEALED['s%d' % i] = {'req_id': 's%d' % i, 'sealed_at': i}
at.prune_sealed()
st = at.stats()
check('A12 prune_sealed caps at 400 + stats sane',
      len(at._SEALED) <= 400 and st['sealed'] <= 400 and st['ttl'] >= 30)

# ---- 汇总 ----
fails = [n for n, okk in RESULTS if not okk]
print('TOTAL %d / FAIL %d' % (len(RESULTS), len(fails)))
print('ALL_PASS' if not fails else 'FAILED: %s' % fails)
sys.exit(0 if not fails else 1)
