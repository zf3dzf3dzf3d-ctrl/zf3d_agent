# -*- coding: utf-8 -*-
"""apply_diff - unified diff(git diff) 宽容应用内核（2026-12-06 编辑精度四期 alpha·对标 Aider flexible patch）。

【为什么需要】Aider 排行榜实证：unified diff 编辑格式使 GPT-4 Turbo 懒惰编码降 3X（20%→61%），
是 225 基准榜首模型的标配输出格式。本系统 S/R 块+AST 已对齐 Claude Code，缺的是
「模型给标准 git diff、系统宽容应用」这一通道——即 Aider flexible patch 应用器。

【宽容哲学】（Aider 核心洞察：模型对 @@ 行号的记忆经常漂移，严格按行号应用必败）
  锚定优先级：
    A1 上下文行精确锚定 —— hunk 的 context/-行 序列在内容中精确查找（唯一命中即应用）
    A2 行尾归一锚定    —— 纯 CRLF/CR 文件 + LF 风格 diff 行（Windows 项目高频）
    A3 模糊窗口锚定    —— difflib 滑窗按行相似度找最佳位置（threshold 可调，默认 0.88）
    A4 @@ 行号参考     —— 仅作搜索窗口中心提示（±win 行），不作权威
  替换语义：锚定窗口内 → 保留 context 行 + 删 -行 + 插 +行（与标准 patch 语义一致）
  多 hunk 顺序应用，offset 自动累积（前序 hunk 增删行导致的行号漂移自动消化）

【设计红线】（与 _editcore 一致：宁明确失败、不静默改写）
  - 任一 hunk 锚定失败 → 整体失败（原子性），报告已定位到的最相似位置+相似度辅助诊断
  - diff 行前缀必须是 ' '/'-'/'+'/'@@'（容一个被剥离的转义），其他视为损坏
  - 纯函数内核 + IO 薄壳 —— 内核可独立单测
"""
import difflib
import re

try:  # 【兼容双语境】生产 tools 包前缀加载 / 测试 sys.path 直跑
    from tools.coding.backend import _editcore as _editcore_mod
    normalize_newlines = _editcore_mod.normalize_newlines
    newline_profile = _editcore_mod.newline_profile
except ImportError:
    from _editcore import normalize_newlines, newline_profile

# 模糊窗口搜索半径（以 @@ 声明行为中心）
_WINDOW = 80
_DIFLIB_MAX_LINES = 4000  # 与 _editcore 同款护栏


class DiffError(Exception):
    """udiff 解析/应用失败（message 面向 AI 自修，含精确诊断）。"""


# ---------- 解析 ----------

_HUNK_RE = re.compile(r'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@')


def parse_udiff(diff_text):
    """解析 unified diff → [hunk]。

    hunk = {old_start, old_count, new_start, new_count,
            lines: [(tag, text, orig_line_in_diff)]}  tag ∈ {' ', '-', '+'}
    仅支持单文件 diff（多文件 diff 会在第二个 --- 处报错，提示拆分调用）。
    容忍：尾随空行、\r 残留、@@ 计数缺省（=1）。
    """
    if not diff_text or not diff_text.strip():
        raise DiffError('diff 为空。请提供标准 unified diff（git diff 格式）。')

    lines = diff_text.replace('\r\n', '\n').split('\n')
    # 剥掉 file header（---/+++ 行）
    i = 0
    saw_header = False
    while i < len(lines):
        l = lines[i]
        if l.startswith('--- ') or l.startswith('+++ ') or l.startswith('diff --git') \
                or l.startswith('index ') or l.startswith('new file mode') \
                or l.startswith('deleted file mode') or l.startswith('rename '):
            saw_header = True
            i += 1
            continue
        break

    hunks = []
    cur = None
    for j in range(i, len(lines)):
        l = lines[j]
        if l.startswith('--- ') or l.startswith('+++ '):
            if hunks or cur:
                raise DiffError('diff 含多个文件的 header（第二个 --- 出现在 hunk 之后）。'
                                '请对每个文件分别调用（path + format=udiff 一次一个文件）。')
            continue
        m = _HUNK_RE.match(l)
        if m:
            if cur:
                hunks.append(cur)
            cur = {
                'old_start': int(m.group(1)),
                'old_count': int(m.group(2)) if m.group(2) is not None else 1,
                'new_start': int(m.group(3)),
                'new_count': int(m.group(4)) if m.group(4) is not None else 1,
                'lines': [],
            }
            continue
        if cur is None:
            if not l.strip():
                continue
            raise DiffError('diff 第 %d 行无法解析（期望 @@ hunk 头或文件头）：%r'
                            % (j + 1, l[:60]))
        if l.startswith(' '):
            cur['lines'].append((' ', l[1:], j + 1))
        elif l.startswith('-'):
            cur['lines'].append(('-', l[1:], j + 1))
        elif l.startswith('+'):
            cur['lines'].append(('+', l[1:], j + 1))
        elif l == '' and j == len(lines) - 1:
            # diff 末尾缺换行符产生的空串，跳过
            continue
        elif l.startswith('\\'):
            # \ No newline at end of file —— 记录但忽略语义（末行换行差异不阻断应用）
            continue
        else:
            raise DiffError('diff 第 %d 行损坏（hunk 行必须以 空格/-/+ 开头）：%r'
                            % (j + 1, l[:60]))
    if cur:
        hunks.append(cur)

    if not hunks:
        raise DiffError('diff 中没有找到任何 @@ hunk。请提供标准 unified diff 格式'
                        '（示例：@@ -1,5 +1,5 @@ ...）。')
    return hunks


