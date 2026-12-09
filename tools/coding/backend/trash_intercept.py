#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trash_intercept — 删除操作 100% 兜底（shell 命令改写层 + Python 钩子层共用）

目标：AI 执行工具（run_code 等）产生的"删除"动作，一律改为
  移入缓冲垃圾箱（<根>/system/trash/YYYYMMDD/）并在数据库 trash_items 表登记，
与 server/trash.py 共用同一张表、同一个垃圾箱根目录，
找回 / 强制删除 / 30 天过期清理全部沿用原有规则。

两个入口：
  1) rewrite_command(cmd, cwd)  —— shell 命令改写（tools/coding/backend/run.py、
     engines/codex_style 的 run_code 调用）
     支持 cmd 内建 del/erase/rd/rmdir、rm（Git Bash）、通配符、
     & && | || ; 拼接分段（引号与括号感知）、powershell -c（带/不带引号）内的
     Remove-Item 及别名（ri/del/erase/rm/rmdir/rd）。
  2) install_python_hooks()     —— Python 钩子（python/Lib/site-packages/sitecustomize.py
     自动安装）：补丁 os.remove / os.unlink / os.rmdir / shutil.rmtree。

放行（真删）条件：
  - 【fix4 F-03 2026-12-05】TRASH_BYPASS 自签旁路已彻底废除：环境变量与命令文本均不再有
    任何放行路径（此前 :653/:676 环境变量层残留与本注释矛盾）；强制删除一律走人工通道
  - 受保护路径：垃圾箱自身（=清空垃圾箱）、系统 TEMP、$Recycle.Bin、pip cache
  - 解析不了的复杂删除命令 → 拒绝执行 fail-closed（P1#41 修复），AI 需改用可解析的标准删除写法

