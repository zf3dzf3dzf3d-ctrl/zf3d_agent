# -*- coding: utf-8 -*-
"""
vector_memory —— 记忆库语义分层检索 v2（2026-12-06 缺陷攻坚战·alpha 车道）
==========================================================================
对 private/记忆/*.md 做语义相似检索（含全部子目录），弥补 project_record 只能按
文件名/关键词查的短板。

v2 相对 v1（v5.4.6 B1）的关键升级：
  1. 【修 bug】v1 用 os.listdir 只索引记忆库顶层 .md —— 全局/、攻坚记忆/ 等
     子目录全部漏掉。v2 改 os.walk 全量遍历；索引 key 顶层=文件名（向后兼容），
     子目录=相对路径（同名字典不再互相覆盖——修跨目录同名覆盖 bug）。
  2. 真 BM25（k1=1.5, b=0.75）：DF/N 全库统计且随增量自动重算（纯内存毫秒级），
     替换 v1 的「1/5 封顶」粗调打分。
  3. 嵌入升级：双哈希（FNV-1a 双桶 + 符号投影）512 维，降碰撞去正偏；中文单字
     +bigram+英文词不变。可选外部 embedding API（OpenAI 兼容 /embeddings，
     ZF_EMBED_URL 配置），失败自动降级 hash，永不因外网挂掉检索。
  4. MMR 多样性去重（lambda=0.7）：同文件/同段落反复霸榜时按块级相似度去冗余。
  5. 检索 API 兼容：search_memory(query, top_k) 返回结构不变，hits 增加 path
     字段（相对路径）。老索引文件带版本标记 _v，检测到旧格式自动全量重建。

索引缓存落盘 private/记忆/_vector_index.json（不入 git），文件未变不重建。

对外接口（供工具层/引擎注册）：
  search_memory(query, top_k=6) -> {'_ok', 'total', 'hits':[{file,path,chunk,score,snippet}], 'note'}
"""
import os
import re
import json
import math
import time
import threading

from util_log import get_logger

log = get_logger('vector_memory')
_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.normpath(os.path.join(_DIR, '..', '..', '..'))
MEM_DIRS = [d for d in (
    os.path.join(_ROOT, 'private', '记忆'),                      # 项目根记忆库（主）
    os.path.join(_ROOT, 'server', 'private', '记忆'),            # server 本地记忆（兼容）
) if os.path.isdir(d)]
# 【fix3#140 2026-12-05】索引运行时文件落 MEM_DIRS[0]（= private/记忆/）：
# ① 本仓库 .gitignore 已整目录排除 /private/ —— 不会进本仓库 git 历史；
# ② private/记忆/ 另含独立 .git 仓库（嵌套仓库父仓库不追踪）—— 双保险天然成立；
# ③ 若未来 MEM_DIRS 改指其他目录，须确保新目录同样不入 git 跟踪。
INDEX_PATH = os.path.join(MEM_DIRS[0], '_vector_index.json') if MEM_DIRS else \
    os.path.join(_ROOT, 'private', '记忆', '_vector_index.json')

CHUNK_SIZE = 600
CHUNK_STEP = 300
TOP_K = int(os.environ.get('ZF_VEC_MEM_TOPK', '6'))
VEC_DIM = 256          # 双哈希投影维度（256 平衡精度/体积；int8 量化后每块向量 ~0.5KB）
# 【v2.1 容量守门】实测教训：记忆库混入 40MB 归档转储（_flow_report.archive.*，
# 单文件 13.6 万块），全目录遍历直接 MemoryError。三道闸全部可用 env 放开：
MAX_FILE_MB = float(os.environ.get('ZF_VEC_MAX_FILE_MB', '2') or 2)      # 单文件上限 MB，0=不设限
MAX_FILE_BYTES = int(MAX_FILE_MB * 1024 * 1024) if MAX_FILE_MB > 0 else 0
MAX_CHUNKS_PER_FILE = int(os.environ.get('ZF_VEC_MAX_CHUNKS_FILE', '200') or 200)
MAX_TOTAL_CHUNKS = int(os.environ.get('ZF_VEC_MAX_TOTAL_CHUNKS', '20000') or 20000)
W_VEC, W_BM25 = 0.6, 0.4
BM25_K1, BM25_B = 1.5, 0.75
MMR_LAMBDA = 0.7
_IDX_MAX_ENTRIES = 512
_IDX_KEEP = 256
_IDX_VERSION = 2       # v2 索引格式（含 _df/_n/子目录条目/双哈希向量）；不匹配即全量重建

