# -*- coding: utf-8 -*-
# [收敛共识② 2026-12-03 bravo] 自 tmp/verify_highb.py 收编入回归套件（内容原样，相对路径按 cwd=项目根 设计）。
# 单跑：python\python.exe -X utf8 tests/test_verify_highb.py   （工作目录必须是项目根）
# 全套：python\python.exe -X utf8 tests/run_regression_all.py
"""临时：B-05~B-10 高危修复行为验证。用完即删。"""
import io
import re
import sys

BASE = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0'
ok_all = True

def check(name, cond, detail=''):
    global ok_all
    print(('PASS' if cond else 'FAIL'), '|', name, ('| ' + detail if detail else ''))
    if not cond:
        ok_all = False

def src(rel):
    with io.open(BASE + '\\' + rel, encoding='utf-8') as f:
        return f.read()

# ---------- B-05: 两段式（登记全→锁外投递） ----------
s = src(r'server\dispatch_swarm.py')
m = re.search(r'_pending = \[\].*?for tid, task, _task_allow in _pending:', s, re.S)
check('B-05 存在 _pending 两段式结构', bool(m))
if m:
    blk = m.group(0)
    # 三个 append 都必须包在 with _LOCK 里
    n_append = blk.count("batch['tasks'].append(task)")
    n_locked = blk.count('with _LOCK:')
    check('B-05 每个任务表登记都在 _LOCK 内', n_append >= 1 and n_locked >= n_append,
          f'appends={n_append} locks={n_locked}')
    # submit 必须全部在锁外（第二段循环体：从循环头起 500 字符窗口内验证）
    head = 'for tid, task, _task_allow in _pending:'
    zone = s[s.index(head):s.index(head) + 500]
    check('B-05 submit 集中在锁外第二段', '_EXECUTOR.submit' in zone and 'with _LOCK' not in zone)

# ---------- B-06: 整批等待总闸 ----------
s2 = src(r'server\swarm_pipeline.py')
check('B-06 总闸常量 7200s', '_WAIT_TOTAL_LIMIT = 7200' in s2)
check('B-06 deadline 初始化', '_wait_deadline = time.time() + _WAIT_TOTAL_LIMIT' in s2)
check('B-06 循环首行判超时抛错', 'if time.time() > _wait_deadline:' in s2 and '等待超' in s2)

# ---------- B-08: taskkill /T 树杀 ----------
s3 = src(r'server\watchdog.py')
check('B-08 taskkill /T 已加', "'taskkill', '/F', '/T', '/PID'" in s3)

# ---------- B-09a: write_agent_turn 持锁 ----------
s4 = src(r'server\db.py')
fa = re.search(r'def write_agent_turn.*?(?=\ndef )', s4, re.S).group(0)
check('B-09a write_agent_turn 锁内 execute+commit',
      'with _db_lock:' in fa and fa.index('with _db_lock:') < fa.index('cur.execute'))
fb = re.search(r'def create_job.*?(?=\ndef )', s4, re.S).group(0)
fc = re.search(r'def update_job.*?(?=\ndef )', s4, re.S).group(0)
check('B-09b create_job 持锁', 'with _db_lock:' in fb)
check('B-09b update_job 持锁', 'with _db_lock:' in fc)

# ---------- B-10: PY_MODULES 迭代全部快照化 ----------
s5 = src(r'server\hot_reload.py')
bare = re.findall(r'for f, m in self\.PY_MODULES\.items\(\)', s5)
check('B-10 无裸迭代 PY_MODULES.items()', len(bare) == 0, f'bare={len(bare)}')
n_snap = len(re.findall(r'for f, m in list\(self\.PY_MODULES\.items\(\)\)', s5))
check('B-10 至少4处快照迭代', n_snap >= 4, f'snapshots={n_snap}')

# ---------- B-07 判定留痕（半项不适用：daemon=True 已在 & recover 为启动同步执行） ----------
s6 = src(r'server\chat_pool.py')
check('B-07 chat_pool worker 已 daemon=True（报告半项不适用）', 'daemon=True' in s6)
check('B-07 recover 为模块加载同步执行非后台线程（报告半项不适用）',
      '_recover_batches_on_boot()' in src(r'server\dispatch_swarm.py'))

print('\n==>', 'ALL_HIGH_B_PASSED' if ok_all else 'SOME_CHECKS_FAILED')
sys.exit(0 if ok_all else 1)
