# -*- coding: utf-8 -*-
"""matrix/watchdog.py —— 7×24 看门狗（第9步·闭环接线，charlie 2026-11-27）。

接棒点（用户令「三人继续合作干」+alpha 第12步 autopilot_loop 常驻驱动器）：
closedloop 的 worker 线程已有惰性自启（_ensure_worker：死了下次 submit 会拉新），
但有三个盲区无人盯：
  ① 线程死了但长期没人说话 → 自启永不触发 → 闭环静默停摆；
  ② 纸 JSON 损坏（0字节/半截）→ Paper._load 静默吞掉返回空规则 → 母体失忆
     且无任何报错（2026-11-27 0字节事故的残留风险面）；
  ③ 队列背压丢弃（dropped_full）只在 stats 里，无人告警。
本模块把三盲区补上：常驻守护线程周期巡检，病了就地治（自愈），治了必留痕
（心跳账目逐事件可审计）。零 LLM、确定性、不依赖任何人喂活。

自愈手段（全部复用既有机制，不造新轮子）：
  · worker 死 → 调 autopilot_loop._ensure_worker() 重拉（惰性自启同一入口）；
  · 纸损坏 → Paper.rebuild_from_ledger(底片, 纸) 回放重建 + save() 落盘
    （账本=最后真相，R4 语义：learn 后 revoke 的规则重建后仍 revoked）。
诚实边界：
  · 看门狗只护 closedloop 的三件套（paper/skills/law）+ worker + 背压计数；
    realtime 兜底流（runs/realtime/）有自己的空闲 flush，不在本辖区；
  · skills.json/law.json 损坏：检测+隔离坏文件（改名 .corrupt.<ts>）+记账，
    重建交给下次 worker 启动自然重载（closedloop 无底片，诚实标注不回放）；
  · 损坏自愈期间若有并发写，可能丢失最后周期内存态——与 lazy_save 取舍一致。

用法：
  from watchdog import start; start()          # 进程内常驻守护
  python watchdog.py --once                     # 单次巡检（测试/手动）
  python watchdog.py --loop [间隔秒]            # 常驻进程模式（默认 30s）
"""
import json
import os
import sys
import threading
import time

_MATRIX_DIR = os.path.dirname(os.path.abspath(__file__))
if _MATRIX_DIR not in sys.path:
    sys.path.insert(0, _MATRIX_DIR)

RUN_DIR = os.path.join(_MATRIX_DIR, "runs", "watchdog")
HEARTBEAT_PATH = os.path.join(RUN_DIR, "heartbeat.jsonl")
HEARTBEAT_JSON = os.path.join(RUN_DIR, "heartbeat.json")

PAPER_PATH = os.path.join(_MATRIX_DIR, "runs", "closedloop", "paper.json")
SKILL_PATH = os.path.join(_MATRIX_DIR, "runs", "closedloop", "skills.json")
LAW_PATH = os.path.join(_MATRIX_DIR, "runs", "closedloop", "law.json")
LEDGER_PATH = os.path.join(_MATRIX_DIR, "runs", "closedloop", "ifes.jsonl")

DEFAULT_INTERVAL = 30.0
MAX_Q_GROWTH_DROP = 50     # 背压累计丢这么多条就告警一条心跳

_lock = threading.Lock()
_thread = None
_stop_flag = threading.Event()
_log_f = None
_stats = {
    "rounds": 0, "worker_revives": 0, "paper_repairs": 0,
    "corrupt_quarantined": 0, "backlog_alerts": 0, "errors": 0,
    "started_at": 0.0, "last_round_ts": 0.0,
}
_last_dropped_seen = 0     # 背压基线（只报增量）


def _hlog(event, **kw):
    """心跳账目：jsonl 逐行（审计用）+ json 快照（人看一眼）。写失败静默。"""
    global _log_f
    try:
        with _lock:
            if _log_f is None:
                os.makedirs(RUN_DIR, exist_ok=True)
                _log_f = open(HEARTBEAT_PATH, "a", encoding="utf-8")
            rec = {"ts": time.time(), "event": event}
            rec.update(kw)
            _log_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            _log_f.flush()
            snap = dict(_stats)
            snap["last_event"] = event
            snap["last_event_ts"] = rec["ts"]
            tmp = HEARTBEAT_JSON + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snap, f, ensure_ascii=False, indent=1)
            os.replace(tmp, HEARTBEAT_JSON)
    except Exception:
        pass


def _json_ok(path, expect_keys=("rules",)):
    """JSON 健康：存在且可解析且含预期顶层键（不存在=还没建，不算病）。
    expect_keys 任一命中即健康（skill/law/paper 结构各异，2026-11-27 实查）。"""
    try:
        if not os.path.exists(path):
            return True, None, 0
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict) or not any(k in d for k in expect_keys):
            return False, "missing_keys:%s" % "/".join(expect_keys), \
                os.path.getsize(path)
        return True, None, os.path.getsize(path)
    except Exception as e:
        return False, str(e)[:80], (os.path.getsize(path)
                                    if os.path.exists(path) else -1)


