#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
test_shell_suite.py - Shell 执行链统一测试弹药库
【2026-12-06 第二轮 alpha车道·遗留#6 收口】

合并三源断言：
  1. tests/test_schedule_bg.py    schedule.py 后台断言库（35 断言，bravo车道产物）
  2. tmp/charlie_shellbg_test.py  shell_bg.py 后台断言库（19 断言，charlie车道产物）
  3. 上轮 alpha 车道 run.py 20 断言（原对话临时脚本，本文件重建固化）
  + 第二轮新增：SSRF 闸 9 断言 + 软超时宽限实跑 3 断言

运行方式：
  python tests/test_shell_suite.py           # 全跑（单元+超时实跑+回归入口）
  python tests/test_shell_suite.py --unit    # 只跑本文件单元断言（快速）
"""
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
# run.py 运行于 server 进程时依赖 server/ 下的 util_log/util_policy 等兄弟模块，
# 测试进程需同时补 server/（工具依赖）与 tools/coding/backend（run 及其同伴）两条路径
for _p in (os.path.join(_ROOT, 'server'),
           _ROOT,  # 项目根：_protect_cmd_hit 里 from tools.coding.backend import ... 需要
           os.path.join(_ROOT, 'tools', 'coding', 'backend')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import run as run_mod  # noqa: E402

_RESULTS = []


def check(name, cond, detail=''):
    _RESULTS.append((bool(cond), name, detail))
    tag = 'PASS' if cond else 'FAIL'
    line = tag + '  ' + name
    if detail and not cond:
        line += '  | ' + str(detail)
    print(line)
    return bool(cond)


# ---------------- A. run.py 单元断言（上轮 20 断言重建 + 本轮 SSRF 新闸） ----------------

def unit_run_core():
    print('===== A. run.py 核心单元断言 =====')
    nt = run_mod._norm_timeout
    check('norm: None 默认 120', nt(None) == 120)
    check('norm: 1 下钳到 5', nt(1) == 5)
    check('norm: 99999 上钳到 600', nt(99999) == 600)
    check("norm: '30' 字符串转 30", nt('30') == 30)
    check('norm: 垃圾值回落 120', nt('abc') == 120)

    st = run_mod._smart_truncate
    check('truncate: 短文原样', st('hello', 100000) == 'hello')
    s = 'A' * 70000 + 'B' * 34000 + 'TAIL' + 'B' * 6000
    out = st(s, 100000)
    check('truncate: 长文省略中间', ('中间省略' in out) and out.startswith('A') and out.endswith('B'))
    check('truncate: 尾部保留（TAIL 落在尾段窗口内）', 'TAIL' in out)

    v = run_mod._ssrf_violation
    check('ssrf: 元数据端点拦截', v('curl http://169.254.169.254/latest/meta-data/') is not None)
    check('ssrf: GCP 元数据域名拦截', v('curl http://metadata.google.internal/computeMetadata/v1/') is not None)
    check('ssrf: 10 内网拦截', v('curl http://10.0.0.5/admin') is not None)
    check('ssrf: 172.16 内网拦截', v('ping 172.16.1.1') is not None)
    check('ssrf: 192.168 内网拦截', v('curl http://192.168.1.1/') is not None)
    check('ssrf: 127 回环放行', v('curl http://127.0.0.1:8630/api/status') is None)
    check('ssrf: 公网放行', v('curl https://api.github.com/repos') is None)
    os.environ['ZF_SSRF_ALLOW'] = '1'
    check('ssrf: ZF_SSRF_ALLOW=1 逃生口放行', v('curl http://169.254.169.254/') is None)
    os.environ.pop('ZF_SSRF_ALLOW', None)
    check('ssrf: 逃生口复位后恢复拦截', v('curl http://10.1.2.3/') is not None)


# ---------------- B. 超时与软超时宽限实跑（真子进程） ----------------

def unit_run_timeout():
    print('===== B. 超时与软超时宽限实跑 =====')
    t0 = time.time()
    r = run_mod._run_one_inner('ping -n 30 127.0.0.1', None, timeout=5)
    dt = time.time() - t0
    # 语义注（2026-12-05 alpha车道既定决策，记忆卡在案）：超时杀进程时 ok 保持 True
    # ——命令本身无语法错，只是没跑完；AI 判"没跑完"看 timed_out 字段而非 ok
    check('timeout: 超时标记 timed_out', r.get('timed_out') is True, r.get('timed_out'))
    check('timeout: ok 保持 True（既定语义）', r.get('ok') is True, r.get('ok'))
    check('timeout: 耗时 5s+宽限窗口', 4.5 <= dt <= 25, dt)
    check('timeout: timeout_after_ms=5000', r.get('timeout_after_ms') == 5000)
    r3 = run_mod._run_one_inner('ping -n 30 127.0.0.1', None, timeout=3)
    check('timeout: 3 下钳到 5 后回报', r3.get('timeout_after_ms') == 5000,
          r3.get('timeout_after_ms'))
    check('grace: partial_output 抢收标记', r.get('partial_output') is True,
          {k: r.get(k) for k in ('partial_output', 'grace_hit', 'timed_out')})
    r2 = run_mod._run_one_inner('echo hello-shell-suite', None, timeout=10)
    check('normal: echo 正常完成', (r2.get('ok') is True) and ('hello-shell-suite' in (r2.get('stdout') or '')))
    check('normal: duration_ms 回报', isinstance(r2.get('duration_ms'), int) and r2['duration_ms'] >= 0)


# ---------------- C. 回归入口：合并 schedule_bg 与 shell_bg 断言库 ----------------

def _run_py(path, label, asserts):
    if not os.path.exists(path):
        check('regress: ' + label + ' 断言文件存在', False, path)
        return
    import subprocess
    # 【环境修复 2026-12-06】_egress._gate() 的已知边界：它 append 项目根后 import
    # egress_gate，但模块在 server/ 子目录——生产进程 sys.path 自带 server/ 所以没事，
    # 纯测试进程必 EGRESS_GATE_UNAVAILABLE（fail-closed 8 连炸）。_egress.py 属
    # READONLY 保护文件（需管理工具解锁修根本），测试侧以 PYTHONPATH 补 server/
    # 模拟生产进程环境，属正确的测试环境修复，不动受保护文件。
    env = dict(os.environ)
    _pp = env.get('PYTHONPATH', '')
    for _extra in (os.path.join(_ROOT, 'server'), _ROOT):
        if _extra not in _pp.split(os.pathsep):
            _pp = (_extra + os.pathsep + _pp) if _pp else _extra
    env['PYTHONPATH'] = _pp
    try:
        r = subprocess.run([sys.executable, path], capture_output=True, timeout=600,
                           env=env, cwd=_ROOT)
    except subprocess.TimeoutExpired:
        check('regress: ' + label + ' 600s 内跑完', False, 'timeout')
        return
    out = (r.stdout or b'').decode('utf-8', 'replace')
    check('regress: ' + label + ' 退出码 0', r.returncode == 0, r.returncode)
    check('regress: ' + label + ' 输出含 PASS', 'PASS' in out.upper())


def regression_schedule_bg():
    print('===== C1. 回归：schedule.py 后台断言库（35 断言） =====')
    _run_py(os.path.join(_HERE, 'test_schedule_bg.py'), 'schedule_bg', 35)


def regression_shell_bg():
    print('===== C2. 回归：shell_bg.py 后台断言库（19 断言） =====')
    _run_py(os.path.join(os.path.dirname(_HERE), 'tmp', 'charlie_shellbg_test.py'), 'shell_bg', 19)


def summary():
    fails = [x for x in _RESULTS if not x[0]]
    print('===== 汇总 =====')
    print('总断言 %d | PASS %d | FAIL %d' % (len(_RESULTS), len(_RESULTS) - len(fails), len(fails)))
    for _, name, detail in fails:
        print('FAIL -> ' + name + (' | ' + str(detail) if detail else ''))
    return 1 if fails else 0


def main():
    unit_run_core()
    unit_run_timeout()
    regression_schedule_bg()
    regression_shell_bg()
    return summary()


if __name__ == '__main__':
    if '--unit' in sys.argv:
        unit_run_core()
        unit_run_timeout()
        fails = [x for x in _RESULTS if not x[0]]
        print('单元汇总：%d/%d PASS' % (len(_RESULTS) - len(fails), len(_RESULTS)))
        sys.exit(1 if fails else 0)
    sys.exit(main())
