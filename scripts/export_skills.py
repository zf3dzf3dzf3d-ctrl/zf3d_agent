# -*- coding: utf-8 -*-
"""
朱峰技能开放标准导出器（对标 agentskills.io / Anthropic Agent Skills 的 SKILL.md 格式）
把 private/记忆/ 下的项目记录（免疫卡、调查、迁移经验等）导出为可分发的技能包。

输出: private/skills-export/<技能名>/SKILL.md
  （落 private/ 防隐私出域；分发时用户自行拷贝，导出完成会提示隐私检查义务）

用法:
  python export_skills.py                  # 导出全部
  python export_skills.py 免疫卡            # 只导出名称含关键词的记录
  python export_skills.py --list           # 只列出可导出项
"""
import os, sys, io, re, argparse, json, hashlib

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MEM_DIR = os.path.join(ROOT, 'private', '记忆')
OUT_DIR = os.path.join(ROOT, 'private', 'skills-export')

FRONT_RE = re.compile(r'\A---\s*\n.*?\n---\s*\n', re.S)


def safe_name(name):
    n = re.sub(r'[\\/:*?"<>|\s]+', '-', name).strip('-')[:60]
    if n in ('', '.', '..') or n.startswith('.'):  # 2026-11-29 深测修复：同 import_skills，拦纯点/点点防目录逃逸
        return 'unnamed'
    return n


def make_frontmatter(name, body):
    """从记录名与正文提炼 name/description（SKILL.md 开放标准两字段）"""
    desc = ''
    m = re.search(r'^(?:#+\s*(.+)|(.{0,120}))$', body.strip(), re.M)
    if m:
        desc = (m.group(1) or m.group(2) or '').strip()
    desc = desc[:150]
    fm = ['---', 'name: %s' % safe_name(name)]
    if desc:
        fm.append('description: %s' % desc.replace('\n', ' '))
    fm.append('metadata:')
    fm.append('  source: zf3d-6.2-project-records')
    fm.append('  exported_at: "%s"' % time.strftime('%Y-%m-%d'))
    fm.append('---')
    return '\n'.join(fm)


import time


def collect(keyword=None):
    """收集 private/记忆/ 下所有 .md 记录（含子目录），返回 [(相对名, 绝对路径)]"""
    items = []
    for dirpath, dirnames, filenames in os.walk(MEM_DIR):
        for fn in filenames:
            if not fn.lower().endswith('.md'):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, MEM_DIR).replace('\\', '/').rsplit('.', 1)[0]
            if keyword and keyword not in rel and keyword not in fn:
                continue
            items.append((rel, full))
    return sorted(items)


def export(keyword=None, list_only=False):
    items = collect(keyword)
    print('待导出 %d 条记录（来源 %s）' % (len(items), MEM_DIR))
    if not items:
        return 0
    made = []
    for rel, full in items:
        try:
            body = open(full, 'r', encoding='utf-8', errors='replace').read()
        except Exception as e:
            print('[skip] 读失败 %s: %s' % (rel, e))
            continue
        if list_only:
            print('  -', rel, '(%d 字)' % len(body))
            continue
        # 已带 frontmatter 的原样保留；否则补标准头
        if not FRONT_RE.match(body):
            body = make_frontmatter(rel, body) + '\n\n' + body
        outdir = os.path.join(OUT_DIR, safe_name(rel))
        os.makedirs(outdir, exist_ok=True)
        out = os.path.join(outdir, 'SKILL.md')
        with open(out, 'w', encoding='utf-8') as f:
            f.write(body)
        made.append(out)
    # 聚合清单（开放生态可发现性）
    if not list_only and made:
        index = ['# 朱峰智能体技能包索引（agentskills.io SKILL.md 兼容）', '',
                 '> 导出自项目记录库 private/记忆/，分发前请人工过一遍隐私。', '']
        for p in made:
            rel2 = os.path.relpath(p, OUT_DIR).replace('\\', '/')  # 2026-11-29 深测修复：双反斜杠在 Markdown 是转义符，链接失效；改正斜杠
            index.append('- [%s](%s)' % (os.path.basename(os.path.dirname(p)), rel2))
        with open(os.path.join(OUT_DIR, 'INDEX.md'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(index) + '\n')
    print('已导出 %d 个技能包 → %s' % (len(made), OUT_DIR))
    print('⚠ 分发提醒：内容含项目私有经验，分发前请人工复查隐私（密钥/他人信息）。')
    return len(made)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('keyword', nargs='?', default=None)
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()
    export(a.keyword, a.list)
