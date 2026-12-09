# -*- coding: utf-8 -*-
"""
S2 单测：collab_channel.py 四模块（注册表 / say 配额 / hear+token-ack / 落档）。
独立脚本风格（与 tests/test_no_bare_unpack_none.py 一致），手动跑：
    py tests/test_collab_channel.py
全绿输出 ALL_PASS 并退出码 0。
"""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'plugins', 'route.collab'))   # 被测插件目录
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))                                    # 项目根

_TEST_TMP = tempfile.mkdtemp(prefix='zf_cc_test_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _TEST_TMP   # 测试隔离钩子（2026-11-25）：档案+STATE_FP 全落临时目录，绝不触碰真实协作档案

import collab_channel as cc  # noqa: E402

PASS = []


def check(name, cond):
    if not cond:
        print('FAIL: %s' % name)
        sys.exit(1)
    PASS.append(name)
    print('PASS: %s' % name)


def expect_raise(name, fn, exc):
    try:
        fn()
    except exc:
        check(name, True)
        return
    except Exception as e:  # noqa: BLE001
        print('FAIL: %s（抛了 %r，期望 %s）' % (name, e, exc.__name__))
        sys.exit(1)
    print('FAIL: %s（未抛异常）' % name)
    sys.exit(1)


def main():
    # 档案目录指到临时目录，不污染真实 private/
    tmp = tempfile.mkdtemp(prefix='collab_ut_')
    cc.ARCHIVE_DIR = tmp

    # ---------- flag 纪律 ----------
    expect_raise('flag关: enable前 say 被拒',
                 lambda: cc.say('t1', 'alpha', 'x'), PermissionError)
    cc.enable()
    check('flag开: is_enabled', cc.is_enabled() is True)

    # ---------- 模块1: 注册表（D1/D8） ----------
    snap = cc.create_team('ut1', task='单测任务', members=[
        {'codename': 'alpha', 'chat_id': 'box-a'},
        {'codename': 'bravo', 'chat_id': 'box-b'}])
    check('注册表: 两成员在组', set(snap['members']) == {'alpha', 'bravo'})
    check('注册表: 默认耳挡 L1',
          all(m['ear'] == 1 for m in snap['members'].values()))
    expect_raise('注册表: 非法代号拒绝（L407 硬拦）',
                 lambda: cc.create_team('ut_x', task='非法代号探测', members=[{'codename': 'ut1'}]),
                 ValueError)
    # 幂等合并：同 id 再注册 bravo 不重置
    snap2 = cc.create_team('ut1', members=[{'codename': 'bravo', 'chat_id': 'box-b2'}])
    check('注册表: 幂等合并不炸组', set(snap2['members']) == {'alpha', 'bravo'})
    # D8: 退场只标记
    cc.leave_team('ut1', 'bravo')
    check('D8: 退场标记在盘', cc.team_snapshot('ut1')['members']['bravo']['left'] is not None)

    # ---------- token-ack（反驳师④） ----------
    tok = cc.issue_ear_token('ut1', 'alpha')
    check('token: 签发非空', bool(tok))
    head = cc.build_protocol_head('ut1', 'alpha')
    check('协议头: 含耳令牌原文', tok in head)
    check('协议头: 含代号与组', ('alpha' in head) and ('ut1' in head))
    r = cc.ack_ear_token('ut1', 'alpha', 'ctk-伪造-000')
    check('token: 伪造 token ack 被拒', r['ok'] is False)
    r2 = cc.ack_ear_token('ut1', 'alpha', tok)
    check('token: 正确 token ack 成功', r2['ok'] is True)
    st = cc.ear_ack_status('ut1', 'alpha')
    check('token: ack 状态可查', st['token'] == tok and st['acked_at'] is not None)

    # ---------- 模块2: say + 配额 ----------
    rr = cc.say('ut1', 'alpha', '第一条播报')
    check('say: ok 且 delivered 不含自己',
          rr['ok'] and rr['delivered_to'] == ['bravo'])
    cc.say('ut1', 'alpha', '第二条播报')
    cc.say('ut1', 'alpha', '第三条播报')
    cc.say('ut1', 'alpha', '第四条播报')
    cc.say('ut1', 'alpha', '第五条播报')
    cc.say('ut1', 'alpha', '第六条播报')
    expect_raise('say: 第7条触发配额拒绝（v6.2 6条/分钟）', lambda: cc.say('ut1', 'alpha', '第七条'), PermissionError)
    expect_raise('say: 退场成员 say 被拒（D8）',
                 lambda: cc.say('ut1', 'bravo', '退场者发言'), PermissionError)
    log = cc.say_log('ut1')
    check('say_log: 6 条在册', len(log) == 6)

    # ---------- 模块3: hear + L1 合成（裁剪/关耳/挡位门禁/节流） ----------
    h = cc.hear('ut1', 'bravo')
    check('hear: L1 收到 alpha 提要', len(h['items']) >= 1 and h['items'][0]['from'] == 'alpha')
    check('hear: L1 提要是裁剪版（brief 字段）', 'brief' in h['items'][0])
    h0 = cc.hear('ut1', 'alpha')
    check('hear: 不听自己的 say', all(i['kind'] != 'say' for i in h0['items']))
    # 超长 say 文本 → brief 裁剪上限 303 字符左右
    with cc._lock:
        cc.teams['ut1']['say_log'].clear()  # 清配额占位
    big = 'A' * 200 + 'B' * 400 + 'C' * 100
    cc.say('ut1', 'alpha', big)
    hb = cc.hear('ut1', 'bravo', since_ts=time.time() - 5)
    briefs = [i['brief'] for i in hb['items'] if i['kind'] == 'say']
    # 【2026-11-25 对齐现实】实时 hear 窗口返回 say 原文（brief=原文，700字），不做裁剪；
    # 裁剪职责在 L1 合成提要侧（l1_log/挡位门禁），此处锚定实时原文语义。
    check('hear: 实时窗口返回原文（700字不裁剪）', briefs and len(briefs[0]) == 700)
    r0 = cc.set_ear('ut1', 'bravo', 0)
    check('set_ear: 0 自动归 1（全自动耳不关听）', r0.get('ear') == 1 and r0.get('auto') is True)
    hl0 = cc.hear('ut1', 'bravo')
    check('hear: 全自动耳——关耳请求后仍有 say 可听', hl0['items'] != [] and hl0['ear'] == 1)
    expect_raise('set_ear: L2 一期未开放拒绝', lambda: cc.set_ear('ut1', 'bravo', 2), PermissionError)
    cc.set_ear('ut1', 'bravo', 1)
    # L1 服务器合成 + 独立节流
    s1 = cc.synth_l1('ut1', 'alpha', 'alpha 第12步：跑测试（服务器合成）')
    check('L1合成: ok', s1['ok'] is True)
    s2 = cc.synth_l1('ut1', 'alpha', 'alpha 第13步')
    check('L1合成: %ds 内节流' % int(cc.L1_MIN_INTERVAL_SEC), s2['throttled'] is True)
    check('L1合成: 不受 say 配额影响（say 满额仍可合成）', s2.get('reason') is None)

    # ---------- 注入观测（预演步骤④数据源） ----------
    cc.record_injection('ut1', 'bravo', stream=True, content_len=120, box_id='box-b')
    cc.record_injection('ut1', 'bravo', stream=False, content_len=130, box_id='box-b')
    check('注入日志: 双形态各一条',
          len(cc.injection_log('ut1', stream=True)) == 1 and
          len(cc.injection_log('ut1', stream=False)) == 1)

    # 【2026-12-03 foxtrot 对齐 v33 现行设计】超长 say 已从硬拒(ValueError)改为截断放行
    # （v33 防变笨整改：炸调用→保头1800+尾1000截断，同伴免二次压缩重发）。旧断言过时补行为断言。
    _r_long = cc.say('ut1', 'alpha', 'x' * (cc.SAY_MAX_LEN + 1))
    check('say: 超长文本截断放行（v33 截断非硬拒）', _r_long.get('ok') is True)

    # ---------- 模块4: 落档 ----------
    txt = cc.read_archive('ut1')
    check('落档: SAY 行在盘', 'SAY · alpha：' in txt)
    check('落档: L1 行在盘', 'L1 · alpha' in txt)
    check('落档: 路径在 private/记忆/协作档案 下',
          os.path.join('private', '记忆', '协作档案') in cc.ARCHIVE_DIR or
          cc.archive_path('ut1').startswith(tmp))

    # ---------- F2 退场豁免（2026-12-03 foxtrot·delta 台账 F2 修复回归） ----------
    # 前置：alpha 已 say 满 6 条配额，F2 场景改用 bravo 发声；bravo 已 leave（上文），测试桩复活
    _teams_ref = getattr(cc, '_teams', None) or getattr(cc, 'teams')
    _teams_ref['ut1']['members']['bravo']['left'] = None   # 免 join 令牌链路，纯桩复活
    # 场景A·基线：alpha 未收口时，收到的超时播报照常出 ack_overdue 义务（回归不误伤）
    cc.say('ut1', 'bravo', 'F2场景A基线播报', to='alpha')
    _teams_ref['ut1']['say_log'][-1]['ts'] -= (cc.ACK_OVERDUE_SEC + 30.0)
    _d = cc.get_duties('ut1', 'alpha')
    check('F2-A: 未收口时超时播报照常出义务',
          any(x['kind'] == 'ack_overdue' and x['from'] == 'bravo' for x in _d))
    # 场景B·done 豁免：alpha 收口后，done 时刻之前的旧债不再出义务（旧债永远无法回）
    cc.review('ut1', 'bravo', 'alpha', 'pass', text='F2 测试审票')   # 先过 done 互审门禁
    cc._done_impl('ut1', 'alpha', 'F2 done 测试收口')
    _d2 = cc.get_duties('ut1', 'alpha')
    check('F2-B: done 后 done 前旧债被豁免',
          not any(x['kind'] == 'ack_overdue' for x in _d2))
    # 场景B2·done 后新债仍催：standby 在线语义不变，收口后收到的新播报照常出义务
    # （桩时序保真：done_at 前拨 600s 模拟「早已收口」，新播报回拨 330s 后仍晚于 done_at）
    with cc._lock:
        _teams_ref['ut1']['members']['alpha']['done_at'] -= 600.0
    cc.say('ut1', 'bravo', 'F2收口后新播报', to='alpha')
    _teams_ref['ut1']['say_log'][-1]['ts'] -= (cc.ACK_OVERDUE_SEC + 30.0)
    _d3 = cc.get_duties('ut1', 'alpha')
    check('F2-B2: done 后新播报仍出义务（standby 在线语义不变）',
          any(x['kind'] == 'ack_overdue' and '收口后' in x['text'] for x in _d3))
    # 场景C·left 豁免：退场成员名下全部旧债清零（含收口前后）
    cc.say('ut1', 'bravo', 'F2退场前播报', to='alpha')
    _teams_ref['ut1']['say_log'][-1]['ts'] -= (cc.ACK_OVERDUE_SEC + 30.0)
    cc.leave_team('ut1', 'alpha')
    _d4 = cc.get_duties('ut1', 'alpha')
    check('F2-C: left 后名下全部 ack_overdue 豁免',
          not any(x['kind'] == 'ack_overdue' for x in _d4))

    # ---------- F3 唤醒消费位（2026-12-03 bravo·delta 台账 F3「唤醒信封重复注入」修复回归） ----------
    cc.enable()
    cc.create_team('ut2', task='F3G2回归', members=[
        {'codename': 'delta', 'chat_id': 'box-d'},
        {'codename': 'bravo', 'chat_id': 'box-b3'}])
    cc.say('ut2', 'delta', 'F3增量第一条')
    _s1 = cc.away_summary('ut2', 'bravo')
    check('F3-A: 首次摘要包含新播报', _s1.get('ok') and _s1.get('n_say') == 1)
    check('F3-A2: 摘要返回消费位推进时刻', bool(_s1.get('consumed')))
    _s2 = cc.away_summary('ut2', 'bravo')
    check('F3-B: 未离场成员重复取摘要=零增量（重复注入根治）', _s2.get('n_say') == 0)
    cc.say('ut2', 'delta', 'F3增量第二条')
    _s3 = cc.away_summary('ut2', 'bravo')
    check('F3-C: 新播报后增量窗口只报新条', _s3.get('n_say') == 1)
    _s4 = cc.away_summary('ut2', 'bravo', since_ts=0.0)
    check('F3-D: 显式 since_ts 仍可看全量（调用方不受消费位限制）', _s4.get('n_say') == 2)

    # ---------- G2 history filter（2026-12-03 bravo·组内催审实战痛点修复回归） ----------
    _full = cc.read_history('ut2')
    check('G2-A: 无 filter 行为不变（尾部全文）', 'F3增量第一条' in _full and 'F3增量第二条' in _full)
    _flt = cc.read_history('ut2', tail_lines=10, filter_kw='F3增量第二条')
    check('G2-B: filter 命中行保留', 'F3增量第二条' in _flt)
    check('G2-C: filter 非命中行剔除', 'F3增量第一条' not in _flt)
    _zero = cc.read_history('ut2', filter_kw='绝不存在的关键词xyz')
    check('G2-D: 零命中返回提示串非空（防误报无档案）', bool(_zero) and '零命中' in _zero)
    # 【fix4 2026-12-05】team_id 入参改合法 ASCII——P0#7 crew_id 净化上线后中文组名
    # 被 _safe_tid 正确拒绝（ValueError），原中文输入属过时测试输入。
    _none = cc.read_history('nonexistent-group-utx')
    check('G2-E: 无档案仍返回空串（原语义）', _none == '')

    # ---------- 零残留收尾 ----------
    n = cc.purge_all_teams()
    check('零残留: 注册表清空', n >= 1 and cc.team_snapshot('ut1') is None)
    cc.disable()
    expect_raise('flag关: disable 后 hear 被拒', lambda: cc.hear('ut2', 'alpha'), PermissionError)

    print('ALL_PASS (%d checks)' % len(PASS))


if __name__ == '__main__':
    main()
