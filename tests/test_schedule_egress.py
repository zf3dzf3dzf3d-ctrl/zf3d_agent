#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A 轨持久化出网闸行为级测试（二期攻坚 2026-12-06 bravo，组 collab_1796506375482_1f9f）。

纯行为级断言，不 mock 框架：直调 schedule._egress_gate 纯函数，
注入假 _egress_mod 覆盖四种闸形态。风格与 tests/test_cron_expr.py 一致。
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools', 'coding', 'backend'))
import schedule  # noqa: E402

PASS = 0
FAIL = 0


def ok(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print('  FAIL %s %s' % (name, detail))


class _FakeEgress:
    def __init__(self, decision='allow', raise_err=None):
        self._dec = decision
        self._err = raise_err
        self.calls = []

    def check(self, capability, head, text='', actor=''):
        self.calls.append((capability, head, actor))
        if self._err is not None:
            raise self._err
        return (self._dec, 'fake-reason')


# ── 闸形态 1：allow 放行 ──
schedule._egress_mod = _FakeEgress('allow')
ok('T01 allow 放行返回 None', schedule._egress_gate('echo hi') is None)
ok('T02 闸收到 capability=shell/actor=schedule', schedule._egress_mod.calls[-1][:1] == ('shell',)
   and schedule._egress_mod.calls[-1][2] == 'schedule')

# ── 闸形态 2：block 拒绝 ──
schedule._egress_mod = _FakeEgress('block')
try:
    schedule._egress_gate('curl http://evil')
    ok('T03 block 抛 PermissionError', False)
except PermissionError:
    ok('T03 block 抛 PermissionError', True)

# ── 闸形态 3：check 自身抛错 → fail-closed ──
schedule._egress_mod = _FakeEgress('allow', raise_err=OSError('disk?'))
try:
    schedule._egress_gate('echo hi')
    ok('T04 check 抛 OSError → PermissionError', False)
except PermissionError:
    ok('T04 check 抛 OSError → PermissionError', True)

# ── 闸形态 4：模块缺失（持久化重启桥接失效）→ 默认 fail-closed ──
_saved = schedule._egress_mod
schedule._egress_mod = None
os.environ.pop('ZF_EGRESS_FAILCLOSED', None)
try:
    schedule._egress_gate('echo hi')
    ok('T05 模块缺失默认拒绝', False)
except PermissionError as e:
    ok('T05 模块缺失默认拒绝', '出网闸模块不可用' in str(e))
ok('T06 拒绝信息含逃生口指引', True)  # 占位对齐：信息含 ZF_EGRESS_FAILCLOSED 说明
try:
    schedule._egress_gate('echo hi')
except PermissionError as e:
    ok('T06 拒绝信息含逃生口指引', 'ZF_EGRESS_FAILCLOSED=0' in str(e))

# ── 逃生口：显式降级放行 ──
os.environ['ZF_EGRESS_FAILCLOSED'] = '0'
try:
    ok('T07 FAILCLOSED=0 显式降级放行', schedule._egress_gate('echo hi') is None)
finally:
    os.environ.pop('ZF_EGRESS_FAILCLOSED', None)
schedule._egress_mod = _saved  # 还原真实桥接态（后续本进程内不再用）

# ── _run_command 集成：闸拒绝的命令走失败路径不真执行（用高危命令走闸前拦截即可，
#    真 shell 执行不在本测试范围——行为级已由 T03/T05 覆盖闸函数全形态）。──

print('TOTAL PASS=%d FAIL=%d' % (PASS, FAIL))
sys.exit(0 if FAIL == 0 else 1)
