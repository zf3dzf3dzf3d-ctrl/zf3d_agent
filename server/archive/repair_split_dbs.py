# 【禁止运行】v2 修复会丢弃备份之后的全部增量,仅作事故物证留档
# -*- coding: utf-8 -*-
"""修复性迁移 v2：以迁移备份为唯一真源，重建 5 个分库。

用法：python repair_split_dbs.py
前提：服务器已停止（避免并发写）。
"""
import os, sys, time, sqlite3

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
DOMAIN = {
    'sessions': 'chat', 'chat_history': 'chat', 'chat_history_archive': 'chat', 'agent_turns': 'chat',
    'app_data': 'apps', 'kv_store': 'apps', 'settings': 'apps', 'app_logs': 'apps',
    'jobs': 'apps', 'task_stats': 'apps', 'trash_items': 'apps',
    'canvas_nodes': 'roles', 'canvas_view': 'roles',
    'projects': 'projects',
    'token_usage': 'system', 'capability': 'system', 'capability_link': 'system',
    'emergence_event': 'system', 'health_state': 'system', 'health_events': 'system', 'health_daily': 'system',
}

def latest_backup():
    cands = sorted(f for f in os.listdir(BK_DIR) if f.startswith('split_migration_') and f.endswith('.db'))
    if not cands:
        print('!! 找不到 split_migration_* 备份'); sys.exit(1)
    return os.path.join(BK_DIR, cands[-1])

def main():
    src_path = latest_backup()
    print(f'[repair] 源备份: {src_path}')
    src = sqlite3.connect(src_path, timeout=15)
    src_tables = [r[0] for r in src.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name NOT LIKE '\\_%'")]
    # 1) 清掉现有分库（旧大库 canvas.db 不动，留底）
    for f in DBS.values():
        p = os.path.join(DB_DIR, f)
        for suffix in ('', '-wal', '-shm'):
            fp = p + suffix
            if os.path.exists(fp):
                os.remove(fp)
        print(f'[repair] 已清空 {f}')
    dconns = {}
    moved = 0
    try:
        for t in src_tables:
            if t.startswith('_migrated_'):
                continue
            dom = DOMAIN.get(t)
            if dom is None:
                print(f'[repair] 表 {t} 无映射，跳过')
                continue
            ddl = src.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()
            if not ddl or not ddl[0]:
                continue
            c = dconns.get(dom)
            if c is None:
                c = dconns[dom] = sqlite3.connect(os.path.join(DB_DIR, DBS[dom]), timeout=15)
                c.execute('PRAGMA journal_mode=WAL')
            c.execute(ddl[0].replace('CREATE TABLE', 'CREATE TABLE IF NOT EXISTS', 1))
            for idx in src.execute("SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (t,)):
                try: c.execute(idx[0])
                except Exception: pass
            cols = [r[1] for r in src.execute(f'PRAGMA table_info("{t}")')]
            collist = ','.join(f'"{x}"' for x in cols)
            rows = src.execute(f'SELECT {collist} FROM "{t}"').fetchall()
            c.executemany(f'INSERT INTO "{t}" ({collist}) VALUES ({",".join("?"*len(cols))})', rows)
            n = c.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
            ok = 'OK' if n == len(rows) else f'!!行数不符 {n}/{len(rows)}'
            print(f'[repair] {t}: {len(rows)} 行 -> {dom} {ok}')
            moved += 1
        for c in dconns.values():
            c.commit()
        print(f'[repair] 完成，共重建 {moved} 张表')
    finally:
        for c in dconns.values():
            try: c.close()
            except Exception: pass
        src.close()

if __name__ == '__main__':
    main()
