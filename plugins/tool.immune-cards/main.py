# -*- coding: utf-8 -*-
"""
tool.immune-cards - 免疫卡自动命中引擎插件（alpha 席 2026-12-06，组 collab_1796529366746_7439）

【碾压能力定位】对标 Claude Code / Codex / Devin 均无的能力：
把「Bug 类问题开工前先查免疫卡」（全局纪律五-0 条）从提示词自觉升级为代码层
自动命中——任务文本进来，症状匹配免疫卡库，命中卡的「症状 + 第一步检查」自动返回。

免疫卡真源：private/记忆/全局/免疫卡/*.md（project_record 同源目录）。
只读卡库，绝不写 private。

注册工具：immune_card_match(task_text, limit=3)
环境变量：ZF_IMMUNE_MATCH=0 关闭；ZF_IMMUNE_CARDS_DIR 覆盖卡库目录（测试隔离）。
降级纪律：任何异常静默吞掉返回空列表，绝不影响任务主路径（session_compact 同款）。
"""
import os
import re
import io

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_CARDS_DIR = os.path.join(_ROOT, 'private', '记忆', '全局', '免疫卡')

_SYMPTOM_PAT = re.compile(r'(?:^|\n)#{1,4}\s*(?:症状|症状关键词|坑)[^\n]*\n(.+?)(?=\n#{1,4}|\Z)', re.S)
_SYMPTOM_INLINE_PAT = re.compile(r'(?:^|\n)#{1,4}\s*(?:症状|症状关键词|坑)[^\n]*：?\s*(.+)', re.I)
_FIRST_STEP_PAT = re.compile(r'(?:第一步检查|第一步|先查|先做)[：:]*\s*(.+)', re.I)

_STOP = set('的了是在和与及或为对于把被向从到以之其这个那些一个一种可能可以如果那么然后因此所以我们你们他们'
            'the a an of in on at to for and or is are was were be been this that with as by it its'.split())


def _enabled():
    v = os.environ.get('ZF_IMMUNE_MATCH', '1').strip().lower()
    return v not in ('0', 'false', 'no', 'off')


def _cards_dir():
    return os.environ.get('ZF_IMMUNE_CARDS_DIR', '').strip() or _CARDS_DIR


def _tokenize(text):
    """轻量中英混合分词：英文按词、中文按 2~4 字滑窗。只用于匹配打分。"""
    if not text:
        return set()
    text = text.lower()
    words = set(re.findall(r'[a-z_0-9]{2,}', text))
    for seg in re.findall(r'[\u4e00-\u9fff]{2,}', text):
        words.add(seg)
        for n in (2, 3, 4):
            for i in range(len(seg) - n + 1):
                words.add(seg[i:i + n])
    return {w for w in words if w not in _STOP and not re.match(r'^[0-9]+$', w)}


def _extract_symptom(body):
    """三级降级：## 症状 节 → 标题行内联 → 首个正文行。"""
    m = _SYMPTOM_PAT.search(body)
    if m and m.group(1).strip():
        return m.group(1).strip()[:500]
    m = _SYMPTOM_INLINE_PAT.search(body)
    if m and m.group(1).strip():
        return m.group(1).strip()[:500]
    for line in body.splitlines():
        s = line.strip()
        if s and not s.startswith('#') and not s.startswith('---'):
            return s[:500]
    return ''


def _extract_first_step(body):
    m = _FIRST_STEP_PAT.search(body)
    if m:
        return m.group(1).strip().splitlines()[0][:300]
    return ''


def load_cards():
    """扫描卡库目录，返回 [{'card','path','symptom','first_step','tokens'}]。异常返回空。"""
    try:
        d = _cards_dir()
        if not os.path.isdir(d):
            return []
        cards = []
        for fn in sorted(os.listdir(d)):
            if not fn.endswith('.md'):
                continue
            p = os.path.join(d, fn)
            try:
                with io.open(p, 'r', encoding='utf-8', errors='ignore') as fh:
                    body = fh.read()
            except Exception:
                continue
            tokens = _tokenize(fn[:-3] + ' ' + _extract_symptom(body) + ' ' + body[:800])
            if tokens:
                cards.append({
                    'card': fn[:-3],
                    'path': p,
                    'symptom': _extract_symptom(body),
                    'first_step': _extract_first_step(body),
                    'tokens': tokens,
                })
        return cards
    except Exception:
        return []


def match_cards(task_text, limit=3):
    """症状匹配：任务文本 vs 卡库，返回 top-N 命中卡（score>0 才返回）。"""
    if not _enabled() or not task_text or not str(task_text).strip():
        return []
    try:
        q = _tokenize(str(task_text))
        if not q:
            return []
        scored = []
        for c in load_cards():
            overlap = q & c['tokens']
            if not overlap:
                continue
            scored.append((sum(len(w) for w in overlap), c, overlap))
        scored.sort(key=lambda x: -x[0])
        out = []
        for score, c, overlap in scored[:max(1, int(limit))]:
            out.append({
                'card': c['card'],
                'score': score,
                'symptom': c['symptom'],
                'first_step': c['first_step'],
                'matched': sorted(overlap)[:8],
                'path': c['path'],
            })
        return out
    except Exception:
        return []


def render_hits(task_text, limit=3):
    """渲染成可直接注入提示词的文本块（无命中返回空串）。"""
    hits = match_cards(task_text, limit)
    if not hits:
        return ''
    lines = ['[免疫卡自动命中] 本任务症状与历史免疫卡命中 %d 张，开工前先按「第一步检查」执行：' % len(hits)]
    for i, h in enumerate(hits, 1):
        lines.append('%d. 《%s》(score=%d)' % (i, h['card'], h['score']))
        if h['symptom']:
            lines.append('   症状: %s' % h['symptom'].replace('\n', ' ')[:200])
        if h['first_step']:
            lines.append('   第一步检查: %s' % h['first_step'][:200])
    return '\n'.join(lines)


def setup(ctx):
    """启用钩子：注册 immune_card_match 工具（capability: tool.register）。"""
    ctx.tool.register({
        "name": "immune_card_match",
        "description": "免疫卡自动命中：输入任务/症状描述，匹配历史免疫卡库，"
                       "返回命中卡的症状与「第一步检查」。Bug 类任务开工前调用可避免重踩已知坑。",
        "parameters": {
            "type": "object",
            "properties": {
                "task_text": {"type": "string", "description": "任务或症状描述文本"},
                "limit": {"type": "integer", "description": "返回命中卡上限，默认 3"}
            },
            "required": ["task_text"]
        },
        "exec": lambda params: {
            "ok": True,
            "hits": match_cards(params.get("task_text", ""), params.get("limit", 3)),
            "render": render_hits(params.get("task_text", ""), params.get("limit", 3)),
        },
    })
    ctx.log.info("immune-cards setup ok: 卡库=%s" % _cards_dir())


def teardown(ctx):
    """停用钩子：无线程/订阅/临时文件，随插件注销工具即可。"""
    ctx.log.info("immune-cards teardown")


if __name__ == '__main__':
    import sys
    if len(sys.argv) < 2:
        print('用法: python\\python.exe plugins\\tool.immune-cards\\main.py "任务/症状描述文本"')
        sys.exit(2)
    block = render_hits(' '.join(sys.argv[1:]))
    print(block if block else '(无命中免疫卡)')
    sys.exit(0)
