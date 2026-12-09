# -*- coding: utf-8 -*-
"""schedule.quality-patrol：质量门禁定时巡检（fix4 F-12c，2026-12-05）。

背景：仓库 CI（.github/workflows/ci.yml）永远无法触发——唯一远端是 Gitee、
无 GitHub 远端，且全局 pre-push 钩子明令禁推 GitHub。门禁脚本本身完整可跑，
缺的只是"定时有人去跑"。本插件用系统自身的调度能力自举：每 6 小时跑一次
`py scripts/run_checks.py --quick`，结果落 docs/质量巡检/（保留近 30 份），
让门禁从"靠人记得跑"变成"自动有人跑"。

设计纪律：
- 只读仓库、只写 docs/质量巡检/，不碰 private/；
- 巡检失败（退出码非 0）照常落报告——红色报告正是它存在的意义，绝不静默；
- 子进程 900s 上限（全量 --quick 实测 ~130s，留 7 倍余量）；
- setup 幂等（防内核重载双线程），teardown 可停表。
"""
import os
import subprocess
import sys
import time

INTERVAL_SEC = 6 * 3600          # 每 6 小时
FIRST_DELAY_SEC = 60             # 启用后 1 分钟做首次巡检（自验证）
KEEP_REPORTS = 30
SUBPROCESS_TIMEOUT = 900

_ACTIVE = False
_root = os.path.normpath(os.path.join(os.path.dirname(__file__), '..', '..'))
_out_dir = os.path.join(_root, 'docs', '质量巡检')


def _run_once():
    """跑一轮 run_checks --quick 并落报告。返回报告路径。"""
    ts = time.strftime('%Y%m%d-%H%M%S')
    try:
        r = subprocess.run([sys.executable, 'scripts/run_checks.py', '--quick'],
                           cwd=_root, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=SUBPROCESS_TIMEOUT,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        rc, out = r.returncode, (r.stdout or '') + (r.stderr or '')
    except subprocess.TimeoutExpired as e:
        rc, out = -99, 'TIMEOUT %ss\n%r' % (SUBPROCESS_TIMEOUT, e)
    except Exception as e:
        rc, out = -98, 'SPAWN-FAIL %r' % (e,)

    tail = '\n'.join(out.strip().splitlines()[-25:]) or '(无输出)'
    verdict = '全绿' if rc == 0 else ('超时' if rc == -99 else '拦截(rc=%s)' % rc)
    body = (
        '# 质量巡检报告 %s\n\n- 判定：**%s**\n- 方式：`py scripts/run_checks.py --quick`（schedule.quality-patrol 插件，F-12c）\n'
        '- 耗时口径见输出末行\n\n```\n%s\n```\n' % (ts, verdict, tail))
    os.makedirs(_out_dir, exist_ok=True)
    path = os.path.join(_out_dir, '巡检-%s.md' % ts)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(body)

    # 保留近 KEEP_REPORTS 份
    try:
        olds = sorted(f for f in os.listdir(_out_dir) if f.startswith('巡检-') and f.endswith('.md'))
        for old in olds[:-KEEP_REPORTS]:
            os.remove(os.path.join(_out_dir, old))
    except OSError:
        pass
    return path, rc


def setup(ctx):
    global _ACTIVE
    if _ACTIVE:
        ctx.log.info('quality-patrol setup: already active, skip re-entry')
        return

    def _job():
        try:
            path, rc = _run_once()
            ctx.log.info('quality-patrol: 巡检完成 rc=%s 报告=%s' % (rc, os.path.relpath(path, _root)))
        except Exception as e:  # 巡检器自身异常绝不外抛（调度线程不能被拖死）
            ctx.log.info('quality-patrol: 巡检异常 %r' % (e,))

    # 首次巡检用一次性 Timer（schedule_every 是循环语义，60s 间隔会变成每分钟一跑）
    import threading as _th
    _t = _th.Timer(FIRST_DELAY_SEC, _job)
    _t.daemon = True
    _t.start()
    # 循环巡检交内核调度器
    ctx.schedule_every(INTERVAL_SEC, _job)
    _ACTIVE = True
    ctx.log.info('quality-patrol: 已注册（首检 %ss 后，此后每 %ss 一次）'
                 % (FIRST_DELAY_SEC, INTERVAL_SEC))


def teardown(ctx):
    global _ACTIVE
    _ACTIVE = False
    # kernel unregister_schedule 由框架 teardown 统一回收（本插件未持线程句柄）
    ctx.log.info('quality-patrol teardown: 调度项随内核回收')
