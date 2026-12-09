#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""code_search - 代码检索攻坚主工具（bravo 车道 · 2026-12-06）

对标全球最先进实践（Aider repo map / Claude Code agentic search / Sourcegraph Cody 混合检索）：
- mode=content    词法+符号混合检索：线程池并行扫描 + 相关度排序（定义>引用>注释）+ 按文件分组
- mode=definition 找定义：Python ast 精确定位（def/class/赋值），其他语言正则降级
- mode=reference  找引用：排除定义行本身，只列调用/使用处
- mode=symbol     符号表聚合：符号级归并（跨文件同名合并），带 kind/signature/doc
- mode=map        Aider 精髓 repo map：ast 抽定义+跨文件引用计数 -> 依赖图 -> 入度加权迭代排序 -> token 预算裁剪

零第三方依赖，纯标准库；mtime+size 指纹缓存（tmp/code_search_cache.json）。
契约（tests/test_code_search.py，alpha 车道）：
  handle(body, ctx) -> dict；content/definition/reference 返回 files:[{path,matches:[{line,line_no,path}]}]
  symbol 返回 symbols:[{name,kind,...}]；文件改动后立即可检索（缓存失效）
"""
import ast
import hashlib
import io
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

TOOL_NAME = 'code_search'

# ---------- 常量 ----------
_SKIP_DIRS = {'.git', 'node_modules', '__pycache__', '.venv', 'venv', 'dist',
              'build', '.idea', '.vscode', 'vendor', '.next', 'coverage'}
_CODE_EXT = {'.py', '.js', '.ts', '.jsx', '.tsx', '.java', '.go', '.rs', '.c',
             '.cpp', '.h', '.cs', '.rb', '.php', '.swift', '.kt', '.m', '.mm',
             '.vue', '.sql', '.sh', '.bat', '.ps1', '.md', '.json', '.yaml', '.yml'}
_MAX_FILE_BYTES = 2 * 1024 * 1024   # 单文件 2MB 上限
_DEF_KEYWORDS_RE = re.compile(
    r'^\s*(?:export\s+)?(?:async\s+)?(?:def|class|function|func|fn)\s+([A-Za-z_]\w*)')
# 缓存架构（回应 alpha 预审）：仅进程内 _mem_cache（fingerprint 校验），
# worker 线程只读盘不写盘，主线程收口也不落盘——零磁盘写点，无并发互踩面。


# ---------- 工具函数 ----------
def _is_code_file(name):
    return os.path.splitext(name)[1].lower() in _CODE_EXT


def _walk_files(root):
    """列目录下全部代码文件（跳过依赖目录/node_modules 等）。"""
    out = []
    if os.path.isfile(root):
        if _is_code_file(root):
            out.append(root)
        return out
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
        for fn in filenames:
            if _is_code_file(fn):
                out.append(os.path.join(dirpath, fn))
    return out


def _read_lines(path):
    try:
        if os.path.getsize(path) > _MAX_FILE_BYTES:
            return None
        with io.open(path, 'r', encoding='utf-8', errors='replace') as f:
            return f.read().splitlines()
    except OSError:
        return None


def _fingerprint(path):
    try:
        st = os.stat(path)
        return '%d:%d' % (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _safe_rel(path):
    """跨盘符安全的 relpath（Windows C:/E: 混合场景 os.path.relpath 会抛
    ValueError: path is on mount 'C:', start on mount 'E:'；此时原样返回）。"""
    try:
        return os.path.relpath(path)
    except ValueError:
        return path


# ---------- 缓存（进程内 + 磁盘指纹校验） ----------
_mem_cache = {}   # path -> (fingerprint, lines)
_sym_cache = {}   # path -> (fingerprint, symbols)  AST 符号表缓存（热查询跳过 ast.parse）
_map_cache = {}   # (agg_fingerprint, budget) -> (map_text, stats)


def _get_symbols(path, lines):
    """带指纹校验的符号表缓存：文件没变直接复用 AST 结果，变了重 parse。
    线程安全说明：GIL 下 dict 单键读写原子；竞态最坏重复 parse 一次，无数据损坏。"""
    fp = _fingerprint(path)
    ent = _sym_cache.get(path)
    if ent and ent[0] == fp:
        return ent[1]
    ext = os.path.splitext(path)[1].lower()
    syms = _py_symbols(path, lines) if ext == '.py' else _regex_defs(lines)
    _sym_cache[path] = (fp, syms)
    return syms


def _get_lines(path):
    """带 mtime+size 指纹校验的行缓存：文件没变直接复用，变了重读。"""
    fp = _fingerprint(path)
    ent = _mem_cache.get(path)
    if ent and ent[0] == fp:
        return ent[1]
    lines = _read_lines(path)
    if lines is not None:
        _mem_cache[path] = (fp, lines)
    return lines


# ---------- Python 符号抽取（ast） ----------
def _py_symbols(path, lines):
    """ast 抽取 (name, kind, line_no, signature)。行号 1-based；失败返回[]。"""
    try:
        src = '\n'.join(lines)
        tree = ast.parse(src)
    except SyntaxError:
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            kind = 'def'
        elif isinstance(node, ast.ClassDef):
            kind = 'class'
        else:
            continue
        try:
            sig = ast.unparse(node.args) if hasattr(node, 'args') else ''
        except Exception:
            sig = ''
        out.append({'name': node.name, 'kind': kind, 'line_no': node.lineno, 'signature': sig})
    return out


def _regex_defs(lines):
    """非 Python 文件的定义行正则抽取（降级路径）。"""
    out = []
    for i, ln in enumerate(lines, 1):
        m = _DEF_KEYWORDS_RE.match(ln)
        if m:
            out.append({'name': m.group(1), 'kind': 'def', 'line_no': i, 'signature': ln.strip()[:120]})
    return out


# ---------- 相关度打分 ----------
_PAT_DEF = re.compile(r'^\s*(?:export\s+)?(?:async\s+)?(?:def|class|function|func|fn)\s+(\w+)\s*[\(:]')
_PAT_ASSIGN = re.compile(r'^\s*(?:const|let|var)?\s*(\w+)\s*=\s*(?:async\s*)?(?:function\b|\()')


def _score_line(line, query):
    """单行相关度：定义命中 30 > 赋值式定义 20 > 普通引用 10；多词查询加分。"""
    s = 10 if query in line else 0
    if not s:
        return 0
    m = _PAT_DEF.match(line)
    if m and query in m.group(0):
        return 30 + s
    m2 = _PAT_ASSIGN.match(line)
    if m2 and query == m2.group(1):
        return 20 + s
    words = [w for w in re.split(r'[\s_]+', query) if len(w) >= 3]
    s += 2 * len(words)
    return s


def _is_def_line(line, query):
    m = _PAT_DEF.match(line)
    return bool(m and m.group(1) == query)


def _is_assign_def(line, query):
    m = _PAT_ASSIGN.match(line)
    return bool(m and m.group(1) == query)


_PAT_FROM_IMPORT = re.compile(r'^\s*from\s+[\w.]+\s+import\s+(.+)$')
_PAT_PLAIN_IMPORT = re.compile(r'^\s*import\s+(.+)$')


def _import_names(line):
    """从 import 行提取引入的名字列表（含 as 别名取原名+别名）。"""
    m = _PAT_FROM_IMPORT.match(line) or _PAT_PLAIN_IMPORT.match(line)
    if not m:
        return []
    names = []
    for part in m.group(1).split(','):
        part = part.strip()
        if not part:
            continue
        for piece in part.split(' as '):
            piece = piece.strip().strip('()')
            if re.match(r'^[A-Za-z_]\w*$', piece):
                names.append(piece)
    return names


def _is_import_def(line, query):
    """import 引入的名字视作该文件的定义位（语义等价：进入本文件命名空间）。"""
    return query in _import_names(line)


# ---------- 单文件扫描（线程池工作单元） ----------
def _scan_one(path, query, mode):
    """返回 (path, matches, symbols)；matches=[{line,line_no,path,score}]。"""
    lines = _get_lines(path)
    if lines is None:
        return (path, [], [])
    ext = os.path.splitext(path)[1].lower()
    symbols = []
    if ext == '.py' and mode in ('definition', 'reference', 'symbol', 'content'):
        symbols = _get_symbols(path, lines)
    elif mode == 'definition' and ext != '.py':
        symbols = _get_symbols(path, lines)
    def_lines = {}
    for s in symbols:
        if s['name'] == query:
            def_lines[s['line_no']] = s
    matches = []
    for i, ln in enumerate(lines, 1):
        if query not in ln:
            continue
        score = _score_line(ln, query)
        if score <= 0:
            continue
        if mode == 'definition':
            if (i in def_lines or _is_def_line(ln, query)
                    or _is_assign_def(ln, query) or _is_import_def(ln, query)):
                matches.append({'line': ln.strip()[:300], 'line_no': i, 'path': path, 'score': score + 100})
        elif mode == 'reference':
            if (i in def_lines or _is_def_line(ln, query)
                    or _is_assign_def(ln, query) or _is_import_def(ln, query)):
                continue
            matches.append({'line': ln.strip()[:300], 'line_no': i, 'path': path, 'score': score})
        else:  # content / symbol 共用行命中
            matches.append({'line': ln.strip()[:300], 'line_no': i, 'path': path, 'score': score})
    return (path, matches, symbols)


# ---------- repo map（Aider 精髓：引用图 + 入度加权迭代排序） ----------
def _repo_map(paths, budget_lines=60):
    """全仓符号依赖图排序。返回 (map_text, stats)。纯标准库入度加权迭代排序。
    结果按「全仓 py 文件指纹聚合键」缓存——任一文件 mtime/size 变化即失效重建。"""
    file_syms = {}     # path -> {name: (kind, line_no)}
    py_files = []
    all_files = []
    for root in paths:
        all_files.extend(_walk_files(root))
    fps = []           # 聚合指纹：path:fingerprint 列表
    py_paths = []
    for p in all_files:
        if os.path.splitext(p)[1].lower() != '.py':
            continue
        fp = _fingerprint(p)
        if fp is None:
            continue
        fps.append('%s:%s' % (p, fp))
        py_paths.append(p)
    # 第一段：轻量指纹键（纯 stat，不读内容）先查缓存——命中即秒回
    ck = (hashlib.md5('\n'.join(sorted(fps)).encode('utf-8')).hexdigest(), budget_lines)
    ent = _map_cache.get(ck)
    if ent:
        return ent
    # 第二段（未命中才做重活）：读内容+ast 抽符号（走 _get_symbols 指纹缓存）
    for p in py_paths:
        lines = _get_lines(p)
        if not lines:
            continue
        syms = _get_symbols(p, lines)
        if syms:
            file_syms[p] = {s['name']: (s['kind'], s['line_no']) for s in syms}
            py_files.append(p)
    # 跨文件引用边：引用文件 import/调用目标符号 -> 目标文件
    ref_count = {}   # name -> 被引用次数
    edges = {}       # src_file -> set(dst_file)
    sym_owner = {}   # name -> 定义它的文件集合
    for p, sm in file_syms.items():
        for n in sm:
            sym_owner.setdefault(n, set()).add(p)
    for p in py_files:
        lines = _get_lines(p) or []
        src = '\n'.join(lines)
        for n in file_syms.get(p, {}):
            pass
        owners_union = sym_owner
        for n in re.findall(r'\b([A-Za-z_]\w{2,})\b', src):
            owners = owners_union.get(n)
            if not owners:
                continue
            for o in owners:
                if o != p:
                    ref_count[n] = ref_count.get(n, 0) + 1
                    edges.setdefault(p, set()).add(o)
    # 文件入度加权迭代排序（PageRank 简化版，3 轮）
    rank = {p: 1.0 for p in py_files}
    for _ in range(3):
        new_rank = {}
        for p in py_files:
            d = sum(rank.get(q, 0.0) for q in edges.get(p, ()))
            new_rank[p] = 0.15 + 0.85 * (rank[p] * 0.3 + d)
        rank = new_rank
    top_files = sorted(py_files, key=lambda p: -rank[p])
    # 按预算裁剪输出
    out_lines = []
    used = 0
    for p in top_files:
        rel = _safe_rel(p)
        syms = sorted(file_syms.get(p, {}).items(), key=lambda kv: kv[1][1])
        blk = [rel]
        for n, (k, ln) in syms[:30]:
            blk.append('  %s %s (L%d)%s' % (k, n, ln, '  x%d' % ref_count[n] if ref_count.get(n) else ''))
        if used + len(blk) > budget_lines:
            remain = budget_lines - used
            if remain <= 2:
                break
            blk = blk[:remain]
        out_lines.extend(blk)
        used += len(blk)
        if used >= budget_lines:
            break
    stats = {'files_scanned': len(all_files), 'py_files': len(py_files),
             'symbols': sum(len(v) for v in file_syms.values()),
             'cross_refs': sum(ref_count.values())}
    _map_cache[ck] = ('\n'.join(out_lines), stats)
    return _map_cache[ck]


# ---------- symbol 模式：符号级聚合 ----------
def _symbol_aggregate(matches_by_file, symbols_by_file, query):
    """把行命中聚合成符号条目（跨文件同名合并），返回 symbols 列表。"""
    by_name = {}
    for path, syms in symbols_by_file.items():
        for s in syms:
            if s['name'] != query:
                continue
            e = by_name.setdefault(query, {'name': query, 'kind': s['kind'] or 'symbol',
                                           'files': [], 'defs': []})
            rel = _safe_rel(path)
            e['files'].append(rel)
            e['defs'].append({'path': rel, 'line_no': s['line_no'], 'signature': s.get('signature', '')})
    for path, ms in matches_by_file.items():
        for m in ms:
            if m.get('score', 0) >= 30 and query not in by_name:
                by_name[query] = {'name': query, 'kind': 'symbol', 'files': [], 'defs': []}
    out = list(by_name.values())
    for e in out:
        e['def_count'] = len(e['defs'])
        e['files'] = sorted(set(e['files']))
    out.sort(key=lambda e: (-e['def_count'], e['name']))
    return out


# ---------- 入口 ----------
def handle(body, ctx):
    try:
        query = str(body.get('query') or '').strip()
        mode = str(body.get('mode') or 'content').lower()
        if not query and mode != 'map':
            return {'ok': False, 'error': 'query 不能为空'}
        if mode not in ('content', 'definition', 'reference', 'symbol', 'map'):
            mode = 'content'
        paths = body.get('paths') or [os.getcwd()]
        if isinstance(paths, str):
            paths = [paths]
        max_results = min(int(body.get('max_results') or 50), 500)
        max_files = min(int(body.get('max_files') or 20), 200)
        ctx_lines = min(int(body.get('context_lines') or 0), 3)
        budget_lines = min(int(body.get('budget_lines') or 60), 400)
        glob_pat = body.get('file_type') or body.get('glob') or ''
        t0 = time.perf_counter()

        # ---- map 模式：Aider 精髓 repo map ----
        if mode == 'map':
            map_text, stats = _repo_map(paths, budget_lines=budget_lines)
            return {'ok': True, 'mode': 'map', 'map': map_text, 'stats': stats,
                    'elapsed_ms': round((time.perf_counter() - t0) * 1000, 1)}

        # ---- 行检索模式：收集文件 -> 并行扫描 ----
        all_files = []
        seen = set()
        for root in paths:
            for p in _walk_files(root):
                ap = os.path.abspath(p)
                if ap not in seen:
                    seen.add(ap)
                    all_files.append(ap)
        if glob_pat:
            gl = re.compile(glob_pat.replace('.', r'\.').replace('*', r'.*'))
            all_files = [p for p in all_files if gl.search(os.path.basename(p))]

        workers = min(8, (os.cpu_count() or 2) * 2)
        results = []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for r in ex.map(lambda p: _scan_one(p, query, mode), all_files):
                results.append(r)

        files_out = []
        total_hits = 0
        symbols_by_file = {}
        for path, matches, syms in results:
            if syms:
                symbols_by_file[path] = syms
            if matches:
                matches.sort(key=lambda m: -m['score'])
                if ctx_lines:
                    lines = _get_lines(path) or []
                    enriched = []
                    for m in matches[:max_results]:
                        i = m['line_no']
                        lo, hi = max(1, i - ctx_lines), min(len(lines), i + ctx_lines)
                        m2 = dict(m)
                        m2['context'] = '\n'.join(lines[lo - 1:hi])
                        enriched.append(m2)
                    matches = enriched
                total_hits += len(matches)
                rel = _safe_rel(path)
                files_out.append({'path': rel, 'matches': matches[:max_results],
                                  'hit_count': len(matches)})
        # 文件级排序：命中分总和降序，其次命中数
        files_out.sort(key=lambda f: (-sum(m.get('score', 0) for m in f['matches']), -f['hit_count'],
                                      f['path']))
        files_out = files_out[:max_files]

        resp = {'ok': True, 'mode': mode, 'query': query,
                'files_scanned': len(all_files), 'total_hits': total_hits,
                'files': files_out,
                'elapsed_ms': round((time.perf_counter() - t0) * 1000, 1)}
        if mode == 'symbol':
            resp['symbols'] = _symbol_aggregate({os.path.abspath(f['path']): f['matches']
                                                 for f in files_out}, symbols_by_file, query)
        # 检索策略提示（对标 Claude Code：告诉模型它看不见什么、下一步搜什么）
        if mode == 'content' and total_hits == 0:
            resp['hint'] = ('零命中。建议：1) 用 mode=map 看全仓结构找相近模块名；'
                            '2) 缩短 query 或拆词；3) 检查 file_type 过滤是否过窄。')
        elif mode == 'content':
            resp['hint'] = ('下一步：mode=definition 看定义、mode=reference 找调用方、'
                            'mode=symbol 聚合符号、mode=map 出全仓结构地图。')
        return resp
    except Exception as e:   # fail-soft：检索器自身异常不炸调用方
        return {'ok': False, 'error': '%s: %s' % (type(e).__name__, e)}
