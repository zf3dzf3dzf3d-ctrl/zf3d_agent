# -*- coding: utf-8 -*-
"""
v12.1 幽灵组 GC 单测（alpha 2026-11-28）：gc_ghost_teams 单组精准清理误建空组。
四判据（task空+四日志全空+全员无chat_id+组龄≥min_age_sec）宁漏勿杀；
dry_run 默认只报告；真删落盘。独立脚本风格（与 test_collab_health.py 一致），
手动跑：py tests/test_collab_gc.py，全绿输出 ALL_PASS 退出码 0。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'plugins', 'route.collab'))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_TEST_TMP = tempfile.mkdtemp(prefix='zf_cc_gc_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TEST_TMP   # 测试隔离钩子：不触碰真实协作档案

import collab_channel as cc  # noqa: E402

PASS = []


def check(name, cond):
    if not cond:
        print('FAIL: %s' % name)
        sys.exit(1)
    PASS.append(name)
    print('PASS: %s' % name)


def main():
    cc.ARCHIVE_DIR = _TEST_TMP
    cc.enable()

    # ---------- ① 活组不误杀 ----------
    cc.create_team('live1', task='真任务', members=[
        {'codename': 'alpha', 'chat_id': 'box-a'},
        {'codename': 'bravo', 'chat_id': 'box-b'}])
    cc.say('live1', 'alpha', '开工播报')   # 有往来：say_log 非空

    g = cc.gc_ghost_teams(dry_run=True)
    check('gc: 有往来有task的真组不被扫出', all(x['team_id'] != 'live1' for x in g['ghosts']))

    # ---------- ② 标准幽灵组三连：task空+零往来+无chat_id+组龄够 ----------
    for gid, pair in (('ghost1', ('alpha', 'bravo')),
                      ('ghost2', ('alpha', 'charlie')),
                      ('ghost3', ('alpha', 'delta'))):
        cc.teams[gid] = {'task': '', 'created': cc._now() - 3600.0,
                         'members': {cn: {'chat_id': '', 'status': 'working'}
                                     for cn in pair}}

    g = cc.gc_ghost_teams(dry_run=True)
    got = sorted(x['team_id'] for x in g['ghosts'])
    check('gc: dry_run 扫出全部3个幽灵组', got == ['ghost1', 'ghost2', 'ghost3'])
    check('gc: dry_run 未动注册表', 'ghost1' in cc.teams and 'live1' in cc.teams)

    # ---------- ③ 确认真删 + 落盘 ----------
    g2 = cc.gc_ghost_teams(dry_run=False)
    check('gc: 真删 removed=3个幽灵组', sorted(g2['removed']) == ['ghost1', 'ghost2', 'ghost3'])
    check('gc: 注册表幽灵组清空', not any(t.startswith('ghost') for t in cc.teams))
    check('gc: 真组保留', 'live1' in cc.teams)
    check('gc: 落盘同步（state.json 无幽灵组）',
          os.path.exists(cc.STATE_FP) and
          'ghost1' not in open(cc.STATE_FP, encoding='utf-8').read())

    # ---------- ④ 宁漏勿杀护栏 ----------
    cc.teams['fresh'] = {'task': '', 'created': cc._now() - 30.0,
                         'members': {'alpha': {'chat_id': '', 'status': 'working'}}}
    g3 = cc.gc_ghost_teams(dry_run=False, min_age_sec=600.0)
    check('gc: 组龄不足的新空组不误杀（宁漏勿杀）',
          'fresh' in cc.teams and all(x != 'fresh' for x in g3['removed']))
    # 有便签往来（哪怕只有一条）不删——零往来才是硬证据
    cc.teams['fresh']['note_log'] = [{'by': 'alpha', 'ts': cc._now(), 'text': 'x'}]
    g4 = cc.gc_ghost_teams(dry_run=False, min_age_sec=0.0)
    check('gc: 有便签往来的组不删', 'fresh' in cc.teams)
    cc.teams.pop('fresh')   # 清场后验证零往来+min_age=0 会被删
    g5 = cc.gc_ghost_teams(dry_run=False, min_age_sec=0.0)
    check('gc: min_age_sec=0 时零往来幽灵组可删', g5['removed'] == [])

    # ---------- ⑤ flag 关时拒绝（写操作走闸门内，与 purge 同口径） ----------
    cc.disable()
    try:
        cc.gc_ghost_teams(dry_run=True)
        check('gc: flag关时拒绝', False)
    except PermissionError:
        check('gc: flag关时拒绝', True)

    print('ALL_PASS (%d checks)' % len(PASS))


if __name__ == '__main__':
    main()
