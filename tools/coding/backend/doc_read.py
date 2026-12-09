#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""doc_read - AI 统一文档读取工具（2026-12-05 文档攻坚 bravo 席；三期 alpha 扩展 2026-12-06）
把 PDF/Word(docx)/PPT(pptx)/Excel(xlsx)/EPUB/CSV/TXT/MD/JSON/HTML 转成模型友好文本。

用法示例:
  {"path": "D:/报告.pdf"}                  → 全文（超 16000 字自动截断并提示分页读）
  {"path": "D:/报告.pdf", "pages": "1-5"}  → 只读指定页
  {"path": "D:/报告.pdf", "mode": "llm"}   → 高质量 Markdown（pymupdf4llm：标题层级/表格转MD/页眉脚剔除；meta.toc 书签目录 + 扫描件检测）
  {"path": "D:/书.epub"}                   → EPUB 电子书按章节读（pages='1-3' 选章；mode=outline 仅章节目录）
  {"path": "D:/表.xlsx", "max_rows": 100}  → Excel 转管道分隔表格
  {"path": "D:/稿.docx", "mode": "outline"}→ 只取标题大纲
  {"path": "D:/稿.pptx", "mode": "markdown"}→ PPT 转 Markdown（# 页标题/表格/正文/演讲备注）
  {"path": "D:/长报告.pdf", "offset": 16000, "limit": 8000} → 流式分块读（跳过前 16000 字取 8000 字，续读用返回的 next_offset）
