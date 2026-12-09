#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""secret_guard - 写出口密钥闸门（第3组 C7 · 2026-12-06 bravo）

背景（审计 C7）：git 提交链路已有 git_secret_scan 扫描（提交前拦密钥进历史），
但**对话/输出流写盘出口裸奔**——write_file / replace_text / /api/fs/text-save
可直接把密钥写进 public/（HTTP 无凭据直读区），等于公开泄密。

设计（对标 GitHub push protection / gitleaks 精神，复用既有 regex 库）：
- 规则库真源：tools/coding/backend/git_secret_scan.py 的 RULES + _ALLOW_HINT
  （一次定义两处使用；import 失败时降级为内置 FALLBACK_RULES，闸门永不失效）
- 策略分层（fail-closed 只对公开区）：
  * public/ 写入 + 命中 critical → **拒绝**（default-deny，公开区零容忍）
  * public/ 写入 + 仅 high 命中 → 放行但强制回传警告（模型可自纠）
  * private/ 及项目内其他区域 → 放行（密钥本来就住在 private/api_keys.json）
  * 项目根之外 → 不扫描（越界写入另有 path_guard/supervisor R1 管辖）
- 逃生口：ZF_SECRET_GUARD=0 一键全关（排障用，默认开）
- 脱敏纪律（与 git_secret_scan L76 同款）：findings.match 只回前 12 字符 + ***，
  完整密钥值不进任何返回值/日志——闸门本身不能成为泄露源。

