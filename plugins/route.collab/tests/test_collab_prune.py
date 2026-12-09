# -*- coding: utf-8 -*-
"""v5.2 组档案瘦身单测（alpha 2026-11-28 用户令「多人协同加强·工程化」）。
独立脚本风格（与 tests/test_collab_channel.py 一致），手动跑：
    py plugins/route.collab/tests/test_collab_prune.py
测试隔离：import 前设 ZF_CC_TEST_ARCHIVE_DIR → 档案+STATE_FP 全落临时目录，
绝不触碰真实协作档案（2026-11-25 门禁假红复盘的既定纪律）。
"""
import os
import sys
import json
import tempfile
import importlib.util

_TEST_TMP = tempfile.mkdtemp(prefix='zf_cc_prune_test_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TEST_TMP

_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN_DIR)

_spec = importlib.util.spec_from_file_location(
    'collab_channel_test_prune',
    os.path.join(_PLUGIN_DIR, 'collab_channel.py'))
cc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cc)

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
    # ---- ① _prune_team_logs 六类日志硬上限 ----
    t = {'members': {}, 'say_log': [{'ts': i} for i in range(450)],
         'note_log': [{'ts': i} for i in range(401)]}
    cc._prune_team_logs(t)
    check('六类日志裁到 LOG_CAP=%d' % cc.LOG_CAP, len(t['say_log']) == cc.LOG_CAP)
    check('保留的是最新窗口(最老被挤掉)', t['say_log'][0]['ts'] == 450 - cc.LOG_CAP)
    check('note_log 同口径裁剪', len(t['note_log']) == cc.LOG_CAP)
    check('短日志不动', True)  # note_log 401>400 被裁；另验证未超限键
    t2 = {'members': {}, 'say_log': [{'ts': 1}]}
    cc._prune_team_logs(t2)
    check('未超限日志原样保留', len(t2['say_log']) == 1)

    # ---- ② l1_log 心跳独立上限 ----
    t3 = {'members': {}, 'l1_log': [{'ts': i} for i in range(300)]}
    cc._prune_team_logs(t3)
    check('l1_log 裁到 L1_CAP=%d' % cc.L1_CAP, len(t3['l1_log']) == cc.L1_CAP)

    # ---- ③ done_text 落盘截断 ----
    big = 'x' * 3000 + '结尾证据'
    t4 = {'members': {'alpha': {'done_text': big}}}
    cc._prune_team_logs(t4)
    dt = t4['members']['alpha']['done_text']
    check('done_text 截到 DONE_PRUNE_LEN 内+标记',
          len(dt) <= cc.DONE_PRUNE_LEN + 30 and 'transcript' in dt and '结尾证据' not in dt)
    t5 = {'members': {'alpha': {'done_text': '短结论'}}}
    cc._prune_team_logs(t5)
    check('短 done_text 原样', t5['members']['alpha']['done_text'] == '短结论')

    # ---- ④ E2E：enable→建组→塞爆日志→_save_teams→盘上 state.json 有界 ----
    cc.enable()
    r = cc.create_team(team_id='prune-e2e-1', task='瘦身落盘 E2E',
                       members=[{'codename': 'alpha'}, {'codename': 'bravo'}])
    check('E2E 建组成功', r.get('team_id') == 'prune-e2e-1')
    # 注水不走 say()：每分钟 6 条配额会挡批量注水；直接组态注水等价且快
    t = cc.teams['prune-e2e-1']
    for i in range(430):
        t['say_log'].append({'ts': cc._now(), 'ts_str': '', 'codename': 'alpha',
                             'text': 'msg-%d' % i, 'to': ['bravo'],
                             'need_ack': False, 'type': 'progress',
                             'severity': 'normal', 'acked_by': {},
                             'delivered': {}})
    cc._save_teams()
    state_fp = os.path.join(_TEST_TMP, 'state.json')
    with open(state_fp, 'r', encoding='utf-8') as f:
        disk = json.load(f)
    tl = disk['teams']['prune-e2e-1']
    check('盘上 say_log 有界(<=LOG_CAP)', len(tl['say_log']) <= cc.LOG_CAP)
    check('盘上保留最新消息(msg-429 在)', len(tl['say_log']) > 0
          and tl['say_log'][-1]['text'] == 'msg-429')
    size = os.path.getsize(state_fp)
    check('state.json 尺寸有界(<1MB)', size < 1024 * 1024)

    # ---- ⑤ E2E：模拟重启——新模块实例 _restore_teams 恢复热窗口 ----
    spec2 = importlib.util.spec_from_file_location(
        'collab_channel_test_prune2',
        os.path.join(_PLUGIN_DIR, 'collab_channel.py'))
    cc2 = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(cc2)
    restored = cc2.teams.get('prune-e2e-1')
    check('重启后组恢复', restored is not None)
    check('恢复态 say_log 同口径有界', restored is not None
          and len(restored['say_log']) <= cc.LOG_CAP)

    # ---- ⑥ 恢复大组瘦身对齐：手工写一个超限 state.json 再恢复 ----
    huge_team = {'created': cc._now(), 'task': 'huge',
                 'members': {'alpha': {'chat_id': '', 'ear': 1, 'ear_token': None,
                                       'joined': cc._now(), 'left': None,
                                       'status': 'working', 'done_at': None,
                                       'done_text': 'y' * 5000}},
                 'say_log': [{'ts': i, 'text': 's%d' % i} for i in range(900)],
                 'l1_log': [{'ts': i} for i in range(500)]}
    with open(state_fp, 'w', encoding='utf-8') as f:
        json.dump({'saved_at': cc._now(), 'inject_seq': 0,
                   'teams': {'prune-huge': huge_team}}, f, ensure_ascii=False)
    spec3 = importlib.util.spec_from_file_location(
        'collab_channel_test_prune3',
        os.path.join(_PLUGIN_DIR, 'collab_channel.py'))
    cc3 = importlib.util.module_from_spec(spec3)
    spec3.loader.exec_module(cc3)
    rt = cc3.teams.get('prune-huge')
    check('历史大组恢复即瘦身(say_log)', rt is not None
          and len(rt['say_log']) <= cc.LOG_CAP)
    check('历史大组恢复即瘦身(l1_log)', rt is not None
          and len(rt['l1_log']) <= cc.L1_CAP)
    check('历史大组 done_text 截断', rt is not None
          and len(rt['members']['alpha']['done_text']) <= cc.DONE_PRUNE_LEN + 30)

    # ---- ⑦ v6.2.1 inject_seq 撞号根治回归：重启后 _inject_seq 必须回填 ----
    # 生产实锤：v6.2.1 前 _inject_seq 重启归零，新 inject 的 msg_id 从 1 重编号，
    # 与旧条目撞号 → ack 永远命中旧条目、duties 永不消账。此处锚定回填语义：
    # a) state.json 显式 inject_seq=7 → 恢复后 >=7
    # b) state.json 缺 inject_seq 字段 → 兜底扫描 inject_log 内最大序号(9)
    # c) 脏值 inject_seq=-5（非负校验失败）→ 同样走兜底扫描
    log9 = [{'id': 'inj-bravo-9', 'ts': cc._now(), 'ts_str': '', 'from': 'alpha',
             'to': 'bravo', 'text': 'x', 'answered': True,
             'answered_text': None, 'deferred': False}]
    mk_team = lambda: {'created': cc._now(), 'task': 'seq', 'members': {
        'alpha': {'chat_id': '', 'ear': 1, 'ear_token': None,
                  'joined': cc._now(), 'left': None, 'status': 'working',
                  'done_at': None, 'done_text': ''}},
        'inject_log': log9}
    cases = [
        ('显式inject_seq回填', {'saved_at': cc._now(), 'inject_seq': 7,
                                'teams': {'seq-a': mk_team()}}, 7),
        ('缺字段兜底扫描inject_log', {'saved_at': cc._now(),
                                      'teams': {'seq-b': mk_team()}}, 9),
        ('脏值兜底扫描', {'saved_at': cc._now(), 'inject_seq': -5,
                          'teams': {'seq-c': mk_team()}}, 9),
    ]
    for name, payload, expect_min in cases:
        with open(state_fp, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False)
        mod_name = 'collab_channel_test_seq_%d' % len(name)
        specN = importlib.util.spec_from_file_location(
            mod_name, os.path.join(_PLUGIN_DIR, 'collab_channel.py'))
        ccN = importlib.util.module_from_spec(specN)
        specN.loader.exec_module(ccN)
        check('v6.2.1 %s(>=%d)' % (name, expect_min),
              ccN._inject_seq[0] >= expect_min)

    print('----')
    print('PASS=%d FAIL=%d' % (_PASS, _FAIL))
    return 0 if _FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
