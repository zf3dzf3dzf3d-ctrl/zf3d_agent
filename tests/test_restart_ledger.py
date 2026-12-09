#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/test_restart_ledger.py - 重启待办台账机制测试（退出码 0 = 通过）

覆盖：
1. 登记 → pending
2. 同周期幂等：重复 mark 不产生新条目
3. BOOT 变化（模拟真重启）→ pending 变 awaiting_verify，绝不允许直接 confirm
4. 未重启就 confirm → 拒绝且 needs_reboot=True
5. 重启后 confirm 无证据 → 拒绝
6. 重启后 confirm 带证据 → verified
7. 堆积阈值（>=10）→ alert=True + 强提醒文案
8. dismiss 带原因 → 终态
9. 已闭环文件再改 → 新待办周期
"""
import importlib
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))

PASS = 0
FAIL = []

def check(name, cond, detail=''):
    global PASS
    if cond:
        PASS += 1
        print('  PASS %s' % name)
    else:
        FAIL.append('%s %s' % (name, detail))
        print('  FAIL %s %s' % (name, detail))

# 独立临时台账，不污染真实 server/logs
tmpdir = tempfile.mkdtemp(prefix='rsl_')

import restart_ledger as RL
importlib.reload(RL)
RL._LEDGER = os.path.join(tmpdir, 'restart_ledger.jsonl')

BOOT_A = '1001'   # 第一个进程
BOOT_B = '2002'   # 重启后的新进程
cur = [BOOT_A]   # 可变的"当前进程"
RL.boot_id = lambda: cur[0]   # 打桩：模拟进程换 PID

print('== 1. mark → pending ==')
r = RL.mark_reboot_required('server/path_guard.py', reason='只读清单守卫改动', source='manual')
check('mark ok', r.get('ok') is True, str(r))
st = RL.get_status()
check('pending_count=1', st['stats']['pending_count'] == 1, str(st['stats']))
check('status=pending', st['pending'][0]['status'] == 'pending')
check('marked_boot=BOOT_A', st['pending'][0]['marked_boot'] == BOOT_A)
check('no alert below threshold', st['alert'] is False)

print('== 2. 同周期幂等 ==')
RL.mark_reboot_required('server/path_guard.py', reason='第二处改动', source='tool_handler')
st = RL.get_status()
check('still pending_count=1', st['stats']['pending_count'] == 1, str(st['stats']))
check('reason refreshed', '第二处改动' in (st['pending'][0].get('reason') or ''), st['pending'][0].get('reason'))

print('== 3. 未重启 confirm → 拒绝 needs_reboot ==')
r = RL.confirm_verified(file='server/path_guard.py', evidence='随便什么证据')
check('rejected', r.get('ok') is False, str(r))
check('needs_reboot=True', r.get('needs_reboot') is True, str(r))

print('== 4. 真重启（BOOT 变化）→ awaiting_verify ==')
cur[0] = BOOT_B
st = RL.get_status()
check('status=awaiting_verify', st['pending'][0]['status'] == 'awaiting_verify' if st['pending'] else
      (st['awaiting_verify'][0]['status'] == 'awaiting_verify'), str(st['stats']))
check('moved to awaiting_verify', len(st['awaiting_verify']) == 1 and len(st['pending']) == 0, str(st['stats']))

print('== 5. 重启后 confirm 无证据 → 拒绝 ==')
r = RL.confirm_verified(file='server/path_guard.py', evidence='   ')
check('rejected', r.get('ok') is False, str(r))
check('evidence required msg', 'evidence required' in r.get('error', ''), r.get('error'))

print('== 6. confirm 带证据 → verified ==')
r = RL.confirm_verified(file='server/path_guard.py',
                        evidence='py tests/test_path_guard.py 退出码 0；GET /api/hot-reload/status effective=true')
check('verified ok', r.get('ok') is True and r.get('verified') is True, str(r))
st = RL.get_status()
check('verified_count=1', st['stats']['verified_count'] == 1, str(st['stats']))
check('evidence preserved', 'effective=true' in (st['recent_verified'][0].get('evidence') or ''))

print('== 7. 堆积阈值 alert（默认 10）==')
for i in range(10):
    RL.mark_reboot_required('server/mod_%d.py' % i, reason='堆积测试', source='manual')
st = RL.get_status()
check('pending_count=10', st['stats']['pending_count'] == 10, str(st['stats']))
check('alert=True', st['alert'] is True)
check('alert message 提到重启', '重启' in st['alert_message'], st['alert_message'])
check('threshold=10', st['threshold'] == 10)
# 降到阈值下
RL.dismiss_item(file='server/mod_9.py', reason='测试豁免', by='user')
st = RL.get_status()
check('alert=False at 9', st['alert'] is False and st['stats']['pending_count'] == 9, str(st['stats']))

print('== 8. 已闭环文件再改 → 新待办周期 ==')
cur[0] = BOOT_A  # 不可能回退，但打桩允许；关键是 marked_boot 换新
RL.mark_reboot_required('server/path_guard.py', reason='新一轮改动')
st = RL.get_status()
# mod_0..8 在 BOOT_B 登记、当前 BOOT_A → 已重启过 → awaiting_verify(9)；
# path_guard 新周期 marked_boot=BOOT_A=当前 → pending(1)。这才是正确语义。
check('new pending for same file', st['stats']['pending_count'] == 1 and
      st['stats']['awaiting_verify_count'] == 9, str(st['stats']))
newest = [i for i in st['pending'] if i['file'] == 'server/path_guard.py']
check('new cycle marked under BOOT_A', newest and newest[0]['marked_boot'] == BOOT_A and
      newest[0]['status'] == 'pending', str(newest[:1]))

print('== 9. 损坏行容错 ==')
with open(RL._LEDGER, 'a', encoding='utf-8') as f:
    f.write('{"broken json...\n')
st = RL.get_status()
check('survives corrupt line', st.get('ok') is True, str(st)[:200])

print('== 10. 摘要 ==')
print('PASS=%d FAIL=%d' % (PASS, len(FAIL)))
if FAIL:
    for f_ in FAIL:
        print('  FAILED: %s' % f_)
    sys.exit(1)
print('ALL GREEN')
sys.exit(0)
