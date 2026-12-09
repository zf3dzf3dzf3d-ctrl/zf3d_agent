# -*- coding: utf-8 -*-
"""Matrix 实时沉淀桥（realtime bridge）：生产对话 → 矩阵母体纸，事件驱动。

用户令（2026-11-27）：能力应实时产生，不是定时器——保存在每时每刻与机器的
对话之中。生产 server 每落一条 chat_history 消息（user/assistant），commit 后
把 (q, a) 压入本模块进程内队列，后台单写者线程立即 learn_full 上纸：
  - Paper.learn（规则表，即时内存生效；deferred save + 周期 flush 落盘）
  - SkillLib.add_entity（技能库实体，命中变体问法）
- 非定时器：事件驱动，消息到达即处理，无轮询扫描历史。
- 主流程零阻塞：enqueue O(1)，本模块对外永不抛异常；写纸全在后台线程。
- 幂等：同一 trigger_key 重复 learn 只覆盖更新（Paper.learn 语义），
  夜间兜底巡检 added=0 即「实时化生效」的审计证据。
- paper.py save() 已原子写（tmp+fsync+os.replace+占用重试），不怕并发截断。

文件布局（与 v2_feed_c2 同代沙箱，独立目录持续增长）：
  matrix/runs/realtime/  paper.json / skills.json / ifes.jsonl / realtime_log.jsonl
"""
import json
import os
import queue
import re
import sys
import threading
import time

_MATRIX_DIR = os.path.dirname(os.path.abspath(__file__))
RUN_DIR = os.path.join(_MATRIX_DIR, "runs", "realtime")
PAPER_PATH = os.path.join(RUN_DIR, "paper.json")
SKILL_PATH = os.path.join(RUN_DIR, "skills.json")
LEDGER_PATH = os.path.join(RUN_DIR, "ifes.jsonl")
LOG_PATH = os.path.join(RUN_DIR, "realtime_log.jsonl")

_IDLE_FLUSH_SECONDS = 5.0    # 队列空闲时每 5s flush 一次（保底落盘节奏）
_BUSY_FLUSH_SECONDS = 30.0   # 有事件流量时的周期 flush 间隔
_MAX_Q = 3000                # 问题截断保护
_MAX_A = 8000                # 答案截断保护
_MIN_A_LEN = 2               # 短于 2 字符的答案不上纸（噪音）

_q = queue.Queue(maxsize=20000)
_paper = None
_skill = None
_thread = None
_last_flush = [0.0]
_lock = threading.Lock()
_stats_lock = threading.Lock()
_stats = {
    "enqueued": 0, "dropped_full": 0, "learned_added": 0, "learned_updated": 0,
    "entities": 0, "skipped_no_answer": 0, "skipped_privacy": 0, "errors": 0,
    "flushes": 0, "started_at": 0, "last_event_ts": 0, "last_learn_ts": 0,
}

# 隐私门：与 ingest_v2 同口径——身份证/手机号/邮箱/密钥类内容不入纸
_PRIV = re.compile(
    r"\b\d{17}[\dXx]\b|\b1[3-9]\d{9}\b|[\w.+-]+@[\w-]+\.[\w.]+|"
    r"(sk-|api[_-]?key|token|password|secret|Bearer\s)[^\s]{6,}", re.I)


def _bump(key, n=1):
    with _stats_lock:
        _stats[key] += n


def stats():
    """只读快照：账本/状态自省用。"""
    with _stats_lock:
        d = dict(_stats)
    d["queue_depth"] = _q.qsize()
    d["paper_size"] = _paper.size() if _paper is not None else None
    d["worker_alive"] = bool(_thread and _thread.is_alive())
    return d