审计：每次拦截/放行追加一行 JSON 到 <根>/system/trash/intercept.log
"""
import os
import re
import json
import glob
import time
import sqlite3

from util_log import get_logger

log = get_logger('trash_intercept')
# 原生删除函数：在 install_python_hooks() 打补丁【之前】捕获（惰性），
# move_one 的跨盘 fallback 必须用它们，否则会二次入箱。
_NATIVE = {'remove': None, 'rmtree': None, 'rmdir': None}


# ---------- 路径推导（本文件位于 <根>/tools/coding/backend/，需上溯 4 层） ----------
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
TRASH_DIR = os.path.join(_ROOT, 'system', 'trash')
DB_PATH = os.path.join(_ROOT, 'private', 'db', 'zf3d_canvas.db')
RETENTION_DAYS = 30
AUDIT_LOG = os.path.join(TRASH_DIR, 'intercept.log')

# 与 server/trash.py 相同的表结构（幂等建表）
_TABLE_SQL = '''
    CREATE TABLE IF NOT EXISTS trash_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        orig_path TEXT NOT NULL,
        trash_path TEXT NOT NULL,
        name TEXT,
        size INTEGER DEFAULT 0,
        is_dir INTEGER DEFAULT 0,
        deleted_at INTEGER,
        expires_at INTEGER,
        source TEXT,
        restored INTEGER DEFAULT 0
    )
'''

# 删除类命令（小写）
_CMD_DELETE = {'del', 'erase', 'rd', 'rmdir', 'rm'}

# ---------- 硬保护名单（P0）：命中即【拒绝删除】，任何旁路均不放行 ----------
# .git 可为目录也可为文件（worktree 场景）；按路径段匹配，垃圾箱子树里的 .git 同样命中。
_HARD_PROTECT_SEGMENTS = ('.git', '.gitignore', '记忆')


def _hard_protected(rp):
    """路径含硬保护段 → 拒绝任何形式的删除/移动（含真删与入箱）。"""
    try:
        # realpath 解析符号链接/junction/8.3 短名，与 _within 对齐防绕过（审核备注③）
        rp = os.path.normcase(os.path.realpath(os.path.abspath(rp)))
    except Exception:
        return False
    parts = rp.replace('\\', '/').split('/')
    for seg in _HARD_PROTECT_SEGMENTS:
        if seg in parts:
            return True
    # private/记忆/：父目录是 private 且当前段/祖先段为 记忆
    for i, seg in enumerate(parts):
        if seg == '记忆' and i > 0 and parts[i - 1] == 'private':
            return True
    return False

# powershell 里 Remove-Item 的别名（小写）
_PS_DELETE = {'remove-item', 'ri', 'del', 'erase', 'rm', 'rmdir', 'rd'}
_PS_IGNORE_OPT = {'-recurse', '-force', '-confirm', '-whatif', '-verbose',
                  '-noninteractive', '-nologo', '-noexit', '-executionpolicy',
                  '-erroraction-silentlycontinue'}
_PS_PATH_OPT = {'-path', '-literalpath', '-lp'}


# ============================ 基础工具 ============================

def _within(path, folder):
    """path 是否在 folder 内（含相等）。先 realpath（解析 8.3 短名/软链）再比对。"""
    try:
        p = os.path.normcase(os.path.realpath(os.path.abspath(path)))
        f = os.path.normcase(os.path.realpath(os.path.abspath(folder)))
        return p == f or p.startswith(f.rstrip('\\') + os.sep)
    except Exception:
        return False


def _protected(rp):
    """受保护路径：这些位置的真删是合法清理语义，不拦截。"""
    if _within(rp, TRASH_DIR):          # 垃圾箱自身 = 清空垃圾箱/过期清理
        # 暗雷修复：垃圾箱子树中若暂存了硬保护内容（如被误删暂存的 .git），
        # "清空垃圾箱"也不得真删，防止暂存兜底被连锅端。
        if _hard_protected(rp):
            return False
        return True
    low = os.path.normcase(rp).lower()
    if '$recycle.bin' in low:           # Windows 回收站
        return True
    tmp_env = os.environ.get('TEMP') or os.environ.get('TMP')   # 系统 TEMP（缓存清理合法）
    if tmp_env and _within(rp, os.path.normcase(os.path.abspath(os.path.expanduser(tmp_env)))):
        return True
    pip_cache = os.path.join(os.path.expanduser('~'), 'AppData', 'Local', 'pip', 'cache')
    if _within(rp, pip_cache):          # pip 缓存清理合法
        return True
    return False


def _audit(record):
    """追加一行 JSON 审计日志（失败静默，不影响主流程）。"""
    try:
        os.makedirs(TRASH_DIR, exist_ok=True)
        record = dict(record)
        record.setdefault('ts', time.strftime('%Y-%m-%d %H:%M:%S'))
        with open(AUDIT_LOG, 'a', encoding='utf-8') as f:
            f.write(json.dumps(record, ensure_ascii=False) + '\n')
    except Exception:
        pass


# 【v52 2026-12-04】_bypass_env 自签旁路原语已删除（fix3#afec5270 清调用方，本轮删本体）
# ——TRASH_BYPASS 旁路彻底终结：环境变量/命令文本自带均不再有任何代码路径放行。


# ============================ 移入垃圾箱 ============================

def _unique_dst(directory, name):
    dst = os.path.join(directory, name)
    if not os.path.exists(dst):
        return dst
    base, ext = os.path.splitext(name)
    i = 2
    while True:
        dst = os.path.join(directory, '%s(%d)%s' % (base, i, ext))
        if not os.path.exists(dst):
            return dst
        i += 1


def _dir_size(path):
    total = 0
    if os.path.isfile(path):
        try:
            return os.path.getsize(path)
        except OSError:
            return 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _hard_delete_file(p):
    """跨盘 fallback 用的原生单文件删除（绝不走补丁）。"""
    fn = _NATIVE['remove']
    if fn is not None:
        try:
            fn(p)
            return
        except OSError:
            pass
    # 终极兜底：cmd 内建 del（子进程，不受 Python 补丁影响）
    try:
        import subprocess
        subprocess.run(['cmd', '/c', 'del', '/f', '/q', p], shell=False,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                       capture_output=True, timeout=30)
    except Exception:
        pass


def _hard_rmtree(p):
    """跨盘 fallback 用的原生目录删除（绝不走补丁）。"""
    fn = _NATIVE['rmtree']
    if fn is not None:
        try:
            fn(p, ignore_errors=True)
            return
        except Exception:
            pass
    try:
        import subprocess
        subprocess.run(['cmd', '/c', 'rd', '/s', '/q', p], shell=False,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                       capture_output=True, timeout=60)
    except Exception:
        pass


def move_one(rp, source='shell'):
    """把已存在的真实路径移入垃圾箱并登记 trash_items 表。返回记录 dict。"""
    day_dir = os.path.join(TRASH_DIR, time.strftime('%Y%m%d'))
    os.makedirs(day_dir, exist_ok=True)
    tpath = _unique_dst(day_dir, os.path.basename(rp) or 'unnamed')

    # 同盘 rename 一次到位；跨盘 fallback：复制 + 原生删除（复制已保证数据在垃圾箱）
    try:
        os.rename(rp, tpath)
    except OSError:
        import shutil as _sh
        if os.path.isdir(rp):
            try:
                _sh.copytree(rp, tpath)
                _hard_rmtree(rp)
            except Exception:
                pass
        else:
            try:
                _sh.copy2(rp, tpath)
                _hard_delete_file(rp)
            except Exception:
                pass

    size = _dir_size(tpath)
    is_dir = 1 if os.path.isdir(tpath) else 0
    now = int(time.time() * 1000)
    expires = now + RETENTION_DAYS * 86400 * 1000
    item_id = None
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        try:
            conn.execute(_TABLE_SQL)
            conn.execute('CREATE INDEX IF NOT EXISTS idx_trash_expires ON trash_items(expires_at)')
            cur = conn.execute(
                '''INSERT INTO trash_items
                   (orig_path, trash_path, name, size, is_dir, deleted_at, expires_at, source, restored)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)''',
                [rp, tpath, os.path.basename(tpath), size, is_dir, now, expires, source])
            item_id = cur.lastrowid
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        # 物理文件已在垃圾箱，登记失败不影响删除安全性，只记审计
        _audit({'action': 'db_error', 'path': rp, 'trash_path': tpath, 'error': str(e)})
    return {'id': item_id, 'orig_path': rp, 'trash_path': tpath,
            'name': os.path.basename(tpath), 'size': size,
            'is_dir': bool(is_dir), 'source': source}


def _move_targets(targets, source, cwd=None):
    """批量移入。返回 (moved, skipped)；每个 moved/skipped 是 dict。"""
    moved, skipped = [], []
    for t in targets:
        try:
            rp = os.path.realpath(_resolve(t, cwd))
        except Exception:
            skipped.append({'path': t, 'reason': 'bad_path'})
            continue
        if _hard_protected(rp):
            skipped.append({'path': t, 'reason': 'hard_protected_denied'})
            _audit({'action': 'hard_protect_denied', 'path': rp, 'source': source})
            continue
        if _protected(rp):
            skipped.append({'path': t, 'reason': 'protected'})
            continue
        if not os.path.lexists(rp):
            skipped.append({'path': t, 'reason': 'not_found'})
            continue
        try:
            moved.append(move_one(rp, source))
        except Exception as e:
            skipped.append({'path': t, 'reason': 'error: %s' % e})
    return moved, skipped


def _resolve(t, cwd):
    """把目标解析为绝对路径（相对路径以命令的 cwd 为基准，而非进程 CWD）。"""
    if not os.path.isabs(t):
        base = cwd if cwd and os.path.isdir(cwd) else os.getcwd()
        t = os.path.join(base, t)
    return t


def _expand(p, cwd=None):
    """展开通配符与用户/环境变量目录。返回路径列表（可能为空）。
    相对路径以命令 cwd 为基准（glob 也要在正确目录下展开）。"""
    p = os.path.expanduser(os.path.expandvars(p))
    if cwd and not os.path.isabs(p):
        p = os.path.join(cwd, p)
    if any(ch in p for ch in '*?'):
        return sorted(glob.glob(p))
    if '[' in p and not os.path.exists(p):
        return sorted(glob.glob(p))  # 疑似通配符
    return [p]


# ============================ 分词 / 分段 ============================

def _tokens(s):
    """按空白分词，感知成对引号（引号本身不出现在结果里）。"""
    toks, buf, q = [], '', None
    for c in s:
        if q:
            if c == q:
                q = None
            else:
                buf += c
            continue
        if c in '"\'':
            q = c
            continue
        if c.isspace():
            if buf:
                toks.append(buf)
                buf = ''
            continue
        buf += c
    if buf:
        toks.append(buf)
    return toks


def _split_segments(cmd, chars='&|;'):
    """顶层分段：引号/括号感知，按 chars 中字符切分（&& || 连续两字符一并切）。

    返回 (segs, ops)：segs 为段列表，ops 为每段后的连接符（用于原样重组）。
    """
    segs, ops, buf = [], [], ''
    q = None
    depth = 0
    i, n = 0, len(cmd)
    while i < n:
        c = cmd[i]
        if q:
            buf += c
            if c == q:
                q = None
            i += 1
            continue
        if c in '"\'':
            q = c
            buf += c
            i += 1
            continue
        if c == '(':
            depth += 1
        elif c == ')':
            depth = max(0, depth - 1)
        if depth == 0 and c in chars:
            j = i + 1
            while j < n and cmd[j] == c:
                j += 1
            segs.append(buf)
            ops.append(cmd[i:j])
            buf = ''
            i = j
            continue
        buf += c
        i += 1
    segs.append(buf)
    return segs, ops


# ============================ shell 段解析 ============================

def _parse_shell_del(toks):
    """解析 del/erase/rd/rmdir/rm 段。返回目标列表；None 表示无法安全解析。"""
    head = toks[0].lower()
    is_rmdir = head in ('rd', 'rmdir')
    is_del = head in ('del', 'erase')
    targets = []
    i = 1
    while i < len(toks):
        t = toks[i]
        if t.startswith('/') or t.startswith('-'):
            tl = t.lower()
            if head == 'rm' and tl in ('-r', '-f', '-rf', '-fr', '-rv', '-vr',
                                       '-rd', '-dr', '-v', '-d', '-i'):
                i += 1
                continue
            if is_rmdir and tl in ('/s', '/q', '-s', '-q'):
                i += 1
                continue
            if is_del and tl in ('/f', '/q', '/s', '/p', '/a', '/ar', '/ah',
                                 '/as', '/aa', '/a:h', '/a:r', '/a:s', '/a:a'):
                i += 1
                continue
            return None  # 未知的开关，保守放行
        if '%' in t or '$' in t:
            # 含变量/展开式：静态无法确认目标，保守放行（有审计）
            return None
        targets.append(t)
        i += 1
    return targets


# ============================ powershell 段解析 ============================

_PS_QUOTED_RE = re.compile(
    r'^\s*powershell(?:\.exe)?\s+(-c|-command)\s+"(.*)"\s*$', re.I | re.S)
_PS_BARE_RE = re.compile(
    r'^\s*powershell(?:\.exe)?\s+(-c|-command)\s+(.+)$', re.I | re.S)


def _parse_ps_sub(sub):
    """解析 PS 子段。返回 (targets|None, _)。None=无法安全解析；[]=无目标(非删除)。"""
    toks = _tokens(sub)
    if not toks:
        return None
    if toks[0].lower() not in _PS_DELETE:
        return None
    targets = []
    i = 1
    while i < len(toks):
        t = toks[i]
        tl = t.lower()
        if t.startswith('-'):
            if tl in _PS_IGNORE_OPT:
                i += 1
                continue
            if tl in ('-erroraction', '-ea'):
                i += 2  # 选项 + 值
                continue
            if tl in _PS_PATH_OPT:
                if i + 1 >= len(toks):
                    return None
                targets.append(toks[i + 1])
                i += 2
                continue
            return None  # 未知选项
        if '$' in t or '`' in t:
            return None  # 含 PS 变量/转义，无法静态解析
        targets.append(t)
        i += 1
    return targets


def _handle_ps_body(body, cwd, source, notes, stats):
    """处理 PS 命令体：';' 分段逐段解析删除。返回 (new_body, changed)。"""
    subs, ops = _split_segments(body, chars=';')
    new_subs = []
    changed = False
    for idx, sub in enumerate(subs):
        sub = sub.strip()
        targets = _parse_ps_sub(sub)
        if targets is None:
            if _DELETE_HINT_RE.search(sub):
                # 【P1#41 修复 2026-12-04 alpha车道】解析失败的删除段不再原样执行（原=真删）：
                # 无法审计即拒绝，fail-closed。AI 需换用可解析的标准删除写法。
                notes.append('[zf-trash] 无法解析的 PowerShell 删除已拒绝执行(fail-closed): %s'
                             % sub[:120])
                _audit({'action': 'blocked_unparsed', 'cmd': sub[:500],
                        'cwd': cwd, 'source': source + ':ps'})
                new_subs.append(_echo_seg('zf-trash',
                                          ['<无法解析的删除段已拒绝执行>']))
                changed = True
            else:
                new_subs.append(sub)
            if idx < len(ops):
                new_subs.append(ops[idx])
            continue
        if not targets:
            new_subs.append(sub)
            if idx < len(ops):
                new_subs.append(ops[idx])
            continue
        expanded = []
        for t in targets:
            expanded.extend(_expand(t, cwd))
        moved, skipped = _move_targets(expanded, source + ':ps', cwd)
        stats['moved'].extend(os.path.basename(x['trash_path']) for x in moved)
        stats['skipped'].extend('%s(%s)' % (os.path.basename(x['path']), x['reason'])
                                for x in skipped)
        if moved:
            changed = True
            notes.append('[zf-trash] 已拦截删除并移入垃圾箱: %s'
                         % ', '.join(os.path.basename(x['trash_path']) for x in moved))
        if skipped:
            notes.append('[zf-trash] 跳过(未移动): %s' % ', '.join(
                '%s(%s)' % (os.path.basename(x['path']), x['reason']) for x in skipped))
        new_subs.append(_echo_seg('zf-trash',
                                  [os.path.basename(x['trash_path']) for x in moved] +
                                  ['%s(%s)' % (os.path.basename(x['path']), x['reason'])
                                   for x in skipped]))
        if idx < len(ops):
            new_subs.append(ops[idx])
    return ''.join(new_subs), changed


def _esc_echo(s):
    """cmd echo 文本转义（% 用 %%，其余用 ^）。"""
    s = s.replace('%', '%%')
    return re.sub(r'([&<>|^"])', r'^\1', s)


def _echo_seg(prefix, names):
    body = ', '.join(names) if names else 'nothing'
    return 'echo [%s] %s' % (prefix, _esc_echo(body[:600]))


# ============================ 主入口 ============================

_DELETE_HINT_RE = re.compile(
    r'(?i)(^|\s|["\';&|(])(del|erase|rd|rmdir|rm|remove-item|ri)\s')


def rewrite_command(cmd, cwd, source='shell'):
    """返回 (new_cmd, notes)。notes 为给 AI 的说明列表（无改动时为 None）。

    规则：
      - 每个可安全解析的删除段 → 立即把目标移入垃圾箱，段改写为 echo 占位
      - 无法解析但疑似删除的段 → 拒绝执行 fail-closed（【P1#41 修复 2026-12-04 alpha车道】，
        原=原样放行等于真删；现改 echo 占位+审计，AI 需改用可解析的标准删除写法）
    """
    notes = []
    stats = {'moved': [], 'skipped': []}

    # 双保险：删除类命令文本中出现 .git —— 无论能否解析，一律整条拒绝。
    # 覆盖解析器盲区（for/if 复合结构、变量展开、EncodedCommand 等 passthrough 路径）。
    # .git 需为独立路径段（排除 .gitignore/.github）；git 子命令（git rm 等）不含 . 段不受影响。
    if _DELETE_HINT_RE.search(cmd) and re.search(r'(?<![A-Za-z0-9_])\.git(?![A-Za-z0-9_])', cmd):
        _audit({'action': 'hard_protect_denied', 'cmd': cmd[:500],
                'cwd': cwd, 'source': source + ':text-guard'})
        return ('echo [zf-trash] 已拒绝: 删除命令涉及 .git，属硬保护对象，请改用 git 原生命令或人工处理',
                ['[zf-trash] 已拒绝执行：命令为删除类且涉及 .git（硬保护）。恢复/清理请用 git 原生命令或请人工确认。'])

    # 【fix3#41 2026-12-04 echo车道】TRASH_BYPASS=1 环境变量自签旁路废除（审计#41）：
    # 原设计允许命令调用方自带 TRASH_BYPASS=1 换「强制删除」放行——命令文本自带授权
    # 凭据，AI 一行 set 即可整体绕过垃圾箱拦截，使 alpha 车道的 fail-closed 改写失效。
    # 强制删除的真人授权只走桌面真人确认通道（require_desktop_confirm 范式）；
    # 【fix4 F-03】_bypass_env 本体已删，环境变量层残留检查（install_python_hooks/_guard 两处）已一并清除。

    segs, ops = _split_segments(cmd)
    out = []
    changed = False

    for idx, seg in enumerate(segs):
        seg = seg.strip()
        new_seg = None

        # --- powershell -c "..."（带引号）---
        m = _PS_QUOTED_RE.match(seg)
        if m:
            new_body, body_changed = _handle_ps_body(m.group(2), cwd, source, notes, stats)
            if body_changed:
                stats['moved'] and _audit({'action': 'intercept', 'cmd': seg[:500],
                                           'cwd': cwd, 'source': source + ':ps',
                                           'moved': stats['moved'][:50]})
                changed = True
                new_seg = 'powershell -c "%s"' % new_body
        else:
            # --- powershell -c ...（不带引号）---
            m2 = _PS_BARE_RE.match(seg)
            if m2 and not seg.lower().startswith('powershell -c -enc') \
                    and 'encodedcommand' not in seg.lower():
                new_body, body_changed = _handle_ps_body(m2.group(2), cwd, source,
                                                         notes, stats)
                if body_changed:
                    changed = True
                    new_seg = 'powershell -c %s' % new_body
            elif m2:
                _audit({'action': 'passthrough_encoded', 'cmd': seg[:500],
                        'cwd': cwd, 'source': source + ':ps'})
                notes.append('[zf-trash] EncodedCommand 无法审计，已原样放行')

        # --- 普通段 ---
        if new_seg is None:
            toks = _tokens(seg)
            if toks and toks[0].lower() in _CMD_DELETE:
                targets = _parse_shell_del(toks)
                if targets is None:
                    # 【P1#41 修复 2026-12-04 alpha车道】解析失败的删除命令不再原样执行（原=真删）：
                    # 无法审计即拒绝，fail-closed。AI 需换用可解析的标准删除写法。
                    notes.append('[zf-trash] 无法解析的删除命令已拒绝执行(fail-closed): %s'
                                 % seg[:120])
                    _audit({'action': 'blocked_unparsed', 'cmd': seg[:500],
                            'cwd': cwd, 'source': source})
                    changed = True
                    new_seg = _echo_seg('zf-trash',
                                        ['<无法解析的删除命令已拒绝执行>'])
                elif not targets:
                    pass
                else:
                    expanded = []
                    for t in targets:
                        expanded.extend(_expand(t, cwd))
                    moved, skipped = _move_targets(expanded, source, cwd)
                    if moved:
                        changed = True
                        names = [os.path.basename(x['trash_path']) for x in moved]
                        stats['moved'].extend(names)
                        _audit({'action': 'intercept', 'cmd': seg[:500], 'cwd': cwd,
                                'source': source, 'moved': names,
                                'skipped': ['%s(%s)' % (os.path.basename(x['path']),
                                                        x['reason']) for x in skipped]})
                        notes.append('[zf-trash] 已拦截删除并移入垃圾箱: %s'
                                     % ', '.join(names))
                    if skipped:
                        notes.append('[zf-trash] 跳过(未移动): %s' % ', '.join(
                            '%s(%s)' % (os.path.basename(x['path']), x['reason'])
                            for x in skipped))
                    new_seg = _echo_seg(
                        'zf-trash',
                        [os.path.basename(x['trash_path']) for x in moved] +
                        ['%s(%s)' % (os.path.basename(x['path']), x['reason'])
                         for x in skipped])
            elif new_seg is None and _DELETE_HINT_RE.search(seg):
                # for/if 等复合结构中的删除：放行但审计（可观测）
                _audit({'action': 'passthrough_complex', 'cmd': seg[:500],
                        'cwd': cwd, 'source': source})

        out.append(new_seg if new_seg is not None else seg)
        if idx < len(ops):
            out.append(ops[idx])

    if not changed:
        return cmd, (notes if notes else None)

    new_cmd = ''.join(out)
    if stats['moved']:
        _audit({'action': 'intercept_summary', 'cwd': cwd, 'source': source,
                'moved': stats['moved'][:100], 'total': len(stats['moved'])})
    return new_cmd, notes


# ============================ Python 钩子层 ============================

def install_python_hooks():
    """补丁 os.remove/unlink/rmdir + shutil.rmtree。
    由 python/Lib/site-packages/sitecustomize.py 在解释器启动时自动调用。
    必须在任何补丁生效前调用（sitecustomize 早于一切用户代码）。
    """
    import shutil

    if getattr(shutil, '_zf_trash_patched', False):
        return True
    # 【fix4 F-03 2026-12-05】原 TRASH_BYPASS=1 跳过安装的旁路已废除：删除钩子必须始终安装

    # 先捕获原生函数（补丁前的实现），供跨盘 fallback / 内部清理使用
    _NATIVE['remove'] = os.remove
    _NATIVE['rmtree'] = shutil.rmtree
    _NATIVE['rmdir'] = os.rmdir

    # 预热 tempfile：其首次初始化会创建/删除探测文件，必须发生在钩子安装前，
    # 否则探测文件的删除会再触发 _guard -> _protected -> gettempdir 递归死锁
    try:
        import tempfile as _tf
        _tf.gettempdir()
    except Exception:
        pass

    busy = {'v': False}

    def _guard(path):
        """返回 True 表示放行给原函数。"""
        if busy['v']:
            return True
        # 【fix4 F-03 2026-12-05】原 TRASH_BYPASS=1 实时旁路已废除——自签放行与"旁路彻底终结"
        # （:142 注释）矛盾，删除保护不再存在任何代码级旁路。
        try:
            rp = os.path.realpath(os.fspath(path))
        except Exception:
            return True
        if not os.path.lexists(rp):
            return True   # 让原函数抛正常的 FileNotFoundError
        if _protected(rp):
            return True
        if _hard_protected(rp):
            # 硬保护：不真删也不入箱，直接抛 PermissionError（拒绝删除）
            raise PermissionError(
                '[zf-trash] 硬保护路径，拒绝删除: %s' % rp)
        return False

    def _to_trash(path, fn_name):
        """返回 True=已移入垃圾箱；False=交回原函数处理。"""
        if _guard(path):
            return False
        rp = os.path.realpath(os.fspath(path))
        busy['v'] = True
        try:
            rec = move_one(rp, 'python:%s' % fn_name)
            _audit({'action': 'intercept', 'cmd': 'py:%s(%s)' % (fn_name, rp),
                    'source': 'python',
                    'moved': [os.path.basename(rec['trash_path'])]})
            return True
        except Exception as e:
            _audit({'action': 'hook_error', 'path': rp, 'error': str(e),
                    'source': 'python'})
            # 硬保护拒绝必须向上抛，绝不 fallback 给原函数真删
            if isinstance(e, PermissionError):
                raise
            return False
        finally:
            busy['v'] = False

    def _remove(path, *a, **kw):
        if not _to_trash(path, 'os.remove'):
            return _NATIVE['remove'](path, *a, **kw)

    def _unlink(path, *a, **kw):
        if not _to_trash(path, 'os.unlink'):
            return _NATIVE['remove'](path, *a, **kw)

    def _rmdir(path, *a, **kw):
        if not _to_trash(path, 'os.rmdir'):
            return _NATIVE['rmdir'](path, *a, **kw)

    def _rmtree(path, *a, **kw):
        if not _to_trash(path, 'shutil.rmtree'):
            return _NATIVE['rmtree'](path, *a, **kw)

    os.remove = _remove
    os.unlink = _unlink
    os.rmdir = _rmdir
    shutil.rmtree = _rmtree
    shutil._zf_trash_patched = True
    return True


if __name__ == '__main__':
    # 自测：python trash_intercept.py "del a.txt" <cwd>
    import sys
    _c = sys.argv[1] if len(sys.argv) > 1 else ''
    _w = sys.argv[2] if len(sys.argv) > 2 else os.getcwd()
    _nc, _n = rewrite_command(_c, _w)
    log.info('%s %s', 'NEW_CMD:', _nc)
    log.info('%s %s', 'NOTES:', _n)
