# -*- coding: utf-8 -*-
"""WAL 回收：对大 WAL 库做 passive checkpoint（只回收已合并页，不丢数据）"""
import os, sys, sqlite3, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
DBD = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0\private\db'
for name in ('zf3d_idata.db', 'zf3d_chat.db', 'zf3d_apps.db', 'zf3d_system.db', 'zf3d_roles.db'):
    db = os.path.join(DBD, name)
    wal = db + '-wal'
    before = os.path.getsize(wal) if os.path.exists(wal) else 0
    try:
        con = sqlite3.connect(db, timeout=6)
        cur = con.cursor()
        cur.execute('PRAGMA wal_checkpoint(TRUNCATE);')
        r = cur.fetchall()
        con.close()
        after = os.path.getsize(wal) if os.path.exists(wal) else 0
        print(f'{name}: WAL {before//1024}KB -> {after//1024}KB  checkpoint={r}')
    except Exception as e:
        print(f'{name}: 失败 {str(e)[:80]}')
print('DONE')
