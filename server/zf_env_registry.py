# -*- coding: utf-8 -*-
"""ZF_* 环境变量统一登记与漂移审计（治理 2026-12-06 第13组 C8）

单一真源扫描器：全仓实测代码中 ZF_* 环境变量读取点，与登记表
docs/ZF逃生口环境变量登记表.md 对账，漂移（未登记/幽灵登记）由 doctor 报警。

被 server/doctor.py check_zf_env_registry() 调用；也可独立运行自检：
    python server/zf_env_registry.py
"""
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)  # 项目根
REGISTRY_MD = os.path.join(ROOT, 'docs', 'ZF逃生口环境变量登记表.md')

# 检测四种读取形态：os.environ.get('ZF_X') / os.environ['ZF_X'] / os.getenv('ZF_X') / process.env.ZF_X
PY_PAT = re.compile(r"""(?:os\.environ\.get\(|os\.environ\[|os\.getenv\()\s*['"](ZF_[A-Za-z0-9_]+)['"]""")
JS_PAT = re.compile(r"""process\.env\.(ZF_[A-Za-z0-9_]+)""")

# 排除目录：依赖/隐私/归档/运行时/探针区/内置解释器
SKIP_DIRS = {'node_modules', '.git', 'private', '__pycache__', 'zf-trash', 'tmp',
             'logs', 'archive', '.venv', 'venv', 'browser_profile', 'data', 'python'}
SCAN_EXT = {'.py', '.js', '.ps1', '.bat', '.cmd', '.sh'}
SKIP_EXT = {'.png', '.jpg', '.gif', '.ico', '.woff', '.ttf', '.db', '.sqlite', '.zip',
            '.exe', '.dll', '.bin', '.pptx', '.xlsx', '.docx', '.pdf', '.mp4', '.webm', '.bak'}
# 代码审计只认生产目录（server/ + 引擎/插件/工具）；tests/tmp 探针区的 ZF_* 属测试脚手架，不入生产审计
PROD_TOPS = ('server', 'tools', 'plugins', 'engines')


def scan_env_vars(root=None, prod_only=True):
    """扫描 ZF_* 读取点。返回 {name: [(relpath, lineno, snippet), ...]}，snippet 为行首 160 字符。"""
    root = root or ROOT
    found = {}
    nfiles = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        rel_top = os.path.relpath(dirpath, root).split(os.sep)[0]
        if prod_only and os.path.relpath(dirpath, root) != '.' and rel_top not in PROD_TOPS:
            dirnames[:] = []
            continue
        for fn in filenames:
            ext = os.path.splitext(fn)[1].lower()
            if ext in SKIP_EXT or ext not in SCAN_EXT:
                continue
            fp = os.path.join(dirpath, fn)
            nfiles += 1
            try:
                with io.open(fp, 'r', encoding='utf-8', errors='ignore') as f:
                    for i, line in enumerate(f, 1):
                        s = line.strip()
                        if s.startswith('#') or s.startswith('//'):
                            continue  # 注释行（Python # / JS //）不算读取点
                        for m in PY_PAT.finditer(line):
                            found.setdefault(m.group(1), []).append(
                                (os.path.relpath(fp, root), i, s[:160]))
                        for m in JS_PAT.finditer(line):
                            found.setdefault(m.group(1), []).append(
                                (os.path.relpath(fp, root), i, s[:160]))
            except Exception:
                continue
    return found, nfiles


