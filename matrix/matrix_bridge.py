# -*- coding: utf-8 -*-
"""matrix_bridge.py —— 6.1.0 生产侧桥接层（第9步·闭环接线，charlie 2026-11-27）。

背景：6.1.0 server 的 api_dispatch_post.py 原来直接 import matrix/realtime.py
（裸奔直教：paper.learn 直上纸，无 G1 验证门、无 G2 回归防退化）。第12步
autopilot_loop（closedloop）把门控进化焊进常驻驱动器，生产对话应改走门控流：
    生产对话 → paired_submit（配对+质量门）→ G1 喂食验证门 → 教学（law 仲裁）
    → G2 单条回归 → 周期收口全量回归+自动回滚 → lazy flush 落盘 → 账目落档

设计（增益件身份，主流程健康优先）：
  1. 优先 autopilot_loop（门控流）；模块缺失/队列满/任何异常 → 自动降级回退
     realtime 兜底流（第11步已实测 19/19，保住"实时沉淀"底线）。
  2. 同一条消息只走一条流：门控流入队成功即返回，绝不双写。
  3. 永不抛异常、O(1) 返回，任何失败只记本模块账目，不影响主写入流程。
  4. 熔断器：门控流连续 N 次异常/拒绝（非业务拒绝）则本进程内短路直达
     realtime，不再反复撞墙（半开探测：冷却 60s 后重试门控流）。

文件布局：6.2.0/matrix/matrix_bridge.py（与 autopilot_loop/realtime 同仓同目录；
6.1.0 server 门禁 R1 禁止 server/ 白名单外新增 .py，钩子经 sys.path 注入跨版本 import）。
账目：matrix/runs/bridge/bridge_log.jsonl（降级/熔断事件逐条可审计）。
"""
import json
import os
import sys
import threading
import time

_BRIDGE_DIR = os.path.dirname(os.path.abspath(__file__))
_MATRIX_DIR = os.path.abspath(os.path.join(_BRIDGE_DIR, "..", "..", "matrix"))
if _MATRIX_DIR not in sys.path:
    sys.path.insert(0, _MATRIX_DIR)

RUN_DIR = os.path.join(_MATRIX_DIR, "runs", "bridge")
LOG_PATH = os.path.join(RUN_DIR, "bridge_log.jsonl")

_LOCK = threading.Lock()
_LOG_F = None
_fuse_open = False          # 熔断器：True=短路直达 realtime
_fuse_opened_at = 0.0
_fuse_streak = 0
FUSE_THRESHOLD = 3          # 连续 3 次非业务失败 → 熔断
FUSE_COOLDOWN = 60.0        # 熔断 60s 后半开重试

# bridge 自身账目（不与 closedloop 混账）
_stats = {
    "enqueued_gated": 0,      # 门控流入队成功
    "enqueued_fallback": 0,   # 降级 realtime 兜底
    "user_recorded": 0,       # user 消息已记问法
    "fallback_dropped": 0,    # 兜底也失败（背压等）
    "fuse_trips": 0,          # 熔断次数
    "fuse_half_open": 0,      # 半开重试次数
    "gated_g1_reject": 0,     # 门控流业务性拒绝（正常进化行为）
    "errors": 0,
    "last_event_ts": 0.0,
    "last_fuse_ts": 0.0,
}
_stats_lock = threading.Lock()


def _bump(key, n=1):
    with _stats_lock:
        _stats[key] = _stats.get(key, 0) + n


def stats():
    with _stats_lock:
        d = dict(_stats)
    d["fuse_open"] = _fuse_open
    return d


def _log(event, **kw):
    """桥账目逐行落档（append-only，写失败静默——账目服务于审计非主流程）。"""
    global _LOG_F
    try:
        with _LOCK:
            if _LOG_F is None:
                os.makedirs(RUN_DIR, exist_ok=True)
                _LOG_F = open(LOG_PATH, "a", encoding="utf-8")
            rec = {"ts": time.time(), "event": event}
            rec.update(kw)
            _LOG_F.write(json.dumps(rec, ensure_ascii=False) + "\n")
            _LOG_F.flush()
    except Exception:
        pass


def _note_gate_verdict(verdict):
    """门控流的业务性拒绝（g1_reject/blacklist 等）是正常进化行为，记账不熔断。"""
    if verdict in ("g1_reject", "blacklisted", "pending"):
        _bump("gated_g1_reject")


