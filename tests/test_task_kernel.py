# -*- coding: utf-8 -*-
"""tests/test_task_kernel.py - 统一编排内核 task_kernel 全量断言测试。
覆盖：schema 归一化 / 幂等提交 / 背压闸 / 统一租约(TTL) / 死锁检测(等待图找环) /
timeline / kernel_stats / dispatch_swarm 网关桥接（防递归实查）。
跑法：python\\python.exe tests\\test_task_kernel.py  （ALL PASS 即绿）
"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server'))
import task_kernel as tk

PASS = []
FAIL = []


def check(name, cond, detail=''):
    if cond:
        PASS.append(name)
    else:
        FAIL.append('%s %s' % (name, detail))
        print('FAIL: %s %s' % (name, detail))


# ---------- 1. schema 归一化 ----------
t, w = tk.normalize_task({'goal': '写一个文件', 'context': 'ctx', 'priority': 'high', 'hack_key': 1})
check('schema.goal_ok', t['goal'] == '写一个文件')
check('schema.default_track', t['track'] == 'auto')
check('schema.priority_pass', t['priority'] == 'high')
check('schema.unknown_key_dropped', any('hack_key' in x for x in w))
check('schema.version', t['schema_version'] == 1)

t2, w2 = tk.normalize_task({'goal': 'x', 'max_retries': '3'})
check('schema.str_int_coerce', t2['max_retries'] == 3 and any('max_retries' in x for x in w2))

try:
    tk.normalize_task({'context': 'no goal'})
    check('schema.missing_goal_raises', False, '未抛')
except ValueError:
    check('schema.missing_goal_raises', True)

try:
    tk.normalize_task({'goal': 'x', 'depends_on': ['abc']})
    check('schema.bad_dep_raises', False, '未抛')
except ValueError:
    check('schema.bad_dep_raises', True)

t3, _ = tk.normalize_task({'goal': 'x' * 30000})
check('schema.truncate_goal', len(t3['goal']) == 20000)

t4, w4 = tk.normalize_task({'goal': 'x', 'priority': 'urgent'})
check('schema.bad_prio_fallback', t4['priority'] == 'normal' and any('priority' in x for x in w4))

# 批量 + 环检测
try:
    tk.normalize_tasks([{'goal': 'a', 'depends_on': [2]}, {'goal': 'b', 'depends_on': [1]}])
    check('dag.cycle_raises', False, '未抛')
except ValueError as e:
    check('dag.cycle_raises', '成环' in str(e))

try:
    tk.normalize_tasks([{'goal': 'a', 'depends_on': [3]}])
    check('dag.oob_raises', False, '未抛')
except ValueError as e:
    check('dag.oob_raises', '越界' in str(e))

try:
    tk.normalize_tasks([{'goal': 'a', 'depends_on': [1]}])
    check('dag.self_raises', False, '未抛')
except ValueError:
    check('dag.self_raises', True)

ts, ws = tk.normalize_tasks([{'goal': 'a', 'depends_on': [2]}, {'goal': 'b'}, {'goal': 'c', 'depends_on': [2]}])
check('dag.valid_batch', len(ts) == 3 and ts[0]['depends_on'] == [2] and ts[2]['depends_on'] == [2])

# ---------- 2. 幂等提交 ----------
calls = {'n': 0}


def _fake_submit(tasks, model_name=None, shared_context='', allowed_tools=None):
    calls['n'] += 1
    return 'sw-fake-%d' % calls['n']


b1, r1 = tk.submit_idempotent(_fake_submit, [{'goal': 'g', 'idempotency_key': 'k-test-1'}])
check('idem.first_submit', r1 is False and b1 == 'sw-fake-1' and calls['n'] == 1)
b2, r2 = tk.submit_idempotent(_fake_submit, [{'goal': 'g', 'idempotency_key': 'k-test-1'}])
check('idem.replay_no_exec', r2 is True and b2 == b1 and calls['n'] == 1, 'calls=%d' % calls['n'])
check('idem.lookup', tk.idem_lookup('k-test-1') == b1)
check('idem.forget_then_resubmit', tk.idem_forget('k-test-1') and tk.submit_idempotent(_fake_submit, [{'goal': 'g', 'idempotency_key': 'k-test-1'}])[0] != b1)
b3, r3 = tk.submit_idempotent(_fake_submit, [{'goal': 'g'}])
check('idem.no_key_passthrough', r3 is False and calls['n'] == 3)

# [alpha复审整改 2026-12-06] 幂等 TOCTOU：fn_submit 全程持锁后，并发同 key 首提只放一个进宿主
import threading as _th
_conc_calls = {'n': 0}
_conc_lk = _th.Lock()

def _slow_submit(tasks, model_name=None, shared_context='', allowed_tools=None):
    with _conc_lk:
        _conc_calls['n'] += 1
    time.sleep(0.15)  # 拉宽窗口：旧实现查重/提交两段锁之间，第二调用方会在此并发跑 fn_submit
    return 'sw-conc-%d' % _conc_calls['n']

_conc_res = []

def _conc_worker():
    _conc_res.append(tk.submit_idempotent(_slow_submit,
                                          [{'goal': 'g', 'idempotency_key': 'k-conc-1'}]))

_t1 = _th.Thread(target=_conc_worker)
_t2 = _th.Thread(target=_conc_worker)
_t1.start(); _t2.start(); _t1.join(); _t2.join()
_replays = sorted(r[1] for r in _conc_res)
_bids = set(r[0] for r in _conc_res)
check('idem.concurrent_no_double_exec',
      _conc_calls['n'] == 1 and _replays == [False, True] and len(_bids) == 1,
      'n=%d replays=%r bids=%r' % (_conc_calls['n'], _replays, _bids))
tk.idem_forget('k-conc-1')

# [2026-12-06 交叉复审] idem_call 原语：lookup→执行→绑定原子化通用形态（flow 等宿主改造用）
_c2 = {'n': 0}

def _slow_fn(tag):
    _c2['n'] += 1
    time.sleep(0.1)
    return 'run-%s-%d' % (tag, _c2['n'])

_ic_res = []

def _ic_w():
    _ic_res.append(tk.idem_call(['k-idemcall-1'], _slow_fn, 'a'))

def _ic_w2():
    _ic_res.append(tk.idem_call(['k-idemcall-1'], _slow_fn, 'b'))

_it1 = _th.Thread(target=_ic_w)
_it2 = _th.Thread(target=_ic_w2)
_it1.start(); _it2.start(); _it1.join(); _it2.join()
check('idemcall.concurrent_atomic',
      _c2['n'] == 1 and sorted(x[1] for x in _ic_res) == [False, True]
      and len(set(x[0] for x in _ic_res)) == 1,
      'n=%d res=%r' % (_c2['n'], _ic_res))
_r_solo = tk.idem_call([], _slow_fn, 'solo')
check('idemcall.empty_keys_passthrough', _r_solo[1] is False and _c2['n'] == 2, str(_r_solo))
tk.idem_forget('k-idemcall-1')

# idem_bind（宿主侧绑定）
tk.idem_bind(['k-bind-1'], 'sw-bound')
check('idem.bind_lookup', tk.idem_lookup('k-bind-1') == 'sw-bound')

# ---------- 3. 背压闸 ----------
g = tk.InFlightGate(name='t-gate', max_concurrency=2)
check('gate.acq1', g.acquire() is True)
check('gate.acq2', g.acquire() is True)
check('gate.reject_overload', g.acquire() is False)  # reject 模式超载
g.release()
check('gate.acq_after_release', g.acquire() is True)
g.release(); g.release()
check('gate.stats_zero', g.stats()['inflight'] == 0, str(g.stats()))
# 观测计数不受 max 限制
g.hit(); g.hit(); g.hit()
check('gate.observe_no_limit', g.stats()['inflight'] == 3, str(g.stats()))
# shared 单例
gs1 = tk.InFlightGate.shared('t-shared', 5)
gs2 = tk.InFlightGate.shared('t-shared')
check('gate.shared_singleton', gs1 is gs2)
# queue 模式等待+超时
gq = tk.InFlightGate(name='t-queue', max_concurrency=1, mode='queue')
gq.acquire()
tq0 = time.time()
got = gq.acquire(timeout=0.3)
elapsed = time.time() - tq0
check('gate.queue_timeout', got is False and 0.2 < elapsed < 2.0, 'got=%r elapsed=%.2f' % (got, elapsed))
gq.release()
check('gate.queue_acquire_after_release', gq.acquire(timeout=1) is True)
gq.release()

# [alpha复审整改 2026-12-06] try_acquire（缺陷4补方法）：零等待拿槽位，queue 模式满载也立即 False 不阻塞
gt = tk.InFlightGate(name='t-tryacq', max_concurrency=1)
check('gate.try_acquire_ok', gt.try_acquire() is True)
check('gate.try_acquire_full_reject', gt.try_acquire() is False)  # 满载零等待拒绝（queue 模式也不等）
gt.release()
check('gate.try_acquire_after_release', gt.try_acquire() is True)
gt.release()
check('gate.try_acq_rel_paired', gt.stats()['inflight'] == 0, str(gt.stats()))

# ---------- 4. 统一租约 ----------
lm = tk.LeaseManager(ttl_s=60)
ok1, c1 = lm.acquire('b1:t1', ['a.txt', 'B\\C.txt'])
check('lease.acq_ok', ok1 and not c1)
ok2, c2 = lm.acquire('b2:t2', ['a.txt'])
check('lease.conflict', not ok2 and c2 and c2[0]['holder'] == 'b1:t1')
# 路径归一化：同一路径不同写法算同一租约
ok3, _ = lm.acquire('b3:t3', ['./b/c.txt'])
check('lease.norm_path_conflict', not ok3)
# [alpha复审整改 2026-12-06] 路径归一化碰撞：'.env' 不得变 'env'（旧 lstrip('./') 按字符剥，探针实锤）
lm.acquire('be:t1', ['.env'])
ok5, _c5 = lm.acquire('be:t2', ['env'])
check('lease.dotenv_not_collide', ok5 is True, str(lm.scan()))
# '..\\x' 不得被剥成 'x'
lm.acquire('be:t3', ['..\\x'])
ok6, _c6 = lm.acquire('be:t4', ['x'])
check('lease.parentdir_not_collide', ok6 is True, str(lm.scan()))
lm.release('be:t1'); lm.release('be:t2'); lm.release('be:t3'); lm.release('be:t4')
# 续约
check('lease.renew', lm.renew('b1:t1', ['a.txt']) == 1)
check('lease.renew_not_owner', lm.renew('b9:t9', ['a.txt']) == 0)
# TTL 过期回收
lm2 = tk.LeaseManager(ttl_s=30)
lm2.acquire('b1:t1', ['gone.txt'])
lm2._leases['gone.txt']['ts'] = time.time() - 3600  # 人为老化
snap = lm2.scan()
check('lease.ttl_expired_reclaimed', all(s['path'] != 'gone.txt' for s in snap) and lm2.stats()['expired_total'] == 1)
# release 全释放
lm.release('b1:t1')
check('lease.release_all', lm.stats()['active'] == 0, str(lm.stats()))
# 原子性：组内一冲突则全不登记
lm.acquire('b1:t1', ['x1.txt', 'x2.txt'])
ok4, _ = lm.acquire('b2:t2', ['x2.txt', 'y1.txt'])
check('lease.atomic_group', not ok4 and lm.scan().get('y1.txt') is None if isinstance(lm.scan(), dict) else not ok4)

# ---------- 5. 死锁检测（等待图） ----------
tk.wf_register_wait('A', ['B'])
tk.wf_register_wait('B', ['A'])
d = tk.deadlock_scan()
check('deadlock.cycle_found', len(d['cycles']) >= 1, str(d))
tk.wf_register_wait('C', ['A'])  # C 等 A，A/B 成环——C 不在环上
d2 = tk.deadlock_scan()
check('deadlock.cycle_persist', len(d2['cycles']) >= 1)
tk.wf_register_wait('A', [])  # A 就绪，环断
d3 = tk.deadlock_scan()
check('deadlock.cycle_broken', len(d3['cycles']) == 0, str(d3))
# 无心跳卡死
tk.wf_heartbeat('stale-node')
tk._NODE_TS['stale-node'] = time.time() - 99999  # 人为老化
d4 = tk.deadlock_scan()
check('deadlock.stuck_found', any(s['id'] == 'stale-node' for s in d4['stuck']), str(d4['stuck']))
# [alpha复审整改 2026-12-06] 双环共享节点（回溯清灰修复验证）：
# 旧实现弹栈即 BLACK——A/B 环先扫完把 Y 染黑，从 Z 起扫跳过 Y → 第二环 Z-Y-Z 漏检（tmp 探针实证 truth=2 old=1）
tk.wf_register_wait('X', ['Y'])
tk.wf_register_wait('Y', ['X', 'Z'])
tk.wf_register_wait('Z', ['Y'])
d_dbl = tk.deadlock_scan()
check('deadlock.two_rings_shared_node', len(d_dbl['cycles']) >= 2, str(d_dbl['cycles']))
d_dbl2 = tk.deadlock_scan()
check('deadlock.two_rings_rescan', len(d_dbl2['cycles']) >= 2, str(d_dbl2['cycles']))
tk.wf_remove('X'); tk.wf_remove('Y'); tk.wf_remove('Z')
tk.wf_remove('stale-node')
tk.wf_remove('A'); tk.wf_remove('B'); tk.wf_remove('C')

# ---------- 6. timeline ----------
tk.tl_record('tr-x', 'submit', 'batch/sw-1', 'running')
tk.tl_record('tr-x', 'lease', 'a.txt', 'ok')
tl = tk.timeline('tr-x')
check('tl.record_get', 'sw-1' in tl and 'a.txt' in tl and '2 条事件' in tl, tl[:80])
check('tl.empty', '(无事件)' in tk.timeline('tr-none'))

# ---------- 7. kernel_stats 总览 ----------
st = tk.kernel_stats()
check('stats.keys', all(k in st for k in ('schema_version', 'gate', 'leases', 'idempotency', 'wait_graph', 'bridge', 'timeline_traces')), str(list(st.keys())))
check('stats.schema_v', st['schema_version'] == 1)

# ---------- 8. dispatch_swarm 网关桥接（防递归实查 + 行为兼容） ----------
try:
    import dispatch_swarm as ds
    _HAS_DS = True
except Exception as e:
    print('SKIP dispatch_swarm import: %r' % e)
    _HAS_DS = False

if _HAS_DS:
    import threading
    # shadow 默认模式：旧表结果为准
    ok_a, _ = ds._lease_acquire('bx', 't1', ['p1.txt'])
    check('bridge.gw_acq', ok_a is True)
    ok_b, cf = ds._lease_acquire('bx', 't2', ['p1.txt'])
    check('bridge.gw_conflict', not ok_b and cf and cf[0]['holder'] == 'bx:t1')
    # 防递归实查：_lease_acquire_legacy 不存在网关分流（直接查代码对象字节码无 task_kernel 引用）
    import types
    legacy_names = ds._lease_acquire_legacy.__code__.co_names
    check('bridge.no_recursion_legacy', 'task_kernel' not in legacy_names and '_lease_acquire' not in legacy_names, str(legacy_names))
    rel_names = ds._lease_release_legacy.__code__.co_names
    check('bridge.no_recursion_rel', '_lease_release' not in rel_names, str(rel_names))
    # 释放对称
    ds._lease_release('bx', 't1')
    ok_c, _ = ds._lease_acquire('bx', 't2', ['p1.txt'])
    check('bridge.release_frees', ok_c is True)
    ds._lease_release('bx', 't2')
    # 内核侧 shadow 镜像一致性（acquire 走网关后内核表应同样持有——shadow 双写）
    if os.environ.get('ZF_KERNEL_LEASE_BRIDGE', 'shadow') != 'off' and tk.kernel_enabled():
        ok_d, _ = ds._lease_acquire('bx', 't3', ['mirror.txt'])
        k_has = any(s['holder'] == 'bx:t3' for s in tk.LEASES.scan())
        check('bridge.shadow_mirror', ok_d and k_has, 'ok_d=%r kernel=%s' % (ok_d, tk.LEASES.scan()[:3]))
        ds._lease_release('bx', 't3')
        k_has2 = any(s['holder'] == 'bx:t3' for s in tk.LEASES.scan())
        check('bridge.shadow_release_mirror', not k_has2)
    # 并发压测：8 线程抢同一路径，最终只有 1 个持有者
    res = []
    def _race(i):
        okx, _c = ds._lease_acquire('race', 't%d' % i, ['race.txt'])
        res.append(okx)
    ths = [threading.Thread(target=_race, args=(i,)) for i in range(8)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    winners = sum(1 for r in res if r)
    check('bridge.race_single_winner', winners == 1, 'winners=%d' % winners)
    ds._LEASES.clear(); tk.LEASES.release('race:t0') if any(s['holder'].startswith('race:') for s in tk.LEASES.scan()) else None
    # kernel_enabled 开关
    os.environ['ZF_TASK_KERNEL'] = '0'
    check('gate.kernel_disabled', ds._kernel_gate() is False)
    os.environ['ZF_TASK_KERNEL'] = '1'
    check('gate.kernel_enabled', ds._kernel_gate() is True)

# ---------- 汇总 ----------
print('')
print('=' * 46)
print('PASS=%d FAIL=%d' % (len(PASS), len(FAIL)))
if FAIL:
    print('FAILURES:')
    for f in FAIL:
        print('  - %s' % f)
    sys.exit(1)
print('ALL PASS')
sys.exit(0)
