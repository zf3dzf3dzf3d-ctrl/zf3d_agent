# -*- coding: utf-8 -*-
"""
test_session_eventlog_alpha.py - 会话持久化世界级补强测试（alpha 2026-12-06，组 collab_1796528977293_9982）
被测：server/session_eventlog.py 五项补强 + session_compact 事件流接线 + session_checkpoint 源3回灌。
跑法：
  python\\python.exe tests/test_session_eventlog_alpha.py       （self-assert）
  python\\python.exe -m pytest tests/test_session_eventlog_alpha.py -q
零生产污染：ZF_SESS_CP_DB / ZF_SESS_EVENTS_DIR 指向 tmp/alpha-sess-wc/ 隔离区。

覆盖：
  T11 撕裂行自愈①：尾行无换行（写中途崩）→ append 前截除，链不断
  T12 撕裂行自愈②：尾行有换行但 JSON 残缺 → 同样截除；长行(>4096B)不误判
  T13 restore_to 幂等：同一恢复跑两遍，第二遍 replayed=0（LangGraph checkpointer 语义）
  T14 resume 事件记账：真恢复落 resume 事件进哈希链，verify_chain 全绿
  T15 尾部缓存 O(1)：monkeypatch _read_lines 计数器证明缓存命中不重读（消 O(N²) 写放大）
  T16 线程并发 append：8 线程×25 条 → seq 严格连续 1..200，链校验全绿
  T17 fsync 模式：ZF_SESS_EVENTLOG_FSYNC=1 全链路正常
  T18 compact 事件接线：store_summary → 事件流出现 compact 事件且链自洽
  T19 hydrate 源3回灌：新会话回灌 sources 含 compact_history:（孤儿 API 接通实证）
  T20 跨进程续链（轻量真重启）：子进程独立 append 20 条退出 → 父进程续写链不断；
      僵尸锁（stale>5s）自动接管不卡死
"""
import os
import sys
import json
import time
import shutil
import sqlite3
import subprocess
import threading

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.join(_ROOT, 'server'))

_TMP = os.path.join(_ROOT, 'tmp', 'alpha-sess-wc')
_DBP = os.path.join(_TMP, 'test.db')
_EVD = os.path.join(_TMP, 'events')

os.environ['ZF_SESS_CP_DB'] = _DBP
os.environ['ZF_SESS_EVENTS_DIR'] = _EVD
os.environ.pop('ZF_SESS_EVENTLOG_MAX_MB', None)
os.environ.pop('ZF_SESS_EVENTLOG', None)
os.environ.pop('ZF_SESS_EVENTLOG_FSYNC', None)
os.environ.pop('ZF_SESS_COMPACT', None)

import session_checkpoint as scp        # noqa: E402
import session_eventlog as ev           # noqa: E402
import session_compact as sc            # noqa: E402

_PASS = []


def _fresh():
    shutil.rmtree(_TMP, ignore_errors=True)
    os.makedirs(_EVD, exist_ok=True)
    conn = scp._conn()
    conn.close()
    ev._tail_cache.clear()      # 环境重建后缓存必须清（跨测试隔离）


def _seed(sid, n):
    conn = sqlite3.connect(_DBP)
    conn.execute("INSERT OR IGNORE INTO sessions (id, name, created_at, updated_at, state) "
                 "VALUES (?,?,?,?, 'active')", (sid, 't', 1000, 1000))
    for i in range(n):
        conn.execute("INSERT INTO chat_history (session_id, role, content, created_at) "
                     "VALUES (?,?,?,?)", (sid, 'user' if i % 2 == 0 else 'assistant',
                                          'wc-%s-%02d' % (sid, i), 2000 + i))
    conn.commit()
    conn.close()


def _evpath(sid):
    return ev._evpath(sid)


def _t11_torn_no_newline():
    _fresh()
    for i in range(3):
        ev.append_event('s11', 'msg', {'i': i})
    p = _evpath('s11')
    # 模拟崩溃残尾：追加半行 JSON（无换行）
    with open(p, 'a', encoding='utf-8') as f:
        f.write('{"seq": 4, "ts": 1.0, "etype": "msg", "payload": {"i": 3}, "dige')
    r = ev.append_event('s11', 'msg', {'i': 3})     # append 前应自愈：截除残尾再续链
    assert r['ok'] and r['seq'] == 4, '撕裂自愈后续链 seq=4: %s' % r
    v = ev.verify_chain('s11')
    assert v['ok'] and v['count'] == 4 and v['broken_at'] is None, '自愈后链必须自洽: %s' % v
    _PASS.append('T11 撕裂行自愈(无换行残尾)')


