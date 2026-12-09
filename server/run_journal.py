# -*- coding: utf-8 -*-
"""
run_journal.py —— 双循环 run 事件持久化 + trace 全链路（L5+L13，alpha 2026-12-06 组 collab_1796559924270_f5f0）

解决两个审计缺陷：
  L13 run 事件不持久：loop_s._emit 只写内存 _RUNS（TTL 30min、进程重启即蒸发），
      SSE 历史回放不可能。本模块把 run 的创建/事件/终态以 JSONL 追加落盘
      server/data/runs/run-YYYYMMDD.journal，并追加写 traces JSONL（type=run_event）。
  L5 trace 全链路未打通：trace_core 只有 dispatch_swarm/regression_eval 引用，
      两循环零引用。本模块提供 run_trace(run_id) 单点：给 run 挂 trace_id、
      事件镜像进 trace、终态收口（对标 OTel span：run=trace，每事件=span 事件）。

设计纪律（与本仓既有范式一致）：
  - 零依赖、观测永不抛错（_safe 包裹一切），失败静默降级——绝不影响主循环；
  - 开关 ZF_RUN_JOURNAL=0 关闭（缺省开）；
  - JSONL 追加写 + 进程内锁，防多线程交错；
  - 双循环共用：loop_s._emit / agent_loop 均可调用，字段统一。

JSONL 行格式（journal）：
  {"t": iso, "run_id", "loop": "loop_s|agent_loop", "seq", "kind", "data", "trace_id", "session"}
trace 行格式（复用 trace_core.Trace.event -> _write）：
  {"ts", "event": "end", "trace_id", "span_id", "type": "run_event", "name": kind,
   "status", "meta": {run_id, loop, seq, data...}}
"""
import json
import os
import threading
import time
from datetime import datetime

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
JOURNAL_DIR = os.path.join(BASE_DIR, 'data', 'runs')

_wlock = threading.Lock()

# 进程内 run_id -> trace_id 注册表（含跨日 query 用索引；重启后按需从 journal 回读）
_trace_map = {}
_tm_lock = threading.Lock()


def _env_on():
    try:
        return os.environ.get('ZF_RUN_JOURNAL', '1').strip() not in ('0', 'false', 'False')
    except Exception:
        return True


def _journal_path():
    return os.path.join(JOURNAL_DIR, 'run-%s.journal' % datetime.now().strftime('%Y%m%d'))


def _safe(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception:
        return None


def _append_journal(rec):
    """追加一行 journal JSONL。失败静默（观测不伤主循环）。"""
    def _do():
        os.makedirs(JOURNAL_DIR, exist_ok=True)
        with _wlock:
            with open(_journal_path(), 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False, default=str) + '\n')
    _safe(_do)


def _trace_event(trace_id, kind, status, seq, loop, data, run_id):
    """镜像事件进 trace_core 的当日 JSONL（type=run_event），复用其零依赖写盘。"""
    def _do():
        import trace_core
        t = trace_core.Trace(trace_id or trace_core.new_trace_id('run'))
        t.event('run_event', name=str(kind)[:60], status='ok' if status else 'error',
                run_id=run_id, loop=loop, seq=seq,
                data_snip=json.dumps(data, ensure_ascii=False, default=str)[:400])
    _safe(_do)


def run_started(run_id, loop, trace_id=None, session='', meta=None):
    """run 启动登记：分配/绑定 trace_id + journal 起始行 + trace 事件。
    返回 trace_id（调用方可存入 run dict，供 status/stop 回显）。"""
    if not _env_on():
        return trace_id or ''
    tid = trace_id or _safe(lambda: __import__('trace_core').new_trace_id('run')) or ('run-%s' % int(time.time() * 1000))
    with _tm_lock:
        _trace_map[str(run_id)] = tid
    _append_journal({'t': datetime.now().isoformat(timespec='milliseconds'), 'run_id': str(run_id),
                     'loop': str(loop), 'seq': 0, 'kind': 'run_started',
                     'data': dict(meta or {}), 'trace_id': tid, 'session': str(session or '')})
    _trace_event(tid, 'run_started', True, 0, str(loop), dict(meta or {}), str(run_id))
    return tid


