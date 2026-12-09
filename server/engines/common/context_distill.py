# -*- coding: utf-8 -*-
"""
context_distill.py —— HPCD 分层渐进压缩核心模块 v1.1（charlie 交付，组 collab_1796458151267_5c7d）
方案文档：public/项目记录/上下文压缩-HPCD方案-charlie-2026-12-05.md

两大能力（纯规则、零模型依赖、可独立单测）：
1. fact_card(messages)  折叠摘要生成器：替代 agent_loop._fold_history 的「头部180字符盲截」。
   v1.1 核心算法：放弃逐行判定，改为【正则匹配点为中心的窗口抽取】——
   在全文上 finditer 找价值模式命中点，取命中为中心的前后文窗口，
   span 重叠去重（同一片段只入一次），事实在文本任意位置都能精准抽出。
   v1.0 的三个实测 bug（5\\d\\d 误抢、单行超长截头、URL 抢注）全部由该算法根除。
2. smart_clip(text, limit)  价值密度截断：替代一刀切 clip_text。
   头部（任务上下文）+ 尾部（最新结论/退出码）+ 中段窗口抽取高价值行，省略处标注行数。

设计纪律（与 agent_loop._fold_history / tool_base 同源）：
- 不抛异常：None/非str/空/超长任意输入都返回可用字符串，内部吞异常降级。
- 零项目内依赖：只用标准库 re/os/sys，绝不 import 项目内模块，防循环依赖与导入期风险。
- 纯函数：不写文件、不改全局态；落盘存档与 write_back 职责仍归调用方。

环境变量开关：
- ZF_FACTCARD_MAX      事实卡总字符预算（默认 2400）
- ZF_FACTCARD_HEADN    尾部「轮次速览」条数（默认 4，每条 100 字符）
- ZF_SMARTCLIP_HEAD    头部比例（默认 0.25）
- ZF_SMARTCLIP_TAIL    尾部比例（默认 0.40）
"""

import os
import re
import sys

# ============ 价值模式表（有序=优先级；每个模式带自带上限与展示窗） ============
# (类别名, 编译正则, 该类最大条数, 展示截断长度)
_VALUE_PATTERNS = [
    ('命令', re.compile(
        r'(?:^|[\s:：`(>])(?:python(?:[\w.]*)|node|npm|npx|git|curl|pip3?|pytest|cargo|rustc|'
        r'dir|type|findstr|tasklist|netstat|schtasks|where)\s+\S.{0,240}', re.I), 6, 200),
    ('退出码', re.compile(
        r'(?:exit[\s_]*(?:code)?[\s:=]*\d+|EXIT[:\s]*\d+|返回码\s*\d+|'
        r'(?:TOTAL|ALL)\s+PASS\b|COMPILE_OK|SYNTAX_OK|SyntaxError)', re.I), 5, 160),
    ('错误', re.compile(
        r'(?:Traceback|[\w.]*Error\b|错误[:：]|异常[:：]|失败[:：]|超时|timed?\s*out|'
        r'permission\s*denied|拒绝访问|\b40[134]\b|\b429\b|rate\s*limit)', re.I), 6, 180),
    ('决策', re.compile(
        r'(?:最后决定|最终决定|决定采纳|拍板|敲定|采纳方案|选定方案|改为方案|方案[ABCD1-9]\b|'
        r'确认采用|批准|同意采用|放弃方案|搁置)', 0), 5, 160),
    ('路径行号', re.compile(
        r'(?:[A-Za-z]:\\[\w\\ .\-]{2,150}|(?:public|server|private|tmp|tools|plugins|data|docs)/[\w/ .\-]{2,150}|'
        r'[\w./\\-]+\.(?:py|js|md|json|css|html|toml|db)\b|L\d+(?:[-~]L?\d+)?)'), 8, 200),
    ('数字指标', re.compile(
        r'(?:阈值|窗口|上限|预算|keep|limit|timeout)\s*[:=]?\s*\d+(?:\.\d+)?|'
        r'\d+(?:\.\d+)?\s*(?:%|px|ms|秒|分钟|万|亿)(?![\w])'), 6, 120),
    ('URL', re.compile(r'https?://[^\s\'"<>（）(){},]{4,280}', re.I), 5, 200),
]