# 【D4 记忆老化】默认关闭；开启后旧记忆按 mtime 半衰期降档（不删除，只降分）。
AGING_ON = os.environ.get('ZF_MEM_AGING', '') in ('1', 'true', 'on')
HALF_LIFE_DAYS = max(1, int(os.environ.get('ZF_MEM_HALF_LIFE_DAYS', '90') or 90))
AGING_WHITELIST = {s.strip() for s in
                   (os.environ.get('ZF_MEM_AGING_WHITELIST', '') or '').split(',') if s.strip()}

# 【v2 外部 embedding】OpenAI 兼容 /embeddings；不配置则纯离线 hash 引擎。
_EMBED_URL = (os.environ.get('ZF_EMBED_URL', '') or '').strip()
_EMBED_KEY = os.environ.get('ZF_EMBED_KEY', '')
_EMBED_MODEL = os.environ.get('ZF_EMBED_MODEL', 'text-embedding-3-small')
_EMBED_TIMEOUT = float(os.environ.get('ZF_EMBED_TIMEOUT', '10') or 10)
_EMBED_BATCH = 32
_embed_down_until = 0.0   # 连续失败熔断：失败后 10 分钟内不再外呼（防检索被外网拖死）


def _aging_factor(path, now=None):
    """按文件 mtime 算衰减因子 (0,1]：半个半衰期得 0.5。白名单/关闭时恒为 1。"""
    if not AGING_ON:
        return 1.0
    try:
        fn = os.path.basename(path)
        if fn in AGING_WHITELIST:
            return 1.0
        age_days = ((now or time.time()) - os.path.getmtime(path)) / 86400.0
        if age_days <= 0:
            return 1.0
        return 0.5 ** (age_days / HALF_LIFE_DAYS)
    except OSError:
        return 1.0


TOOL_SCHEMA = {
    'name': 'search_memory',
    'description': ('按语义+关键词混合检索长期记忆库（private/记忆/*.md 全部子目录的'
                    '策划案/总结/偏好等）。适合"之前做过什么/某方案结论/用户偏好"这类'
                    '模糊问题，精确文件名查找请用 project_record list/search。'),
    'input_schema': {
        'type': 'object',
        'properties': {
            'query': {'type': 'string', 'description': '自然语言问题或关键词'},
            'top_k': {'type': 'integer', 'description': '返回条数，默认6'},
        },
        'required': ['query'],
    },
}

_STOP = set('的了吗呢吧啊呀哦是在有和与或对被把从到向于以之为及还有个这那它他她你们我'
            '的了吗呢吧啊呀哦是在有和与或对被把从到向于以之为及还the a of to in is and or'.split())


def _tokens(text):
    """中英混合分词：连续中文按单字+bigram，连续英文按词。"""
    out = []
    for seg in re.findall(r'[\u4e00-\u9fff]+|[a-zA-Z0-9_]+', text.lower()):
        if re.match(r'[a-zA-Z0-9_]', seg[0]):
            out.append(seg)
        else:
            out.extend(ch for ch in seg if ch not in _STOP)
            out.extend(seg[i:i + 2] for i in range(len(seg) - 1))
    return out


def _fnv1a(s, seed):
    """FNV-1a 32bit 变体：双桶/符号投影共用。"""
    h = (seed ^ 0x811C9DC5) & 0xFFFFFFFF
    for c in s:
        h = ((h ^ ord(c)) * 0x01000193) & 0xFFFFFFFF
    return h


def _hash_vec(tokens):
    """v2 嵌入：token 双桶 FNV-1a + 符号投影，L2 归一化。比 v1 单桶降碰撞去正偏。"""
    v = [0.0] * VEC_DIM
    for t in tokens:
        h1 = _fnv1a(t, 0) % VEC_DIM
        h2 = _fnv1a(t, 0x9E3779B9) % VEC_DIM
        sign = 1.0 if (_fnv1a(t, 0x85EBCA6B) & 1) else -1.0
        v[h1] += 1.0
        v[h2] += sign
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _quant(v):
    """int8 量化落盘：体积 -75%，检索整型点积（排序不变），/127² 恢复 cosine。"""
    return [max(-127, min(127, int(round(x * 127.0)))) for x in v]


