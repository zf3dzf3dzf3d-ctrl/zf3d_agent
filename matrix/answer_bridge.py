# -*- coding: utf-8 -*-
"""应答侧接线·影子模式（answer_bridge.py，第17步·alpha 主刀）。

接棒点（bravo 对齐报告 G1 判定，2026-11-27）：母体「只学不答」——学习钩子
（6.1.0 routes/api_dispatch_post.py:970-986 → matrix_bridge.paired_submit）已活，
但 dispatch 应答路径没有任何查纸调用，生产纸命中率恒 0。

本模块 = 路线图第 17 步第一阶段：**影子模式**。
- 应答前把用户问题给本桥查一遍生产真纸（runs/closedloop/paper.json +
  skills.json#entity_index），只记账不替答：纸若能命中，账记 will_hit=True——
  生产「本可零 LLM 替答比例」从此有账可查（纸命中率曲线开始有数）。
- **绝不修改生产纸**：Paper 只读实例化（文件已存在，不触发 save）+ mtime 热重载；
  旧实例直接丢弃，全程无 save() 调用。
- **绝不影响主流程**：全程 try/except 全包，任何异常 = 桥静默不可用，主应答照常。
- 口径一致：paper 命中直接复用 paper.Paper.lookup（与学习钩子同源归一 _key），
  杜绝影子口径与真值口径漂移。

接口：
  shadow_route(session_id, q)  → rec dict 或 None（永不抛异常）
  shadow_stats()               → dict 账目
  shadow_flush()               → 落账（对齐 autopilot.flush 口径）
"""
import json
import os
import io
import time
import threading

_MATRIX_DIR = os.path.dirname(os.path.abspath(__file__))
RUN_DIR = os.path.join(_MATRIX_DIR, "runs", "answer_shadow")
LEDGER = os.path.join(RUN_DIR, "shadow_ledger.jsonl")
CL_DIR = os.path.join(_MATRIX_DIR, "runs", "closedloop")
PAPER_PATH = os.path.join(CL_DIR, "paper.json")
SKILL_PATH = os.path.join(CL_DIR, "skills.json")

_lock = threading.Lock()
_ledger_f = None
_paper = None            # 只读 Paper 实例（绝不 save）
_revoked_norm = set()    # 已撤销规则的归一化键集合（skill 层撤销门，防旁路回放）
_paper_mtime = -1.0
_skills = []             # [{q, a}]，来自 entity_index
_skill_mtime = -1.0
_stats = {
    "route_calls": 0, "will_hit": 0, "miss": 0, "short_skipped": 0,
    "by_layer": {}, "errors": 0, "paper_reloads": 0, "skill_reloads": 0,
}


def _reload_if_stale():
    """mtime 热重载（锁内调用）。任何异常只计 errors，不外抛。"""
    global _paper, _paper_mtime, _skills, _skill_mtime, _revoked_norm
    try:
        mp = os.path.getmtime(PAPER_PATH) if os.path.exists(PAPER_PATH) else -1.0
        if mp != _paper_mtime:
            from paper import Paper
            _paper = Paper(PAPER_PATH) if mp >= 0 else None   # 只读实例，绝不 save
            _paper_mtime = mp
            _stats["paper_reloads"] += 1
            # 门禁1收敛（charlie 2026-11-27）：语义索引移交 sem_fallback.pub_lookup
            # 内 mtime 热重建（单一真源），此处只保留撤销门（防已撤销答案旁路回放）。
            try:
                _revoked_norm = {_normq(k) for k, v in (_paper.rules.items() if _paper is not None else [])
                                 if isinstance(v, dict) and v.get("revoked")}
            except Exception:
                _revoked_norm = set()
                _stats["errors"] += 1
        ms = os.path.getmtime(SKILL_PATH) if os.path.exists(SKILL_PATH) else -1.0
        if ms != _skill_mtime:
            skills = []
            if ms >= 0:
                with io.open(SKILL_PATH, "r", encoding="utf-8") as f:
                    d = json.load(f)
                idx = d.get("entity_index") if isinstance(d, dict) else None
                if isinstance(idx, dict):
                    for k, v in idx.items():
                        if isinstance(v, dict):
                            skills.append({"q": str(k), "a": v.get("answer", "")})
            _skills = skills
            _skill_mtime = ms
            _stats["skill_reloads"] += 1
        return True
    except Exception:
        _stats["errors"] += 1
        return False


def _normq(q):
    return "".join(str(q or "").split()).lower()


# 门禁1收敛（charlie 2026-11-27）：原 _semantic_pick 独立四门实现已删除——
# 语义判定单一真源移交 sem_fallback.gate_pick（paper_semantic 同一函数），
# 生产（answer_bridge/citizen）与实验场（SemanticPaper）行为不可能漂移。


