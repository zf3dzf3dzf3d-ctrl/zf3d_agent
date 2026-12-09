# -*- coding: utf-8 -*-
"""门禁1·语义泛化生产兜底（sem_fallback.py，charlie 2026-11-27）。

接棒点（四道量化门禁·门禁1）：语义泛化命中率 ≥60%——同一意思 20 种问法
至少接住 12 种。第4步实验场 SemanticPaper 已证明 78.3%（47/60），但生产
路径（answer_bridge / citizen 公共层）此前全是词面精确匹配，泛化≈0%。

本模块把实验场验证过的机制搬进生产，三条红线与全桥同纪律：
  1. 只读：绝不写任何 paper.json（生产纸唯一写者仍是门控流）。
  2. 永不抛异常：score/pub_lookup 任何异常返回 miss，主流程照常。
  3. 不替答：只提供命中判定，layer=semantic 仍走影子记账/公民账，替答门
     由用户另行拍板（四道门禁 3、4 未过前不许开闸）。

机制（零新轮子）：
  - Embedder/gate_pick 直接复用 paper_semantic（char 2~3-gram TF-IDF +
    v4 冻结五门 floor/margin/cov/unseen/intent）——SemanticPaper.lookup
    与本模块调同一个 gate_pick 纯函数，阈值单一真源，禁止调参。
  - SemIndex：调用方给定 [(key, tag, answer)] 活键集，rebuild 建索引，
    score(q) 返回 (match_dict|None, block_reason)。
  - pub_lookup：生产公共纸（runs/closedloop/paper.json）的模块级只读
    语义索引，mtime 热重建（对齐 answer_bridge 热重载口径）。
"""
import io
import json
import os
import threading

_MATRIX_DIR = os.path.dirname(os.path.abspath(__file__))
PUBLIC_PAPER = os.path.join(_MATRIX_DIR, "runs", "closedloop", "paper.json")

from paper_semantic import Embedder, gate_pick   # noqa: E401  单一真源直引

_pub_lock = threading.Lock()
_pub_cache = {}         # path -> {"sig": (mtime, n_keys), "index": SemIndex}（多路径分桶，防交替翻烙饼）
_pub_stats = {"rebuilds": 0, "calls": 0, "hits": 0, "errors": 0}


class SemIndex(object):
    """只读语义索引：rebuild([(key, tag, answer)]) 后 score(q)。

    score 返回 (match, block)：
      match = {"key", "tag", "answer", "sim", "cov"} 或 None
      block ∈ intent|floor|margin|cov|unseen|empty|empty_index|inner|None
    同 key 重复时取列表中先出现者（调用方把 paper 排在 skill 前）。
    """

    def __init__(self):
        self.emb = Embedder()
        self.items = []      # [(key, tag, answer)]

    def rebuild(self, items):
        self.items = [(str(k), str(t), str(a or ""))
                      for k, t, a in (items or []) if str(k or "").strip()]
        self.emb.reindex([k for k, _t, _a in self.items])

    def score(self, q):
        try:
            if not self.items:
                return None, "empty_index"
            scored = self.emb.similarity(q)
            picked, block, _unseen = gate_pick(q, scored)
            if picked is None:
                return None, (block or "empty")
            key, sim, cov = picked          # gate_pick 成功返回 3 元组 (key, sim1, cov)
            for k, t, a in self.items:      # 先者优先（paper 排前）
                if k == key:
                    return {"key": key, "tag": t, "answer": a,
                            "sim": round(sim, 4), "cov": round(cov, 4)}, None
            return None, "inner"
        except Exception:
            return None, "inner"


def _live_keys_paper(path):
    """读一张纸的活键（跳过 revoked）：[(key, "paper", answer)]。文件不存在→[]。"""
    try:
        if not os.path.exists(path):
            return []
        with io.open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        rules = d.get("rules") or {}
        return [(str(k), "paper", (r or {}).get("answer", ""))
                for k, r in rules.items()
                if isinstance(r, dict) and not r.get("revoked")]
    except Exception:
        return []


def pub_lookup(q, path=None):
    """生产公共纸语义兜底（只读，mtime 热重建·按 path 分桶缓存）。返回 (match|None, block)。"""
    p = path or PUBLIC_PAPER
    global _pub_cache
    try:
        with _pub_lock:
            ent = _pub_cache.get(p)
            try:
                mtime = os.path.getmtime(p) if os.path.exists(p) else -1.0
            except Exception:
                mtime = -1.0
            keys = _live_keys_paper(p)
            sig = (mtime, len(keys))
            if ent is None or ent.get("sig") != sig:
                idx = SemIndex()
                idx.rebuild(keys)
                ent = {"sig": sig, "index": idx}
                _pub_cache[p] = ent
                _pub_stats["rebuilds"] += 1
            _pub_stats["calls"] += 1
            m, block = ent["index"].score(q)
            if m is not None:
                _pub_stats["hits"] += 1
            return m, block
    except Exception:
        try:
            _pub_stats["errors"] += 1
        except Exception:
            pass
        return None, "inner"


def pub_stats():
    return dict(_pub_stats)
