#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""【PDF 页级缩略图引擎】/api/fs/pdf_page 接口实现（2026-12-06 文档三期 alpha 席）
pymupdf 页级渲染 PNG：page=页码（1 起） zoom=缩放（0.5~4，默认 2 ≈144dpi）。
返回 PNG 二进制（前端 <img src> 直接用）；路径安全守卫 fail-closed（与 pptx 预览同款防线）。
要求调用方 handler 提供：send_response/send_header/end_headers/wfile/_send_error（同 office_viewer）。
"""
import os
from urllib.parse import parse_qs, unquote

try:
    from tools.coding.backend import _pathguard
except ImportError:
    import sys as _s
    _s.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from tools.coding.backend import _pathguard

try:
    from util_log import get_logger
    log = get_logger('pdf_page')
except ImportError:
    import logging
    log = logging.getLogger('pdf_page')


def handle_fs_pdf_page(handler, parsed):
    """【PDF 页级缩略图】/api/fs/pdf_page?path=...&page=1&zoom=2 → PNG 二进制"""
    qs = parse_qs(parsed.query)
    raw_path = (qs.get('path', [''])[0] or '').strip()
    page_no = qs.get('page', ['1'])[0]
    zoom = qs.get('zoom', ['2'])[0]
    try:
        if not raw_path:
            handler._send_error('缺少 path 参数', 400)
            return
        rp = os.path.realpath(os.path.expanduser(unquote(raw_path)))
        ok, _r = _pathguard.check(rp)
        if not ok:
            handler._send_error('路径被安全守卫拒绝', 403)
            return
        if not os.path.isfile(rp) or not rp.lower().endswith('.pdf'):
            handler._send_error('文件不存在或非 PDF', 404)
            return
        import pymupdf
        doc = pymupdf.open(rp)
        try:
            try:
                pn = max(1, int(page_no))
            except ValueError:
                pn = 1
            if pn > doc.page_count:
                handler._send_error('页码超范围（共%d页）' % doc.page_count, 400)
                return
            try:
                z = min(4.0, max(0.5, float(zoom)))
            except ValueError:
                z = 2.0
            pix = doc[pn - 1].get_pixmap(matrix=pymupdf.Matrix(z, z))
            data = pix.tobytes('png')
        finally:
            doc.close()
        handler.send_response(200)
        handler.send_header('Content-Type', 'image/png')
        handler.send_header('Content-Length', str(len(data)))
        handler.send_header('Cache-Control', 'max-age=3600')
        handler.end_headers()
        handler.wfile.write(data)
        log.info('[pdf_page] %s 第%d页 zoom=%s (%d bytes)' % (rp, pn, zoom, len(data)))
    except Exception as e:
        log.exception('[pdf_page] 渲染失败')
        try:
            handler._send_error('PDF 页渲染失败: %s' % e, 500)
        except Exception:
            pass