def load_registry(path=None):
    """读登记表 md，返回 {name: 一行描述}。解析 `| ZF_X | ... |` 表格行。"""
    path = path or REGISTRY_MD
    reg = {}
    if not os.path.exists(path):
        return reg
    try:
        with io.open(path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line.startswith('|'):
                    continue
                parts = [c.strip() for c in line.strip('|').split('|')]
                if len(parts) >= 2 and parts[0].startswith('ZF_'):
                    reg[parts[0]] = parts[1] if len(parts) > 1 else ''
    except Exception:
        pass
    return reg


def diff_drift(code_vars, registered):
    """对账：返回 (未登记 set, 幽灵登记 set)。幽灵=登记表有但生产代码已无读取点。"""
    code_set = set(code_vars)
    reg_set = set(registered)
    return code_set - reg_set, reg_set - code_set


def _extract_default(name, snippet):
    """从读取行提取默认值（get('ZF_X', v) 位置参 / or X / || X 兜底）。"""
    m = re.search(r"""get\(\s*['"]%s['"]\s*,\s*([^)]+)""" % re.escape(name), snippet)
    if m:
        return m.group(1).strip().rstrip('),')[:48]
    m = re.search(r"""(?:get\(\s*['"]%s['"]\s*\)|\['%s'\]|env\.%s)\s*(?:or|\|\||else)\s*([^\s,;)]+)"""
                  % (re.escape(name), re.escape(name), re.escape(name)), snippet)
    return m.group(1)[:48] if m else ''


# 变量名词根 → 作用推断（启发式词典，解析不出时诚实标注）
_DESC_ROOTS = [
    ('ADMIN_TOKEN', '管理员令牌（敏感凭证）'), ('BROKER_TOKEN', '出网代理令牌（敏感凭证）'),
    ('A2A', '跨智能体协作(A2A)'), ('AGENT_CONSOLE', '智能体控制台'), ('AGENT_ID', '智能体身份ID'),
    ('AGENT_NAME', '智能体名称'), ('AGENT_TTL', '智能体注册TTL'), ('APPROVAL', '审批工单'),
    ('AUDIT', '审计链'), ('AUTO_RESUME', '自动续跑'), ('BLACKBOARD', '项目黑板'),
    ('BROKER', '出网代理broker'), ('BUDGET', '预算/配额'), ('BUTLER', '管家调度'),
    ('COMPRESS', '上下文压缩'), ('CTX_WINDOW', '上下文窗口'), ('CTX', '上下文'),
    ('CLIP', '剪贴板'), ('DISABLE', '禁用开关（逃生口）'), ('EGRESS', '出网闸门'),
    ('FAILCLOSED', '出网失败闭合策略'), ('FALLBACK', '模型降级'), ('FB_', '模型降级'),
    ('FEVER', '循环体温计熔断'), ('FOLD', '上下文折叠'), ('FILE_TRACKER', '文件跟踪'),
    ('FLOW', '任务流'), ('GATE', '安全闸门'), ('HPCD', '高压缩上下文(HPCD)'),
    ('HOTKEY', '全局热键'), ('LEDGER', '台账'), ('LOOP_S', '主循环loop_s'),
    ('MEMORY', '记忆系统'), ('VEC_', '向量记忆'), ('MODEL', '模型配置'), ('PORT', '端口'),
    ('PROXY', '网络代理'), ('SANDBOX', '沙箱'), ('SCHEDULE', '定时任务'), ('SKILL', '技能路由'),
    ('SMARTCLIP', '智能剪贴'), ('SWARM', '蜂群调度'), ('SESS_CP', '会话检查点'),
    ('SESS_COMPACT', '会话压缩'), ('TTS', '语音合成'), ('ZCODE', 'ZCode注入'),
    ('UPGRADE', '升级通道'), ('UI_', '界面行为'), ('VIEW_GUARD', '视图守卫'),
    ('E2E', '端到端测试'), ('DEV_SCREEN', '开发调试屏'), ('PYTHON', 'Python解释器路径'),
    ('RUNTIME_ROOT', '运行时根目录'), ('TMP', '临时目录'), ('ROOT', '根目录'),
    ('TIMEOUT', '超时'), ('TTL', '存活期'), ('TOPK', '检索TopK'), ('MAX_', '容量上限'),
]


def _guess_desc(name):
    for root_kw, desc in _DESC_ROOTS:
        if root_kw in name:
            return desc
    return '（自动登记·作用待补注）'


def _risk_of(name):
    if re.search(r'DISABLE|ALLOW|BYPASS|SKIP|ADMIN|TOKEN|SECRET|FAILCLOSED|ASK_ALLOW|SSRF|KILL|GUARD_OFF', name):
        return '高'
    if re.search(r'TIMEOUT|TTL|PORT|ROOT|DB|PATH|TMP|PROXY|BROKER|BUDGET|WINDOW', name):
        return '中'
    return '低'


def gen_registry_md(path=None):
    """按代码实测生成登记表初稿（列：变量/默认值/读取位置/作用/风险）。"""
    found, nfiles = scan_env_vars()
    lines = [
        '# ZF_* 逃生口环境变量统一登记表（治理 2026-12-06 第13组 C8）',
        '',
        '> **单一真源**：本表与 `server/zf_env_registry.py` 扫描器配对。审计命令：',
        '> `python server/zf_env_registry.py`（独立跑）或 `python server/doctor.py`（zf_env_registry 检查项）。',
        '> **漂移语义**：代码有读取点而本表无 → 未登记（warn）；本表有而生产代码无读取点 → 幽灵登记（warn）。',
        '> **维护规约**：新增 ZF_* 环境变量时必须在本表加行；弃用时删行。初稿由',
        '> `python server/zf_env_registry.py --gen` 自动生成（默认值/位置/风险为自动提取，作用列为词典推断，欢迎人工补注「作用」列）。',
        '> **审计范围**：生产域（server/tools/plugins/engines）；tests/ 与 tmp/ 探针区的 ZF_* 属测试脚手架不入本表。',
        '> **世界级对标**：12-Factor App（配置=环境变量，显式可枚举）；Martin Fowler《Feature Toggles》',
        '> (https://martinfowler.com/articles/feature-toggles.html) 的开关清单治理（类别/默认值/到期主人三要素）；',
        '> Google SRE 配置漂移审计——逃生口必须可枚举、可审计、有主人，禁止隐式散布。',
        '',
        '扫描基线：生产文件 %d 个，ZF_* 变量 %d 个。' % (nfiles, len(found)),
        '',
        '| 变量名 | 默认值 | 读取位置（首处） | 作用 | 风险 |',
        '|---|---|---|---|---|',
    ]
    for name in sorted(found):
        relpath, lineno, snippet = found[name][0]
        dflt = _extract_default(name, snippet) or '—（无默认/必读）'
        lines.append('| %s | %s | %s:%s | %s | %s |' % (
            name, dflt, relpath, lineno, _guess_desc(name), _risk_of(name)))
    lines.append('')
    out = path or REGISTRY_MD
    with io.open(out, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    return out, len(found)


def _main():
    sys.stdout.reconfigure(encoding='utf-8')
    if '--gen' in sys.argv:
        out, n = gen_registry_md()
        print('登记表已生成：%s（%d 个变量）' % (out, n))
        return 0
    found, nfiles = scan_env_vars()
    registered = load_registry()
    missing, ghost = diff_drift(found, registered)
    print('扫描生产文件 %d 个；代码实测 ZF_* 变量 %d 个；登记表已登记 %d 个' % (nfiles, len(found), len(registered)))
    if missing:
        print('未登记 %d 个（Top20）: %s' % (len(missing), ', '.join(sorted(missing)[:20])))
    if ghost:
        print('幽灵登记 %d 个: %s' % (len(ghost), ', '.join(sorted(ghost)[:20])))
    if not missing and not ghost:
        print('DRIFT_OK 登记表与代码一致')
    return 0 if not missing and not ghost else 1


if __name__ == '__main__':
    sys.exit(_main())
