# -*- coding: utf-8 -*-
"""外科式修复 v3：不丢弃任何新数据，把分库中的错位表搬回归位。

与 v2（以备份整库重建，丢增量）不同：
- 目标库已有该表 -> 用 ATTACH 逐行 INSERT OR IGNORE 合并（增量保留，主键冲突跳过）
- 目标库没有该表 -> 整表搬移
- 搬完后从源库 DROP 该表
- chat 域表在 chat.db 中属位，不动

用法：python repair_split_dbs_v3.py
前提：服务器已停止（避免并发写）。运行前会自动全库快照备份到 private/backups/pre_repair3_*。
"""
import os, sys, sqlite3, shutil, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.dirname(HERE)
DB_DIR = os.path.join(BASE, 'private', 'db')
BK_DIR = os.path.join(BASE, 'private', 'backups')

DBS = {
    'chat':     'zf3d_chat.db',
    'apps':     'zf3d_apps.db',
    'roles':    'zf3d_roles.db',
    'projects': 'zf3d_projects.db',
    'system':   'zf3d_system.db',
}
# 表 -> 应属域（与 config.py TABLE_DB_MAP 一致）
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

def backup_all():
    ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    out = []
    for f in DBS.values():
        p = os.path.join(DB_DIR, f)
        if os.path.exists(p):
            dst = os.path.join(BK_DIR, f'pre_repair3_{ts}_{f}')
            shutil.copy2(p, dst)
            out.append(dst)
    # 旧大库也备份
    old = os.path.join(DB_DIR, 'zf3d_canvas.db')
    if os.path.exists(old):
        dst = os.path.join(BK_DIR, f'pre_repair3_{ts}_zf3d_canvas.db')
        shutil.copy2(old, dst)
        out.append(dst)
    return out

def move_table(src_conn, src_name, dst_conn):
    """把 src_name 表从 src_conn 搬到 dst_conn（有则合并、无则搬移），返回(行数, 模式)"""
    cols = [r[1] for r in src_conn.execute(f'PRAGMA table_info("{src_name}")')]
    collist = ','.join(f'"{x}"' for x in cols)
    has = dst_conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                           (src_name,)).fetchone()
    # 在 dst 侧建同构表（含索引），若 dst 已有表则跳过 DDL
    if not has:
        for ddl in src_conn.execute("SELECT sql FROM sqlite_master WHERE type IN ('table','index') "
                                    "AND tbl_name=? AND sql IS NOT NULL", (src_name,)):
            try:
                dst_conn.execute(ddl[0])
            except Exception as e:
                print(f'  [warn] {src_name} DDL: {e}')
    rows = src_conn.execute(f'SELECT {collist} FROM "{src_name}"').fetchall()
    mode = 'MERGE' if has else 'MOVE'
    n_new = 0
    if rows:
        ph = ','.join('?' * len(cols))
        cur = dst_conn.executemany(
            f'INSERT OR IGNORE INTO "{src_name}" ({collist}) VALUES ({ph})', rows)
        n_new = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
    src_conn.execute(f'DROP TABLE "{src_name}"')
    return len(rows), n_new, mode

def main():
    bk = backup_all()
    print(f'[repair3] 已备份 {len(bk)} 个库到 private/backups/')
    conns = {d: sqlite3.connect(os.path.join(DB_DIR, f), timeout=30) for d, f in DBS.items()}
    total_moved = 0
    try:
        # 源1：chat.db（污染最重）
        # 源2：旧大库 zf3d_canvas.db 残表（capability/settings/trash_items）
        # 源3：apps.db 里的 trash_items 若错位（apps 应有 trash_items，属 apps，无需搬）
        sources = ['chat', 'old']
        old_conn = sqlite3.connect(os.path.join(DB_DIR, 'zf3d_canvas.db'), timeout=30)
        all_conns = dict(conns)
        all_conns['old'] = old_conn
        for src_key in sources:
            sc = all_conns[src_key]
            for t in tables_of(sc):
                dom = DOMAIN.get(t)
                if not dom:
                    print(f'[repair3][skip] {src_key}:{t} 不在映射中，保留原位')
                    continue
                if src_key == dom:
                    continue  # 已属位
                if src_key == 'old' and dom != 'system':
                    # 旧大库残表只搬 system 域；apps 域已在分库中为准
                    print(f'[repair3][skip] old:{t} 非system域，以分库为准')
                    continue
                n_total, n_new, mode = move_table(sc, t, conns[dom])
                total_moved += 1
                print(f'[repair3] {src_key}:{t} -> {dom} [{mode}] 总{len(str(n_total))+"" if False else ""}{n_total}行 新增{n_new}')
        for c in all_conns.values():
            c.commit()
        print(f'[repair3] 完成，共搬移 {total_moved} 张表')
        # 复查
        print('--- 复查各库表分布 ---')
        for d, c in all_conns.items():
            name = 'zf3d_canvas.db' if d == 'old' else DBS[d]
            ts = tables_of(c)
            bad = [t for t in ts if DOMAIN.get(t) and DOMAIN[t] != d and not t.startswith('_migrated_')]
            flag = ' ✗' if bad else ' ✓'
            print(f'{name}: {flag} {ts if bad else len(ts)}张' + (f' 错位:{bad}' if bad else ''))
    finally:
        for c in all_conns.values():
            try: c.close()
            except Exception: pass

if __name__ == '__main__':
    main()
