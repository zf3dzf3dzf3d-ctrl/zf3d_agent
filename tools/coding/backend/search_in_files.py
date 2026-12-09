#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""search_in_files - 在文件内容中搜索关键词"""
import os
import re
from tools.coding.backend import _private_guard as _pg


TOOL_META = {
    'capability': ['meta'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'search_in_files handler',
}

TOOL_NAME = 'search_in_files'

# 【2026-12-05】加 'matrix'：matrix/runs/ 有 3.2万+ 对话档案文件，搜关键词会命中
# AI 自己的历史对话记录（复审实证命中 paper.json），污染结果且拖慢全根搜索。
_SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '.venv', 'venv', 'swarm_pipeline', 'matrix'}
_TEXT_EXTS = {'.py', '.js', '.ts', '.tsx', '.jsx', '.java', '.c', '.cpp', '.h', '.hpp',
              '.go', '.rs', '.rb', '.php', '.css', '.scss', '.html', '.htm', '.xml',
              '.json', '.yaml', '.yml', '.toml', '.ini', '.cfg', '.md', '.txt', '.sh',
              '.bat', '.ps1', '.sql', '.vue', '.svelte'}


def _search_file(filepath, keyword, is_regex, case_insensitive, context_lines, max_results):
    matches = []
    # 【fix2#101 2026-12-04 delta车道】单文件大小上限 2MB：readlines 无上限会把
    # 大文件（日志/数据/二进制误判）整体载入内存，多文件遍历时放大为内存尖峰（审计#101）。
    try:
        if os.path.getsize(filepath) > 2 * 1024 * 1024:
            return matches
    except OSError:
        return matches
    try:
        with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
            lines = f.readlines()
    except Exception:
        return matches

    flags = re.IGNORECASE if case_insensitive else 0
    pattern = None
    if is_regex:
        try:
            # 【fix3#101 2026-12-04 echo车道】ReDoS 防护（审计#101）：用户可控正则
            # 直进 re.compile/search，灾难性回溯模式可钉死请求线程。两道预检：
            # ① 长度上限；② 嵌套量词高危形态直拒。
            if len(keyword) > 500:
                raise re.error('正则过长（>500字符，ReDoS 防护 fix3#101）')
            if re.search(r'\([^()]*[+*][^()]*\)\s*[+*{]', keyword):
                raise re.error('嵌套量词高危形态疑似 ReDoS，已拒绝（fix3#101）；'
                               '请简化正则或改用普通关键词搜索')
            pattern = re.compile(keyword, flags)
        except re.error:
            # 正则编译失败：降级为字面量搜索（pattern 置 None），而不是报错/空结果
            pattern = None
    search_kw = keyword.lower() if case_insensitive else keyword
    for i, line in enumerate(lines):
        if len(matches) >= max_results:
            break
        check = line.lower() if case_insensitive else line
        hit = pattern.search(line) if pattern else (search_kw in check)
        if hit:
            ctx_start = max(0, i - context_lines)
            ctx_end = min(len(lines), i + context_lines + 1)
            matches.append({
                'line': i + 1,
                'content': line.rstrip('\n\r'),
                'context': [l.rstrip('\n\r') for l in lines[ctx_start:ctx_end]]
            })
    return matches


def handle(body, ctx):
    try:
        keyword = body.get('keyword', '')
        if not keyword:
            ctx.send_error('keyword is required')
            return

        paths = body.get('paths')
        if not paths:
            # 空 path 降级为项目根目录，避免空参数 400 打断 Agent 循环
            p = body.get('path', '') or ctx.project_dir
            paths = [p] if p else []
        if not paths:
            ctx.send_error('No path specified')
            return

        is_regex = body.get('regex', False)
        case_insensitive = body.get('case_insensitive', False)
        max_results = int(body.get('max_results', 30))
        context_lines = int(body.get('context_lines', 1))
        file_type = body.get('file_type', None)

        all_results = []
        files_searched = 0
        total_matches = 0
        _oob = []  # 【修复 #101】越界跳过的显式路径（回传给调用方留痕）

        for search_path in paths:
            if _pg.is_private(search_path):
                continue                      # 应用私有目录不检索
            # 【2026-11-19 基址归一化】相对路径一律相对项目根解析（server 进程 cwd=server/，防误落 server/）
            if search_path and not os.path.isabs(search_path):
                _base = ctx.project_dir or ctx.base_dir
                if _base:
                    search_path = os.path.join(_base, search_path)
            # 【修复 2026-12-04·foxtrot车道 #101】显式路径越界守卫：显式传入的项目外路径
            # 不得借搜索工具探测任意用户文件。白名单=项目根/系统临时目录；越界项跳过并留痕。
            _root = os.path.abspath(getattr(ctx, 'project_dir', '') or '')
            _tmpd = os.path.abspath(os.environ.get('TEMP') or '')
            if _root:
                _sp = os.path.abspath(search_path or _root)
                _in_root = _sp == _root or _sp.startswith(_root + os.sep)
                _in_tmp = bool(_tmpd) and _sp.startswith(_tmpd + os.sep)
                if not (_in_root or _in_tmp):
                    _oob.append(search_path)
                    continue
            if os.path.isfile(search_path):
                if file_type and not search_path.endswith(file_type):
                    continue
                files_searched += 1
                matches = _search_file(search_path, keyword, is_regex, case_insensitive, context_lines, max_results - total_matches)
                if matches:
                    all_results.append({'file': search_path, 'matches': matches})
                    total_matches += len(matches)
                    if total_matches >= max_results:
                        break
            elif os.path.isdir(search_path):
                for dirpath, dirnames, filenames in os.walk(search_path):
                    dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS and not d.startswith('.')
                               and not _pg.is_private(os.path.join(dirpath, d))]
                    for fn in sorted(filenames):
                        if total_matches >= max_results:
                            break
                        if file_type and not fn.endswith(file_type):
                            continue
                        if not file_type:
                            ext = os.path.splitext(fn)[1].lower()
                            if ext not in _TEXT_EXTS:
                                continue
                        fp = os.path.join(dirpath, fn)
                        files_searched += 1
                        matches = _search_file(fp, keyword, is_regex, case_insensitive, context_lines, max_results - total_matches)
                        if matches:
                            all_results.append({'file': fp, 'matches': matches})
                            total_matches += len(matches)

        ctx.send_json({'ok': True, 'results': all_results, 'total_matches': total_matches,
                       'files_searched': files_searched,
                       'skipped_out_of_bounds': _oob})
    except Exception as e:
        ctx.send_error(str(e))
