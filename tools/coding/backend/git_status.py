#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""git_status - 查看工作区状态（分支/同步状态/变更文件分组）

设计对齐 git_log/git_save 既有范式：
- 全部命令走 git_async（强制超时+进程级锁+Windows 引号安全），防卡死；
- path 缺省 ctx.project_dir；
- 返回结构化 JSON：branch/ahead/behind/head + 变更文件按 staged/unstaged/untracked/conflicted 分组。
"""
import os
from tools.coding.backend import git_async


TOOL_META = {
    'capability': ['fs', 'process'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'git_status handler',
}

TOOL_NAME = 'git_status'


def handle(body, ctx):
    try:
        path = body.get('path', '') or getattr(ctx, 'project_dir', '') or '.'
        if not isinstance(path, str) or len(path) > 500:
            ctx.send_json({'ok': False, 'error': 'path 参数非法'})
            return
        path = os.path.abspath(path)

        # porcelain v1：首行 ## 分支与同步状态，其后每行 XY 文件名
        r = git_async.run('git status --porcelain=v1 -b', cwd=path)
        if r.returncode != 0:
            ctx.send_json({'ok': False, 'error': (r.stderr or r.stdout or 'git status 失败').strip()})
            return

        lines = [l for l in (r.stdout or '').splitlines() if l.strip()]
        branch = ahead = behind = ''
        body_lines = lines
        if lines and lines[0].startswith('##'):
            body_lines = lines[1:]
            seg = lines[0][2:].strip()
            if '...' in seg:
                branch, up = seg.split('...', 1)
                branch = branch.strip()
                if 'ahead' in up:
                    ahead = up.split('ahead')[1].split(',')[0].split(']')[0].strip()
                if 'behind' in up:
                    behind = up.split('behind')[1].split(']')[0].strip()
            else:
                branch = seg

        changes = {'staged': [], 'unstaged': [], 'untracked': [], 'conflicted': []}
        for l in body_lines:
            code = l[:2]
            name = l[3:].strip() if len(l) > 3 else l.strip()
            x, y = code[0], code[1]
            if code == '??':
                changes['untracked'].append(name)
            elif x in ('U', 'A') and y in ('U', 'A') or x == 'U' or y == 'U' or code in ('AA', 'DD'):
                changes['conflicted'].append(name)
            else:
                if x not in (' ', '?'):
                    changes['staged'].append(name)
                if y not in (' ', '?'):
                    changes['unstaged'].append(name)

        # 最近一次提交（供前端展示 HEAD）；format 含空格必须加引号防拆参
        r2 = git_async.run('git log -1 --pretty=format:%s --date=short' % git_async.shquote('%h %s'), cwd=path)
        head = (r2.stdout or '').strip() if r2.returncode == 0 else ''

        total = sum(len(v) for v in changes.values())
        ctx.send_json({
            'ok': True,
            'path': path,
            'branch': branch,
            'ahead': ahead,
            'behind': behind,
            'head': head,
            'total_changes': total,
            'changes': changes,
            'clean': total == 0,
        })
    except Exception as e:
        ctx.send_error(str(e))
