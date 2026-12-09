#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""git_secret_scan - 提交前敏感信息扫描（对标 GitHub push protection / gitleaks 精神）

扫什么：对 git diff --cached 的改动行做规则扫描（对齐世界顶级实践，防密钥进历史——
进了历史即使后续删除也永远可回溯，必须提交前拦）：
- AWS AKIA 密钥、Stripe、Google API key、GitHub token（ghp_/gho_/github_pat_）
- 私钥块（BEGIN PRIVATE/OPENSSH/EC KEY）、Slack xox、OpenAI sk-、Anthropic
- 通用 key/secret/password/token 赋值给真实值（排除示例值/环境变量引用）
用法 body: { path?, files?, mode: 'scan'|'status'(默认scan) }
- scan:  分级返回 findings（critical/high/warn）+ counts
- status: 仅回 ok=true + counts 摘要（供 git_save 内嵌闸门用）
"""
import re
from tools.coding.backend import git_async


TOOL_META = {
    'capability': ['fs', 'process'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'git_secret_scan handler',
}

TOOL_NAME = 'git_secret_scan'

# (severity, 名称, 正则)  —— 顺序即优先级
RULES = [
    ('critical', 'AWS Access Key', re.compile(r'AKIA[0-9A-Z]{16}')),
    ('critical', 'AWS Secret', re.compile(r'(?i)aws(.{0,20})?([0-9a-zA-Z/+]{40})')),
    ('critical', 'Stripe Key', re.compile(r'(?:r|s)k_live_[0-9a-zA-Z]{24,}')),
    ('critical', 'GitHub Token', re.compile(r'gh[pousr]_[0-9A-Za-z]{36,255}|github_pat_[0-9A-Za-z_]{82}')),
    ('critical', 'Google API Key', re.compile(r'AIza[0-9A-Za-z\-_]{35}')),
    ('critical', 'OpenAI Key', re.compile(r'sk-(?!inx)[A-Za-z0-9]{20,}T3BlbkFJ[A-Za-z0-9]{20,}')),
    ('critical', 'Anthropic Key', re.compile(r'sk-ant-[A-Za-z0-9\-_]{20,}')),
    ('high', 'sk-系密钥形态', re.compile(r'\bsk-(?!inx)[A-Za-z0-9_\-]{20,}')),  # 【P2-5+ bravo 2026-12-05】兜住 OpenAI 新版 sk-proj-/svcacct- 前缀（L26 严格规则要求 T3BlbkFJ 标记段会漏新式 key）；豁免 sk-inx 内部约定
    ('critical', 'Slack Token', re.compile(r'xox[baprs]-[0-9A-Za-z\-]{10,}')),
    ('critical', '私钥块', re.compile(r'-----BEGIN (RSA |EC |DSA |OPENSSH |PGP )?PRIVATE KEY( BLOCK)?-----')),
    ('critical', '微信企业号密钥', re.compile(r'(?i)corpsecret\s*[=:]\s*["\']?[0-9a-zA-Z]{16,}')),
    ('critical', '钉钉密钥', re.compile(r'(?i)(dingtalk|钉钉).{0,20}secret\s*[=:]\s*["\']?[0-9a-zA-Z]{16,}')),
    ('high', '通用密钥赋值', re.compile(r'(?i)(api[_-]?key|secret|passwd|password|token)\s*[=:]\s*["\']?(?!\$\{|%\w+%|\$\w+|os\.environ|getenv|xxx|test|dummy|placeholder|your[_-]?|\*\*\*|changeme|example)([^\s"\']{8,64})["\']?')),
    ('high', '数据库连接串', re.compile(r'(?:mysql|postgres|postgresql|mongodb(\+srv)?|redis|amqp)://[^\s:@/]+:[^\s:@/]+@[^\s]+')),
    ('high', 'JWT 硬编码', re.compile(r'eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}')),
    ('warn', '内网地址暴露', re.compile(r'https?://(?:10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+)')),
]

# 允许行（示例/文档性）：明显的示例域名与占位符直接放行
_ALLOW_HINT = re.compile(r'(?i)(example\.com|YOUR_|<your|xxxxx|\*\*\*|测试|示例|sample)')


def scan_staged(path):
    """扫已暂存 diff；返回 findings 列表（dict）与计数。只读，不写任何东西。"""
    r = git_async.run('git diff --cached -U0 --no-color', cwd=path)
    if r.returncode != 0:
        return None, ('git diff --cached 失败: %s' % ((r.stderr or '').strip()[:300]))
    findings = []
    cur_file = None  # 【P2-5 file 归因 2026-12-05 bravo】跟踪 diff 当前文件
    for line in (r.stdout or '').splitlines():
        if line.startswith('diff --git '):
            m = re.match(r'diff --git a/(.+?) b/(.+)$', line)
            cur_file = m.group(2) if m else None
            continue
        # 只扫新增行（+ 开头，排除 +++ 文件头）
        if not line.startswith('+') or line.startswith('+++'):
            continue
        content = line[1:]
        if _ALLOW_HINT.search(content):
            continue
        for sev, name, pat in RULES:
            m = pat.search(content)
            if m:
                findings.append({
                    'severity': sev, 'rule': name,
                    'file': cur_file or '(未知文件)',  # 逐文件归因，方便定位修复
                    'match': m.group(0)[:12] + '***',  # 只回前 12 字符，完整密钥不进返回值
                    'line': content.strip()[:120],
                })
                break  # 每行只报最高优先级规则，防重复计
    counts = {'critical': 0, 'high': 0, 'warn': 0}
    for f in findings:
        counts[f['severity']] += 1
    return findings, counts


def handle(body, ctx):
    try:
        path = body.get('path', '') or getattr(ctx, 'project_dir', '') or '.'
        if not isinstance(path, str) or len(path) > 500:
            ctx.send_json({'ok': False, 'error': 'path 参数非法'})
            return
        import os
        path = os.path.abspath(path)
        mode = (body.get('mode') or 'scan').strip().lower()

        findings, counts = scan_staged(path)
        if findings is None:
            ctx.send_json({'ok': False, 'error': counts})
            return

        ctx.send_json({
            'ok': True,
            'path': path,
            'mode': mode,
            'counts': counts,
            'blocked': counts['critical'] > 0,
            'findings': findings if mode == 'scan' else findings[:3],
        })
    except Exception as e:
        ctx.send_error(str(e))
