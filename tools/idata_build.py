# -*- coding: utf-8 -*-
"""i数据馆 ETL 灌库脚本（可重复执行，幂等增量同步）
真源 -> private/db/zf3d_idata.db 统一馆库（FTS5 全文索引）

抽取来源：
  A. zf3d_chat.db   chat_history + chat_history_archive + sessions
       role=user  -> kind=question（用户问题清单）
       其余       -> kind=chat_msg（AI 回答/系统消息）
  B. private/用户设置/worklog.json -> kind=worklog（AI 工作日志）
  C. private/记忆/**/*.md（含老版本记忆目录，来源走注册表）-> kind=memory_note
  D. zf3d_apps.db app_logs -> kind=app_log（系统运行问题清单）
  E. public/prompts 规则库 + 协作公约文档（含老版本）-> kind=law（智能体法律与协作公约，透明化）
  F. 外部智能体数据源（codex/claude/dsh/zcode/通用jsonl…，登记于 private/db/idata_sources.json）
       -> kind=agent_q / agent_a，src_db=agent:<源名>；源库只读、物理隔离、可整源撤出。

用法：
  python tools/idata_build.py                          # 增量同步
  python tools/idata_build.py --full                   # 清馆重建
  python tools/idata_build.py --purge-source agent:codex  # 把某外部源整源撤出馆库（不碰源库）
  python tools/idata_build.py --sources                # 查看外部源入馆统计
"""
import os
import sys
import json
import hashlib
import sqlite3
from datetime import datetime

sys.stdout.reconfigure(encoding='utf-8')
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DB = os.path.join(BASE, 'private', 'db', 'zf3d_idata.db')
CHAT_DB = os.path.join(BASE, 'private', 'db', 'zf3d_chat.db')
APPS_DB = os.path.join(BASE, 'private', 'db', 'zf3d_apps.db')
WORKLOG = os.path.join(BASE, 'private', '用户设置', 'worklog.json')

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import idata_sources  # noqa: E402  （通用数据源注册表+只读适配器，2026-11-30 三期去硬编码）

def _zf3d_versions():
    """老版本朱峰源：注册表 adapter=zf3d（首次运行自动播种老版本）。"""
    return idata_sources.zf3d_versions()

OLD_VERSIONS = _zf3d_versions()
MEM_SUBDIR = os.path.join('private', '记忆')
WORKLOG_SUB = os.path.join('private', '用户设置', 'worklog.json')
MEM_MAX_BYTES = 512 * 1024  # 单个记忆文件上限，防止灌入超大文件

