#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 原生调度层测试（二期攻坚 2026-12-06 bravo，组 collab_1796506375482_1f9f）。

覆盖：parse_schedule_text 意图解析（含歧义 fail-closed）+ check_condition file 族 4 型。
风格与 tests/test_cron_expr.py 一致，纯行为级。
"""

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))
import agent_scheduler as ags  # noqa: E402

PASS = 0
FAIL = 0


def ok(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print('  FAIL %s %s' % (name, detail))


# ── 意图解析：正向 ──
r = ags.parse_schedule_text('每天 09:30 检查邮箱')
ok('T01 每天09:30→daily', r.get('ok') and r['schedule'] == {'type': 'daily', 'time': '09:30'}, str(r))

r = ags.parse_schedule_text('每天上午9点开会提醒')
ok('T02 上午9点→daily 09:00', r.get('ok') and r['schedule'].get('time') == '09:00', str(r))

r = ags.parse_schedule_text('每天下午3点整理日志')
ok('T03 下午3点→daily 15:00', r.get('ok') and r['schedule'].get('time') == '15:00', str(r))

r = ags.parse_schedule_text('每周一 08:00 周报')
ok('T04 每周一08:00→weekly', r.get('ok') and r['schedule'] == {'type': 'weekly', 'weekday': 0, 'time': '08:00'}, str(r))

r = ags.parse_schedule_text('每周日 22:30 备份')
ok('T05 每周日→weekly weekday=6', r.get('ok') and r['schedule'].get('weekday') == 6, str(r))

r = ags.parse_schedule_text('每月1日 00:00 清理临时目录')
ok('T06 每月1日→monthly', r.get('ok') and r['schedule'].get('type') == 'monthly' and r['schedule'].get('day') == 1, str(r))

r = ags.parse_schedule_text('每 30 分钟同步一次数据')
ok('T07 每30分钟→interval 1800s', r.get('ok') and r['schedule'] == {'type': 'interval', 'seconds': 1800}, str(r))

r = ags.parse_schedule_text('每 2 小时巡检一次服务')
ok('T08 每2小时→interval 7200s', r.get('ok') and r['schedule'].get('seconds') == 7200, str(r))

r = ags.parse_schedule_text('工作日 09:00 打卡提醒')
ok('T09 工作日→cron mon-fri', r.get('ok') and r['schedule'].get('type') == 'cron'
   and r['schedule'].get('expr') == '0 9 * * mon-fri', str(r))

r = ags.parse_schedule_text('30 分钟后提醒我喝水')
ok('T10 30分钟后→once delay', r.get('ok') and r['schedule'] == {'type': 'once', 'delay_minutes': 30}, str(r))

r = ags.parse_schedule_text('2 小时后重启服务')
ok('T11 2小时后→once 120min', r.get('ok') and r['schedule'].get('delay_minutes') == 120, str(r))

r = ags.parse_schedule_text('明天下午 3 点生成报告')
ok('T12 明天下午3点→once at', r.get('ok') and r['schedule'].get('type') == 'once'
   and 'at' in r['schedule'] and ' 15:00' in r['schedule']['at'], str(r))

r = ags.parse_schedule_text('*/15 9-17 * * mon-fri')
ok('T13 cron透传', r.get('ok') and r['schedule'].get('type') == 'cron', str(r))

# ── 意图解析：歧义 fail-closed（绝不瞎猜） ──
r = ags.parse_schedule_text('帮我做点事')
ok('T14 无时间→needs_clarification', r.get('ok') is False and r.get('needs_clarification') is True
   and isinstance(r.get('candidates'), list), str(r))

r = ags.parse_schedule_text('')
ok('T15 空文本→needs_clarification', r.get('ok') is False, str(r))

r = ags.parse_schedule_text('每天')
ok('T16 每天但无时刻→clarification', r.get('ok') is False, str(r))

r = ags.parse_schedule_text('每月32日 10:00')
ok('T17 日期越界→clarification', r.get('ok') is False, str(r))

# ── build_once_at 助手 ──
at = ags.build_once_at(1, 15, 30)
ok('T18 build_once_at 形态', len(at) == 16 and at[10] == ' ' and at.endswith('15:30'), at)

# ── 条件触发：file 族 4 型 ──
tmpdir = tempfile.mkdtemp()
fpath = os.path.join(tmpdir, 'flag.txt')

c, note, st = ags.check_condition({'type': 'file_exists', 'path': fpath})
ok('T19 file_exists 不存在→False', c is False, note)

with open(fpath, 'w', encoding='utf-8') as f:
    f.write('hi')
c, note, st = ags.check_condition({'type': 'file_exists', 'path': fpath})
ok('T20 file_exists 存在→True', c is True, note)

c, note, st = ags.check_condition({'type': 'file_not_exists', 'path': fpath})
ok('T21 file_not_exists 存在→False', c is False, note)

c, note, st = ags.check_condition({'type': 'file_size_gt', 'path': fpath, 'threshold': 100})
ok('T22 size 2字节 > 100?→False', c is False, note)

with open(fpath, 'a', encoding='utf-8') as f:
    f.write('x' * 200)
c, note, st = ags.check_condition({'type': 'file_size_gt', 'path': fpath, 'threshold': 100})
ok('T23 size 202 > 100→True', c is True, note)

# file_changed：首见记基线不触发，mtime 变才触发
f2 = os.path.join(tmpdir, 'watch.txt')
with open(f2, 'w', encoding='utf-8') as f:
    f.write('v1')
c, note, st = ags.check_condition({'type': 'file_changed', 'path': f2})
ok('T24 首见→False记基线', c is False and 'last_mtime' in st, note + '|' + str(st))
time.sleep(0.05)
os.utime(f2, (time.time() + 5, time.time() + 5))  # 强推 mtime
c, note, st2 = ags.check_condition({'type': 'file_changed', 'path': f2}, st)
ok('T25 mtime 变→True', c is True, note)

# 异常路径 fail-closed
c, note, st = ags.check_condition({'type': 'file_changed', 'path': os.path.join(tmpdir, 'ghost.txt')})
ok('T26 stat失败→False', c is False, note)
c, note, st = ags.check_condition({'type': 'http_get', 'path': 'x'})
ok('T27 未知类型→False', c is False, note)
c, note, st = ags.check_condition({'type': 'file_exists', 'path': ''})
ok('T28 空path→False', c is False, note)

os.remove(fpath)
print('TOTAL PASS=%d FAIL=%d' % (PASS, FAIL))
sys.exit(0 if FAIL == 0 else 1)