返回: {"ok":true,"kind":"pdf","meta":{...},"text":"..."}
"""
import os
import csv
import json
import io
from urllib.parse import unquote

try:
    from util_log import get_logger
    log = get_logger('doc_read')
except ImportError:  # 独立自测运行（无 server/ 路径）时降级标准 logging
    import logging
    log = logging.getLogger('doc_read')

try:
    from tools.coding.backend import _pathguard
except ImportError:  # 独立运行时把项目根补进 sys.path
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))))
    from tools.coding.backend import _pathguard
TOOL_NAME = 'doc_read'
DEFAULT_MAX_CHARS = 16000


def _resolve(path):
    p = (path or '').strip()
    if p.lower().startswith('file:///'):
        p = unquote(p[len('file:///'):])
    rp = os.path.realpath(os.path.expanduser(p))
    ok, _reason = _pathguard.check(rp)
    if not ok:
        raise ValueError('路径被安全守卫拒绝: %s' % p)
    return rp


def _parse_pages(spec, total):
    """'1-3,5' → [0,1,2,4]；空 → 全部页"""
    if not spec:
        return list(range(total))
    out = []
    for part in str(spec).split(','):
        part = part.strip()
        if not part:
            continue
        if '-' in part:
            a, b = part.split('-', 1)
            a, b = int(a or 1), int(b or total)
            out.extend(range(max(0, a - 1), min(total, b)))
        else:
            i = int(part) - 1
            if 0 <= i < total:
                out.append(i)
    return sorted(set(out))


def _read_pdf(rp, pages, max_chars):
    import pymupdf
    doc = pymupdf.open(rp)
    try:
        total = doc.page_count
        idx = _parse_pages(pages, total)
        parts = []
        for i in idx:
            t = doc[i].get_text('text').strip()
            if not t:
                t = '[[第%d页无文本层，疑似扫描件]]' % (i + 1)
            parts.append('===== 第 %d 页 =====\n%s' % (i + 1, t))
        text = '\n\n'.join(parts)
        given = len(idx)
        return text, {'pages_total': total, 'pages_given': given,
                      'truncated_hint': ('文件共%d页，本次已全读' % total) if given == total
                      else '文件共%d页，本次读了%d页，可用 pages 参数分批读' % (total, given)}, 'pdf'
    finally:
        doc.close()


def _read_docx(rp, mode, max_chars):
    import docx
    d = docx.Document(rp)
    if mode == 'outline':
        lines = []
        for p in d.paragraphs:
            st = (p.style.name or '').lower()
            if st.startswith('heading') or st.startswith('标题'):
                lines.append('#' * (int(''.join(filter(str.isdigit, st)) or 1)) + ' ' + p.text.strip())
        return '\n'.join(lines) or '（未找到标题样式）', {'paragraphs': len(d.paragraphs),
                                                       'tables': len(d.tables), 'mode': 'outline'}, 'docx'
    def _lvl(p):
        st = (p.style.name or '').lower()
        return int(''.join(filter(str.isdigit, st)) or 1) if st.startswith('heading') or st.startswith('标题') else 0
    parts = [('%s %s' % ('#' * _lvl(p), p.text)) if _lvl(p) else p.text
             for p in d.paragraphs if p.text.strip()]
    for ti, tb in enumerate(d.tables, 1):
        rows = []
        for r in tb.rows[:60]:
            rows.append(' | '.join(c.text.strip().replace('\n', ' ') for c in r.cells))
        parts.append('[表格%d]\n%s' % (ti, '\n'.join(rows)))
    text = '\n'.join(x for x in parts if x and x.strip())
    return text, {'paragraphs': len(d.paragraphs), 'tables': len(d.tables),
                  'chars_total': len(text)}, 'docx'


def _read_pptx(rp, max_chars, mode='full'):
    from pptx import Presentation
    prs = Presentation(rp)
    parts = []
    for i, slide in enumerate(prs.slides, 1):
        if mode == 'markdown':
            chunks = ['## 幻灯片 %d' % i]
        else:
            chunks = ['===== 幻灯片 %d =====' % i]
        title_text = ''
        for sh in slide.shapes:
            if sh.has_text_frame:
                t = sh.text_frame.text.strip()
                if t:
                    if mode == 'markdown':
                        # 首个非空文本视为页标题，用 ### 记录（保留页序号在 ## 行）
                        if not title_text:
                            title_text = t
                            first = t.splitlines()[0] if t.splitlines() else t
                            chunks.append('# %s' % first)
                            rest = '\n'.join(t.splitlines()[1:]).strip()
                            if rest:
                                chunks.append(rest)
                        else:
                            chunks.append(t)
                    else:
                        chunks.append(t)
            if getattr(sh, 'has_table', False) and sh.has_table:
                rows = sh.table.rows
                if mode == 'markdown' and rows:
                    try:
                        cells0 = [c.text.strip().replace('|', '\\|') for c in rows[0].cells]
                        chunks.append('| ' + ' | '.join(cells0) + ' |')
                        chunks.append('|' + '|'.join([' --- '] * len(cells0)) + '|')
                        for r in rows[1:]:
                            cells = [c.text.strip().replace('|', '\\|') for c in r.cells]
                            chunks.append('| ' + ' | '.join(cells) + ' |')
                    except Exception:
                        for r in rows:
                            chunks.append(' | '.join(c.text.strip() for c in r.cells))
                else:
                    for r in rows:
                        chunks.append(' | '.join(c.text.strip() for c in r.cells))
            # 演讲备注（markdown 模式才输出，full 保持原样）
            if mode == 'markdown':
                try:
                    nf = getattr(slide, 'notes_slide', None)
                    if nf is not None and nf.notes_text_frame is not None:
                        nt = nf.notes_text_frame.text.strip()
                        if nt:
                            chunks.append('> 备注: %s' % nt)
                except Exception:
                    pass
        parts.append('\n'.join(chunks))
    text = '\n\n'.join(parts)
    return text, {'slides': len(prs.slides), 'chars_total': len(text),
                  'mode': mode}, 'pptx'


def _read_xlsx(rp, sheet, max_rows, max_cells):
    import openpyxl
    wb = openpyxl.load_workbook(rp, read_only=True, data_only=True)
    try:
        names = wb.sheetnames
        sn = sheet if sheet in names else names[0]
        ws = wb[sn]
        lines = []
        cells = 0
        for ri, row in enumerate(ws.iter_rows(values_only=True), 1):
            if ri > max_rows:
                lines.append('…（超过 max_rows=%d 行截断）' % max_rows)
                break
            vals = ['' if v is None else str(v) for v in row]
            while vals and vals[-1] == '':
                vals.pop()
            if not vals:
                continue
            line = ' | '.join(vals)
            cells += len(vals)
            if cells > max_cells:
                lines.append('…（超过 max_cells=%d 单元格截断）' % max_cells)
                break
            lines.append(line)
        header = lines[0].split(' | ') if lines else []
        text = '工作表: %s（共%d表）\n列: %s\n%s' % (sn, len(names), ' | '.join(header), '\n'.join(lines))
        return text, {'sheets': names, 'sheet_read': sn}, 'xlsx'
    finally:
        wb.close()


def _read_xlsx_calc(rp, sheet, max_rows, max_cells):
    """calc 模式（2026-12-06 三期 bravo）：formulas 引擎公式链重算。
    解决 openpyxl/python 生成的工作簿无缓存值（data_only=True 读公式格恒 None）：
    逐格给出「计算值 ←=公式」；缓存值优先，未算出如实标注。"""
    import openpyxl
    try:
        import formulas
    except ImportError:
        raise RuntimeError('依赖缺失(formulas)。修复：python\\python.exe -m pip install formulas（阿里云镜像）')
    wbf = openpyxl.load_workbook(rp, data_only=False)
    wbv = openpyxl.load_workbook(rp, data_only=True)
    try:
        names = wbf.sheetnames
        sn = sheet if sheet in names else names[0]
        wsf, wsv = wbf[sn], wbv[sn]
        xl = formulas.ExcelModel().loads(rp).finish()
        sol = xl.calculate()
        computed = {}
        for k, v in sol.items():
            try:
                spart, addr = k.rsplit('!', 1)
            except ValueError:
                continue
            if sn.upper() in spart.upper():
                val = getattr(v, 'value', v)
                try:
                    val = val[0, 0]
                except Exception:
                    pass
                if isinstance(val, float) and val.is_integer():
                    val = int(val)  # 30.0 -> 30 显示友好
                computed[addr.upper()] = val
        lines = []
        cells = 0
        computed_cnt = 0
        for row in wsf.iter_rows():
            vals = []
            for c in row:
                fv = c.value
                if fv is None:
                    continue
                is_formula = isinstance(fv, str) and fv.startswith('=')
                if is_formula:
                    comp = computed.get(c.coordinate.upper())
                    if comp is not None:
                        disp = '%s ←%s' % (comp, fv)
                        computed_cnt += 1
                    else:
                        cached = wsv.cell(row=c.row, column=c.column).value
                        disp = ('%s ←%s' % (cached, fv)) if cached is not None else ('(未算出) ←%s' % fv)
                else:
                    disp = fv
                vals.append('' if disp is None else str(disp))
            if not any(vals):
                continue
            cells += len(vals)
            if cells > max_cells:
                lines.append('…（超过 max_cells=%d 单元格截断）' % max_cells)
                break
            lines.append(' | '.join(vals))
            if len(lines) >= max_rows:
                lines.append('…（超过 max_rows=%d 行截断）' % max_rows)
                break
        text = '工作表: %s（calc 公式重算，计算格=%d）\n%s' % (sn, computed_cnt, '\n'.join(lines))
        return text, {'sheets': names, 'sheet_read': sn, 'calc': True,
                      'computed_cells': computed_cnt}, 'xlsx'
    finally:
        wbf.close()
        wbv.close()


def _read_csv(rp, max_rows):
    with io.open(rp, 'r', encoding='utf-8-sig', errors='replace', newline='') as f:
        rows = []
        for i, row in enumerate(csv.reader(f), 1):
            if i > max_rows:
                rows.append('…（超过 max_rows 截断）')
                break
            rows.append(' | '.join(row))
    return '\n'.join(rows), {'rows_given': min(max_rows, len(rows))}, 'csv'


def _read_text(rp, ext):
    for enc in ('utf-8', 'utf-8-sig', 'gbk', 'utf-16'):
        try:
            with io.open(rp, 'r', encoding=enc) as f:
                return f.read(), {'encoding': enc}, ext.lstrip('.')
        except (UnicodeDecodeError, UnicodeError):
            continue
    raise ValueError('无法识别文本编码: %s' % rp)


def _read_epub(rp, pages, max_chars):
    """EPUB 电子书（三期 alpha 2026-12-06）：ebooklib 解析+bs4 提取，按 spine 章节顺序。
    mode=outline 只出章节目录；pages='1-3' 选章（1 起，章号同 spine 顺序）。"""
    import re as _re
    from ebooklib import epub, ITEM_DOCUMENT
    from bs4 import BeautifulSoup
    book = epub.read_epub(rp)
    items = [it for it in book.get_items_of_type(ITEM_DOCUMENT)]
    if not items:
        return '', {'chapters': 0}, 'epub'
    chapters = []
    for it in items:
        soup = BeautifulSoup(it.get_content(), 'html.parser')
        title = ''
        try:
            toc_item = book.toc[0] if book.toc else None
        except Exception:
            toc_item = None
        h = soup.find(['h1', 'h2', 'h3'])
        title = (h.get_text(strip=True) if h else '') or \
                (getattr(toc_item, 'title', '') if not isinstance(toc_item, tuple) else '') or \
                it.get_name().rsplit('.', 1)[0]
        text = soup.get_text('\n', strip=True)
        chapters.append({'title': title, 'text': text})
    toc_titles = []
    for ch in chapters:
        toc_titles.append(ch['title'])
    if pages:
        idx = _parse_pages(pages, len(chapters))
    else:
        idx = list(range(len(chapters)))
    parts = []
    for i in idx:
        ch = chapters[i]
        parts.append('===== 章节 %d：%s =====\n%s' % (i + 1, ch['title'], ch['text']))
    text = '\n\n'.join(parts)
    meta = {'chapters': len(chapters),
            'chapter_titles': toc_titles[:50],
            'pages_total': len(chapters),
            'pages_given': len(idx),
            'format': 'epub'}
    return text, meta, 'epub'


def _scan_detect(doc):
    """扫描件检测（三期 alpha）：文本层覆盖率 <15% 判扫描件/图片页"""
    try:
        n = doc.page_count
        if not n:
            return {'scanned': False}
        sample = list(range(min(n, 10)))
        with_text = 0
        for i in sample:
            if len(doc[i].get_text().strip()) >= 10:
                with_text += 1
        ratio = with_text / len(sample)
        return {'scanned': ratio < 0.15, 'text_layer_ratio': round(ratio, 2),
                'sampled_pages': len(sample),
                'hint': '扫描件或纯图页为主，无文本层——本工具不含 OCR；建议人工用 OCR 软件转换后再读' if ratio < 0.15 else ''}
    except Exception:
        return {'scanned': False}


def _read_pdf_semantic(rp, pages, max_chars):
    """PDF→高质量 Markdown（pymupdf4llm，对标微软 markitdown/docling 的 LLM 就绪输出）：
    标题层级#/表格转MD/页眉脚剔除；meta 带 toc 书签目录树+扫描件检测。"""
    try:
        import pymupdf
        import pymupdf4llm
    except ImportError:
        raise ValueError(
            'pymupdf4llm 未安装。修复：python\\python.exe -m pip install pymupdf4llm（阿里云镜像）')
    doc = pymupdf.open(rp)  # pymupdf4llm 已配 pymupdf 依赖，无裸 fitz 稳
    try:
        total = doc.page_count
        if pages:
            pagenos = _parse_pages(pages, total)
            md = pymupdf4llm.to_markdown(rp, pages=pagenos)
            scan_meta = None
        else:
            md = pymupdf4llm.to_markdown(rp)
            scan_meta = _scan_detect(doc)
        toc_raw = doc.get_toc(simple=True)
        toc = [{'level': lvl, 'title': str(t), 'page': pg} for lvl, t, pg in toc_raw[:200]]
        meta = {'pages': total, 'format': 'pdf-llm',
                'engine': 'pymupdf4llm %s' % getattr(pymupdf4llm, '__version__', ''),
                'toc_count': len(toc_raw)}
        if toc:
            meta['toc'] = toc
        if scan_meta:
            meta.update(scan_meta)
        return md, meta, 'pdf'
    finally:
        doc.close()


