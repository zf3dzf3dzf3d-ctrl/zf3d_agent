# -*- coding: utf-8 -*-
"""web_seed：外部网站知识预采集通道（用户令 2026-11-27：矩阵要能「通过其他网站提前获取能力」）。

采集→切条→过门→上纸 全链 deterministic（零 LLM）：
1. fetch(url)     纯 urllib 抓公开网页（UA 自报家门，超时可调，绝不绕付费墙/登录墙）
2. extract(html)  正则剥 script/style/noscript/注释/标签 → 纯文本（无 bs4 依赖，零新装包）
3. to_qa(text)    定义句启发式切条 v3：主语净化（禁状语前缀/子句标点/尾部状语/引用标记/重复别名/内嵌子句）→ (什么是X?, 定义句)
4. feed_web(...)  门序与 ingest_v2 同口径：问句门→答案门→隐私硬门→paper._key 幂等→live.learn_full

母体法则继承：
- 只抓公开内容；节流（页间 sleep ≥1s，默认 ≤5 页）；不爬全站，只抓给定 URL 清单；
- 隐私硬门先于一切：apikey/token/password/Bearer/URL嵌凭据 命中整对丢弃；
- 沙箱落档 runs/，不触碰生产仓；账目逐项计数可审计；重跑幂等（paper._key 去重）。

诚实边界：web_seed 只保证「外部来源知识可入库、同口径问法可查」；
跨问法语义泛化是 bravo 语义线（paper_semantic）的职责，本通道不越界。
"""
import html as html_mod
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from ingest_v2 import privacy_hit, looks_like_question, clean_answer  # 门函数同源复用
import live

# ---- 纪律常量 ----
MAX_PAGES = 5          # 单次采集页数上限（节流红线）
PAGE_SLEEP = 1.0       # 页间隔秒数
UA = "zf3d-matrix-web_seed/1.0 (local research; polite; no-crawl)"

# ---- 正文提取（正则版，无 bs4）----
TAG_BLOCK = re.compile(r"(?is)<(script|style|noscript|svg|head|iframe)\b[^>]*>.*?</\1\s*>")
TAG_COMMENT = re.compile(r"(?s)<!--.*?-->")
TAG_ALL = re.compile(r"(?s)<[^>]+>")
WS = re.compile(r"[ \t\r\f\v]+")

# ---- 定义句切条 ----
SENT_SPLIT = re.compile(r"[。！？!?\n；;]+")
DEF_MARKS = ("称为", "定义为", "是", "指")
STRIP_TAIL = " ，,、的这那其该被指"

# ---- v2 主语净化（2026-11-28 值守轮：v1 演示 report 实锤三类坏主语）----
# 实证坏例（matrix/runs/web_seed_20261127_202800/report.json）：
#   「什么是由于 训练集 （training sets）？」← 连词/状语开头
#   「什么是取而代之？」← 习语+「是」伪主语
#   「什么是在这一背景下，泛化指？」← 状语开头 + 主语带子句标点
SUBJ_STOP_PREFIX = (
    "由于", "因为", "所以", "因此", "如果", "虽然", "然而", "但是", "不过",
    "而且", "并且", "取而代之", "换言之", "也就是说", "一般来说", "通常",
    "在这", "在此", "在该", "事实上", "实际上", "此外", "另外", "首先",
    "其次", "最后", "目前", "当时", "例如", "比如", "其中", "无论", "尽管",
    "除非", "关于", "对于", "通过", "根据", "按照", "随着", "作为",
    "它", "它们", "该", "这", "那", "其",
    # v3 追加（2026-11-28 遗漏巡检轮：沙箱 paper.json web_seed_20261128_084037 实锤新坏主语类）
    "另", "与", "他", "她", "后来", "如今", "现在", "同时", "于是",
    "从而", "因而", "对此", "对这", "大多数", "有些", "一些", "某些",
    "些", "表明", "包括", "相比", "鉴于",
    # v3c 补单字前缀（v3 E2E 重采实锤漏网：「什么是当目标变量？」「什么是中最常见的形式？」）
    "当", "中", "在", "把", "将", "从", "向", "于", "至", "由",
    # v4 缩写/记号引导词禁前缀（v3c E2E 实锤：「什么是缩写？」孤儿缩写条全拦）
    "缩写", "记号", "简称",
)
SUBJ_CLAUSE_PUNCT = re.compile(r"[，,、；;：:。！？!\?\"“”‘’《》]")


