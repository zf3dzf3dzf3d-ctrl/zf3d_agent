# -*- coding: utf-8 -*-
"""
G4 契约回归（golf 20261207，ZCode 对标类13·并发切口）：
把「chat-history 大查询不持全局 _db_lock」的历史修复（api_dispatch_post.py
_chat_history_sessions_readonly，2026-10-25 性能修复）钉成可回归验证的契约。

三层断言：
  A. db.py db_read 函数体不引用 _db_lock（无锁契约，AST+文本双层）；
  B. 只读校验内核行为：写语句/CTE 夹带写/注释包裹写全部拒绝，字符串字面量不误伤；
  C. 锁无关性实证：主线程持有 _db_lock 期间，子线程 db_read 真连接仍能在超时内完成
     （这正是 2026-10-25 事故"持锁 3-6s 拖垮全站"的反向回归探针）；
  D. api_dispatch_post._chat_history_sessions_readonly 函数体内无 with _db_lock
     且调用 db_read（防未来有人把大查询包回锁内）。
"""
import ast
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))

PASS, FAIL = [], []


def ok(name, cond, extra=''):
    (PASS if cond else FAIL).append(name)
    print('[%s] %s%s' % ('PASS' if cond else 'FAIL', name, (' :: ' + extra) if extra and not cond else ''))


# ---------- A. db_read 无锁契约 ----------
db_src = (ROOT / 'server' / 'db.py').read_text(encoding='utf-8', errors='replace')
tree = ast.parse(db_src)
fn = next(n for n in ast.walk(tree)
          if isinstance(n, ast.FunctionDef) and n.name == 'db_read')
fn_src = ast.get_source_segment(db_src, fn) or ''
_fn_with_lock = [n for n in ast.walk(fn)
                 if isinstance(n, (ast.With, ast.AsyncWith))
                 and any(isinstance(it.context_expr, ast.Name)
                         and it.context_expr.id == '_db_lock'
                         for it in n.items)]
ok('A1 db_read 函数体无 with _db_lock 真实使用（AST With 节点级断言；'
   '注释/错误消息字符串里的提及不算）', not _fn_with_lock,
   'with_nodes=%d' % len(_fn_with_lock))
ok('A2 db_read docstring 载明无锁只读语义', '不碰全局 _db_lock' in fn_src or '无锁' in fn_src)
ok('A3 db_read 入口走只读校验', '_db_read_readonly' in fn_src)

# ---------- B. 只读校验内核行为 ----------
from db import _db_read_readonly  # noqa: E402
cases = [
    ('B1 SELECT 放行', 'SELECT 1', True),
    ('B2 PRAGMA 放行', 'PRAGMA table_info(chat_history)', True),
    ('B3 裸 DELETE 拒绝', 'DELETE FROM chat_history', False),
    ('B4 裸 DROP 拒绝', 'DROP TABLE sessions', False),
    ('B5 CTE 夹带 INSERT 拒绝', "WITH c AS (SELECT 1) INSERT INTO chat_history(session_id) VALUES ('x')", False),
    ('B6 CTE 纯 SELECT 放行', 'WITH c AS (SELECT 1) SELECT * FROM c', True),
    ('B7 注释包裹写拒绝', "-- helper\nDROP TABLE sessions", False),
    ('B8 字符串字面量不误伤', "SELECT * FROM t WHERE note='please INSERT INTO later'", True),
    ('B9 ATTACH 拒绝', "ATTACH DATABASE 'x.db' AS evil", False),
]
for name, sql, want in cases:
    got = _db_read_readonly(sql)
    ok(name, got == want, 'want=%s got=%s' % (want, got))

# ---------- C. 锁无关性实证（事故反向探针） ----------
try:
    from config import _db_lock  # noqa: E402
    from db import db_read  # noqa: E402
    res = {}

    def _worker():
        t0 = time.time()
        try:
            rows = db_read('SELECT 1 AS probe')
            res['elapsed'] = time.time() - t0
            res['ok'] = bool(rows) and rows[0].get('probe') == 1
        except Exception as e:  # noqa: BLE001
            res['err'] = repr(e)

    with _db_lock:  # 主线程持全局锁
        th = threading.Thread(target=_worker, daemon=True)
        th.start()
        th.join(timeout=5)
    ok('C1 持 _db_lock 期间子线程 db_read 真连接仍完成（无锁契约动态实证）',
       res.get('ok') is True and res.get('elapsed', 99) < 4,
       'res=%r' % res)
except Exception as e:  # noqa: BLE001
    ok('C1 持 _db_lock 期间子线程 db_read 真连接仍完成', False, 'setup: %r' % e)

# ---------- D. chat-history 大查询不被包回锁内 ----------
post_src = (ROOT / 'server' / 'routes' / 'api_dispatch_post.py').read_text(
    encoding='utf-8', errors='replace')
ptree = ast.parse(post_src)
pfn = next((n for n in ast.walk(ptree)
            if isinstance(n, ast.FunctionDef)
            and n.name == '_chat_history_sessions_readonly'), None)
ok('D1 _chat_history_sessions_readonly 仍存在', pfn is not None)
if pfn is not None:
    body_src = ast.get_source_segment(post_src, pfn) or ''
    ok('D2 函数体无 with _db_lock 使用（docstring 提及不算，查真实用法）',
       'with _db_lock' not in body_src,
       'occurs=%r' % [l.strip() for l in body_src.splitlines() if 'with _db_lock' in l][:3])
    ok('D3 函数体走 db_read 只读通道', 'db_read' in body_src)
    ok('D4 查询是只读 UNION SELECT', body_src.strip().count('UNION ALL') >= 1
       and 'SELECT' in body_src and 'INSERT' not in body_src and 'DELETE' not in body_src)

print('RESULT: %d PASS, %d FAIL' % (len(PASS), len(FAIL)))
sys.exit(0 if not FAIL else 1)
