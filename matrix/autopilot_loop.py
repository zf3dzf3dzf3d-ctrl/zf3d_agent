# -*- coding: utf-8 -*-
"""全自动进化闭环·常驻驱动器（closedloop，第12步）。

用户令（2026-11-27）：「必须提高全部的进化速度，全自动化」+「三人继续合作干」。
第10步 autopilot 实证了门控进化（G1验证→教学→G2回归→自动回滚，v2 PASS，
p95=0.131ms），但它靠人工喂实验批次；第11步 realtime 桥接通了生产对话，
但其 _learn_one 是**裸奔直教**（paper.learn 直上纸，无 G1 门、无回归防退化）。
本模块把两者焊死成一条 7×24 闭环：

    生产对话 → paired_submit（配对+质量门）→ G1 喂食验证门 → 教学（law 仲裁）
    → G2 单条回归 → 周期收口全量回归+自动回滚 → lazy flush 落盘 → 账目落档

三道门全数继承 autopilot（G1 变体抽考对照真值表 / G2 抽查池回归+法4划线 /
law 悬挂冲突答案），另加闭环自增强：
  · 真值表生长：feed 过门且回归无误的事实自动加入 facts——G1/G2 从此对
    新知识也生效（bank 不再只是初始 30 条，母体吃到哪护到哪）。
诚实边界：
  · G1/G2 对照真值表，bank 外的一次性问答过 G1 冷启动准入、由周期回归盯防；
  · 本模块零 LLM：变体=剥壳重穿模板（同 autopilot），换真 LLM 只改一处；
  · server 侧接线为低侵入钩子：import 失败/任何异常静默降级，主流程零阻塞。

文件布局：matrix/runs/closedloop/  paper.json / skills.json / law.json /
ifes.jsonl / loop_log.jsonl（账目逐事件可审计）。
"""
import json
import os
import queue
import sys
import threading
import time

_MATRIX_DIR = os.path.dirname(os.path.abspath(__file__))
if _MATRIX_DIR not in sys.path:
    sys.path.insert(0, _MATRIX_DIR)

RUN_DIR = os.path.join(_MATRIX_DIR, "runs", "closedloop")
PAPER_PATH = os.path.join(RUN_DIR, "paper.json")
SKILL_PATH = os.path.join(RUN_DIR, "skills.json")
LAW_PATH = os.path.join(RUN_DIR, "law.json")
LEDGER_PATH = os.path.join(RUN_DIR, "ifes.jsonl")
LOG_PATH = os.path.join(RUN_DIR, "loop_log.jsonl")
BANK_PATH = os.path.join(_MATRIX_DIR, "qa_bank.json")   # 初始真值表（可自增强）

_MAX_Q = 3000
_MAX_A = 8000
CYCLE_MAX_FACTS = 32      # 周期上限：攒满即收口（全量回归+落盘）
WORKER_JOIN_TIMEOUT = 10.0
FORGET_WINDOW = (2, 5)    # 夜间遗忘窗口 [2,5) 点：遗忘=每晚最后一道工序（三永不·永不丢失③）
FORGET_REPORT_DIR = os.path.join(RUN_DIR, "forget")   # 遗忘报告落盘目录（含被划线 key 清单，供审计/复活）
BACKUP_DIR = os.path.join(RUN_DIR, "backup")          # 纸快照目录（三永不·永不丢失①②：L3 变更快照）

_q = queue.Queue(maxsize=20000)
_lock = threading.Lock()
_thread = None
_auto = None              # Autopilot 实例（worker 线程内初始化）
_stats_lock = threading.Lock()
_stats = {
    "enqueued": 0, "paired": 0, "dropped_full": 0,
    "taught": 0, "g1_reject": 0, "law_pending": 0, "blacklisted": 0,
    "g2_rollback": 0, "cycles": 0, "flushes": 0, "errors": 0,
    "gate_skip_question": 0, "gate_skip_answer": 0, "gate_skip_noise": 0,
    "skipped_privacy": 0, "skipped_no_answer": 0, "skipped_no_pair": 0,
    "facts_grown": 0, "watch_grown": 0,
    "started_at": 0, "last_event_ts": 0, "last_learn_ts": 0, "last_cycle_ts": 0,
    "paper_backup_n": 0, "last_backup_ts": 0,
}