def submit(q, a, session_id="", source="chat_live", ts=None):
    """生产入口：enqueue 一对问答，永不阻塞主流程、永不抛异常。

    q=用户问法，a=机器最终应答（None/空=跳过）。ts 缺省取当前时间。
    """
    try:
        if a is None or not str(a).strip():
            _bump("skipped_no_answer")
            return False
        q = str(q or "").strip()[:_MAX_Q]
        a = str(a).strip()[:_MAX_A]
        if len(a) < _MIN_A_LEN:
            _bump("skipped_no_answer")
            return False
        if _PRIV.search(q) or _PRIV.search(a):
            _bump("skipped_privacy")
            try:
                _append_log({"ts": time.time(), "event": "privacy_skip",
                             "session": str(session_id)[:80]})
            except Exception:
                pass
            return False
        _ensure_worker()
        _q.put_nowait((q, a, str(session_id)[:80], float(ts or time.time()),
                       str(source)[:40]))
        _bump("enqueued")
        with _stats_lock:
            _stats["last_event_ts"] = time.time()
        return True
    except queue.Full:
        _bump("dropped_full")   # 背压丢弃：纸的健康优先于单条内容
        return False
    except Exception:
        _bump("errors")
        return False


def flush(timeout=10.0):
    """手动冲刷：等队列清空并强制落盘（测试/收尾用）。"""
    try:
        _ensure_worker()
        deadline = time.time() + timeout
        while time.time() < deadline:
            if _q.empty():
                break
            time.sleep(0.05)
        _maybe_flush(force=True)
        return _q.empty()   # True=队列已清空
    except Exception:
        return False


def stop(timeout=10.0):
    """停机哨兵：排空队列→flush→线程退出（server 关停时可选调用）。"""
    global _thread
    try:
        if _thread is None:
            return True
        _q.put_nowait(None)
        _thread.join(timeout=timeout)
        ok = not _thread.is_alive()
        _thread = None
        return ok
    except Exception:
        return False


def _append_log(obj):
    line = json.dumps(obj, ensure_ascii=False) + "\n"
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line)


def _learn_one(q, a, sid, ts, src):
    global _paper, _skill
    if _paper is None or _skill is None:
        return
    r = _paper.learn(q, a, source=src or "chat_live")
    if r == "added":
        _bump("learned_added")
    elif r == "updated":
        _bump("learned_updated")
    ent = False
    if r in ("added", "updated"):
        try:
            ent = _skill.add_entity(q, a, source=src or "chat_live")
            if ent:
                _bump("entities")
        except Exception:
            pass
    with _stats_lock:
        _stats["last_learn_ts"] = time.time()
    try:
        _append_log({"ts": ts, "event": "learn", "verdict": r, "entity": ent,
                     "q": q[:120], "a_len": len(a), "session": sid, "source": src})
    except Exception:
        pass


# ---- 会话配对通道：user/assistant 分条到达，按 session 配对后过质量门上纸 ----
_recent_q = {}          # session_id -> 最近用户问法
_recent_q_lock = threading.Lock()
_RECENT_TTL = 3600.0    # 1 小时内未配对成功的问法过期
_stats["gate_skip_question"] = 0
_stats["gate_skip_answer"] = 0
_stats["gate_skip_noise"] = 0
_stats["paired"] = 0


