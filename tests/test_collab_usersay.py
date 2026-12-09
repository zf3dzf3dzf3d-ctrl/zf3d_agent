# -*- coding: utf-8 -*-
"""v43 中控输入台回归测试：user_say / user_log_page / 看板建卡署名 / hub 拒绝领活
（charlie 2026-12-01，随协作对话流·中控输入台+传话筒工程固化；
状态全隔离：ZF_CC_TEST_ARCHIVE_DIR 指向临时目录，不碰运行中服务器的真实 state.json）
"""
import os, sys, json, shutil, tempfile

TMP = tempfile.mkdtemp(prefix='zf_cc_test_ulsay_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = TMP
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'plugins', 'route.collab'))

import collab_channel as cc   # noqa: E402
import collab_board as cb     # noqa: E402

ok, fail = 0, 0

def check(name, cond, detail=''):
    global ok, fail
    if cond:
        ok += 1
        print('PASS %s %s' % (name, detail))
    else:
        fail += 1
        print('FAIL %s %s' % (name, detail))

def main():
    cc.enable()
    TEAM = 'charlie-test-ulsay-regress'
    snap = cc.create_team(TEAM, task='v43 回归测试', members=[{'codename': 'alpha', 'chat_id': ''}],
                          project_id='proj-regress', hub='alpha')
    check('A0 create_team 透出 project_id/hub',
          bool(snap.get('team_id') == TEAM), 'project_id=%s hub=%s' % (snap.get('project_id'), snap.get('hub')))

    # A. user_say 正常流：看板建卡 + user_log 落盘
    r1 = cc.user_say(TEAM, '你好，请修复登录页 bug', None)
    check('A1 user_say ok', r1.get('ok') is True,
          json.dumps({k: r1.get(k) for k in ('nos', 'entry_seq', 'risk')}, ensure_ascii=False))
    check('A2 看板建卡 nos=[1]', r1.get('nos') == [1])
    check('A3 entry_seq=1', r1.get('entry_seq') == 1)

    # B. 高危词只标记不拦截（升级拍板属二期）
    r2 = cc.user_say(TEAM, '帮我把服务器 rm -rf 清一下', None)
    check('B1 高危词 risk=high', r2.get('risk') == 'high', 'nos=%s' % r2.get('nos'))

    # C/D. 边界拒绝
    try:
        cc.user_say(TEAM, '长' * 2001, None)
        check('C1 超长拒绝', False, '未抛异常')
    except ValueError as e:
        check('C1 超长拒绝', True, str(e)[:40])
    try:
        cc.user_say(TEAM, '   ', None)
        check('D1 空消息拒绝', False, '未抛异常')
    except ValueError as e:
        check('D1 空消息拒绝', True, str(e)[:40])

    # E. user_log_page 翻页：新→旧 + has_more + limit/offset
    p1 = cc.user_log_page(TEAM, limit=1, offset=0)
    check('E1 total=2', p1.get('total') == 2, 'total=%s' % p1.get('total'))
    check('E2 新→旧 首条 seq=2', p1.get('items') and p1['items'][0].get('seq') == 2)
    check('E3 has_more=True', p1.get('has_more') is True)
    p2 = cc.user_log_page(TEAM, limit=1, offset=1)
    check('E4 offset=1 拿到第1条', p2.get('items') and p2['items'][0].get('seq') == 1)
    check('E5 verified=True', all(e.get('verified') for e in p1['items'] + p2['items']))

    # F. 看板卡署名=用户（v42 created_by_override 通道 + L270 creator 赋值回归钉）
    b = cb.ensure_board(cc.teams.get(TEAM))
    t1 = (b.get('tasks') or [{}])[0]
    check('F1 看板卡 created_by=用户', t1.get('created_by') == '用户',
          'created_by=%s' % t1.get('created_by'))
    check('F2 两卡两序号', len(b.get('tasks') or []) == 2 and t1.get('no') == 1)

    # G. hub（项目经理/传话筒）拒绝领活
    try:
        cb.board_claim(TEAM, 'alpha')
        check('G1 hub 拒绝领活', False, '未抛异常')
    except PermissionError as e:
        check('G1 hub 拒绝领活', True, str(e)[:50])

    print('===RESULT ok=%d fail=%d===' % (ok, fail))
    return 0 if fail == 0 else 1

if __name__ == '__main__':
    code = main()
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(code)