def _remote_embed(texts):
    """OpenAI 兼容 /embeddings 批量调用；任何异常向上抛，由调用方降级 hash。
    返回与 texts 等长的向量列表。熔断期内直接抛（不发外呼）。"""
    global _embed_down_until
    if not _EMBED_URL or time.time() < _embed_down_until:
        raise OSError('embed remote disabled or circuit-open')
    import urllib.request
    url = _EMBED_URL.rstrip('/') + '/embeddings'
    headers = {'Content-Type': 'application/json'}
    if _EMBED_KEY:
        headers['Authorization'] = 'Bearer ' + _EMBED_KEY
    out = []
    for i in range(0, len(texts), _EMBED_BATCH):
        body = json.dumps({'model': _EMBED_MODEL,
                           'input': texts[i:i + _EMBED_BATCH]}).encode('utf-8')
        req = urllib.request.Request(url, data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=_EMBED_TIMEOUT) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        arr = sorted(data.get('data') or [], key=lambda x: x.get('index', 0))
        out.extend(d['embedding'] for d in arr)
    return out


def _cosine(a, b):
    return sum(x * y for x, y in zip(a, b))


def _chunks(text):
    """滑窗分块。"""
    text = re.sub(r'\n{3,}', '\n\n', text.strip())
    if len(text) <= CHUNK_SIZE:
        return [text] if text else []
    out = []
    for i in range(0, len(text), CHUNK_STEP):
        c = text[i:i + CHUNK_SIZE]
        if len(c) >= 80 or i == 0:
            out.append(c)
        if i + CHUNK_SIZE >= len(text):
            break
    return out


# 索引重建/落盘互斥：并发 _build_index 会同时读写 _vector_index.json（读半截/互相覆盖）
_IDX_LOCK = threading.Lock()

# 进程内索引缓存：搜索热路径免反复 json.load（落盘文件 mtime 变了才重读）
_IDX_MEM = {'mtime': -1.0, 'idx': None}


def _load_index():
    try:
        mt = os.path.getmtime(INDEX_PATH)
    except OSError:
        mt = -1.0
    if _IDX_MEM['idx'] is not None and abs(_IDX_MEM['mtime'] - mt) < 0.5:
        return _IDX_MEM['idx']
    idx = {}
    if mt >= 0:
        try:
            with open(INDEX_PATH, 'r', encoding='utf-8') as f:
                idx = json.load(f)
        except (OSError, ValueError):
            idx = {}
    _IDX_MEM['mtime'] = mt
    _IDX_MEM['idx'] = idx
    return idx


def _walk_mds():
    """【v2 修 bug】全量遍历 MEM_DIRS（含子目录）。
    yield (base_dir, fn, path, key)；key 顶层=文件名（向后兼容 v1 索引），
    子目录=相对路径 posix 风格（跨目录同名不再覆盖）。"""
    for base in MEM_DIRS:
        nb = os.path.normpath(base)
        for dp, dns, fns in os.walk(nb):
            dns[:] = [d for d in dns if not d.startswith('.')]
            for fn in fns:
                if not fn.endswith('.md') or fn == '_vector_index.json':
                    continue
                p = os.path.join(dp, fn)
                if os.path.normpath(dp) == nb:
                    key = fn
                else:
                    key = os.path.relpath(p, nb).replace('\\', '/')
                yield nb, fn, p, key


def _recompute_df(idx):
    """全库 BM25 统计（DF + 块总数），纯内存重算，毫秒级，随每次增量自动纠偏。"""
    df = {}
    n = 0
    for k, rec in idx.items():
        if k.startswith('_') or not isinstance(rec, dict):
            continue
        for c in (rec.get('chunks') or []):
            n += 1
            for t in set(_tokens(c.get('text') or '')):
                df[t] = df.get(t, 0) + 1
    idx['_df'] = df
    idx['_n'] = n
    idx['_v'] = _IDX_VERSION


