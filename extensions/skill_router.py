#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extensions/skill_router.py - 技能多信号评分路由器（2026-12-05 技能体系超级进化·bravo 席）

对标（世界顶级案例）：
  - Anthropic Agent Skills（2025-10 工程文 / 2025-12-18 开放标准）：技能元数据路由 + 渐进披露；
  - LangGraph / LlamaIndex 路由思想：意图 → 子图/索引选择；
  - Cursor Rules / Aider conventions：按上下文信号加载规则，而非全量常驻。
本系统旧 match() 痛点：纯子串命中即停（字典序偏置）、无热度、无阈值、无模糊容错。

四信号评分（各 0~1 归一加权，总分 S）：
  S = 1.00 * trigger   当前输入中触发词/技能名命中强度（子串=1.0，字符覆盖≥0.8=0.6，技能名=0.9）
    + 0.35 * ctx       近邻上下文（上一轮工具结果/摘要）弱命中
    + 0.25 * use       历史使用频次（min(count,10)/10）
    + 0.20 * rec       最近使用时间衰减（exp(-小时/24)，约 1 天衰减到 0.37）
  入选阈值 TRIGGER_GATE = 0.35；autoInject 技能无条件入选（调用方保证排最前）。

学习闭环（B4）：
  - record_use(sid)      使用统计 +1（落盘 extensions/skills/_stats.json）
  - learn_trigger(sid,w) 触发词回流（追加 <skill_dir>/_learned.json，去重上限20条）
  - route() 评分时自动合并 _learned.json 的学习触发词 → 越用越准

失败降级：route() 任何异常返回 None，调用方（skills.match）回退旧版纯子串，绝不炸主链路。
开关：环境变量 ZF_SKILL_ROUTER=0 时 route() 恒返回 None（整体回退旧行为）。

边界纪律：
  - 只读 extensions.skills 公开 API（list_skills），不改技能资产文件；
  - _stats.json 落 extensions/skills/ 下（'_' 前缀文件，_ensure 指纹不含它，不引发重扫）；
  - _learned.json 是普通文件不是目录，不影响 _scan 目录发现。
