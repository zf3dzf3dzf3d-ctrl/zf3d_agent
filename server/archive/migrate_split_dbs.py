# -*- coding: utf-8 -*-
"""数据库分离化迁移脚本（2026-11-12，一次性）

把旧大库 private/db/zf3d_canvas.db 的 22 张表按域搬到 5 个分库：
  chat(zf3d_chat.db) / apps(zf3d_apps.db) / roles(zf3d_roles.db) /
  projects(zf3d_projects.db) / system(zf3d_system.db)

步骤：
  1. 旧大库整体备份留底到 private/backups/
  2. 按表逐个搬：分库建表(含索引) -> INSERT SELECT -> 校验行数 -> 旧库 RENAME 旧表为 _migrated_<表>
  3. 旧大库中为非 chat 域表建 VIEW 代理（指向 ATTACH 分库），保证任何遗漏的直连旧库代码仍可用
  4. 幂等：已迁移（存在 _migrated_ 前缀）的表跳过

用法：python migrate_split_dbs.py
"""
import os, sys, time, shutil, sqlite3

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
OLD = os.path.join(BASE, 'private', 'db', 'zf3d_canvas.db')
BACKUP_DIR = os.path.join(BASE, 'private', 'backups')

DBS = {
    'chat':     os.path.join(BASE, 'private', 'db', 'zf3d_chat.db'),
    'apps':     os.path.join(BASE, 'private', 'db', 'zf3d_apps.db'),
    'roles':    os.path.join(BASE, 'private', 'db', 'zf3d_roles.db'),
    'projects': os.path.join(BASE, 'private', 'db', 'zf3d_projects.db'),
    'system':   os.path.join(BASE, 'private', 'db', 'zf3d_system.db'),
}
DOMAIN = {
    'sessions': 'chat', 'chat_history': 'chat', 'chat_history_archive': 'chat', 'agent_turns': 'chat',
    'app_data': 'apps', 'kv_store': 'apps', 'settings': 'apps', 'app_logs': 'apps',
    'jobs': 'apps', 'task_stats': 'apps', 'trash_items': 'apps',
    'canvas_nodes': 'roles', 'canvas_view': 'roles',
    'projects': 'projects',
    'token_usage': 'system', 'capability': 'system', 'capability_link': 'system',
    'emergence_event': 'system', 'health_state': 'system', 'health_events': 'system', 'health_daily': 'system',
}

def tables_of(conn):
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]

def copy_schema(src, dst_conn, table):
    """在 dst_conn 中按 src 的 DDL 重建表 + 索引。"""
    ddl = src.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    if not ddl or not ddl[0]:
        return False
    dst_conn.execute(ddl[0].replace(f'CREATE TABLE {table}', f'CREATE TABLE IF NOT EXISTS {table}')
                     .replace(f'CREATE TABLE "{table}"', f'CREATE TABLE IF NOT EXISTS "{table}"'))
    for idx in src.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (table,)):
        try:
            dst_conn.execute(idx[0])
        except Exception:
            pass
    return True

def main():
    if not os.path.exists(OLD):
        print('[migrate] 旧大库不存在，无需迁移')
        return
    old = sqlite3.connect(OLD, timeout=15)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    stamp = time.strftime('%Y%m%d_%H%M%S')
    bak = os.path.join(BACKUP_DIR, f'split_migration_{stamp}_zf3d_canvas.db')
    try:
        old.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    except Exception:
        pass
    shutil.copy2(OLD, bak)
    old.close()
    print(f'[migrate] 旧大库已备份 -> {bak}')
    old = sqlite3.connect(OLD, timeout=15)
    dst_conns = {}
    moved = 0
    try:
        # ATTACH 全部分库到旧库连接，直接跨库 INSERT SELECT
        for dom, p in DBS.items():
            old.execute(f'ATTACH DATABASE ? AS {dom}', (p,))
            old.execute(f'PRAGMA {dom}.journal_mode=WAL')
        # 分库各自建表
        for t in tables_of(old):
            if t.startswith('_migrated_'):
                print(f'[migrate] {t} 已迁移过，跳过')
                continue
            dom = DOMAIN.get(t)
            if dom is None:
                print(f'[migrate] 表 {t} 无归属映射，保留在旧库')
                continue
            ddl = old.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()
            if not ddl or not ddl[0]:
                continue
            dconn = dst_conns.get(dom)
            if dconn is None:
                dconn = dst_conns[dom] = sqlite3.connect(DBS[dom], timeout=15)
                dconn.execute('PRAGMA journal_mode=WAL')
            sql = ddl[0].replace('CREATE TABLE', 'CREATE TABLE IF NOT EXISTS', 1)
            dconn.execute(sql)
            for idx in old.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (t,)):
                try:
                    dconn.execute(idx[0])
                except Exception:
                    pass
            cols = [r[1] for r in old.execute(f'PRAGMA table_info("{t}")')]
            collist = ','.join(f'"{c}"' for c in cols)
            n_src = old.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            rows = old.execute(f'SELECT {collist} FROM "{t}"').fetchall()
            dconn.executemany(f'INSERT OR IGNORE INTO "{t}" ({collist}) VALUES ({",".join("?"*len(cols))})', rows)
            n_dst = dconn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            if n_dst >= n_src:
                old.execute(f'ALTER TABLE "{t}" RENAME TO "_migrated_{t}"')
                old.commit()
                moved += 1
                print(f'[migrate] {t}: {n_src} 行 -> {dom} 库 ({DBS[dom]})，旧表已改名 _migrated_{t}')
            else:
                print(f'[migrate] !! {t}: 源 {n_src} 行 / 目标 {n_dst} 行，不匹配，保留旧表待查')
        # 为旧库中仍直连旧库代码建 VIEW 代理（非 chat 域已迁走的表）
        for t, dom in DOMAIN.items():
            if dom == 'chat':
                continue
            exists = old.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()
            if exists:
                continue  # 未迁走（如无映射保留），不动
            try:
                old.execute(f'CREATE VIEW IF NOT EXISTS "{t}" AS SELECT * FROM {dom}."{t}"')
                print(f'[migrate] 旧库建代理视图 {t} -> {dom} 库')
            except Exception as e:
                print(f'[migrate] 建视图 {t} 失败(忽略): {e}')
        old.commit()
        print(f'[migrate] 完成，共迁移 {moved} 张表')
    finally:
        for c in dst_conns.values():
            try: c.close()
            except Exception: pass
        old.close()

if __name__ == '__main__':
    main()
