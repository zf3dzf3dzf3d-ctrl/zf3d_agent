# -*- coding: utf-8 -*-
"""v11.1 四件套冒烟测试（bravo 2026-11-28，等 board 合并冻结后跑）
四件套：①编排 priority/depends_on ②产物锚点 artifacts ③收口汇总 summary ④防卡死 sweep
跑法：直接 py 直跑（同 test_collab_health.py 风格）：python test_v111_board.py
前置：ZF_CC_TEST_ARCHIVE_DIR 隔离档案盘，防污染生产。
"""
import os
import sys
import json
import shutil
import tempfile
import time

_here = os.path.dirname(os.path.abspath(__file__))
_root = os.path.dirname(_here)                                     # 项目根（tests/ 的上一级）
sys.path.insert(0, os.path.join(_root, 'plugins', 'route.collab'))  # 被测插件目录（collab_channel.py 在此）
sys.path.insert(0, _root)                                          # 项目根

# 档案盘隔离（与 test_collab_health 同纪律）
_tmp = tempfile.mkdtemp(prefix='zfcc_v111_smoke_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _tmp

import collab_channel as cc                      # noqa: E402
import collab_board as board                     # noqa: E402

PASS = 0
FAIL = 0
FAILS = []


def v111_check(name, cond, extra=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  ok  %s' % name)
    else:
        FAIL += 1
        FAILS.append(name + (' | ' + str(extra) if extra else ''))
        print('  FAIL %s %s' % (name, extra))


def v111_reset_channel():
    """重置通道内存态 + 打开 feature flag（测试隔离用）"""
    cc.enable()
    cc.teams.clear()
    try:
        cc._save_teams()
    except Exception:
        pass


def v111_make_team(members=('alpha', 'bravo')):
    team_id = 'v111smoke_%d' % int(time.time() * 1000 % 1000000)
    cc.teams[team_id] = {
        'task': 'v11.1 冒烟', 'created': cc._now(), 'parent_chat_id': '',
        'members': {c: {'chat_id': 'cb-smoke-%s' % c, 'ear': 1, 'ear_token': 't-%s' % c,
                        'joined': cc._now(), 'left': None, 'status': 'working', 'done_text': ''}
                    for c in members},
        'say_count': 0, 'l1_count': 0, 'inj_count': 0, 'done_count': 0, 'note_count': 0,
    }
    return team_id


def v111_main():
    # ========== ① 编排：priority + depends_on ==========
    print('== ① 编排 priority/depends_on ==')
    v111_reset_channel()
    tid = v111_make_team()
    r = board.board_add_tasks(tid, 'alpha', [
        {'title': 'T1 基础', 'priority': 1},
        {'title': 'T2 依赖T1', 'depends_on': [1], 'priority': 9},
        {'title': 'T3 高优无依赖', 'priority': 9},
    ])
    v111_check('add 批量带编排字段', r.get('ok') is True and r.get('total') == 3, r)
    b = cc.teams[tid]['task_board']
    t2 = [x for x in b['tasks'] if x['no'] == 2][0]
    v111_check('T2 依赖号落卡', t2.get('depends_on') == [1], t2)
    v111_check('T2 priority 落卡', t2.get('priority') == 9, t2)

    nxt = board.board_claim(tid, 'bravo')
    got = (nxt.get('task') or {}).get('no')
    v111_check('选件跳过被锁T2取T3(高优)', got == 3, {'got': got, 'ret': nxt})
    lk = [x for x in board.board_list(tid)['tasks'] if x['no'] == 2][0]
    v111_check('locked_reason 有锁提示', lk.get('dep_locked') is True and lk.get('status') == 'queued', lk)

    board.board_report(tid, 'bravo', 3, 'T3 完成，证据=冒烟')
    board.board_review(tid, 'alpha', 3, 'pass', 'ok')
    nxt2 = board.board_claim(tid, 'bravo')
    got2 = (nxt2.get('task') or {}).get('no')
    v111_check('T3完成后仍不领T2(依赖T1未完)', got2 == 1, {'got': got2, 'ret': nxt2})
    board.board_report(tid, 'bravo', 1, 'T1 完成')
    board.board_review(tid, 'alpha', 1, 'pass', 'ok')
    nxt3 = board.board_claim(tid, 'bravo')
    got3 = (nxt3.get('task') or {}).get('no')
    v111_check('T1完成解锁T2可领', got3 == 2, {'got': got3, 'ret': nxt3})

    # ========== ② 产物锚点 artifacts ==========
    print('== ② 产物锚点 artifacts ==')
    r = board.board_report(tid, 'bravo', 2, 'T2 完成',
                           artifacts='collab_board.py 第100行\n冒烟输出 #834')
    v111_check('report 带 artifacts 接受', r.get('ok') is True, r)
    t2b = [x for x in cc.teams[tid]['task_board']['tasks'] if x['no'] == 2][0]
    v111_check('锚点落卡', t2b.get('artifacts') == ['collab_board.py 第100行', '冒烟输出 #834'], t2b)
    board.board_review(tid, 'alpha', 2, 'pass', 'ok')
    lst = board.board_list(tid)
    pub2 = [x for x in lst['tasks'] if x['no'] == 2][0]
    v111_check('pub 透出锚点', pub2.get('artifacts') == t2b['artifacts'], pub2)
    long_art = board._norm_artifacts('x' * 500)
    v111_check('锚点截长300', len(long_art) == 1 and len(long_art[0]) == 300)
    over = board._norm_artifacts([str(i) for i in range(20)])
    v111_check('锚点上限12条', len(over) == 12)

    # ========== ③ 收口汇总 summary ==========
    print('== ③ 收口汇总 summary ==')
    summ = cc.teams[tid]['task_board'].get('summary')
    v111_check('全票通过自动生成 summary', isinstance(summ, dict) and summ.get('done') == 3, summ)
    bym = (summ or {}).get('by_member') or {}
    v111_check('summary 按人统计', bym.get('bravo', {}).get('done') == 3, bym)
    lst2 = board.board_list(tid)
    v111_check('list 透出 summary', lst2.get('summary') is not None, lst2.get('summary'))
    claim_all = board.board_claim(tid, 'alpha')
    v111_check('全完成时 claim 返回 all_completed', claim_all.get('all_completed') is True, claim_all)

    # ========== ④ 防卡死 sweep ==========
    print('== ④ 防卡死 sweep（时间加速：直接改 claim_at）==')
    v111_reset_channel()
    tid2 = v111_make_team(('alpha', 'bravo'))
    board.board_add_tasks(tid2, 'alpha', [{'title': '卡死A'}, {'title': '卡死B'}])
    board.board_claim(tid2, 'bravo')
    b2 = cc.teams[tid2]['task_board']
    xa = [x for x in b2['tasks'] if x['no'] == 1][0]
    xa['claim_at'] = cc._now() - board.STALL_WARN_SEC - 60   # 伪造超时持有
    acts = board._board_sweep_locked(tid2, cc.teams[tid2], b2)
    v111_check('超时触发第1次提醒', len(acts) == 1 and '提醒' in acts[0], acts)
    v111_check('stall_kicks=1', xa['stall_kicks'] == 1, xa)
    acts2 = board._board_sweep_locked(tid2, cc.teams[tid2], b2)
    v111_check('冷却期内不重复提醒', acts2 == [], acts2)
    xa['claim_at'] -= board.STALL_COOLDOWN_SEC + 1            # 越过冷却（推进 claim 时刻）
    xa['stall_notified'][0]['ts'] -= board.STALL_COOLDOWN_SEC + 1   # 同步回拨上次提醒时刻（冷却基准）
    acts3 = board._board_sweep_locked(tid2, cc.teams[tid2], b2)
    v111_check('第2次触发→强制回池', any('回池' in a for a in acts3), acts3)
    v111_check('回池后 queued/无承办/清计时', xa['status'] == 'queued' and xa['assignee'] is None
          and xa['claim_at'] is None, xa)
    v111_check('回池不计返工', xa['rework_count'] == 0, xa)
    r = board.board_claim(tid2, 'alpha')                       # 回池后别人可领
    v111_check('回池任务可被他人领', (r.get('task') or {}).get('no') == 1, r)

    # ========== 回归：v11 核心门禁仍绿 ==========
    print('== 回归：v11 全票门禁/自审禁/fail必附因 ==')
    v111_reset_channel()
    tid3 = v111_make_team(('alpha', 'bravo'))
    board.board_add_tasks(tid3, 'alpha', [{'title': 'R1'}])
    board.board_claim(tid3, 'bravo')
    try:
        board.board_review(tid3, 'bravo', 1, 'pass')
        v111_check('自审被拒', False)
    except ValueError:
        v111_check('自审被拒', True)
    try:
        board.board_review(tid3, 'alpha', 1, 'fail')
        v111_check('fail无原因被拒', False)
    except ValueError:
        v111_check('fail无原因被拒', True)
    board.board_report(tid3, 'bravo', 1, 'R1 done')
    r = board.board_review(tid3, 'alpha', 1, 'pass', 'ok')
    v111_check('全票自动打✓', r.get('completed') is True and r.get('task_status') == 'completed', r)

    print('')
    print('SMOKE RESULT: PASS=%d FAIL=%d %s' % (PASS, FAIL, ('→ ' + '; '.join(FAILS)) if FAILS else 'ALL GREEN'))
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    try:
        code = v111_main()
    finally:
        shutil.rmtree(_tmp, ignore_errors=True)
    sys.exit(code)