def _read_pdf_toc_only(rp):
    """只取书签目录（不读正文）：mode=toc 快速预览文档结构"""
    import pymupdf
    doc = pymupdf.open(rp)
    try:
        toc_raw = doc.get_toc(simple=True)
        lines = ['%s%s %s (p%d)' % ('  ' * (lvl - 1), lvl, t, pg) for lvl, t, pg in toc_raw]
        meta = {'pages': doc.page_count, 'toc_count': len(toc_raw), 'format': 'pdf-toc'}
        return '\n'.join(lines) if lines else '（该 PDF 无内嵌书签目录）', meta, 'pdf'
    finally:
        doc.close()


def _read_epub_outline(rp):
    """EPUB 章节目录（不读正文）：快速预览全书结构"""
    from ebooklib import epub, ITEM_DOCUMENT
    from bs4 import BeautifulSoup
    book = epub.read_epub(rp)
    items = [it for it in book.get_items_of_type(ITEM_DOCUMENT)]
    lines = []
    for i, it in enumerate(items, 1):
        soup = BeautifulSoup(it.get_content(), 'html.parser')
        h = soup.find(['h1', 'h2', 'h3'])
        title = (h.get_text(strip=True) if h else '') or it.get_name().rsplit('.', 1)[0]
        lines.append('%d. %s' % (i, title))
    meta = {'chapters': len(items), 'format': 'epub-outline'}
    return '\n'.join(lines), meta, 'epub'