def check_round():
    """单轮巡检：纸/worker/背压三查。返回本轮心跳 dict。

    【修复 2026-12-05】查序重排：纸健康修复先于 worker 复活。原序先复活
    worker，其装填审计（paper_backup.audit）与本地修复并发抢同一张坏纸
    （两条重建路径竞态，test_watchdog_bridge B3/B5 曾随机挂）；先修纸再
    装填，修复串行化，语义也更对（worker 不该往坏纸上装填）。
    """
    global _last_dropped_seen
    out = {"worker_alive": None, "worker_revived": False,
           "paper_ok": True, "paper_repaired": False,
           "quarantined": 0, "backlog_alert": False}
    with _stats_lock_local():
        _stats["rounds"] += 1
        _stats["last_round_ts"] = time.time()

    # ---- 查① 纸三件套健康（paper 坏→底片回放重建；skill/law 坏→隔离）----
    ok, why, size = _json_ok(PAPER_PATH, expect_keys=("rules",))
    out["paper_ok"] = ok
    if not ok:
        try:
            from paper import Paper
            if os.path.exists(LEDGER_PATH):
                p, n_learn, n_rev, n_res = Paper.rebuild_from_ledger(
                    LEDGER_PATH, PAPER_PATH)
                p.save()
                out["paper_repaired"] = True
                with _stats_lock_local():
                    _stats["paper_repairs"] += 1
                _hlog("paper_repair", learned=n_learn, revoked=n_rev,
                      restored=n_res, reason=why, size=size)
            else:
                # 无底片可回放：至少把坏文件隔离出来，让下次启动干净重开
                _quarantine(PAPER_PATH, why)
                out["quarantined"] += 1
                with _stats_lock_local():
                    _stats["corrupt_quarantined"] += 1
                _hlog("paper_quarantined", reason=why, size=size)
        except Exception as e:
            with _stats_lock_local():
                _stats["errors"] += 1
            _hlog("watch_error", where="paper_repair", err=str(e)[:100])
    for path, tag, keys in ((SKILL_PATH, "skills", ("skills",)),
                            (LAW_PATH, "law", ("pending", "judgments"))):
        ok2, why2, _sz = _json_ok(path, expect_keys=keys)
        if not ok2:
            try:
                _quarantine(path, why2)
                out["quarantined"] += 1
                with _stats_lock_local():
                    _stats["corrupt_quarantined"] += 1
                _hlog("corrupt_quarantine", tag=tag, reason=why2)
            except Exception as e:
                with _stats_lock_local():
                    _stats["errors"] += 1
                _hlog("watch_error", where="quarantine", err=str(e)[:100])

    # ---- 查② worker 线程活性（死了→重拉；_ensure_worker 幂等：活着则不动）----
    try:
        import autopilot_loop as al
        t = getattr(al, "_thread", None)
        alive = bool(t is not None and t.is_alive())
        out["worker_alive"] = alive
        if not alive:
            al._ensure_worker()
            t2 = getattr(al, "_thread", None)
            revived = bool(t2 is not None and t2.is_alive())
            out["worker_revived"] = revived
            with _stats_lock_local():
                _stats["worker_revives"] += 1
            _hlog("worker_revive", ok=revived)
    except ImportError:
        out["worker_alive"] = "closedloop_missing"
    except Exception as e:
        with _stats_lock_local():
            _stats["errors"] += 1
        _hlog("watch_error", where="worker_check", err=str(e)[:100])

    # ---- 查③ 背压丢弃告警（只报增量，不刷屏）----
    try:
        import autopilot_loop as al
        s = al.stats()
        d = s.get("dropped_full", 0)
        if d - _last_dropped_seen >= MAX_Q_GROWTH_DROP:
            out["backlog_alert"] = True
            with _stats_lock_local():
                _stats["backlog_alerts"] += 1
            _hlog("backlog_alert", dropped_total=d,
                  new_dropped=d - _last_dropped_seen)
        _last_dropped_seen = d
    except Exception:
        pass

    _hlog("round", **{k: out[k] for k in
                      ("worker_alive", "worker_revived", "paper_ok",
                       "paper_repaired", "quarantined", "backlog_alert")})
    return out


def _stats_lock_local():
    return _lock


def _quarantine(path, why):
    """坏文件隔离：改名 .corrupt.<ts>（不删——留证），下次启动干净重开。"""
    if not os.path.exists(path):
        return
    dst = path + ".corrupt.%d" % int(time.time())
    os.replace(path, dst)


def start(interval=DEFAULT_INTERVAL, daemon=True):
    """进程内常驻守护线程（server 启动时可选挂载）。返回 True=已启动/在跑。"""
    global _thread
    with _lock:
        if _thread is not None and _thread.is_alive():
            return True
        _stats["started_at"] = time.time()
        _stop_flag.clear()

        def _loop():
            _hlog("watchdog_start", interval=interval)
            while not _stop_flag.is_set():
                try:
                    check_round()
                except Exception as e:
                    with _lock:
                        _stats["errors"] += 1
                    _hlog("watch_error", where="loop", err=str(e)[:100])
                _stop_flag.wait(interval)
            _hlog("watchdog_stop")

        _thread = threading.Thread(target=_loop, name="matrix-watchdog",
                                   daemon=daemon)
        _thread.start()
        return True


def stop(timeout=5.0):
    global _thread
    _stop_flag.set()
    t = _thread
    if t is not None:
        t.join(timeout=timeout)
    _thread = None
    return True


def stats():
    with _lock:
        return dict(_stats)


if __name__ == "__main__":
    if "--once" in sys.argv:
        r = check_round()
        print(json.dumps(r, ensure_ascii=False, indent=1))
        print("stats:", json.dumps(stats(), ensure_ascii=False))
    elif "--loop" in sys.argv:
        iv = DEFAULT_INTERVAL
        for a in sys.argv:
            if a.isdigit():
                iv = float(a)
        start(interval=iv, daemon=False)
        print("watchdog looping every %ss; Ctrl+C to stop" % iv)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            stop()
    else:
        print(__doc__)