# 法律公约透明化（2026-11-30 二期）：智能体法律=prompts 规则库全部文件；
# 协作公约=协作通气策划案/collab.py 协议实现/协作小组纪律共识。老版本存在才灌。
PACT_FILES = [
    os.path.join('docs', '策划案-多路对话协作通气-v2.md'),
    os.path.join('tools', 'minimal', 'backend', 'collab.py'),
]
PACT_GLOBS = [os.path.join('public', '项目记录', '协作小组纪律*.md')]

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY,
  kind TEXT NOT NULL,
  src_db TEXT,
  src_table TEXT,
  src_id TEXT,
  session_id TEXT,
  session_name TEXT,
  role TEXT,
  title TEXT,
  content TEXT,
  model_id TEXT,
  created_at INTEGER,
  created_str TEXT,
  etag TEXT UNIQUE
);
CREATE INDEX IF NOT EXISTS idx_items_kind ON items(kind);
CREATE INDEX IF NOT EXISTS idx_items_time ON items(created_at);
CREATE INDEX IF NOT EXISTS idx_items_session ON items(session_id);
CREATE INDEX IF NOT EXISTS idx_items_src ON items(src_db);
CREATE VIRTUAL TABLE IF NOT EXISTS fts_items USING fts5(
  title, content, content='items', content_rowid='id', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS items_ai AFTER INSERT ON items BEGIN
  INSERT INTO fts_items(rowid, title, content) VALUES (new.id, new.title, new.content);
END;
CREATE TRIGGER IF NOT EXISTS items_ad AFTER DELETE ON items BEGIN
  INSERT INTO fts_items(fts_items, rowid, title, content) VALUES('delete', old.id, old.title, old.content);
END;
CREATE TRIGGER IF NOT EXISTS items_au AFTER UPDATE ON items BEGIN
  INSERT INTO fts_items(fts_items, rowid, title, content) VALUES('delete', old.id, old.title, old.content);
  INSERT INTO fts_items(rowid, title, content) VALUES (new.id, new.title, new.content);
END;
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

INS = ('INSERT OR IGNORE INTO items(kind,src_db,src_table,src_id,session_id,session_name,role,'
       'title,content,model_id,created_at,created_str,etag) '
       'VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)')


def ms_str(ts):
    try:
        ts = int(ts or 0)
        if ts <= 0:
            return ''
        return datetime.fromtimestamp(ts / 1000.0).strftime('%Y-%m-%d %H:%M:%S')
    except Exception:
        return ''


def etag(kind, src_db, src_id, src_table=''):
    """同源唯一指纹：必须含 src_table——chat_history 与 archive 的 id 会重叠，
    仅用 id 会互相误撞（2026-11-30 实锤）。"""
    return hashlib.md5(('%s|%s|%s|%s' % (kind, src_db, src_table, src_id)).encode('utf-8')).hexdigest()


def upsert_batch(con, rows, kind, src_db):
    """幂等灌库：INSERT OR IGNORE 按 etag UNIQUE 去重——已存在同源行直接跳过，
    绝不 DELETE/UPDATE 既有行（FTS5 external-content 的 delete 命令撞索引不一致会
    C 层硬崩且无 traceback，2026-11-29 实锤教训）。内容变更需 --full 重建。"""
    n = 0
    for r in rows:
        cur = con.execute(INS, (kind, src_db) + r + (ms_str(r[8]), etag(kind, src_db, r[0], r[1])))
        n += cur.rowcount  # 1=实插，0=已存在跳过
    con.commit()
    return n


def etl_chat(con):
    """对话库抽取：chat_history + archive 统一入馆（user→question，其余→chat_msg）。
    session 名在灌入前用 sessions.name 解析好（避免事后 UPDATE 触发 FTS 重建崩溃）。"""
    if not os.path.exists(CHAT_DB):
        return 0
    scon = sqlite3.connect('file:%s?mode=ro' % CHAT_DB.replace('\\', '/'), uri=True)
    try:
        smap = dict(scon.execute('SELECT id, name FROM sessions'))
        out = {'question': [], 'chat_msg': []}
        for tbl in ('chat_history', 'chat_history_archive'):
            sname_expr = 'session_name' if tbl == 'chat_history_archive' else "''"
            for rid, sid, role, content, model, ts, sname in scon.execute(
                    'SELECT id, session_id, role, content, model_id, created_at, %s '
                    'FROM %s ORDER BY id' % (sname_expr, tbl)):
                c = (content or '').strip()
                if not c:
                    continue
                kind2 = 'question' if (role or '') == 'user' else 'chat_msg'
                nm = sname or smap.get(sid, '') or ''
                out[kind2].append((tbl, str(rid), sid, nm, role or '',
                                   c[:80].replace('\n', ' '), c, model or '', ts or 0))
        n = 0
        for k, rows in out.items():
            n += upsert_batch(con, rows, k, 'zf3d_chat.db')
        return n
    finally:
        scon.close()


def etl_worklog(con, base, src_db):
    p = os.path.join(base, WORKLOG_SUB) if src_db != '6.3.0' else WORKLOG
    if not os.path.exists(p):
        return 0
    try:
        with open(p, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception as e:
        print('  [worklog:%s] 读取失败: %s' % (src_db, e))
        return 0
    rows = []
    # 结构兼容：{date: [entry,...]} 或 [entry,...]
    items_iter = []
    if isinstance(data, dict):
        for date, entries in data.items():
            if isinstance(entries, list):
                for i, e in enumerate(entries):
                    items_iter.append(('%s#%s' % (date, i), date, e))
    elif isinstance(data, list):
        for i, e in enumerate(data):
            items_iter.append((str(i), '', e))
    for eid, date, e in items_iter:
        if isinstance(e, dict):
            text = ' '.join(str(v) for v in e.values() if v)
            ts = e.get('ts') or e.get('time') or e.get('created_at') or 0
            title = str(e.get('title') or e.get('task') or e.get('summary') or text)[:80]
        else:
            text, ts, title = str(e), 0, str(e)[:80]
        rows.append(('worklog.json', eid, '', '', 'worklog', title, text, '', ts or 0))
    return upsert_batch(con, rows, 'worklog', src_db)


def etl_memory(con, base, src_db):
    root = os.path.join(base, MEM_SUBDIR)
    if not os.path.isdir(root):
        return 0
    rows = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if not d.startswith('.')]
        for fn in filenames:
            if not fn.lower().endswith(('.md', '.txt')):
                continue
            p = os.path.join(dirpath, fn)
            try:
                if os.path.getsize(p) > MEM_MAX_BYTES:
                    continue
                with open(p, 'r', encoding='utf-8', errors='replace') as f:
                    text = f.read()
            except Exception:
                continue
            if not text.strip():
                continue
            rel = os.path.relpath(p, root).replace('\\', '/')
            st = os.stat(p)
            rows.append(('memory://' + rel, rel, '', '', 'note',
                         fn, text[:200000], '', int(st.st_mtime * 1000)))
    return upsert_batch(con, rows, 'memory_note', src_db)


def etl_applogs(con):
    if not os.path.exists(APPS_DB):
        return 0
    acon = sqlite3.connect('file:%s?mode=ro' % APPS_DB.replace('\\', '/'), uri=True)
    try:
        cols = [r[1] for r in acon.execute('pragma table_info(app_logs)')]
        if not cols:
            return 0
        def pick(*cands):
            for c in cands:
                if c in cols:
                    return c
            return None
        cid, clevel, ctag, cmsg, cts = pick('id', 'rowid'), pick('level', 'lvl'), pick('tag', 'source', 'module'), pick('message', 'msg', 'text'), pick('created_at', 'ts', 'time')
        if cmsg is None:
            return 0
        sel = ', '.join([c for c in (cid, clevel, ctag, cmsg, cts) if c])
        rows = []
        for row in acon.execute('SELECT %s FROM app_logs ORDER BY %s' % (sel, cid or 'rowid')):
            d = dict(zip([c for c in (cid, clevel, ctag, cmsg, cts) if c], row))
            msg = str(d.get(cmsg) or '')
            if not msg.strip():
                continue
            rows.append(('app_logs', str(d.get(cid) or len(rows)), d.get(ctag) or '', '',
                         str(d.get(clevel) or 'info'), msg[:80].replace('\n', ' '), msg,
                         '', d.get(cts) or 0))
        return upsert_batch(con, rows, 'app_log', 'zf3d_apps.db')
    finally:
        acon.close()


def etl_laws(con):
    """E. 法律公约透明化：prompts 规则库（智能体法律）+ 协作公约文档（含老版本）。
    每文件一条，title=相对路径，content=全文；etag 按路径唯一，幂等。"""
    rows = []

    def add_file(base, rel, category, label):
        p = os.path.join(base, rel)
        if not os.path.isfile(p):
            return
        try:
            text = open(p, 'r', encoding='utf-8', errors='replace').read()
        except Exception:
            return
        if not text.strip() or len(text) > MEM_MAX_BYTES:
            return
        src_id = category + ':' + rel.replace('\\', '/')
        rows.append((src_id, rel.replace('\\', '/'), '', label, category,
                     rel.replace('\\', '/'), text, '', 0))

    # 6.3.0 本体
    pr = os.path.join(BASE, 'public', 'prompts')
    if os.path.isdir(pr):
        for dirpath, dirnames, filenames in os.walk(pr):
            dirnames[:] = [d for d in dirnames if not d.startswith('.')]
            for fn in filenames:
                if fn.lower().endswith(('.txt', '.md')):
                    rel = os.path.relpath(os.path.join(dirpath, fn), BASE)
                    add_file(BASE, rel, 'law:prompts', '智能体法律 · 6.3.0')
    for rel in PACT_FILES:
        add_file(BASE, rel, 'law:pact', '协作公约 · 6.3.0')
    import glob as _g
    for pat in PACT_GLOBS:
        for p in _g.glob(os.path.join(BASE, pat)):
            rel = os.path.relpath(p, BASE)
            add_file(BASE, rel, 'law:pact', '协作公约 · 6.3.0')

    # 老版本（注册表登记、存在才灌）
    for ver, vbase in OLD_VERSIONS:
        if not os.path.isdir(vbase):
            continue
        pr = os.path.join(vbase, 'public', 'prompts')
        if os.path.isdir(pr):
            for dirpath, dirnames, filenames in os.walk(pr):
                dirnames[:] = [d for d in dirnames if not d.startswith('.')]
                for fn in filenames:
                    if fn.lower().endswith(('.txt', '.md')):
                        rel = os.path.relpath(os.path.join(dirpath, fn), vbase)
                        add_file(vbase, rel, 'law:prompts-' + ver, '智能体法律 · ' + ver)
        for rel in PACT_FILES:
            add_file(vbase, rel, 'law:pact-' + ver, '协作公约 · ' + ver)

    return upsert_batch(con, rows, 'law', 'prompts+docs')


def etl_external(con):
    """F. 外部智能体数据源（注册表驱动，源库只读物理隔离）。
    user→agent_q，assistant→agent_a（system/tool 不灌）；src_db=agent:<源名>。
    etag 前缀 agt: 与本系数据彻底隔离；--full 重建时同样灌入。"""
    n = 0
    for src in idata_sources.enabled_sources():
        if src.get('adapter') == 'zf3d':
            continue  # 朱峰老版本走 B/C/E 的 etl_*（保持既有 etag 口径）
        src_db = 'agent:' + str(src['name'])
        q_rows, a_rows = [], []
        for it in idata_sources.iter_source(src):
            role = str(it.get('role') or '')
            ts = int(it.get('ts') or 0)
            body = str(it.get('body') or '').strip()
            if not body:
                continue
            row = (str(it.get('ext_id') or ''), str(it.get('ext_id') or ''),
                   str(it.get('sess') or ''),
                   str(it.get('sess_name') or ''), role,
                   str(it.get('title') or body[:80]), body, str(it.get('model') or ''), ts)
            if role == 'user':
                q_rows.append(row)
            elif role == 'assistant':
                a_rows.append(row)
        n += upsert_batch(con, q_rows, 'agent_q', src_db)
        n += upsert_batch(con, a_rows, 'agent_a', src_db)
        print('   %s（%s）: 问题 %d + 回答 %d' % (src_db, src.get('adapter'), len(q_rows), len(a_rows)))
    return n


def purge_source(src_db):
    """把某外部源整源撤出馆库（物理隔离的另一半：合并可逆）。
    FTS5 external-content 表逐行走 'delete' 命令删干净，再删 items 行。"""
    if not os.path.exists(OUT_DB):
        print('馆库不存在，无需清理')
        return 1
    con = sqlite3.connect(OUT_DB, timeout=10)
    con.execute('pragma journal_mode=WAL')
    con.executescript(SCHEMA)
    ids = [r[0] for r in con.execute('SELECT id FROM items WHERE src_db=?', (src_db,))]
    for iid in ids:
        con.execute("INSERT INTO fts_items(fts_items, rowid, title, content) VALUES('delete', ?, "
                    "(SELECT title FROM items WHERE id=?), (SELECT content FROM items WHERE id=?))",
                    (iid, iid, iid))
    con.execute('DELETE FROM items WHERE src_db=?', (src_db,))
    con.commit()
    left = con.execute('SELECT COUNT(*) FROM items WHERE src_db=?', (src_db,)).fetchone()[0]
    con.close()
    print('[purge] %s 已撤出 %d 条，残留 %d 条' % (src_db, len(ids), left))
    return 0


def sources_stats():
    """外部源入馆统计（--sources）。"""
    if not os.path.exists(OUT_DB):
        print('馆库不存在')
        return 1
    con = sqlite3.connect('file:%s?mode=ro' % OUT_DB.replace('\\', '/'), uri=True)
    rows = con.execute("SELECT src_db, kind, COUNT(*) FROM items WHERE src_db LIKE 'agent:%' "
                       'GROUP BY src_db, kind ORDER BY src_db, kind').fetchall()
    con.close()
    if not rows:
        print('（馆内暂无外部源数据）')
        return 0
    cur, total = None, 0
    for src_db, kind, n in rows:
        if src_db != cur:
            print('  %s' % src_db)
            cur = src_db
        print('    %-8s %d' % (kind, n))
        total += n
    print('外部源合计 %d 条' % total)
    return 0


def main():
    full = '--full' in sys.argv
    if '--purge-source' in sys.argv:
        i = sys.argv.index('--purge-source')
        name = sys.argv[i + 1] if len(sys.argv) > i + 1 else ''
        if not name:
            print('用法：--purge-source agent:<源名>')
            return 2
        return purge_source(name)
    if '--sources' in sys.argv:
        return sources_stats()
    if full and os.path.exists(OUT_DB):
        os.remove(OUT_DB)
        print('[full] 旧馆库已清除，全量重建')
    os.makedirs(os.path.dirname(OUT_DB), exist_ok=True)
    con = sqlite3.connect(OUT_DB, timeout=10)
    con.execute('pragma journal_mode=WAL')
    con.executescript(SCHEMA)

    print('== A. 对话库（问题+回答）==')
    print('   入馆', etl_chat(con), '条')
    print('== B. 工作日志 ==')
    print('   6.3.0:', etl_worklog(con, BASE, '6.3.0'), '条')
    print('== C. 记忆库（含老版本）==')
    print('   6.3.0:', etl_memory(con, BASE, '6.3.0'), '条')
    for ver, vbase in OLD_VERSIONS:
        if os.path.isdir(vbase):
            n1 = etl_memory(con, vbase, ver)
            n2 = etl_worklog(con, vbase, ver)
            print('   %s: 记忆 %d 条, 工作日志 %d 条' % (ver, n1, n2))
    print('== D. 应用运行日志 ==')
    print('   ', etl_applogs(con), '条')
    print('== E. 法律公约（透明化）==')
    print('   ', etl_laws(con), '条')
    print('== F. 外部智能体数据源（注册表驱动·源库只读）==')
    print('   入馆', etl_external(con), '条')

    total = con.execute('SELECT COUNT(*) FROM items').fetchone()[0]
    con.execute("INSERT OR REPLACE INTO meta VALUES ('built_at', ?)",
                (str(int(datetime.now().timestamp() * 1000)),))
    con.execute("INSERT OR REPLACE INTO meta VALUES ('version', '2')")
    con.commit()
    print('== 馆藏总计 %d 条 ==' % total)
    for k, n in con.execute('SELECT kind, COUNT(*) FROM items GROUP BY kind ORDER BY kind'):
        print('   %-12s %6d' % (k, n))
    print('馆库: %s (%.1f MB)' % (OUT_DB, os.path.getsize(OUT_DB) / 1048576.0))
    con.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
