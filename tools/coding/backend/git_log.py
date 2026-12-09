#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""git_log - 查看git提交历史"""
import os  # shlex 已移除：引号包裹统一走 git_async.shquote/build_commit（2026-12-03）
from tools.coding.backend import git_async


TOOL_META = {
    'capability': ['fs', 'process'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'git_log handler',
}

TOOL_NAME = 'git_log'


def handle(body, ctx):
    """处理git log请求：查看提交历史"""
    try:
        path = body.get('path', '') or ctx.project_dir
        # 【P1#38 修复 2026-12-04 alpha车道】count 注入修复：count 原样拼进 `git log -N`
        # （`count="20 --all"` 即可夹带任意参数）。强制整数化并夹紧 1..200。
        try:
            _n = int(str(body.get('count', 20)).strip())
        except (TypeError, ValueError):
            _n = 20
        count = max(1, min(_n, 200))
        author = body.get('author', '')
        oneline = body.get('oneline', True)
        file = body.get('file', '')
        files = body.get('files', None)

        # 构建命令
        cmd = 'git log -' + str(count)
        if oneline:
            cmd += ' --oneline'
        else:
            cmd += ' --format=%h|%an|%ad|%s --date=short'
        if author:
            cmd += ' --author=' + git_async.shquote(author)

        # 文件过滤
        target_files = []
        if file:
            target_files.append(file)
        if files:
            target_files.extend(files)
        if target_files:
            cmd += ' -- ' + ' '.join(git_async.shquote(f) for f in target_files)

        r = git_async.run(cmd, cwd=path)

        commits = []
        formatted_lines = []

        if r.returncode == 0 and r.stdout.strip():
            for line in r.stdout.strip().split('\n'):
                line = line.strip()
                if not line:
                    continue
                if oneline:
                    # --oneline 格式: "abc1234 commit message"
                    parts = line.split(' ', 1)
                    commits.append({
                        'hash': parts[0],
                        'author': '',
                        'date': '',
                        'message': parts[1] if len(parts) > 1 else ''
                    })
                    formatted_lines.append(line)
                else:
                    # 自定义格式: "hash|author|date|message"
                    parts = line.split('|', 3)
                    if len(parts) >= 4:
                        commits.append({
                            'hash': parts[0],
                            'author': parts[1],
                            'date': parts[2],
                            'message': parts[3]
                        })
                        formatted_lines.append(
                            parts[0] + ' | ' + parts[1] + ' | ' + parts[2] + ' | ' + parts[3]
                        )

        formatted = '\n'.join(formatted_lines)

        ctx.send_json({
            'ok': True,
            'commits': commits,
            'formatted': formatted
        })
    except Exception as e:
        ctx.send_error(str(e))
