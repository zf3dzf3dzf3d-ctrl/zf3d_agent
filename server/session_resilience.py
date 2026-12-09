# -*- coding: utf-8 -*-
"""
session_resilience.py — 会话韧性核心（B5 车道，bravo 2026-12-06）
组 collab_1796559674967_0c6e · 任务「第2组·快照与崩溃续命 L2/L4/B5」

【背景】B5 原状：单 worker 无心跳自愈，崩溃无 trace 留档——loop_s 后台 run 线程
在卡死/崩溃时既无外部可观测信号，也无自动恢复动作。

【能力】（设计参考 Temporal activity heartbeat / LangGraph durable execution）
  1. heartbeat(run_id, kind): worker 心跳。loop_s._emit 单点挂载，每个里程碑事件
     顺带刷新；终态事件(loop_done/max_turns/error/stop_requested)自动注销防泄漏。
  2. 看门狗线程：周期扫描已注册 worker，进度停滞超 ZF_SR_STUCK(默认90s) 判定卡死
     → 落盘 trace 尾部摘要(server/data/traces/) + JSONL 台账留档。
  3. browser_health(name): 浏览器会话健康分 0~100（成功+2/失败-10/维护+5），
     engine.py 附加到每个动作返回体 session_health 字段暴露给模型。
  4. should_auto_restart(name): 连续失败>=3 且健康分<30 且不在冷却期 → 应重建；
     engine.py dispatch 失败路径消费，kill_session 重建后重试原动作。

【设计纪律】零依赖纯标准库；trace_core 缺失静默降级；全部公开入口 try/except
  包裹（韧性设施自身故障绝不影响主循环）；单把模块锁护两张表，无嵌套锁。
"""
import json
import os
import threading
import time

_ROOT = os.path.dirname(os.path.abspath(__file__))                    # server/
_TRACE_DIR = os.path.join(_ROOT, 'data', 'traces')                    # 与 trace_core 同目录语义
_LEDGER = os.path.join(_ROOT, 'logs', 'session_resilience.jsonl')
_LEDGER_MAX = 2 * 1024 * 1024                                         # 2MB 轮转
_LOCK = threading.Lock()

WATCH_INTERVAL = float(os.environ.get('ZF_SR_INTERVAL', '10'))        # 看门狗扫描周期(秒)
STUCK_SECONDS = float(os.environ.get('ZF_SR_STUCK', '90'))            # 卡死判定阈值(秒)
RESTART_FAILS = 3                                                     # 连续失败阈值
RESTART_HEALTH = 30                                                   # 健康分阈值
RESTART_COOLDOWN_S = 60.0                                             # 自动重启冷却(秒)
_TERMINAL_KINDS = frozenset(('loop_done', 'max_turns', 'error', 'stop_requested'))

_HEALTH_SUCCESS_BONUS = 2
_HEALTH_FAIL_PENALTY = -10
_HEALTH_MAINT_BONUS = 5
_HEALTH_CAP = 100

# worker 注册表：run_id -> {last_ts, last_kind, started_ts, last_meta}
_WORKERS = {}
# 浏览器会话表：name -> {health, consec_fail, last_fail_ts, last_success_ts, heals, last_heal_ts}
_BROWSER = {}
_WATCHDOG = {'thread': None, 'running': False}
_STUCK_REPORTED = set()   # 本进程已报过的卡死 run_id（防重复报）


def _safe_name(name):
    """会话名/run_id 净化：防路径穿越，保留 [alnum _-.]，截 64 字符，空则 default。"""
    keep = []
    for ch in str(name or 'default')[:64]:
        if ch.isalnum() or ch in '_-.':
            keep.append(ch)
    out = ''.join(keep).strip('._-')
    return out or 'default'


def _ts():
    return time.strftime('%Y%m%d_%H%M%S')


def _ledger_append(event):
    """JSONL 台账追加，2MB 轮转；失败静默（观测设施不影响业务）。"""
    try:
        os.makedirs(os.path.dirname(_LEDGER), exist_ok=True)
        if os.path.exists(_LEDGER) and os.path.getsize(_LEDGER) > _LEDGER_MAX:
            os.replace(_LEDGER, _LEDGER + '.old')
        with open(_LEDGER, 'a', encoding='utf-8') as f:
            f.write(json.dumps(event, ensure_ascii=False) + '\n')
    except Exception:
        pass