# ---- 会话配对（与 realtime 同构）：user 记问法，assistant 配对上纸 ----
_recent_q = {}
_recent_q_lock = threading.Lock()
_RECENT_TTL = 3600.0


def _ensure_worker():
    """惰性启动单写者 worker 线程（首次有真内容入队时拉起）。"""
    global _thread
    with _lock:
        if _thread is None or not _thread.is_alive():
            _thread = threading.Thread(
                target=_worker_main, name="closedloop-worker", daemon=True)
            _thread.start()


def _bump(key, n=1):
    with _stats_lock:
        _stats[key] = _stats.get(key, 0) + n


def stats():
    """只读快照：账本/引擎账目自省。"""
    with _stats_lock:
        d = dict(_stats)
    if _auto is not None:
        try:
            d["engine"] = _auto.snapshot()
        except Exception:
            pass
    return d


def _append_log(obj):
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(obj, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ================= 生产挂接入口（server 侧只调这两个） =================

def paired_submit(session_id, role, content, ts=None):
    """server 每落一条对话消息调一次（user 记问法 / assistant 配对进闭环）。

    永不抛异常、O(1) 入队、永不阻塞主流程——主流程健康优先于单条内容。
    """
    try:
        t0 = time.perf_counter()
        sid = str(session_id or "")
        content = str(content or "").strip()
        if not content:
            _bump("skipped_no_answer")
            return False
        now = time.time()
        if role == "user":
            with _recent_q_lock:
                _recent_q[sid] = {"q": content[:_MAX_Q], "ts": now}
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
            _bump("skipped_no_pair")    # 无问法可配对（重复通道/续写段），静默跳过
            return False
        q = rec["q"]
        _bump("paired")
        t_hook = time.perf_counter()
        # 质量门：与 ingest_v2/realtime 同口径（隐私/问法启发/噪声）
        try:
            from ingest_v2 import privacy_hit, looks_like_question, clean_answer
        except Exception:
            import re as _re
            _PRIV = _re.compile(
                r"\b\d{17}[\dXx]\b|\b1[3-9]\d{9}\b|[\w.+-]+@[\w-]+\.[\w.]+|"
                r"(sk-|api[_-]?key|token|password|secret|Bearer\s)[^\s]{6,}", _re.I)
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
        # 【止损 2026-12-05】关窗告别/纯口头确认不上纸：这类内容零知识价值，
        # 且每个窗口各配对各答一遍，重教即换答案——曾是 G2 旁观表冤案的
        # 主要燃料，还持续污染技能实体索引。判据刻意保守（只拦确定废料，
        # 见 _is_chat_noise），真问题不受影响；存量废料由夜间遗忘冷划线
        # 自然清退，无需一次性清洗。
        if _is_chat_noise(q):
            _bump("gate_skip_noise")
            _append_log({"ts": ts or now, "event": "noise_skip",
                         "session": sid[:80], "q": q[:60]})
            return False
        a2 = clean_answer(content)
        if not a2:
            _bump("gate_skip_answer")
            return False
        _ensure_worker()
        hook_us = round((time.perf_counter() - t_hook) * 1e6, 1)
        _q.put_nowait((q[:_MAX_Q], a2[:_MAX_A], sid[:80],
                       float(ts or now), "chat_live", hook_us))
        _bump("enqueued")
        with _stats_lock:
            _stats["last_event_ts"] = time.time()
        return True
    except queue.Full:
        _bump("dropped_full")   # 背压丢弃
        return False
    except Exception:
        _bump("errors")
        return False


# 兼容别名：server 已按 realtime.paired_submit 语义挂的钩子无需改动
submit = paired_submit


# ---- 关窗告别/纯口头确认判据（2026-12-05，刻意保守）----
# 只拦「确定零知识」的模式：告别类必须带明确的把你关闭/我要关闭意图词，
# 带保存/记录的关窗话必须指明关的就是对话框本身——
# 「服务关闭时如何保存状态」这类真技术问法不含这些词，不会误杀。
_NOISE_EXACT = {"继续", "好的", "好", "好的。", "好。", "收到", "OK", "Ok", "ok",
                "嗯", "嗯嗯", "行", "可以", "谢谢", "辛苦了", "去吧", "去做吧",
                "辛苦了。", "再见"}


def _is_chat_noise(q):
    """关窗告别/纯口头确认判据。返回 True=不上纸（底片照记 noise_skip）。"""
    if q in _NOISE_EXACT:
        return True
    if ("把你关闭" in q or "把你关了" in q or "把你关掉" in q
            or "我要关闭" in q or "我要关掉" in q or "我要下线" in q
            or "我要下了" in q or "收工了" in q or "下班了" in q):
        return True
    return (("关闭这个对话" in q or "关闭对话框" in q or "关闭这个窗口" in q
             or "关掉这个对话" in q)
            and ("保存" in q or "记忆" in q or "记录" in q))


def flush(timeout=10.0):
    """手动冲刷：等队列清空→强制周期收口（全量回归+落盘）。测试/收尾用。"""
    try:
        _ensure_worker()
        deadline = time.time() + timeout
        while time.time() < deadline:
            if _q.empty():
                break
            time.sleep(0.05)
        _cycle_close(force=True)
        return _q.empty()
    except Exception:
        return False


def stop(timeout=10.0):
    """停机哨兵：排空队列→收口落盘→线程退出（server 关停时可选调用）。"""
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


# ================= worker：单写者线程，门控进化 + 周期收口 =================

def _cycle_close(force=False):
    """周期收口：全量回归（错→自动回滚）+ lazy flush 落盘 + 账目落档。

    返回本周期账目 dict；无可回收的周期（无新教学）时返回 None。
    二次收口（flush 已恢复 save 后）走直存分支，保证 stop 前最后一批不丢。
    异常时恢复 save 状态并返回 None（线程不死、账目不脏）。
    """
    global _auto
    if _auto is None:
        return None
    first_time = getattr(_auto, "_orig_saves", None) is not None
    if not first_time and not force:
        return None     # 已 flush 过且非强制：空周期不重复落盘
    try:
        # 【修复 2026-12-05】旁观表结构是 {归一化问法: (原始问法, 答案)}，
        # 原来误传 .items()（每项是 (nq, (q, a))），regress 按 (q, a) 解包后
        # a 拿到二元组，与纸答案比较恒不等——正确知识被批量误判退化划线
        # （线上 11 条冤案实证）。取 .values() 才符合 regress 的 [(q, a)] 契约。
        bad = _auto.regress(pairs=list(getattr(_auto, "_watch", {}).values()))
        for b in bad:   # 真退化的旁观对移出 watch（黑名单路径接管）；bad 元素是
                        # (原始问法, 期望, 纸答)，键须归一化后才能对上 watch
            _auto._watch.pop(_normq(b[0]), None)
        if first_time:
            _auto.flush()               # 恢复三件套 save 并一次性落盘
        else:
            _auto.paper.save()          # 二次收口：save 已恢复，直接落盘
            _auto.skill.save()
            _auto.law.save()
        try:    # 纸变更快照（三永不·永不丢失①·第15步）：落盘后拍一份，sha1 去重滚动保留；增益件失败不影响收口
            import paper_backup as _pb
            if _pb.snapshot(_auto.paper.path, BACKUP_DIR):
                with _stats_lock:
                    _stats["paper_backup_n"] = _stats.get("paper_backup_n", 0) + 1
                    _stats["last_backup_ts"] = time.time()
        except Exception:
            pass
        acct = _auto.snapshot()
        with _stats_lock:
            _stats["g2_rollback"] += len(bad)
            _stats["cycles"] += 1       # 闭环自计数（引擎 cycles 只在 cycle() 递增）
            _stats["flushes"] += 1
            _stats["last_cycle_ts"] = time.time()
        _append_log({"ts": time.time(), "event": "cycle_close",
                     "rollback": [[b[0][:80], b[2][:80]] for b in bad],
                     "acct": acct})
        return {"cycle_end_regress": bad, "acct": acct}
    except Exception:
        try:    # 异常安全：save 钩子状态复位，下次收口可恢复
            if getattr(_auto, "_orig_saves", None) is not None:
                _auto.paper.save = _auto._orig_saves[0]
                _auto.skill.save = _auto._orig_saves[1]
                _auto.law.save = _auto._orig_saves[2]
                _auto._orig_saves = None
        except Exception:
            pass
        _bump("errors")
        return None


def _feed_one(q, a, sid, ts, src, hook_us=None):
    """单条喂食：G1 验证门→教学（law 仲裁）→G2 单条回归→旁观表登记。"""
    if _auto.teach_fails.get(_normq(q), 0) >= 2:   # 黑名单门（同 autopilot）
        return {"verdict": "blacklisted"}
    r = _auto.feed(q, a, source=src)
    verdict = r.get("verdict")
    if verdict == "taught":
        _bump("taught")
        with _stats_lock:
            _stats["last_learn_ts"] = time.time()
        nq = _normq(q)
        if nq not in _auto.facts and nq in _auto.verified:
            # 旁观表（watch）：真值表外新知识的回归对照——只盯防，不当真值；
            # 毒答案冷启动上纸后 G2 仍可用原始应答对照→发现即回滚。
            _auto._watch[nq] = (q, a)
            _bump("watch_grown")
        return r
    if verdict == "g1_reject":
        _bump("g1_reject")
    elif verdict == "blacklisted":
        _bump("blacklisted")
    return r


def _normq(q):
    from autopilot import _norm
    return _norm(q)


def _maybe_night_distill():
    """夜间精华提取工序（三永不·永不丢失①全自动接入，20261128 alpha）。

    设计：worker 空闲分支调用；夜间窗口 [2,5) 点且当日未跑过才执行，
    跑一次记一天（_distill_day）。精华=distill.distill 只读纸的**无损投影**：
    纸一个字不动，只产精华册 runs/closedloop/distill/distill.json
    （活跃知识按价值分排序 top20 + 源分布 + 母体数字画像）。
    排列在遗忘工序**之前**：先取景再划线——精华册记录的是当晚遗忘前
    纸的全貌（与「兜底不得复活当晚遗忘」纪律同向，投影只读无此问题，
    次序纯为画像语义完整）。异常全吞（增益件纪律：失败只记账不影响闭环）。
    """
    global _distill_day
    now = time.localtime()
    if not (FORGET_WINDOW[0] <= now.tm_hour < FORGET_WINDOW[1]):
        return
    today = time.strftime("%Y%m%d", now)
    if _distill_day == today:
        return                  # 每日一次：今天跑过就不再跑
    try:
        if _auto is None:
            return
        from distill import distill
        rep = distill(now=time.time())
        _distill_day = today    # 成功才记账（失败次日窗口内重试）
        _append_log({"ts": time.time(), "event": "night_distill",
                     "active": rep["active_n"], "paper_n": rep["paper_n"],
                     "top1": rep["top"][0]["q"] if rep["top"] else ""})
        with _stats_lock:
            _stats["night_distills"] = _stats.get("night_distills", 0) + 1
            _stats["last_distill_ts"] = time.time()
    except Exception:
        _bump("errors")         # 精华提取属增益工序：失败只记账，不影响闭环


def _maybe_night_forget():
    """夜间遗忘工序（三永不·永不丢失③全自动接入，20261128 alpha）。

    设计：worker 空闲分支（queue.Empty）调用；夜间窗口 [2,5) 点且当日未跑过
    才执行，跑一次记一天（_forget_day）。遗忘=forget.optimize 划线 revoke
    （纸只划线不撕页，restore 可复活，报告落 runs/closedloop/forget/ 审计）。
    位置在 _cycle_close 之后=每晚最后一道工序（README 夜循环重排纪律：
    兜底不得复活当晚遗忘；本工序纯划线，与该纪律同向）。
    异常全吞（增益件纪律：遗忘失败不影响闭环主流程，账目照记）。
    """
    global _forget_day
    now = time.localtime()
    if not (FORGET_WINDOW[0] <= now.tm_hour < FORGET_WINDOW[1]):
        return
    today = time.strftime("%Y%m%d", now)
    if _forget_day == today:
        return                  # 每日一次：今天跑过就不再跑
    try:
        if _auto is None:
            return
        from forget import optimize
        rep = optimize(_auto.paper, report_dir=FORGET_REPORT_DIR)
        _forget_day = today     # 成功才记账（失败次日窗口内重试）
        rep["event"] = "night_forget"
        _append_log({"ts": time.time(), "event": "night_forget",
                     "active": rep["active"], "budget": rep["budget"],
                     "revoked_n": rep["revoked_n"],
                     "protected_hits": rep["protected_hits"],
                     "protected_fresh": rep["protected_fresh"]})
        with _stats_lock:
            _stats["night_forgets"] = _stats.get("night_forgets", 0) + 1
            _stats["last_forget_ts"] = time.time()
    except Exception:
        _bump("errors")         # 遗忘属增益工序：失败只记账，不影响闭环


_FORGET_DAY_LOCK = threading.Lock()
_forget_day = None
_DISTILL_DAY_LOCK = threading.Lock()
_distill_day = None


def _worker_main():
    global _auto
    try:
        from autopilot import Autopilot
        from ifes import IFES
        from paper import Paper
        from rule_law import RuleLaw
        from skill_lib import SkillLib
        os.makedirs(RUN_DIR, exist_ok=True)
        # 装填审计+自愈（三永不·永不丢失②·第15步）：纸健康只报告；损坏则
        # ledger 重放重建（最后真相）→ 快照兜底 → dead 落账报警。全程增益件，
        # 任何异常不阻塞闭环启动。
        try:
            import paper_backup
            _aud = paper_backup.audit(PAPER_PATH, LEDGER_PATH, BACKUP_DIR)
            _append_log({"ts": time.time(), "event": "paper_load_audit",
                         "action": _aud["action"], "rules_n": _aud["rules_n"],
                         "detail": _aud["detail"]})
            with _stats_lock:
                _stats["paper_load_audit"] = _aud["action"]
        except Exception:
            pass
        paper = Paper(PAPER_PATH, ledger=LEDGER_PATH, defer_save=True)
        skill = SkillLib(SKILL_PATH)
        law = RuleLaw(LAW_PATH)
        _auto = Autopilot(paper, skill, law, BANK_PATH,
                          name="closedloop", lazy_save=True)
        _install_fact_growth()
        with _stats_lock:
            _stats["started_at"] = time.time()
        _append_log({"ts": time.time(), "event": "worker_start",
                     "run_dir": RUN_DIR, "bank": _auto.facts and len(_auto.facts)})
    except Exception:
        _bump("errors")
        return

    since_cycle = 0
    while True:
        try:
            item = _q.get(timeout=5.0)
        except queue.Empty:
            if since_cycle > 0:         # 队列空闲且本周期有教学→收口
                _cycle_close()
                since_cycle = 0
            _maybe_night_distill()      # 夜间窗口：精华提取=先取景（投影只读）
            _maybe_night_forget()       # 夜间窗口：遗忘=取景之后每晚最后一道
            continue
        if item is None:                # 停机哨兵
            _cycle_close(force=True)
            break
        q, a, sid, ts, src, hook_us = item
        try:
            r = _feed_one(q, a, sid, ts, src, hook_us)
            _append_log({"ts": ts, "event": "learn", "verdict": r.get("verdict"),
                         "hits": r.get("hits"), "rate": r.get("rate"),
                         "q": q[:120], "session": sid, "source": src,
                         "hook_us": hook_us})
            since_cycle += 1
            if since_cycle >= CYCLE_MAX_FACTS:   # 攒满即收口，不等空闲
                _cycle_close()
                since_cycle = 0
        except Exception:
            _bump("errors")
        finally:
            try:
                _q.task_done()
            except Exception:
                pass


def _install_fact_growth():
    """闭环层挂载：autopilot 实例补 _watch 旁观表（收口回归用）。

    真值表增长纪律（第12步改）：bank 外新知识只进 watch 旁观表——
    毒答案若被奉为真值，G1/G2 会「按毒判真」（裁判被收买）；旁观表
    只供 G2 对照盯防，毒答案冷启动上纸后仍会被原始应答对照揭穿回滚。
    """
    _auto._watch = {}
    _auto.paper._watch = {}   # 顺手挂纸上，诊断方便
