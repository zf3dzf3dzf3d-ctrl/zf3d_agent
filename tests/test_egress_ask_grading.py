# -*- coding: utf-8 -*-
"""出域闸 ask 分级修正（2026-12-04）的离线验收台。

不依赖运行中的服务：直接 import server/egress_gate，用受控规则文件替身
替换 util_policy.get_default_engine，验证 check() 的四种分级场景。
运行：python\\python.exe tmp\\test_egress_ask_grading.py   （退出码 0 = 全过）
"""
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))
sys.path.insert(0, ROOT)

import util_policy
import egress_gate

TMP = tempfile.gettempdir()  # 临时规则文件进系统临时目录，不污染 tests/


def make_engine(rules):
    """用临时规则文件构造 PolicyEngine（不走用户真实 private/policy/rules.json）。"""
    path = os.path.join(TMP, '_test_rules_tmp.json')
    with open(path, 'w', encoding='utf-8') as f:
        json.dump({'defaults': {}, 'rules': rules}, f, ensure_ascii=False)
    eng = util_policy.PolicyEngine(path, None)
    # 固定 standard 模式：decide() 会读真实 private/policy/mode.json，
    # 若用户当前处于 full 模式会把 ask 转放行，验收台就失去判别力了
    util_policy.get_mode = lambda: {'mode': util_policy.MODE_STANDARD,
                                    'configured': util_policy.MODE_STANDARD,
                                    'expires_at': None, 'degraded': None}
    return eng


def run_case(name, rules, expect_decision, env_hatch=False, channel='llm', actor='acceptance_test'):
    eng = make_engine(rules)
    orig = util_policy.get_default_engine
    util_policy.get_default_engine = lambda *a, **k: eng
    if env_hatch:
        os.environ['ZF_EGRESS_ASK_ALLOW'] = '1'
    else:
        os.environ.pop('ZF_EGRESS_ASK_ALLOW', None)
    try:
        r = egress_gate.check(channel, 'upstream', 'https://vendor.example.com/v1/chat/completions',
                              actor=actor)
    finally:
        util_policy.get_default_engine = orig
        os.environ.pop('ZF_EGRESS_ASK_ALLOW', None)
    got = r.get('decision')
    ok = (got == expect_decision)
    print('[%s] 规则=%s -> 期望 %s / 实得 %s | %s'
          % ('PASS' if ok else 'FAIL', name, expect_decision, got, (r.get('reason') or '')[:60]))
    return ok


def main():
    results = [
        # ① 全新安装：无规则 -> 默认 ask -> 过渡放行（本次修正的核心目标）
        run_case('全新安装默认ask', [], 'allow'),
        # ② 用户显式配 net ask 兜底 -> 无审批通道仍拒绝（显式决策不放宽）
        run_case('显式ask规则', [{'capability': 'net', 'target': '*', 'action': 'ask'}], 'block'),
        # ③ 显式 deny -> 拒绝（不变）
        run_case('显式deny规则', [{'capability': 'net', 'target': '*', 'action': 'deny'}], 'block'),
        # ④ 显式 allow -> 放行（不变）
        run_case('显式allow规则', [{'capability': 'net', 'target': '*', 'action': 'allow'}], 'allow'),
        # ⑤ 逃生口（收窄档）：ZF_EGRESS_ASK_ALLOW=1 只放 AI 工具面 default 层 ask，
        #    用户显式 ask 规则（layer≠default）不再被 env 覆盖 → block（2026-12-07 #2b 收口）
        run_case('逃生口不再覆盖用户显式ask', [{'capability': 'net', 'target': '*', 'action': 'ask'}],
                 'block', env_hatch=True),
        # ⑥ 收窄档逃生口正用：AI 工具面（net）default 层 ask + hatch → 放行
        run_case('收窄档：net默认ask+hatch放行', [], 'allow', env_hatch=True,
                 channel='net', actor='net'),
        # ⑦ 未登记渠道（browser）default 层 ask → 收人审 block（#2a 收口）
        run_case('browser未登记渠道收人审', [], 'block', channel='browser', actor='browser_test'),
        # ⑧ 全未知新渠道 → 缺省安全收人审 block，hatch 也救不了（不在登记表）
        run_case('未知新渠道hatch也拦', [], 'block', channel='brand_new_channel',
                 actor='mystery', env_hatch=True),
    ]
    n_pass = sum(1 for x in results if x)
    print('RESULT: %d/%d PASS' % (n_pass, len(results)))
    return 0 if n_pass == len(results) else 1


if __name__ == '__main__':
    sys.exit(main())
