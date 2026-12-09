# -*- coding: utf-8 -*-
"""v43.3 feed 用户消息合成回归测试：user_log 只读侧合成进 feed.says（codename=_user）
（charlie 2026-12-01 验证腿补位：v43.3 修「用户气泡死代码」此前仅有 alpha 临时脚本
FEED_SYNTH_OK 验证，tests/ 无正式回归——本文件固化防回归。
状态全隔离：ZF_CC_TEST_ARCHIVE_DIR 指向临时目录，不碰运行中服务器的真实 state.json。）
"""
import os, sys, json, time, shutil, tempfile

TMP = tempfile.mkdtemp(prefix='zf_cc_test_feed_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = TMP
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, 'plugins', 'route.collab'))

import collab_channel as cc   # noqa: E402

ok, fail = 0, 0

def check(name, cond, detail=''):
    global ok, fail
    if cond:
        ok += 1
        print('PASS %s %s' % (name, detail))
    else:
        fail += 1
        print('FAIL %s %s' % (name, detail))

def _user_entries(f):
    return [s for s in (f.get('says') or []) if s.get('codename') == '_user']

def main():
    cc.enable()
    TEAM = 'charlie-test-feed-synth'
    cc.create_team(TEAM, task='v43.3 feed 合成回归',
                   members=[{'codename': 'alpha', 'chat_id': ''}])

    # H1. 空用户消息：feed 正常返回且无 _user 条目（合成不炸）
    f0 = cc.feed(TEAM, 0)
    check('H1 空user_log无合成', f0.get('ok') is True and len(_user_entries(f0)) == 0)

    # H2-H5. user_say 后 feed 合成 _user 条目：nos/text/缺省字段透传
    r1 = cc.user_say(TEAM, '第一条用户消息', None)
    f1 = cc.feed(TEAM, 0)
    ue = _user_entries(f1)
    check('H2 feed合成_user条目', f1.get('ok') is True and len(ue) == 1,
          'n=%d' % len(ue))
    check('H3 nos透传', bool(ue) and ue[0].get('nos') == r1.get('nos'),
          'nos=%s' % (ue[0].get('nos') if ue else None))
    check('H4 text取body', bool(ue) and ue[0].get('text') == '第一条用户消息',
          'text=%r' % (ue[0].get('text') if ue else None))
    check('H5 type/severity缺省', bool(ue) and ue[0].get('type') == 'progress'
          and ue[0].get('severity') == 'normal')

    # H6. since 水位过滤：只回水位之后的新用户消息（严格大于）
    ts1 = float(ue[0].get('ts', 0)) if ue else 0.0
    time.sleep(0.02)  # 保证第二条 ts 严格晚于水位+1ms
    r2 = cc.user_say(TEAM, '第二条用户消息', None)
    f2 = cc.feed(TEAM, ts1 + 0.001)
    ue2 = _user_entries(f2)
    check('H6 since水位过滤', len(ue2) == 1 and ue2[0].get('text') == '第二条用户消息',
          'n=%d texts=%s' % (len(ue2), [u.get('text') for u in ue2]))

    # H7. says 按 ts 升序混排
    f3 = cc.feed(TEAM, 0)
    ues = _user_entries(f3)
    tss = [float(u.get('ts', 0)) for u in ues]
    check('H7 升序排列', len(ues) == 2 and tss == sorted(tss), 'ts=%s' % tss)

    # H8. 合成是只读投影：team.say_log 不得含 _user（不写 say_log、不动 hear 语义）
    t = cc.teams.get(TEAM) or {}
    bad = [e for e in (t.get('say_log') or []) if e.get('codename') == '_user']
    check('H8 say_log纯净', len(bad) == 0,
          'say_log=%d条' % len(t.get('say_log') or []))

    # H9. 假组降级报错不炸
    f9 = cc.feed('no-such-team', 0)
    check('H9 假组报错', f9.get('ok') is False and '组不存在' in str(f9.get('error')))

    print('===RESULT ok=%d fail=%d===' % (ok, fail))
    shutil.rmtree(TMP, ignore_errors=True)
    sys.exit(0 if fail == 0 else 1)

if __name__ == '__main__':
    main()
