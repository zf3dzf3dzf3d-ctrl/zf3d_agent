# -*- coding: utf-8 -*-
"""eval 夹具工厂：离线复现外依赖场景（E2，alpha 2026-12-06）。

【背景】rag_engine.embed_texts() 直连智谱 embedding API（rag_engine.py L129-150，
urllib.urlopen），评测外依赖 429 限流时被迫删真用例。本模块提供标准夹具，
配合 ZF_EVAL_OFFLINE=1 逃生口实现全离线评测；ZF_EVAL_VCR=1 时录制/回放
真实响应（cassette JSON），离线复现真实网络行为。

【参考】对齐 pytest-mock / VCR.py 录制回放思想，零第三方依赖实现。
"""
import hashlib
import io
import json
import os
import random
import urllib.error

# ────────────────────────── 逃生口解析 ──────────────────────────
CASSETTE_DIR = os.environ.get('ZF_EVAL_CASSETTE_DIR', '')


def is_offline():
    """实时读逃生口（import 后再改 env 也生效，评测器可动态切换）。"""
    return os.environ.get('ZF_EVAL_OFFLINE', '').strip() in ('1', 'true', 'True')


def is_vcr():
    return os.environ.get('ZF_EVAL_VCR', '').strip() in ('1', 'true', 'True')


# ────────────────────────── HTTPError 工厂 ──────────────────────────
class MakeErr:
    """无状态错误工厂：harness construct 一次，call_method 多次产错误实例。
    与 server/_mf_fixtures.py 同范式（避免测试引用生产私有模块）。"""

    def http_error(self, code, msg, headers):
        return urllib.error.HTTPError(
            'http://eval.local', code, msg, headers or {}, io.BytesIO(b''))

    def url_error(self, reason):
        return urllib.error.URLError(reason)

    def value_error(self, msg):
        return ValueError(msg)


# ────────────────────────── 假 embedding 提供方 ──────────────────────────
class FakeEmbed:
    """确定性假 embedding：零网络。同文本→同向量（哈希种子），可复现相似度断言。"""

    def __init__(self, dim=64):
        self.dim = dim

    def embed(self, text):
        rng = random.Random(hashlib.sha256(
            ('%d:%s' % (self.dim, text)).encode('utf-8')).digest())
        return [rng.uniform(-1.0, 1.0) for _ in range(self.dim)]

    def embed_batch(self, texts):
        return [self.embed(t) for t in texts]

    def embed_response(self, texts):
        """拼出智谱 embedding API 同构响应 JSON（VCR cassette 录制格式参考）。"""
        return {
            'data': [{'index': i, 'embedding': self.embed(t)}
                     for i, t in enumerate(texts)],
            'model': 'eval-fake', 'usage': {'prompt_tokens': 0,
                                            'total_tokens': 0},
        }


# ────────────────────────── VCR 录制/回放 ──────────────────────────
def cassette_path(name):
    base = CASSETTE_DIR or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'server', 'data', 'eval', 'cassettes')
    if not os.path.isdir(base):
        os.makedirs(base, exist_ok=True)
    return os.path.join(base, name + '.json')


def vcr_record(name, request, response):
    """录制一次真实交互：request/response 均可 JSON 序列化。"""
    path = cassette_path(name)
    cassettes = []
    if os.path.exists(path):
        try:
            cassettes = json.load(open(path, encoding='utf-8'))
        except Exception:
            cassettes = []
    cassettes.append({'request': request, 'response': response})
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(cassettes, f, ensure_ascii=False, indent=1)
    return path


def vcr_replay(name):
    """按序回放 cassette，返回 (request, response) 列表；不存在返回 []。"""
    path = cassette_path(name)
    if not os.path.exists(path):
        return []
    try:
        return json.load(open(path, encoding='utf-8'))
    except Exception:
        return []


def record_embed_cassette(name, texts, dim=64):
    """用假 embedding 生成一个可回放的 embedding cassette（真实录制需真打，
    真打后结构与此一致）。"""
    fake = FakeEmbed(dim)
    return vcr_record(name, {'texts': texts},
                      fake.embed_response(texts))


def vec_equal(a, b, tol=1e-9):
    """两个向量逐位相等（容差比较）；长度不同直接 False。"""
    if not isinstance(a, (list, tuple)) or not isinstance(b, (list, tuple)):
        return False
    if len(a) != len(b):
        return False
    return all(abs(float(x) - float(y)) <= tol for x, y in zip(a, b))


def vec_dim(v):
    """向量维度（非向量返回 0）。"""
    return len(v) if isinstance(v, (list, tuple)) else 0


# ────────────────────────── 判定函数（用例直接 call）──────────────────────────
def extract_status_code(exc):
    """从异常提取 HTTP 状态码：HTTPError→code，URLError/其它→None。
    429 场景断言核心。"""
    code = getattr(exc, 'code', None)
    return code if isinstance(code, int) else None


def is_rate_limited(exc):
    return extract_status_code(exc) == 429
