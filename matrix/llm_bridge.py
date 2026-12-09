# -*- coding: utf-8 -*-
"""真 LLM 升级通道（llm_bridge.py，第17步·二阶段，alpha 主刀）。

用户的灵魂拷问：母体如何带来「真实的大模型能力」，而不是数据库/知识库？
架构答案：纸（经验记忆层）与 LLM（在线推理层）是**分工**不是替代——
  if  分支：纸命中 → 直接回纸经验，0 LLM、微秒级、零成本（算力脱离第一现场）；
  else分支：纸未命中 → 升级到真 GLM 在线推理（本机 8604 朱峰AI代理，
            OpenAI 兼容协议，zf-glm-flash 走 zf-relay 心跳鉴权免 key）；
  沉淀：LLM 答案带自评置信，high 才上纸（paper.learn source=llm）+ 全量记
        IFES 底片（llm_answer 事件）——LLM 教一次，纸记一生，下次同题
        if 分支直接命中。母体核心主张「越用越聪明、算力脱离」在此闭环。

真模型定位（2026-11-27 实测）：
  8604 = 6.1.0/ai_proxy.py（朱峰AI代理），/v1/chat/completions；
  门禁链：模型须在 ai_pricing 表 enabled=1（本机免令牌直连）。

安全边界：
  - 全程 try/except 全包，永不抛异常；超时硬顶，失败静默降级返回 None；
  - 单次重试抗网关抖动（attempt 0,1）；
  - 沉淀只写调用方显式传入的 paper/efs 实例——绝不偷写生产纸。

接口：
  llm_answer(q, paper=None, efs=None, model=None, timeout=None) → dict 或 None
  llm_stats() → dict 账目；llm_health() → (alive, note)
"""
import json
import os
import io
import time
import threading

_MATRIX_DIR = os.path.dirname(os.path.abspath(__file__))
RUN_DIR = os.path.join(_MATRIX_DIR, "runs", "llm_bridge")
LEDGER = os.path.join(RUN_DIR, "llm_ledger.jsonl")

# ---- 网关配置 ----
# 【fix3#149】环境变量不再覆盖网关配置（原 MATRIX_LLM_GATEWAY/MODEL/TIMEOUT 可被
# 进程环境静默劫持推理流量与模型名）。仅接受显式配置文件 matrix/config.json：
# {"gateway": "...", "model": "...", "timeout": 30}，缺省回退内置默认值。
_cfg_p = os.path.join(_MATRIX_DIR, "config.json")
_cfg = {}
if os.path.isfile(_cfg_p):
    try:
        with open(_cfg_p, "r", encoding="utf-8-sig") as _f:
            _cfg = json.load(_f) or {}
    except Exception:
        _cfg = {}
GATEWAY = str(_cfg.get("gateway") or "http://127.0.0.1:8604/v1/chat/completions")
MODEL = str(_cfg.get("model") or "zf-glm-flash")
TIMEOUT = float(_cfg.get("timeout") or 30)

SYSTEM_HINT = (
    "你是母体(Matrix)的推理内核。用简体中文简洁准确地回答用户问题。"
    "若提供了「纸上经验」参考条目，优先与之一致；经验不足时用你自己的知识。"
)
CONFIRM_HINT = (
    "回答之后，在末尾另起一行严格按此格式给出自评：[conf:high] 或 [conf:mid] 或 [conf:low]。"
    "high=确定正确；mid=较可能正确；low=不确定/无可靠依据。只输出标签本身，不要解释。"
)

_lock = threading.Lock()
_ledger_f = None
_stats = {
    "calls": 0, "ok": 0, "err": 0,
    "paper_hit_skip": 0, "sinked_paper": 0, "sinked_efs_only": 0,
    "conf_high": 0, "conf_mid": 0, "conf_low": 0, "conf_paper": 0,
    "lat_ms_last": 0, "lat_ms_sum": 0,
}


def _norm_conf(txt):
    """剥离自评标签。返回 (conf, clean_answer)。无标签按 mid 保守处理。"""
    low = str(txt or "").lower()
    if "[conf:high]" in low:
        return "high", str(txt)[:len(str(txt))].replace("[conf:high]", "").replace("[CONF:HIGH]", "").strip()
    if "[conf:mid]" in low:
        return "mid", str(txt).replace("[conf:mid]", "").replace("[CONF:MID]", "").strip()
    if "[conf:low]" in low:
        return "low", str(txt).replace("[conf:low]", "").replace("[CONF:LOW]", "").strip()
    return "mid", str(txt or "").strip()


def _ledger_write(rec):
    global _ledger_f
    try:
        if _ledger_f is None:
            os.makedirs(RUN_DIR, exist_ok=True)
            _ledger_f = io.open(LEDGER, "a", encoding="utf-8")
        _ledger_f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        _ledger_f.flush()
    except Exception:
        pass


def _paper_hit(paper, q):
    """查纸。兼容 lookup 返回 tuple (answer, hit) / dict / str / None。"""
    hit = paper.lookup(q)
    ans = None
    if isinstance(hit, tuple) and len(hit) >= 1:
        first = hit[0]
        if isinstance(first, str):
            ans = first
        elif isinstance(first, dict):
            ans = first.get("answer")
    elif isinstance(hit, dict):
        ans = hit.get("answer")
    elif isinstance(hit, str):
        ans = hit
    return ans


