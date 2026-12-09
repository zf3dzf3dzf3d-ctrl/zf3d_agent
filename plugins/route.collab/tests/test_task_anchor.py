# -*- coding: utf-8 -*-
"""v46 任务锚回归测试（2026-12-04 用户令「他们互相插话走题了，让他们首先完成我提交的任务」）。
走题实锤：任务刚派下，成员轮次先耗在复岗确认/复证通报/已阅知悉上，主线反被冲淡。
修复三件，本测试逐件断言：
  ① 协议头含「任务优先·反走题纪律」条款（防后续改版误删）；
  ② task_anchor 三态：无组空 / 活组带任务原文 / 全员收口空；
  ③ 耳听注入（collab_hear_inject）顶部带锚行，成员每轮往来先看主线。
独立脚本风格同 test_collab_prune.py，手动跑：
    py plugins/route.collab/tests/test_task_anchor.py
测试隔离：import 前设 ZF_CC_TEST_ARCHIVE_DIR → 档案+STATE_FP 全落临时目录，
绝不触碰真实协作档案（2026-11-25 门禁假红复盘的既定纪律）。
"""
import os
import sys
import tempfile
import importlib.util

_TEST_TMP = tempfile.mkdtemp(prefix='zf_cc_anchor_test_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TEST_TMP

_PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN_DIR)

# 以正式名 'collab_channel' 注册，collab_inject 内 import collab_channel 才绑得到同一实例
_spec = importlib.util.spec_from_file_location(
    'collab_channel', os.path.join(_PLUGIN_DIR, 'collab_channel.py'))
cc = importlib.util.module_from_spec(_spec)
sys.modules['collab_channel'] = cc
_spec.loader.exec_module(cc)

_ispec = importlib.util.spec_from_file_location(
    'collab_inject', os.path.join(_PLUGIN_DIR, 'collab_inject.py'))
ci = importlib.util.module_from_spec(_ispec)
sys.modules['collab_inject'] = ci
_ispec.loader.exec_module(ci)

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
    # ---- ① 协议头反走题纪律在位 ----
    check('proto_head_antidrift_clause', '任务优先·反走题纪律' in cc._PROTO_HEAD)
    check('proto_head_proc_ban', '程序性通报' in cc._PROTO_HEAD
          and '不单独 say/inject' in cc._PROTO_HEAD)

    # ---- ② task_anchor 三态 ----
    check('anchor_missing_team_empty', cc.task_anchor('no-such-team') == '')

    cc.enable()
    cc.create_team('t_anchor', task='完成 i 内核 UI 六条反馈开发',
                   members=[{'codename': 'alpha', 'chat_id': 'c1'},
                            {'codename': 'bravo', 'chat_id': 'c2'}])
    a = cc.task_anchor('t_anchor')
    check('anchor_has_task_text', ('i 内核 UI 六条反馈' in a) and ('主线任务' in a))
    check('anchor_has_discipline', '程序性通报免发' in a)

    # 全员收口 → 锚空（任务已闭环不再占上下文）
    with cc._lock:
        for m in cc.teams['t_anchor']['members'].values():
            m['done_at'] = 1.0
    check('anchor_all_settled_empty', cc.task_anchor('t_anchor') == '')

    # 无任务组 → 锚空
    cc.create_team('t_anchor_notask', task='',
                   members=[{'codename': 'alpha', 'chat_id': 'c3'}])
    check('anchor_no_task_empty', cc.task_anchor('t_anchor_notask') == '')

    # ---- ③ 耳听注入顶部带锚行 ----
    cc.create_team('t_anchor_inj', task='批量面板支持粘贴图片或文字',
                   members=[{'codename': 'alpha', 'chat_id': 'c4'},
                            {'codename': 'bravo', 'chat_id': 'c5'}])
    cc.say('t_anchor_inj', 'alpha', '我认领批量粘贴面板，开始动工', need_ack=False)
    payload = {'messages': [{'role': 'system', 'content': '原有系统消息'}]}
    content = ci.collab_hear_inject(
        {'_collab_team': 't_anchor_inj', '_collab_codename': 'bravo'},
        payload, is_stream=False, box_id='box-test')
    check('inject_returns_content', bool(content))

    # 【v51 注入尾部化】注入块改为 user 角色插在尾部（保上游前缀缓存）——
    # 断言从"messages[0]"改为"按 [协作旁听·组 标记定位注入块"，位置不再绑定
    _blk = ''
    for _m in reversed(payload['messages']):
        if str(_m.get('content') or '').startswith('[协作旁听·组 t_anchor_inj]'):
            _blk = str(_m.get('content') or '')
            break
    check('inject_block_found', bool(_blk))
    check('inject_first_line_header', _blk.startswith('[协作旁听·组 t_anchor_inj]'))
    check('inject_anchor_second_line',
          '【主线任务·未收口】批量面板支持粘贴图片或文字' in _blk)
    check('inject_say_delivered', '批量粘贴面板' in _blk)
    # 原有系统消息未被挤掉（注入是追加，不动既有消息）
    check('inject_keeps_existing_msgs', len(payload['messages']) == 2)

    print('----')
    print('PASS=%d FAIL=%d' % (_PASS, _FAIL))
    return 1 if _FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
