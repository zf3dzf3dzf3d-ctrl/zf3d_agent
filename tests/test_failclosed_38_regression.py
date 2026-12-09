# -*- coding: utf-8 -*-
"""薄弱点 #3/#8尾 收口回归（foxtrot/golf 协作 2026-12-07）。

#3  path_guard.check_write_target：归一化失败从「放行」改「拒绝」（fail-closed）
#8尾 kill_switch.is_on：查询异常从「返 False」改「按开处理」（fail-safe）

运行：python\\python.exe tests\\test_failclosed_38_regression.py  （退出码 0 = 全过）
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))

import path_guard
import kill_switch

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
    root = os.path.dirname(ROOT)  # 任意非空根即可，本测试不触真实白名单分支
    root = ROOT

    # ---- #3 归一化失败 fail-closed ----
    # 3.1 猴补 _safe_abs 模拟归一化异常（原实现此处放行=漏洞复现）
    orig = path_guard._safe_abs
    path_guard._safe_abs = lambda *a, **k: ''
    try:
        ok, reason = path_guard.check_write_target('whatever.txt', root)
        check('#3 归一化失败拒绝(fail-closed)', ok is False,
              '实得 ok=%r reason=%s' % (ok, reason))
    finally:
        path_guard._safe_abs = orig

    # 3.2 项目根归一化失败 → 拒绝
    path_guard._safe_abs = lambda p, base=None: ('' if (p == root or p == '') else orig(p, base))
    try:
        ok, reason = path_guard.check_write_target('normal.txt', root)
        check('#3 项目根归一化失败拒绝', ok is False,
              '实得 ok=%r' % (ok,))
    finally:
        path_guard._safe_abs = orig

    # 3.3 正常路径行为不变：项目根内放行 / server/private 禁写 / 根外拒绝
    ok1, _ = path_guard.check_write_target(os.path.join(ROOT, 'tmp', 'a.txt'), ROOT)
    check('#3 正常路径放行(行为不变)', ok1 is True)

    # ---- #8尾 kill_switch 异常按"开" ----
    orig_exists = os.path.exists
    try:
        os.path.exists = lambda p: (_ for _ in ()).throw(OSError('disk boom'))
        r = kill_switch.is_on()
        check('#8尾 查询异常按开(fail-safe)', r is True, '实得 %r' % (r,))
    finally:
        os.path.exists = orig_exists

    # 8.b 正常查询不受影响（文件不存在=关；monkeypatch 还原后走真实 fs）
    check('#8尾 正常查询=关', kill_switch.is_on() is False)

    # 8.c monkeypatch 恢复确认（防测试自身污染全局）
    check('#8尾 os.path.exists 已还原', os.path.exists is orig_exists)

    print('RESULT: %d/%d PASS' % (PASS, PASS + FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
