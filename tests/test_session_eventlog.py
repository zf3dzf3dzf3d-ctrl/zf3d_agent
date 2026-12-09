# -*- coding: utf-8 -*-
"""
test_session_eventlog.py - 会话事件溯源 JSONL 层 + checkpoint 校验 测试（alpha 2026-12-06）
组 collab_1796518691595_5b54。跑法：
  python\\python.exe tests/test_session_eventlog.py        （直接跑，self-assert）
  python\\python.exe -m pytest tests/test_session_eventlog.py -q  （pytest 兼容）
零生产污染：ZF_SESS_CP_DB / ZF_SESS_EVENTS_DIR 全部指向 tmp/ 隔离区。
覆盖（任务原文四大件之「checkpoint 校验」「跨会话恢复测试」）：
  T1  事件写入 + seq/digest 链自洽
  T2  篡改检测：改 payload → verify_chain 精确定位 broken_at
  T3  record_msg 截断标记（4000 字符护栏）
  T4  repair_from_events：DB 行删除 → dry_run 发现 → 真修 → 逐字比对
  T5  restore_to 跨会话恢复（Codex rollout replay 语义）
  T6  catch_up 存量回灌 + 冷启动 50 条限流 + 幂等
  T7  checkpoint digest 落 meta + verify_checkpoint 全绿 / 篡改检出
  T8  msg_persist_hook 埋点链路（事件落盘 + 每5条节流快照）
  T9  overflow 有界护栏（超小封顶 env 停写）
  T10 ZF_SESS_EVENTLOG=0 总开关降级
"""
import os
import sys
import json
import shutil
import sqlite3
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, 'server'))

_TMP = os.path.join(_ROOT, 'tmp', 'alpha-sess-test')
_DBP = os.path.join(_TMP, 'test.db')
_EVD = os.path.join(_TMP, 'events')

os.environ['ZF_SESS_CP_DB'] = _DBP
os.environ['ZF_SESS_EVENTS_DIR'] = _EVD
os.environ.pop('ZF_SESS_EVENTLOG_MAX_MB', None)
os.environ.pop('ZF_SESS_EVENTLOG', None)

import session_checkpoint as scp        # noqa: E402
import session_eventlog as ev           # noqa: E402

_PASS = []


def _fresh():
    """全新隔离环境：删旧库/事件目录，建 schema。"""
    shutil.rmtree(_TMP, ignore_errors=True)
    os.makedirs(_EVD, exist_ok=True)
    conn = scp._conn()          # env 已指 tmp，CREATE TABLE IF NOT EXISTS 建表
    conn.close()


def _seed(sid, n):
    """造 1 个会话 + n 条消息，返回 [(id, role, content)...]。"""
    conn = sqlite3.connect(_DBP)
    conn.execute("INSERT OR IGNORE INTO sessions (id, name, created_at, updated_at, state) "
                 "VALUES (?,?,?,?, 'active')", (sid, 't', 1000, 1000))
    rows = []
    for i in range(n):
        conn.execute("INSERT INTO chat_history (session_id, role, content, created_at) "
                     "VALUES (?,?,?,?)", (sid, 'user' if i % 2 == 0 else 'assistant',
                                          'msg-%s-%02d-内容' % (sid, i), 2000 + i))
    conn.commit()
    for r in conn.execute("SELECT id, role, content FROM chat_history "
                          "WHERE session_id=? ORDER BY id", (sid,)):
        rows.append(tuple(r))
    conn.close()
    return rows


def _t1_chain_selfconsistent():
    _fresh()
    r1 = ev.append_event('s1', 'msg', {'db_id': 1, 'role': 'user', 'content': 'a'})
    r2 = ev.append_event('s1', 'checkpoint', {'msg_count': 1})
    r3 = ev.append_event('s1', 'msg', {'db_id': 2, 'role': 'assistant', 'content': 'b'})
    assert r1['ok'] and r2['ok'] and r3['ok'], 'append 应成功'
    assert [r1['seq'], r2['seq'], r3['seq']] == [1, 2, 3], 'seq 应连续 1..3'
    v = ev.verify_chain('s1')
    assert v['ok'] and v['count'] == 3 and v['broken_at'] is None, '链应自洽: %s' % v
    rd = ev.read_events('s1')
    assert rd['ok'] and len(rd['events']) == 3, 'read_events 应回 3 条'
    _PASS.append('T1 事件写入+链自洽')