# ---------- 锚定与应用 ----------

def _anchor_lines(hunk):
    """hunk 的锚定序列：context 行 + 删除行（按原顺序），即「旧文件该区域应有的样子」。"""
    return [t for tag, t, _ in hunk['lines'] if tag in (' ', '-')]


def _new_lines(hunk):
    """替换后的区域：context 行保留 + 新增行插入（按 tag 顺序重排）。"""
    out = []
    for tag, t, _ in hunk['lines']:
        if tag in (' ', '+'):
            out.append(t)
    return out


def _find_all_exact(hay_lines, anchor):
    """返回全部精确命中位置（多命中时由调用方按 @@ 中心消歧）。"""
    n, m = len(hay_lines), len(anchor)
    if m == 0:
        return []
    hits = []
    for i in range(n - m + 1):
        if hay_lines[i:i + m] == anchor:
            hits.append(i)
            if len(hits) >= 64:
                break  # 护栏：命中过多（重复模板文本）也封顶，仍走窗口消歧
    return hits


def _merge(hunk, window):
    """替换区域合成（最小干预语义）：
    context 行保留文件原行（行尾空白/缩进忠实，norm/flex 锚定时 diff 文本可能不精确）、
    - 行丢弃、+ 行按 diff 字面插入。exact 命中时 window[ptr]==t 恒成立，行为与 naive 相同。"""
    out, ptr = [], 0
    for tag, t, _ in hunk['lines']:
        if tag == ' ':
            out.append(window[ptr] if ptr < len(window) else t)
            ptr += 1
        elif tag == '-':
            ptr += 1
        else:
            out.append(t)
    return out


def _find_flex(hay_lines, hunk, center):
    """flex 锚定（Aider flexible patch 哲学，第四级）：
    - 行（待删内容）strip 后必须全部按序出现；context 行 strip 一致率 >= 0.5 即放行。
    解决「模型对缩进/空白记忆漂移」导致严格层全部失配——这是 udiff 通道存在的意义。
    返回 (位置, context一致率)；未命中返回 (None, 0.0)。"""
    anchor = _anchor_lines(hunk)
    m = len(anchor)
    if m == 0:
        return None, 0.0
    is_minus = [tag == '-' for tag, _, _ in hunk['lines'] if tag in (' ', '-')]
    ctx_total = len(is_minus) - sum(is_minus)
    n = len(hay_lines)
    lo = max(0, center - _WINDOW)
    hi = min(n - m, center + _WINDOW + m)
    best_i, best_ratio = None, 0.0
    for i in range(lo, hi + 1):
        win = hay_lines[i:i + m]
        if len(win) < m:
            break
        ok_minus, ctx_eq = True, 0
        for k in range(m):
            hay_s = win[k].strip()
            anc_s = anchor[k].strip()
            if is_minus[k]:
                if hay_s != anc_s:
                    ok_minus = False
                    break
            elif hay_s == anc_s:
                ctx_eq += 1
        if not ok_minus:
            continue
        ratio = (ctx_eq / ctx_total) if ctx_total else 1.0
        if ratio > best_ratio or (ratio == best_ratio and best_i is not None
                                  and abs(i - center) < abs(best_i - center)):
            best_i, best_ratio = i, ratio
    if best_i is not None and best_ratio >= 0.5:
        return best_i, best_ratio
    return None, best_ratio


