# -*- coding: utf-8 -*-
"""security_guard_v2.py - 渗透测试整改守卫（2026-12-01，alpha 报告 V1/V2/V4/V5/V8）。

背景：security_baseline.py 为只读保护文件无法追加；本脚本作为独立守卫，
与 security_baseline.py 同构（断言式，退出码 0=全绿 1=有红线），防整改静默回退。
待 security_baseline.py 解除只读保护后，可将下方断言合并入 CHECKS 体系并删除本文件。

用法: python security_guard_v2.py
"""
import os
import sys

SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SERVER_DIR)


def read(*parts):
    with open(os.path.join(ROOT, *parts), 'r', encoding='utf-8', errors='ignore') as f:
        return f.read()


CHECKS = []


def check(name):
    def deco(fn):
        CHECKS.append((name, fn))
        return fn
    return deco


@check('[V1] /api/fs/file 与 /api/fs/text 已接入 is_blocked_system_path 系统目录黑名单')
def _check_v1():
    src_fsfile = read('server', 'routes', 'mixin_project_fs.py')
    src_fstext = read('server', 'routes', 'project_fs_text.py')
    assert 'is_blocked_system_path' in src_fsfile, 'fs/file 未接系统目录黑名单（V1 回归）'
    assert 'is_blocked_system_path' in src_fstext, 'fs/text 未接系统目录黑名单（V1 纵深回归）'


@check('[V2] 回环放行前校验 Host 头为回环名（DNS rebinding 防御，bravo 落地）')
def _check_v2():
    src = read('server', 'security.py')
    assert "headers.get('Host')" in src and 'DNS rebinding' in src, \
        'security.py 回环放行缺 Host 回环名校验（V2 回归）'


@check('[V4] remote WS(8633) 握手校验 Origin 回环（CSWSH 防御，bravo 落地）')
def _check_v4():
    src = read('server', 'remote', 'ws_server.py')
    assert "headers.get('origin')" in src, 'remote WS 握手缺 Origin 校验（V4 回归）'


@check('[V5] vault list 远程只回计数不回键名；get 未命中随机延时防爆破')
def _check_v5():
    src = read('server', 'routes', 'mixin_vault.py')
    assert "'count': len(items)" in src, 'vault list 远程仍回键名清单（V5 回归）'
    assert '_t.sleep' in src, 'vault get 未命中缺随机延时（V5 回归）'


@check('[V8] 错误响应不再按 QUIET_CONSOLE 外发 traceback 栈帧')
def _check_v8():
    src = read('server', 'handler_base.py')
    assert "'traceback': None if QUIET_CONSOLE" not in src, \
        'handler_base._send_error 仍按 QUIET_CONSOLE 外发 traceback（V8 回归）'
    assert "'traceback': None" in src, 'handler_base traceback 字段形态异常'


def main():
    failed = 0
    for name, fn in CHECKS:
        try:
            fn()
            print('[PASS] %s' % name)
        except AssertionError as e:
            failed += 1
            print('[FAIL] %s\n       -> %s' % (name, e))
        except Exception as e:
            failed += 1
            print('[ERR ] %s\n       -> %r' % (name, e))
    total = len(CHECKS)
    print('\n渗透整改守卫: %d/%d 通过' % (total - failed, total))
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
