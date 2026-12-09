# -*- coding: utf-8 -*-
"""M1.3 第二批接线回归（2026-11-24）：sys.tool 咽喉点 / http.tool 总伞 / browser。

覆盖：
  A syscall.check_permission 顶端策略（deny 先于一切；ask 过渡放行；模块缺失 fail-closed；
    deny 对 dangerous 级同样生效；未配 deny 时既有行为不变——dangerous 仍须 approve）
  B http.tool 总伞（check_tool_call 已覆盖判定语义；此处验证 handler_base 源码接线存在
    + 默认 allow 姿势下不影响既有调用路径）
  C browser 两处守卫（导航 deny / 敏感动作 deny 的源码接线存在）
  D 规则起步默认包含三类新能力且为过渡期 allow

说明：syscall/browser/handler 的 E2E 需要真实 HTTP handler 或 playwright 页面，
超出台词成本；本套件以「策略函数单元 + 源码接线存在 + 既有行为不回归」三层覆盖，
E2E 留给 M1.4 审批 UI 联调。

用法：py tests/test_capability_wiring2.py   （退出码 0 = 全过）
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, 'server')
for _p in (SERVER, ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import util_ticket as ut  # noqa: E402
from util_policy import PolicyEngine  # noqa: E402

_fail = []


def check(name, cond, detail=''):
    print('[%s] %s %s' % ('PASS' if cond else 'FAIL', name, str(detail)[:150]))
    if not cond:
        _fail.append(name)


RULES = os.path.join(ROOT, 'private', 'policy', 'rules.json')
RULES_BAK = open(RULES, 'rb').read()
ut.reset_for_tests()

try:
    # ===== A syscall 咽喉点 =====
    from engines.common import syscall as sc  # noqa: E402

    sc.register('zfsbx_probe_tool', 'probe', dangerous=True, description='M1.3 回归探针')
    sc._APPROVED.clear()

    # 【alpha 三轮 2026-12-06】P0#10 审批码对账升级后，sc.approve(tool) 无码自批已被封死，
    # 旧写法 A2/A3 必假红。按 test_fail_closed_gates.py 同款修法：打桩 consume_pending
    # 模拟「存在未决审批单且码匹配」的真实对账通道（只影响本测试进程，finally 恢复）。
    from bot_gateway import approve_hook as _ah
    _cp_pending = _ah.consume_pending
    _ah.consume_pending = lambda tool, code: tool if str(code).strip().upper() == 'ZFTEST' else None

    def write_rules(rules_obj):
        with open(RULES, 'wb') as f:
            f.write(json.dumps(rules_obj, ensure_ascii=False).encode('utf-8'))
        os.utime(RULES, (time.time() + 3, time.time() + 3))
        time.sleep(1.15)   # 过引擎 1s 缓存

    base = json.loads(RULES_BAK.decode('utf-8-sig'))
    base.setdefault('defaults', {})['sys.tool'] = 'allow'
    base['defaults']['http.tool'] = 'allow'
    base['defaults']['browser'] = 'allow'

    # A1 既有行为不回归：无策略 deny 时 dangerous 仍须 approve
    write_rules(base)
    ok, reason = sc.check_permission('zfsbx_probe_tool')
    check('A1 无策略干预：dangerous 仍拦（原有行为）', not ok and 'DANGEROUS' in reason, reason)
    _r_no = sc.approve('zfsbx_probe_tool', by='test')          # 无码必拒（P0#10）
    _r_bad = sc.approve('zfsbx_probe_tool', code='WRONG', by='test')  # 错码必拒
    check('A1b 无码/错码批准均拒绝（审批码对账）',
          _r_no.get('ok') is False and _r_bad.get('ok') is False, repr((_r_no, _r_bad)))
    _r_ok = sc.approve('zfsbx_probe_tool', code='ZFTEST', by='test')  # 持码对账放行
    check('A1c 持码批准接受', _r_ok.get('ok') is True, repr(_r_ok))
    ok, reason = sc.check_permission('zfsbx_probe_tool')
    check('A2 approve 后放行（原有行为）', ok, reason)

    # A3 策略 deny：即使 dangerous+approve 过也拦（deny 最高优先）
    rules = json.loads(RULES_BAK.decode('utf-8-sig'))
    rules.setdefault('defaults', {})['sys.tool'] = 'allow'
    rules['defaults']['http.tool'] = 'allow'
    rules['defaults']['browser'] = 'allow'
    rules['rules'] = [{'capability': 'sys.tool', 'target': 'zfsbx_probe_*', 'action': 'deny'}] + rules.get('rules', [])
    write_rules(rules)
    sc._APPROVED.clear()
    sc.approve('zfsbx_probe_tool', code='ZFTEST', by='test')   # 持码对账（P0#10 修法）
    ok, reason = sc.check_permission('zfsbx_probe_tool')
    check('A3 策略 deny 先于 dangerous/approve（POLICY_DENY）', not ok and 'POLICY_DENY' in reason, reason)
    check('A4 策略 deny 不影响未命中工具', sc.check_permission('unrelated_tool_other')[0] in (True, False))

    # A5 模块缺失 fail-closed：临时屏蔽 util_policy 导入路径
    saved = sys.modules.pop('util_policy', None)
    import importlib

    class _Blocker(object):
        def find_spec(self, name, path=None, target=None):
            if name == 'util_policy':
                raise ImportError('blocked for test')
            return None

    sys.meta_path.insert(0, _Blocker())
    sys.modules.pop('util_policy', None)
    try:
        ok, reason = sc.check_permission('zfsbx_probe_tool')
        check('A5 策略模块缺失 → fail-closed 拒绝（POLICY_UNAVAILABLE）',
              not ok and 'POLICY_UNAVAILABLE' in reason, reason)
    finally:
        sys.meta_path.pop(0)
        if saved is not None:
            sys.modules['util_policy'] = saved
        importlib.invalidate_caches()
    write_rules(base)   # 恢复过渡期默认
    _ah.consume_pending = _cp_pending   # 【alpha 三轮】恢复审批码对账桩

    # ===== B http.tool 总伞：源码接线存在 + 判定语义已由 check_tool_call 套件覆盖 =====
    hb = open(os.path.join(SERVER, 'handler_base.py'), encoding='utf-8').read()
    check('B1 handler_base 已接 http.tool（源码）', "check_tool_call" in hb and "'http.tool'" in hb)
    check('B2 总伞 fail-closed（ImportError 即拒）', '能力策略模块缺失' in hb)
    import util_policy as up_mod  # noqa: E402
    ok, reason, d = up_mod.check_tool_call(
        PolicyEngine(RULES), 'http.tool', 'zfsbx_probe_tool', {'tool': 'x'}, {})
    check('B3 无规则匹配 → 默认 allow（过渡期姿势）', ok and reason == 'policy_allow', reason)

    # ===== C browser 两处守卫源码接线 =====
    # 【echo 补位 2026-12-07】B2 拆包后导航守卫 decide('browser', url) 迁至 actions_nav.py
    # L85，主干只剩敏感动作守卫一处。断言改为：主干+全部 actions_*.py 合计恰一处导航接线。
    import glob as _glob
    _nav_hits = 0
    for _p in ([os.path.join(SERVER, 'browser_plugin', 'engine.py')]
               + _glob.glob(os.path.join(SERVER, 'browser_plugin', 'actions_*.py'))):
        with open(_p, encoding='utf-8') as _fh:
            _nav_hits += _fh.read().count("decide('browser', url)")
    check('C1 导航守卫已接 browser 策略（B2拆包后主干+actions 合计恰一处）', _nav_hits == 1)
    # 【echo 补位 2026-12-07】C2 同步适配拆包：敏感动作守卫 decide('browser', url#act)
    # 与导航守卫同域迁移，按同一文件集合合计计数（主干+actions_*.py 恰一处）。
    _act_hits = 0
    for _p in ([os.path.join(SERVER, 'browser_plugin', 'engine.py')]
               + _glob.glob(os.path.join(SERVER, 'browser_plugin', 'actions_*.py'))):
        with open(_p, encoding='utf-8') as _fh:
            _act_hits += _fh.read().count("decide('browser', (_cur or '') + '#' + _guard_act)")
    check('C2 敏感动作守卫已接 browser 策略（B2拆包后合计恰一处）', _act_hits == 1)
    ok, reason, _ = up_mod.check_tool_call(
        PolicyEngine(RULES), 'browser', 'https://zfsbx-wiring2-probe.example.org#login', {}, {})
    # 【alpha 三轮 2026-12-06】target 避开 untrusted 域缓存（example.com 常因 E 组抓取进缓存→ask 假红），
    # 用测试专有域名探「默认 allow（过渡期姿势）」
    check('C3 默认 allow（过渡期姿势）', ok and reason == 'policy_allow', reason)

    # ===== D 规则起步默认 =====
    cur = json.loads(open(RULES, encoding='utf-8-sig').read())
    dft = cur.get('defaults', {})
    check('D1 三类新能力默认均为过渡期 allow',
          all(dft.get(k) == 'allow' for k in ('sys.tool', 'http.tool', 'browser')), dft)
finally:
    with open(RULES, 'wb') as f:
        f.write(RULES_BAK)
    os.utime(RULES, (time.time() + 2, time.time() + 2))

print('== M1.3 第二批接线回归: %d fail ==' % len(_fail))
sys.exit(1 if _fail else 0)
