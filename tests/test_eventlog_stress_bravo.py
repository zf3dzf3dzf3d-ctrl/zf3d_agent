# -*- coding: utf-8 -*-
"""
test_eventlog_stress_bravo.py - 大型会话事件流压力测试（会话持久化攻坚 bravo 车道）
（组 collab_1796528977293_9982，2026-12-06）

【定位】组任务明确要求"大型会话压力测试"。覆盖四类规模化行为：

  P1 万级事件写入与链校验吞吐
     10000 条事件写入 + verify_chain 全链校验，记录耗时基线（性能回归哨兵）。
  P2 20MB 封顶 overflow 保护
     ZF_SESS_MAX_MB 调小后逼近封顶：溢出即拒绝写入且返回 overflow 标记，
     链不受影响（拒绝≠损坏）；随后调大封顶可恢复写入。
  P3 catch_up 冷启动/续灌语义
     空流首灌只回放末尾 _CATCHUP_FIRST 条（防冷启动爆量）；断流续灌只补缺口；
     全量 catch_up 幂等（补完再跑 appended=0）。
  P4 并发 append seq 防护（诚实暴露现状）
     双进程并发写同一会话：验 seq 不重叠/链是否完好。
     现状 append_event 读-写非原子，若并发产生重复 seq/断链，本测试如实 FAIL——
     这正是 alpha 车道"并发 seq 防护"修复的验收依据（世界级持久层必须原子化）。

【世界级对标】
  - SQLite WAL：并发写单写者语义
  - Kafka log segment：分段大小上限 + 只追加
  - Codex rollout：超长会话回放截断策略（catch_up 冷启动护栏）

运行：python tests/test_eventlog_stress_bravo.py（脚本式，退出码 0=全绿）
注意：P1 万级写入在 debug 模式约 20~60s（每条一次全量读），属已知 O(N) 写放大，
     本测试同时输出耗时基线，作为 alpha 车道写放大修复的前后对照数据。
"""
import os
import sys
import json
import shutil
import sqlite3
import subprocess
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SERVER = os.path.join(ROOT, 'server')
for p in (ROOT, SERVER):
    if p not in sys.path:
        sys.path.insert(0, p)

_PY = sys.executable
_CHILD = os.path.join(HERE, '_helper_eventlog_child.py')

_PASSED = []
_FAILED = []
_PERF = {}
_T0 = time.time()

_TMP = tempfile.mkdtemp(prefix='evlog_stress_')
DB = os.path.join(_TMP, 'chat.db')
EVDIR = os.path.join(_TMP, 'session_events')
_BASE_ENV = dict(os.environ)
_BASE_ENV.update({
    'ZF_SESS_CP_DB': DB,
    'ZF_SESS_EVENTS_DIR': EVDIR,
    'ZF_SESS_EVENTLOG': '1',
    'PYTHONDONTWRITEBYTECODE': '1',
    'PYTHONIOENCODING': 'utf-8',
})


def _check(name, cond, detail=''):
    if cond:
        _PASSED.append(name)
        print('[PASS] %s %s' % (name, detail))
    else:
        _FAILED.append(name + ' :: ' + str(detail))
        print('[FAIL] %s %s' % (name, detail))


