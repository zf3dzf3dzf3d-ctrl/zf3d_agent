# -*- coding: utf-8 -*-
"""v44.1 修复回归测试（alpha 2026-12-01，接 test_v44_foundbugs.py 定罪翻转）。
断言四毛病已修复：毛病消失=PASS；毛病复现=FAIL。
独立脚本风格同 tests/test_collab_prune.py，手动跑：
    py plugins/route.collab/tests/test_v44_fixes.py
"""
import os
import sys
import time
import io
import tempfile
import importlib.util

_TEST_TMP = tempfile.mkdtemp(prefix='zf_cc_fix_test_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TEST_TMP

_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN_DIR)


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(
        name, os.path.join(_PLUGIN_DIR, filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cc = _load('collab_channel_test_fix', 'collab_channel.py')
cs = _load('collab_stream_test_fix', 'collab_stream.py')
cml = _load('collab_manager_llm_test_fix', 'collab_manager_llm.py')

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
    payload = {'ok': True, 'team_id': 't', 'members': {'a': {}}, 'says': [],
               'injects': [], 'inj_open': 0, 'note_count': 0,
               'traffic_total': 0, 'server_ts': 1.0, 'now': 1.0}

    # ---- FIX-1：全部默认事件（event_name=None）→ 前端 onmessage 可收 ----
    frames, h = cs.build_frames(payload, '')
    check('FIX-1a 帧为默认事件(无 event 名)=%s'
          % [ev for ev, _ in frames], len(frames) == 1 and frames[0][0] is None)
    check('FIX-1b 帧不带"event:"行', 'event:' not in frames[0][1])

    # ok=False → gone 帧仍是默认事件且 data 内嵌 ok:false（前端 !j.ok 分支兼容）
    frames_bad, _ = cs.build_frames({'ok': False}, '')
    import json as _json
    check('FIX-1c gone 帧默认事件+ok:false',
          len(frames_bad) == 1 and frames_bad[0][0] is None
          and _json.loads(frames_bad[0][1]).get('ok') is False)

    # ---- FIX-3：内容不变仅时钟变 → 不推帧（防洪生效）----
    f1, h1 = cs.build_frames(payload, '')
    p2 = dict(payload)
    p2['now'] = 99.0
    p2['server_ts'] = 77.0
    f2, h2 = cs.build_frames(p2, h1)
    check('FIX-3a 内容不变仅 now/server_ts 变不推帧', f2 == [] and h2 == h1)
    p3 = dict(payload)
    p3['says'] = [{'ts': 5, 'codename': 'a', 'text': '新消息'}]
    f3, h3 = cs.build_frames(p3, h1)
    check('FIX-3b 真实内容变化照常推帧', len(f3) == 1 and f3[0][0] is None)

    # ---- FIX-2：note(_manager) 系统便签落组成功 ----
    cc.enable()
    r = cc.create_team(team_id='fix-t1', task='回归 _manager',
                       members=[{'codename': 'alpha'}])
    check('建组成功', r.get('team_id') == 'fix-t1')
    rn = cc.note(team_id='fix-t1', codename='_manager',
                 text='🤖 总管建议（AI 建议·待人工拍板）：测试')
    check('FIX-2a note(_manager) 成功落组', rn.get('by') == '_manager')
    check('FIX-2b 便签真实入账 note_log',
          cc.teams['fix-t1']['note_log'][-1]['by'] == '_manager')
    rejected = False
    try:
        cc.note(team_id='fix-t1', codename='_intruder', text='冒名')
    except (ValueError, KeyError):
        rejected = True
    check('FIX-2c 其他未知代号仍被拒（白名单只放 _manager）', rejected)
    try:
        cc.note(team_id='fix-t1', codename='_manager', text='x', pin=True)
        pinned_rejected = False
    except (ValueError, PermissionError):
        pinned_rejected = True
    check('FIX-2d _manager pin 仍被拒（钉区只由人管理）', pinned_rejected)

    # ---- FIX-4：完工线程退出 _workers ----
    cml.manager_toggle(enabled=True, model='x')
    cml.advise_async('fix-t1', '回归消息', note_fn=None)
    time.sleep(1.2)
    alive = [t for t in cml._workers if t.is_alive()]
    check('FIX-4 完工线程已退出 _workers（残留=%d 存活=%d）'
          % (len(cml._workers), len(alive)),
          len(cml._workers) == 0 and len(alive) == 0)
    cml.manager_toggle(enabled=False)

    print('----')
    print('PASS=%d FAIL=%d（回归语义：FAIL=毛病复现）' % (_PASS, _FAIL))
    return 0 if _FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
