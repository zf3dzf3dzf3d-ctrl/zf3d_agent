#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""git_release - semantic-release 式版本推导工具（对标 semantic-release CLI）

【P2-3 接线 2026-12-05 bravo】把 git_semantic.release() 纯函数接到工具层：
从 git log（自最近 vX.Y.Z tag 起）收集提交 → git_semantic.parse 逐条解析 →
按 semver 2.0.0 推导下一版本（feat→MINOR / fix,perf→PATCH / !或BREAKING CHANGE→MAJOR，
[自动快照] 提交不参与推导）→ 生成 CHANGELOG 片段；可选 body.tag=true 落 annotated tag。

用法 body:
  { path?, current?, tag?: false, limit?: 400 }
  - current: 显式指定当前版本（缺省自动探测最新 vX.Y.Z tag，探测不到从 v0.0.0 起算）
  - tag:     true 时若推导成功且 tag 不存在，自动 git tag -a <next> -m "release <next>"
返回:
  { ok, current, next, bump, stats, changelog:{breaking,features,fixes,other}, changelog_md, tagged }
"""
import os
import re
from tools.coding.backend import git_async
from tools.coding.backend import git_semantic


TOOL_META = {
    'capability': ['fs', 'process'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'git_release handler',
}

TOOL_NAME = 'git_release'

_TAG_RE = re.compile(r'^v\d+\.\d+\.\d+$')
_LOG_SEP = '\x1e'   # 记录分隔
_FIELD_SEP = '\x1f'  # 字段分隔


def _latest_tag(path):
    """探测仓库里最新的 vX.Y.Z tag；没有返回 None。"""
    r = git_async.run('git tag -l "v[0-9]*" --sort=-v:refname', cwd=path)
    if r.returncode != 0:
        return None
    for ln in (r.stdout or '').splitlines():
        t = ln.strip()
        if _TAG_RE.match(t):
            return t
    return None


def _collect_commits(path, since_tag, limit):
    """收集（tag..HEAD 或全部）提交 → [{type,breaking,subject,hash,body,snapshot}]；出错返回 (None, err)。"""
    rng = ('%s..HEAD' % since_tag) if since_tag else 'HEAD'
    fmt = '--format=%H' + _FIELD_SEP + '%s' + _FIELD_SEP + '%b' + _LOG_SEP
    r = git_async.run('git log %s -n %d %s' % (rng, limit, fmt), cwd=path)
    if r.returncode != 0:
        return None, 'git log 失败: %s' % ((r.stderr or '').strip()[:300])
    commits = []
    for rec in (r.stdout or '').split(_LOG_SEP):
        rec = rec.strip()
        if not rec:
            continue
        parts = rec.split(_FIELD_SEP)
        if len(parts) < 2:
            continue
        h, subject = parts[0], parts[1].strip()
        body = parts[2].strip() if len(parts) > 2 else ''
        p = git_semantic.parse(subject)
        if p is None:
            continue  # 非 conventional 消息不参与推导（与 semantic-release 一致）
        commits.append({
            'hash': h, 'subject': p.get('subject') or subject,
            'type': p.get('type'), 'breaking': bool(p.get('breaking')) or git_semantic.parse_breaking(body),
            'snapshot': bool(p.get('snapshot')), 'body': body,
        })
    return commits, None


def _changelog_md(ver, bump, cl):
    """changelog dict → Markdown 片段（Features/Fixes/Breaking 三段式）。"""
    lines = ['## %s（%s）' % (ver, bump)]
    if cl.get('breaking'):
        lines.append('')
        lines.append('### ⚠️ Breaking Changes')
        lines += ['- %s (%s)' % (c['subject'], c['hash']) for c in cl['breaking']]
    if cl.get('features'):
        lines.append('')
        lines.append('### ✨ Features')
        lines += ['- %s (%s)' % (c['subject'], c['hash']) for c in cl['features']]
    if cl.get('fixes'):
        lines.append('')
        lines.append('### 🐛 Fixes')
        lines += ['- %s (%s)' % (c['subject'], c['hash']) for c in cl['fixes']]
    return '\n'.join(lines) if len(lines) > 1 else ''


def handle(body, ctx):
    try:
        path = body.get('path', '') or getattr(ctx, 'project_dir', '') or '.'
        if not isinstance(path, str) or len(path) > 500:
            ctx.send_json({'ok': False, 'error': 'path 参数非法'})
            return
        path = os.path.abspath(path)
        limit = body.get('limit') if isinstance(body.get('limit'), int) else None
        if limit is None:
            limit = body.get('count') if isinstance(body.get('count'), int) else 400  # 兼容前端 count 传参
        limit = max(10, min(limit, 2000))

        # 1. 当前版本：显式指定 > 自动探测 > v0.0.0
        current = (body.get('current') or '').strip() or None
        tag_src = 'explicit' if current else None
        if not current:
            current = _latest_tag(path)
            tag_src = 'tag' if current else 'default(v0.0.0)'

        # 2. 收集并解析提交（显式 current 且是合法 tag 时，若 tag 真实存在也作窗口下界——
        #    幂等重跑场景：current=v1.0.0 + tag=true 第二次执行时窗口仍从 v1.0.0 起算。
        #    【Windows 兼容】用 git tag -l 精确名判断，不用 rev-parse ^{tag}——cmd 下 ^ 是转义字符会被吃掉）
        since = None
        if current and _TAG_RE.match(current):
            ex = git_async.run('git tag -l %s' % current, cwd=path)
            if ex.returncode == 0 and (ex.stdout or '').strip():
                since = current
                if tag_src == 'explicit':
                    tag_src = 'explicit-tag'
        commits, err = _collect_commits(path, since, limit)
        if commits is None:
            ctx.send_json({'ok': False, 'error': err})
            return

        # 3. 纯函数推导（git_semantic.release）
        rel = git_semantic.release(commits, current=current)

        if not rel.get('ok'):
            # 无可 bump 提交或版本号解析失败——如实返回，不造数据
            ctx.send_json({
                'ok': False, 'path': path, 'current': rel.get('current') or current,
                'next': rel.get('next') or current, 'tag_source': tag_src,
                'error': rel.get('reason') or rel.get('error') or '无可 bump 提交',
                'stats': rel.get('stats'),
            })
            return

        # 4. 可选：落 annotated tag（幂等保护：tag 已存在则跳过不报错）
        tagged = False
        tag_err = ''
        if body.get('tag'):
            next_v = rel['next']
            exist = git_async.run('git tag -l %s' % next_v, cwd=path)
            if (exist.stdout or '').strip():
                tag_err = 'tag %s 已存在，跳过' % next_v
            else:
                rt = git_async.run('git tag -a %s -m "release %s"' % (next_v, next_v), cwd=path)
                if rt.returncode == 0:
                    tagged = True
                else:
                    tag_err = (rt.stderr or '').strip()[:200]

        ctx.send_json({
            'ok': True, 'path': path,
            'current': rel['current'], 'next': rel['next'], 'bump': rel['bump'],
            'tag_source': tag_src, 'stats': rel['stats'],
            'changelog': rel['changelog'],
            'changelog_md': _changelog_md(rel['next'], rel['bump'], rel['changelog']),
            'tagged': tagged, 'tag_note': tag_err,
            'scanned': len(commits),
        })
    except Exception as e:
        ctx.send_error(str(e))
