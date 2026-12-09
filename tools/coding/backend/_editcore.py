# -*- coding: utf-8 -*-
"""_editcore - replace_text 精度匹配内核（2026-12-05 编辑精度攻坚战 bravo）。

匹配语义三级链（对标 Claude Code 唯一匹配强制 / Aider flexible 提交补丁（其 CRLF 教训反推
我们做归一先行）/ Cursor 模糊应用 / OpenAI apply_patch 整块锚定）：
  S1 精确匹配 —— 默认路径，行为与历史版本零差异
  S2 行尾归一匹配 —— 纯 CRLF/CR 文件 + LF 风格 old_text（Windows 项目最高频编辑失败源）
  S3 行尾空白容差匹配 —— 差异仅为行尾空格/Tab 时按行锚定替换
  H  hint_line 行号提示锚 —— 配合 read_lines 行号输出的「读后编辑」漂移自愈：
       范围内唯一命中 → 锚定执行（多处同名片段一键消歧）；范围内多命中 → 详单；
       范围内未命中但全文有 → 报告漂移后真实位置（不误替换，防错位改写）
  D  difflib 智能诊断 —— 0 命中时给最相似片段+行号+相似度+缩进嫌疑精确提示

设计红线（宁明确失败、不静默改写）：
  - 弹性放行仅限「无害差异」（行尾符、行尾空白）；前导缩进差异绝不自动改写，只精确诊断
    （AI 从 read 输出复制时缩进错位是高频失败源，但静默改缩进比报错更危险）
  - 行尾保持不变性：纯 CRLF 文件编辑后仍是纯 CRLF（new_text 携带的裸 LF 被安全归一）
  - mixed 混合行尾文件不做任何行尾统一（尊重原样）
  - 纯函数、无 IO、无状态 —— 可独立单测
"""
import difflib

_DIFLIB_MAX_LINES = 4000   # 超大文件跳过相似度扫描（护栏，防 O(n^2) 卡顿）


# ---------- 基础工具 ----------

def normalize_newlines(text):
    """\\r\\n / \\r → \\n 统一。"""
    return text.replace('\r\n', '\n').replace('\r', '\n')


def newline_profile(content):
    """行尾画像：'crlf' | 'cr' | 'lf' | 'mixed'（纯单种才归一，mixed 不动）。"""
    crlf_n = content.count('\r\n')
    cr_n = content.count('\r') - crlf_n
    lf_n = content.count('\n') - crlf_n
    if crlf_n and not cr_n and not lf_n:
        return 'crlf'
    if cr_n and not crlf_n and not lf_n:
        return 'cr'
    if not crlf_n and not cr_n:
        return 'lf'
    return 'mixed'


def _line_no(content, idx):
    return content.count('\n', 0, idx) + 1


def count_spans(hay, needle, list_limit=8):
    """返回 (总命中数, [(start, end, line_no)...] 截 list_limit 个）。"""
    total = hay.count(needle)
    spans = []
    start = 0
    while len(spans) < list_limit:
        idx = hay.find(needle, start)
        if idx < 0:
            break
        spans.append((idx, idx + len(needle), _line_no(hay, idx)))
        start = idx + 1
    return total, spans


# ---------- 诊断 ----------

def _indent_suspect(content, old_text):
    """缩进嫌疑：old_text 任一非空行 strip 后与某内容行 strip 全等但前导空白不同 → 精确提示。

    覆盖单行与多行块（AI 从渲染输出复制导致缩进错位的高频失败源）；前导一致不误报。"""
    c_lines = content.split('\n')
    for ol in normalize_newlines(old_text).split('\n'):
        of = ol.strip()
        if not of or len(of) < 4:
            continue
        hits = [(i + 1, l) for i, l in enumerate(c_lines) if l.strip() == of]
        if not hits:
            continue
        line_no, file_line = hits[0]
        lead_file = file_line[:len(file_line) - len(file_line.lstrip())]
        lead_old = ol[:len(ol) - len(ol.lstrip())]
        if lead_file == lead_old:
            continue
        return ('疑似缩进不匹配：第%d行内容一致但前导空白不同（文件: %s vs old_text: %s）。'
                '请按文件实际缩进修正 old_text 后重试（系统不会静默改写缩进）。'
                % (line_no,
                   repr(lead_file)[:30] or repr(''),
                   repr(lead_old)[:30] or repr('')))
    return None