def _build_index(force=False):
    """v2 增量构建索引（含子目录）：{key: {mtime, chunks, dir, rel}} + '_df'/'_n'/'_v'。
    旧格式索引（无 _v 或 _v!=2）自动全量重建一次。"""
    with _IDX_LOCK:
        idx = {} if force else _load_index()
        # 旧格式（v1 无 _v / 非 v2 格式）或损坏：弃用重建（升级后首次触发，秒级）
        if idx.get('_v') != _IDX_VERSION:
            idx = {}
        changed = False
        # 【v2.1 容量守门】大文件直接跳过不索引（40MB 转储类雷区文件零成本防炸）
        quota = {'left': MAX_TOTAL_CHUNKS}
        skipped = 0
        for base, fn, p, key in _walk_mds():
            if MAX_FILE_BYTES and os.path.getsize(p) > MAX_FILE_BYTES:
                skipped += 1
                continue
            mt = os.path.getmtime(p)
            rec = idx.get(key)
            if rec and isinstance(rec, dict) and abs(rec.get('mtime', 0) - mt) < 1 \
                    and rec.get('dir') == base:
                quota['left'] -= len(rec.get('chunks') or [])
                continue
            try:
                with open(p, 'r', encoding='utf-8', errors='ignore') as f:
                    text = f.read()
            except OSError:
                continue
            cts = _chunks(text)
            if len(cts) > MAX_CHUNKS_PER_FILE:
                cts = cts[:MAX_CHUNKS_PER_FILE]   # 长文件截前 N 块（防单文件吃光全库配额）
            if quota['left'] <= 0:
                skipped += 1
                continue
            if len(cts) > quota['left']:
                cts = cts[:quota['left']]
            quota['left'] -= len(cts)
            changed = True
            chunks = None
            if _EMBED_URL and cts:
                # 外部 embedding：批量化；失败降级 hash（检索永不因外网挂掉）
                try:
                    embs = _remote_embed(cts)
                    chunks = [{'text': c, 'vec': embs[j]} for j, c in enumerate(cts)]
                except (OSError, ValueError, KeyError) as e:
                    global _embed_down_until
                    _embed_down_until = time.time() + 600
                    log.warning('remote embed failed, fallback to hash: %r' % e)
            if chunks is None:
                chunks = [{'text': c, 'vec': _quant(_hash_vec(_tokens(c)))}
                          for c in cts]
            idx[key] = {'mtime': mt, 'chunks': chunks, 'dir': base,
                        'rel': fn if key == fn else key}
        # 清理已删除/超限被跳过文件的旧条目（按各条目所属目录匹配）
        known = set()
        for base, _fn, p, key in _walk_mds():
            if MAX_FILE_BYTES and os.path.getsize(p) > MAX_FILE_BYTES:
                continue
            known.add((os.path.normpath(base), key))
        for k in list(idx):
            if k.startswith('_'):
                continue
            rec = idx[k]
            dk = (os.path.normpath(rec.get('dir') or MEM_DIRS[0]) if isinstance(rec, dict) else '', k)
            if dk not in known:
                del idx[k]
                changed = True
        # 索引条目上限：超限按 mtime 倒序只保留最近 _IDX_KEEP 条
        files = [k for k in idx if not k.startswith('_')]
        if len(files) > _IDX_MAX_ENTRIES:
            _order = sorted(files,
                            key=lambda k: (idx[k].get('mtime', 0)
                                           if isinstance(idx[k], dict) else 0),
                            reverse=True)
            for k in _order[_IDX_KEEP:]:
                del idx[k]
            changed = True
        if changed or '_df' not in idx:
            _recompute_df(idx)
            try:
                # tmp + os.replace 原子落盘：避免并发读索引时读到半截文件
                tmp = INDEX_PATH + '.tmp.%d' % threading.get_ident()
                with open(tmp, 'w', encoding='utf-8') as f:
                    json.dump(idx, f, ensure_ascii=False)
                os.replace(tmp, INDEX_PATH)
                _IDX_MEM['mtime'] = os.path.getmtime(INDEX_PATH)
                _IDX_MEM['idx'] = idx   # 同步进程内缓存，热路径免重读
            except OSError:
                pass
        return idx


def _bm25(qtok, chunks, df, n_blocks):
    """真 BM25（k1=1.5 b=0.75，含文档长度归一化）。avgdl 取本文件块均值（块内相对
    打分后 min-max 归一 0~1，与 cosine 同尺度混合）；IDF 用全库 _df/_n。"""
    tfs, dls = [], []
    for c in chunks:
        toks = _tokens(c.get('text') or '')
        tf = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        tfs.append(tf)
        dls.append(len(toks))
    avgdl = max((sum(dls) / len(dls)) if dls else 1.0, 1.0)
    scores = []
    for tf, dl in zip(tfs, dls):
        norm = BM25_K1 * (1 - BM25_B + BM25_B * dl / avgdl)
        s = 0.0
        for t in qtok:
            f = tf.get(t, 0)
            if not f or not df.get(t):
                continue
            s += (f * (BM25_K1 + 1) / (f + norm)
                  * math.log(1 + (n_blocks - df[t] + 0.5) / (df[t] + 0.5)))
        scores.append(s)
    mx = max(scores) if scores else 0.0
    return [s / mx for s in scores] if mx > 0 else [0.0] * len(scores)


