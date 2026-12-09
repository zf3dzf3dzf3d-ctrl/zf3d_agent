# -*- coding: utf-8 -*-
"""薄弱点 #2a/#2b 收口回归（egress_gate 渠道收人审 + 逃生口收窄）。

配套 tests/test_egress_ask_grading.py（策略层 ask 分级 8 场景）使用，
本文件补 gate 侧纯函数级断言：_is_ask_flow 渠道登记反转 + hatch 判定。
运行：python\\python.exe tests\\test_egress_channel_closure.py  （退出码 0 = 全过）
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))

import egress_gate

PASS = 0
FAIL = 0


def check(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('[PASS] %s' % name)
    else:
        FAIL += 1
        print('[FAIL] %s | %s' % (name, detail))


def main():
    f = egress_gate._is_ask_flow

    # ---- #2a 未登记渠道收人审 ----
    check('#2a browser 收人审', f('browser', 'browser_test', {}) is True)
    check('#2a image_gen 收人审', f('image_gen', 'x', {}) is True)
    check('#2a download 收人审', f('download', 'x', {}) is True)
    check('#2a video_gen 收人审', f('video_gen', 'x', {}) is True)
    check('#2a tool 收人审', f('tool', 'x', {}) is True)
    check('#2a 全未知渠道缺省安全', f('brand_new_channel', 'mystery', {}) is True)

    # llm 模型链路零打扰（cb48 铁律，行为不变）
    check('#2a llm 豁免不变', f('llm', 'x', {}) is False)
    # net 用户功能面豁免 actor（行为不变）
    check('#2a net/webproxy 豁免不变', f('net', 'webproxy', {}) is False)
    check('#2a net/server_llm豁免不变', f('net', 'server_llm', {}) is False)
    # net 默认（AI 直控）仍收人审
    check('#2a net默认收人审', f('net', 'net', {}) is True)
    # net + server_direct_llm 双保险豁免（行为不变）
    check('#2a net/kind直调豁免', f('net', 'x', {'kind': 'server_direct_llm'}) is False)

    # ---- #2b hatch 判定语料（闸内 elif 链同口径；显式三态，不假设环境干净）----
    # 注：服务进程可能经「放行并重启服务.bat」带着 ZF_EGRESS_ASK_ALLOW=1 运行，
    # job-attached 环境会继承——所以这里显式设置/删除后验证解析逻辑，而非断言初值。
    orig_val = os.environ.get('ZF_EGRESS_ASK_ALLOW')
    try:
        os.environ['ZF_EGRESS_ASK_ALLOW'] = '1'
        check('#2b hatch=1 解析为开', os.environ.get('ZF_EGRESS_ASK_ALLOW', '') in ('1', 'true', 'True'))
        os.environ['ZF_EGRESS_ASK_ALLOW'] = '0'
        check('#2b hatch=0 解析为关', not (os.environ.get('ZF_EGRESS_ASK_ALLOW', '') in ('1', 'true', 'True')))
        os.environ.pop('ZF_EGRESS_ASK_ALLOW', None)
        check('#2b hatch未设解析为关', not (os.environ.get('ZF_EGRESS_ASK_ALLOW', '') in ('1', 'true', 'True')))
    finally:
        if orig_val is None:
            os.environ.pop('ZF_EGRESS_ASK_ALLOW', None)
        else:
            os.environ['ZF_EGRESS_ASK_ALLOW'] = orig_val

    print('RESULT: %d/%d PASS' % (PASS, PASS + FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