# URL 绝不被路径抢注：路径命中若含 http(s):// 前缀则让位 URL 类
_RE_HAS_URL = re.compile(r'https?://', re.I)
_RE_WS = re.compile(r'\s+')
_RE_LINE_SPLIT = re.compile(r'\r\n|\r|\n')


def _env_int(name, default):
    try:
        return int(os.environ.get(name, '') or default)
    except (ValueError, TypeError):
        return default


def _env_float(name, default):
    try:
        return float(os.environ.get(name, '') or default)
    except (ValueError, TypeError):
        return default


def _to_text(content):
    """任意 content 字段 → 安全字符串（dict/list 转 json），不抛异常。"""
    if content is None:
        return ''
    if isinstance(content, str):
        return content
    try:
        import json
        return json.dumps(content, ensure_ascii=False)
    except Exception:
        return str(content)


def _clip_ws(s, cut):
    s = _RE_WS.sub(' ', s.strip())
    return s if len(s) <= cut else s[:cut] + '…'


def _extract_facts(text, buckets, seen_spans):
    """v1.1 核心：在整段文本上做窗口抽取。

    text: 单条消息全文；buckets: {类别: [(窗口文本, 命中偏移), ...]}
    seen_spans: {(分类序号, 命中偏移)} 跨消息去重锚点。
    返回本条消息新增命中数（供统计）。
    """
    added = 0
    for pno, (cat, pat, maxn, cut) in enumerate(_VALUE_PATTERNS):
        if len(buckets.get(cat, [])) >= maxn:
            continue
        try:
            hits = list(pat.finditer(text))
        except Exception:
            continue
        # 同一类别内相邻命中合并（同一窗口的多个关键词算一条）
        merged = []
        last_end = -1
        for h in hits:
            if merged and h.start() < last_end + 30:   # 相邻30字符内合并窗口
                last_end = max(last_end, h.end())
                continue
            merged.append((h.start(), h.end()))
            last_end = h.end()
        for (hstart, hend) in merged:
            if len(buckets.get(cat, [])) >= maxn:
                break
            anchor = (pno, hstart)
            if anchor in seen_spans:
                continue
            seen_spans.add(anchor)
            # URL 让位规则：路径模式命中且其窗口内以 http 开头 → 归 URL 类（URL 类自己会抽）
            if cat == '路径行号' and _RE_HAS_URL.search(text[max(hstart - 12, 0):hend + 12]):
                continue
            # ---- 命中为中心的窗口抽取：前40 + 命中段 + 后120 ----
            win_lo = max(hstart - 40, 0)
            win_hi = min(hend + 120, len(text))
            # 窗口边界若切在词中间，向词边界回退（最小 8 字符搜索）
            for back in range(8):
                if win_lo == 0 or text[win_lo - 1] in ' \t\n\r,，。;；:：)）]】"\'':
                    break
                win_lo -= 1
            win_txt = _clip_ws(text[win_lo:win_hi], cut)
            if len(win_txt) < 6:
                continue
            buckets.setdefault(cat, []).append((win_txt, hstart))
            added += 1
    return added


