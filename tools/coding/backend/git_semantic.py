# -*- coding: utf-8 -*-
"""
git_semantic - Conventional Commits 语义提交消息生成器
======================================================
【Git/版本控制集成攻坚 2026-12-05 bravo】对标业界 Conventional Commits 1.0.0
（conventionalcommits.org，Angular/VS Code/Electron 采用）+ Aider auto-commit 实践。

职责：diff 文本 + 涉及文件清单 → 推断提交类型(type)/作用域(scope)/主题(subject)
→ 产出规范提交消息。纯函数、零副作用、不执行任何 git 命令（可独立单测）。

格式：<type>(<scope>): <subject>
type ∈ feat/fix/docs/style/refactor/perf/test/build/ci/chore/revert
      + 本系统扩展：snapshot（[自动快照]）、ai（[AI]）

类型推断优先级（从高到低）：
  1. revert   - 消息已是 revert 类 / diff 全是回滚形态
  2. test     - 改动全部是测试文件
  3. build    - 构建配置/依赖清单（package.json/pyproject.toml/requirements*.txt/Cargo.toml…）
  4. docs     - 纯文档改动（.md/.rst/.txt）或仅注释增删
  5. fix      - diff 修复特征：删行含 error/except/traceback 且补行含错误处理、
                或 +行 密集出现 bugfix/修复/错误 处理语句
  6. perf     - 改动围绕缓存/索引/批量/asyncio 并发特征词
  7. feat     - 纯新增文件 或 净新增行显著（新增>删除*2 且新增>=10）
  8. refactor - 删多补少（删除>新增*1.5 且改动成规模）或签名变化但行为不变特征
  9. chore    - 兜底

对外接口：
  suggest(diff_text, files=None, fallback=None) -> dict
      {ok, type, scope, subject, message, confidence, reasons}
  is_conventional(msg) -> bool
  parse(msg) -> dict | None   （解析现有消息，供图谱/统计用）
"""
import re

# GitMoji 前缀识别（消息开头 1 个 emoji + 变体选择符，供 parse 兼容 ✨feat: 形态）
_LEAD_EMOJI_RE = re.compile(r'^([\U0001F300-\U0001FAFF\u2600-\u27BF]\uFE0F?)\s+')

# ── 类型体系 ──
CC_TYPES = ('feat', 'fix', 'docs', 'style', 'refactor', 'perf', 'test',
            'build', 'ci', 'chore', 'revert')
# 本系统自有前缀（与快照机制对齐，图谱徽章同源）
ZF_SNAPSHOT_PREFIX = '[自动快照]'
ZF_AI_PREFIX = '[AI]'

# 构建/依赖文件特征
_BUILD_FILES = re.compile(
    r'(^|/)(package\.json|package-lock\.json|pyproject\.toml|requirements[\w.-]*\.txt'
    r'|Cargo\.toml|Cargo\.lock|setup\.py|setup\.cfg|webpack[\w.-]*\.js|vite\.config\.[\w]'
    r'|tsconfig\.json|\.babelrc|Dockerfile|Makefile|\.github/workflows/)', re.I)
# 文档文件特征
_DOCS_FILES = re.compile(r'\.(md|rst|txt|adoc)$', re.I)
# 测试文件特征
_TEST_FILES = re.compile(r'(^|[\\/])(tests?|__tests__)[\\/]|(^|/)(test_[\w.-]+\.py|[\w.-]+_test\.(py|go|ts|js)|.*\.spec\.[tj]s)$', re.I)
# 代码文件（排除以上）
_CODE_EXTS = re.compile(r'\.(py|js|ts|jsx|tsx|go|rs|java|c|cpp|h|cs|rb|php|sh|bat|ps1|vue|svelte)$', re.I)

