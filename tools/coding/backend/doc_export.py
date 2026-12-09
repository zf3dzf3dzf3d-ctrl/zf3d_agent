#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
doc_export - Office 文档服务端真 PDF 导出（2026-12-06 三期攻坚 bravo 席）
三级后端级联（自动探测， world-class 保真优先）：
  1. LibreOffice soffice --headless --convert-to pdf（装机即最高保真，全格式）
  2. MS Office COM 自动化（Word/Excel 已注册时，原版排版引擎）
  3. 纯 Python 级联（零外部依赖，always 可用）：
     docx/xlsx/pptx → 语义 HTML → pymupdf Story 排版 → 真 PDF（中文字体内建）

用法：
  {"path": "成果/报告.docx", "out": "成果/报告.pdf"}
  {"path": "台账.xlsx"}          → out 缺省同目录同名 .pdf
返回：path/bytes/backend（实际走的后端），可直接给用户或 doc_read 校验。

与 /api/fs/office_pdf（HTML 通道前端打印）互补：本工具产出真 PDF 文件落盘。
"""
import os
import shutil
import subprocess
import time
from urllib.parse import unquote

try:
    from util_log import get_logger
    log = get_logger('doc_export')
except ImportError:
    import logging
    log = logging.getLogger('doc_export')

try:
    from tools.coding.backend import _pathguard
except ImportError:
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))))
    from tools.coding.backend import _pathguard

TOOL_NAME = 'doc_export'


def _resolve_paths(path, out):
    p = (path or '').strip()
    if not p:
        raise ValueError('缺少 path')
    if p.lower().startswith('file:///'):
        p = unquote(p[len('file:///'):])
    if not os.path.isabs(p):
        p = os.path.join(os.getcwd(), p)
    src = os.path.realpath(p)
    ok, reason = _pathguard.check(src)
    if not ok:
        raise ValueError('源路径被安全守卫拒绝: %s (%s)' % (src, reason))
    ext = os.path.splitext(src)[1].lower()
    if ext not in ('.docx', '.xlsx', '.pptx', '.doc', '.xls', '.ppt'):
        raise ValueError('不支持的源格式 %s（支持 docx/xlsx/pptx 及老格式 doc/xls/ppt——后两者仅 LibreOffice/COM 后端）' % ext)
    if not os.path.isfile(src):
        raise ValueError('源文件不存在: %s' % src)
    o = (out or '').strip()
    if not o:
        o = os.path.splitext(src)[0] + '.pdf'
    if o.lower().startswith('file:///'):
        o = unquote(o[len('file:///'):])
    if not os.path.isabs(o):
        o = os.path.join(os.getcwd(), o)
    root, oext = os.path.splitext(os.path.realpath(o))
    if oext.lower() != '.pdf':
        o = root + '.pdf'
    ok, reason = _pathguard.check(o)
    if not ok:
        raise ValueError('输出路径被安全守卫拒绝: %s (%s)' % (o, reason))
    os.makedirs(os.path.dirname(o) or '.', exist_ok=True)
    return src, o


# ---------- 后端 1：LibreOffice ----------
def _find_soffice():
    """PATH 与注册表双探测 soffice.exe（不触敏感目录硬编码）。"""
    p = shutil.which('soffice') or shutil.which('soffice.exe')
    if p:
        return p
    try:
        import winreg
        for hive, path in [(winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\LibreOffice\UNO\InstallPath'),
                           (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\LibreOffice\UNO\InstallPath')]:
            try:
                with winreg.OpenKey(hive, path) as k:
                    val = winreg.QueryValueEx(k, '')[0]
                    cand = os.path.join(val, 'soffice.exe')
                    if os.path.isfile(cand):
                        return cand
            except OSError:
                continue
    except Exception:
        pass
    return None


def _export_via_soffice(src, out):
    soffice = _find_soffice()
    if not soffice:
        return None
    outdir = os.path.dirname(out)
    cmd = [soffice, '--headless', '--norestore', '--convert-to', 'pdf',
           '--outdir', outdir, src]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=120,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        produced = os.path.join(outdir, os.path.splitext(os.path.basename(src))[0] + '.pdf')
        if r.returncode == 0 and os.path.isfile(produced):
            if os.path.abspath(produced) != os.path.abspath(out):
                os.replace(produced, out)
            return 'libreoffice'
        log.info('[doc_export] soffice rc=%s stderr=%s', r.returncode, r.stderr[:200])
    except Exception as e:
        log.info('[doc_export] soffice fail: %s', e)
    return None


# ---------- 后端 2：MS Office COM ----------
_COM_APP = {'.docx': ('Word.Application', 'docx'), '.doc': ('Word.Application', 'docx'),
            '.xlsx': ('Excel.Application', 'xlsx'), '.xls': ('Excel.Application', 'xlsx'),
            '.pptx': ('PowerPoint.Application', 'pptx'), '.ppt': ('PowerPoint.Application', 'pptx')}
_COM_FMT = {'Word.Application': 17, 'Excel.Application': 0, 'PowerPoint.Application': 32}  # wdFormatPDF / xlTypePDF / ppSaveAsPDF


def _export_via_com(src, out):
    ext = os.path.splitext(src)[1].lower()
    if ext not in _COM_APP:
        return None
    prog, _k = _COM_APP[ext]
    try:
        import win32com.client
        import pythoncom
    except ImportError:
        return None
    try:
        pythoncom.CoInitialize()
        app = win32com.client.DispatchEx(prog)
        app.Visible = False
        app.DisplayAlerts = False
        try:
            if prog == 'Word.Application':
                doc = app.Documents.Open(os.path.abspath(src), ReadOnly=True)
                doc.SaveAs2(os.path.abspath(out), FileFormat=_COM_FMT[prog])
                doc.Close(False)
            elif prog == 'Excel.Application':
                wb = app.Workbooks.Open(os.path.abspath(src), ReadOnly=True)
                wb.ExportAsFixedFormat(_COM_FMT[prog], os.path.abspath(out))
                wb.Close(False)
            else:
                pres = app.Presentations.Open(os.path.abspath(src), ReadOnly=True, WithWindow=False)
                pres.SaveAs(os.path.abspath(out), _COM_FMT[prog])
                pres.Close()
            return 'ms-com'
        finally:
            app.Quit()
    except Exception as e:
        log.info('[doc_export] COM(%s) fail: %s', prog, str(e)[:150])
        return None
    finally:
        try:
            pythoncom.CoUninitialize()
        except Exception:
            pass


# ---------- 后端 3：纯 Python 级联（docx/xlsx/pptx → 语义 HTML → pymupdf Story → PDF） ----------
def _esc(s):
    return (str(s) if s is not None else '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def _docx_to_html(rp):
    from docx import Document
    doc = Document(rp)
    parts = []
    for para in doc.paragraphs:
        txt = para.text.strip()
        if not txt:
            continue
        style = (para.style.name or '').lower()
        if style.startswith('heading 1') or style == 'title':
            parts.append('<h1>%s</h1>' % _esc(txt))
        elif style.startswith('heading 2'):
            parts.append('<h2>%s</h2>' % _esc(txt))
        elif style.startswith('heading'):
            parts.append('<h3>%s</h3>' % _esc(txt))
        else:
            parts.append('<p>%s</p>' % _esc(txt))
    for t in doc.tables:
        rows_html = []
        for ri, row in enumerate(t.rows):
            tag = 'th' if ri == 0 else 'td'
            cells = ''.join('<%s>%s</%s>' % (tag, _esc(c.text), tag) for c in row.cells)
            rows_html.append('<tr>%s</tr>' % cells)
        parts.append('<table>%s</table>' % ''.join(rows_html))
    return '\n'.join(parts)


def _xlsx_to_html(rp):
    import openpyxl
    wb = openpyxl.load_workbook(rp, data_only=False)
    parts = []
    for ws in wb.worksheets:
        parts.append('<h2>工作表：%s</h2>' % _esc(ws.title))
        rows_html = []
        for row in ws.iter_rows(values_only=True):
            if not any(v is not None and str(v) != '' for v in row):
                continue
            cells = ''.join('<td>%s</td>' % _esc('' if v is None else v) for v in row)
            rows_html.append('<tr>%s</tr>' % cells)
        if rows_html:
            parts.append('<table>%s</table>' % ''.join(rows_html))
    wb.close()
    return '\n'.join(parts)


def _pptx_to_html(rp):
    from pptx import Presentation
    prs = Presentation(rp)
    parts = []
    for i, slide in enumerate(prs.slides, 1):
        title = ''
        bullets = []
        for sh in slide.shapes:
            if not sh.has_text_frame:
                continue
            tf = sh.text_frame
            txt = tf.text.strip()
            if not txt:
                continue
            if sh == getattr(slide.shapes, 'title', None) or (not title and tf.paragraphs and
                                                              (tf.paragraphs[0].level == 0) and len(txt) < 80):
                title = txt
            else:
                bullets.extend(ln.strip() for ln in txt.split('\n') if ln.strip())
        parts.append('<h2>%d. %s</h2>' % (i, _esc(title or '(无标题页)')))
        for b in bullets:
            parts.append('<p>· %s</p>' % _esc(b))
        if slide.has_notes_slide:
            note = slide.notes_slide.notes_text_frame.text.strip()
            if note:
                parts.append('<p><i>[备注] %s</i></p>' % _esc(note))
    return '\n'.join(parts)


_PDF_CSS = ('body { font-size: 11pt; } '
            'h1 { font-size: 20pt; } h2 { font-size: 16pt; } h3 { font-size: 13pt; } '
            'table { border-collapse: collapse; } '
            'th, td { border: 0.5pt solid #444; padding: 3pt 6pt; font-size: 9.5pt; } '
            'th { font-weight: bold; } p { margin: 4pt 0; }')


def _export_via_python(src, out):
    import pymupdf
    ext = os.path.splitext(src)[1].lower()
    if ext == '.docx':
        html = _docx_to_html(src)
    elif ext == '.xlsx':
        html = _xlsx_to_html(src)
    elif ext == '.pptx':
        html = _pptx_to_html(src)
    else:
        return None
    if not html.strip():
        raise ValueError('文档内容解析为空（可能是空文档或加密文档）')
    story = pymupdf.Story(html=html, user_css=_PDF_CSS)
    mediabox = pymupdf.paper_rect('a4')
    where = mediabox + (50, 50, -50, -50)
    writer = pymupdf.DocumentWriter(out)
    pages = 0
    try:
        while True:
            filled, _bbox = story.place(where)  # v2.x 返回 (filled, bbox) 元组
            dev = writer.begin_page(mediabox)
            story.draw(dev)
            writer.end_page()
            pages += 1
            if not filled or pages > 200:
                break
    finally:
        writer.close()
    # 内置 CJK 字体全量嵌入瘦身：subset 后非增量重存再替换（3.5MB → 百 KB 级）
    try:
        d = pymupdf.open(out)
        d.subset_fonts()
        slim = out + '.slim.pdf'
        d.save(slim, garbage=4, deflate=True)
        d.close()
        os.replace(slim, out)
    except Exception as e:
        log.info('[doc_export] subset_fonts skip: %s', e)
    return 'py-cascade(%d页)' % pages


def handle(body, ctx):
    try:
        body = body or {}
        data = body.get('data') or body
        src, out = _resolve_paths(data.get('path'), data.get('out'))
        t0 = time.time()
        backend = _export_via_soffice(src, out)
        if not backend:
            backend = _export_via_com(src, out)
        if not backend:
            backend = _export_via_python(src, out)
        if not backend:
            return ctx.send_json({'ok': False, 'data': {
                'error': '该格式（%s）仅 LibreOffice/MS COM 后端支持，且两者均不可用。'
                         '请安装 LibreOffice 后重试，或先将文件转为 docx/xlsx/pptx。'
                         % os.path.splitext(src)[1]}})
        size = os.path.getsize(out)
        cost = round(time.time() - t0, 2)
        log.info('[doc_export] %s -> %s (%d bytes, backend=%s, %.2fs)', src, out, size, backend, cost)
        return ctx.send_json({'ok': True, 'data': {
            'path': out, 'bytes': size, 'backend': backend, 'cost_s': cost,
            'hint': '服务端真 PDF 已落盘。可用 doc_read 读回校验，或直接发给用户。'}})
    except Exception as e:
        log.exception('doc_export failed')
        return ctx.send_json({'ok': False, 'data': {'error': 'PDF 导出失败: %s' % e}})


if __name__ == '__main__':
    # 独立自测：三格式端到端（docx/xlsx/pptx → 真 PDF，断言页数与文本提取）
    import sys, tempfile
    sys.stdout.reconfigure(encoding='utf-8')
    tmpd = tempfile.mkdtemp(prefix='doc_export_selftest_')
    import pymupdf

    # docx 样例
    from docx import Document
    dp = os.path.join(tmpd, 's.docx')
    d = Document()
    d.add_heading('季度报告', 0)
    d.add_heading('一、摘要', 1)
    d.add_paragraph('本季度营收增长显著，中文导出验证。')
    t = d.add_table(rows=2, cols=2)
    t.rows[0].cells[0].text = '指标'
    t.rows[0].cells[1].text = '值'
    t.rows[1].cells[0].text = '营收'
    t.rows[1].cells[1].text = '1200万'
    d.save(dp)
    op = os.path.join(tmpd, 's.pdf')
    src, out = _resolve_paths(dp, op)
    b1 = _export_via_soffice(src, out)
    b = b1 or _export_via_com(src, out) or _export_via_python(src, out)
    dd = pymupdf.open(out)
    txt = dd[0].get_text()
    assert '季度报告' in txt and '营收' in txt, 'docx PDF 文本断言失败: %r' % txt[:100]
    print('DOCX->PDF OK backend=%s pages=%d bytes=%d' % (b, dd.page_count, os.path.getsize(out)))

    # xlsx 样例
    import openpyxl
    xp = os.path.join(tmpd, 's.xlsx')
    wb = openpyxl.Workbook()
    ws = wb.active
    ws['A1'] = '名称'
    ws['B1'] = '数量'
    ws['A2'] = 'CPU'
    ws['B2'] = 8
    wb.save(xp)
    op2 = os.path.join(tmpd, 's2.pdf')
    src2, out2 = _resolve_paths(xp, op2)
    b2 = _export_via_python(src2, out2)
    dd2 = pymupdf.open(out2)
    txt2 = dd2[0].get_text()
    assert '工作表' in txt2 and 'CPU' in txt2, 'xlsx PDF 文本断言失败: %r' % txt2[:100]
    print('XLSX->PDF OK backend=%s bytes=%d' % (b2, os.path.getsize(out2)))

    # pptx 样例
    from pptx import Presentation
    from pptx.util import Inches
    pp = os.path.join(tmpd, 's.pptx')
    prs = Presentation()
    s1 = prs.slides.add_slide(prs.slide_layouts[6])
    s1.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text_frame.text = '汇报标题页'
    s2 = prs.slides.add_slide(prs.slide_layouts[6])
    s2.shapes.add_textbox(Inches(1), Inches(1), Inches(8), Inches(1)).text_frame.text = '第二页标题'
    s2.shapes.add_textbox(Inches(1), Inches(2), Inches(8), Inches(3)).text_frame.text = '要点甲\n要点乙'
    s2.notes_slide.notes_text_frame.text = '演讲备注测试'
    prs.save(pp)
    op3 = os.path.join(tmpd, 's3.pdf')
    src3, out3 = _resolve_paths(pp, op3)
    b3 = _export_via_python(src3, out3)
    dd3 = pymupdf.open(out3)
    txt3 = dd3[0].get_text()
    assert '汇报标题页' in txt3, 'pptx PDF 文本断言失败: %r' % txt3[:100]
    assert '备注' in txt3, 'pptx 备注断言失败'
    print('PPTX->PDF OK backend=%s bytes=%d' % (b3, os.path.getsize(out3)))
    print('DOC_EXPORT_SELFTEST ALL PASS:', tmpd)
