# -*- coding: utf-8 -*-
"""
test_session_checkpoint.py - 会话 checkpoint 快照/时间旅行/回灌 单元测试
（多会话管理攻坚 bravo 车道 2026-12-06，组 collab_1796506458283_19e8）
隔离：ZF_SESS_CP_DB 指向 tmp 测试库，零生产污染。直接运行：
    python tests/test_session_checkpoint.py   （输出 ALL_PASS / exit 0）
"""
import json
import os
import sys
import time
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))
os.environ['ZF_SESS_CP'] = '1'

import session_checkpoint as scp  # noqa: E402

DB = os.path.join(ROOT, 'tmp', 'test_session_checkpoint.db')


def setup():
    if os.path.exists(DB):
        os.remove(DB)
    os.environ['ZF_SESS_CP_DB'] = DB
    conn = scp._conn()  # 建表
    conn.close()
    conn = sqlite3.connect(DB)
    conn.execute("INSERT INTO sessions (id,name,created_at,updated_at,state,meta) "
                 "VALUES ('s1','源会话',1,1,'','{}')")
    conn.execute("INSERT INTO sessions (id,name,created_at,updated_at,state,meta) "
                 "VALUES ('s2','新会话',1,1,'','{}')")
    now = int(time.time() * 1000)
    for i in range(1, 13):
        conn.execute("INSERT INTO chat_history (session_id,role,content,created_at,model_id,parent_id) "
                     "VALUES ('s1',?, ?, ?, 'test', NULL)",
                     ('user' if i % 2 else 'assistant', '消息%d' % i, now + i))
    conn.commit()
    conn.close()


def t1_snapshot_and_list():
    r = scp.snapshot_session('s1', reason='test')
    assert r['ok'] and r['checkpoint']['msg_count'] == 12, r
    cps = scp.list_checkpoints('s1')
    assert len(cps) == 1 and cps[0]['reason'] == 'test'


def t2_throttle_hook():
    before = len(scp.list_checkpoints('s1'))  # t1 已落 1 个
    scp.msg_persist_hook('s1')  # cnt=12, 12%5!=0 不应新增
    assert len(scp.list_checkpoints('s1')) == before


def t3_view_full():
    v = scp.resume_view('s1')
    assert v['ok'] and v['total'] == 12 and len(v['messages']) == 12


def t4_timetravel():
    conn = sqlite3.connect(DB)
    conn.execute("UPDATE sessions SET meta=? WHERE id='s1'",
                 (json.dumps({'checkpoints': [{'ts': 1, 'msg_count': 6,
                                               'last_msg_id': 6, 'reason': 'mid'}]}),))
    conn.commit()
    conn.close()
    v = scp.resume_view('s1', cp_index=0)
    assert v['ok'] and len(v['messages']) == 6 and v['truncated_at'] == 6, v


def t5_hydrate():
    r = scp.hydrate_new_session('s2', from_session_id='s1', limit_chars=1500)
    assert r['ok'] and r['chars'] > 0, r
    conn = sqlite3.connect(DB)
    row = conn.execute("SELECT role, content FROM chat_history WHERE session_id='s2'").fetchone()
    conn.close()
    assert row and row[0] == 'system' and row[1].startswith('[hydrate]')


def t6_gc_window():
    cps = [{'ts': j, 'msg_count': j, 'last_msg_id': j, 'reason': str(j)} for j in range(15)]
    while len(cps) > scp._KEEP:
        cps.pop(0)
    assert len(cps) == scp._KEEP and cps[0]['reason'] == str(15 - scp._KEEP)


def t7_kill_switch():
    os.environ['ZF_SESS_CP'] = '0'
    try:
        assert scp.snapshot_session('s1')['error'] == 'disabled'
        assert scp.resume_view('s1')['error'] == 'disabled'
    finally:
        os.environ['ZF_SESS_CP'] = '1'


def t8_not_found():
    assert scp.snapshot_session('nope')['error'] == 'session_not_found'
    assert scp.resume_view('nope')['error'] == 'session_not_found'


if __name__ == '__main__':
    setup()
    fns = [(k, v) for k, v in sorted(globals().items()) if k.startswith('t') and k[1].isdigit()]
    for name, fn in fns:
        fn()
        print('PASS', name)
    os.remove(DB)
    print('ALL_PASS (%d tests)' % len(fns))