# fix 特征词（删行中出现）
_FIX_DEL = re.compile(r'\b(error|exception|traceback|crash|bug|leak|deadlock|race|fail)\b', re.I)
# fix 修复形态（补行中出现：错误处理/守卫/防御）
_FIX_ADD = re.compile(r'(except\b|raise\b|try:|if\s+not\s+|assert\b|guard|fallback|fail-closed|isinstance\()', re.I)
# perf 特征词
_PERF_WORDS = re.compile(r'\b(cache|lru|memo|index|batch|vectoriz|async(io)?|await|concurrent|pool|lazy|cprofile|benchmark)\b', re.I)
# 纯注释/文档行（diff 行内容判定用）
_COMMENT_LINE = re.compile(r'^\s*(#|//|/\*|\*|--|\'\'\'|"""|<!--)')

# conventional 消息解析（供 parse/is_conventional）
_CC_RE = re.compile(r'^(feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert)'
                    r'(\([^)]+\))?(!)?:\s*(.+)$', re.I)


def _is_test_file(f):
    return bool(_TEST_FILES.search(f or ''))


def _split_diff_lines(diff_text):
    """拆 diff 为 (删行列表, 补行列表, 文件头列表)。只取正文行，忽略 +++/--- 头。"""
    dels, adds, heads = [], [], []
    for ln in (diff_text or '').splitlines():
        if ln.startswith('diff --git') or ln.startswith('+++') or ln.startswith('---'):
            if ln.startswith('diff --git'):
                heads.append(ln)
            continue
        if ln.startswith('-') and not ln.startswith('---'):
            dels.append(ln[1:])
        elif ln.startswith('+') and not ln.startswith('+++'):
            adds.append(ln[1:])
    return dels, adds, heads


def _subject_from(files, adds, type_):
    """从主要改动文件生成主题：取首个代码/文档文件的短名；有多个时标『等N个文件』。"""
    cand = [f for f in (files or []) if f]
    if not cand:
        # 从 diff 头提取文件名
        for h in adds:
            pass
    if not cand:
        return '更新项目文件'
    # 主文件 = 第一个非通用配置文件
    main = None
    for f in cand:
        if _CODE_EXTS.search(f) or _DOCS_FILES.search(f):
            main = f
            break
    if not main:
        main = cand[0]
    short = re.sub(r'^[\\/]?', '', main).replace('\\', '/').split('/')[-1]
    if len(cand) > 1:
        return '%s 等%d个文件' % (short, len(cand))
    return short


def suggest(diff_text, files=None, fallback=None, subject_hint=None, moji=False):
    """对外入口；moji=True 时消息带 GitMoji 前缀（✨ feat: ...，gitmoji.dev）。"""
    _r = _suggest_impl(diff_text, files, fallback, subject_hint)
    if moji and _r.get('ok') and not _r.get('gitmoji'):
        _e = GITMOJI.get(_r.get('type'))
        if _e:
            _r['message'] = _e + ' ' + _r['message']
            _r['gitmoji'] = _e
    return _r


