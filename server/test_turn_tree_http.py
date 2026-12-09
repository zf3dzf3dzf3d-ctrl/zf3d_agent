# -*- coding: utf-8 -*-
"""
test_turn_tree_http.py - turn_tree HTTP 路由接线行为级测试（bravo 2026-12-06）
组 collab_1796465452768_a684 · P1#8 遗留收口

隔离红线：不写生产 DB——monkeypatch turn_tree._connect 直连 tmp 隔离库
（zf3d_chat.db 结构从生产库只读 schema 派生，种子数据全部人造）。
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))

TMP = tempfile.mkdtemp(prefix='zf-tt-')
TEST_DB = os.path.join(TMP, 'test_chat.db')
os.environ['ZF_TURN_TREE'] = '1'  # 功能闸开

PASS = 0
FAIL = 0


def _check(name, cond, extra=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  PASS %s' % name)
    else:
        FAIL += 1
        print('  FAIL %s %s' % (name, extra))


class _FakeH:
    """假 handler：只实现路由函数用到的面（wfile/headers/rfile/send_*）。"""

    def __init__(self, body=b''):
        self.code = None
        self._buf = bytearray()
        self.wfile = self
        self.rfile = _Rfile(body)
        self.headers = {'Content-Length': str(len(body))}

    def write(self, b):
        self._buf.extend(b)

    def send_response(self, code):
        self.code = code

    def send_header(self, *a):
        pass

    def end_headers(self):
        pass


class _Rfile:
    def __init__(self, body):
        self._body = body

    def read(self, n):
        return self._body[:n]


def _mk(query='', body=b''):
    h = _FakeH(body)
    parsed = urllib.parse.urlparse('http://x/path?' + query)
    return h, parsed


def _json_of(h):
    return json.loads(bytes(h._buf).decode('utf-8'))


def _mk_test_db():
    """建隔离库：自足式最小 schema（不依赖生产库），种人造数据。"""
    dcon = sqlite3.connect(TEST_DB)
    dcon.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, name TEXT, created_at INTEGER, "
                 "updated_at INTEGER, state TEXT, meta TEXT)")
    dcon.execute("CREATE TABLE IF NOT EXISTS chat_history (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, "
                 "role TEXT, content TEXT, created_at INTEGER)")
    dcon.execute("CREATE TABLE IF NOT EXISTS agent_turns (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, "
                 "box_id TEXT, turn_no INTEGER, role TEXT, content TEXT, created_at INTEGER)")
    dcon.commit()
    dcon.close()
    # 种人造数据
    conn = sqlite3.connect(TEST_DB)
    c = conn.cursor()
    c.execute("INSERT INTO sessions (id, name, created_at, updated_at, state, meta) "
              "VALUES ('src-1','src',1,1,'active','{}')")
    for i, (tn, role, txt) in enumerate([(1, 'user', '第一问'),
                                         (2, 'assistant', '第一答'),
                                         (3, 'user', '第二问')]):
        c.execute("INSERT INTO agent_turns (session_id, box_id, turn_no, role, content, created_at) "
                  "VALUES ('src-1','b1',?,?,?,?)", (tn, role, txt, 100 + i))
    c.execute("INSERT INTO chat_history (session_id, role, content, created_at) "
              "VALUES ('src-1','user','第一问',100)")
    conn.commit()
    conn.close()


def _patch_connect():
    """monkeypatch turn_tree._connect 直连隔离库（不碰生产）。"""
    import turn_tree

    def _test_connect():
        return sqlite3.connect(TEST_DB)

    turn_tree._connect = _test_connect


def main():
    _mk_test_db()
    _patch_connect()

    import turn_tree
    turn_tree._ensure()

    print('=== A. 注册表断言 ===')
    from routes.dispatcher import ensure_loaded
    ensure_loaded()
    from routes import dispatcher as D
    _check('A1 GET /api/turn-tree/turns 已注册', '/api/turn-tree/turns' in D._GET_ROUTES)
    _check('A2 GET /api/turn-tree/tree 已注册', '/api/turn-tree/tree' in D._GET_ROUTES)
    _check('A3 POST /api/turn-tree/fork 已注册', '/api/turn-tree/fork' in D._POST_ROUTES)

    print('=== B. turns 路由行为级 ===')
    from routes.domain_turn_tree import _turns, _tree, _fork
    h, p = _mk('session_id=src-1&limit=50')
    _turns(h, '/api/turn-tree/turns', p)
    j = _json_of(h)
    _check('B1 turns 200', h.code == 200, str(h.code))
    _check('B2 turns 返回 3 轮', j.get('total') == 3, str(j.get('total')))
    h, p = _mk('')
    _turns(h, '/api/turn-tree/turns', p)
    _check('B3 缺 session_id -> 400', h.code == 400, str(h.code))
    h, p = _mk('session_id=ghost')
    _turns(h, '/api/turn-tree/turns', p)
    jg = _json_of(h)
    _check('B4 ghost 会话返回空列表 200', h.code == 200 and jg.get('total') == 0,
           'code=%s total=%s' % (h.code, jg.get('total')))

    print('=== C. tree 路由行为级 ===')
    h, p = _mk('session_id=src-1')
    _tree(h, '/api/turn-tree/tree', p)
    j = _json_of(h)
    _check('C1 tree 200 + turns 返回', h.code == 200 and j.get('total') == 3,
           'code=%s total=%s' % (h.code, j.get('total')))
    _check('C2 tree_enabled true（ZF_TURN_TREE=1）', j.get('tree_enabled') is True)

    print('=== D. fork 路由行为级 ===')
    body = json.dumps({'session_id': 'src-1', 'upto_turn_no': 2}).encode('utf-8')
    h, p = _mk('', body=body)
    _fork(h, '/api/turn-tree/fork', p)
    j = _json_of(h)
    _check('D1 fork ok:true + new_session_id fork_ 前缀',
           j.get('ok') is True and str(j.get('new_session_id', '')).startswith('fork_'),
           json.dumps(j, ensure_ascii=False)[:200])
    _check('D2 forked_from 血统 + fork_at_turn=2',
           j.get('forked_from') == 'src-1' and j.get('fork_at_turn') == 2)
    h2, p2 = _mk('', body=json.dumps({'session_id': 'src-1'}).encode('utf-8'))
    _fork(h2, '/api/turn-tree/fork', p2)
    _check('D3 缺 upto_turn_no -> 400', h2.code == 400, str(h2.code))
    # 502 分支：ZF_TURN_TREE=0（_enabled 每次动态读 env，无需 reload）
    os.environ['ZF_TURN_TREE'] = '0'
    h3, p3 = _mk('', body=body)
    _fork(h3, '/api/turn-tree/fork', p3)
    _check('D4 开关关 -> 502', h3.code == 502, str(h3.code))
    os.environ['ZF_TURN_TREE'] = '1'

    print('=== E. fork 血统链路（tree lineage）===')
    new_sid = j.get('new_session_id')
    h4, p4 = _mk('session_id=%s' % new_sid)
    _tree(h4, '/api/turn-tree/tree', p4)
    j4 = _json_of(h4)
    _check('E1 新会话 lineage 指回 src-1',
           bool(j4.get('fork_lineage')) and j4['fork_lineage'][0]['forked_from'] == 'src-1',
           json.dumps(j4.get('fork_lineage'), ensure_ascii=False)[:200])

    print('=== F. 隔离库自证 ===')
    conn = sqlite3.connect(TEST_DB)
    c = conn.cursor()
    c.execute("SELECT COUNT(*) FROM sessions WHERE id LIKE 'fork_%'")
    n_fork = c.fetchone()[0]
    c.execute("SELECT COUNT(*) FROM agent_turns WHERE session_id='src-1'")
    n_turns = c.fetchone()[0]
    conn.close()
    _check('F1 fork_ 会话已建于隔离库', n_fork >= 1, str(n_fork))
    _check('F2 src-1 轮次仍 3 条未被路由改动', n_turns == 3, str(n_turns))

    print()
    print('PASS=%d FAIL=%d' % (PASS, FAIL))
    print('ALL_PASS' if FAIL == 0 else 'HAS_FAIL')
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    try:
        sys.exit(main())
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