# ---- v3 主语净化追加（2026-11-28 遗漏巡检轮：43 条沙箱 rules 实锤四类残留：尾部状语/引用标记/重复别名/内嵌子句）----
SUBJ_TAIL_BAD = (
    "也", "都", "还", "就", "即", "才", "又", "再", "便", "而", "并",
    "通常", "主要", "一般", "常常", "往往", "仍然", "依然", "亦", "总",
    "均", "大致", "大体", "被认为", "被看作", "被视作", "认为", "看作",
    "视作", "所谓", "上",
)
SUBJ_MID_BAD = (  # 主语内部含句间连接词/内嵌谓语残迹 = 主语跨句或跨子句截断
    "不仅", "不但", "而是", "而且", "然而", "但是", "因此", "所以",
    "因为", "由于", "于是", "然后", "从而", "因而", "有一个", "有一种",
)
SUBJ_CITE = re.compile(r"\[\d+\]")                 # 引用标记残留（「[11][11]他们的…」）
SUBJ_DUP_ALIAS = re.compile(r"^(.+?)（(.+?)）\1$")  # 「学习规则（lr）学习规则」重复别名假条
SUBJ_INSERT_TAIL = re.compile(                     # v3b 插入语救援：主语尾部「(状语)(被)认为/看作/视作」
    r"(?:通常|一般|常常|往往|经常|总|一直|往往|往往|最早|早期)?被?(?:认为|看作|视作)$"
)


def _subj_ok(c):
    """主语净化 v3（确定性可单测）：v2 禁状语/连词/代词前缀 + 禁子句标点，v3 追加
    禁尾部状语残留 / 禁内部连接词与内嵌谓语 / 禁引用标记 / 禁括号不配对 / 禁重复别名。"""
    if not c:
        return False
    for p in SUBJ_STOP_PREFIX:
        if c.startswith(p):
            return False
    if SUBJ_CLAUSE_PUNCT.search(c) or "——" in c:
        return False
    for t in SUBJ_TAIL_BAD:
        if c.endswith(t):
            return False
    for m in SUBJ_MID_BAD:
        if m in c:
            return False
    if SUBJ_CITE.search(c):
        return False
    if c.count("（") != c.count("）") or c.count("(") != c.count(")"):
        return False
    if SUBJ_DUP_ALIAS.match(c):
        return False
    return True

PRIVACY_SKIP = privacy_hit  # 语义别名：整对丢弃


def _paren_shrink(c):
    """v4 括号收缩：剥掉候选主语里的括号段与首尾空白（确定性）。"""
    c2 = re.sub(r"[（(][^（()）]*[)）]", " ", c or "")
    return c2.strip(STRIP_TAIL + " ")


def fetch(url, timeout=10):
    """抓单个公开网页 → 解码文本。失败抛异常由调用方记账。

    v2 (2026-11-28)：URL 归一化——裸中文路径 percent-encoding（实测中文裸 URL
    urlopen 直接抛错被 crawl 记 None，5/5 全灭；已编码/ASCII URL 幂等不受影响）。
    """
    url = urllib.parse.quote(url, safe=":/?#[]@!$&()*+,;=%")
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


def extract_main(html_text):
    """HTML → 纯文本：剥块级噪声标签→注释→所有标签→实体解码→空白规整。"""
    t = TAG_BLOCK.sub(" ", html_text)
    t = TAG_COMMENT.sub(" ", t)
    t = TAG_ALL.sub(" ", t)
    t = html_mod.unescape(t)
    t = WS.sub(" ", t)
    return t.strip()