def handle(body, ctx):
    try:
        path = (body or {}).get('path') or ''
        if not path:
            return ctx.send_json({'ok': False, 'data': {'error': '缺少 path 参数'}})
        rp = _resolve(path)
        if not os.path.isfile(rp):
            return ctx.send_json({'ok': False, 'data': {'error': '文件不存在: %s' % rp}})
        ext = os.path.splitext(rp)[1].lower()
        mode = (body or {}).get('mode') or 'full'
        max_chars = int((body or {}).get('max_chars') or DEFAULT_MAX_CHARS)
        pages = (body or {}).get('pages')
        sheet = (body or {}).get('sheet')
        max_rows = int((body or {}).get('max_rows') or 200)
        max_cells = int((body or {}).get('max_cells') or 4000)
        calc = bool((body or {}).get('calc'))
        calc = bool((body or {}).get('calc'))
        # 流式分块（v6.2.1 演进）：offset/limit 针对最终 text 切片，全格式通用
        offset = max(0, int((body or {}).get('offset') or 0))
        limit = int((body or {}).get('limit') or 0)

        if ext == '.pdf':
            if mode == 'llm':
                # 三期 alpha 2026-12-06：pymupdf4llm 高质量 Markdown（标题层级/表格/页眉脚剔除/TOC/扫描件检测）
                text, meta, kind = _read_pdf_semantic(rp, pages, max_chars)
            elif mode == 'toc':
                text, meta, kind = _read_pdf_toc_only(rp)
            else:
                text, meta, kind = _read_pdf(rp, pages, max_chars)
        elif ext == '.docx':
            text, meta, kind = _read_docx(rp, mode, max_chars)
        elif ext == '.pptx':
            text, meta, kind = _read_pptx(rp, max_chars, mode=mode)
        elif ext in ('.xlsx', '.xlsm'):
            if calc:
                # 三期 bravo 2026-12-06：calc 公式链重算（formulas 引擎，读计算值而非空缓存）
                text, meta, kind = _read_xlsx_calc(rp, sheet, max_rows, max_cells)
            else:
                text, meta, kind = _read_xlsx(rp, sheet, max_rows, max_cells)
        elif ext == '.csv':
            text, meta, kind = _read_csv(rp, max_rows)
        elif ext in ('.txt', '.md', '.markdown', '.json', '.html', '.htm', '.xml', '.log', '.py', '.js', '.ts'):
            text, meta, kind = _read_text(rp, ext)
        elif ext == '.epub':
            if mode == 'outline':
                text, meta, kind = _read_epub_outline(rp)
            else:
                text, meta, kind = _read_epub(rp, pages, max_chars)
        elif ext in ('.doc', '.xls', '.ppt'):
            # 【v6.2.1 演进·⑤可选插件优雅降级】旧版二进制格式：若环境装了高级转换器
            # （docling / markitdown / libreoffice），尝试插件转换后再读；全缺则给出旧引导文案。
            conv = None
            try:
                import docling  # noqa: F401
                conv = 'docling'
            except ImportError:
                try:
                    import markitdown  # noqa: F401
                    conv = 'markitdown'
                except ImportError:
                    pass
            if conv:
                try:
                    if conv == 'docling':
                        from docling.document_converter import DocumentConverter
                        res = DocumentConverter().convert(rp)
                        text = res.document.export_to_markdown()
                    else:
                        from markitdown import MarkItDown
                        text = MarkItDown().convert(rp).text_content
                    meta = {'converter': conv, 'chars_total': len(text)}
                    return ctx.send_json({'ok': True, 'data': {'kind': ext.lstrip('.'), 'meta': meta, 'text': text}})
                except Exception as e:
                    log.info('插件转换 %s 失败: %s' % (conv, e))
            return ctx.send_json({'ok': False, 'data': {
                'error': '旧版二进制 Office 格式（%s）不受支持，请先另存为 %s 格式后再读' % (ext, ext + 'x')}})
        else:
            return ctx.send_json({'ok': False, 'data': {'error': '不支持的格式: %s（支持 pdf/docx/pptx/xlsx/csv/txt/md/json/html）' % ext}})

        total_chars = len(text)
        # 流式分块切片（v6.2.1 演进）：offset/limit 优先于 max_chars 截断，全格式通用
        chunked = bool(offset or limit)
        if chunked:
            end = total_chars if limit <= 0 else min(total_chars, offset + limit)
            text = text[min(offset, total_chars):end]
            meta['offset'] = offset
            meta['limit'] = limit
            meta['chars_total'] = total_chars
            meta['next_offset'] = end if end < total_chars else None
        truncated = False
        if len(text) > max_chars:
            text = text[:max_chars]
            truncated = True
            meta['truncated'] = True
            meta['chars_total_est'] = None
        meta['file'] = rp
        meta['bytes'] = os.path.getsize(rp)
        meta['chars_given'] = len(text)
        meta['note'] = ('已按 max_chars=%d 截断，可调大或用 pages/sheet 分批读' % max_chars) if truncated else (
            ('分块读取 %d-%d/%d 字，续读传 offset=%d' % (offset, offset + len(text), total_chars, meta['next_offset'])) if chunked and meta.get('next_offset') else
            ('分块读取已到最后一块（全文共%d字）' % total_chars) if chunked else '完整读取')
        return ctx.send_json({'ok': True, 'data': {'kind': kind, 'meta': meta, 'text': text}})
    except ImportError as e:
        return ctx.send_json({'ok': False, 'data': {
            'error': '解析库缺失(%s)。修复：python\\python.exe -m pip install pymupdf python-docx python-pptx openpyxl（阿里云镜像）' % e}})
    except Exception as e:
        log.exception('doc_read failed')
        return ctx.send_json({'ok': False, 'data': {'error': '文档读取失败: %s' % e}})


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8')

    class _T:
        def send_json(self, o, *a, **k):
            print(json.dumps({**o, 'data': {**o.get('data', {}), 'text': (o.get('data', {}).get('text') or '')[:500]}}, ensure_ascii=False, indent=1))
    p = sys.argv[1] if len(sys.argv) > 1 else 'README.md'
    handle({'path': p}, _T())