纯 stdlib 零依赖；不 import 任何 server 重模块（与 bak_pool 同可移植性纪律）；
被两条链路调用：server/routes/project_fs_text.py（HTTP /api/fs/text-save 出口）
与 server/engines/codex_style/tools/__init__.py（引擎 write_file/replace_text 工具层）。
"""

import os
import re

# ---------------------------------------------------------------- 配置

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
# server/secret_guard.py → ROOT = 项目根（与 safety_wall.ROOT 同算法）

PUBLIC_DIR = os.path.join(ROOT, 'public')
PRIVATE_DIR = os.path.join(ROOT, 'private')

# 单次扫描文本上限（字符）：超过只扫前 4MB（fs-text-save 自身限 2MB，此为防御上限）
SCAN_MAX_CHARS = 4 * 1024 * 1024

# findings 返回上限（防返回值爆炸）
FINDINGS_CAP = 50

# ---------------------------------------------------------------- 规则库（真源复用 + 内置降级）

# 降级规则集：git_secret_scan import 失败时兜底（拷贝其 critical/high 核心条目，
# 保证闸门在规则库文件被移动/重命名后依然工作）
FALLBACK_RULES = [
    ('critical', 'AWS Access Key', re.compile(r'AKIA[0-9A-Z]{16}')),
    ('critical', 'GitHub Token', re.compile(r'gh[pousr]_[0-9A-Za-z]{36,255}|github_pat_[0-9A-Za-z_]{82}')),
    ('critical', 'Google API Key', re.compile(r'AIza[0-9A-Za-z\-_]{35}')),
    ('critical', 'OpenAI Key', re.compile(r'sk-(?!inx)[A-Za-z0-9]{20,}T3BlbkFJ[A-Za-z0-9]{20,}')),
    ('critical', 'Anthropic Key', re.compile(r'sk-ant-[A-Za-z0-9\-_]{20,}')),
    ('high', 'sk-系密钥形态', re.compile(r'\bsk-(?!inx)[A-Za-z0-9_\-]{20,}')),
    ('critical', 'Slack Token', re.compile(r'xox[baprs]-[0-9A-Za-z\-]{10,}')),
    ('critical', '私钥块', re.compile(r'-----BEGIN (RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY( BLOCK)?-----')),
    ('high', '通用密钥赋值', re.compile(r'(?i)(api[_-]?key|secret|passwd|password|token)\s*[=:]\s*["\']?(?!\$\{|\%\w+\%|\$\w+|os\.environ|getenv|xxx|test|dummy|placeholder|your[_-]?|\*\*\*|changeme|example)([^\s"\']{8,64})["\']?')),
    ('high', '数据库连接串', re.compile(r'(?:mysql|postgres|postgresql|mongodb(\+srv)?|redis|amqp)://[^\s:@/]+:[^\s:@/]+@[^\s]+')),
]

FALLBACK_ALLOW_HINT = re.compile(r'(?i)(example\.com|YOUR_|<your|xxxxx|\*\*\*|测试|示例|sample)')


def _load_rules():
    """规则库真源复用：优先 import git_secret_scan 的 RULES/_ALLOW_HINT（单一真源），
    失败（文件移动/包路径变化）则降级内置副本——闸门永不失效。"""
    try:
        from tools.coding.backend import git_secret_scan as _gss  # 项目根在 sys.path 时可用
        return _gss.RULES, getattr(_gss, '_ALLOW_HINT', FALLBACK_ALLOW_HINT)
    except Exception:
        return FALLBACK_RULES, FALLBACK_ALLOW_HINT


# ---------------------------------------------------------------- 区域判定

def _norm(path):
    return os.path.normcase(os.path.realpath(path))


def is_public_area(path):
    """目标是否落在 public/（HTTP 无凭据直读区）。realpath 归一防 8.3 短名/junction。"""
    try:
        return _norm(path).startswith(_norm(PUBLIC_DIR) + os.sep)
    except Exception:
        return False


def is_private_area(path):
    """目标是否落在 private/（密钥自然栖居区，命中只警告不拦截）。"""
    try:
        return _norm(path).startswith(_norm(PRIVATE_DIR) + os.sep)
    except Exception:
        return False


# ---------------------------------------------------------------- 扫描

def _desens_preview(line, m):
    """位置切片脱敏：命中段→前12字符+***，命中段之后全部丢弃（v2：防 replace
    依赖 group 完整性导致密钥尾部碎片残留）。"""
    s = line.strip()[:160]
    pos = s.find(m.group(0))
    if pos < 0:
        return s[:120]
    return (s[:pos] + m.group(0)[:12] + '***')[:120]


def scan_text(text, source=''):
    """全文按行扫描（与 git_secret_scan 同规则语义）。返回 (findings, counts, truncated)。
    findings 元素：{severity, rule, line_no, match(前12字符+***), preview(≤120字符)}。
    source 仅用于策略日志语义，扫描本身不落盘不外发。"""
    rules, allow_hint = _load_rules()
    findings, counts = [], {'critical': 0, 'high': 0, 'warn': 0}
    truncated = False
    if not isinstance(text, str) or not text:
        return findings, counts, truncated
    if len(text) > SCAN_MAX_CHARS:
        text = text[:SCAN_MAX_CHARS]
        truncated = True
    for no, line in enumerate(text.splitlines(), start=1):
        if allow_hint.search(line):
            continue  # 示例值/占位符豁免（与 git 链路同口径）
        hit = False
        for sev, name, pat in rules:
            m = pat.search(line)
            if m:
                findings.append({
                    'severity': sev, 'rule': name, 'line_no': no,
                    'match': m.group(0)[:12] + '***',       # 脱敏：完整密钥不进返回值
                    # preview 同步脱敏（C7 自审 2026-12-06：原实现回完整行=完整密钥
                    # 进入工具结果/对话/日志，闸门自身成泄露面；位置切片式——命中段
                    # 换前12字符+***，命中段之后全部砍掉（连密钥尾部碎片也不残留）
                    'preview': _desens_preview(line, m)[:120],
                })
                counts[sev if sev in counts else 'warn'] += 1
                hit = True
                break  # 每行只报最高优先级规则，防重复计（与 git 链路同语义）
        # 每行只计一次；多密钥分行写入自然分开计数
        if hit and len(findings) >= FINDINGS_CAP:
            truncated = True
            break
    return findings, counts, truncated


# ---------------------------------------------------------------- 写入口策略

def check_write(path, text):
    """写前闸门。返回 dict(ok, level, reason, counts, findings, area)。
    - ok=False：必须拒绝写入（public/ + critical 命中）
    - ok=True + level='warn'：放行但调用方应把 reason 附在工具结果里提示模型自纠
    - level='pass'：无命中或无策略关切
    异常一律放行（fail-open 于故障、fail-closed 于策略——闸门自身故障不能瘫痪写入，
    策略命中绝不含糊）。"""
    try:
        if os.environ.get('ZF_SECRET_GUARD') == '0':
            return {'ok': True, 'level': 'pass', 'reason': '闸门已关(ZF_SECRET_GUARD=0)',
                    'counts': {}, 'findings': [], 'area': 'off'}
        area = 'outside' if not (is_public_area(path) or is_private_area(path)) \
            else ('public' if is_public_area(path) else 'private')
        findings, counts, truncated = scan_text(text)
        if area == 'public' and counts.get('critical', 0) > 0:
            rules_hit = '; '.join(sorted({f['rule'] for f in findings if f['severity'] == 'critical'}))
            return {
                'ok': False, 'level': 'block', 'area': area, 'counts': counts,
                'findings': findings[:FINDINGS_CAP], 'truncated': truncated,
                'reason': ('【密钥出口闸·阻断】public/ 是 HTTP 无凭据直读区，写入内容命中 %d 处 critical '
                           '疑似真实密钥（规则：%s）。禁止把密钥写进公开目录——请改写到 private/ '
                           '或改用占位符/env 引用（示例值需含 YOUR_/example/示例 等豁免标记）。'
                           % (counts['critical'], rules_hit)),
            }
        if counts.get('critical', 0) + counts.get('high', 0) > 0:
            return {
                'ok': True, 'level': 'warn', 'area': area, 'counts': counts,
                'findings': findings[:FINDINGS_CAP], 'truncated': truncated,
                'reason': ('【密钥出口闸·警告】写入内容疑似含密钥形态 %d 处（critical=%d high=%d）。'
                           '区域=%s，已放行——密钥应存 private/，勿扩散到日志/文档。'
                           % (counts.get('critical', 0) + counts.get('high', 0),
                              counts.get('critical', 0), counts.get('high', 0), area)),
            }
        return {'ok': True, 'level': 'pass', 'area': area, 'counts': counts,
                'findings': [], 'truncated': truncated, 'reason': ''}
    except Exception as e:
        # 闸门自身异常：放行但留痕语义（不瘫痪写入；异常细节仅 short 形态）
        return {'ok': True, 'level': 'pass', 'area': 'error',
                'counts': {}, 'findings': [], 'truncated': False,
                'reason': 'secret_guard 内部异常(%s)，本次未扫描' % type(e).__name__}


def warn_suffix(res):
    """把 check_write 的 warn 结果折叠成可附在工具返回值末尾的一句话（无则 ''）。"""
    if res.get('level') == 'warn':
        return '\n' + res['reason']
    return ''
