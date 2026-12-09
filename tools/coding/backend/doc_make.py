#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doc_make - AI 文档生成工具（Word/Excel/PPT/PDF 四格式）（2026-12-05 文档攻坚 bravo 席）
让 AI 直接产出 .docx / .xlsx / .pptx / .pdf。PPT 也可走 ppt_gen 工具（产物在 public/outputs/ppt/）。

用法示例:
  {"fmt":"docx", "path":"成果/报告.docx", "title":"标题", "content":[
      {"h1":"第一章"}, {"p":"正文…"}, {"h2":"1.1 小节"},
      {"list":["要点一","要点二"]},
      {"table":[["列A","列B"],["1","2"]]},
      {"code":"print(1)"} ]}
  {"fmt":"xlsx", "path":"成果/台账.xlsx",
   "sheets":[{"name":"Sheet1","rows":[["姓名","分数"],["张三",90]]}]}
  {"fmt":"pptx", "path":"成果/汇报.pptx", "title":"封面标题",
   "slides":[{"title":"页标题","bullets":["要点1","要点2"],"notes":"演讲备注"},
             {"image":"素材/截图.png"},
             {"table":[["列A","列B"],["1","2"]]},
             {"section":"第二章"}]}
  {"fmt":"pdf", "path":"成果/文档.pdf", "title":"标题",
   "content":[{"h1":"章节"},{"p":"中文正文"},{"list":["要点"]}]}

