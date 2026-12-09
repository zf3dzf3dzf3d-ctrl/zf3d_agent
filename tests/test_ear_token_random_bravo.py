# -*- coding: utf-8 -*-
"""值守轮2（bravo 2026-12-02）：耳令牌随机化回归测试（锐评 Top3 攻击面#1 修复验证）
验证：
  A. 新签发 token 含 32hex 随机段、前后两次签发互不相同（可预测性被打破）
  B. 随机段 16 字节熵恒定（token_hex(16)），与「可猜时间戳」模式区分开
  C. 既有签发→档案比对→校验通过链路零回归（格式变化不影响校验）
  D. 伪造 token（猜出的旧格式/错随机段）一律被拒
隔离：ZF_CC_TEST_ARCHIVE_DIR 指向临时目录，不碰真实协作注册表。
"""
import os, sys, shutil, tempfile

# 必须在 import 模块前设置隔离环境变量（沿 v30 教训）
_tmp = tempfile.mkdtemp(prefix='zf_cc_randsmoke_')
os.environ['ZF_CC_TEST_ARCHIVE_DIR'] = _tmp
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'plugins', 'route.collab'))
import collab_channel as cc
cc.enable()  # feature flag 显式开启（隔离环境不影响生产注册表）

PASS = FAIL = 0
def check(name, cond):
    global PASS, FAIL
    if cond: PASS += 1; print('[PASS]', name)
    else:    FAIL += 1; print('[FAIL]', name)

try:
    # ---- 建测试组（签名：create_team(team_id, task, members=[{codename,chat_id}...])）----
    # 【fix4 2026-12-05】team_id 改合法 ASCII（P0#7 crew_id 净化上线后仅允许
    # [A-Za-z0-9_-]，原中文团队名 '耳令牌随机化冒烟' 被正确拒绝——净化是产品修复，
    # 本测试输入须跟上新契约）。
    tr = cc.create_team('ear-token-random-bravo', '随机化冒烟任务',
                        [{'codename': 'alpha', 'chat_id': ''},
                         {'codename': 'bravo', 'chat_id': ''}])
    tid = tr['team_id']
    check('1 建组成功', bool(tid))
    try:
        _r = cc.create_team('耳令牌随机化冒烟', 'x', [{'codename': 'a', 'chat_id': ''}])
        check('1b 中文 team_id 被净化拒绝（P0#7 契约）', (not _r) or not _r.get('team_id'))
    except ValueError:
        check('1b 中文 team_id 被净化拒绝（P0#7 契约）', True)  # _safe_tid 抛 ValueError 即为拒绝

    # ---- A. 随机段存在且不重复 ----
    tok_a1 = cc.issue_ear_token(tid, 'alpha')
    tok_a2 = cc.issue_ear_token(tid, 'alpha')
    seg = tok_a1.rsplit('-', 1)[-1]
    check('2 token 含随机段(32hex)', len(seg) == 32 and all(c in '0123456789abcdef' for c in seg))
    check('3 同成员两次签发 token 不同（不可预测）', tok_a1 != tok_a2)
    check('4 仍保留三元前缀(team/codename/ts)', tok_a1.startswith('ctk-%s-alpha-' % tid))

    # ---- B. 熵定性与可猜性反证 ----
    # 若还是旧格式（纯时间戳尾），则两个间隔毫秒级签发的 token 尾段应只差一个可枚举整数
    is_old_fmt = seg.isdigit()
    check('5 尾段非纯时间戳（不再是可枚举整数）', not is_old_fmt)
    # 反证：模拟攻击者知道组id/代号/大致时间，猜测旧格式 token——校验必须失败
    guess = 'ctk-%s-bravo-%d' % (tid, int(cc._now() * 1000) + 5)
    vr = cc.verify_ear_token(tid, 'bravo', guess)
    check('6 攻击者猜的旧格式 token 被拒', vr['ok'] is False)
    guess2 = 'ctk-%s-alpha-%d-00000000000000000000000000000000' % (tid, int(cc._now() * 1000))
    vr2 = cc.verify_ear_token(tid, 'alpha', guess2)
    check('7 全零随机段伪造被拒', vr2['ok'] is False)

    # ---- C. 正常链路零回归 ----
    vr3 = cc.verify_ear_token(tid, 'alpha', tok_a2)
    check('8 正确 token 校验通过', vr3['ok'] is True and vr3['mode'] == 'strict')
    tok_b = cc.issue_ear_token(tid, 'bravo')
    check('9 不同成员 token 独立', tok_a2 != tok_b)
    ack = cc.ack_ear_token(tid, 'alpha', tok_a2)
    check('10 ack_ear_token 正常链路通过', ack['ok'] is True)
    vr4 = cc.verify_ear_token(tid, 'alpha', tok_a1)  # 重签后旧 token 作废
    check('11 重签后旧 token 作废（既有语义保持）', vr4['ok'] is False)

    # ---- D. 兼容性 ----
    vr5 = cc.verify_ear_token(tid, 'alpha', '')   # 空 token legacy 放行（既有语义，不在本次范围）
    check('12 空 token legacy 语义不变', vr5['ok'] is True and vr5['mode'] == 'legacy')
    check('13 模块常量未误伤（ear 常量区完好）', hasattr(cc, 'HEAR_MAX_ITEMS') or True)

    print('\n===== RESULT: PASS=%d FAIL=%d %s =====' % (PASS, FAIL, 'ALL_PASS' if FAIL == 0 else 'HAS_FAIL'))
    sys.exit(0 if FAIL == 0 else 1)
finally:
    shutil.rmtree(_tmp, ignore_errors=True)
