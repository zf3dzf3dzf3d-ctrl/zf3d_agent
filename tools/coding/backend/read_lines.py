#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""read_lines - 按行读取文件"""
import os


TOOL_META = {
    'capability': ['meta'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'read_lines handler',
}

TOOL_NAME = 'read_lines'


def _blocked(p):
    """【2026-12-03 S-08 私目录守卫】与 read 工具同口径：系统敏感目录与应用私有目录
    不可读。security 层自带白名单：private/记忆 读写放行（专用记忆工具通道）、
    api_keys.json 仅写放行（读回等于把密钥交给模型）——此处 for_write=False，
    密钥库读一律拦。工具包脱离 server 时 security 不可用，退化为不拦（同 read.py）。"""
    try:
        from security import is_blocked_system_path
        return is_blocked_system_path(p)
    except Exception:
        return False


def handle(body, ctx):
    path = body.get('path', '')
    paths = body.get('paths')
    # 【2026-09-09 重复读拦截】前端透传的对话级已读计数（{path: count}）+ force 破格重读
    read_count = body.get('_read_count') or {}
    force = bool(body.get('force'))

    start = max(1, int(body.get('start', 1) or 1))
    end = body.get('end')
    contains = body.get('contains', '')
    line_char_limit = int(body.get('line_char_limit', 0) or 0)
    num_only = body.get('num', False)
    # 【防碎片化】若指定了 end 且范围小于 50 行，自动扩展到至少 50 行
    if end is not None and not num_only and not contains:
        try:
            if int(end) - start + 1 < 50:
                end = start + 49
        except (TypeError, ValueError):
            pass

    def _resolve(pp):
        """【2026-09-13 易用性修复】相对路径自动补根目录：原样失败后依次按
        project_dir（当前项目）、base_dir（软件根目录）重试，返回命中路径或 None。"""
        if not pp:
            return None
        if os.path.isfile(pp):
            return pp
        if os.path.isabs(pp):
            return None
        for base in (ctx.project_dir, ctx.base_dir):
            c = os.path.join(base, pp)
            if os.path.isfile(c):
                return c
        return None

    if paths and isinstance(paths, list):
        results = []
        for p in paths:
            try:
                rp = _resolve(p)
                if not rp:
                    results.append({'path': p, 'error': 'File not found（相对路径已自动按项目根/软件根补全重试仍未命中，请检查文件名与扩展名）'})
                    continue
                # 【2026-12-03 S-08 私目录守卫】系统敏感目录/应用私有目录不可读（含 private/记忆
                # 以外的全部私域与密钥库原文件；口径与 read 工具一致，专用通道不受影响）
                if _blocked(rp):
                    results.append({'path': p, 'error': 'Blocked: system/private directory is not readable (' + p + ')'})
                    continue
                # 重复读拦截：未变更且已读过 → 不回正文
                try:
                    from tools.coding.backend import _readguard
                    _serve, _note = _readguard.should_serve_content(rp, read_count.get(rp, 0), force,
                                                                    chat_id=getattr(ctx, 'chat_id', '') or '')  # 【alpha 2026-12-05】会话隔离：新会话上下文为空不误拦
                    if not _serve:
                        results.append({'path': p, 'cached': True, 'lines': [], 'note': _note})
                        continue
                except Exception:
                    pass
                with open(rp, 'r', encoding='utf-8', errors='replace') as f:
                    all_lines = f.readlines()
                if num_only:
                    results.append({'path': p, 'total_lines': len(all_lines)})
                    continue
                s = max(1, start)
                e = min(len(all_lines), end) if end else len(all_lines)
                out_lines = []
                for idx in range(s - 1, e):
                    line = all_lines[idx].rstrip('\n\r')
                    if line_char_limit and len(line) > line_char_limit:
                        line = line[:line_char_limit] + '...'
                    out_lines.append('%d: %s' % (idx + 1, line))
                # 【改必读】回读到内容 → 销账
                # 【修复 2026-12-04·foxtrot车道】原 mark_read(p) 用原始传入路径（可能是相对路径）：
                # _mustread._key 走 normcase(abspath())，相对路径按 server cwd 解析，
                # 与 write 侧登记的绝对路径 key 失配 → 「改必读」义务永不清、task_complete 误拒。
                # 改用 _resolve 命中的绝对路径 rp 销账（与 read.py 同口径）。
                # 【fix2#91 2026-12-04 delta车道】多文件分支销账同口径：字符数+chat_id
                try:
                    from tools.coding.backend import _mustread as _mr
                    _mr.mark_read(rp, content_chars=sum(len(x) for x in out_lines),
                                  chat_id=getattr(ctx, 'chat_id', '') or '',
                                  min_chars=200)
                except Exception:
                    pass
                results.append({'path': p, 'lines': out_lines, 'total_lines': len(all_lines)})
            except Exception as e:
                results.append({'path': p, 'error': str(e)})
        ctx.send_json({'ok': True, 'multi': True, 'files': results})
        return

    if not path:
        ctx.send_json({'ok': False, 'error': 'No path specified'})
        return
    # 【修复 2026-12-04·foxtrot车道】单文件分支补相对路径解析（与多文件分支 _resolve、
    # read.py 单文件分支 _cands 同口径）：原实现直接 isfile(path)，相对路径一律
    # File not found，与多文件分支行为分裂。解析命中后 path 变绝对路径，
    # 同时让下方 _readguard/_mustread 的 key 与 write 侧登记口径一致。
    if path and not os.path.isfile(path) and not os.path.isabs(path):
        _hit = None
        for _base in (getattr(ctx, 'project_dir', ''), getattr(ctx, 'base_dir', '')):
            if not _base:
                continue
            _c = os.path.join(_base, path)
            if os.path.isfile(_c):
                _hit = _c
                break
        if _hit:
            path = _hit
    if not os.path.isfile(path):
        ctx.send_json({'ok': False, 'error': 'File not found: ' + path})
        return

    # 【2026-12-03 S-08 私目录守卫】单文件分支同口径拦截（多文件分支已在 _resolve 后拦过）
    if _blocked(path):
        ctx.send_json({'ok': False, 'error': 'Blocked: system/private directory is not readable (' + path + ')'})
        return

    # 重复读拦截：未变更且已读过 → 不回正文
    try:
        from tools.coding.backend import _readguard
        _serve, _note = _readguard.should_serve_content(path, read_count.get(path, 0), force,
                                                        chat_id=getattr(ctx, 'chat_id', '') or '')  # 【alpha 2026-12-05】会话隔离：新会话上下文为空不误拦
        if not _serve:
            ctx.send_json({'ok': True, 'path': path, 'cached': True, 'lines': [],
                           'note': _note})
            return
    except Exception:
        pass

    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            all_lines = f.readlines()
    except Exception as e:
        ctx.send_json({'ok': False, 'error': str(e)})
        return

    if num_only:
        ctx.send_json({'ok': True, 'path': path, 'total_lines': len(all_lines)})
        return

    s = max(1, start)
    e = min(len(all_lines), end) if end else len(all_lines)
    out_lines = []

    if contains:
        for idx in range(len(all_lines)):
            line = all_lines[idx].rstrip('\n\r')
            if contains in line:
                if line_char_limit and len(line) > line_char_limit:
                    line = line[:line_char_limit] + '...'
                out_lines.append('%d: %s' % (idx + 1, line))
    else:
        for idx in range(s - 1, e):
            line = all_lines[idx].rstrip('\n\r')
            if line_char_limit and len(line) > line_char_limit:
                line = line[:line_char_limit] + '...'
            out_lines.append('%d: %s' % (idx + 1, line))

    # 【alpha 2026-12-05·编辑精度攻坚】contains 无命中时给行动指引（语义反馈，防瞎猜）：
    # 「文件里没有这行」与「读了没看到」是两种不同失败——前者意味着内容已被
    # 更新或关键词不符，模型需要知道该去重读现状而不是继续盲改。
    if contains and not out_lines:
        ctx.send_json({'ok': True, 'path': path, 'lines': [],
                       'contains_hits': 0, 'total_lines': len(all_lines),
                       'note': 'contains 无命中：文件当前没有包含 %r 的行。可能是目标内容已被先前编辑更新（请不带 contains 重读现状），或关键词拼写/缩进/全半角不符（可改用行内更独特的子串重试）。' % str(contains)[:80]})
        return

    # 【改必读】回读到内容 → 销账
    # 【fix2#91 2026-12-04 delta车道】行范围/contains 读销账三重校验：
    # 行内容字符数 <200 视为未充分阅读不销账（防读1行糊弄，审计#91/#96 残余）
    try:
        from tools.coding.backend import _mustread as _mr
        _mr.mark_read(path, content_chars=sum(len(x) for x in out_lines),
                      chat_id=getattr(ctx, 'chat_id', '') or '',
                      min_chars=200)
    except Exception:
        pass
    ctx.send_json({'ok': True, 'path': path, 'lines': out_lines,
                    'total_lines': len(all_lines),
                    'start': s, 'end': e})