规则：path 相对项目根可带子目录（自动创建）；目标已存在默认加时间戳后缀不覆盖
（overwrite=true 才覆盖）；返回绝对路径与字节数。
"""
import os
import time
import json
from urllib.parse import unquote

try:
    from util_log import get_logger
    log = get_logger('doc_make')
except ImportError:  # 独立自测运行（无 server/ 路径）时降级标准 logging
    import logging
    log = logging.getLogger('doc_make')

try:
    from tools.coding.backend import _pathguard
except ImportError:  # 独立运行时把项目根补进 sys.path
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))))
    from tools.coding.backend import _pathguard
TOOL_NAME = 'doc_make'

_overwrite_flag = False  # handle() 每次调用按 overwrite 参数重置；预定义在 _resolve_out 之前（alpha 审票观察项，2026-12-06 charlie 修复：原定义在引用之后，行为无碍但可读性差）


def _resolve_out(path, fmt):
    p = (path or '').strip()
    if not p:
        raise ValueError('缺少 path')
    if p.lower().startswith('file:///'):
        p = unquote(p[len('file:///'):])
    if not os.path.isabs(p):
        p = os.path.join(os.getcwd(), p)
    root, ext = os.path.splitext(os.path.realpath(p))
    if ext.lower() != '.' + fmt:
        p = root + '.' + fmt
    ok, _reason = _pathguard.check(p)
    if not ok:
        raise ValueError('路径被安全守卫拒绝: %s' % p)
    os.makedirs(os.path.dirname(p) or '.', exist_ok=True)
    if os.path.exists(p) and not _overwrite_flag:
        stamp = time.strftime('%Y%m%d-%H%M%S')
        r, e = os.path.splitext(p)
        p = '%s_%s%s' % (r, stamp, e)
    return p


def _cells(v):
    return '' if v is None else str(v)


def _make_docx(path, title, content):
    import docx
    from docx.shared import Pt
    d = docx.Document()
    if title:
        d.add_heading(title, level=0)
    for item in (content or []):
        if not isinstance(item, dict):
            d.add_paragraph(_cells(item))
            continue
        if item.get('h1'):
            d.add_heading(str(item['h1']), level=1)
        if item.get('h2'):
            d.add_heading(str(item['h2']), level=2)
        if item.get('h3'):
            d.add_heading(str(item['h3']), level=3)
        if item.get('p'):
            para = d.add_paragraph(str(item['p']))
        if item.get('bold'):
            r = d.add_paragraph().add_run(str(item['bold']))
            r.bold = True
        if item.get('list'):
            for it in (item['list'] if isinstance(item['list'], list) else [item['list']]):
                d.add_paragraph(str(it), style='List Bullet')
        if item.get('numlist'):
            for it in (item['numlist'] if isinstance(item['numlist'], list) else [item['numlist']]):
                d.add_paragraph(str(it), style='List Number')
        if item.get('code'):
            cp = d.add_paragraph()
            run = cp.add_run(str(item['code']))
            run.font.name = 'Consolas'
            run.font.size = Pt(9)
        if item.get('table'):
            rows = item['table']
            if rows and isinstance(rows, list):
                ncol = max(len(r) for r in rows)
                t = d.add_table(rows=len(rows), cols=ncol)
                t.style = 'Table Grid'
                for ri, row in enumerate(rows):
                    for ci in range(ncol):
                        t.cell(ri, ci).text = _cells(row[ci]) if ci < len(row) else ''
        if item.get('pagebreak'):
            d.add_page_break()
    d.save(path)
    return path


def _make_pptx(path, title, slides):
    """PPTX 生成（python-pptx，2026-12-06 三期 bravo 语义块增强）。
    slides: [{title, bullets:[...]}]（原语义，向后兼容）
          | {image: "路径或http(s)://URL"}            → 整页图片（保纵横比，居中）
          | {table: [[表头],[行],...]}                → 整页表格（自动列宽）
          | {section: "章节名"}                       → 章节过渡页
          | 任意 slide 字典可附 notes: "演讲备注"      → 写入备注页
    首参数 title 作封面页。图片路径相对项目根；仅 http(s)/本地路径。"""
    from pptx import Presentation
    from pptx.util import Pt, Inches, Emu
    prs = Presentation()
    SW, SH = prs.slide_width, prs.slide_height
    if title:
        s0 = prs.slides.add_slide(prs.slide_layouts[0])
        s0.shapes.title.text = _cells(title)

    def _notes(slide, text):
        if text:
            slide.notes_slide.notes_text_frame.text = _cells(str(text))

    def _add_image(slide, src):
        p = str(src or '').strip()
        if p.lower().startswith(('http://', 'https://')):
            import tempfile, urllib.request
            _resp = urllib.request.urlopen(p, timeout=20)
            _fd, tmpimg = tempfile.mkstemp(suffix='.img')
            try:
                with os.fdopen(_fd, 'wb') as _f:
                    _f.write(_resp.read())
            finally:
                pass
            try:
                slide.shapes.add_picture(tmpimg, 0, 0, width=SW)
            finally:
                try:
                    os.remove(tmpimg)
                except OSError:
                    pass
            return
        if not os.path.isabs(p):
            p = os.path.join(os.getcwd(), p)
        p = os.path.realpath(p)
        ok, reason = _pathguard.check(p)
        if not ok:
            raise ValueError('图片路径被安全守卫拒绝: %s (%s)' % (p, reason))
        if not os.path.isfile(p):
            raise ValueError('图片不存在: %s' % p)
        # 按纵横比缩放放入版心（上下留 0.8 英寸给可选标题）
        from PIL import Image  # Pillow 随 openpyxl 已在依赖链
        with Image.open(p) as im:
            iw, ih = im.size
        margin = Inches(0.5)
        max_w, max_h = SW - margin * 2, SH - Inches(1.6)
        ratio = min(max_w / iw, max_h / ih)
        w, h = int(iw * ratio), int(ih * ratio)
        slide.shapes.add_picture(p, int((SW - w) / 2), Inches(1.2), width=w, height=h)

    def _add_table(slide, data):
        if not isinstance(data, list) or len(data) < 1:
            raise ValueError('table 数据须为非空二维数组')
        ncols = max(len(r) for r in data)
        nrows = len(data)
        left, top = Inches(0.6), Inches(1.5)
        gt = slide.shapes.add_table(nrows, ncols, left, top,
                                    SW - Inches(1.2), min(Inches(0.4) * nrows, SH - Inches(2.2))).table
        for ri, row in enumerate(data):
            for ci in range(ncols):
                v = row[ci] if ci < len(row) else ''
                cell = gt.cell(ri, ci)
                cell.text = _cells('' if v is None else str(v))
                if ri == 0:
                    for pgh in cell.text_frame.paragraphs:
                        for run in pgh.runs:
                            run.font.bold = True

    for sl in (slides or []):
        if not isinstance(sl, dict):
            continue
        if sl.get('section'):
            # 章节过渡页：居中大字
            s = prs.slides.add_slide(prs.slide_layouts[6])
            box = s.shapes.add_textbox(Inches(1), int(SH / 2) - Inches(0.7), SW - Inches(2), Inches(1.4))
            tfp = box.text_frame.paragraphs[0]
            tfp.text = _cells(sl['section'])
            tfp.font.size = Pt(40)
            tfp.font.bold = True
            _notes(s, sl.get('notes'))
            continue
        if sl.get('image'):
            s = prs.slides.add_slide(prs.slide_layouts[5])  # Title Only 版式，title 占位符必在
            t = sl.get('title')
            if t:
                s.shapes.title.text = _cells(t)
            _add_image(s, sl['image'])
            _notes(s, sl.get('notes'))
            continue
        if sl.get('table'):
            s = prs.slides.add_slide(prs.slide_layouts[5])  # Title Only 版式
            t = sl.get('title')
            if t:
                s.shapes.title.text = _cells(t)
            _add_table(s, sl['table'])
            _notes(s, sl.get('notes'))
            continue
        # 原语义：标题+bullets 页
        s = prs.slides.add_slide(prs.slide_layouts[1])
        s.shapes.title.text = _cells(sl.get('title'))
        body = s.placeholders[1].text_frame
        bullets = sl.get('bullets') or []
        first = True
        for btext in bullets:
            p = body.paragraphs[0] if first else body.add_paragraph()
            first = False
            p.text = _cells(btext)
            p.font.size = Pt(18)
        _notes(s, sl.get('notes'))
    prs.save(path)
    return path


def _wrap(t, n):
    t = (t or '').replace('\r', '')
    out = []
    for seg in t.split('\n'):
        while len(seg) > n:
            out.append(seg[:n])
            seg = seg[n:]
        out.append(seg)
    return out or ['']


def _make_pdf(path, title, content):
    """PDF 生成（pymupdf 文本排版，内置 china-s 中文字体）。content 语义同 docx
    （h1/p/bold/list/pagebreak）；表格场景请用 docx/xlsx。"""
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    y = 72.0
    H = page.rect.height

    def _need(h):
        nonlocal page, y
        if y + h > H - 60:
            page = doc.new_page()
            y = 72.0

    if title:
        page.insert_text((72, y), _cells(title), fontsize=18, fontname='china-s')
        y += 36
    for item in (content or []):
        if isinstance(item, dict):
            if item.get('h1'):
                _need(28)
                page.insert_text((72, y), _cells(item['h1']), fontsize=14, fontname='china-s')
                y += 26
            elif item.get('p') or item.get('bold'):
                for line in _wrap(_cells(item.get('p') or item.get('bold')), 66):
                    _need(18)
                    page.insert_text((72, y), line, fontsize=11, fontname='china-s')
                    y += 17
            elif item.get('list'):
                for it in (item['list'] if isinstance(item['list'], list) else [item['list']]):
                    for j, line in enumerate(_wrap(_cells(it), 62)):
                        _need(17)
                        page.insert_text((86 if j else 76, y), ('• ' if not j else '  ') + line,
                                         fontsize=11, fontname='china-s')
                        y += 16
            elif item.get('pagebreak'):
                page = doc.new_page()
                y = 72.0
        else:
            for line in _wrap(_cells(item), 66):
                _need(17)
                page.insert_text((72, y), line, fontsize=11, fontname='china-s')
                y += 16
    doc.save(path)
    return path


def _make_xlsx(path, sheets):
    import openpyxl
    from openpyxl.styles import Font
    from openpyxl.utils import get_column_letter
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for sh in (sheets or []):
        name = str(sh.get('name') or 'Sheet')[:31]
        ws = wb.create_sheet(title=name)
        rows = sh.get('rows') or []
        width = {}
        for ri, row in enumerate(rows, 1):
            for ci, v in enumerate(row, 1):
                c = ws.cell(row=ri, column=ci, value=v)
                if ri == 1:
                    c.font = Font(bold=True)
                L = len(str(v)) if v is not None else 0
                width[ci] = max(width.get(ci, 8), min(L + 2, 50))
        for ci, w in width.items():
            ws.column_dimensions[get_column_letter(ci)].width = w
        if rows:
            ws.freeze_panes = 'A2'
    wb.save(path)
    return path


def handle(body, ctx):
    global _overwrite_flag
    try:
        b = body or {}
        fmt = str(b.get('fmt') or '').lower().strip()
        if fmt not in ('docx', 'xlsx', 'pptx', 'pdf'):
            return ctx.send_json({'ok': False, 'data': {
                'error': "fmt 只支持 docx/xlsx/pptx/pdf（PPT 也可用 ppt_gen 工具，产物在 public/outputs/ppt/）"}})
        _overwrite_flag = bool(b.get('overwrite'))
        path = _resolve_out(b.get('path'), fmt)
        if fmt == 'docx':
            _make_docx(path, b.get('title'), b.get('content'))
        elif fmt == 'xlsx':
            _make_xlsx(path, b.get('sheets'))
        elif fmt == 'pptx':
            _make_pptx(path, b.get('title'), b.get('slides'))
        else:
            _make_pdf(path, b.get('title'), b.get('content'))
        return ctx.send_json({'ok': True, 'data': {
            'fmt': fmt, 'path': os.path.abspath(path),
            'bytes': os.path.getsize(path),
            'hint': '已生成。可用 doc_read 工具读回校验，或直接发给用户下载'}})
    except ImportError as e:
        return ctx.send_json({'ok': False, 'data': {
            'error': '生成库缺失(%s)。修复：python\\python.exe -m pip install python-docx openpyxl（阿里云镜像）' % e}})
    except Exception as e:
        log.exception('doc_make failed')
        return ctx.send_json({'ok': False, 'data': {'error': '文档生成失败: %s' % e}})


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')

    class _T:
        def send_json(self, o, *a, **k):
            print(json.dumps(o, ensure_ascii=False, indent=1))
    handle({'fmt': 'docx', 'path': 'tmp/doc-make-selftest.docx', 'title': '自测',
            'content': [{'p': '段落'}, {'list': ['a', 'b']}, {'table': [['x', 'y'], ['1', '2']]}]}, _T())
    handle({'fmt': 'xlsx', 'path': 'tmp/doc-make-selftest.xlsx',
            'sheets': [{'name': 'T', 'rows': [['A', 'B'], [1, 2]]}]}, _T())