def _t12_torn_broken_json_and_long_line():
    _fresh()
    big = 'x' * 5000
    ev.append_event('s12', 'msg', {'big': big})     # 一条 >4096B 的合法长行
    p = _evpath('s12')
    size_before = os.path.getsize(p)
    # 自愈不应误伤完好长行（旧实现 4096 窗口切片会误判）
    fixed = ev._repair_torn_tail(p)
    assert fixed == 0, '完好长行不得被误截: fixed=%d' % fixed
    # 模拟「写了内容+换行但 JSON 残缺」撕裂
    with open(p, 'a', encoding='utf-8') as f:
        f.write('{"seq": 2, "bad json~~~\\n')
    r = ev.append_event('s12', 'msg', {'i': 1})
    assert r['ok'] and r['seq'] == 2, '残缺JSON尾行截除后续链: %s' % r
    v = ev.verify_chain('s12')
    assert v['ok'] and v['count'] == 2, '长行+残JSON混合场景链自洽: %s' % v
    body = open(p, encoding='utf-8').read()
    assert 'bad json' not in body, '残缺JSON碎片必须被截除干净'
    _PASS.append('T12 撕裂自愈(残JSON+长行不误判)')


def _t13_restore_idempotent():
    _fresh()
    _seed('src13', 6)
    for i in range(1, 7):
        conn = sqlite3.connect(_DBP)
        row = conn.execute("SELECT role, content, created_at FROM chat_history WHERE id=?",
                           (i,)).fetchone()
        conn.close()
        ev.record_msg('src13', i, row[0], row[1], row[2])
    r1 = ev.restore_to('src13', 'dst13', dry_run=False)
    assert r1['ok'] and r1['replayed'] == 6, '首恢复应回放6条: %s' % r1
    r2 = ev.restore_to('src13', 'dst13', dry_run=False)   # 重复恢复（幂等）
    assert r2['ok'] and r2['replayed'] == 0, '重复恢复必须 replayed=0: %s' % r2
    conn = sqlite3.connect(_DBP)
    n = conn.execute("SELECT COUNT(*) FROM chat_history WHERE session_id='dst13'").fetchone()[0]
    conn.close()
    assert n == 6, '目标会话不得出现重复行: n=%d' % n
    _PASS.append('T13 restore_to 幂等(重复调用零重复回放)')


def _t14_resume_event():
    _fresh()
    _seed('src14', 4)
    for i in range(1, 5):
        conn = sqlite3.connect(_DBP)
        row = conn.execute("SELECT role, content, created_at FROM chat_history WHERE id=?",
                           (i,)).fetchone()
        conn.close()
        ev.record_msg('src14', i, row[0], row[1], row[2])
    r = ev.restore_to('src14', 'dst14', dry_run=False)
    assert r['ok'], r
    es = ev.read_events('dst14')['events']
    res = [e for e in es if e.get('etype') == 'resume']
    assert res, '恢复后目标会话事件流必须有 resume 事件: %s' % [e.get('etype') for e in es]
    assert res[0]['payload'].get('from_session') == 'src14', 'resume 事件应记录来源会话'
    assert res[0]['payload'].get('restored') == 4
    v = ev.verify_chain('dst14')
    assert v['ok'], 'resume 事件必须进哈希链且链自洽: %s' % v
    _PASS.append('T14 resume 事件记账进哈希链')


def _t15_tail_cache_o1():
    _fresh()
    calls = {'n': 0}
    orig = ev._read_lines

    def counting(path):
        calls['n'] += 1
        return orig(path)
    ev._read_lines = counting
    try:
        for i in range(5):
            ev.append_event('s15', 'msg', {'i': i})
        n_after_appends = calls['n']
        ev._chain_tail(_evpath('s15'))       # 文件未变 → 必须缓存命中
        ev._chain_tail(_evpath('s15'))
        assert calls['n'] == n_after_appends, \
            '缓存未生效（仍重读文件 %d→%d 次）' % (n_after_appends, calls['n'])
        ev.append_event('s15', 'msg', {'i': 5})   # 本进程写后缓存即时校准
        ev._chain_tail(_evpath('s15'))
        assert calls['n'] == n_after_appends, '写后校准应免重读'
    finally:
        ev._read_lines = orig
    _PASS.append('T15 尾部缓存 O(1)（monkeypatch 证明零重读）')


