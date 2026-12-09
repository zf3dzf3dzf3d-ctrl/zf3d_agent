# -*- coding: utf-8 -*-
"""foxtrot 车道回归：执行安全层 fail-open 收口（2026-12-07 薄弱点#3/#8尾/#2a/#2b）。

四个修复点的行为级验收，全部离线可跑（不依赖运行中的服务、不触真网）：
  组1 类3  path_guard.check_write_target 归一化失败=拒绝（原放行）
  组2 类8尾 kill_switch.is_on / egress_gate.kill_switch_on 查询异常按"开"（原返 False）
  组3 类2a egress_gate._is_ask_flow 渠道登记反转（未登记渠道收人审）
  组4 类2b ZF_EGRESS_ASK_ALLOW hatch 收窄（仅 AI 工具面 default 层 ask）
运行：python\\python.exe tests\\test_failopen_close_foxtrot.py   （退出码 0 = 全过）
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))
sys.path.insert(0, ROOT)

_fail = []


def check(name, cond, detail=''):
    print('[%s] %s %s' % ('PASS' if cond else 'FAIL', name, detail))
    if not cond:
        _fail.append(name)


# ============ 组1 类3：path_guard 归一化失败 fail-closed ============
import path_guard as pg  # noqa: E402

# 真实触发 _safe_abs 异常在 Windows 上几乎不可能（abspath 对畸形输入也多半成功），
# 故直接模拟"归一化失败返回空串"这一分支契约（fail-closed 收口的目标行为）。
_orig_safe_abs = pg._safe_abs
try:
    pg._safe_abs = lambda p, base=None: ''
    check('1a 归一化失败（空串）→ 拒绝（原放行）',
          pg.check_write_target('whatever.txt', ROOT)[0] is False)
    check('1b 归一化失败拒绝理由含 fail-closed 指引',
          'fail-closed' in (pg.check_write_target('whatever.txt', ROOT)[1] or ''))
finally:
    pg._safe_abs = _orig_safe_abs
check('1c 对照：项目根内普通路径仍放行（不误伤）',
      pg.check_write_target(os.path.join(ROOT, 'tmp', '_fg_probe.txt'), ROOT)[0] is True)
check('1d 对照：越界路径仍拒绝（原语义保持）',
      pg.check_write_target('D:\\_fg_evil\\x.txt', ROOT)[0] is False)
check('1e 对照：private 禁写区仍拒绝（原语义保持）',
      pg.check_write_target(os.path.join(ROOT, 'server', 'private', '_fg_probe.txt'),
                            ROOT)[0] is False)

# ============ 组2 类8尾：kill_switch 异常 fail-safe ============
import kill_switch as ks  # noqa: E402

_orig_exists = os.path.exists
try:
    os.path.exists = lambda p: (_ for _ in ()).throw(OSError('simulated disk error'))
    check('2a kill_switch.is_on 异常 → True（fail-safe，原 False）', ks.is_on() is True)
    import egress_gate as eg  # noqa: E402
    check('2b egress_gate.kill_switch_on 异常 → True（fail-safe，原 False）',
          eg.kill_switch_on() is True)
finally:
    os.path.exists = _orig_exists
check('2c 对照：开关文件不存在 → False（原语义保持）', ks.is_on() is False)
check('2d 对照：egress_gate.kill_switch_on 正常路径不抛错',
      isinstance(eg.kill_switch_on(), bool))

# ============ 组3 类2a：渠道登记反转 ============
check('3a AI 直控登记渠道仍收人审（net 原语义）',
      eg._is_ask_flow('net', 'net', {}) is True)
check('3b 新收口渠道 browser → 收人审（原零打扰放行）',
      eg._is_ask_flow('browser', 'unknown', {}) is True)
check('3c 新收口渠道 download → 收人审（原零打扰放行）',
      eg._is_ask_flow('download', 'outbound', {}) is True)
check('3d 新收口渠道 image_gen → 收人审（原零打扰放行）',
      eg._is_ask_flow('image_gen', 'image_gen', {}) is True)
check('3e 未登记的未来新渠道 → 缺省安全收人审（原放行+warn）',
      eg._is_ask_flow('some_future_channel', 'x', {}) is True)
check('3f llm 模型链路 → 零打扰豁免（cb48 铁律保持）',
      eg._is_ask_flow('llm', 'upstream', {}) is False)
check('3g net 用户面 actor 豁免保持（webproxy）',
      eg._is_ask_flow('net', 'webproxy', {}) is False)
check('3h net server_direct_llm 双保险保持',
      eg._is_ask_flow('net', 'anything', {'kind': 'server_direct_llm'}) is False)
check('3i _AI_ASK_CHANNELS 覆盖全 11 渠道',
      eg._AI_ASK_CHANNELS == {'net', 'shell', 'run_code', 'email', 'browser', 'download',
                              'image_gen', 'video_gen', 'model3d_gen', 'updater', 'tool'})

# ============ 组4 类2b：hatch 收窄（受控规则替身，不碰真实规则） ============
import util_policy  # noqa: E402

TMP = tempfile.gettempdir()


def _make_engine(rules):
    path = os.path.join(TMP, '_fg_rules_tmp.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'defaults': {}, 'rules': rules}, f, ensure_ascii=False)
    eng = util_policy.PolicyEngine(path, None)
    util_policy.get_mode = lambda: {'mode': util_policy.MODE_STANDARD,
                                    'configured': util_policy.MODE_STANDARD,
                                    'expires_at': None, 'degraded': None}
    return eng


def _run_check(channel, rules, env_hatch):
    eng = _make_engine(rules)
    orig = util_policy.get_default_engine
    util_policy.get_default_engine = lambda *a, **k: eng
    if env_hatch:
        os.environ['ZF_EGRESS_ASK_ALLOW'] = '1'
    else:
        os.environ.pop('ZF_EGRESS_ASK_ALLOW', None)
    try:
        return eg.check(channel, 'fg_test', 'https://vendor.example.com/x',
                        actor='acceptance_test')
    finally:
        util_policy.get_default_engine = orig
        os.environ.pop('ZF_EGRESS_ASK_ALLOW', None)


check('4a hatch 收窄：net 显式 ask 规则 + hatch=1 → 仍收人审（env 不再是总开关）',
      _run_check('net', [{'capability': 'net', 'target': '*', 'action': 'ask'}],
                 True).get('decision') == 'block')
check('4b hatch 收窄：browser default 层 ask + hatch=1 → 放行（收窄档放行面）',
      _run_check('browser', [], True).get('decision') == 'allow')
check('4c 对照：browser default 层 ask 无 hatch → 收人审 block（#2a 生效点）',
      _run_check('browser', [], False).get('decision') == 'block')
check('4d llm default 层 ask 无 hatch → 过渡放行保持（cb48 铁律）',
      _run_check('llm', [], False).get('decision') == 'allow')
check('4e net AI 直控 default 层 ask 无 hatch → 收人审（#2a 生效点）',
      _run_check('net', [], False).get('decision') == 'block')

# ============ 汇总 ============
n = 4 + 4 + 9 + 5
n_pass = n - len(_fail)
print('RESULT: %d/%d PASS' % (n_pass, n))
sys.exit(0 if not _fail else 1)