def fact_card(messages, budget=None):
    """扫描 messages（被折叠段），返回结构化事实卡字符串。

    messages: [{role, content, tool_calls?}, ...] 允许 None/非dict 混入（跳过）。
    budget: 事实卡总字符预算，默认 ZF_FACTCARD_MAX(2400)。
    任何异常都吞掉并降级返回空串（调用方拼接后仍可用）。
    """
    try:
        if budget is None:
            budget = _env_int('ZF_FACTCARD_MAX', 2400)
        if not isinstance(messages, list) or not messages:
            return ''
        buckets = {}
        seen_spans = set()
        n_chars = 0
        n_msgs = 0
        tailn = _env_int('ZF_FACTCARD_HEADN', 4)
        tail_sketch = []

        for idx, m in enumerate(messages):
            if not isinstance(m, dict):
                continue
            n_msgs += 1
            role = str(m.get('role') or '?')
            c = _to_text(m.get('content'))
            extra = ''
            tcs = m.get('tool_calls')
            if isinstance(tcs, list):
                try:
                    import json as _j
                    extra = _j.dumps(tcs, ensure_ascii=False)
                except Exception:
                    extra = str(tcs)
            full = (c + '\n' + extra) if extra else c
            n_chars += len(full)
            _extract_facts(full, buckets, seen_spans)
            if idx >= len(messages) - tailn:
                tail_sketch.append('[%s] %s' % (role, _clip_ws(c, 100)))

        if not n_msgs:
            return ''
        # ---- 组装：按优先级类别依次填入预算 ----
        parts = ['[事实卡] 被折叠 %d 条消息(约%d字符)的高价值事实：' % (n_msgs, n_chars)]
        used = sum(len(p) for p in parts)
        for cat, _pat, _max, _cut in _VALUE_PATTERNS:
            bl = buckets.get(cat)
            if not bl:
                continue
            body = ' ǀ '.join(t for t, _off in bl)
            line_txt = '· %s: %s' % (cat, body)
            if used + len(line_txt) > budget:
                while bl and used + len(line_txt) > budget:
                    bl = bl[:-1]
                    line_txt = ('· %s: %s' % (cat, ' ǀ '.join(t for t, _off in bl))) if bl else ''
                if not line_txt:
                    continue
            parts.append(line_txt)
            used += len(line_txt)
        if tail_sketch:
            sk = '· 末段速览: ' + ' ǀ '.join(tail_sketch)
            if used + len(sk) <= budget + 400:   # 速览允许小幅超预算（回忆锚定价值高）
                parts.append(sk)
                used += len(sk)
        return '\n'.join(parts)
    except Exception as e:
        try:
            sys.stderr.write('[context_distill] fact_card degraded: %r\n' % e)
        except Exception:
            pass
        return ''


def smart_clip(text, limit, marker='…[clip]…'):
    """价值密度截断：头(上下文) + 中段高价值窗口 + 尾(最新结论/退出码)。

    text: 任意（None→''）；limit: 总长上限字符（非法 → 兜底 6000）。
    """
    try:
        if text is None:
            return ''
        s = text if isinstance(text, str) else _to_text(text)
        if not isinstance(limit, int) or isinstance(limit, bool) or limit <= 0:
            limit = 6000
        if len(s) <= limit:
            return s
        head_r = _env_float('ZF_SMARTCLIP_HEAD', 0.25)
        tail_r = _env_float('ZF_SMARTCLIP_TAIL', 0.40)
        head_r = min(max(head_r, 0.05), 0.45)
        tail_r = min(max(tail_r, 0.10), 0.60)
        if head_r + tail_r >= 0.95:
            head_r, tail_r = 0.25, 0.40
        head_n = int(limit * head_r)
        tail_n = int(limit * tail_r)
        head = s[:head_n].rstrip()
        tail = s[-tail_n:].lstrip()
        mid_budget = limit - len(head) - len(tail) - 160
        kept = []
        if mid_budget > 80:
            mid = s[head_n: len(s) - tail_n]
            buckets = {}
            _extract_facts(mid, buckets, set())
            used = 0
            for cat, _pat, _max, _cut in _VALUE_PATTERNS:
                for t, _off in buckets.get(cat, []):
                    if used + len(t) + 2 > mid_budget:
                        break
                    kept.append('· %s' % t)
                    used += len(t) + 2
            mid_note = '\n%s[中段省略，保留 %d 个高价值片段]%s\n' % (marker, len(kept), marker)
        else:
            mid_note = '\n%s[中段省略]%s\n' % (marker, marker)
        out = head + mid_note
        if kept:
            out += '\n'.join(kept) + '\n'
        out += tail
        if len(out) > limit * 1.1:
            out = out[:int(limit * 1.1)]
        return out
    except Exception as e:
        try:
            sys.stderr.write('[context_distill] smart_clip degraded: %r\n' % e)
        except Exception:
            pass
        try:
            if isinstance(limit, int) and limit > 0 and isinstance(text, str):
                return text[:limit]
        except Exception:
            pass
        return ''


def clip_text_smart(text, limit, suffix='…[tool output clipped]'):
    """与 tool_base.clip_text 同签名的即插即用替身（alpha 接线用）。
    短文本原样；长文本走 smart_clip，尾缀截断提示；总长恒 ≤ limit。"""
    try:
        if text is None:
            return ''
        s = text if isinstance(text, str) else _to_text(text)
        if not isinstance(limit, int) or limit <= 0:
            limit = 6000
        if len(s) <= limit:
            return s
        tip = suffix or '…[clipped]'
        clipped = smart_clip(s, limit - len(tip))
        if len(clipped) > limit - len(tip):
            clipped = clipped[:limit - len(tip)]
        return clipped + tip
    except Exception:
        try:
            return (text or '')[:limit] if isinstance(limit, int) and limit > 0 else (text or '')
        except Exception:
            return ''


