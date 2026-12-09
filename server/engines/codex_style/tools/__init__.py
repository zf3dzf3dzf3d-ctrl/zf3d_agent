#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
codex_style/tools - Codex 引擎专属工具集（物理隔离，自研实现）

设计哲学（源自 codex CLI 精髓，非照搬）：
1. 审批意识：所有写操作先 produce diff/预览，`propose_write` 只提案不落盘，
   需模型或用户再次确认后调用 `apply_patch`
2. 破坏性隔离：run_code 记录到审计日志，输出带超时
3. 事实优先：read 工具返回带行号，方便模型精准 replace
"""

import os
import json
import time
import threading
import subprocess

from engines.common.tool_base import (
    Registry, resolve_path, clip_text, tool_event, prune_sensitive_dirs,
)
from engines.common.safety_wall import (
    backup_before_write, check_shell_command, check_code, core_file_warning,
)
try:
    # 【C7 密钥出口闸 2026-12-06 bravo·组3】public/ 写出防泄密（critical 拒 / high 警告）
    from secret_guard import check_write, warn_suffix
except Exception:  # 引擎独立进程 sys.path 不可达时降级：闸门缺席不瘫痪工具
    check_write = None
    warn_suffix = lambda _r: ''  # noqa: E731
from engines.common.shell_exec import run_shell

registry = Registry('codex_style')

READ_LIMIT = 12000
RUN_TIMEOUT = 30
_AUDIT_LOCK = threading.Lock()


def _audit(ctx, tool, detail):
    with _AUDIT_LOCK:
        try:
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'audit.log')
            with open(path, 'a', encoding='utf-8') as f:
                f.write(json.dumps({'ts': time.time(), 'tool': tool, 'detail': detail}, ensure_ascii=False) + '\n')
        except Exception:
            pass
    tool_event(ctx, 'audit', {'tool': tool, 'detail': detail})


# ---------------------------------------------------------------- read（带行号，codex 特色）

@registry.register(
    'codex_read',
    'Read a text file. Returns content prefixed with line numbers (use them for precise edits).',
    {'type': 'object', 'properties': {'path': {'type': 'string'}}, 'required': ['path']},
)
def codex_read(args, ctx):
    full = resolve_path(args.get('path'), ctx.get('project_path'))
    if not full or not os.path.isfile(full):
        return False, 'file not found or path not allowed: %s' % args.get('path')
    with open(full, 'r', encoding='utf-8-sig', errors='replace') as f:
        text = f.read(READ_LIMIT * 4)
    lines = text.splitlines()
    numbered = '\n'.join('%5d| %s' % (i + 1, ln) for i, ln in enumerate(lines))
    out = clip_text(numbered, READ_LIMIT, '…[lines clipped, use read_lines for ranges]')
    _audit(ctx, 'codex_read', {'path': full})
    return True, out


@registry.register(
    'codex_read_lines',
    'Read a line range of a file (1-based, inclusive). Cheaper than full read.',
    {'type': 'object', 'properties': {
        'path': {'type': 'string'},
        'start': {'type': 'integer'},
        'end': {'type': 'integer'}}, 'required': ['path']},
)
def codex_read_lines(args, ctx):
    full = resolve_path(args.get('path'), ctx.get('project_path'))
    if not full or not os.path.isfile(full):
        return False, 'file not found: %s' % args.get('path')
    start = max(1, int(args.get('start') or 1))
    end = int(args.get('end') or start + 400)
    with open(full, 'r', encoding='utf-8-sig', errors='replace') as f:
        lines = f.readlines()
    seg = lines[start - 1:end]
    return True, '\n'.join('%5d| %s' % (start + i, ln.rstrip('\n')) for i, ln in enumerate(seg))


@registry.register(
    'codex_list_dir',
    'List directory tree (depth-limited).',
    {'type': 'object', 'properties': {
        'path': {'type': 'string'},
        'depth': {'type': 'integer'}}, 'required': []},
)
def codex_list_dir(args, ctx):
    base = resolve_path(args.get('path') or '.', ctx.get('project_path'))
    if not base or not os.path.isdir(base):
        return False, 'dir not found: %s' % args.get('path')
    depth = min(4, max(1, int(args.get('depth') or 2)))
    out = []
    for root, dirs, files in os.walk(base):
        rel = os.path.relpath(root, base)
        if rel.count(os.sep) >= depth:
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('node_modules', '__pycache__')]
        # [20261123 安全收口] 敏感目录(private/browser_profile等)在浅层真实剪除，
        # 不再只在深层空分支里做无效剪枝
        dirs[:] = prune_sensitive_dirs(dirs)
        indent = '  ' * rel.count(os.sep)
        if rel != '.':
            out.append(indent + os.path.basename(root) + '/')
        for fn in sorted(files)[:50]:
            out.append(indent + '  ' + fn)
    return True, clip_text('\n'.join(out), 8000)


# ---------------------------------------------------------------- 提案-审批-落盘（codex 核心）

def _unified_diff(old, new, path):
    import difflib
    return '\n'.join(difflib.unified_diff(
        str(old).splitlines(), str(new).splitlines(),
        fromfile='a/' + path, tofile='b/' + path, lineterm=''))


@registry.register(
    'codex_propose_write',
    'Propose a file write. Shows a diff, does NOT write. Then call codex_apply_write to commit.',
    {'type': 'object', 'properties': {
        'path': {'type': 'string'},
        'content': {'type': 'string'}}, 'required': ['path', 'content'], },
)
def codex_propose_write(args, ctx):
    full = resolve_path(args.get('path'), ctx.get('project_path'))
    if not full:
        return False, 'path not allowed: %s' % args.get('path')
    try:
        from path_policy import sanitize_write_path
        full, _warn = sanitize_write_path(full)
    except Exception:
        pass
    old = ''
    if os.path.isfile(full):
        with open(full, 'r', encoding='utf-8-sig', errors='replace') as f:
            old = f.read()
    diff = _unified_diff(old, args.get('content', ''), args.get('path'))
    pending = ctx.setdefault('_codex_pending_writes', {})
    pending[args.get('path')] = {'full': full, 'content': args.get('content', '')}
    _audit(ctx, 'codex_propose_write', {'path': full, 'diff_lines': diff.count('\n') + 1})
    # 推送 proposal 事件（含 diff 预览），供前端展示确认信息/审计
    tool_event(ctx, 'proposal', {
        'path': full,
        'is_new_file': not os.path.isfile(full),
        'diff_lines': diff.count('\n') + 1,
        'diff': clip_text(diff, 6000),
    })

    if os.path.isfile(full):
        return True, 'PROPOSED (existing file, diff below):\n' + clip_text(diff, 6000)
    return True, 'PROPOSED (new file, %d chars). Call codex_apply_write to commit.' % len(args.get('content', ''))


@registry.register(
    'codex_apply_write',
    'Commit a previously proposed write (must call codex_propose_write first). Backs up to .bak.',
    {'type': 'object', 'properties': {'path': {'type': 'string'}}, 'required': ['path']},
)
def codex_apply_write(args, ctx):
    pending = ctx.get('_codex_pending_writes') or {}
    p = pending.pop(args.get('path'), None)
    if not p:
        return False, 'no pending proposal for %s; call codex_propose_write first (approval flow)' % args.get('path')
    full = p['full']
    # 【C7 密钥出口闸 2026-12-06 bravo·组3】public/ 写入：critical 密钥直接拒绝
    if check_write is not None:
        _sg = check_write(full, p['content'])
        if not _sg['ok']:
            _audit(ctx, 'codex_apply_write_blocked', {'path': full, 'counts': _sg.get('counts')})
            return False, _sg['reason']
    # 安全墙：统一备份目录（backups/tool_writes/，替代散落的 .bak）+ 核心文件提示
    backup_before_write(full, tag='codex_apply_write')
    warn = core_file_warning(full) + warn_suffix(_sg if check_write is not None else {'level': 'pass'})
    os.makedirs(os.path.dirname(full) or '.', exist_ok=True)
    with open(full, 'w', encoding='utf-8') as f:
        f.write(p['content'])
    _audit(ctx, 'codex_apply_write', {'path': full, 'size': len(p['content'])})
    return True, 'written: %s (%d bytes, backup .bak if replaced)%s' % (args.get('path'), len(p['content']), warn)


@registry.register(
    'codex_replace',
    'Exact text replace in a file (single occurrence). Shows no diff; audit-logged. Backup .bak automatic.',
    {'type': 'object', 'properties': {
        'path': {'type': 'string'},
        'old_text': {'type': 'string'},
        'new_text': {'type': 'string'}}, 'required': ['path', 'old_text', 'new_text']},
)
def codex_replace(args, ctx):
    full = resolve_path(args.get('path'), ctx.get('project_path'))
    if not full or not os.path.isfile(full):
        return False, 'file not found: %s' % args.get('path')
    with open(full, 'r', encoding='utf-8-sig', errors='replace') as f:
        data = f.read()
    old = args.get('old_text', '')
    if data.count(old) != 1:
        return False, 'old_text matches %d times (need exactly 1)' % data.count(old)
    # 【C7 密钥出口闸 2026-12-06 bravo·组3】public/ 写入：critical 密钥直接拒绝
    if check_write is not None:
        _sg = check_write(full, args.get('new_text', ''))
        if not _sg['ok']:
            _audit(ctx, 'codex_replace_blocked', {'path': full, 'counts': _sg.get('counts')})
            return False, _sg['reason']
    # 安全墙：统一备份目录 + 核心文件提示
    backup_before_write(full, tag='codex_replace')
    warn = core_file_warning(full) + warn_suffix(_sg if check_write is not None else {'level': 'pass'})
    with open(full, 'w', encoding='utf-8') as f:
        f.write(data.replace(old, args.get('new_text', ''), 1))
    _audit(ctx, 'codex_replace', {'path': full})
    return True, 'replaced 1 occurrence in %s%s' % (args.get('path'), warn)


# ---------------------------------------------------------------- 执行（超时 + 审计）

@registry.register(
    'codex_run_code',
    'Run a shell command in the project directory. Hard timeout, output truncated, audit-logged.',
    {'type': 'object', 'properties': {
        'code': {'type': 'string'},
        'timeout': {'type': 'integer'}}, 'required': ['code']},
    dangerous=True,
)
def codex_run_code(args, ctx):
    code = args.get('code', '')
    # 安全墙第二层：危险命令 / 编码事故拦截
    deny = check_shell_command(code) or check_code(code)
    if deny:
        _audit(ctx, 'codex_run_code_blocked', {'cmd': code[:200]})
        return False, deny
    timeout = min(120, max(1, int(args.get('timeout') or RUN_TIMEOUT)))
    # 删除操作 100% 兜底：删除命令先移入缓冲垃圾箱再改写为占位 echo
    trash_notes = None
    try:
        import sys as _sys
        _ti_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))))), 'tools', 'coding', 'backend')
        if _ti_dir not in _sys.path:
            _sys.path.insert(0, _ti_dir)
        import trash_intercept
        code, trash_notes = trash_intercept.rewrite_command(
            code, ctx.get('project_path') or '.')
    except Exception as _te:
        trash_notes = ['[zf-trash] 拦截器异常(命令原样执行): %s' % _te]
    _audit(ctx, 'codex_run_code', {'cmd': code[:200], 'timeout': timeout})
    try:
        # 【2026-12-02 charlie】run_code 强制回归项目工作路径：ctx.project_path 无效时传 None，
        # 由 shell_exec._resolve_cwd 统一兜底（活动项目→server目录，绝不落进程 cwd——
        # 进程 cwd 会被 shell_exec 多行 .bat 的 cd /d 残留带偏，实证 E:\work\web 事故 0252a0a8）。
        _wd_run = ctx.get('project_path')
        if not (_wd_run and os.path.isdir(_wd_run)):
            _wd_run = None
        rc, _o, _e, _note = run_shell(code, timeout=timeout, cwd=_wd_run)
        out = (_o or b'').decode('utf-8', 'replace')[-6000:]
        err = (_e or b'').decode('utf-8', 'replace')[-3000:]
        result = 'exit=%d\n--- stdout ---\n%s\n--- stderr ---\n%s' % (rc, out or '(empty)', err or '(empty)')
        if _note:
            result = _note + '\n' + result
        if trash_notes:
            result = '\n'.join(trash_notes) + '\n' + result
        return True, result
    except subprocess.TimeoutExpired:
        msg = 'command timed out after %ss (killed)' % timeout
        if trash_notes:
            msg = '\n'.join(trash_notes) + '\n' + msg
        return False, msg


# ---------------------------------------------------------------- diffstat + 审批档位（v3 独有）

_VALID_MODES = ('read_only', 'auto_edit', 'full_access')
_APPROVAL_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              '_state', 'approval_mode')


def _get_mode_file():
    try:
        with open(_APPROVAL_FILE, 'r', encoding='utf-8-sig') as f:
            return f.read().strip()
    except OSError:
        return 'auto_edit'


def _set_mode_file(mode):
    os.makedirs(os.path.dirname(_APPROVAL_FILE), exist_ok=True)
    with open(_APPROVAL_FILE, 'w', encoding='utf-8') as f:
        f.write(mode)

@registry.register(
    'codex_diffstat',
    'Show diff statistics (lines added/removed) between current file and a pending proposal, or stat a file size.',
    {'type': 'object', 'properties': {'path': {'type': 'string'}}, 'required': ['path']},
)
def codex_diffstat(args, ctx):
    full = resolve_path(args.get('path'), ctx.get('project_path'))
    if not full:
        return False, 'path not allowed'
    pending = (ctx.get('_codex_pending_writes') or {}).get(args.get('path'))
    if not pending:
        if not os.path.isfile(full):
            return False, 'file not found and no pending proposal'
        with open(full, 'r', encoding='utf-8-sig', errors='replace') as f:
            n = len(f.read().splitlines())
        return True, '%s: %d lines (on disk, no pending proposal)' % (args.get('path'), n)
    if os.path.isfile(full):
        with open(full, 'r', encoding='utf-8-sig', errors='replace') as f:
            old_lines = f.read().splitlines()
    else:
        old_lines = []
    new_lines = pending['content'].splitlines()
    added = len([l for l in new_lines if l not in old_lines])
    removed = len([l for l in old_lines if l not in new_lines])
    return True, '%s: +%d/-%d lines pending (use codex_apply_write to commit)' % (args.get('path'), added, removed)


@registry.register(
    'codex_set_approval',
    'Get or set the approval mode: read_only / auto_edit / full_access. Omit mode to query current.',
    {'type': 'object', 'properties': {'mode': {'type': 'string', 'enum': list(_VALID_MODES)}}, 'required': []},
)
def codex_set_approval(args, ctx):
    mode = args.get('mode')
    if not mode:
        return True, 'current approval mode: %s' % (ctx.get('_codex_approval') or _get_mode_file())
    if mode not in _VALID_MODES:
        return False, 'invalid mode (use: %s)' % '/'.join(_VALID_MODES)
    _set_mode_file(mode)
    return True, 'approval mode switched to %s' % mode


@registry.register(
    'codex_audit',
    'Replay the audit log: last N audited actions (reads, writes, commands) of this engine.',
    {'type': 'object', 'properties': {'last': {'type': 'integer'}}, 'required': []},
)
def codex_audit(args, ctx):
    try:
        n = min(50, max(1, int(args.get('last') or 10)))
    except (TypeError, ValueError):
        n = 10
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'audit.log'),
                  'r', encoding='utf-8') as f:
            lines = f.readlines()
    except OSError:
        return True, '(audit log empty)'
    return True, ''.join(lines[-n:]) or '(empty)'


@registry.register(
    'search_archive',
    'Search archived tool-result dumps (overlong outputs previously rejected & saved) by keyword (regex ok). Returns snippets with file paths; use read_file on the path to retrieve the full original. Optional filter: tool name.',
    {'type': 'object', 'properties': {
        'keyword': {'type': 'string'}, 'tool': {'type': 'string'}}, 'required': ['keyword']},
)
def search_archive_tool(args, ctx):
    from engines.common.search_archive import search_archive
    r = search_archive(str(args.get('keyword') or ''), args.get('tool'))
    if not r.get('_ok'):
        return False, r.get('error') or 'search failed'
    if not r.get('hits'):
        return True, '(no hits) %s' % r.get('note', '')
    lines = []
    for h in r['hits']:
        lines.append('%s [%s %s]' % (h['path'], h.get('tool'), h.get('time')))
        for s in h['snippets']:
            lines.append('  ' + s)
    return True, '\n'.join(lines)


def get_registry():
    return registry
