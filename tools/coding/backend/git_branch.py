#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""git_branch - 分支管理（列表/创建/切换/删除，只读为主）

设计对齐 git_log/git_save 既有范式：全部命令走 git_async（超时+锁+shquote）。
操作范围（body.op）：
- list    默认：列出所有分支（-a，含当前标记与最后提交）
- create  新建分支（不切换，git branch <name>）
- switch  切换分支（git checkout <name>；工作区脏时拒绝，防丢改动）
- delete  删除分支（只允许 -d 安全删除，已合并才成功）
分支名校验：仅允许字母数字 ._-/ 与中文，拒绝空格与 shell 元字符。
"""
import os
import re
from tools.coding.backend import git_async


TOOL_META = {
    'capability': ['fs', 'process'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'git_branch handler',
}

TOOL_NAME = 'git_branch'

_NAME_RE = re.compile(r'^[\w\u4e00-\u9fff\./\-]+$')


def _check_name(name):
    if not name or len(name) > 120:
        return '分支名非法（空或超长）'
    if not _NAME_RE.match(name):
        return '分支名含非法字符：仅允许字母数字 ._-/ 与中文'
    if name.startswith('-') or '..' in name or name.endswith('.lock'):
        return '分支名以 - 开头/含 ../以 .lock 结尾均禁止'
    return None


def handle(body, ctx):
    try:
        path = body.get('path', '') or getattr(ctx, 'project_dir', '') or '.'
        if not isinstance(path, str) or len(path) > 500:
            ctx.send_json({'ok': False, 'error': 'path 参数非法'})
            return
        path = os.path.abspath(path)
        op = (body.get('op') or 'list').strip().lower()
        name = (body.get('name') or '').strip()

        if op == 'list':
            r = git_async.run('git branch -a -v --no-abbrev', cwd=path)
            if r.returncode != 0:
                ctx.send_json({'ok': False, 'error': (r.stderr or '').strip() or 'git branch 失败'})
                return
            branches = []
            cur = ''
            for l in (r.stdout or '').splitlines():
                if not l.strip():
                    continue
                is_cur = l.startswith('*')
                n = l[2:].split()
                if not n:
                    continue
                b = {'current': is_cur, 'name': n[0], 'commit': n[1] if len(n) > 1 else ''}
                if is_cur:
                    cur = n[0]
                branches.append(b)
            ctx.send_json({'ok': True, 'op': op, 'current': cur, 'branches': branches})

        # ── release：semver 版本号自动推导（P2 2026-12-05 alpha，semantic-release 式）──
        # 读 tag 确定基线，扫描其后提交（feat→MINOR / fix|perf→PATCH / breaking→MAJOR），
        # 输出 next 版本 + CHANGELOG 分段；纯只读，不打 tag。
        if op == 'release':
            from tools.coding.backend import git_semantic as _gsem
            try:
                _n = max(10, min(2000, int(body.get('count', 500))))
            except (TypeError, ValueError):
                _n = 500
            _tr = git_async.run('git describe --tags --abbrev=0 --match "v[0-9]*"', cwd=path)
            cur_tag = (_tr.stdout or '').strip() if _tr.returncode == 0 else None
            rng = (git_async.shquote(cur_tag) + '..HEAD') if cur_tag else 'HEAD'
            # 【防 cmd %VAR% 成对吞吃 format】P2 探针 T4 定罪（2026-12-05 alpha）：
            # --format 含多个 % 时被 cmd 成对展开吃掉 → window=0；单 % 占位符实测存活
            # （T6c --format=%s 对照通过）。故逐字段单 % 调用，行数对齐 zip；
            # BREAKING CHANGE 正文用 --grep 独立检（grep 模式无 %，不经过该坑）。
            # 【防吞吃双层坑】① cmd %VAR% 成对展开（T4 定罪 window=0）；② Python % 格式化
            # 把 --format=%H 当占位符（T4 二轮定罪 not enough arguments）——字面 % 一律写 %%
            _rh = git_async.run('git log %s -%d --format=%%H' % (rng, _n), cwd=path)
            _rs = git_async.run('git log %s -%d --format=%%s' % (rng, _n), cwd=path)
            if _rh.returncode != 0 or _rs.returncode != 0:
                ctx.send_json({'ok': False, 'error': (_rh.stderr or _rs.stderr or '').strip() or 'git log 失败'})
                return
            hashes = [x.strip() for x in (_rh.stdout or '').splitlines() if x.strip()]
            subjects = [x for x in (_rs.stdout or '').splitlines()]
            _rbk = git_async.run('git log %s -%d --grep=%s --format=%%H'
                                 % (rng, _n, git_async.shquote('^BREAKING CHANGE')), cwd=path)
            _bk_set = set(x.strip() for x in (_rbk.stdout or '').splitlines() if x.strip()) if _rbk.returncode == 0 else set()
            m = min(len(hashes), len(subjects))
            parsed = []
            for i in range(m):
                p = _gsem.parse(subjects[i]) or {}
                parsed.append({'type': p.get('type'), 'breaking': p.get('breaking', False) or (hashes[i] in _bk_set),
                               'subject': p.get('subject') or subjects[i],
                               'hash': hashes[i], 'body': '',
                               'snapshot': p.get('snapshot', False)})
            rel = _gsem.release(parsed, current=cur_tag)
            rel['window'] = len(parsed)
            rel['base_tag'] = cur_tag
            ctx.send_json(rel)
            return
            return

        err = _check_name(name)
        if err:
            ctx.send_json({'ok': False, 'error': err})
            return

        if op == 'create':
            r = git_async.run('git branch ' + git_async.shquote(name), cwd=path)
        elif op == 'switch':
            # 工作区脏时拒绝切换（防丢未提交改动；untracked 不拦）
            s = git_async.run('git status --porcelain=v1 -uno', cwd=path)
            dirty = [l for l in (s.stdout or '').splitlines() if l.strip() and not l.startswith('??')]
            if dirty:
                ctx.send_json({'ok': False, 'error': '工作区有 %d 处未提交改动，先保存(git_save)再切换分支' % len(dirty), 'dirty': True})
                return
            r = git_async.run('git checkout ' + git_async.shquote(name), cwd=path)
        elif op == 'delete':
            r = git_async.run('git branch -d ' + git_async.shquote(name), cwd=path)
        else:
            ctx.send_json({'ok': False, 'error': 'op 仅支持 list/create/switch/delete'})
            return

        ok = r.returncode == 0
        ctx.send_json({
            'ok': ok, 'op': op, 'name': name,
            'output': ((r.stdout or '') + (r.stderr or '')).strip()[:2000],
        })
    except Exception as e:
        ctx.send_error(str(e))