"""

import os
import json
import math
import time
import threading

_DIR = os.path.dirname(os.path.abspath(__file__))
_SKILLS_DIR = os.path.join(_DIR, 'skills')
_STATS_PATH = os.path.join(_SKILLS_DIR, '_stats.json')
_LOCK = threading.Lock()

# ---- 评分权重（集中定义便于调参/测试） ----
W_TRIGGER, W_CTX, W_USE, W_REC = 1.0, 0.35, 0.25, 0.20
TRIGGER_GATE = 0.35          # 入选总分阈值
_CHAR_COVER = 0.8            # 触发词字符覆盖率 ≥ 此值算弱命中（零依赖模糊）
_LEARN_MAX = 20              # 每技能学习触发词上限
_LEARN_W_MAX = 24            # 学习触发词长度上限

# 最近一次匹配缓存（legacy：前端注入路径的调试/兼容视图；执行闸门已改用下方会话态）
_LAST_MATCH = {'ids': [], 'ts': 0.0}
_LAST_TTL = 120.0

# 会话级匹配态（2026-12-05 跨会话串扰根治：白名单数据流跟会话键走，不共享全局缓存）
_SESSION_MATCH = {}       # sess_key -> {'ids': [...], 'ts': float}
_SESSION_TTL = 300.0      # 会话态有效期（秒），过期视为未匹配
_SESS_LOCK = threading.Lock()


# ---------- 使用统计（B3 落盘层） ----------

def _stats_load():
    try:
        with open(_STATS_PATH, 'r', encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _stats_save(d):
    try:
        os.makedirs(_SKILLS_DIR, exist_ok=True)
        tmp = _STATS_PATH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, _STATS_PATH)
        return True
    except Exception:
        return False


def record_use(sid, n=1):
    """技能被实际使用 +1（HTTP /api/skill/stats/record 或调用方直调）。"""
    sid = str(sid or '').strip()
    if not sid or sid != os.path.basename(sid) or sid.startswith(('_', '.')):
        return False
    with _LOCK:
        d = _stats_load()
        ent = d.get(sid) if isinstance(d.get(sid), dict) else {}
        ent['use_count'] = int(ent.get('use_count') or 0) + int(n)
        ent['last_used_at'] = time.time()
        d[sid] = ent
        ok = _stats_save(d)
    return ok


def get_stats():
    """只读返回全部使用统计（HTTP /api/skill/stats）。"""
    with _LOCK:
        return _stats_load()


_AUTO_DEBOUNCE = {}   # sid -> last_auto_record_ts（match() 自动记录去抖）


def record_hits(ids, debounce_sec=3600, now_ts=None):
    """match() 路由命中后自动记录使用统计（带去抖，非 autoInject 常驻技能才计）。
    供 extensions.skills.match 调用；任何异常吞掉不影响主链路。"""
    now_ts = float(now_ts or time.time())
    out = []
    for sid in (ids or []):
        sid = str(sid or '').strip()
        if not sid:
            continue
        with _LOCK:
            if now_ts - _AUTO_DEBOUNCE.get(sid, 0) < debounce_sec:
                continue
            _AUTO_DEBOUNCE[sid] = now_ts
        try:
            sks = None
            from extensions.skills import list_skills as _ls
            sks = _ls()
            if (sks.get(sid) or {}).get('autoInject'):
                continue  # 常驻技能不计热度（否则统计恒满格无区分度）
        except Exception:
            pass
        try:
            if record_use(sid):
                out.append(sid)
        except Exception:
            pass
    return out


def learn_trigger(sid, trigger):
    """触发词回流（自学习）：写 <skill_dir>/_learned.json，route() 评分时自动合并。"""
    sid = str(sid or '').strip()
    w = str(trigger or '').strip()
    if not sid or sid != os.path.basename(sid) or sid.startswith(('_', '.')):
        return False, 'bad sid'
    if not w or len(w) > _LEARN_W_MAX or any(c in w for c in '\\/:*?"<>|\n\r\t'):
        return False, 'bad trigger'
    ldir = os.path.join(_SKILLS_DIR, sid)
    if not os.path.isdir(ldir):
        return False, 'skill dir not found'
    lp = os.path.join(ldir, '_learned.json')
    with _LOCK:
        try:
            with open(lp, 'r', encoding='utf-8') as f:
                d = json.load(f)
            if not isinstance(d, dict):
                d = {}
        except Exception:
            d = {}
        ws = d.get('triggers') if isinstance(d.get('triggers'), list) else []
        if w in ws:
            return True, 'exists'
        ws = ([w] + ws)[:_LEARN_MAX]
        d = {'triggers': ws, 'updated': time.time()}
        try:
            tmp = lp + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False, indent=1)
            os.replace(tmp, lp)
            return True, 'learned'
        except Exception as e:
            return False, str(e)


def _learned_triggers(sid):
    lp = os.path.join(_SKILLS_DIR, sid, '_learned.json')
    try:
        with open(lp, 'r', encoding='utf-8') as f:
            d = json.load(f)
        ws = d.get('triggers') if isinstance(d, dict) else None
        return ws if isinstance(ws, list) else []
    except Exception:
        return []


# ---------- 语义路由层（P2-1：字符 n-gram 余弦，零依赖同义改写补位） ----------

_SEM_SCALE = 0.85           # 语义命中得分缩放（略低于精确子串 1.0）
_SEM_MIN = 0.12             # 语义相似度≥此值才算有效补位（bravo 2026-12-13：char n-gram 余弦对中文同义改写实测仅 0.08~0.25，原 0.45 等于禁用；阈值下调到实测可达区间，配合 _SEM_SCALE 放大仍保持防误报）
_SEM_COV_CAP = 0.78         # 二元组覆盖率封顶（语序变化≠精确匹配，略高于字符覆盖0.6）
_VEC_CACHE = {}             # (kind,key) -> Counter（技能侧向量缓存，进程级）
_VEC_LOCK = threading.Lock()
_NGRAM_MAX_LEN = 64         # 参与向量化文本长度上限（防超长输入拖慢）


def _ngrams(text, ns=(2, 3)):
    """字符 n-gram 集合（中文友好：无需分词；纯空格/单字符文本返回空）。"""
    t = ''.join((text or '').split())[:_NGRAM_MAX_LEN]
    if len(t) < 2:
        return []
    out = []
    for n in ns:
        out.extend(t[i:i + n] for i in range(len(t) - n + 1))
    return out


def _vec(text, cache_key=None):
    """文本 → n-gram 计数向量；cache_key 命中进程级缓存（技能侧词表复用）。"""
    if cache_key is not None:
        with _VEC_LOCK:
            v = _VEC_CACHE.get(cache_key)
        if v is not None:
            return v
    from collections import Counter
    v = Counter(_ngrams(text))
    if cache_key is not None:
        with _VEC_LOCK:
            if len(_VEC_CACHE) > 4000:   # 容量守卫
                _VEC_CACHE.clear()
            _VEC_CACHE[cache_key] = v
    return v


def _cosine(a, b):
    """余弦相似度（Counter 向量，0~1；零向量=0）。"""
    if not a or not b:
        return 0.0
    dot = sum(c * b.get(g, 0) for g, c in a.items())
    if dot <= 0:
        return 0.0
    na = math.sqrt(sum(c * c for c in a.values()))
    nb = math.sqrt(sum(c * c for c in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def _bigram_cov(word, text):
    """触发词字符二元组在文本中的覆盖率（P2-1 语序鲁棒层：'文档同步'vs'帮我文档同步一下'）。"""
    t = ''.join((text or '').split())
    w = ''.join((word or '').split())
    if len(w) < 2 or not t:
        return 0.0
    gs = [w[i:i + 2] for i in range(len(w) - 1)]
    return sum(1 for g in gs if g in t) / float(len(gs))


def _sem_strength(word, text, cache_key=None):
    """触发词与输入的语义相似度（P2-1：n-gram 余弦 与 二元组覆盖率 取 max，0~1）。"""
    if not word or not text:
        return 0.0
    return max(_cosine(_vec(word, cache_key), _vec(text)),
               min(_bigram_cov(word, text), _SEM_COV_CAP))


# ---------- 市场先验（P2-2：popularity 字段 + 可选市场表，缺数据回退 0） ----------

_POP_CACHE = {}             # sid -> (mtime, popularity)
_POP_LOCK = threading.Lock()
_MARKET_PATH = os.path.join(_SKILLS_DIR, '_market.json')   # 可选市场表：{sid: {popularity, installs, rating}}


def _read_frontmatter_popularity(sk):
    """从技能目录 SKILL.md frontmatter 读 popularity（0~1，缺省 0）；mtime 缓存。"""
    sid = sk.get('id') or ''
    md = sk.get('path') or os.path.join(_SKILLS_DIR, sid, 'SKILL.md')
    try:
        mtime = os.path.getmtime(md)
    except Exception:
        return 0.0
    with _POP_LOCK:
        ent = _POP_CACHE.get(sid)
        if ent and ent[0] == mtime:
            return ent[1]
    pop = 0.0
    try:
        with open(md, 'r', encoding='utf-8', errors='ignore') as f:
            head = f.read(2048)
        for line in head.splitlines():
            s = line.strip()
            if s.startswith('---'):
                continue
            if ':' in s and s.split(':', 1)[0].strip().lower() == 'popularity':
                raw = s.split(':', 1)[1].split('#', 1)[0].strip()   # 行内注释剥离（0.8   # comment）
                try:
                    pop = max(0.0, min(1.0, float(raw)))
                except Exception:
                    pop = 0.0
                break
            if s and not s.startswith(('---', '#', '-', '>')) and ':' not in s:
                break   # frontmatter 结束（粗判定）
    except Exception:
        pop = 0.0
    with _POP_LOCK:
        _POP_CACHE[sid] = (mtime, pop)
    return pop


def _market_prior(sid):
    """可选市场表 _market.json 先验（未来市场上线自动生效）；缺文件/缺条目回退 0。"""
    try:
        with open(_MARKET_PATH, 'r', encoding='utf-8') as f:
            d = json.load(f)
        ent = d.get(sid) if isinstance(d, dict) else None
        if isinstance(ent, dict):
            return max(0.0, min(1.0, float(ent.get('popularity') or 0)))
        if isinstance(ent, (int, float)):
            return max(0.0, min(1.0, float(ent)))
    except Exception:
        pass
    return 0.0


def _popularity(sk):
    """市场先验合成：max(frontmatter popularity, _market.json)。两处都无 → 0（回退现状）。"""
    sid = sk.get('id') or ''
    return max(_read_frontmatter_popularity(sk), _market_prior(sid))


# ---------- 阈值自适应（P2-3：决策滑窗回流，gate 在 [_GATE_MIN,_GATE_MAX] 浮动） ----------

_GATE_MIN, _GATE_MAX = 0.25, 0.55
_GATE_STEP = 0.02
_GATE_DEFAULT = TRIGGER_GATE
_GATE_PATH = os.path.join(_SKILLS_DIR, '_gate.json')       # 持久化（'_' 前缀不引发重扫）
_GATE_LOCK = threading.Lock()
_GATE_STATE = {'gate': None, 'loaded': False}
_DECISIONS = []            # 决策滑窗 [{'ts','top','n'}...]，内存即可（调参依据不持久化）
_DEC_WIN = 50              # 滑窗取样条数
_IDLE_HI = 0.60            # 空转率上限：超过且差一点达标 → 降门槛
_HIT_HI = 0.90             # 入选率上限：几乎每轮都命中 → 升门槛防过度注入


def _gate_load():
    with _GATE_LOCK:
        if _GATE_STATE['loaded']:
            return _GATE_STATE['gate'] if _GATE_STATE['gate'] is not None else _GATE_DEFAULT
        g = _GATE_DEFAULT
        try:
            with open(_GATE_PATH, 'r', encoding='utf-8') as f:
                d = json.load(f)
            v = float(d.get('gate'))
            if _GATE_MIN <= v <= _GATE_MAX:
                g = v
        except Exception:
            pass
        _GATE_STATE['gate'], _GATE_STATE['loaded'] = g, True
        return g


def get_gate():
    """当前生效阈值（route_debug 展示 + 测试用）。"""
    return round(_gate_load(), 4)


def _gate_save(v):
    with _GATE_LOCK:
        _GATE_STATE['gate'] = v
        _GATE_STATE['loaded'] = True
        try:
            tmp = _GATE_PATH + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'gate': round(v, 4), 'updated': time.time()}, f)
            os.replace(tmp, _GATE_PATH)
        except Exception:
            pass


def _note_decision(top_scores, near_scores=None):
    """route() 决策回流：滑窗驱动自适应调 gate（内存滑窗，异常全吞）。
    top_scores=过门候选分数（空列表=本轮空转）；near_scores=未过门候选分数（空转轮传，
    bravo 2026-12-13 修复：原实现只收过门分数，near 恒 0，降门分支死代码）。"""
    try:
        ts = [float(x) for x in (top_scores or [])]
        ns = [float(x) for x in (near_scores or [])]
        with _GATE_LOCK:
            _DECISIONS.append({'ts': time.time(), 'top': max(ts) if ts else 0.0,
                               'n': len(ts), 'near': ns})
            win = _DECISIONS[-_DEC_WIN:]
        if len(win) < _DEC_WIN:
            return   # 样本不足不调
        idle_rounds = [d for d in win if d['n'] == 0]
        idle = len(idle_rounds) / float(len(win))
        hit = 1.0 - idle
        near = 0.0
        if idle_rounds:
            g0 = _gate_load()
            cnt = tot = 0
            for d in idle_rounds:
                for s in d.get('near') or ():
                    tot += 1
                    if 0.0 < s < g0:
                        cnt += 1
            near = cnt / float(tot) if tot else 0.0
        g = _gate_load()
        if idle > _IDLE_HI and near > 0.5 and g > _GATE_MIN:
            _gate_save(max(_GATE_MIN, round(g - _GATE_STEP, 4)))     # 空转多且差一点达标 → 降门槛
        elif hit > _HIT_HI and g < _GATE_MAX:
            avg_top = sum(d['top'] for d in win) / float(len(win))
            if avg_top > g + 0.25:
                _gate_save(min(_GATE_MAX, round(g + _GATE_STEP, 4)))  # 命中过泛 → 升门槛
    except Exception:
        pass


# ---------- 评分核心 ----------

def _hit_strength(kw, text):
    """触发词命中强度：子串=1.0；字符覆盖≥_CHAR_COVER=0.6；否则 0。"""
    kw = (kw or '').strip()
    if not kw or not text:
        return 0.0
    if kw in text:
        return 1.0
    if len(kw) >= 2:
        cover = sum(1 for c in set(kw) if c in text) / float(len(set(kw)))
        if cover >= _CHAR_COVER:
            return 0.6
    return 0.0


def _skill_signals(sk):
    """汇总一个技能的全部路由词：triggers + 学习触发词 + 技能名 + id（名/权重略低）。"""
    words = []
    for w in (sk.get('triggers') or []):
        if w:
            words.append((str(w), 1.0))
    for w in _learned_triggers(sk.get('id') or ''):
        if w:
            words.append((str(w), 0.9))
    name = (sk.get('name') or '').strip()
    if name:
        words.append((name, 0.9))
    sid = (sk.get('id') or '').strip()
    if sid:
        words.append((sid, 0.8))
    return words


def route(text, top_k=3, context_text=None, history_text=None, now_ts=None):
    """多信号评分路由。返回 {'ids': [...], 'scores': {...}, 'detail': {...}}；
    开关关闭/输入为空/无技能达标时返回 None（调用方回退旧逻辑）。
    评分明细 detail 供调试与前端展示（每技能四信号分项）。"""
    if os.environ.get('ZF_SKILL_ROUTER', '').strip() == '0':
        return None
    text = (text or '').strip()
    if not text:
        return None
    now_ts = float(now_ts or time.time())
    skills = None
    try:
        from extensions.skills import list_skills
        skills = list_skills()
    except Exception:
        return None
    if not skills:
        return None
    ctx_t = (context_text or '')
    his_t = (history_text or '')
    stats = get_stats()
    gate = _gate_load()   # P2-3：自适应阈值（决策滑窗回流，0.25~0.55 浮动）

    scored = []
    all_scored = []   # P2-3：未过门候选也记录（bravo 修复 _note_decision 死代码的前提）
    for sid, sk in skills.items():
        # 精确层（子串/字符覆盖）→ 语义层补位（P2-1 同义改写兜底）：逐词 max(exact, sem)，不叠加
        t_best, hit_w, sem_fallback = 0.0, '', False
        for w, base in _skill_signals(sk):
            s = _hit_strength(w, text)
            sem_hit = False
            if s == 0.0:   # 精确层零命中才动语义层（省算力，不降精确层地位）
                sm = _sem_strength(w, text, cache_key=('w' + str(w))) * _SEM_SCALE
                if sm >= _SEM_MIN:
                    s, sem_hit = sm, True
            if s > 0:
                s *= base
                if s > t_best:
                    t_best, hit_w, sem_fallback = s, w, sem_hit   # bravo 修复：标志跟赢家走（原实现被后位弱语义词误置）
        if t_best == 0.0:   # bravo 2026-12-13：词级全零命中才用描述语义兜底（中文同义改写召回，n-gram 无监督）
            desc = (sk.get('description') or '').strip()
            if desc:
                sm = _sem_strength(desc, text, cache_key=('d' + (sk.get('id') or ''))) * _SEM_SCALE * 0.8
                if sm >= _SEM_MIN:
                    t_best, hit_w, sem_fallback = sm, '(desc)', True
        c_best = 0.0
        if ctx_t:
            for w, base in _skill_signals(sk):
                c = _hit_strength(w, ctx_t) * 0.5 * base
                if c > c_best:
                    c_best = c
        if his_t:
            for w, base in _skill_signals(sk):
                c = _hit_strength(w, his_t) * 0.25 * base
                if c > c_best:
                    c_best = c
        st = stats.get(sid) if isinstance(stats.get(sid), dict) else {}
        u_norm = min(int(st.get('use_count') or 0), 10) / 10.0
        # P2-2 市场先验：max(frontmatter popularity, _market.json) 折算进热度，上限 60% 满格（防市场数据把技能「常驻化」）
        pop = _popularity(sk)
        if pop > 0:
            u_norm = max(u_norm, min(0.6, pop * 0.6))
        last = float(st.get('last_used_at') or 0)
        r_norm = math.exp(-max(0.0, now_ts - last) / 3600.0 / 24.0) if last > 0 else 0.0
        total = W_TRIGGER * t_best + W_CTX * c_best + W_USE * u_norm + W_REC * r_norm
        all_scored.append((sid, round(total, 4)))   # P2-3：全量候选（含未过门，滑窗自适应依据）
        if total >= gate:
            scored.append((sid, round(total, 4), {
                'trigger': round(t_best, 3), 'ctx': round(c_best, 3),
                'use': round(u_norm, 3), 'rec': round(r_norm, 3), 'hit': hit_w,
                'sem_fallback': sem_fallback, 'popularity': round(pop, 2)}))   # route_debug 可见语义补位与市场先验

    if not scored:
        _note_matched([])
        all_s = [x[1] for x in all_scored]
        _note_decision([], near_scores=all_s)   # P2-3：空转轮传未过门分数（bravo 修复降门死代码）
        return None
    scored.sort(key=lambda x: (-x[1], x[0]))
    top = scored[:max(1, int(top_k))]
    result = {
        'ids': [s[0] for s in top],
        'scores': {s[0]: s[1] for s in top},
        'detail': {s[0]: s[2] for s in top},
    }
    _note_matched(result['ids'])
    _note_decision([x[1] for x in scored],
                   near_scores=[x[1] for x in all_scored])   # P2-3 决策回流：过门+未过门全量入滑窗
    return result


def _note_matched(ids):
    """记录最近一次路由结果（legacy 兼容/调试视图；执行闸门已改用会话态 API）。"""
    with _LOCK:
        _LAST_MATCH['ids'] = list(ids or [])
        _LAST_MATCH['ts'] = time.time()


def set_session_matched(ids, session_id, box_id):
    """会话态（2026-12-05 跨会话串扰根治）：把一次 match 的命中写入该会话名下。
    数据流：match(session_id, box_id) → set_session_matched → agent_loop 执行闸门
    get_session_whitelist(同键) —— 白名单跟会话键走，他会话怎么 match 都影响不到。"""
    key = '%s|%s' % (str(session_id or ''), str(box_id or ''))
    if not key.strip('|'):
        return
    with _SESS_LOCK:
        _SESSION_MATCH[key] = {'ids': list(ids or []), 'ts': time.time()}
        if len(_SESSION_MATCH) > 2000:   # 容量守卫：长驻进程防膨胀，清最旧 500
            try:
                for k in sorted(_SESSION_MATCH, key=lambda k: _SESSION_MATCH[k]['ts'])[:500]:
                    _SESSION_MATCH.pop(k, None)
            except Exception:
                pass


def get_session_whitelist(session_id, box_id):
    """按会话键取工具白名单。无记录/过期/命中技能未声明 tools → None（无约束）；
    返回 set = 只允许集合内总线工具（执行闸 fail-closed）。"""
    key = '%s|%s' % (str(session_id or ''), str(box_id or ''))
    if not key.strip('|'):
        return None
    with _SESS_LOCK:
        ent = _SESSION_MATCH.get(key)
        if not ent or (time.time() - ent['ts']) > _SESSION_TTL:
            return None
        ids = list(ent.get('ids') or [])
    if not ids:
        return None
    try:
        from extensions.skills import list_skills
        skills = list_skills()
    except Exception:
        return None
    names = set()
    for sid in ids:
        sk = skills.get(sid)
        if sk:
            for t in (sk.get('tools') or []):
                if t:
                    names.add(str(t))
    return names or None


def has_session_match(session_id, box_id):
    """会话键是否有有效（未过期）匹配记录。"""
    key = '%s|%s' % (str(session_id or ''), str(box_id or ''))
    if not key.strip('|'):
        return False
    with _SESS_LOCK:
        ent = _SESSION_MATCH.get(key)
        # 只认非空命中：空记录（ids=[]，如无关消息）不算「已匹配」，
        # 否则会挡住同会话后续轮次的自匹配兜底（run_agent_loop 守卫语义）
        return bool(ent) and bool(ent.get('ids')) and (time.time() - ent['ts']) <= _SESSION_TTL


def active_whitelist(matched_ids=None):
    """[legacy] 全局最近缓存读法（保留给测试/调试 route_debug 用；生产执行闸门
    已改走会话态 get_session_whitelist，防跨会话串扰——alpha 探针 tmp/alpha-crossfeed-probe.py 实证）。"""
    ids = matched_ids
    if ids is None:
        with _LOCK:
            fresh = (time.time() - _LAST_MATCH['ts']) <= _LAST_TTL
            ids = list(_LAST_MATCH['ids']) if fresh else []
    if not ids:
        return None
    try:
        from extensions.skills import list_skills
        skills = list_skills()
    except Exception:
        return None
    names = set()
    for sid in ids:
        sk = skills.get(sid)
        if sk:
            for t in (sk.get('tools') or []):
                if t:
                    names.add(str(t))
    return names or None