def paired_submit(session_id, role, content, ts=None):
    """生产挂接入口：server 每落一条 chat_history 消息调一次。

    role=user：仅记住最近问法（不上纸，等答案配对）。
    role=assistant：与最近问法配对 → ingest_v2 同口径质量门 → submit 上纸。
    永不抛异常、不阻塞主流程。
    """
    try:
        sid = str(session_id or "")
        content = str(content or "").strip()
        if not content:
            _bump("skipped_no_answer")
            return False
        now = time.time()
        if role == "user":
            with _recent_q_lock:
                _recent_q[sid] = {"q": content[:_MAX_Q], "ts": now}
                # 顺手清理过期问法，防 dict 无界增长
                dead = [k for k, v in _recent_q.items()
                        if now - v["ts"] > _RECENT_TTL]
                for k in dead:
                    _recent_q.pop(k, None)
            return True
        if role != "assistant":
            return False
        with _recent_q_lock:
            rec = _recent_q.pop(sid, None)
        if not rec:
            return False    # 无问法可配对（如工具续写段），静默跳过
        q = rec["q"]
        _bump("paired")
        # 质量门：与 ingest_v2 回填器同口径（隐私/问法启发/答案清洗/噪声）
        try:
            from ingest_v2 import privacy_hit, looks_like_question, clean_answer
        except Exception:
            privacy_hit = lambda t: bool(_PRIV.search(t or ""))
            looks_like_question = lambda q_: len((q_ or "").strip()) >= 2
            clean_answer = lambda a_: (a_ or "").strip() or None
        if privacy_hit(q) or privacy_hit(content):
            _bump("skipped_privacy")
            _append_log({"ts": ts or now, "event": "privacy_skip",
                         "session": sid[:80]})
            return False
        if not looks_like_question(q):
            _bump("gate_skip_question")
            return False
        if q[:12].startswith(("collab_", "【协作协议", "【本对话最早",
                              "（协作派单")) or "耳令牌" in q[:40]:
            _bump("gate_skip_noise")
            return False
        a2 = clean_answer(content)
        if not a2:
            _bump("gate_skip_answer")
            return False
        return submit(q, a2, session_id=sid, source="chat_live", ts=ts)
    except Exception:
        _bump("errors")
        return False


def _maybe_flush(force=False):
    global _paper, _skill
    try:
        now = time.time()
        idle_due = now - _last_flush[0] >= _IDLE_FLUSH_SECONDS
        if not force and not idle_due:
            return
        if _paper is not None:
            _paper.flush()
        if _skill is not None:
            try:
                _skill.save()
            except Exception:
                pass
        _last_flush[0] = now
        _bump("flushes")
    except Exception:
        _bump("errors")


def _ensure_worker():
    """懒启动单写者线程（double-checked locking）。"""
    global _thread
    if _thread is not None and _thread.is_alive():
        return
    with _lock:
        if _thread is not None and _thread.is_alive():
            return
        os.makedirs(RUN_DIR, exist_ok=True)
        t = threading.Thread(target=_worker_main, name="matrix-realtime",
                             daemon=True)
        _thread = t
        t.start()


def _load_matrix_modules():
    """把 matrix 目录加入 sys.path 后导入 Paper/SkillLib。"""
    if _MATRIX_DIR not in sys.path:
        sys.path.insert(0, _MATRIX_DIR)
    from paper import Paper            # noqa: E402  (path 已注入)
    from skill_lib import SkillLib     # noqa: E402
    return Paper, SkillLib


def _worker_main():
    global _paper, _skill
    try:
        Paper, SkillLib = _load_matrix_modules()
        _paper = Paper(PAPER_PATH, ledger=LEDGER_PATH, defer_save=True)
        _skill = SkillLib(SKILL_PATH)
        with _stats_lock:
            _stats["started_at"] = time.time()
        _last_flush[0] = time.time()
        try:
            _append_log({"ts": time.time(), "event": "worker_start",
                         "run_dir": RUN_DIR})
        except Exception:
            pass
    except Exception:
        _bump("errors")
        return  # 导入/初始化失败：线程退出，submit 侧继续吞异常不影响主流程
    while True:
        try:
            item = _q.get(timeout=_IDLE_FLUSH_SECONDS)
        except queue.Empty:
            _maybe_flush()
            continue
        if item is None:            # 停机哨兵
            _maybe_flush(force=True)
            break
        q, a, sid, ts, src = item
        try:
            _learn_one(q, a, sid, ts, src)
        except Exception:
            _bump("errors")
        finally:
            try:
                _q.task_done()
            except Exception:
                pass
        if time.time() - _last_flush[0] >= _BUSY_FLUSH_SECONDS:
            _maybe_flush()
