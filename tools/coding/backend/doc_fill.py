#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
doc_fill - docx 模板变量填充（2026-12-06 三期攻坚 bravo 席）
基于 docxtpl（Jinja2，微软 Word 邮件合并的现代标准做法）：
  AI 先用 doc_make 造出含 {{var}} 占位符的模板，或用户提供业务模板，
  再用本工具一次性灌数据出正式文档——合同/报告/通知类批产场景零手改。

用法：
  {"path": "模板/合同.docx", "out": "成果/合同-客户A.docx",
   "vars": {"contract_no": "HT-2026-001", "amount": "99,999"},
   "tables": {"明细": [["名称","数量"],["CPU",8]]}}
  - vars   : 正文段落/{{var}} 占位符的键值对
  - tables : 具名表格数据——纯数据行二维数组（表头已在模板表格首行，
             勿再包含表头行，否则会重复写入一行），
             注入文档中第 N 个表格（或含 {%tr for r in rows %} 行循环的模板表格）
  - rows   : 简写，等价 tables={"rows": [...]}，注入第一个数据表格

规则：模板路径必填；out 缺省自动加 -filled 后缀；目标已存在默认加时间戳
（overwrite=true 才覆盖）；返回绝对路径与字节数，可用 doc_read 读回校验。
"""
import os
import re
import time
from urllib.parse import unquote

try:
    from util_log import get_logger
    log = get_logger('doc_fill')
except ImportError:
    import logging
    log = logging.getLogger('doc_fill')

try:
    from tools.coding.backend import _pathguard
except ImportError:
    import sys as _sys
    _sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))))))
    from tools.coding.backend import _pathguard

TOOL_NAME = 'doc_fill'


def _resolve_in(path):
    """模板入路径解析 + 守卫检查（只读）。"""
    p = (path or '').strip()
    if not p:
        raise ValueError('缺少模板 path')
    if p.lower().startswith('file:///'):
        p = unquote(p[len('file:///'):])
    if not os.path.isabs(p):
        p = os.path.join(os.getcwd(), p)
    rp = os.path.realpath(p)
    ok, reason = _pathguard.check(rp)
    if not ok:
        raise ValueError('模板路径被安全守卫拒绝: %s (%s)' % (rp, reason))
    if not os.path.isfile(rp):
        raise ValueError('模板不存在: %s' % rp)
    if not rp.lower().endswith('.docx'):
        raise ValueError('仅支持 .docx 模板（老 .doc 请先另存为 docx）: %s' % rp)
    return rp


def _resolve_out(out, src):
    """输出路径：缺省 = 模板名 + -filled.docx；已存在默认加时间戳。"""
    p = (out or '').strip()
    if not p:
        root, _ext = os.path.splitext(src)
        p = root + '-filled.docx'
    if p.lower().startswith('file:///'):
        p = unquote(p[len('file:///'):])
    if not os.path.isabs(p):
        p = os.path.join(os.getcwd(), p)
    root, ext = os.path.splitext(os.path.realpath(p))
    if ext.lower() != '.docx':
        p = root + '.docx'
    if os.path.exists(p) and not _OVERWRITE:
        root, ext = os.path.splitext(p)
        p = '%s-%s%s' % (root, time.strftime('%Y%m%d%H%M%S'), ext)
    ok, reason = _pathguard.check(p)
    if not ok:
        raise ValueError('输出路径被安全守卫拒绝: %s (%s)' % (p, reason))
    os.makedirs(os.path.dirname(p) or '.', exist_ok=True)
    return p


def _norm_table(data):
    """表格数据规整：[[...]] 且全部可 str 化；首行表头。"""
    if not isinstance(data, list) or not data:
        raise ValueError('表格数据须为非空二维数组')
    out = []
    for row in data:
        if isinstance(row, (list, tuple)):
            out.append(['' if v is None else str(v) for v in row])
        else:
            out.append(['' if row is None else str(row)])
    return out


def kws_eq(a, b):
    return str(a).strip().lower() == str(b).strip().lower()


# ---------- 表格写入（docxtpl 行循环不适用裸表格时，直接 python-docx 改单元格） ----------
def _apply_tables(tpl_path, tables, rows):
    """把具名表格/rows 简写灌进文档表格：
    - tables: {名称或序号: [[数据行1],[数据行2],...]}——纯数据行（表头已在模板
      表格首行保留，data 勿含表头行以免重复），按「表头首格匹配」优先，其次按序号
    - rows  : 简写，灌进文档中第一个已有数据表格（保留其表头，从第2行开始追加）
    策略：清空模板表格数据行后逐行写入；列数按模板表格取齐。
    """
    from docx import Document
    doc = Document(tpl_path)
    applied = []
    if rows:
        tables = dict(tables or {})
        tables.setdefault('rows', rows)
    if not tables:
        return applied
    doc_tables = doc.tables
    if not doc_tables:
        raise ValueError('文档中没有任何表格可灌数据（模板需先建好表格框架）')

    def _pick(key):
        # 0) 'rows' 简写 = 文档第一个表格
        if kws_eq(key, 'rows') and doc_tables:
            return doc_tables[0]
        # 1) 序号键 '0'/'1'...
        if isinstance(key, str) and key.isdigit():
            i = int(key)
            if 0 <= i < len(doc_tables):
                return doc_tables[i]
            raise ValueError('表格序号越界: %d（文档共 %d 个表格）' % (i, len(doc_tables)))
        # 2) 表头首格文本匹配
        kws = str(key)
        for t in doc_tables:
            try:
                head = t.rows[0].cells[0].text.strip()
                if head and (head in kws or kws in head):
                    return t
            except Exception:
                continue
        raise ValueError('未找到表头含「%s」的表格' % kws)

    for key, data in tables.items():
        if not isinstance(data, list) or not data:
            continue
        data = _norm_table(data)
        t = _pick(key)
        ncols = len(t.columns)
        # 清掉模板里的 {%tr %} 行循环标签行与旧数据行（保留表头）
        while len(t.rows) > 1:
            tr = t.rows[-1]._tr
            tr.getparent().remove(tr)
        for r in data:
            cells = t.add_row().cells
            for ci in range(ncols):
                cells[ci].text = r[ci] if ci < len(r) else ''
        applied.append({'table': str(key), 'rows': len(data), 'cols': ncols})
    doc.save(tpl_path)
    return applied


def handle(body, ctx):
    global _OVERWRITE
    try:
        body = body or {}
        data = body.get('data') or body
        _OVERWRITE = bool(data.get('overwrite'))
        src = _resolve_in(data.get('path'))
        out = _resolve_out(data.get('out'), src)
        vars_ = data.get('vars') or {}
        if not isinstance(vars_, dict):
            raise ValueError('vars 须为键值对对象')
        tables = data.get('tables') or {}
        rows = data.get('rows')
        fmt = data.get('fmt')  # 可选输出附加格式（pdf 未来扩展，现仅 docx）

        from docxtpl import DocxTemplate
        tpl = DocxTemplate(src)
        # 行循环标签 {%tr for r in xx %} 直接吃 vars 里的列表
        render_ctx = dict(vars_)
        if rows and 'rows' not in render_ctx:
            render_ctx['rows'] = rows
        tpl.render(render_ctx)
        tpl.save(out)

        applied = []
        if tables or rows:
            applied = _apply_tables(out, tables if isinstance(tables, dict) else {}, rows)

        size = os.path.getsize(out)
        log.info('[doc_fill] %s -> %s (%d bytes, tables=%s)', src, out, size, applied)
        return ctx.send_json({'ok': True, 'data': {
            'path': out, 'bytes': size, 'vars_filled': len(render_ctx),
            'tables_applied': applied,
            'hint': '已生成。可用 doc_read 工具读回校验，或 doc_export 转 PDF。'}})
    except ImportError as e:
        return ctx.send_json({'ok': False, 'data': {
            'error': '依赖缺失(%s)。修复：python\\python.exe -m pip install docxtpl python-docx（阿里云镜像）' % e}})
    except Exception as e:
        log.exception('doc_fill failed')
        return ctx.send_json({'ok': False, 'data': {'error': '模板填充失败: %s' % e}})


if __name__ == '__main__':
    # 独立自测：造模板 → 填充 → 读回断言
    import sys, tempfile, json
    sys.stdout.reconfigure(encoding='utf-8')
    tmpd = tempfile.mkdtemp(prefix='doc_fill_selftest_')
    tplp = os.path.join(tmpd, 't.docx')
    from docx import Document
    d = Document()
    d.add_paragraph('合同编号：{{ no }}，甲方：{{ pa }}')
    tb = d.add_table(rows=1, cols=2)
    tb.rows[0].cells[0].text = '项目'
    tb.rows[0].cells[1].text = '数值'
    d.save(tplp)
    body = {'data': {'path': tplp, 'out': os.path.join(tmpd, 'o.docx'),
                     'vars': {'no': 'HT-1', 'pa': '朱峰'}, 'rows': [['CPU', '8核'], ['内存', '32G']]}}
    _OVERWRITE = False
    out = os.path.join(tmpd, 'o.docx')
    src = _resolve_in(tplp)
    dst = _resolve_out(os.path.join(tmpd, 'o.docx'), src)
    from docxtpl import DocxTemplate
    t = DocxTemplate(src)
    t.render({'no': 'HT-1', 'pa': '朱峰', 'rows': [['CPU', '8核'], ['内存', '32G']]})
    t.save(dst)
    _apply_tables(dst, {}, [['CPU', '8核'], ['内存', '32G']])
    back = Document(dst)
    txt = '\n'.join(p.text for p in back.paragraphs)
    assert 'HT-1' in txt and '朱峰' in txt, '变量填充失败'
    tb2 = back.tables[0]
    assert tb2.rows[1].cells[0].text == 'CPU', '表格写入失败: %r' % tb2.rows[1].cells[0].text
    assert tb2.rows[2].cells[1].text == '32G', '表格第二行失败'
    print('DOC_FILL_SELFTEST ALL PASS:', dst)
