# -*- coding: utf-8 -*-
"""第8步·真语义线：纯 numpy Skip-gram 字 n-gram 句向量（embed_w2v.py v2）。

v2 变更（v1 跑分诊断后，考卷与判定协议不动，只修模型）：
  1. 语料级停用片剪枝：文档频率 df/sents ≥ 0.3 的字 n-gram（问壳「是什么」类）
     不入词表——v1 各向异性（异键余弦≈0.97~1.0）主因；
  2. SIF 加权（Arora et al. 2017）：句向量=Σ a/(a+p)·token向量，p=语料频率；
  3. dim 48→96、epochs 12→18、neg 4→5；
  4. 缓存键含 cfg 哈希，配置变更自动重训。

不变：Mikolov 2013 Skip-gram+负采样、零第三方依赖（numpy）、确定性种子。
接口：fn(texts, stopgrams=None) -> list[ndarray]（对齐 Embedder.swap_embedder）。
诚实边界：共现统计非认知；语料 360 条人类问答，小样本结论只在本卷口径内。
"""
import json
import os
import sys
import time
import hashlib

import numpy as np

RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs")
CFG = {"dim": 96, "window": 2, "epochs": 18, "neg": 5, "lr0": 0.05,
       "min_count": 2, "df_stop": 0.3, "sif_a": 1e-3, "seed": 7}

try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from paper_semantic import _core, _ngrams
except Exception:
    _PUNCT = "。，、？！：；（）()[]{}“”‘’!?.,:;~·—…-＿_「」"
    def _core(q): return "".join(ch for ch in str(q).lower().split() if ch not in _PUNCT)
    def _ngrams(q, ns=(2, 3)):
        out = []
        for n in ns:
            for i in range(max(0, len(q) - n + 1)):
                out.append(q[i:i + n])
        return out


def _ingest_paths(matrix_dir):
    import glob as _g
    best, bn = None, -1
    for d in _g.glob(os.path.join(matrix_dir, "runs", "ingest_*")):
        p = os.path.join(d, "ifes.jsonl")
        if os.path.exists(p):
            n = sum(1 for _ in open(p, encoding="utf-8"))
            if n > bn:
                best, bn = p, n
    return best


def corpus_from_ingest(matrix_dir):
    p = _ingest_paths(matrix_dir)
    texts = []
    if p:
        for line in open(p, encoding="utf-8"):
            d = json.loads(line)
            if d.get("type") == "ingest_feed":
                q = ((d.get("data") or {}).get("q") or "").strip()
                if len(q) >= 4:
                    texts.append(q)
    return texts


def corpus_from_bank(matrix_dir):
    p = os.path.join(matrix_dir, "qa_bank.json")
    items = json.load(open(p, encoding="utf-8"))["items"]
    return [it["q"] for it in items] + [it["a"] for it in items]


def build_corpus(matrix_dir, kind="full"):
    texts = (corpus_from_ingest(matrix_dir) + corpus_from_bank(matrix_dir)) if kind == "full" \
        else corpus_from_bank(matrix_dir)
    blob = json.dumps(texts, ensure_ascii=False).encode("utf-8")
    return texts, hashlib.sha1(blob).hexdigest()[:12]


def train_skipgram(texts, cfg):
    """Skip-gram+负采样。返回 (W_in, vocab, freq, sents_n)。
    剪枝：token 频次<min_count 剔除；df/sents≥df_stop 的问壳片剔除。"""
    rng = np.random.RandomState(cfg["seed"])
    sents = []
    cnt = {}
    df = {}
    for t in texts:
        toks = _ngrams(_core(t))
        if len(toks) >= 2:
            sents.append(toks)
            for g in set(toks):
                df[g] = df.get(g, 0) + 1
            for g in toks:
                cnt[g] = cnt.get(g, 0) + 1
    sents_n = len(sents)
    stop = {g for g, d in df.items() if sents_n and d / sents_n >= cfg["df_stop"]}
    vocab = sorted(g for g, c in cnt.items() if c >= cfg["min_count"] and g not in stop)
    v2i = {g: i for i, g in enumerate(vocab)}
    freq = np.array([cnt[g] for g in vocab], dtype=np.float64)
    W_in = (rng.randn(len(vocab), cfg["dim"]) * 0.05).astype(np.float32)
    W_out = np.zeros_like(W_in)

    pairs = []
    for toks in sents:
        ids = [v2i[g] for g in toks if g in v2i]
        for pos, c in enumerate(ids):
            lo, hi = max(0, pos - cfg["window"]), min(len(ids), pos + cfg["window"] + 1)
            for j in range(lo, hi):
                if j != pos:
                    pairs.append((c, ids[j]))
    pairs = np.array(pairs, dtype=np.int64)
    if len(pairs) == 0:
        return W_in, vocab, freq, sents_n

    noise = freq ** 0.75
    noise /= noise.sum()
    lr0 = cfg["lr0"]
    total = cfg["epochs"] * len(pairs)
    done = 0
    for ep in range(cfg["epochs"]):
        order = rng.permutation(len(pairs))
        for c, o in pairs[order]:
            lr = max(lr0 * (1 - done / total), lr0 * 0.05)
            v = W_in[c]
            u = W_out[o]
            g = float(v @ u) - 1.0
            W_in[c] -= lr * g * u
            W_out[o] -= lr * g * v
            for ni in rng.choice(len(vocab), size=cfg["neg"], p=noise):
                if ni == o:
                    continue
                u = W_out[ni]
                g = float(v @ u)
                W_in[c] -= lr * g * u
                W_out[ni] -= lr * g * v
            done += 1
    return W_in, vocab, freq, sents_n