def _child(mode, args, env_extra=None, timeout=300):
    env = dict(_BASE_ENV)
    if env_extra:
        env.update(env_extra)
    cmd = [_PY, _CHILD, mode] + [str(x) for x in args]
    t = time.time()
    p = subprocess.run(cmd, env=env, cwd=ROOT, timeout=timeout,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    dt = time.time() - t
    out = p.stdout.decode('utf-8', 'replace')
    js = None
    for ln in out.splitlines():
        if ln.startswith('JSON<<'):
            js = json.loads(ln[6:].rstrip().rstrip('>').rstrip())
            break
    return p.returncode, js, p.stderr.decode('utf-8', 'replace'), dt


def _evpath(sid):
    """父进程侧路径解析（与子进程 env 同源）：safe_name 规则与 server 端一致。"""
    safe = ''.join(c if (c.isalnum() or c in '-_') else '_' for c in str(sid))
    return os.path.join(EVDIR, safe + '.jsonl')


def p1_throughput():
    """P1 万级事件写入 + 全链校验吞吐基线。"""
    sid = 'stress-p1'
    N = 10000
    t = time.time()
    rc, wr, err, dt = _child('write', [sid, N])
    write_s = dt
    ok = rc == 0 and wr and wr.get('ok') is True
    _check('P1 万级写入成功', ok, 'written=%s %.1fs err=%s' %
           ((wr or {}).get('written'), write_s, err[:120]))

    size = os.path.getsize(_evpath(sid)) if os.path.exists(_evpath(sid)) else 0
    rc, js, _, vt = _child('verify', [sid])
    _check('P1 万级链校验 ok', rc == 0 and js and js.get('ok') is True and
           js.get('count') == N,
           'count=%s %.1fs' % ((js or {}).get('count'), vt))
    _PERF['p1_write_10k_s'] = round(write_s, 1)
    _PERF['p1_verify_10k_s'] = round(vt, 1)
    _PERF['p1_file_mb'] = round(size / 1048576.0, 2)
    print('[PERF] %s' % json.dumps(_PERF))
    # 吞吐哨兵（宽阈值，防 CI 抖动误报；数据供 alpha 写放大修复前后对照）
    _check('P1 写入吞吐基线（<120s）', write_s < 120, '%.1fs' % write_s)
    _check('P1 校验吞吐基线（<60s）', vt < 60, '%.1fs' % vt)
    return sid


def p2_overflow_cap():
    """P2 封顶溢出保护：拒绝写入不损坏链，调大封顶可恢复。
    用 2KB/条大 payload 确保真实越过 1MB overflow 线（小消息 200B/条·700 条仅 0.14MB 触不了顶）。"""
    sid = 'stress-p2'
    # 1MB 封顶：2KB/条 → 约 500 条触顶（env 真名 ZF_SESS_EVENTLOG_MAX_MB）
    env_small = {'ZF_SESS_EVENTLOG_MAX_MB': '1'}
    rc, wr, _, _ = _child('bigwrite', [sid, 1, 600, 2], env_extra=env_small)
    overflow_stopped = wr is not None and wr.get('ok') is False and \
        wr.get('error') == 'overflow'
    _check('P2 大 payload 写入触发溢出停止', overflow_stopped,
           'r=%s' % (json.dumps(wr) if wr else 'None'))
    rc, js, _, _ = _child('verify', [sid], env_extra=env_small)
    count_small = (js or {}).get('count', 0)
    _check('P2 溢出前事件链完好', rc == 0 and js and js.get('ok') is True and
           count_small > 400 and js.get('broken_at') is None,
           'count=%s broken_at=%s' % (count_small, (js or {}).get('broken_at')))

    # 溢出后单条追加必须被拒绝且带 overflow 标记
    rc, one, _, _ = _child('writefrom', [sid, 9001, 1], env_extra=env_small)
    _check('P2 溢出后追加被拒（overflow）',
           one is not None and one.get('ok') is False and one.get('error') == 'overflow',
           'r=%s' % one)
    # 拒绝后链不损坏
    rc, js2, _, _ = _child('verify', [sid], env_extra=env_small)
    _check('P2 拒写后链完好（拒绝不损坏）',
           js2 and js2.get('ok') is True and js2.get('count') == count_small,
           'count=%s' % (js2 or {}).get('count'))
    # 调大封顶恢复写入
    rc, wr2, _, _ = _child('bigwrite', [sid, 9001, 2, 2], env_extra={'ZF_SESS_EVENTLOG_MAX_MB': '50'})
    _check('P2 调大封顶后恢复写入', rc == 0 and wr2 and wr2.get('ok') is True,
           'r=%s' % wr2)
    rc, js3, _, _ = _child('verify', [sid], env_extra={'ZF_SESS_EVENTLOG_MAX_MB': '50'})
    _check('P2 恢复后链完好续 seq', js3 and js3.get('ok') is True and
           js3.get('count') == count_small + 2,
           'count=%s' % (js3 or {}).get('count'))


def p3_catchup_semantics():
    """P3 catch_up：冷启动护栏 + 断流续灌 + 幂等。
    DB 灌行走 helper 的 insrows 模式（el._conn() 会建 schema；父进程直连
    空库文件会 no such table——表由 eventlog 首次连接时创建）。"""
    sid = 'stress-p3'
    rc, ir, _, _ = _child('insrows', [sid, 500001, 30])
    _check('P3 DB 预灌 30 行（helper 建 schema）', rc == 0 and ir and ir.get('ok') is True,
           'r=%s' % ir)

    rc, cu, _, _ = _child('catchup', [sid])
    appended = (cu or {}).get('appended', -1)
    _check('P3 冷启动首灌只取末尾护栏条数(<=30)',
           rc == 0 and cu and cu.get('ok') is True and 0 < appended <= 30,
           'appended=%s' % appended)
    rc, js, _, _ = _child('verify', [sid])
    _check('P3 首灌后链完好', js and js.get('ok') is True,
           'count=%s' % (js or {}).get('count'))
    cnt1 = (js or {}).get('count', 0)

    # 断流续灌：事件流已有 cnt1 条，再次 catch_up 应只补缺口（10 条护栏差异）
    rc, cu2, _, _ = _child('catchup', [sid])
    _check('P3 续灌补缺口（appended<=30）',
           rc == 0 and cu2 and cu2.get('ok') is True and 0 <= (cu2 or {}).get('appended') <= 30,
           'appended=%s' % (cu2 or {}).get('appended'))
    rc, cu3, _, _ = _child('catchup', [sid])
    _check('P3 补完再跑幂等（appended=0）',
           rc == 0 and cu3 and cu3.get('appended') == 0,
           'appended=%s' % (cu3 or {}).get('appended'))
    rc, js2, _, _ = _child('verify', [sid])
    _check('P3 续灌后链完好且不回退',
           js2 and js2.get('ok') is True and js2.get('count') >= cnt1,
           'count=%s cnt1=%s' % ((js2 or {}).get('count'), cnt1))


def p4_concurrent_append():
    """P4 并发 append seq 防护：双进程同写一会话，验 seq 唯一性与链完整性。
    现状实现读-写非原子：若断链，本测试如实 FAIL——这是 alpha 车道 seq 防护修复的验收依据。"""
    sid = 'stress-p4'
    procs = []
    for k in range(2):
        env = dict(_BASE_ENV)
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        procs.append(subprocess.Popen(
            [_PY, _CHILD, 'writefrom', sid, str(1 + k * 50), str(50)],
            env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
    rcs = []
    for p in procs:
        out, err = p.communicate(timeout=120)
        rcs.append(p.returncode)
    _check('P4 双进程写入均正常返回', all(r == 0 for r in rcs), 'rcs=%s' % rcs)

    rc, js, _, _ = _child('verify', [sid])
    evs = (js or {})
    seqs = []
    ep = _evpath(sid)
    if os.path.exists(ep):
        with open(ep, encoding='utf-8') as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    try:
                        seqs.append(json.loads(ln).get('seq'))
                    except Exception:
                        pass
    dup = len(seqs) != len(set(seqs))
    _check('P4 seq 无重复（并发唯一性）', not dup,
           'total=%d unique=%d dups=%s' % (len(seqs), len(set(seqs)),
                                           [s for s in set(seqs) if seqs.count(s) > 1][:5]))
    # 链校验：并发下若写放大读竞争导致 digest 环断裂，这里如实暴露
    _check('P4 并发后链完好（世界级语义）',
           evs.get('ok') is True and evs.get('broken_at') is None,
           'ok=%s broken_at=%s reason=%s' % (evs.get('ok'), evs.get('broken_at'),
                                             evs.get('reason')))
    if not evs.get('ok'):
        print('[KNOWN-ISSUE] 并发 append 非原子 → 断链/重复 seq；'
              '此 FAIL 即 alpha 车道「并发 seq 防护」修复的验收靶（预期先红后绿）。')


def main():
    try:
        print('=' * 70)
        print('大型会话事件流压力测试')
        print('tmp=%s' % _TMP)
        p1_throughput()
        p2_overflow_cap()
        p3_catchup_semantics()
        p4_concurrent_append()
    finally:
        try:
            shutil.rmtree(_TMP, ignore_errors=True)
        except Exception:
            pass
    dt = time.time() - _T0
    print('=' * 70)
    print('PERF %s' % json.dumps(_PERF))
    print('PASSED=%d FAILED=%d %.1fs' % (len(_PASSED), len(_FAILED), dt))
    for f in _FAILED:
        print('  FAIL: %s' % f)
    return 0 if not _FAILED else 1


if __name__ == '__main__':
    sys.exit(main())
