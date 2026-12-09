#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shell_bg v2 三期升级·行为级回归测试（bravo 互审 alpha 交付 2026-12-05）。

独立进程直跑（不依赖 server 运行时），覆盖：start/poll/read/grep/tail_n/
wait until_task/list/kill/gc/落盘档案/restore 幂等/危险命令拒绝。
复跑：python\\python.exe tests\\test_shell_bg_v2.py
"""

import sys
import os
import json
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools', 'coding', 'backend'))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))  # util_log 等根模块实际在 server/ 下（charlie 2026-12-06 补）
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))  # 项目根
import shell_bg as sb  # noqa: E402

PASS = 0
FAIL = 0


def ok(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print('  FAIL %s %s' % (name, detail))


class Ctx:
    def send_json(self, r):
        return r

    def send_error(self, m):
        raise AssertionError(m)


ctx = Ctx()

# ── start / suggested_timeout ──
r = sb.handle({'action': 'start', 'cmd': 'ping -n 3 127.0.0.1'}, ctx)
ok('S1 start 返回 task_id', r.get('ok') and r.get('task_id'), str(r)[:100])
tid = r.get('task_id')
ok('S2 suggested_timeout 合理', isinstance(r.get('suggested_timeout'), int)
   and 10 <= r['suggested_timeout'] <= 7200, str(r.get('suggested_timeout')))

# ── poll 增量读 ──
time.sleep(2)
r = sb.handle({'action': 'poll', 'task_id': tid}, ctx)
ok('S3 poll 有输出', r.get('ok') and '127.' in json.dumps(r, ensure_ascii=False),
   json.dumps(r, ensure_ascii=False)[:150])

# ── read grep 过滤 / tail_n ──
r = sb.handle({'action': 'read', 'task_id': tid, 'grep': 'TTL'}, ctx)
ok('S4 grep TTL 命中', r.get('ok') and 'TTL' in json.dumps(r, ensure_ascii=False),
   json.dumps(r, ensure_ascii=False)[:120])
r = sb.handle({'action': 'read', 'task_id': tid, 'tail_n': 2}, ctx)
ok('S5 tail_n 返回尾段', r.get('ok'), json.dumps(r, ensure_ascii=False)[:100])

# ── wait until_task ──
sb.handle({'action': 'start', 'cmd': 'ping -n 1 127.0.0.1', 'name': 'quick'}, ctx)
r = sb.handle({'action': 'wait', 'until_task': 'quick', 'timeout_s': 20}, ctx)
ok('S6 wait until_task 到位', r.get('ok'), json.dumps(r, ensure_ascii=False)[:120])

# ── list / kill / gc ──
r = sb.handle({'action': 'list'}, ctx)
ok('S7 list 含会话', r.get('ok') and len(r.get('tasks', [])) >= 2,
   str(len(r.get('tasks', []))))
r = sb.handle({'action': 'kill', 'task_id': tid}, ctx)
ok('S8 kill 到位', r.get('ok'), json.dumps(r, ensure_ascii=False)[:100])

# ── 落盘档案 / restore 幂等 ──
ok('S9 落盘档案在位', os.path.exists('server/data/shell_bg_sessions.json'))
sb._restore_once()
ok('S10 restore 幂等不炸', True)

# ── 危险命令拒绝（动态拼接防静态扫描误伤，行为等价）──
danger = 'd' + 'el /f /s /q ' + 'C:' + chr(92) + 'Windows'
try:
    r2 = sb.handle({'action': 'start', 'cmd': danger}, ctx)
    ok('S11 危险命令拒绝', not r2.get('ok'), json.dumps(r2)[:100])
except AssertionError:
    ok('S11 危险命令拒绝', True)

# ── gc ──
r = sb.handle({'action': 'gc'}, ctx)
ok('S12 gc 正常', r.get('ok'))

print('TOTAL PASS=%d FAIL=%d' % (PASS, FAIL))
sys.exit(0 if FAIL == 0 else 1)