def _suggest_impl(diff_text, files=None, fallback=None, subject_hint=None):
    """核心入口：推断语义提交消息。

    diff_text: git diff 输出（unified diff）
    files:     涉及文件相对路径列表（可选，提升类型/作用域判定）
    fallback:  推断失败时的兜底主题（可选）
    subject_hint: 外部已拟好的主题句（可选，直接采用，只补 type）
    返回 {ok, type, scope, subject, message, confidence(0~1), reasons[]}
    """
    reasons = []
    dels, adds, heads = _split_diff_lines(diff_text)
    file_list = [f for f in (files or []) if f]
    # 文件清单兜底：diff 头里抽
    if not file_list:
        for h in heads:
            m = re.match(r'diff --git a/(\S+) b/(\S+)', h)
            if m:
                file_list.append(m.group(2))
    n_del, n_add = len(dels), len(adds)

    if not file_list and not n_del and not n_add:
        return {'ok': False, 'type': None, 'scope': None,
                'subject': fallback or '', 'message': fallback or '',
                'confidence': 0.0, 'reasons': ['no diff content']}

    # ── 1. test：全部测试文件 ──
    if file_list and all(_is_test_file(f) for f in file_list):
        reasons.append('all files are tests')
        return _mk('test', _scope_of(file_list), subject_hint or _subject_from(file_list, adds, 'test'), 0.85, reasons)

    # ── 2. build：存在构建/依赖文件且无代码改动 ──
    build_fs = [f for f in file_list if _BUILD_FILES.search(f)]
    code_fs = [f for f in file_list if _CODE_EXTS.search(f)]
    if build_fs and not code_fs:
        reasons.append('build/deps files only: %s' % build_fs[0])
        return _mk('build', None, subject_hint or _subject_from(file_list, adds, 'build'), 0.8, reasons)

    # ── 3. docs：纯文档 ──
    if file_list and all(_DOCS_FILES.search(f) for f in file_list):
        reasons.append('docs files only')
        return _mk('docs', None, subject_hint or _subject_from(file_list, adds, 'docs'), 0.8, reasons)
    # 仅注释增删（无文件名线索时用 diff 内容判）
    if not file_list and n_add and n_del and all(_COMMENT_LINE.match(l) for l in adds + dels):
        reasons.append('comment-only changes')
        return _mk('docs', None, subject_hint or _subject_from(file_list, adds, 'docs'), 0.6, reasons)

    # ── 4. revert：删行几乎全数重新出现（回滚形态近似判定）──
    if n_del >= 5 and n_add >= 5:
        del_set = set(l.strip() for l in dels if l.strip())
        add_set = set(l.strip() for l in adds if l.strip())
        if del_set and add_set and len(del_set & add_set) / max(len(del_set), 1) > 0.7:
            reasons.append('revert-like diff (>.7 overlap)')
            return _mk('revert', None, subject_hint or '回滚此前改动', 0.7, reasons)

    # ── 5. fix：删行含错误特征 且 补行含修复形态 ──
    del_fix_hits = sum(1 for l in dels if _FIX_DEL.search(l))
    add_fix_hits = sum(1 for l in adds if _FIX_ADD.search(l))
    if del_fix_hits >= 2 and add_fix_hits >= 2:
        reasons.append('fix pattern: del_err=%d add_guard=%d' % (del_fix_hits, add_fix_hits))
        return _mk('fix', _scope_of(file_list), subject_hint or _subject_from(file_list, adds, 'fix'), 0.72, reasons)

    # ── 6. perf：perf 特征词密集 ──
    perf_hits = sum(1 for l in adds if _PERF_WORDS.search(l))
    if perf_hits >= 3:
        reasons.append('perf words=%d' % perf_hits)
        return _mk('perf', _scope_of(file_list), subject_hint or _subject_from(file_list, adds, 'perf'), 0.6, reasons)

    # ── 7. feat：纯新增 或 净新增显著 ──
    new_files = [f for f in file_list if ('new file' in (diff_text or '') or True) and f]  # 文件级新增由调用方 flags 判更准，这里保守
    if n_add >= 10 and n_del == 0:
        reasons.append('pure additions (%d lines)' % n_add)
        return _mk('feat', _scope_of(file_list), subject_hint or _subject_from(file_list, adds, 'feat'), 0.7, reasons)
    if n_add >= 10 and n_add > n_del * 2:
        reasons.append('net-add dominant (%d+/ball-%d-' % (n_add, n_del))
        return _mk('feat', _scope_of(file_list), subject_hint or _subject_from(file_list, adds, 'feat'), 0.62, reasons)

    # ── 8. refactor：删多补少 ──
    if n_del >= 5 and n_del > n_add * 1.5:
        reasons.append('del-dominant (%d+/-%d-' % (n_add, n_del))
        return _mk('refactor', _scope_of(file_list), subject_hint or _subject_from(file_list, adds, 'refactor'), 0.6, reasons)

    # ── 9. chore 兜底 ──
    reasons.append('fallback chore')
    return _mk('chore', _scope_of(file_list), subject_hint or fallback or _subject_from(file_list, adds, 'chore'), 0.4, reasons)


