# -*- coding: utf-8 -*-
"""
v12 通道健康自愈单测（战略令「永不孤立」·bravo 2026-11-28）：
health_report 组内体检 / health_scan 全站巡检，两张单全部只读零副作用。
独立脚本风格（与 tests/test_collab_channel.py 一致），手动跑：
    py tests/test_collab_health.py
全绿输出 ALL_PASS 并退出码 0。
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'plugins', 'route.collab'))   # 被测插件目录
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))                                    # 项目根

_TEST_TMP = tempfile.mkdtemp(prefix='zf_cc_health_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TEST_TMP   # 测试隔离钩子：档案+STATE_FP 全落临时目录，绝不触碰真实协作档案

import collab_channel as cc  # noqa: E402

PASS = []


def check(name, cond):
    if not cond:
        print('FAIL: %s' % name)
        sys.exit(1)
    PASS.append(name)
    print('PASS: %s' % name)


def main():
    # 档案目录指到临时目录，不污染真实 private/
    cc.ARCHIVE_DIR = _TEST_TMP

    # ---------- ① flag 关时体检仍可用（闸门外豁免——体检正是善后场景） ----------
    rep_dead = cc.health_report('ghost-team')
    check('health: flag关时组不存在也返回单不抛异常', rep_dead.get('ok') is True)
    check('health: 幽灵组 alive=False', rep_dead.get('alive') is False)
    check('health: 幽灵组成员表为空dict', rep_dead.get('members') == {})
    scan0 = cc.health_scan()
    check('health_scan: flag关时仍可巡检', scan0.get('ok') is True and scan0.get('enabled') is False)

    # ---------- ② 建活组 + 体检单真实信号 ----------
    cc.enable()
    snap = cc.create_team('ht1', task='健康体检单测', members=[
        {'codename': 'alpha', 'chat_id': 'box-a'},
        {'codename': 'bravo', 'chat_id': 'box-b'},
        {'codename': 'charlie', 'chat_id': 'box-c'}])
    check('注册表: 三成员在组', set(snap['members']) == {'alpha', 'bravo', 'charlie'})

    rep = cc.health_report('ht1')
    check('health: 活组 alive=True', rep['alive'] is True)
    check('health: TTL余量为正且≤7天', rep['ttl_days_left'] is not None and 0 < rep['ttl_days_left'] <= 7.0)
    check('health: 三成员全员体检到', set(rep['members']) == {'alpha', 'bravo', 'charlie'})
    check('health: 新组零悬空插话', rep['inj_open'] == [])
    check('health: 新组看板为空(total=0)', rep['board'] and rep['board']['total'] == 0)

    # ---------- ③ 悬空插话信号（孤立头号信号） ----------
    cc.inject('ht1', 'alpha', 'bravo', 'bravo 请检查测试点①')
    rep2 = cc.health_report('ht1')
    check('health: 悬空插话被发现', len(rep2['inj_open']) == 1
          and rep2['inj_open'][0]['to'] == 'bravo')
    # bravo 回执后信号应消失
    inj_id = rep2['inj_open'][0]['id']
    with cc._lock:
        for e in cc.teams['ht1']['inject_log']:
            if e.get('id') == inj_id:
                e['answered'] = True
    rep3 = cc.health_report('ht1')
    check('health: 插话回执后信号消失', rep3['inj_open'] == [])

    # ---------- ④ 看板卡点信号 ----------
    import collab_board as _cb
    _cb.board_add_tasks('ht1', 'alpha', [{'title': '任务A'}, {'title': '任务B'}])
    _cb.board_claim('ht1', 'bravo')          # 任务A → in_progress(bravo)
    rep4 = cc.health_report('ht1')
    check('health: 看板统计 queued=1 in_progress=1',
          rep4['board']['queued'] == 1 and rep4['board']['in_progress'] == 1)
    _cb.board_report('ht1', 'bravo', rep4['board']['tasks'][0]['no'], '任务A完成证据')
    rep5 = cc.health_report('ht1')
    check('health: report 后 pending_review=1',
          rep5['board']['pending_review'] == 1)
    check('health: 承办人外的成员能看到待审义务',
          rep5['members']['alpha']['pending_review'] >= 1
          and rep5['members']['charlie']['pending_review'] >= 1)

    # ---------- ⑤ 成员退场/done 后体检口径 ----------
    cc.leave_team('left 标记体检口径测试', 'none') if False else None  # 占位防误调
    cc.leave_team('ht1', 'charlie')
    rep6 = cc.health_report('ht1')
    check('health: 退场成员 left=True 且仍有体检行', rep6['members']['charlie']['left'] is True)

    # ---------- ⑥ 全站巡检 ----------
    scan = cc.health_scan()
    tid_list = [x['team_id'] for x in scan['teams']]
    check('health_scan: 本组在册', 'ht1' in tid_list)
    my = next(x for x in scan['teams'] if x['team_id'] == 'ht1')
    check('health_scan: 组存活且成员数=3', my['alive'] is True and my['n_members'] == 3)
    check('health_scan: 待审任务号透出', my['pending_review'] == [1])
    check('health_scan: 档案盘清点字段存在', 'archives_count' in scan)
    check('health_scan: flag 状态透出', scan.get('enabled') is True and scan.get('flag') is True)

    # ---------- ⑦ 只读零副作用：体检前后注册表深度一致 ----------
    snap_before = cc.team_snapshot('ht1')
    cc.health_report('ht1')
    cc.health_scan()
    snap_after = cc.team_snapshot('ht1')
    check('health: 只读零副作用（snapshot 深度一致）',
          snap_before == snap_after)

    # ---------- ⑧ 脏数据降级：脏成员不炸整单 ----------
    with cc._lock:
        cc.teams['ht1']['members']['dirty'] = '不是dict的脏条目'
    rep7 = cc.health_report('ht1')
    check('health: 脏成员降级为 error 行不炸单',
          isinstance(rep7['members'].get('dirty'), dict)
          and 'error' in rep7['members']['dirty'])
    check('health: 脏成员之外其余成员体检正常',
          set(rep7['members']) >= {'alpha', 'bravo', 'charlie', 'dirty'})

    # ---------- 零残留收尾 ----------
    n = cc.purge_all_teams()
    check('零残留: 注册表清空', n >= 1 and cc.team_snapshot('ht1') is None)
    cc.disable()
    print('ALL_PASS (%d checks)' % len(PASS))


if __name__ == '__main__':
    main()
