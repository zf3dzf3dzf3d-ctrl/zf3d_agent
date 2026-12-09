#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""git_search - 提交历史搜索（git log -S / --grep / 按文件追溯）

设计对齐 git_log/git_save 既有范式：命令走 git_async（超时+锁+shquote）。
body: { path?, query 必填, mode: 'message'|'code'(默认message), file?, count? }
- message 模式：--grep 正则搜索提交说明（-i 忽略大小写）
- code 模式：-S 搜索增删该字符串的提交（pickaxe）
结果统一为 [{commit, author, date, message}]，最多 count 条（默认 50，上限 200）。
"""
import os
from tools.coding.backend import git_async


TOOL_META = {
    'capability': ['fs', 'process'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'git_search handler',
}

TOOL_NAME = 'git_search'


def handle(body, ctx):
    try:
        path = body.get('path', '') or getattr(ctx, 'project_dir', '') or '.'
        if not isinstance(path, str) or len(path) > 500:
            ctx.send_json({'ok': False, 'error': 'path 参数非法'})
            return
        path = os.path.abspath(path)
        query = (body.get('query') or '').strip()
        if not query or len(query) > 300:
            ctx.send_json({'ok': False, 'error': 'query 必填（1~300 字符）'})
            return
        mode = (body.get('mode') or 'message').strip().lower()
        try:
            n = int(str(body.get('count', 50)).strip())
        except (TypeError, ValueError):
            n = 50
        n = max(1, min(n, 200))

        q = git_async.shquote(query)
        # 注意：format 含 | 与 %，cmd 下 | 会被当管道符 → 必须整体加引号（实测教训）
        fmt = git_async.shquote('%h|%an|%ad|%s')
        # file 解析必须在 mode 分派前（code 分派要用它定窗口策略）
        file = (body.get('file') or '').strip()
        if file:
            if len(file) > 300 or '..' in file:
                ctx.send_json({'ok': False, 'error': 'file 参数非法'})
                return

        if mode == 'code':
            # pickaxe -S 全历史走查实测 2k 提交仓库 >60s 超时（大 blob 解压成本随窗口
            # 陡增：实测 500 窗口 0.2s / 2000 窗口 60s+）——默认限定扫描窗口到最近
            # SCAN_WINDOW=500 个提交（gitleaks 式范围限定，工程折中）；scope='all'
            # 可放开全历史（60s 超时内可能超时，超时返回明确错误）；指定 file 时
            # git 自带 pathspec 剪枝，成本大幅降低 → 有 file 时自动放开窗口。
            SCAN_WINDOW = 500
            scope = (body.get('scope') or 'recent').strip().lower()
            rng = ''
            if scope != 'all' and not file:
                rc = git_async.run('git rev-list --count HEAD', cwd=path)
                try:
                    total_c = int((rc.stdout or '0').strip() or 0)
                except ValueError:
                    total_c = 0
                if total_c > SCAN_WINDOW:
                    rng = ' HEAD~%d..HEAD' % SCAN_WINDOW
            cmd = 'git log -%d -S %s --format=%s --date=short%s' % (n, q, fmt, rng)
            if file:
                cmd += ' -- ' + git_async.shquote(file)
            r = git_async.run(cmd, cwd=path, timeout=60)
            if r.returncode == -9:
                ctx.send_json({'ok': False, 'error': 'code 模式扫描超时(60s)：该关键词历史命中过多。'
                               '建议加 file 限定文件、或换更精确的关键词重试'})
                return
        elif mode == 'message':
            cmd = 'git log -%d --grep=%s -i --format=%s --date=short' % (n, q, fmt)
            if file:
                cmd += ' -- ' + git_async.shquote(file)
            r = git_async.run(cmd, cwd=path)
        else:
            ctx.send_json({'ok': False, 'error': "mode 仅支持 'message' / 'code'"})
            return

        if r.returncode != 0:
            ctx.send_json({'ok': False, 'error': ((r.stderr or '') + (r.stdout or '')).strip()[:1500] or 'git log 搜索失败'})
            return

        commits = []
        for l in (r.stdout or '').splitlines():
            parts = l.split('|', 3)
            if len(parts) == 4:
                commits.append({'commit': parts[0], 'author': parts[1], 'date': parts[2], 'message': parts[3]})

        ctx.send_json({
            'ok': True,
            'query': query,
            'mode': mode,
            'file': file,
            'total': len(commits),
            'commits': commits,
        })
    except Exception as e:
        ctx.send_error(str(e))
