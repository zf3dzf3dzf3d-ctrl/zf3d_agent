# -*- coding: utf-8 -*-
"""session_resilience 单元测试（B5 车道，bravo 2026-12-06）。
运行: python\\python.exe tests\\test_session_resilience.py
零 pytest 依赖，断言计数风格（对齐 tests/test_cron_expr.py）。"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server'))

import session_resilience as sr

PASS = []
FAIL = []


def _check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print('%s %s %s' % ('PASS' if cond else 'FAIL', name, detail))


def _main():
    # 1. 心跳：注册/刷新/隐式注册/终态注销
    sr._reset_for_test()
    sr.register('r1', meta='unit')
    ent = sr._WORKERS['r1']
    _check('register', 'r1' in sr._WORKERS and ent['last_kind'] == 'register')
    sr.heartbeat('r1', 'loop_turn', meta='turn 3')
    _check('heartbeat-refresh', sr._WORKERS['r1']['last_kind'] == 'loop_turn')
    sr.heartbeat('r2', 'tool_result')  # 未注册 run 隐式注册
    _check('implicit-register', 'r2' in sr._WORKERS)
    sr.heartbeat('r1', 'loop_done')
    sr.heartbeat('r2', 'error')
    _check('terminal-unregister', 'r1' not in sr._WORKERS and 'r2' not in sr._WORKERS)

    # 2. 卡死侦测：收缩阈值→扫描→留档→不重复报
    sr._reset_for_test()
    sr.STUCK_SECONDS = 0.05
    sr.register('r3')
    time.sleep(0.15)
    stuck = sr._scan_once()
    _check('stuck-detect', len(stuck) == 1 and stuck[0][0] == 'r3',
           'stuck=%s' % (stuck,))
    _check('stuck-unregistered', 'r3' not in sr._WORKERS)
    _check('stuck-no-dup', sr._scan_once() == [])
    trace_files = os.listdir(sr._TRACE_DIR) if os.path.isdir(sr._TRACE_DIR) else []
    _check('trace-dumped', any(f.startswith('resilience_r3_') for f in trace_files),
           'dir=%s' % trace_files)
    _check('ledger-written', os.path.exists(sr._LEDGER))

    # 3. 健康分流水：默认70 / 成功+2封顶 / 失败-10下限 / 连败计数
    sr._reset_for_test()
    _check('health-default', sr.browser_health('s1') == 70)
    sr.browser_success('s1')
    sr.browser_success('s1')
    _check('health-up', sr.browser_health('s1') == 74)
    for _ in range(9):
        sr.browser_fail('s1', 'boom')
    _check('health-floor', sr.browser_health('s1') == 0)
    _check('consec-fail', sr.browser_snapshot('s1')['consec_fail'] == 9)

    # 4. 自动重启判定：双条件+冷却
    _check('restart-criteria-met', sr.should_auto_restart('s1') is True)
    sr.mark_restarted('s1')
    _check('restart-cooldown-blocks', sr.should_auto_restart('s1') is False)
    _check('heal-counted', sr.browser_snapshot('s1')['heals'] == 1)
    sr._reset_for_test()
    for _ in range(3):
        sr.browser_success('s1')      # 76
    for _ in range(3):
        sr.browser_fail('s1', 'x')    # 46
    _check('restart-health-gate', sr.should_auto_restart('s1') is False)  # 46>=30 不触发

    # 5. 看门狗幂等启动
    sr._reset_for_test()
    t1 = sr.start_watchdog()
    t2 = sr.start_watchdog()
    _check('watchdog-idempotent', t1 is True and t2 is False and sr._WATCHDOG['running'])
    sr._reset_for_test()

    # 6. 会话名净化（防路径穿越）
    _check('safe-name-traversal', sr._safe_name('../../evil') == 'evil')
    _check('safe-name-empty', sr._safe_name('') == 'default')
    _check('safe-name-keep', sr._safe_name('cb460492-mxbt') == 'cb460492-mxbt')

    print()
    print('TOTAL %d  PASS %d  FAIL %d' % (len(PASS) + len(FAIL), len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == '__main__':
    sys.exit(_main())