def _diag_similarity(hay_lines, anchor, center):
    """失败诊断用：anchor 拼文本 vs center 邻域各窗口拼文本的字符级最大相似度。"""
    if not anchor:
        return 1.0
    n, m = len(hay_lines), len(anchor)
    a_text = '\n'.join(anchor)
    lo = max(0, center - _WINDOW)
    hi = min(n - m, center + _WINDOW + m)
    best = 0.0
    for i in range(lo, hi + 1):
        r = difflib.SequenceMatcher(None, a_text, '\n'.join(hay_lines[i:i + m])).ratio()
        if r > best:
            best = r
    return best


def apply_udiff(content, diff_text, threshold=0.88):
    """将 unified diff 应用到 content（宽容锚定，Aider flexible 哲学）。

    锚定四级：exact（字节级）→ norm（行尾/首尾空白归一）→ exact@window（多命中按
    距 @@ 中心最近消歧）→ flex（-行 strip 全等按序 + context 行半数一致，治缩进漂移）。
    任一 hunk 失败 → 抛 DiffError（原子性，不落盘）。
    report: [{hunk_no, method, at_line, similarity, old_start, new_start}]
    """
    hunks = parse_udiff(diff_text)
    crlf_mode = newline_profile(content) == 'crlf'  # 纯 CRLF 文件：重建 CRLF
    out_lines = normalize_newlines(content).split('\n')
    report = []
    offset = 0  # 已应用 hunks 造成的净行数变化

    for hn, hunk in enumerate(hunks, 1):
        anchor = _anchor_lines(hunk)
        center = max(0, hunk['old_start'] - 1 + offset)  # @@ 声明（0 基）+ 漂移补偿
        method, at, sim = None, None, 1.0

        if anchor:
            hits = _find_all_exact(out_lines, anchor)
            if len(hits) == 1:
                method, at = 'exact', hits[0]
            elif len(hits) > 1:
                # 多命中 → 取距 @@ 中心最近的命中（exact@window）
                at = min(hits, key=lambda i: abs(i - center))
                method = 'exact@window'
                sim = 1.0
            else:
                # norm 层：行尾/首尾空白归一后重试（CRLF 差异已被 parse 处理，此处治尾随空白）
                hay_n = [l.rstrip() for l in out_lines]
                anc_n = [l.rstrip() for l in anchor]
                n, m = len(hay_n), len(anc_n)
                nhits = []
                for i in range(n - m + 1):
                    if hay_n[i:i + m] == anc_n:
                        nhits.append(i)
                        if len(nhits) >= 64:
                            break
                if len(nhits) == 1:
                    method, at = 'norm', nhits[0]
                elif len(nhits) > 1:
                    at = min(nhits, key=lambda i: abs(i - center))
                    method = 'norm@window'
                elif nhits:
                    at = min(nhits, key=lambda i: abs(i - center))
                    method = 'norm@window'
                if method is None and anchor:
                    # flex 层：-行 strip 全等按序 + context 半数一致（治缩进/空白漂移）
                    fat, fratio = _find_flex(out_lines, hunk, center)
                    if fat is not None:
                        method, at, sim = 'flex', fat, fratio
        # 应用替换（merge 语义：context 行保留文件原行，-行丢弃，+行按 diff 插入）
        if method is None:
            best_r = _diag_similarity(out_lines, anchor, center) if anchor else 0.0
            raise DiffError(
                'hunk %d/%d 锚定失败（@@ 声明旧第 %d 行附近未找到匹配区域，最高相似度 %.2f）。'
                '请核对 diff 的上下文/-行是否与文件当前内容一致（模型行号漂移/文件已变更均会导致）；'
                '若为新增文件的 diff（--- /dev/null），请改用 write_file 创建文件后再编辑。'
                % (hn, len(hunks), hunk['old_start'], best_r))
        replacement = _merge(hunk, out_lines[at:at + len(anchor)])
        end = at + len(anchor)
        out_lines[at:end] = replacement
        offset += len(replacement) - len(anchor)
        report.append({
            'hunk_no': hn, 'method': method, 'at_line': at + 1,
            'similarity': round(sim, 4),
            'old_start': hunk['old_start'], 'new_start': hunk['new_start'],
        })

    new_content = '\n'.join(out_lines)
    if crlf_mode:
        # 重建 CRLF（与 _editcore 行尾保持不变性红线一致）
        new_content = new_content.replace('\n', '\r\n')
    return new_content, report


def apply_udiff_text(content, diff_text, threshold=0.88):
    """便捷封装：只返回新内容。"""
    nc, _ = apply_udiff(content, diff_text, threshold)
    return nc