def _ledger_write(rec):
    global _ledger_f
    try:
        if _ledger_f is None:
            os.makedirs(RUN_DIR, exist_ok=True)
            _ledger_f = io.open(LEDGER, "a", encoding="utf-8")
        _ledger_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        _ledger_f.flush()
    except Exception:
        _stats["errors"] += 1


def shadow_route(session_id, q):
    """影子查纸：只读生产真纸，记 will_hit 账；不替答、不写纸。永不抛异常。"""
    try:
        t0 = time.perf_counter()
        q = str(q or "").strip()
        if not q or len(q) < 4:
            try:
                _stats["short_skipped"] += 1
            except Exception:
                pass
            return None
        layer, answer = None, None
        sem_block = None
        sem_meta = None
        with _lock:
            if not _reload_if_stale():
                return None
            if _paper is not None:
                try:
                    pa, phit = _paper.lookup(q)
                    if phit:
                        layer, answer = "paper", pa
                except Exception:
                    _stats["errors"] += 1
            if layer is None:
                key = _normq(q)
                hit_revoked = bool(key) and any(
                    (rv in key or key in rv) for rv in _revoked_norm)
                if hit_revoked:
                    layer = "revoked"   # 已撤销规则：诚实拒绝，不计 will_hit、不答
                else:
                    for s in _skills:
                        sq = _normq(s.get("q") or "")
                        if sq and (sq == key or sq in key or key in sq):
                            layer, answer = "skill", s.get("a")
                            break
            # 门禁1·语义兜底（sem_fallback 单一真源，charlie 2026-11-27）：
            # 词面/技能全 miss 后按 v4 冻结五门做语义命中。索引与判定全部
            # 委托 sem_fallback.pub_lookup（mtime 热重建、排除 revoked、只读、
            # 不写纸不替答、任何异常静默）。miss 时 block 原因入账诊断。
            if layer is None:
                try:
                    import sem_fallback as sf
                    m, blk = sf.pub_lookup(q, path=PAPER_PATH)
                    if m is not None:
                        layer, answer = "semantic", m.get("answer")
                        sem_meta = dict(m)
                    else:
                        sem_block = blk
                        sem_meta = {"miss_diag": {"block": blk}}
                except Exception:
                    try:
                        _stats["errors"] += 1
                    except Exception:
                        pass
        # G3 公民层影子查纸：自己的私纸→公共纸→同伴请教（边结算+peer_live 学习）。
        # 只记账不替答； citizen 层任何异常静默（桥纪律）。
        citizen_layer, peer_sid = None, None
        try:
            import citizen as cz
            c_layer, c_ans, peer_sid = cz.citizen_lookup(session_id, q, ask_peers=True)
            citizen_layer = c_layer
        except Exception:
            pass
        rec = {
            "ts": round(time.time(), 3), "sid": str(session_id or ""),
            "q": q[:200], "layer": layer or "miss",
            "will_hit": layer in ("paper", "skill", "semantic"),
            "citizen_layer": citizen_layer or "miss",
            "peer_sid": peer_sid or "",
            "sem_block": sem_block,
            "answer_preview": (answer or "")[:120],
            "us": round((time.perf_counter() - t0) * 1000, 3),
        }
        if sem_meta is not None:
            rec["semantic"] = sem_meta
        with _lock:
            _stats["route_calls"] += 1
            _stats["sem_calls"] = _stats.get("sem_calls", 0) + 1
            if layer == "semantic":
                _stats["sem_hits"] = _stats.get("sem_hits", 0) + 1
            elif sem_block:
                _stats.setdefault("sem_blocks", {})
                _stats["sem_blocks"][str(sem_block)] = \
                    _stats["sem_blocks"].get(str(sem_block), 0) + 1
            if layer:
                _stats["will_hit"] += 1
                _stats["by_layer"][layer] = _stats["by_layer"].get(layer, 0) + 1
            else:
                _stats["miss"] += 1
            if citizen_layer:
                _stats["citizen_hit"] = _stats.get("citizen_hit", 0) + 1
                _stats["by_citizen_layer"] = _stats.get("by_citizen_layer", {})
                _stats["by_citizen_layer"][citizen_layer] = \
                    _stats["by_citizen_layer"].get(citizen_layer, 0) + 1
        _ledger_write(rec)
        return rec
    except Exception:
        try:
            with _lock:
                _stats["errors"] += 1
        except Exception:
            pass
        return None


def shadow_stats():
    with _lock:
        s = dict(_stats)
        s["paper_rules_loaded"] = len(getattr(_paper, "rules", {}) or {})
        s["skills_loaded"] = len(_skills)
        s["paper_mtime"] = _paper_mtime
        s["skill_mtime"] = _skill_mtime
        return s


def shadow_flush():
    try:
        with _lock:
            if _ledger_f is not None:
                _ledger_f.flush()
                return True
    except Exception:
        pass
    return False