def run_event(run_id, loop, seq, kind, data, ok=True, session=''):
    """事件落盘 + trace 镜像。loop_s._emit 与 agent_loop 事件桥均走此处（单点）。"""
    if not _env_on():
        return
    with _tm_lock:
        tid = _trace_map.get(str(run_id)) or ''
    _append_journal({'t': datetime.now().isoformat(timespec='milliseconds'), 'run_id': str(run_id),
                     'loop': str(loop), 'seq': int(seq or 0), 'kind': str(kind)[:60],
                     'data': data if isinstance(data, dict) else {'v': str(data)[:200]},
                     'trace_id': tid, 'session': str(session or '')})
    if tid:
        _trace_event(tid, kind, ok, seq, loop, data, run_id)


def run_finished(run_id, loop, state, result_snip='', trace_id=None):
    """终态收口：journal 终行 + trace 终事件 + 注册表清除（trace_id 永久保留在 _trace_map 不清，
    供重启后按 run_id 反查；终态行带 trace_id 自足可查）。"""
    if not _env_on():
        return
    with _tm_lock:
        tid = trace_id or _trace_map.get(str(run_id)) or ''
    # seq 用大哨兵：永远排在回放序列末尾，且 replay(after_seq>=-1) 过滤必通过
    _append_journal({'t': datetime.now().isoformat(timespec='milliseconds'), 'run_id': str(run_id),
                     'loop': str(loop), 'seq': 999999999, 'kind': 'run_finished',
                     'data': {'state': str(state), 'result_snip': str(result_snip or '')[:400]},
                     'trace_id': tid, 'session': ''})
    _trace_event(tid, 'run_finished', True, -1, str(loop), {'state': str(state)}, run_id)


def run_trace(run_id):
    """查 run 的 trace_id（供 /api/loop_s/status 回显 & 前端跳转 trace 查询）。"""
    with _tm_lock:
        return _trace_map.get(str(run_id)) or ''


def query_runs(run_id=None, date=None, limit=500):
    """读回 journal（诊断/回放用）。run_id 过滤跨日（终态行也带 run_id 可查）。
    返回 [{t, run_id, loop, seq, kind, data, trace_id}]。"""
    def _do():
        import glob
        pats = [os.path.join(JOURNAL_DIR, 'run-%s.journal' % date)] if date else \
               sorted(glob.glob(os.path.join(JOURNAL_DIR, 'run-*.journal')), reverse=True)
        out = []
        for p in pats:
            try:
                with open(p, encoding='utf-8') as f:
                    for line in f:
                        try:
                            r = json.loads(line)
                        except Exception:
                            continue
                        if run_id and r.get('run_id') != str(run_id):
                            continue
                        out.append(r)
                        if len(out) >= int(limit):
                            return out
            except OSError:
                continue
        return out
    return _safe(_do) or []


def replay(run_id, after_seq=-1):
    """SSE 历史回放数据源：按 seq 升序返回某 run 的全部 journal 事件（含终行）。
    run 不存在/无记录 → []（调用方据此回退内存 events_since 或报 404）。"""
    rows = query_runs(run_id=run_id, limit=100000) or []
    rows.sort(key=lambda r: (int(r.get('seq') or 0), r.get('t') or ''))
    return [r for r in rows if int(r.get('seq') or 0) > int(after_seq)]


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')
    rid = 'selftest_%d' % (time.time() % 100000)
    tid = run_started(rid, 'loop_s', session='selftest', meta={'probe': True})
    run_event(rid, 'loop_s', 1, 'hpcd_skip', {'total_chars': 10}, ok=True, session='selftest')
    run_event(rid, 'loop_s', 2, 'loop_warning', {'turn': 1, 'sig_count': 8}, ok=True, session='selftest')
    run_finished(rid, 'loop_s', 'done', 'selftest ok', trace_id=tid)
    rows = replay(rid)
    assert len(rows) == 4 and rows[0]['kind'] == 'run_started' and rows[-1]['kind'] == 'run_finished', rows
    # 回放续读语义：after_seq=1 只回 2 行（seq2 + 终态行）
    rows2 = replay(rid, after_seq=1)
    assert len(rows2) == 2 and rows2[0]['seq'] == 2, rows2
    assert replay('no-such-run') == []
    print('OK trace_id=%s rows=%d trace_lookup=%s' % (tid, len(rows), run_trace(rid)))
