# -*- coding: utf-8 -*-
"""store.db-maintenance：数据库维护线程插件（T5b 摘壳，策划案v4）。

【20261201 T5b】db.py 的 6 小时维护线程（WAL checkpoint + cleanup_agent_turns
+ 增量回收 + 偶发 VACUUM）启动权移交本插件：
- setup: 调 db._start_maintenance_thread()（自带幂等锁，重复 setup 安全）；
- teardown: 调 db.stop_maintenance(timeout=5)——Event 置位打断 6h 等待 →
  join 真停；超时 daemon 留待进程退出（log.warning），幂等锁复位可再 enable。
实现体仍在 server/db.py（公共内核基础件，db_maintenance 函数供 _init_db_inner
启动期调用），本插件只持有【线程启停权】——与 schedule.employee T5a 同构。
db.init_db 旧轨自启有双轨守卫（db.py，kernel.resolve('db_maintenance_thread')），
插件启用时旧轨跳过，全程唯一维护线程真源。
"""

# setup/teardown 防重入标记（内核串行调用，布尔足够；仿 schedule.employee 先例）
_active = False


def setup(ctx):
    global _active
    if _active:
        ctx.log.info("db-maintenance setup: already active, skip re-entry")
        return
    import db as db_mod
    db_mod._start_maintenance_thread()
    _active = True
    ctx.log.info("db maintenance thread started via plugin (T5b, idempotent)")


def teardown(ctx):
    # 【T5b】真停：Event 置位打断 6h 等待 → join(5s)；超时 daemon 留待进程退出；
    # 幂等锁已复位，disable→enable 往返可再 start。
    global _active
    if not _active:
        ctx.log.info("db-maintenance teardown: not active, skip")
        return
    import db as db_mod
    ok = db_mod.stop_maintenance(timeout=5)
    _active = False
    ctx.log.info("db-maintenance teardown: stop -> %s"
                 % ("stopped" if ok else "timeout, daemon exits on process end"))
