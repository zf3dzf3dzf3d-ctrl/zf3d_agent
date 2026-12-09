# -*- coding: utf-8 -*-
"""test_shell_isolate - 进程级隔离行为级测试（bravo车道 2026-12-06）

验证 run.py 的 Shell 隔离接线（复用 server/engines/common/sandbox.py Job Object 基建）：
- 模块导入与 fs_guard 挂钩在场
- isolation 返回字段（job-attached+env-sanitized / off）
- env 净化：KEY/SECRET/TOKEN/PASSWORD 类变量不泄入子进程
- ZF_SANDBOX=off 一键回退（直通原行为）
- 超时 Job 整树收割（不卡死）
- 审计留痕（private/audit_sandbox.jsonl）

运行：python\\python.exe tests\\test_shell_isolate.py
"""
import os, sys, time

sys.stdout.reconfigure(encoding='utf-8', errors='replace')
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'server'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'coding', 'backend'))
os.chdir(ROOT)

PASS, FAIL = 0, 0
def ok(name, cond, extra=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('PASS', name, extra)
    else:
        FAIL += 1
        print('FAIL', name, extra)

import tools.coding.backend.run as R
ok('T0-import', R is not None and getattr(R, '_zf_sandbox', None) is not None,
   'sandbox=%s fsg=%s' % (getattr(R, '_zf_sandbox', None) is not None, getattr(R, '_fsg', None) is not None))
ok('T0b-fsg-check', getattr(R, '_fsg', None) is not None and hasattr(R._fsg, 'check'))

# 结构锚点：fs_guard 挂钩位于内层 _run_one_inner 最终形态处
src = open(os.path.join(ROOT, 'tools', 'coding', 'backend', 'run.py'), encoding='utf-8').read()
ok('T0c-hook-present', '_fsg.check' in src and '_fsg is not None' in src)
ok('T0d-isolate-anchors', all(k in src for k in (
    'AssignProcessToJobObject', 'TerminateJobObject',
    'job-attached', '+env-sanitized',
    'sanitize_env', 'ZF_SANDBOX')), 'anchors in run.py')

# T1 常规执行 + isolation 字段
os.environ['ZF_SANDBOX'] = 'job'
r = R._run_one_inner('echo isolate-smoke-12345', None, timeout=20)
ok('T1-echo-ok', r.get('ok') and 'isolate-smoke-12345' in (r.get('stdout') or ''), 'iso=%s' % r.get('isolation'))
ok('T1-iso-attached', r.get('isolation') == 'job-attached+env-sanitized', 'isolation=%r' % r.get('isolation'))

# T2 env 净化：敏感变量不得泄入子进程（cmd 展开为空/原样=变量不在环境里）
os.environ['AUTH_TOKEN'] = 'LEAKED_X'
os.environ['MY_SECRET'] = 'LEAKED_Y'
r2 = R._run_one_inner('echo A=%AUTH_TOKEN% B=%MY_SECRET%', None, timeout=20)
out2 = r2.get('stdout') or ''
ok('T2-no-leak', 'LEAKED_X' not in out2 and 'LEAKED_Y' not in out2,
   'out=%r iso=%s' % (out2[:60], r2.get('isolation')))
ok('T2-sanitized-flag', '+env-sanitized' in (r2.get('isolation') or ''), 'iso=%s' % r2.get('isolation'))
os.environ.pop('AUTH_TOKEN', None)
os.environ.pop('MY_SECRET', None)

# T3 ZF_SANDBOX=off 一键回退
os.environ['ZF_SANDBOX'] = 'off'
r3 = R._run_one_inner('echo off-fallback-777', None, timeout=20)
ok('T3-off-fallback', r3.get('ok') and 'off-fallback-777' in (r3.get('stdout') or '')
   and r3.get('isolation') == 'off', 'iso=%r' % r3.get('isolation'))
os.environ.pop('ZF_SANDBOX', None)

# T4 超时 Job 整树收割：不卡死、timed_out 标记
t0 = time.time()
r4 = R._run_one_inner('ping -n 30 127.0.0.1', None, timeout=2)
dur = time.time() - t0
ok('T4-timeout-kill', r4.get('timed_out') is True and dur < 15,
   'dur=%.1fs iso=%s' % (dur, r4.get('isolation')))

# T5 审计留痕
audit = os.path.join(ROOT, 'private', 'audit_sandbox.jsonl')
hit = False
if os.path.exists(audit):
    try:
        tail = open(audit, 'rb').read()[-4000:].decode('utf-8', 'replace')
        hit = 'run.py' in tail
    except Exception:
        pass
ok('T5-audit', hit, 'audit=%s exists=%s' % (hit, os.path.exists(audit)))

print('SUMMARY PASS=%d FAIL=%d' % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