def to_qa(text, max_items=30, lo=40, hi=300):
    """定义句启发式切条 → [(q, a)]。确定性：句长 [40,300] + 定义标记 + 主语 [2,30] 字；v3 主语净化（首个干净候选胜出，脏候选顺延下一标记）。"""
    out, seen = [], set()
    for sent in SENT_SPLIT.split(text or ""):
        s = sent.strip()
        if not (lo <= len(s) <= hi):
            continue
        if privacy_hit(s):
            continue
        subj = None
        for m in ("称为", "定义为", "是", "指"):
            idx = s.find(m)
            if idx > 0:
                cand = s[:idx].strip(STRIP_TAIL)
                if 2 <= len(cand) <= 30 and _subj_ok(cand):
                    subj = cand
                    break
                # v3b 插入语救援：「X（通常）(被)认为是…」→ 剥插入语取 X（脏候选不整句丢弃，可救则救）
                m_ins = SUBJ_INSERT_TAIL.search(cand) if 2 <= len(cand) <= 30 else None
                if m_ins:
                    cand2 = cand[:m_ins.start()].strip(STRIP_TAIL)
                    if 2 <= len(cand2) <= 30 and _subj_ok(cand2):
                        subj = cand2
                        break
        if not subj:
            # v4 括号收缩重试：对每个定义标记的脏候选剥括号降级重试（救「长括号
            # 主体（缩写）…」型坏候选；v3c E2E 实锤弱项①）
            for m4 in ("称为", "定义为", "是", "指"):
                idx4 = s.find(m4)
                if idx4 > 0:
                    cand4 = s[:idx4].strip(STRIP_TAIL)
                    if not (2 <= len(cand4) <= 30):
                        continue
                    shr = _paren_shrink(cand4)
                    if 2 <= len(shr) <= 30 and _subj_ok(shr):
                        subj = shr
                        break
        if not subj:
            # v4 代词头转写：候选以代词/指示词开头被拦时（v3c E2E 实锤
            # 「什么是些深度学习算法也？」型——原句「这些深度学习算法也是…」），
            # 剥代词前缀（长词优先）+剥尾部虚词后重试（确定性启发式）
            for m5 in ("称为", "定义为", "是", "指"):
                idx5 = s.find(m5)
                if idx5 > 0:
                    cand5 = s[:idx5].strip(STRIP_TAIL)
                    if not (2 <= len(cand5) <= 30):
                        continue
                    body = cand5
                    for pfx in ("这些", "那些", "这个", "那个", "上述", "它", "它们", "该", "此", "其", "这", "那"):
                        if body.startswith(pfx):
                            body = body[len(pfx):]
                            break
                    body = body.rstrip("也也都还就即才又再便")
                    if 2 <= len(body) <= 30 and _subj_ok(body):
                        subj = body
                        break
        if not subj:
            continue
        q = "什么是%s？" % subj
        if q in seen:
            continue
        seen.add(q)
        out.append((q, s))
        if len(out) >= max_items:
            break
    return out


def crawl(urls, max_pages=MAX_PAGES, sleeper=time.sleep):
    """按清单抓取（节流：页间 sleep；失败不中断，文本记 None 由账目计数）。"""
    got = []
    for url in list(urls)[:max_pages]:
        try:
            got.append((url, extract_main(fetch(url))))
        except (urllib.error.HTTPError, urllib.error.URLError, OSError, ValueError):
            got.append((url, None))
        sleeper(PAGE_SLEEP)
    return got


def feed_web(paper, skill, ifes, pairs, src_tag, acct):
    """条目喂食：门序与 ingest_v2.feed_pairs 完全同口径，live.learn_full 同出口。"""
    for q, a in pairs:
        acct["scanned"] += 1
        if not looks_like_question(q):
            acct["skip_not_question"] += 1
            continue
        a2 = clean_answer(a)
        if a2 is None:
            acct["skip_bad_answer"] += 1
            continue
        if privacy_hit(q) or privacy_hit(a2):
            acct["skip_privacy"] += 1
            continue
        key = paper._key(q)
        if key in paper.rules:
            acct["skip_already_on_paper"] += 1
            continue
        rr = live.learn_full(paper, skill, q, a2, source=src_tag)
        acct["pairs"] += 1
        acct["fed"] += 1
        if rr["rule"] == "added":
            acct["rule_added"] += 1
        elif rr["rule"] == "updated":
            acct["rule_updated"] += 1
        if rr["entity"]:
            acct["entity_new"] += 1
        if len(acct["samples"]) < 10:
            acct["samples"].append([q[:60], a2[:80]])
        ifes.append(src_tag, {"q": q[:120], "rule": rr["rule"]})