def _scope_of(files):
    """作用域：取主要代码文件的无扩展名短名（snake/kebab 保留），多文件返回 None。"""
    code = [f for f in (files or []) if _CODE_EXTS.search(f)]
    if len(code) != 1:
        return None
    base = code[0].replace('\\', '/').split('/')[-1]
    return re.sub(_CODE_EXTS, '', base) or None


# GitMoji 映射（gitmoji.dev 官方常用集，与本系统 CC 类型对齐）
GITMOJI = {
    'feat': '✨', 'fix': '🐛', 'docs': '📝', 'style': '🎨',
    'refactor': '♻️', 'perf': '⚡', 'test': '✅', 'build': '📦',
    'ci': '👷', 'chore': '🔧', 'revert': '⏩️',
}


def _mk(type_, scope, subject, confidence, reasons):
    subject = (subject or '').strip().rstrip('.')
    # 规范：首字母小写（英文场景）、去类型冗余前缀
    subject = re.sub(r'^(%s)\s*[:(]' % type_, '', subject, flags=re.I).strip()
    msg = type_ + ('(%s)' % scope if scope else '') + ': ' + subject
    return {'ok': True, 'type': type_, 'scope': scope, 'subject': subject,
            'message': msg, 'confidence': round(confidence, 2), 'reasons': reasons}


def is_conventional(msg):
    """判断消息是否符合 conventional 格式（或本系统 [AI] type: 前缀）。"""
    if not msg:
        return False
    m = msg.strip()
    if m.startswith(ZF_SNAPSHOT_PREFIX):
        return True
    body = m[len(ZF_AI_PREFIX):].strip() if m.startswith(ZF_AI_PREFIX) else m
    return bool(_CC_RE.match(body))


def parse(msg):
    """解析消息 → {type, scope, breaking, subject}；非 conventional 返回 None。

    【P2 GitMoji 2026-12-05 alpha】兼容 GitMoji 前缀：`✨ feat(x): ...` 或
    `[AI] ✨ fix: ...` —— 先剥身份前缀再剥 emoji（含 U+FE0F 变体选择符），
    使带 emoji 的语义消息也能被图谱/统计解析。
    """
    if not msg:
        return None
    m = msg.strip()
    snap = m.startswith(ZF_SNAPSHOT_PREFIX)
    ai = m.startswith(ZF_AI_PREFIX)
    # 【P2 修复 2026-12-05 bravo】身份前缀先剥干净再剥 emoji——
    # 此前 [自动快照] 前缀只探测不剥离（靠 L22 的二次 startswith 补剥），
    # 但中间夹 emoji 时 L15 的 _LEAD_EMOJI_RE 对不上（前面挡着 '[自动快照]'），
    # L22 也因此永远不触发 → 混合形态整体 None。正确顺序：snapshot/AI 前缀全剥 → 剥 emoji → CC 匹配
    while True:
        if m.startswith(ZF_SNAPSHOT_PREFIX):
            m = m[len(ZF_SNAPSHOT_PREFIX):].strip()
            continue
        if m.startswith(ZF_AI_PREFIX):
            m = m[len(ZF_AI_PREFIX):].strip()
            continue
        break
    # 剥可选 GitMoji 前缀（表情可能带变体选择符 U+FE0F，一并剥掉）
    _moji = _LEAD_EMOJI_RE.match(m)
    moji = ''
    if _moji:
        moji = _moji.group(1)
        m = m[_moji.end():].lstrip()
    cc = _CC_RE.match(m)
    if not cc:
        return None
    return {'type': cc.group(1).lower(), 'scope': (cc.group(2) or '').lstrip('(').rstrip(')') or None,
            'breaking': bool(cc.group(3)), 'subject': cc.group(4),
            'snapshot': snap, 'ai': ai, 'gitmoji': moji or None}


def enforce_prefix(message, ai=True):
    """给语义消息加系统身份前缀（Aider 式 AI/人提交可区分）：[AI] type: ..."""
    if not message:
        return message
    m = message.strip()
    if m.startswith(ZF_AI_PREFIX) or m.startswith(ZF_SNAPSHOT_PREFIX):
        return m
    return (ZF_AI_PREFIX + ' ' + m) if ai else m