def _similar_blocks(content, old_text, top=3, min_ratio=0.6):
    """difflib 相似片段扫描：old 按行切签名，在 content 行序列上滑窗取平均相似度 top N。"""
    old_lines = [l.strip() for l in normalize_newlines(old_text).split('\n') if l.strip()]
    if not old_lines:
        return []
    c_lines = [l.strip() for l in content.split('\n')]
    if len(c_lines) > _DIFLIB_MAX_LINES:
        return []
    n = len(old_lines)
    scored = []
    sm = difflib.SequenceMatcher
    for i in range(len(c_lines) - n + 1):
        window = c_lines[i:i + n]
        if window == old_lines:
            continue  # 全等早就精确命中了，不会到这
        r = sum(sm(None, a, b).ratio() for a, b in zip(old_lines, window)) / n
        if r >= min_ratio:
            scored.append((r, i + 1, content.split('\n')[i]))
    scored.sort(key=lambda t: -t[0])
    return scored[:top]


# ---------- F 模糊匹配层（P2二期 alpha 2026-12-06） ----------

_FUZZY_MAX_CHARS = 200000   # 超大文件跳过模糊层（滑动窗口 O(n*m) 护栏）


def _fuzzy_scan(content, old_text, threshold=0.90):
    """模糊层扫描：按行滑动窗口（行数容差±1）收集 ≥threshold 相似候选。
    返回 [(ratio, char_start, char_end, first_line_no)] 分数降序；
    同一区域（互相重叠）的不同窗口只保留最高分，独立区域候选全保留供歧义判定。"""
    o_lines = normalize_newlines(old_text).split('\n')
    if o_lines and o_lines[-1] == '':
        o_lines.pop()
    n = len(o_lines)
    if n == 0:
        return []
    c_lines = content.split('\n')
    total = len(c_lines)
    if total < n:
        return []
    o_block = '\n'.join(o_lines)
    seen = []
    for w in (n - 1, n, n + 1):
        if w < 1 or total < w:
            continue
        sm = difflib.SequenceMatcher(None, o_block, '', autojunk=False)
        for i in range(total - w + 1):
            blk = '\n'.join(c_lines[i:i + w])
            sm.set_seq2(blk)
            r = sm.ratio()
            if r >= threshold:
                s_idx = sum(len(l) + 1 for l in c_lines[:i])
                e_idx = s_idx + sum(len(l) + 1 for l in c_lines[i:i + w]) - 1
                seen.append((r, s_idx, e_idx, i + 1))
    seen.sort(key=lambda t: (-t[0], t[1]))
    kept = []
    for h in seen:
        if any(not (h[2] <= k[1] or h[1] >= k[2]) for k in kept):
            continue  # 区间相交 → 同一处，跳过（kept 按分数降序先入）
        kept.append(h)
    return kept


def diagnose_zero(content, old_text):
    """0 命中综合诊断文案。"""
    parts = [f'old_text not found in file (0 matches, nothing replaced)']
    try:
        ind = _indent_suspect(content, old_text)
        if ind:
            parts.append(ind)
        for r, line_no, preview in _similar_blocks(content, old_text):
            parts.append('最相似片段: 第%d行 (相似度%d%%): %s'
                         % (line_no, int(r * 100), preview.strip()[:100]))
    except Exception:
        pass
    return '；'.join(parts)


def multi_error(total, spans, content, hint_note=''):
    """多命中诊断文案：行号 + 每处内容预览。"""
    seen = []
    for s, e, ln in spans:
        line = content[s:content.find('\n', s) if content.find('\n', s) > 0 else e]
        seen.append('第%d行: %s' % (ln, line.strip()[:80]))
    note = hint_note or 'set all=true to replace all, or make old_text more specific'
    hint_extra = '；也可附 hint_line 行号锚定唯一一处' if not hint_note else ''
    return ('old_text matches %d locations (%s)；%s%s'
            % (total, '; '.join(seen[:5]) or 'too many', note, hint_extra))