def _t16_thread_concurrency():
    _fresh()
    NT, NE = 8, 25

    def worker(k):
        for i in range(NE):
            r = ev.append_event('s16', 'msg', {'w': k, 'i': i})
            assert r['ok'], r
    ts = [threading.Thread(target=worker, args=(k,)) for k in range(NT)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    v = ev.verify_chain('s16')
    assert v['ok'] and v['count'] == NT * NE, \
        '并发后 seq 必须严格连续 1..%d: %s' % (NT * NE, v)
    _PASS.append('T16 线程并发 append %d 条链严格连续' % (NT * NE))


def _t17_fsync_mode():
    _fresh()
    os.environ['ZF_SESS_EVENTLOG_FSYNC'] = '1'
    try:
        for i in range(3):
            r = ev.append_event('s17', 'msg', {'i': i})
            assert r['ok'], r
        v = ev.verify_chain('s17')
        assert v['ok'] and v['count'] == 3, 'fsync 模式链自洽: %s' % v
    finally:
        os.environ.pop('ZF_SESS_EVENTLOG_FSYNC', None)
    _PASS.append('T17 fsync 模式(ZF_SESS_EVENTLOG_FSYNC=1)全链路正常')


def _t18_compact_event_wiring():
    _fresh()
    _seed('s18', 3)
    r = sc.store_summary('s18', '压缩摘要内容alpha测试', info={
        'before_msgs': 30, 'after_msgs': 8, 'before_tokens': 3000, 'after_tokens': 800})
    assert r.get('ok'), 'store_summary 应成功: %s' % r
    es = ev.read_events('s18')['events']
    ces = [e for e in es if e.get('etype') == 'compact']
    assert ces, '压缩后事件流必须出现 compact 事件: %s' % [e.get('etype') for e in es]
    assert ces[0]['payload'].get('before_msgs') == 30, 'compact 事件应携带压缩元数据'
    v = ev.verify_chain('s18')
    assert v['ok'], 'compact 事件进链后链必须自洽: %s' % v
    _PASS.append('T18 compact 事件接线(压缩史进哈希链)')


def _t19_hydrate_compact_source():
    _fresh()
    _seed('src19', 4)
    sc.store_summary('src19', 'src19的压缩史：讨论过持久化架构', info={
        'before_msgs': 20, 'after_msgs': 6})
    conn = sqlite3.connect(_DBP)
    conn.execute("INSERT OR IGNORE INTO sessions (id, name, created_at, updated_at, state) "
                 "VALUES ('dst19','n',1,1,'active')")
    conn.commit()
    conn.close()
    r = scp.hydrate_new_session('dst19', from_session_id='src19')
    assert r.get('ok'), 'hydrate 应成功: %s' % r
    assert any(s.startswith('compact_history:') for s in r.get('sources') or []), \
        'sources 必须含压缩史源(源3接线): %s' % r.get('sources')
    conn = sqlite3.connect(_DBP)
    sysmsg = conn.execute(
        "SELECT content FROM chat_history WHERE session_id='dst19' AND role='system' "
        "ORDER BY id DESC LIMIT 1").fetchone()
    conn.close()
    assert sysmsg and '压缩' in sysmsg[0], '回灌正文应包含压缩史内容'
    _PASS.append('T19 hydrate 源3回灌(compact_history 孤儿API接通)')


def _t20_cross_process_and_stale_lock():
    _fresh()
    # ① 子进程独立 append 20 条后退出（真跨进程重启续链）
    code = (
        "import sys, os; sys.path.insert(0, %r); sys.path.insert(0, %r); "
        "import session_eventlog as ev; "
        "[ev.append_event('s20','msg',{'i':i}) for i in range(20)]; "
        "print(ev.verify_chain('s20')['ok'])"
    ) % (_ROOT, os.path.join(_ROOT, 'server'))
    r = subprocess.run([sys.executable, '-c', code], capture_output=True,
                       text=True, timeout=60, env=os.environ.copy())
    assert r.returncode == 0 and r.stdout.strip().endswith('True'), \
        '子进程 append 20 条应链自洽: rc=%s out=%s err=%s' % (r.returncode, r.stdout, r.stderr[-300:])
    v1 = ev.verify_chain('s20')
    assert v1['ok'] and v1['count'] == 20, '父进程校验子进程产物: %s' % v1
    r2 = ev.append_event('s20', 'msg', {'i': 20})   # 父进程续写（跨进程链延续）
    assert r2['ok'] and r2['seq'] == 21, '父进程续链 seq=21: %s' % r2
    v2 = ev.verify_chain('s20')
    assert v2['ok'] and v2['count'] == 21, '跨进程续链后链自洽: %s' % v2
    # ② 僵尸锁接管：造一个 mtime 在 10s 前的 .lock → append 应 stale 抢锁成功不卡死
    lp = _evpath('s20') + '.lock'
    with open(lp, 'w') as f:
        f.write('999999')
    old = time.time() - 10
    os.utime(lp, (old, old))
    t0 = time.time()
    r3 = ev.append_event('s20', 'msg', {'i': 21})
    dt = time.time() - t0
    assert r3['ok'], '僵尸锁必须被接管: %s' % r3
    assert dt < 8, '接管僵尸锁不得死等: %.1fs' % dt
    try:
        os.remove(lp)   # append 成功后锁已被正常释放，竞态下可能已不存在
    except OSError:
        pass
    assert ev.verify_chain('s20')['ok']
    _PASS.append('T20 跨进程真重启续链+僵尸锁接管')


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith('_t')]
    for t in tests:
        try:
            t()
        except Exception:
            print('FAIL %s' % t.__name__)
            import traceback
            traceback.print_exc()
            print('PASS=%d FAIL=1' % len(_PASS))
            sys.exit(1)
    for p in _PASS:
        print('  ✓ %s' % p)
    print('ALL_PASS %d/%d' % (len(_PASS), len(tests)))


if __name__ == '__main__':
    main()