def _t2_tamper_located():
    _fresh()
    for i in range(3):
        ev.append_event('s2', 'msg', {'db_id': i + 1, 'content': 'orig-%d' % i})
    p = ev._evpath('s2')
    lines = open(p, encoding='utf-8').read().strip().split('\n')
    obj = json.loads(lines[1])
    obj['payload']['content'] = '被篡改'      # 改 payload 不改 digest
    lines[1] = json.dumps(obj, ensure_ascii=False)
    with open(p, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    v = ev.verify_chain('s2')
    assert not v['ok'], '篡改必须被检出'
    assert v['broken_at'] == 1, '应精确定位第2事件: %s' % v
    assert 'digest_mismatch' in v['reason'], 'reason 应为 digest_mismatch: %s' % v
    _PASS.append('T2 篡改检测定位 broken_at=1')


def _t3_truncation_mark():
    _fresh()
    ev.record_msg('s3', 1, 'user', 'x' * 5000)
    ev.record_msg('s3', 2, 'user', '短消息')
    es = ev.read_events('s3')['events']
    big = [e for e in es if e['payload'].get('db_id') == 1][0]
    small = [e for e in es if e['payload'].get('db_id') == 2][0]
    assert big['payload']['truncated'] is True and len(big['payload']['content']) == 4000
    assert small['payload']['truncated'] is False
    _PASS.append('T3 截断标记 4000 护栏')


def _t4_repair_restores_deleted_rows():
    _fresh()
    rows = _seed('s4', 5)
    for db_id, role, content in rows:
        assert ev.record_msg('s4', db_id, role, content)['ok']
    # 模拟 TTL 归档/误删：删掉 id 第2、4 行
    gone = [rows[1][0], rows[3][0]]
    conn = sqlite3.connect(_DBP)
    conn.execute("DELETE FROM chat_history WHERE id IN (?,?)", tuple(gone))
    conn.commit()
    conn.close()
    d1 = ev.repair_from_events('s4', dry_run=True)
    assert d1['ok'] and sorted(d1['missing']) == sorted(gone) and d1['restored'] == 0, 'dry_run 只报不修: %s' % d1
    d2 = ev.repair_from_events('s4', dry_run=False)
    assert d2['ok'] and d2['restored'] == 2, '真修应回插2行: %s' % d2
    # 逐字比对恢复结果
    conn = sqlite3.connect(_DBP)
    for db_id, role, content in rows:
        cur = conn.execute("SELECT role, content FROM chat_history WHERE id=?", (db_id,))
        got = cur.fetchone()
        assert got and got[0] == role and got[1] == content, 'id=%s 恢复逐字吻合' % db_id
    conn.close()
    _PASS.append('T4 repair 删行→发现→回插→逐字比对 PASS')


def _t5_restore_to_new_session():
    _fresh()
    rows = _seed('s5', 5)
    for db_id, role, content in rows:
        ev.record_msg('s5', db_id, role, content)
    r1 = ev.restore_to('s5', 's5-new', dry_run=True)
    assert r1['ok'] and r1['replayable'] == 5 and r1['replayed'] == 0, 'dry_run 只测可回放: %s' % r1
    r2 = ev.restore_to('s5', 's5-new', dry_run=False)
    assert r2['ok'] and r2['replayed'] == 5, '回放 5 条: %s' % r2
    conn = sqlite3.connect(_DBP)
    assert conn.execute("SELECT 1 FROM sessions WHERE id='s5-new'").fetchone(), '目标会话应自动建'
    got = list(conn.execute("SELECT role, content FROM chat_history WHERE session_id='s5-new' ORDER BY id"))
    conn.close()
    want = [(role, content) for _, role, content in rows]
    assert got == want, '跨会话恢复时间线逐字吻合'
    _PASS.append('T5 restore_to 跨会话恢复逐字吻合')


def _t6_catchup_incremental_and_cold_start_cap():
    _fresh()
    rows = _seed('s6a', 8)
    c1 = ev.catch_up('s6a')
    assert c1['ok'] and c1['appended'] == 8 and c1['chain']['ok'], '小表全量回灌: %s' % c1
    c2 = ev.catch_up('s6a')
    assert c2['appended'] == 0, '幂等：重复回灌 0 条: %s' % c2
    # 冷启动限流：60 行只灌最新 50
    _seed('s6b', 60)
    c3 = ev.catch_up('s6b')
    assert c3['appended'] == 50, '冷启动应限 50: %s' % c3
    c4 = ev.catch_up('s6b')
    assert c4['appended'] == 10, '第二轮补齐剩余 10: %s' % c4
    assert c4['chain']['ok'] and c4['chain']['count'] == 60, '链应连续 60: %s' % c4
    _PASS.append('T6 catch_up 增量+冷启动限流+幂等')


def _t7_checkpoint_digest_and_verify():
    _fresh()
    rows = _seed('s7', 4)
    r = scp.snapshot_session('s7', reason='t7')
    assert r['ok'] and r['checkpoint'].get('digest'), 'checkpoint 应带 digest: %s' % r
    v1 = scp.verify_checkpoint('s7')
    assert v1['ok'] and v1['checked'] == 1 and v1['bad'] == [], '校验应全绿: %s' % v1
    # 篡改 meta 里的 msg_count → digest_mismatch
    conn = scp._conn()
    cur = conn.cursor()
    m, _ = scp._meta_load(cur, 's7')
    m['checkpoints'][0]['msg_count'] = 999
    scp._meta_save(conn, 's7', m)
    conn.close()
    v2 = scp.verify_checkpoint('s7')
    assert not v2['ok'] and v2['bad'][0]['reason'] == 'digest_mismatch', '手改必被检出: %s' % v2
    # 指针孤儿：删掉 last_msg_id 指向的行（伪造合法 digest 的指针）
    raw = '%s|%s|%s|%s' % (m['checkpoints'][0]['ts'], rows[-1][0], rows[-1][0], 'evil')
    import hashlib as _h
    evil_dg = _h.sha256(raw.encode()).hexdigest()[:16]
    conn = scp._conn()
    cur = conn.cursor()
    m, _ = scp._meta_load(cur, 's7')
    m['checkpoints'][0].update({'msg_count': 4, 'last_msg_id': rows[-1][0], 'reason': 'evil', 'digest': evil_dg})
    scp._meta_save(conn, 's7', m)
    conn.execute("DELETE FROM chat_history WHERE id=?", (rows[-1][0],))
    conn.commit()
    conn.close()
    v3 = scp.verify_checkpoint('s7')
    assert not v3['ok'] and 'pointer_orphan' in v3['bad'][0]['reason'], '孤儿指针必被检出: %s' % v3
    _PASS.append('T7 digest 校验/篡改检出/孤儿指针检出')


def _t8_hook_events_and_throttled_snapshot():
    _fresh()
    rows = _seed('s8', 4)
    scp.msg_persist_hook('s8', rows[-1][1], rows[-1][2], rows[-1][0], 2999)
    es = ev.read_events('s8')['events']
    assert any(e['etype'] == 'msg' and e['payload']['db_id'] == rows[-1][0] for e in es), '事件应落盘'
    assert es[-1]['payload']['created_at'] == 2999, 'created_at 应透传'
    assert scp.list_checkpoints('s8') == [], '第5条才触发快照，4条不应有'
    # 第5条 → cnt=5 → 自动快照
    conn = sqlite3.connect(_DBP)
    cur = conn.execute("INSERT INTO chat_history (session_id, role, content, created_at) "
                       "VALUES ('s8','user','第5条',3000)")
    new_id = cur.lastrowid
    conn.commit()
    conn.close()
    scp.msg_persist_hook('s8', 'user', '第5条', new_id, 3000)
    cps = scp.list_checkpoints('s8')
    assert len(cps) == 1 and cps[0]['msg_count'] == 5, '第5条应节流快照: %s' % cps
    ev.verify_chain('s8')['ok'] is True
    _PASS.append('T8 hook 埋点事件+节流快照')


def _t9_overflow_guard():
    _fresh()
    os.environ['ZF_SESS_EVENTLOG_MAX_MB'] = '0.00001'
    try:
        r1 = ev.append_event('s9', 'msg', {'db_id': 1, 'content': '先落一条'})
        assert r1['ok'], '首条应成功'
        r2 = ev.append_event('s9', 'msg', {'db_id': 2, 'content': 'y' * 200})
        assert not r2['ok'] and r2['error'] == 'overflow', '超小封顶应停写: %s' % r2
    finally:
        os.environ.pop('ZF_SESS_EVENTLOG_MAX_MB', None)
    _PASS.append('T9 overflow 护栏停写')


def _t10_master_switch_off():
    _fresh()
    os.environ['ZF_SESS_EVENTLOG'] = '0'
    try:
        assert ev.append_event('s10', 'msg', {})['error'] == 'disabled'
        assert ev.record_msg('s10', 1, 'user', 'x')['ok'] is False
        assert scp.msg_persist_hook('s10', 'user', 'x', 1) is None
        assert ev.catch_up('s10')['error'] == 'disabled'
    finally:
        os.environ.pop('ZF_SESS_EVENTLOG', None)
    _PASS.append('T10 总开关降级')


def main():
    _t1_chain_selfconsistent()
    _t2_tamper_located()
    _t3_truncation_mark()
    _t4_repair_restores_deleted_rows()
    _t5_restore_to_new_session()
    _t6_catchup_incremental_and_cold_start_cap()
    _t7_checkpoint_digest_and_verify()
    _t8_hook_events_and_throttled_snapshot()
    _t9_overflow_guard()
    _t10_master_switch_off()
    print('ALL_PASS %d/10' % len(_PASS))
    for p in _PASS:
        print('  ✓', p)


if __name__ == '__main__':
    main()