# ---------- 主规划 ----------

def _hint_pick(spans, hint_line, hint_ctx):
    """hint 行号过滤：(窗口内 spans, 状态) 状态: hit / miss_with_global / none_given。"""
    if not hint_line:
        return spans, 'none_given'
    lo, hi = hint_line - hint_ctx, hint_line + hint_ctx
    win = [t for t in spans if lo <= t[2] <= hi]
    return win, ('hit' if win else 'miss_with_global')


def plan_replace(content, old_text, replace_all, hint_line=None, hint_ctx=2, threshold=0.90):
    """规划一次替换：返回 plan dict，失败时 mode='fail' 且带 error。

    plan 模式：
      exact      {count, spans}                 精确路径（历史行为零差异）
      anchored   {span:(s,e), count}            hint 行号锚定唯一处
      crlf       {norm, old_norm, profile, count} 行尾归一路径
      rstrip     {windows:[(s0,e0)...], count}  行尾空白容差路径
      fuzzy      {span:(s,e), ratio, span_ln}   模糊唯一近似路径（阈值可配，歧义即败）
      fail       {error}                        明确失败（含诊断）
    """
    if not old_text:
        return {'mode': 'fail', 'error': 'old_text is empty'}
    profile = newline_profile(content)

    # ---- S1 精确 ----
    total, spans = count_spans(content, old_text)
    if total:
        win, st = _hint_pick(spans, hint_line, hint_ctx)
        if st == 'hit' and len(win) == 1:
            return {'mode': 'anchored', 'span': (win[0][0], win[0][1]),
                    'span_ln': win[0][2], 'count': total, 'profile': profile}
        if st == 'hit' and len(win) > 1:
            return {'mode': 'fail',
                    'error': multi_error(len(win), win, content,
                                         hint_note='hint_line=%d 附近(%d±%d行)仍有%d处匹配，请扩大 old_text 或收窄 hint_ctx'
                                                   % (hint_line, hint_line, hint_ctx, len(win)))}
        if st == 'miss_with_global':
            return {'mode': 'fail',
                    'error': ('hint_line=%d 附近(±%d行)未找到匹配，但全文在第%s行有%d处匹配——'
                              '疑似行号漂移（文件已被改动或 read 行号与当前不符），'
                              '请修正 hint_line 或去掉 hint_line 直接用内容匹配'
                              % (hint_line, hint_ctx,
                                 ','.join(str(t[2]) for t in spans[:5]), total))}
        if not replace_all and total > 1:
            return {'mode': 'fail', 'error': multi_error(total, spans, content)}
        return {'mode': 'exact', 'count': total, 'spans': spans, 'profile': profile,
                'old': old_text, 'replace_all': replace_all}

    # ---- S2 行尾归一（仅纯 CRLF/CR 文件；mixed 不动）----
    if profile in ('crlf', 'cr'):
        norm = normalize_newlines(content)
        old_norm = normalize_newlines(old_text)
        ntotal, nspans = count_spans(norm, old_norm)
        if ntotal:
            win, st = _hint_pick(nspans, hint_line, hint_ctx)
            if st == 'hit' and len(win) == 1:
                return {'mode': 'anchored', 'span': (win[0][0], win[0][1]),
                        'count': ntotal, 'profile': profile}
            if st == 'hit' and len(win) > 1:
                return {'mode': 'fail',
                        'error': multi_error(len(win), win, norm,
                                             hint_note='hint_line=%d 附近仍有%d处匹配' % (hint_line, len(win)))}
            if st == 'miss_with_global':
                return {'mode': 'fail',
                        'error': ('hint_line=%d 附近未找到匹配，但全文在第%s行有%d处匹配——疑似行号漂移，'
                                  '请修正或去掉 hint_line'
                                  % (hint_line, ','.join(str(t[2]) for t in nspans[:5]), ntotal))}
            if not replace_all and ntotal > 1:
                return {'mode': 'fail', 'error': multi_error(ntotal, nspans, norm)}
            return {'mode': 'crlf', 'norm': norm, 'old_norm': old_norm,
                    'profile': profile, 'count': ntotal, 'replace_all': replace_all}

    # ---- S3 行尾空白容差（每行 rstrip 后比对；前导缩进仍需一致）----
    c_lines = content.split('\n')
    o_lines = [l.rstrip(' \t\r') for l in normalize_newlines(old_text).split('\n')]
    old_tail_nl = False
    if o_lines and o_lines[-1] == '':
        o_lines.pop()
        old_tail_nl = True
    if o_lines:
        windows = []
        n = len(o_lines)
        for i in range(len(c_lines) - n + 1):
            if [l.rstrip(' \t\r') for l in c_lines[i:i + n]] == o_lines:
                windows.append((i, i + n - 1))
        if windows:
            w_lines = [(s, e, s + 1) for s, e in windows]  # (start,end,首行行号)
            total_w = len(windows)
            win, st = _hint_pick(w_lines, hint_line, hint_ctx)
            if st == 'hit' and len(win) == 1:
                return {'mode': 'rstrip', 'windows': [(win[0][0], win[0][1])],
                        'count': total_w, 'profile': profile, 'new_lines': None,
                        'hint_ln': win[0][2]}
            if st == 'hit' and len(win) > 1:
                return {'mode': 'fail',
                        'error': multi_error(len(win), win, content,
                                             hint_note='hint_line=%d 附近仍有%d处匹配' % (hint_line, len(win)))}
            if st == 'miss_with_global':
                return {'mode': 'fail',
                        'error': ('hint_line=%d 附近未找到匹配，但全文在第%s行有%d处匹配——疑似行号漂移'
                                  % (hint_line, ','.join(str(t[2]) for t in w_lines[:5]), total_w))}
            if not replace_all and total_w > 1:
                return {'mode': 'fail', 'error': multi_error(total_w, w_lines, content)}
            return {'mode': 'rstrip', 'windows': windows,
                    'count': total_w, 'profile': profile, 'new_lines': None}

    # ---- F 模糊匹配层（P2二期 alpha 2026-12-06）----
    # S1/S2/S3 全链未命中时的最后机会层：仅放行「无害近似」（对标 Cursor fuzzy apply / Aider
    # flexible）；对齐 Aider 一手调研结论——模糊层只在唯一近似处生效，多候选必须 fail 报歧义，
    # 静默挑一个比失败更危险。阈值默认 0.90，下限 0.80（低于此宁可失败，防错改）。
    if (old_text and len(content) <= _FUZZY_MAX_CHARS
            and not _indent_suspect(content, old_text)):
        # 一期红线闸（P2二期保留）：存在「内容一致但前导空白不同」的缩进嫌疑 →
        # 模糊层绝不介入，直接落 D 诊断给缩进精确提示（缩进差异绝不静默改写）。
        hits = _fuzzy_scan(content, old_text, threshold)
        if hint_line:
            w = max(hint_ctx, 3)
            hits = [h for h in hits if abs(h[3] - hint_line) <= w]
        if hits:
            b_r, b_s, b_e, b_ln = hits[0]
            others = hits[1:]   # _fuzzy_scan 已按独立区域去重，剩余即独立第二命中
            if others:
                lns = ','.join(str(h[3]) for h in (hits[0],) + tuple(others[:4]))
                return {'mode': 'fail',
                        'error': ('模糊匹配歧义: 发现%d处≥%.0f%%相似候选（第%s行），'
                                  '为防错改已拒绝——请补充更多上下文使 old_text 唯一化'
                                  % (len(others) + 1, b_r * 100, lns))}
            return {'mode': 'fuzzy', 'span': (b_s, b_e), 'span_ln': b_ln,
                    'ratio': b_r, 'profile': profile}
        # 无 ≥阈值 候选 → 落入 D 诊断（现有行为），错误信息已由 diagnose_zero 给出
        pass

    # ---- 全链失败：智能诊断 ----
    err = diagnose_zero(content, old_text)
    if profile == 'crlf':
        err += '；提示: 该文件为 CRLF 行尾，系统已尝试行尾归一匹配仍未命中'
    return {'mode': 'fail', 'error': err}


