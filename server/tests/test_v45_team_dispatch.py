# -*- coding: utf-8 -*-
"""v45 组化投递回归测试（alpha 2026-12-01，接用户战略令「全面转向分组智能体，
无头定时器也走组路线」）。
断言点：定时器 target 分型投递——team→看板 / 单窗→旧行为零破坏 / 异常如实失败不假成功。
独立脚本风格同 tests/test_v44_fixes.py，手动跑：
    python server/tests/test_v45_team_dispatch.py
"""
import os
import sys
import json
import time
import io
import tempfile
import importlib.util

_TEST_TMP = tempfile.mkdtemp(prefix='zf_cc_v45_test_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TEST_TMP

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_PLUGIN_DIR = os.path.join(_ROOT, 'plugins', 'route.collab')
sys.path.insert(0, _PLUGIN_DIR)
sys.path.insert(0, os.path.join(_ROOT, 'server'))


def _load(name, filename, base=_PLUGIN_DIR):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(base, filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cc = _load('collab_channel_test_v45', 'collab_channel.py')
sys.modules['collab_channel'] = cc  # 模拟生产：collab 插件已以普通名注册 → employee_scheduler._cc_board() 的 import 命中同一实例（teams/flag 同源）
cc.enable()  # 测试内点亮 flag（生产中由 collab 插件 setup() 点亮）

_PASS = 0
_FAIL = 0


def check(name, cond):
    global _PASS, _FAIL
    if cond:
        _PASS += 1
        print('PASS %s' % name)
    else:
        _FAIL += 1
        print('FAIL %s' % name)


def main():
    es = _load('employee_scheduler_test_v45', 'employee_scheduler.py',
               base=os.path.join(_ROOT, 'server'))
    # 定时器绑定表指到临时目录，不碰生产 private/记忆/员工定时器.json
    es.TIMERS_PATH = os.path.join(_TEST_TMP, 'timers.json')

    board = es._cc_board()
    # 【测试安全带·防生产污染】把旧单窗路径全局 mock 掉（T1~T6 全程生效）：
    # 任何用例意外落到旧路径都不会真连生产库（sessions 建窗 / monitor_queue 插注入）。
    _inject_calls = []
    es.ensure_employee_window = lambda t: 'win_mock'
    es._inject_to_queue = lambda t: _inject_calls.append(t.get('id'))

    # ---- 前置：建一个测试组（带一个假成员，board_add_tasks 全员互审提醒需有成员） ----
    snap = cc.create_team('v45test_team', task='v45 回归测试组',
                          members=[{'codename': 'alpha', 'chat_id': ''}])
    check('SETUP 建组成功 ok=%s members=%s'
          % (bool(snap), list((snap or {}).get('members') or {})),
          bool(snap) and 'alpha' in (snap or {}).get('members', {}))

    def _raw_tasks(team_id):
        """直读 teams 内存注册表的任务原始数据（board_list 是投影，故意不吐 created_by）。"""
        return cc.teams.get(team_id, {}).get('task_board', {}).get('tasks', [])

    # ---- T1 组化投递：target=team → 任务进看板（免成员校验正门） ----
    t1 = {'id': 'et_v45_1', 'name': '巡检员甲', 'box_id': '',
          'task_prompt': '巡检服务器日志并汇报异常',
          'target': {'type': 'team', 'team_id': 'v45test_team'}}
    dst = es._dispatch_timer(t1)
    check('T1a 返回 team 目标=%s' % dst, dst == 'team:v45test_team')
    raw = _raw_tasks('v45test_team')
    hit = [x for x in raw if str(x.get('created_by') or '') == '定时器·巡检员甲']
    check('T1b 看板出现定时器署名任务（created_by=定时器·巡检员甲，共%d任务）' % len(raw),
          len(hit) == 1)
    if hit:
        check('T1c 标题带⏰前缀且含prompt=%s' % hit[0].get('title', '')[:30],
              hit[0].get('title', '').startswith('⏰')
              and '巡检服务器日志' in hit[0].get('title', ''))
        check('T1d status=queued 落盘不丢', hit[0].get('status') == 'queued')
        check('T1e detail 透传完整', '巡检服务器日志并汇报异常' in (hit[0].get('detail') or ''))

    # ---- T2 组不存在：如实抛异常（不静默假成功，由调度循环记失败走熔断） ----
    t2 = {'id': 'et_v45_2', 'name': '巡检员乙', 'box_id': '',
          'task_prompt': 'x', 'target': {'type': 'team', 'team_id': 'no_such_team'}}
    raised = False
    try:
        es._dispatch_timer(t2)
    except Exception:
        raised = True
    check('T2 组不存在如实抛异常（不假成功）', raised)

    # ---- T3 team_id 空串：配置写错但任务不能丢 → 落旧单窗路径（mock 下零生产副作用） ----
    t3 = {'id': 'et_v45_3', 'name': '巡检员丙', 'box_id': '',
          'task_prompt': 'x', 'target': {'type': 'team', 'team_id': ' '}}
    dst3 = es._dispatch_timer(t3)
    raw_after_t3 = _raw_tasks('v45test_team')
    check('T3a 空 team_id 落旧单窗路径（返回=%s，mock 注入=%s）' % (dst3, _inject_calls),
          dst3 == 'win:win_mock' and _inject_calls == ['et_v45_3'])
    check('T3b 空 team_id 不进组看板（raw 共%d）' % len(raw_after_t3),
          len(raw_after_t3) == len(raw))

    # ---- T4 老定时器（无 target 键 / type 不符）→ 旧单窗路径（全局 mock 已生效，零生产副作用） ----
    before = len(_raw_tasks('v45test_team'))
    inject_before = len(_inject_calls)
    t4 = {'id': 'et_v45_4', 'name': '老式员工', 'box_id': 'win_legacy',
          'task_prompt': '旧任务'}
    dst4 = es._dispatch_timer(t4)
    check('T4a 老定时器走单窗路径返回窗目标=%s' % dst4, dst4 == 'win:win_mock')
    t4b = dict(t4)
    t4b['id'] = 'et_v45_4b'
    t4b['target'] = {'type': 'window'}  # type 不符也走旧路径
    es._dispatch_timer(t4b)
    check('T4b 旧路径两次注入（mock 计数=%d）' % len(_inject_calls),
          len(_inject_calls) == inject_before + 2)
    after = len(_raw_tasks('v45test_team'))
    check('T4c 老定时器不进组看板（before=%d after=%d）' % (before, after),
          after == before)

    # ---- T5 add_timer 尾参默认零破坏：不传 target=旧行为；传 target=落盘带字段 ----
    tid5 = es.add_timer('存档员', 'win_x', '任务A',
                        {'type': 'once', 'at': '2099-01-01 00:00:00'})
    timers = es.load_timers()
    rec = [x for x in timers if x.get('id') == tid5]
    check('T5a add_timer 不传 target 落盘无 target 键（零破坏）',
          len(rec) == 1 and 'target' not in rec[0])
    tid6 = es.add_timer('存档员乙', '', '任务B',
                        {'type': 'once', 'at': '2099-01-01 00:00:00'},
                        target={'type': 'team', 'team_id': 'v45test_team'})
    rec6 = [x for x in es.load_timers() if x.get('id') == tid6]
    check('T5b add_timer 传 target 落盘带组目标=%s'
          % (rec6[0].get('target') if rec6 else None),
          bool(rec6) and rec6[0].get('target', {}).get('type') == 'team')

    # ---- T6 超长 prompt：标题截断到 BOARD_TITLE_MAX=120（防 board_add_tasks 拒收） ----
    t6 = {'id': 'et_v45_6', 'name': '话痨员', 'box_id': '',
          'task_prompt': '长' * 300,
          'target': {'type': 'team', 'team_id': 'v45test_team'}}
    dst6 = es._dispatch_timer(t6)  # 若截断失效会抛 ValueError(title 超长 301>120)
    raw6 = [x for x in _raw_tasks('v45test_team') if x.get('created_by') == '定时器·话痨员']
    check('T6 超长prompt标题截断≤120 不被拒收（raw=%d）' % len(raw6),
          dst6 == 'team:v45test_team' and len(raw6) == 1
          and len(raw6[0].get('title', '')) <= 120)

    print('\n==== v45 组化投递回归：PASS=%d FAIL=%d ====' % (_PASS, _FAIL))
    return 0 if _FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