def _mmr(cands, k, lam=None):
    """MMR 多样性重排：块级 bigram 集合 Jaccard 相似度去冗余。"""
    lam = MMR_LAMBDA if lam is None else lam
    selected, rest = [], list(cands)
    cache = {}

    def _sim(a, b):
        ka = (a['path'], a['chunk'])
        kb = (b['path'], b['chunk'])
        ta = cache.get(ka)
        if ta is None:
            ta = cache[ka] = set(_tokens(a['snippet']))
        tb = cache.get(kb)
        if tb is None:
            tb = cache[kb] = set(_tokens(b['snippet']))
        if not ta or not tb:
            return 0.0
        return len(ta & tb) / len(ta | tb)

    while rest and len(selected) < k:
        best, best_v = None, -1e9
        for c in rest:
            m = max((_sim(c, s) for s in selected), default=0.0)
            v = lam * c['score'] - (1 - lam) * m
            if v > best_v:
                best, best_v = c, v
        selected.append(best)
        rest.remove(best)
    return selected


def search_memory(query, top_k=None):
    """混合检索记忆库。query 必填，top_k 默认 TOP_K。API 与 v1 兼容。"""
    global _embed_down_until
    if not str(query or '').strip():
        return {'_ok': False, 'error': 'query 不能为空'}
    top_k = int(top_k or TOP_K)
    idx = _build_index()
    qtok = _tokens(query)
    # 查询向量：配置了外部 embedding 且熔断未开时优先走远端，失败静默降级 hash
    qv = None
    if _EMBED_URL and time.time() >= _embed_down_until:
        try:
            qv = _remote_embed([query])[0]
        except (OSError, ValueError, KeyError, IndexError) as e:
            _embed_down_until = time.time() + 600
            log.warning('remote embed(query) failed, fallback hash: %r' % e)
    if qv is None:
        qv = _hash_vec(qtok)
    # 索引向量是 int8 量化值：恢复为 0~1 区间浮点（/127 后即 L2 归一化，检索排序不变）
    Q = 127.0 * 127.0
    df = idx.get('_df') or {}
    n_blocks = int(idx.get('_n') or 0)
    scored = []
    for key, rec in idx.items():
        if key.startswith('_') or not isinstance(rec, dict):
            continue
        chunks = rec.get('chunks') or []
        fpath = os.path.join(rec.get('dir') or MEM_DIRS[0], rec.get('rel') or key)
        decay = _aging_factor(fpath)
        bms = _bm25(qtok, chunks, df, n_blocks)
        for ci, c in enumerate(chunks):
            cv = c.get('vec')
            if not cv:
                continue
            sv = _cosine(qv, cv) / Q
            raw = W_VEC * sv + W_BM25 * bms[ci]
            score = raw * decay
            # 【D4】衰减后不得因固定阈值把老记忆整条滤没：按衰减比例放宽门槛
            if score > 0.05 * max(decay, 0.25):
                scored.append({'file': os.path.basename(key), 'path': key,
                               'chunk': ci, 'score': round(score, 4),
                               'snippet': (c.get('text') or '')[:300],
                               **({'aged': round(decay, 3)} if decay < 0.999 else {})})
    scored.sort(key=lambda x: -x['score'])
    # 候选池 3×top_k 进 MMR 去冗余（不足则全量）
    pool = scored[:max(top_k * 3, top_k)]
    hits = _mmr(pool, top_k)
    return {'_ok': True, 'total': len(scored), 'hits': hits,
            'note': '全文请用 project_record read 按 file 名取（子目录文件按 path 取）'}


def run(args):
    return search_memory(str(args.get('query') or ''), args.get('top_k'))


if __name__ == '__main__':
    import sys
    q = ' '.join(sys.argv[1:]) or '沙箱'
    r = search_memory(q)
    log.info(json.dumps(r, ensure_ascii=False, indent=1)[:2000])
