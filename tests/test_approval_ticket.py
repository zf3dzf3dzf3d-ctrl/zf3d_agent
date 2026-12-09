#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/test_approval_ticket.py — 审批票据 v2 全套正反用例（bravo 车道 2026-12-06）
覆盖：签发/消费/重放/到期/凭证错+锁定/绑定四字段复核/TOCTOU 换包/scope 降级/
幂等签发/计数清零/peek 脱敏/strict 模式（子进程）。运行：
  python\\python.exe tests\\test_approval_ticket.py
"""
import io
import os
import sys
import subprocess

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'server'))
import approval_ticket as at  # noqa: E402
import hashlib as _h  # noqa: E402

_N = [0]


def _args_hash(s):
    """与票据模块同规格：sha256 前16位（args_hash 复核原语的测试侧实现）。"""
    return _h.sha256(str(s or '').encode('utf-8')).hexdigest()[:16]


def ok(cond, msg):
    _N[0] += 1
    if not cond:
        print('FAIL #%d: %s' % (_N[0], msg))
        sys.exit(1)
    print('  ok#%d %s' % (_N[0], msg))


# ---------- 1 签发与消费主路径 ----------
t1, exp1 = at.issue('T1', 'loop_s_7_123', 'write_file', '{"path":"a.txt"}', scope='fs_write')
ok(len(t1) == 16 and int(t1, 16) >= 0, '签发返回16hex凭证')
ok(exp1 > at.time.time(), 'expires_at 在未来')

p = at.peek('T1')
ok(p is not None and p.get('scope') == 'fs_write' and 'nonce' not in p,
   'peek 活票据带 scope 且不吐 nonce')

# 凭证错 1 次（未达锁定阈值）→ 仍 active
b1, r1, s1 = at.check_and_consume('T1', 'deadbeef' + '0' * 8, 'approve')
ok(b1 is False and r1 == 'bad ticket credential' and s1 is None, '错凭证被拒')
ok(at.peek('T1') is not None, '未锁定时票据仍在活区')

# 正确凭证 → 消费成功，snap 带 args_hash/scope（执行侧复核原语）
b2, r2, snap = at.check_and_consume('T1', t1, 'approve', bind={
    'run_id': 'loop_s_7_123', 'tool': 'write_file'})
ok(b2 is True and snap.get('scope') == 'fs_write' and snap.get('args_hash'),
   '正确凭证+run/tool绑定 → 消费成功，snap带回args_hash/scope')

# 重放（一次性语义）
b3, r3, _ = at.check_and_consume('T1', t1, 'approve')
ok(b3 is False and r3 == 'already consumed (one-time)', '重放被一次性闸门拦截')
ps = at.peek('T1')
ok(ps is not None and ps.get('status') == 'approved' and 'args_hash' not in ps,
   '封存区只留决议元数据（args_hash已摘除）')


# ---------- 2 幂等签发 ----------
ta, _ = at.issue('T2', 'loop_s_8_456', 'run_code', 'print(1)', scope='shell')
tb, _ = at.issue('T2', 'loop_s_8_456', 'run_code', 'print(1)', scope='shell')
ok(ta == tb, '活票据在位重复签发返回原凭证（幂等防覆盖）')
at.check_and_consume('T2', ta, 'reject', bind={'run_id': 'loop_s_8_456', 'tool': 'run_code'})
ok(at.peek('T2').get('status') == 'rejected', 'reject 决议落封存')

# ---------- 3 绑定复核：run_id / tool / args_hash(TOCTOU) / scope ----------
t3, _ = at.issue('T3', 'loop_s_9_789', 'write_file', '{"path":"secret.txt"}', scope='fs_write')
h = _args_hash('{"path":"secret.txt"}')
bad, r, _ = at.check_and_consume('T3', t3, 'approve', bind={'run_id': 'loop_s_999_000'})
ok(bad is False and r == 'bind mismatch: run_id', 'bind.run_id 不符拒绝')
ok(at.peek('T3') is not None, '绑定拒绝不消费票据（仍可正常决议）')

bad, r, _ = at.check_and_consume('T3', t3, 'approve', bind={'tool': 'run_code'})
ok(bad is False and r == 'bind mismatch: tool', 'bind.tool 不符拒绝')

# TOCTOU 换包：批的是 secret.txt，声明的是别的哈希
bad, r, _ = at.check_and_consume('T3', t3, 'approve',
                                 bind={'args_hash': _args_hash('{"path":"EVIL.txt"}')})
ok(bad is False and 'args_hash' in r, 'args_hash 换包(TOCTOU)拒绝')

bad, r, snap3 = at.check_and_consume('T3', t3, 'approve', bind={
    'run_id': 'loop_s_9_789', 'tool': 'write_file',
    'args_hash': h, 'scope': 'fs_write'})
ok(bad is True and snap3['args_hash'] == h, '四字段全符 → 消费成功')

# scope 降级重批：签发 fs_write，声明 shell
t4, _ = at.issue('T4', 'loop_s_10_111', 'write_file', 'x', scope='fs_write')
bad, r, _ = at.check_and_consume('T4', t4, 'approve', bind={'scope': 'shell'})
ok(bad is False and r == 'bind mismatch: scope', 'scope 降级重批拒绝')

# v2.1 S5：空 scope 票 + 伪造非空 scope 声明 = 拒绝（不存在的东西不能被声明）
t4b, _ = at.issue('T4B', 'loop_s_10_112', 'write_file', 'y')  # 未传 scope
bad, r, _ = at.check_and_consume('T4B', t4b, 'approve', bind={'scope': 'fs_write'})
ok(bad is False and 'no scope' in r, '空scope票伪造scope声明拒绝(v2.1 S5)')
# 空声明不被误伤：无 scope 声明仍正常消费
bad, r, snap4b = at.check_and_consume('T4B', t4b, 'approve', bind={
    'run_id': 'loop_s_10_112', 'tool': 'write_file',
    'args_hash': _args_hash('y')})
ok(bad is True, '空scope票+完整三字段声明正常消费')

# ---------- 4 防爆破锁定 ----------
at.MAX_CRED_FAILURES = 3  # 测试内调低阈值
t5, _ = at.issue('T5', 'loop_s_11_222', 'write_file', 'y')
for i in range(2):
    b, r, _ = at.check_and_consume('T5', 'ff' * 8, 'approve')
    ok(b is False and r == 'bad ticket credential', '错凭证 %d/3（未锁定）' % (i + 1))
b, r, _ = at.check_and_consume('T5', 'ff' * 8, 'approve')
ok(b is False and 'locked' in r, '第3次错凭证触发锁定')
ok(at.peek('T5') is None or at.peek('T5').get('status') == 'locked', '锁定后票据移封存区')
b, r, _ = at.check_and_consume('T5', t5, 'approve')
ok(b is False and r == 'already consumed (one-time)', '锁定后正确凭证也进不去')

# 正确凭证清零计数
t6, _ = at.issue('T6', 'loop_s_12_333', 'write_file', 'z')
at.check_and_consume('T6', 'aa' * 8, 'approve')
at.check_and_consume('T6', 'bb' * 8, 'approve')
b, r, _ = at.check_and_consume('T6', t6, 'approve')  # 计数应已被正确凭证清零过？否——此为首次正确
ok(b is True, '错2次后正确凭证仍消费成功（历史计数不误伤）')
ok('T6' not in at._CRED_FAILS, '消费后计数清零')

# ---------- 5 到期与未知 ----------
t7, _ = at.issue('T7', 'loop_s_13_444', 'write_file', 'w')
with at._LOCK:
    at._TICKETS['T7']['expires_at'] = at.time.time() - 1
b, r, _ = at.check_and_consume('T7', t7, 'approve')
ok(b is False and r == 'ticket expired', '过期票据拒绝并封存')

b, r, _ = at.check_and_consume('NOPE', '00' * 8, 'approve')
ok(b is False and r == 'unknown req_id', '未知 req_id 拒绝')

# ---------- 6 strict 模式（子进程，env 导入期生效）----------
code = (
    "import sys, os, hashlib; sys.path.insert(0, r'%s');"
    "import approval_ticket as at;"
    "h=hashlib.sha256(b's').hexdigest()[:16];"
    "t,_ = at.issue('S1','loop_s_14_555','write_file','s');"
    "b1,r1,_ = at.check_and_consume('S1', t, 'approve');"
    "b2,r2,snap = at.check_and_consume('S1', t, 'approve', bind={'run_id':'loop_s_14_555','tool':'write_file','args_hash':h});"
    "t2,_ = at.issue('S2','loop_s_14_556','write_file','s2');"
    "b3,r3,_ = at.check_and_consume('S2', t2, 'approve', bind={});"
    "b4,r4,_ = at.check_and_consume('S2', t2, 'approve', bind={'junk':'x'});"
    "b5,r5,_ = at.check_and_consume('S2', t2, 'approve', bind={'run_id':'loop_s_14_556','tool':'write_file'});"
    "b6,r6,_ = at.check_and_consume('S2', t2, 'approve', bind={'run_id':'','tool':'','args_hash':''});"
    "print('STRICT_RESULT', b1, r1, '|', b2, r2, '|', b3, r3, '|', b4, r4, '|', b5, r5, '|', b6, r6)"
) % os.path.join(os.path.dirname(__file__), '..', 'server')
env = dict(os.environ, ZF_APPROVAL_TICKET_REQUIRED='1')
out = subprocess.run([sys.executable, '-c', code], capture_output=True,
                     text=True, env=env, timeout=30)
line = [l for l in out.stdout.splitlines() if l.startswith('STRICT_RESULT')]
ok(bool(line) and 'bind declaration required' in line[0]
   and '| True' in line[0]
   and line[0].count('False') == 5, 'strict模式: 无bind/空dict/野dict/半dict/全空串全拒, 三字段全声明放行 (%s)' % (line[0][:140] if line else out.stderr[:100]))

# ---------- 7 stats/清理 ----------
st = at.stats()
ok(st.get('active') >= 0 and st.get('sealed') >= 0 and st.get('ttl') > 0, 'stats 观测面可用')
at.prune_sealed()
ok(True, 'prune_sealed 无异常')


print('ALL_PASS %d assertions' % _N[0])