# ── 版本号自动推导（semantic-release 式，P2 2026-12-05 alpha）──

# 提交类型 → 版本 bump 级别（semver 2.0.0：MAJOR.MINOR.PATCH）
# feat→MINOR，fix/perf→PATCH，带 ! 或 BREAKING CHANGE→MAJOR，其余不 bump
_BUMP_LEVEL = {
    'feat': 'minor', 'fix': 'patch', 'perf': 'patch',
}
_REVERT = 'revert'


def _parse_semver(tag):
    """'v1.2.3' / '1.2.3' → (1,2,3)；解析失败返回 None。"""
    m = re.match(r'^v?(\d+)\.(\d+)\.(\d+)$', (tag or '').strip())
    if not m:
        return None
    return tuple(int(x) for x in m.groups())


def _bump(ver, level):
    """(1,2,3) + level → (x,y,z)；major/minor 归零右端，patch 只进末位。"""
    x, y, z = ver
    if level == 'major':
        return (x + 1, 0, 0)
    if level == 'minor':
        return (x, y + 1, 0)
    return (x, y, z + 1)


def parse_breaking(body_text):
    """提交正文里找 BREAKING CHANGE: 行（semantic-release 约定）。"""
    return bool(re.search(r'(?im)^BREAKING CHANGE[:\s]', body_text or ''))


def release(commits, current=None):
    """按提交序列推导下一版本 + CHANGELOG 片段（纯函数，不碰 git）。

    commits: [{'type','breaking','subject','hash','snapshot'}, ...]（旧→新或乱序均可，
    内部按给定顺序视作时间正序）；current: 当前版本字符串，缺省 'v0.0.0'。
    返回 {ok, current, next, bump, changelog:{breaking,features,fixes,other}, stats}
    无任何可 bump 提交时 ok=False 且 next=current。
    """
    cur = _parse_semver(current) if current else (0, 0, 0)
    if cur is None:
        return {'ok': False, 'error': '当前版本号无法解析: %r（需 vX.Y.Z）' % current}
    level = None
    breaking, features, fixes, other = [], [], [], []
    n_fe = n_fx = n_bk = 0
    for c in commits or []:
        t = (c.get('type') or '').lower()
        if c.get('snapshot'):
            continue  # 快照提交不参与版本推导
        brk = bool(c.get('breaking')) or parse_breaking(c.get('body') or '')
        subj = (c.get('subject') or c.get('summary') or '').strip()
        h = (c.get('hash') or '')[:7]
        lv = _BUMP_LEVEL.get(t)
        if brk:
            level = 'major'
            breaking.append({'hash': h, 'subject': subj})
            n_bk += 1
        elif lv:
            level = lv if not level else max(level, lv, key=['patch', 'minor', 'major'].index)
            if lv == 'minor':
                features.append({'hash': h, 'subject': subj})
                n_fe += 1
            elif lv == 'patch':
                fixes.append({'hash': h, 'subject': subj})
                n_fx += 1
        elif t == _REVERT:
            other.append({'hash': h, 'subject': subj})
        # docs/style/refactor/test/build/ci/chore 不 bump，不进 CHANGELOG 主要段
    if not level:
        return {'ok': False, 'current': _fmt(cur), 'next': _fmt(cur), 'bump': None,
                'reason': '窗口内无 feat/fix/breaking 提交', 'stats': {'feat': n_fe, 'fix': n_fx, 'breaking': n_bk}}
    return {
        'ok': True, 'current': _fmt(cur), 'next': _fmt(_bump(cur, level)), 'bump': level,
        'changelog': {'breaking': breaking, 'features': features, 'fixes': fixes, 'other': other},
        'stats': {'feat': n_fe, 'fix': n_fx, 'breaking': n_bk},
    }


def _fmt(v):
    return 'v%d.%d.%d' % v