def _dump_trace_tail(run_id, meta=''):
    """崩溃/卡死 trace 留档：优先读内存 run 事件环，fallback 扫 logs 目录最近 JSONL 尾部。

    返回 trace 文件绝对路径（失败返回 None，绝不抛出）。
    """
    rid = _safe_name(run_id)
    try:
        os.makedirs(_TRACE_DIR, exist_ok=True)
        payload = {'run_id': str(run_id), 'captured_at': time.time(), 'meta': str(meta)[:200]}
        # 途径1：内存事件环（同进程内卡死，事件最新鲜）
        try:
            import loop_s
            run = loop_s.get_run(run_id)
            if run is not None:
                with run['lock']:
                    payload['state'] = run.get('state')
                    payload['model'] = run.get('model')
                    payload['events_tail'] = list(run['events'])[-40:]
        except Exception:
            pass
        # 途径2：磁盘 trace 兜底（进程已死，扫 logs 目录最近的 trace JSONL 尾部）
        if 'events_tail' not in payload:
            try:
                logs_dir = os.path.join(_ROOT, 'logs')
                best, best_m = None, -1.0
                if os.path.isdir(logs_dir):
                    for fn in os.listdir(logs_dir):
                        if fn.endswith('.jsonl'):
                            p = os.path.join(logs_dir, fn)
                            try:
                                m = os.path.getmtime(p)
                                if m > best_m:
                                    best, best_m = p, m
                            except OSError:
                                continue
                if best:
                    size = os.path.getsize(best)
                    with open(best, 'rb') as f:
                        if size > 65536:
                            f.seek(-65536, 2)
                        payload['source_file'] = os.path.basename(best)
                        payload['events_tail'] = f.read().decode('utf-8', 'replace').splitlines()[-40:]
            except Exception:
                pass
        path = os.path.join(_TRACE_DIR, 'resilience_%s_%s.json' % (rid, _ts()))
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        return path
    except Exception:
        return None


def register(run_id, meta=''):
    """显式注册 worker（run_loop_s 启动时也会经由 heartbeat 首事件隐式注册）。"""
    rid = str(run_id or '')
    if not rid:
        return
    now = time.time()
    with _LOCK:
        # 顺带清扫陈旧僵尸条目（心跳断流超 6 个阈值周期视为已死进程遗留）
        stale = [k for k, v in _WORKERS.items() if now - v.get('last_ts', 0) > STUCK_SECONDS * 6]
        for k in stale:
            _WORKERS.pop(k, None)
        _WORKERS[rid] = {'last_ts': now, 'last_kind': 'register',
                         'started_ts': now, 'last_meta': str(meta)[:100]}


def heartbeat(run_id, kind='', meta=None):
    """worker 心跳：loop_s._emit 挂载点。终态事件自动注销（防注册表泄漏）。"""
    rid = str(run_id or '')
    if not rid:
        return
    kind = str(kind or '')
    if kind in _TERMINAL_KINDS:
        unregister(rid, reason='terminal:%s' % kind)
        return
    now = time.time()
    with _LOCK:
        ent = _WORKERS.get(rid)
        if ent is None:
            _WORKERS[rid] = {'last_ts': now, 'last_kind': kind or 'event',
                             'started_ts': now, 'last_meta': str(meta or '')[:100]}
        else:
            ent['last_ts'] = now
            ent['last_kind'] = kind or ent.get('last_kind') or 'event'
            if meta:
                ent['last_meta'] = str(meta)[:100]


def unregister(run_id, reason=''):
    """注销 worker（终态/完成/被看门狗处理后）。"""
    rid = str(run_id or '')
    with _LOCK:
        _WORKERS.pop(rid, None)
        _STUCK_REPORTED.discard(rid)


# ---------------- 看门狗 ----------------
def _scan_once():
    """单轮扫描：进度停滞超阈的 worker → trace 留档 + 台账 + 注销。返回卡死清单。"""
    now = time.time()
    stuck = []
    with _LOCK:
        for rid, ent in list(_WORKERS.items()):
            stall = now - ent.get('last_ts', 0)
            if stall > STUCK_SECONDS and rid not in _STUCK_REPORTED:
                stuck.append((rid, ent.get('last_kind', ''), stall, ent.get('last_meta', '')))
                _STUCK_REPORTED.add(rid)
                # 立刻移出心跳表：卡死事实已立案，不再重复侦测同一 rid
                _WORKERS.pop(rid, None)
    for rid, kind, stall, meta in stuck:
        trace_file = _dump_trace_tail(rid, meta='stalled_kind=%s meta=%s' % (kind, meta))
        _ledger_append({'ts': time.strftime('%Y-%m-%dT%H:%M:%S'), 'type': 'worker_stuck',
                        'run_id': rid, 'stall_s': round(stall, 1),
                        'last_kind': kind, 'trace_file': trace_file})
    return stuck