# ---------- 执行 ----------

def apply_plan(content, plan, new_text):
    """按 plan 执行替换，返回 (new_content, replacements, warn)。含行尾保持兜底。"""
    mode = plan.get('mode')
    warn = ''
    if mode == 'fail':
        return None, 0, plan.get('error', 'replace failed')

    if mode == 'exact':
        old = plan.get('old', '')
        if plan.get('replace_all'):
            res = content.replace(old, new_text)
            count = plan.get('count', content.count(old))
        else:
            res = content.replace(old, new_text, 1)
            count = 1
        return res, count, warn

    if mode == 'anchored':
        s, e = plan['span']
        res = content[:s] + new_text + content[e:]
        count = 1
        warn = ('hint_line 锚定生效: 第%d行唯一命中(全文%d处)，已按行号锚消歧替换'
                % (plan.get('span_ln', 0), plan.get('count', 0)))

    elif mode == 'crlf':
        norm = plan['norm']
        new_norm = normalize_newlines(new_text)
        n = plan['count']
        if plan.get('replace_all'):
            res = norm.replace(plan['old_norm'], new_norm)
        else:
            res = norm.replace(plan['old_norm'], new_norm, 1)
        count = 1 if not plan.get('replace_all') else n
        profile = plan['profile']
        if profile == 'crlf':
            res = res.replace('\r\n', '\n').replace('\n', '\r\n')
        elif profile == 'cr':
            res = res.replace('\n', '\r')
        warn = '行尾归一匹配生效: 文件为 %s 行尾而 old_text 为 LF 风格，已自动适配（文件行尾保持 %s）' % (
            'CRLF' if profile == 'crlf' else 'CR', 'CRLF' if profile == 'crlf' else 'CR')

    elif mode == 'rstrip':
        new_lines = normalize_newlines(new_text).split('\n')
        new_tail_nl = bool(new_lines and new_lines[-1] == '')
        if new_tail_nl:
            new_lines.pop()
        c_lines = content.split('\n')
        for s, e in sorted(plan['windows'], key=lambda t: -t[0]):  # 倒序防位移
            c_lines[s:e + 1] = new_lines
        res = '\n'.join(c_lines)
        count = len(plan['windows'])
        warn = '行尾空白容差匹配生效: old_text 与文件差异仅为行尾空白，已按行锚定替换'

    elif mode == 'fuzzy':
        s, e = plan['span']
        nl = normalize_newlines(new_text).split('\n')
        if nl and nl[-1] == '':
            nl.pop()          # 区块不含尾换行，new 也按同形态拼回（防多一空行）
        res = content[:s] + '\n'.join(nl) + content[e:]
        count = 1
        warn = ('模糊匹配生效: 与 old_text 相似度 %.1f%%，第%d行附近唯一命中'
                '（多候选/低于阈值均明确失败不误改）'
                % (plan.get('ratio', 0) * 100, plan.get('span_ln', 0)))

    else:
        return None, 0, 'unknown plan mode: %s' % mode

    # ---- 行尾保持兜底：纯 CRLF/CR 文件把 new_text 带入的裸行尾统一化（mixed 不动）----
    profile = plan.get('profile')
    if profile == 'crlf':
        fixed = res.replace('\r\n', '\n').replace('\n', '\r\n')
        if fixed != res:
            warn += '；行尾统一为 CRLF（原文件为纯 CRLF）'
            res = fixed
    elif profile == 'cr':
        fixed = res.replace('\n', '\r')
        if fixed != res:
            warn += '；行尾统一为 CR（原文件为纯 CR）'
            res = fixed

    return res, count, warn