def _build_prompt(q, paper):
    """纸证据 few-shot：取纸内相近经验作为参考（有则带，无则裸问）。"""
    refs = []
    if paper is not None:
        try:
            ans = _paper_hit(paper, q)
            if ans:
                refs.append((str(q), ans))
        except Exception:
            pass
        try:
            rules = getattr(paper, "rules", None) or {}
            nq = "".join(str(q).split()).lower()
            for k, v in list(rules.items())[-20:]:
                if isinstance(v, dict) and v.get("answer"):
                    kk = str(k)
                    probe = (kk[:2], kk[-2:])
                    if any(ch and ch in nq for ch in probe):
                        refs.append((kk, v["answer"]))
            refs = refs[:3]
        except Exception:
            pass
    sys_lines = [SYSTEM_HINT]
    if refs:
        sys_lines.append("「纸上经验」参考：")
        for rq, ra in refs:
            sys_lines.append("- 问:%s 答:%s" % (rq[:60], ra[:120]))
    return "\n".join(sys_lines)


def llm_answer(q, paper=None, efs=None, model=None, timeout=None):
    """if(纸命中→回纸经验,0 LLM) else(升级真 LLM 在线推理)。永不抛异常。"""
    t0 = time.time()
    with _lock:
        _stats["calls"] += 1
    mdl = model or MODEL
    tmo = timeout or TIMEOUT
    # ---- if 分支：纸命中直接复用经验，一 token 都不花 ----
    if paper is not None:
        try:
            ans = _paper_hit(paper, q)
            if ans:
                lat = int((time.time() - t0) * 1000)
                if efs is not None:
                    try:
                        efs.append("paper_hit", {"q": str(q)[:200]})
                    except Exception:
                        pass
                rec = {"ts": int(time.time()), "q": str(q)[:200],
                       "layer": "paper", "lat_ms": lat, "model": "none"}
                with _lock:
                    _stats["paper_hit_skip"] += 1
                    _stats["ok"] += 1
                    _stats["conf_paper"] += 1
                    _stats["lat_ms_last"] = lat
                    _stats["lat_ms_sum"] += lat
                _ledger_write(rec)
                return {"q": str(q), "answer": ans, "confidence": "paper",
                        "model": "paper", "lat_ms": lat, "sinked": "paper_hit"}
        except Exception:
            pass
    # ---- else 分支：纸未命中，升级真 LLM（单次重试抗抖动）----
    lat = 0
    for attempt in (0, 1):
        try:
            import urllib.request

            prompt = _build_prompt(q, paper)
            payload = json.dumps({
                "model": mdl,
                "messages": [
                    {"role": "system", "content": prompt + "\n" + CONFIRM_HINT},
                    {"role": "user", "content": str(q)},
                ],
                "temperature": 0.3,
                "max_tokens": 500,
            }).encode("utf-8")
            req = urllib.request.Request(
                GATEWAY, data=payload,
                headers={"Content-Type": "application/json"})
            raw = urllib.request.urlopen(req, timeout=tmo).read()
            data = json.loads(raw.decode("utf-8", "replace"))
            txt = ""
            if isinstance(data, dict):
                ch0 = (data.get("choices") or [{}])[0]
                msg = ch0.get("message") or {}
                txt = msg.get("content") or ""
            if txt:
                conf, answer = _norm_conf(txt)
                lat = int((time.time() - t0) * 1000)
                # 沉淀：全量记 IFES 底片；仅 high 上纸（宁缺勿滥）
                sink = "none"
                if efs is not None:
                    try:
                        efs.append("llm_answer", {"q": str(q), "a": answer, "conf": conf})
                        sink = "efs"
                    except Exception:
                        pass
                if paper is not None and conf == "high":
                    try:
                        paper.learn(str(q), answer, source="llm")
                        sink = "paper"
                    except Exception:
                        pass
                rec = {
                    "ts": int(time.time()), "q": str(q)[:200], "a": answer[:500],
                    "conf": conf, "model": mdl, "lat_ms": lat, "sink": sink,
                    "attempt": attempt,
                }
                with _lock:
                    _stats["ok"] += 1
                    _stats["lat_ms_last"] = lat
                    _stats["lat_ms_sum"] += lat
                    _stats["conf_" + conf] = _stats.get("conf_" + conf, 0) + 1
                    if sink == "paper":
                        _stats["sinked_paper"] += 1
                    elif sink == "efs":
                        _stats["sinked_efs_only"] += 1
                _ledger_write(rec)
                return {"q": str(q), "answer": answer, "confidence": conf,
                        "model": mdl, "lat_ms": lat, "sinked": sink}
        except Exception:
            last_err = "attempt%d_failed" % attempt
            continue
    # 两次都失败：静默降级
    lat = int((time.time() - t0) * 1000)
    with _lock:
        _stats["err"] += 1
        _stats["lat_ms_sum"] += lat
    try:
        _ledger_write({"ts": int(time.time()), "q": str(q)[:200],
                       "err": "llm_call_failed", "lat_ms": lat, "model": mdl})
    except Exception:
        pass
    return None


def llm_stats():
    with _lock:
        s = dict(_stats)
    if s["ok"]:
        s["lat_ms_avg"] = int(s["lat_ms_sum"] / s["ok"])
    return s


def llm_health(force=False):
    """轻量探活：一次极小请求。返回 (alive, note)。失败不抛异常。"""
    try:
        r = llm_answer("ping", timeout=10 if not force else TIMEOUT)
        return (r is not None), ("ok" if r else "no-answer")
    except Exception:
        return False, "exception"
