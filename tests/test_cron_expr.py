#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cron_expr 行为级测试（bravo 2026-12-05 二轮攻坚）。

纯行为级断言：不 mock 不打桩，直接跑真实 next_run/validate 对拍日历。
风格与 tests/test_schedule_bg.py 一致：断言计数、失败即打印、exit code 表达结果。
"""

import sys
import os
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tools', 'coding', 'backend'))
import cron_expr  # noqa: E402

PASS = 0
FAIL = 0


def ok(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print('  FAIL %s %s' % (name, detail))


def fmt(ts):
    return time.strftime('%Y-%m-%d %H:%M %a', time.localtime(ts))


# 基准时刻：2026-12-05（周六）10:07:30
A = time.mktime(time.strptime('2026-12-05 10:07:30', '%Y-%m-%d %H:%M:%S'))

# ── 基本通配/步进 ──
ok('T01 every-min -> 下一分钟', fmt(cron_expr.next_run('* * * * *', A)) == '2026-12-05 10:08 Sat')
ok('T02 */5 步进 -> 10:10', fmt(cron_expr.next_run('*/5 * * * *', A)) == '2026-12-05 10:10 Sat')
ok('T03 单值 10:08', fmt(cron_expr.next_run('8 10 * * *', A)) == '2026-12-05 10:08 Sat')

# ── 星期（别名/范围/0=7 归一）──
ok('T04 dow mon -> 周一', fmt(cron_expr.next_run('0 9 * * mon', A)) == '2026-12-07 09:00 Mon')
ok('T05 dow mon-fri 跳过周末', fmt(cron_expr.next_run('0 9 * * mon-fri', A)) == '2026-12-07 09:00 Mon')
ok('T06 dow 7 等价周日', fmt(cron_expr.next_run('0 9 * * 7', A)) == '2026-12-06 09:00 Sun')
ok('T07 dow 0 等价周日', fmt(cron_expr.next_run('0 9 * * 0', A)) == '2026-12-06 09:00 Sun')

# ── DOM/DOW 并集语义（man 5 crontab：两者都受限时 OR）──
ok('T08 dom 13 下一个13日', fmt(cron_expr.next_run('0 9 13 * *', A)) == '2026-12-13 09:00 Sun')
ok('T09 dom13-or-fri -> 最近周五(12-11)',
   fmt(cron_expr.next_run('0 9 13 * fri', A)) == '2026-12-11 09:00 Fri')

# ── 时/月字段 ──
ok('T10 hour 范围 9-17', fmt(cron_expr.next_run('30 9-17 * * *', A)) == '2026-12-05 10:30 Sat')
ok('T11 month 列表 jan,jul -> 1月1日',
   fmt(cron_expr.next_run('0 0 1 jan,jul *', A)) == '2027-01-01 00:00 Fri')
ok('T12 month 范围别名 mar-may -> 3月1日',
   fmt(cron_expr.next_run('0 0 1 mar-may *', A)) == '2027-03-01 00:00 Mon')

# ── fail-closed 校验 ──
ok('T13 分钟61 拒绝', cron_expr.validate('61 * * * *')[0] is False)
ok('T14 4字段 拒绝', cron_expr.validate('* * * *')[0] is False)
ok('T15 空串 拒绝', cron_expr.validate('')[0] is False)
ok('T16 非法星期 拒绝', cron_expr.validate('0 9 * * xxx')[0] is False)
ok('T17 步进0 拒绝', cron_expr.validate('*/0 * * * *')[0] is False)
ok('T18 范围倒置 5-3 拒绝', cron_expr.validate('5-3 * * * *')[0] is False)
try:
    cron_expr.next_run('0 0 31 2 *', A)
    ok('T19 2月31不可能日期抛错', False)
except ValueError:
    ok('T19 2月31不可能日期抛错', True)

# ── next_run 与 validate 一致性 ──
for expr in ('*/15 8-18 * * 1-5', '0 0 1,15 * *', '30 4 * * sun'):
    v = cron_expr.validate(expr)
    ok('T20 validate(%s)=True 且 next_run 可算' % expr,
       v[0] is True and cron_expr.next_run(expr, A) > A)

print('TOTAL PASS=%d FAIL=%d' % (PASS, FAIL))
sys.exit(0 if FAIL == 0 else 1)