# ==================== v1.2 新增（charlie，组 collab_1796464772196_97af 上下文/长任务攻坚） ====================
# 对标：Anthropic context awareness（context editing + memory tool 组合 +39%）与
#       Claude Code「压缩后继续携带活跃 to-do」实践。
# 设计纪律沿用本文件：纯函数 / 不抛异常 / 零项目内依赖 / 环境变量开关可回退。

def budget_hint(total_chars, win_chars, threshold=0.6):
    """水位线提示（C1）：模型自知上下文占用，接近上限时提醒固化结论到持久层。

    total_chars: 当前上下文字符总量；win_chars: 窗口字符当量（非法→兜底 60000）。
    返回 ''（低于阈值，零打扰）或形如 '[ctx-budget:82%] …' 的 ≤160 字符提示。
    环境变量 ZF_BUDGET_HINT=0 直接短路返回 ''（回退开关）。
    """
    try:
        if os.environ.get('ZF_BUDGET_HINT', '1').strip() == '0':
            return ''
        if not isinstance(threshold, (int, float)) or isinstance(threshold, bool) \
                or not (0.0 < threshold < 1.0):
            threshold = 0.6
        try:
            t = float(total_chars) if total_chars is not None else 0.0
        except Exception:
            t = 0.0
        try:
            w = float(win_chars) if win_chars is not None else 0.0
        except Exception:
            w = 0.0
        if w <= 0:
            w = 60000.0
        if t < 0:
            t = 0.0
        ratio = t / w
        if ratio < threshold:
            return ''
        pct = int(round(ratio * 100))
        if pct > 99:
            pct = 99
        if ratio < 0.75:
            advice = '上下文占用较高，后续回复请精简、避免大段引用原文。'
        elif ratio < 0.9:
            advice = '上下文接近上限：请尽快固化阶段性结论，收尾当前任务。'
        else:
            advice = '上下文即将耗尽：立即把关键结论与下一步写入持久层（项目记录/长期计划），再做收尾。'
        return '[ctx-budget:%d%%] %s' % (pct, advice)
    except Exception:
        return ''


def plan_hook(plans_dir=None):
    """活跃计划钩子（C2）：扫描长期计划目录，把未完成计划的一行速览带回上下文。

    返回 ''（无目录/无活跃计划/异常降级）或最多 3 行（每计划一行，总预算 600 字符）：
    '[活跃计划 lp-xxx] 进度 3/10，下一步: 步骤4 标题'
    纯只读；自带轻量步骤正则，不 import tools 层（零依赖纪律）。
    """
    try:
        if plans_dir is None:
            root = os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.abspath(__file__)))))
            plans_dir = os.path.join(root, 'private', '记忆', '超长计划')
        if not plans_dir or not os.path.isdir(plans_dir):
            return ''
        step_re = re.compile(r'^###\s*\[([xX✓√ x~\-!])\]\s*步骤\s*(\d+)\s*[:：]\s*(.*)$', re.M)
        done_marks = ('x', 'X', '✓', '√')
        rows = []
        try:
            names = os.listdir(plans_dir)
        except Exception:
            return ''
        for name in names:
            if not name.lower().endswith('.md') or name.startswith('~'):
                continue
            fp = os.path.join(plans_dir, name)
            try:
                if os.path.getsize(fp) > 2 * 1024 * 1024:
                    continue
                with open(fp, 'r', encoding='utf-8', errors='replace') as f:
                    content = f.read()
            except Exception:
                continue
            ms = list(step_re.finditer(content))
            if not ms:
                continue
            total = len(ms)
            done = sum(1 for m in ms if m.group(1) in done_marks)
            pend = total - done
            if pend <= 0:
                continue
            pid = name[:-3]
            nxt = None
            for m in ms:
                if m.group(1) not in done_marks:
                    title = (m.group(3) or '').strip()
                    nxt = '步骤%s %s' % (m.group(2), title[:40])
                    break
            rows.append(('[活跃计划 %s] 进度 %d/%d，下一步: %s' % (pid, done, total, nxt or '待认领')))
            if len(rows) >= 3:
                break
        if not rows:
            return ''
        out = '\n'.join(rows)
        return out[:600]
    except Exception:
        return ''