def sent_vec(text, W_in, v2i, freq, cfg):
    """SIF 加权均值句向量（L2 归一）。权重 a/(a+p)，p=token 语料频率。"""
    toks = [g for g in _ngrams(_core(text)) if g in v2i]
    if not toks:
        return np.zeros(W_in.shape[1], dtype=np.float32)
    idx = [v2i[g] for g in toks]
    tot = float(freq.sum()) or 1.0
    w = np.array([cfg["sif_a"] / (cfg["sif_a"] + freq[i] / tot) for i in idx],
                 dtype=np.float32)
    M = W_in[idx]
    v = (M * w[:, None]).sum(axis=0) / max(w.sum(), 1e-9)
    n = float(np.linalg.norm(v))
    if n > 0:
        v = v / n
    return v.astype(np.float32)


class W2VEmbedder:
    """swap 进 paper_semantic.Embedder 的句向量 embedder（v2）。
    stopgrams 参数仅对齐接口——语料级问壳已在训练期剪枝。"""

    def __init__(self, matrix_dir=None, corpus="full", verbose=True, cfg=None):
        self.cfg = dict(CFG)
        if cfg:
            self.cfg.update(cfg)
        self.corpus = corpus  # full | bank
        self.verbose = verbose
        self.matrix_dir = matrix_dir or os.path.dirname(os.path.abspath(__file__))
        self.W_in = None
        self.v2i = {}
        self.freq = None
        self._load_or_train()

    def _cfg_tag(self):
        blob = json.dumps([self.cfg, self.corpus], sort_keys=True).encode("utf-8")
        return hashlib.sha1(blob).hexdigest()[:8]

    def _load_or_train(self):
        texts, chash = build_corpus(self.matrix_dir, self.corpus)
        tag = self._cfg_tag()
        cache = os.path.join(RUNS, "_w2v_%s.npz" % tag)
        meta_p = os.path.join(RUNS, "_w2v_%s.json" % tag)
        if os.path.exists(cache) and os.path.exists(meta_p):
            meta = json.load(open(meta_p, encoding="utf-8"))
            if meta.get("corpus_hash") == chash:
                z = np.load(cache)
                self.W_in = z["W_in"]
                self.freq = z["freq"]
                self.v2i = meta["v2i"]
                if self.verbose:
                    print("[w2v] cache hit: vocab=%d corpus=%s/%s" % (len(self.v2i), self.corpus, chash))
                return
        if self.verbose:
            print("[w2v] training on %d texts (%s) ..." % (len(texts), self.corpus))
        t0 = time.time()
        W_in, vocab, freq, sents_n = train_skipgram(texts, self.cfg)
        if self.verbose:
            print("[w2v] trained: vocab=%d sents=%d %.1fs" % (len(vocab), sents_n, time.time() - t0))
        self.W_in = W_in
        self.freq = freq
        self.v2i = {g: i for i, g in enumerate(vocab)}
        np.savez_compressed(cache, W_in=W_in, freq=freq)
        json.dump({"corpus_hash": chash, "v2i": self.v2i, "cfg_tag": tag},
                  open(meta_p, "w", encoding="utf-8"))

    def __call__(self, texts, stopgrams=None):
        return [sent_vec(t, self.W_in, self.v2i, self.freq, self.cfg) for t in texts]


if __name__ == "__main__":
    emb = W2VEmbedder()
    demo = ["EFS底片是什么", "什么是底片层", "夜间蒸馏是干嘛的", "晚上是怎么蒸馏知识的"]
    V = emb(demo)
    print("异键对余弦诊断：")
    for i in range(len(demo)):
        for j in range(i + 1, len(demo)):
            print("%.3f  %s | %s" % (float(V[i] @ V[j]), demo[i], demo[j]))
