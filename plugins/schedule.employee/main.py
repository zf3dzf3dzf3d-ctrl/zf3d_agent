# -*- coding: utf-8 -*-
"""schedule.employee：员工定时器派发线程（T5a 摘壳完成，策划案v4）。

【20261201 T5a 摘壳】此前是过渡桥（import employee_scheduler 调旧模块 start()），
现转正：setup 幂等防重入 + teardown 真停线程（Event 置位 + join）。
线程实现体仍在 server/employee_scheduler.py（公共库，domain_legacy 消费 load_timers），
但其启动权已归插件——db.init_db 旧轨自启有双轨守卫（db.py，仿 mem_autosave 先例），
插件启用时旧轨跳过，全程唯一调度线程真源。
"""

# setup/teardown 防重入标记（内核串行调用，布尔足够；仿 schedule.mem-autosave FH#4 修复）
_active = False


def setup(ctx):
    global _active
    if _active:
        ctx.log.info("employee setup: already active, skip re-entry")
        return
    import employee_scheduler
    employee_scheduler.start()
    _active = True
    ctx.log.info("employee scheduler thread started via plugin (T5a, idempotent)")


def teardown(ctx):
    # 【T5a 摘壳】真停：置位 stop_event（扫描循环可中断）+ join(5s)；
    # 超时则 daemon 线程留待进程退出（log.warning），幂等锁已复位可再 start。
    global _active
    if not _active:
        ctx.log.info("employee teardown: not active, skip")
        return
    import employee_scheduler
    ok = employee_scheduler.stop(timeout=5)
    _active = False
    ctx.log.info("employee teardown: stop -> %s"
                 % ("stopped" if ok else "timeout, daemon exits on process end"))
