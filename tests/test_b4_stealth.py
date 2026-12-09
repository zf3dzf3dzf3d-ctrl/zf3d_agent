# -*- coding: utf-8 -*-
"""B4 反检测基建回归测试（离线、无网络依赖）。

覆盖：档位解析、launch 参数、proxy/区域联动、CDP 降级门（v6.3.2 strict-only 决议）、
站点反爬档案 roundtrip、auto_tune 升档契约、init script 区域指纹自洽（fail② 回归）。
运行：python tests/test_b4_stealth.py   （退出码 0=全过）
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                '..', 'server', 'browser_plugin'))
import stealth_profiles as sp  # noqa: E402


def t_level_parse():
    assert sp.effective_level({}) == 2
    assert sp.effective_level({'anti_automation': True}) == 2
    assert sp.effective_level({'anti_automation': False}) == 0
    assert sp.effective_level({'stealth_level': 'strict'}) == 3
    assert sp.effective_level({'stealth_level': 'off'}) == 0
    assert sp.effective_level({'stealth_level': 1}) == 1
    assert sp.level_name(3) == 'strict'


def t_launch_args():
    lk = sp.launch_kwargs({'anti_automation': True})
    assert lk['level'] == 2
    assert '--disable-blink-features=AutomationControlled' in lk['launch']['args']
    assert lk['launch']['ignore_default_args'] == ['--enable-automation']
    ctx = lk['context']
    assert ctx['locale'] == 'zh-CN' and ctx['timezone_id'] == 'Asia/Shanghai'
    lk0 = sp.launch_kwargs({'anti_automation': False})
    assert lk0['level'] == 0 and lk0['context'] == {}
    assert lk0['launch']['ignore_default_args'] is None


def t_proxy_region():
    p = sp.launch_kwargs({'proxy': {'server': 'http://gw.example.com-US:3128'}})
    assert p['launch']['proxy']['server'].endswith(':3128')
    us = sp.launch_kwargs({'proxy': 'http://gw.com-US:3128'})
    assert us['context']['locale'] == 'en-US'
    jp = sp.launch_kwargs({'proxy_country': 'JP'})
    assert jp['context']['timezone_id'] == 'Asia/Tokyo'


def t_cdp_gate_strict_only():
    # fail③ 回归：门=strict(3) 才拦，balanced(默认档 2) 不拦任何动作
    for act in ('cdp', 'har_record', 'net_capture', 'shadow_deep', 'route_mock'):
        assert sp.cdp_blocked(act, 2) is False, act
        assert sp.cdp_blocked(act, 3) is True, act
    assert sp.cdp_blocked('click', 3) is False
    assert sp.cdp_blocked('cdp', 0) is False
    # 单源性：降级动作集必须与 _CDP_CAPS 推导一致（不再允许双表漂移）
    for act, need in sp._CDP_CAPS.items():
        if need >= sp._CDP_DEGRADE_AT:
            assert act in sp._CDP_DEGRADE_ACTIONS, act
            assert sp.cdp_blocked(act, sp._CDP_DEGRADE_AT) is True, act
        else:
            assert act not in sp._CDP_DEGRADE_ACTIONS, act
            assert sp.cdp_blocked(act, 3) is False, act


def t_site_profile_roundtrip():
    with tempfile.TemporaryDirectory() as d:
        md = os.path.join(d, 'example.com.md')
        assert sp.upsert_site_stealth(md, 'high', {'cf': True}, profile='strict')
        text = open(md, encoding='utf-8').read()
        prof = sp.parse_anti_crawl(text)
        assert prof['strength'] == 'high' and prof['profile'] == 'strict'
        # 幂等：同参数重复写返回 False（同一分钟内 updated 不变）
        assert sp.upsert_site_stealth(md, 'high', {'cf': True}, profile='strict') is False
        got = sp.choose_profile_for_domain('example.com', d)
        assert got['level'] == 3 and got['caps'] and got['profile']['profile'] == 'strict'


def t_auto_tune():
    prof = {'profile': 'balanced', 'strength': 'mid', 'signals': {}}
    new, advice = sp.auto_tune(prof, 'challenge')
    assert new and new['profile'] == 'strict' and advice
    same = {'profile': 'strict', 'strength': 'high', 'signals': {}}
    new2, advice2 = sp.auto_tune(same, 'challenge')
    assert new2 is None and advice2  # 已 strict：给人话建议，不重复升档
    n3, _a3 = sp.auto_tune({}, 'forbidden403')
    assert n3 is None  # 403 不直接升档（先换 UA/补 cookie）


def t_init_script_region_fingerprint():
    # fail② 回归：languages 必须随代理出口区域变化，杜绝 locale/languages 矛盾指纹
    js_cn = sp.stealth_init_script(2, 'CN')
    js_us = sp.stealth_init_script(2, 'US')
    assert 'zh-CN' in js_cn and "'ja'" not in js_cn
    assert 'en-US' in js_us, 'US 区 languages 必须是 en-US 系'
    assert 'zh-CN' not in js_us, 'US 区不得出现 zh-CN 矛盾指纹'
    assert '"ja"' in sp.stealth_init_script(2, 'JP')  # json.dumps 产出双引号串
    # balanced 块内不再有硬编码 languages（只有 region 行注入）
    assert js_us.count("navigator, 'languages'") == 1
    # region 覆盖行自含 defineProperty 定义，独立可执行（不依赖前块 _def）
    # COMMON 与 BALANCED 块各含 1 个 _def 助手（共 2 处 Object.defineProperty）；
    # languages 由模板占位符回填，不存在第二个独立 IIFE（fail② 回归）
    assert js_us.count('defineProperty') == 2
    assert sp.stealth_init_script(0, 'US') == ''
    js1 = sp.stealth_init_script(1, 'US')
    assert 'webdriver' in js1 and "navigator, 'languages'" not in js1


def main():
    tests = [v for k, v in sorted(globals().items())
             if k.startswith('t_') and callable(v)]
    for t in tests:
        t()
        print('PASS %s' % t.__name__)
    print('ALL PASS (%d tests)' % len(tests))


if __name__ == '__main__':
    main()
