# -*- coding: utf-8 -*-
"""D1/D2 验收实测（bravo 2026-12-06）：
D1 doc_make 补 PPT 生成（mode=ppt）
D2 doc_read 大文件流式分块（pptx/pdf/docx/xlsx/csv/text 的 max_chars/max_rows 截断语义）
直接调 handle()，不依赖 HTTP。"""
import os
import sys

ROOT = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0'
sys.path.insert(0, ROOT)   # 让 tools.coding.backend 以包形态可导入
sys.path.insert(0, os.path.join(ROOT, 'server'))

TD = os.path.join(ROOT, 'tmp', 'd1d2-verify')
os.makedirs(TD, exist_ok=True)
PASS = FAIL = 0


class FakeCtx(dict):
    """模拟工具调用 ctx（handle 内部调 ctx.send_json(...)）。"""
    def send_json(self, obj, *a, **k):
        self['last_json'] = obj
        return obj


CTX = FakeCtx(payload={})


def check(name, cond, extra=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('PASS', name)
    else:
        FAIL += 1
        print('FAIL', name, '|', str(extra)[:200])


# ========== D1: doc_make 造 PPT ==========
from tools.coding.backend import doc_make
ppt_path = os.path.join(TD, 'd1_out.pptx')
if os.path.exists(ppt_path):
    os.remove(ppt_path)
try:
    r = doc_make.handle({
        'fmt': 'pptx',
        'path': ppt_path,
        'slides': [
            {'title': 'D1 验收封面', 'content': ['bravo', '2026-12-06']},
            {'title': '第二页', 'content': ['要点一', '要点二', '要点三']},
        ],
    }, CTX)
    ok = os.path.isfile(ppt_path) and os.path.getsize(ppt_path) > 500
    check('D1 doc_make PPT 生成落盘', ok, (r, os.path.exists(ppt_path)))
except Exception as ee:
    check('D1 doc_make PPT 生成落盘', False, repr(ee))

# ========== D2: doc_read 读回 PPT（含 max_chars 截断） ==========
from tools.coding.backend import doc_read
r = doc_read.handle({'path': ppt_path, 'max_chars': 200}, CTX)
rj = CTX.get('last_json') or {}
data = rj.get('data') or {}
txt = str(data.get('text') or r.get('text') or '')
check('D2 doc_read 读 pptx 返回文本', len(txt) > 10, r if not txt else txt[:80])
check('D2 max_chars 截断生效(<=200+len提示)', len(txt) <= 260, len(txt))

# ========== D2: 大文本流式分块 ==========
big = os.path.join(TD, 'big.txt')
with open(big, 'w', encoding='utf-8') as f:
    f.write(('关键词行-abc\n' + '填充' * 200 + '\n') * 300)   # ~1.8MB
r = doc_read.handle({'path': big, 'offset': 0, 'limit': 5000}, CTX)
rj = CTX.get('last_json') or {}
data = rj.get('data') or {}
meta = data.get('meta') or {}
txt = str(data.get('text') or '')
check('D2 大文件流式分块(5000字符窗)', 1000 < len(txt) <= 5600, len(txt))
check('D2 next_offset 续读指针', meta.get('next_offset') == 5000, meta)
r2 = doc_read.handle({'path': big, 'offset': meta.get('next_offset') or 5000, 'limit': 5000}, CTX)
rj2 = CTX.get('last_json') or {}
data2 = (rj2.get('data') or {})
txt2 = str(data2.get('text') or '')
check('D2 offset 续读第二窗内容不同', len(txt2) > 1000 and txt2 != txt, len(txt2))

# ========== D2: xlsx/csv 截断 ==========
from openpyxl import Workbook
wb = Workbook(); ws = wb.active
for i in range(1, 5001):
    ws.cell(row=i, column=1, value='r%d' % i)
xp = os.path.join(TD, 'big.xlsx'); wb.save(xp)
r = doc_read.handle({'path': xp, 'max_rows': 100}, CTX)
rj = CTX.get('last_json') or {}
data = rj.get('data') or {}
s = str(data.get('text') or data.get('rows') or r)
check('D2 xlsx max_rows=100 生效', 'r100' in s and 'r4000' not in s, s[:120])

print('\n==== D1/D2 SUMMARY: %d passed, %d failed ====' % (PASS, FAIL))
if FAIL:
    sys.exit(1)
