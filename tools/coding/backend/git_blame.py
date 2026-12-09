#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""git_blame - 逐行追溯（git blame）：谁在哪次提交改的这一行

设计对齐 git_log/git_save 既有范式：命令走 git_async（超时+锁+shquote）。
body: { path?, file 必填, start?, end? }（行号 1 基，可选行范围）
porcelain 格式解析：commit hash + author + 提交摘要 + 行内容。
"""
import os
from tools.coding.backend import git_async


TOOL_META = {
    'capability': ['fs', 'process'],
    'risk': 'low',
    'rw': 'w',
    'idempotent': True,
    'scope': 'git_blame handler',
}

TOOL_NAME = 'git_blame'


def handle(body, ctx):
    try:
        path = body.get('path', '') or getattr(ctx, 'project_dir', '') or '.'
        if not isinstance(path, str) or len(path) > 500:
            ctx.send_json({'ok': False, 'error': 'path 参数非法'})
            return
        path = os.path.abspath(path)
        file = (body.get('file') or '').strip()
        if not file or len(file) > 300 or '..' in file or ':' in file.replace(':', '', 0):
            # 允许正反斜杠与盘符被 abspath 规整；这里只拦空与路径穿越片段
            if not file or '..' in file:
                ctx.send_json({'ok': False, 'error': 'file 参数非法（必填相对路径，禁止 .. 穿越）'})
                return

        rng = ''
        try:
            start = int(body.get('start') or 0)
            end = int(body.get('end') or 0)
            if start > 0 and end >= start:
                rng = ' -L %d,%d' % (start, end)
        except (TypeError, ValueError):
            pass

        cmd = 'git blame --porcelain' + rng + ' -- ' + git_async.shquote(file)
        r = git_async.run(cmd, cwd=path)
        if r.returncode != 0:
            ctx.send_json({'ok': False, 'error': ((r.stderr or '') + (r.stdout or '')).strip()[:1500] or 'git blame 失败'})
            return

        # porcelain 解析：每块以 <hash> header 行开始
        out = r.stdout or ''
        commits = {}
        lines_out = []
        cur_hash = None
        header_done = set()
        for l in out.splitlines():
            parts = l.split(' ', 2)
            if len(parts) >= 3 and len(parts[0]) >= 7 and parts[1].isdigit():
                cur_hash = parts[0]
                lines_out.append({'commit': cur_hash[:10], 'line': parts[2]})
                continue
            if cur_hash:
                if l.startswith('author ') and cur_hash not in header_done:
                    commits.setdefault(cur_hash, {})['author'] = l[7:]
                elif l.startswith('summary ') and cur_hash not in header_done:
                    commits.setdefault(cur_hash, {})['summary'] = l[8:]
                    header_done.add(cur_hash)

        by_commit = []
        for h, meta in commits.items():
            by_commit.append({'commit': h[:10], 'author': meta.get('author', ''), 'summary': meta.get('summary', '')})
        by_commit.sort(key=lambda x: -x['commit'].__len__())

        ctx.send_json({
            'ok': True,
            'file': file,
            'line_count': len(lines_out),
            'commits': by_commit[:50],
            'lines': lines_out[:800],
        })
    except Exception as e:
        ctx.send_error(str(e))