def _try_gated(sid, role, content, ts):
    """门控流：经 autopilot_loop.paired_submit 入队。返回 (True, verdict_or_None) 表示已接手；
    (False, reason) 表示门控流不可用应降级。业务性拒绝也算"已接手"（闭环已管）。"""
    global _fuse_open, _fuse_opened_at, _fuse_streak
    try:
        import autopilot_loop as al
        # 半开探测：熔断冷却期满，试一次门控流
        if _fuse_open and (time.time() - _fuse_opened_at) >= FUSE_COOLDOWN:
            _fuse_open = False
            _fuse_streak = 0
            _bump("fuse_half_open")
            _log("fuse_half_open")
        if _fuse_open:
            return False, "fuse_open"
        ok = al.paired_submit(sid, role, content, ts=ts)
        if ok:
            with _fuse_streak_lock():
                _fuse_streak = 0
            return True, None
        # ok=False：业务拒绝（未配对/隐私/噪声/背压）vs 结构性失败难分辨——
        # 看 stats 落差最稳：errors 涨=结构性；其余=业务拒绝。
        s = al.stats()
        if s.get("errors", 0) > _last_gate_errors[0]:
            _last_gate_errors[0] = s.get("errors", 0)
            with _fuse_streak_lock():
                _fuse_streak += 1
                if _fuse_streak >= FUSE_THRESHOLD:
                    _fuse_open = True
                    _fuse_opened_at = time.time()
                    _bump("fuse_trips")
                    _log("fuse_trip", streak=_fuse_streak)
                    _fuse_streak = 0
            return False, "gate_struct_error"
        _note_gate_verdict(None)
        return True, "rejected_by_gate"   # 闭环已接手并做了业务决策
    except ImportError:
        return False, "module_missing"
    except Exception as e:
        with _fuse_streak_lock():
            _fuse_streak += 1
            if _fuse_streak >= FUSE_THRESHOLD:
                _fuse_open = True
                _fuse_opened_at = time.time()
                _bump("fuse_trips")
                _log("fuse_trip", err=str(e)[:120])
                _fuse_streak = 0
        return False, "exc:%s" % str(e)[:80]


# streak 锁：熔断计数器自身的并发保护
_fuse_lock = threading.Lock()


def _fuse_streak_lock():
    return _fuse_lock


_last_gate_errors = [0]   # 门控流 errors 探针基线（进程内）


# ---- 看门狗接线（2026-12-05）：watchdog.py 自建成起无任何生产调用方，
# 自愈三盲区（worker 停摆/纸损坏/背压）从未被巡检。在生产唯一入口首跳
# 惰性挂载常驻线程；拉起失败只损失自愈不影响闭环（桥纪律），留账可查。----
_wd_wired = False


def _ensure_watchdog():
    """惰性拉起 watchdog 常驻线程。幂等 O(1)，永不抛出。"""
    global _wd_wired
    if _wd_wired:
        return
    try:
        import watchdog as _wd
        _wd_wired = bool(_wd.start())
        if _wd_wired:
            _log("watchdog_wired")
    except (ImportError, OSError, RuntimeError, AttributeError) as _we:
        _log("watchdog_wire_fail", err=str(_we)[:80])


# ---- G3 公民化：对话窗=公民（私纸+底片+关系边），旁路学习不碰公共纸 ----
_CZ_Q = {}               # sid -> 最近用户问法（公民层自配对，与门控流互不干扰）
_CZ_Q_LOCK = threading.Lock()


def _citizen_pair(sid, role, content, ts):
    """公民层配对：user 记问法，assistant 配对后旁路上私纸。永不抛异常。"""
    try:
        import citizen as cz
        if role == "user":
            with _CZ_Q_LOCK:
                _CZ_Q[sid] = str(content)[:3000]
            return
        with _CZ_Q_LOCK:
            q = _CZ_Q.pop(sid, None)
        if not q:
            return
        # 噪声门：协作协议/系统注入类不进公民私纸（与 realtime 同口径）
        if q[:12].startswith(("collab_", "【协作协议", "【本对话最早",
                              "（协作派单")) or "耳令牌" in q[:40]:
            return
        cz.citizen_learn(sid, q, content, source="chat_live")
        cz.citizen_flush()   # 内部 5s 节流，O(1) 空转
    except Exception:
        pass


def paired_submit(session_id, role, content, ts=None):
    """生产唯一入口（api_dispatch_post.py 挂接点调用）。同一条消息只走一条流。"""
    try:
        _ensure_watchdog()   # 首跳惰性挂载看门狗（自愈三盲区，见函数注）
        sid = str(session_id or "")
        r_role = str(role or "user")
        content = str(content or "")
        if not content.strip():
            return False
        _citizen_pair(sid, r_role, content, ts)   # 公民层旁路（零阻塞）
        if r_role == "user":
            _bump("user_recorded")
        handed, why = _try_gated(sid, r_role, content, ts)
        if handed:
            _bump("enqueued_gated")
            with _stats_lock:
                _stats["last_event_ts"] = time.time()
            return True
        # ---- 降级：realtime 兜底流（裸奔但保住实时沉淀底线）----
        try:
            import realtime as rt
            ok2 = rt.paired_submit(sid, r_role, content, ts=ts)
            if ok2:
                _bump("enqueued_fallback")
            else:
                _bump("fallback_dropped")
            _log("fallback", why=why, ok=bool(ok2), role=r_role)
            with _stats_lock:
                _stats["last_event_ts"] = time.time()
            return bool(ok2)
        except ImportError:
            _bump("fallback_dropped")
            _log("fallback_unavailable", why=why)
            return False
        except Exception as e:
            _bump("fallback_dropped")
            _log("fallback_exc", why=why, err=str(e)[:120])
            return False
    except Exception:
        _bump("errors")
        return False


# 兼容别名（server 旧钩子语义不变）
submit = paired_submit