def _watchdog_loop():
    while _WATCHDOG['running']:
        try:
            _scan_once()
        except Exception:
            pass
        time.sleep(max(2.0, WATCH_INTERVAL))


def start_watchdog():
    """启动看门狗线程（幂等，daemon 级，失败不影响调用方）。"""
    with _LOCK:
        if _WATCHDOG['running']:
            return False
        _WATCHDOG['running'] = True
    t = threading.Thread(target=_watchdog_loop, name='session-resilience-watchdog', daemon=True)
    _WATCHDOG['thread'] = t
    t.start()
    return True


# ---------------- 浏览器会话健康分 ----------------
def _brow_ent(name):
    ent = _BROWSER.get(name)
    if ent is None:
        ent = {'health': 70, 'consec_fail': 0, 'last_fail_ts': 0.0,
               'last_success_ts': 0.0, 'heals': 0, 'last_heal_ts': 0.0}
        _BROWSER[name] = ent
    return ent


def browser_success(name):
    """动作成功：+2 封顶 100，连续失败清零。"""
    with _LOCK:
        ent = _brow_ent(name)
        ent['health'] = min(_HEALTH_CAP, ent['health'] + _HEALTH_SUCCESS_BONUS)
        ent['consec_fail'] = 0
        ent['last_success_ts'] = time.time()
        return ent['health']


def browser_fail(name, err=''):
    """动作失败：-10 下限 0，连续失败+1。"""
    with _LOCK:
        ent = _brow_ent(name)
        ent['health'] = max(0, ent['health'] + _HEALTH_FAIL_PENALTY)
        ent['consec_fail'] += 1
        ent['last_fail_ts'] = time.time()
        if ent['consec_fail'] <= 5:   # 台账只记前几笔，防风暴
            _ledger_append({'ts': time.strftime('%Y-%m-%dT%H:%M:%S'), 'type': 'browser_fail',
                            'session': str(name)[:80], 'consec_fail': ent['consec_fail'],
                            'health': ent['health'], 'error': str(err)[:200]})
        return ent['health']


def browser_health(name):
    """读健康分（未注册会话视为 70 中性健康）。"""
    with _LOCK:
        return _brow_ent(name)['health']


def browser_snapshot(name):
    """完整健康快照（诊断/暴露给模型用）。"""
    with _LOCK:
        ent = dict(_brow_ent(name))
        ent['session'] = str(name)[:80]
        ent['ts'] = time.time()
        return ent


def should_auto_restart(name):
    """自动重启判定：连续失败>=RESTART_FAILS 且 健康<RESTART_HEALTH 且 不在冷却期。"""
    now = time.time()
    with _LOCK:
        ent = _brow_ent(name)
        if ent['consec_fail'] < RESTART_FAILS or ent['health'] >= RESTART_HEALTH:
            return False
        if now - ent.get('last_heal_ts', 0.0) < RESTART_COOLDOWN_S:
            return False
        return True


def mark_restarted(name):
    """自动重启执行后：维护加分+清零连续失败+记冷却起点。engine 重建成功与否均调用。"""
    with _LOCK:
        ent = _brow_ent(name)
        ent['health'] = min(_HEALTH_CAP, ent['health'] + _HEALTH_MAINT_BONUS)
        ent['consec_fail'] = 0
        ent['heals'] += 1
        ent['last_heal_ts'] = time.time()
        _ledger_append({'ts': time.strftime('%Y-%m-%dT%H:%M:%S'), 'type': 'auto_restart',
                        'session': str(name)[:80], 'heals': ent['heals']})
        return ent['health']


def resilience_status():
    """全量诊断快照（运维/自检用）。"""
    now = time.time()
    with _LOCK:
        workers = {}
        for rid, ent in _WORKERS.items():
            workers[rid] = dict(ent, stall_s=round(now - ent.get('last_ts', 0), 1))
        return {'workers': workers, 'browser_sessions': {k: dict(v) for k, v in _BROWSER.items()},
                'watchdog_running': _WATCHDOG['running'],
                'stuck_threshold_s': STUCK_SECONDS, 'ts': now}


# ---------------- 测试钩子 ----------------
def _reset_for_test():
    """单测专用：清空全部内存状态。生产代码勿调。"""
    with _LOCK:
        _WORKERS.clear()
        _BROWSER.clear()
        _STUCK_REPORTED.clear()
        _WATCHDOG['running'] = False
        _WATCHDOG['thread'] = None