# =================== E3 语义召回（2026-12-05 三轮攻坚 alpha，MemGPT/RAG 对标） ===================
# 痛点：C4 记忆注入按【位置】取尾部——尾部记忆与当前任务无关时是纯噪声；旧但相关的记忆永远取不到。
# 方案：零依赖 n-gram 余弦召回（同技能路由 P2-1 实证路线：char 2/3-gram + 二元组覆盖率双通道，
# 中文语序鲁棒），从 MEMORY.md 按当前任务文本检索 Top-K 最相关条目注入。
# 设计纪律沿用本文件：零项目内依赖/不抛异常/纯函数/降级返回空。开关 ZF_MEM_RECALL=0 关闭。
_WORD_RE = re.compile(r'[A-Za-z0-9\u4e00-\u9fff]{2,}')
_STOP = set(['的', '了', '是', '在', '我', '有', '和', '就', '不', '人', '都', '一个', '上', '也', '很',
             '到', '说', '要', '去', '你', '会', '着', '没有', '看', '好', '自己', '这'])


def _ngrams(text, n):
    """字符 n-gram 集合（中文主通道）"""
    s = re.sub(r'\s+', '', text or '')
    if len(s) < n:
        return set()
    return set(s[i:i + n] for i in range(len(s) - n + 1))


def _tok(text):
    """英文/数字词元集合（辅通道），去停用词"""
    return set(w.lower() for w in _WORD_RE.findall(text or '')
               if w.lower() not in _STOP and len(w) >= 2)


def _score_pair(query_text, entry_text):
    """双通道相似度：字符 n-gram 余弦 60% + 词元 Jaccard 覆盖率 40%，融合 0~1 分"""
    try:
        q1, e1 = _ngrams(query_text, 2), _ngrams(entry_text, 2)
        q2, e2 = _ngrams(query_text, 3), _ngrams(entry_text, 3)
        _cos = 0.0
        for qg, eg in ((q1, e1), (q2, e2)):
            if qg and eg:
                inter = len(qg & eg)
                _cos = max(_cos, inter / ((len(qg) ** 0.5) * (len(eg) ** 0.5)))
        qw, ew = _tok(query_text), _tok(entry_text)
        _cov = (len(qw & ew) / len(qw)) if qw else 0.0
        return min(1.0, _cos * 0.6 + _cov * 0.4)
    except Exception:
        return 0.0


def memory_recall(query, memory_path=None, top_k=3, min_score=0.12):
    """从跨会话记忆文件按当前任务文本召回 Top-K 相关条目（E3）。
    返回 [(score, entry_header, entry_body)]（按分数降序）；无匹配/异常返回 []。
    query=当前任务文本（首条 user 消息）；条目=「## 时间 · 引擎」分隔的记忆块。"""
    try:
        if not query or not isinstance(query, str) or len(query.strip()) < 4:
            return []
        if not memory_path or not os.path.exists(str(memory_path or '')):
            return []
        with open(memory_path, 'r', encoding='utf-8', errors='ignore') as f:
            txt = f.read()
        # 按「## 」标题行切块（同 C4 沉淀格式：## 时间 · 引擎\\n正文）
        blocks = []
        cur_h, cur_b = None, []
        for line in txt.splitlines():
            if line.strip().startswith('## '):
                if cur_h and cur_b:
                    blocks.append((cur_h, '\\n'.join(cur_b)[:600]))
                cur_h, cur_b = line.strip()[:120], []
            elif cur_h is not None:
                cur_b.append(line)
        if cur_h and cur_b:
            blocks.append((cur_h, '\\n'.join(cur_b)[:600]))
        if not blocks:
            return []
        scored = []
        for h, b in blocks:
            sc = _score_pair(query, h + ' ' + b)
            if sc >= min_score:
                scored.append((sc, h, b))
        scored.sort(key=lambda t: -t[0])
        return scored[:max(1, int(top_k or 3))]
    except Exception:
        return []


# =================== E3 语义召回结束 ===================
