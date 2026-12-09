#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doc_transform - PDF 合并/拆分工具（2026-12-06 文档三期 alpha 席）
merge: 多个 PDF 按顺序合并为一个；split: 按页范围拆出子 PDF（单段出单文件/多段字典出多文件）。

用法示例:
  {"action": "merge", "paths": ["a.pdf", "b.pdf"], "out": "合并版.pdf"}
  {"action": "split", "path": "书.pdf", "ranges": "1-3,7", "out": "精选.pdf"}
  {"action": "split", "path": "书.pdf", "ranges": {"第一部分": "1-50", "第二部分": "51-"}}
返回: {"ok": true, "data": {"out"/"files": ..., "pages": ...}}
"""
import os
import re
from urllib.parse import unquote

try:
    from util_log import get_logger
    log = get_logger('doc_transform')
except ImportError:  # 独立自测运行时降级标准 logging
    import logging
    log = logging.getLogger('doc_transform')

try:
    from tools.coding.backend import _pathguard
except ImportError:  # 独立运行时把项目根补进 sys.path
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))))
    from tools.coding.backend import _pathguard

from tools.coding.backend.doc_read import _parse_pages


TOOL_META = {
    'capability': ['fs', 'network'],
    'risk': 'medium',
    'rw': 'x',
    'idempotent': True,
    'scope': 'doc_transform handler',
}

TOOL_NAME = 'doc_transform'


def _resolve_in(path):
    p = (path or '').strip()
    if not p:
        raise ValueError('缺少 path')
    if p.lower().startswith('file:///'):
        p = unquote(p[len('file:///'):])
    rp = os.path.realpath(os.path.expanduser(p))
    ok, _r = _pathguard.check(rp)
    if not ok:
        raise ValueError('路径被安全守卫拒绝: %s' % p)
    if not os.path.isfile(rp):
        raise ValueError('文件不存在: %s' % rp)
    return rp


def _resolve_out(path):
    p = (path or '').strip()
    if not p:
        raise ValueError('缺少输出路径（out / out_dir）')
    if p.lower().startswith('file:///'):
        p = unquote(p[len('file:///'):])
    if not os.path.isabs(p):
        p = os.path.join(os.getcwd(), p)
    rp = os.path.realpath(os.path.expanduser(p))
    ok, _r = _pathguard.check(rp)
    if not ok:
        raise ValueError('路径被安全守卫拒绝: %s' % p)
    os.makedirs(os.path.dirname(rp) or '.', exist_ok=True)
    return rp


def _safe_name(name):
    return re.sub(r'[\\/:*?"<>|]', '_', str(name)) or 'part'


def _runs(idxs):
    """0基页索引列表 → 连续段 [[起,止],...]（insert_pdf 需要 from/to 连续区间）"""
    runs = []
    for i in idxs:
        if runs and i == runs[-1][1] + 1:
            runs[-1][1] = i
        else:
            runs.append([i, i])
    return runs


def handle(body, ctx):
    try:
        action = (body or {}).get('action') or ''
        import pymupdf

        if action == 'merge':
            paths = (body or {}).get('paths') or []
            if not isinstance(paths, list) or len(paths) < 2:
                return ctx.send_json({'ok': False, 'data': {
                    'error': 'merge 需要至少两个 PDF 路径（paths 数组，按顺序合并）'}})
            resolved = [_resolve_in(p) for p in paths]
            for rp in resolved:
                if not rp.lower().endswith('.pdf'):
                    return ctx.send_json({'ok': False, 'data': {
                        'error': '仅支持 .pdf：%s' % rp}})
            out = _resolve_out((body or {}).get('out') or 'merged.pdf')
            if os.path.abspath(out) in [os.path.abspath(x) for x in resolved]:
                return ctx.send_json({'ok': False, 'data': {
                    'error': '输出文件不能是输入之一（防自覆盖）'}})
            doc = pymupdf.open()
            try:
                for rp in resolved:
                    src = pymupdf.open(rp)
                    doc.insert_pdf(src)
                    src.close()
                doc.save(out)
                return ctx.send_json({'ok': True, 'data': {
                    'out': out, 'pages': doc.page_count,
                    'merged': [os.path.basename(x) for x in resolved]}})
            finally:
                doc.close()

        elif action == 'split':
            rp = _resolve_in((body or {}).get('path') or '')
            if not rp.lower().endswith('.pdf'):
                return ctx.send_json({'ok': False, 'data': {'error': '仅支持 .pdf：%s' % rp}})
            ranges = (body or {}).get('ranges')
            if not ranges:
                return ctx.send_json({'ok': False, 'data': {
                    'error': '缺少 ranges（单段字符串 "1-3,7" 配合 out；或多段对象 {"名称": "1-50"}）'}})
            src = pymupdf.open(rp)
            try:
                total = src.page_count
                outs = []

                def _emit(idx_list, out_path):
                    new = pymupdf.open()
                    try:
                        for a, b in _runs(idx_list):
                            new.insert_pdf(src, from_page=a, to_page=b)
                        new.save(out_path)
                        outs.append({'out': out_path, 'pages': new.page_count})
                    finally:
                        new.close()

                if isinstance(ranges, str):
                    idxs = _parse_pages(ranges, total)
                    if not idxs:
                        return ctx.send_json({'ok': False, 'data': {
                            'error': '页范围无效（共%d页）' % total}})
                    base = (body or {}).get('out') or ''
                    if base:
                        out = _resolve_out(base)
                        if os.path.abspath(out) == os.path.abspath(rp):
                            return ctx.send_json({'ok': False, 'data': {
                                'error': '输出不能覆盖源文件'}})
                        _emit(idxs, out)
                    else:
                        root = os.path.splitext(rp)[0]
                        for k, (a, b) in enumerate(_runs(idxs), 1):
                            _emit(list(range(a, b + 1)),
                                  _resolve_out('%s_p%d-%d.pdf' % (root, a + 1, b + 1)))
                    return ctx.send_json({'ok': True, 'data': {
                        'files': outs, 'source_pages': total}})

                elif isinstance(ranges, dict):
                    out_dir = (body or {}).get('out_dir') or ''
                    root = os.path.splitext(rp)[0]
                    for name, spec in ranges.items():
                        idxs = _parse_pages(spec, total)
                        if not idxs:
                            outs.append({'name': str(name), 'error': '页范围无效'})
                            continue
                        if out_dir:
                            out = _resolve_out(os.path.join(out_dir, '%s.pdf' % _safe_name(name)))
                        else:
                            out = _resolve_out('%s_%s.pdf' % (root, _safe_name(name)))
                        if os.path.abspath(out) == os.path.abspath(rp):
                            outs.append({'name': str(name), 'error': '输出不能覆盖源文件'})
                            continue
                        _emit(idxs, out)
                        outs[-1]['name'] = str(name)
                    return ctx.send_json({'ok': True, 'data': {
                        'files': outs, 'source_pages': total}})
                else:
                    return ctx.send_json({'ok': False, 'data': {
                        'error': 'ranges 仅支持字符串或对象'}})
            finally:
                src.close()
        else:
            return ctx.send_json({'ok': False, 'data': {
                'error': 'action 仅支持 merge / split'}})
    except ImportError as e:
        return ctx.send_json({'ok': False, 'data': {
            'error': '解析库缺失(%s)。修复：python\\python.exe -m pip install pymupdf（阿里云镜像）' % e}})
    except Exception as e:
        log.exception('doc_transform failed')
        return ctx.send_json({'ok': False, 'data': {'error': 'PDF 转换失败: %s' % e}})
