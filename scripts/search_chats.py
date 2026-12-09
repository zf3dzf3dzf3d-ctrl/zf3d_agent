# -*- coding: utf-8 -*-
"""
朱峰会话全文检索（对标 hermes-agent 的 FTS5 会话检索能力）
零侵入设计：只读打开 zf3d_chat.db，内存中建 FTS5 索引，不改动原库文件。
trigram 分词器对中文友好（子串匹配）；不可用时自动回落 LIKE 扫描。

用法:
  python search_chats.py <关键词> [--limit N] [--session ID] [--role user|assistant] [--archive]
示例:
  python search_chats.py 手势统一
  python search_chats.py "FTS5 检索" --limit 10
"""
import sqlite3, sys, io, os, argparse, time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, 'private', 'db', 'zf3d_chat.db')


def load_rows(con, use_archive=False, session=None):
    """拉取会话行（主表+可选归档表），返回 (src, id, session_id, session_name, role, content, ts) 列表"""
    rows = []
    q_main = ("SELECT h.id, h.session_id, COALESCE(s.name,''), h.role, h.content, h.created_at "
              "FROM chat_history h LEFT JOIN sessions s ON s.id=h.session_id")
    q_arc = ("SELECT id, session_id, session_name, role, content, created_at "
             "FROM chat_history_archive")
    targets = []
    if not use_archive:
        targets.append((q_main, 'live'))
    targets.append((q_arc, 'archive') if use_archive else (None, None))
    if use_archive:
        targets = [(q_arc, 'archive')]
    else:
        targets = [(q_main, 'live'), (q_arc, 'archive')]
    for q, src in targets:
        if not q:
            continue
        try:
            for r in con.execute(q):
                rows.append((src,) + tuple(r))
        except Exception as e:
            print('[warn] %s 读取失败: %s' % (src, e))
    if session:
        rows = [r for r in rows if r[2] == session]
    return rows


def build_fts(rows):
    """内存 FTS5 trigram 索引；返回 (con, ok)"""
    mem = sqlite3.connect(':memory:')
    try:
        mem.execute("CREATE VIRTUAL TABLE idx USING fts5(src, rid, sid, sname, role, body, ts UNINDEXED, tokenize='trigram')")
    except Exception:
        try:
            mem.execute("CREATE VIRTUAL TABLE idx USING fts5(src, rid, sid, sname, role, body, ts UNINDEXED)")
        except Exception:
            return mem, False
    mem.execute('BEGIN')
    for src, rid, sid, sname, role, body, ts in rows:
        if not body:
            continue
        mem.execute('INSERT INTO idx(src,rid,sid,sname,role,body,ts) VALUES(?,?,?,?,?,?,?)',
                    (src, rid, sid, sname, role, body, ts))
    mem.commit()
    return mem, True


def _like_search(mem, kw, limit):
    """LIKE 兜底：instr 子串扫描（trigram 最小 token 3 字符，短词 MATCH 静默零命中，必须走这里）"""
    sql2 = ("SELECT src, rid, sid, sname, role, "
            "substr(body, max(1, instr(body, ?) - 40), 120), ts "
            "FROM idx WHERE instr(body, ?) > 0 ORDER BY ts DESC LIMIT ?")
    return mem.execute(sql2, (kw, kw, limit)).fetchall()


def search_fts(mem, kw, limit):
    """FTS5 MATCH 搜索；短词(中文/英文<3字符)与 MATCH 异常均回落 LIKE。返回 (命中列表, 是否真走了FTS)"""
    if len(kw) < 3:
        return _like_search(mem, kw, limit), False
    safe = kw.replace('"', '""')
    sql = ("SELECT src, rid, sid, sname, role, snippet(idx, 5, '【', '】', '…', 12) AS snip, ts "
           "FROM idx WHERE idx MATCH ? ORDER BY rank LIMIT ?")
    try:
        return mem.execute(sql, ('"%s"' % safe, limit)).fetchall(), True
    except Exception:
        # tokenize 非 trigram 时中文整句 MATCH 可能报错，回落 LIKE
        return _like_search(mem, kw, limit), False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('keyword')
    ap.add_argument('--limit', type=int, default=8)
    ap.add_argument('--session', default=None)
    ap.add_argument('--role', default=None, choices=['user', 'assistant'])
    ap.add_argument('--archive-only', action='store_true')
    a = ap.parse_args()

    if not os.path.exists(DB):
        print('会话库不存在:', DB)
        return 1
    con = sqlite3.connect('file:%s?mode=ro' % DB.replace('\\', '/'), uri=True)
    t0 = time.time()
    rows = load_rows(con, use_archive=a.archive_only, session=a.session)
    load_ms = (time.time() - t0) * 1000
    if a.role:
        rows = [r for r in rows if r[4] == a.role]
    if not rows:
        print('无会话行')
        return 0
    mem, fts_tab = build_fts(rows)
    hits, used_fts = search_fts(mem, a.keyword, a.limit)
    el = (time.time() - t0) * 1000
    print('索引 %d 条消息 (%.0fms) | 模式=%s | 关键词「%s」命中 %d 条 (总耗时 %.0fms)' % (
        len(rows), load_ms, 'FTS5-trigram' if used_fts else 'LIKE回落', a.keyword, len(hits), el))
    print('=' * 72)
    for src, rid, sid, sname, role, snip, ts in hits:
        when = time.strftime('%m-%d %H:%M', time.localtime(ts / 1000)) if ts else '?'
        print('[%s#%s] %s | %s | 会话:%s(%s)' % (src, rid, when, role, (sname or sid or '')[:30], sid))
        print('   ', (snip or '').replace('\n', ' ')[:180])
        print('-' * 72)
    con.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
