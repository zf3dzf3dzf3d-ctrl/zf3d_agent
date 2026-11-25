# -*- coding: utf-8 -*-
"""三国演义古登堡全文 → 拆章 → sanguo.novel.json + 更新 index.json"""
import json, re, os, time

RAW = os.path.join(os.path.dirname(__file__), 'sanguo_raw.txt')
OUT_DIR = os.path.dirname(__file__)
BOOKS = os.path.join(OUT_DIR, 'books')
os.makedirs(BOOKS, exist_ok=True)

# 古登堡 pg25223 是 GBK 编码的三国演义（v1 有 BIG-5 版本，cache txt 通常 utf-8 或 big5）
raw = open(RAW, 'rb').read()
text = None
for enc in ('utf-8', 'gb18030', 'big5'):
    try:
        text = raw.decode(enc)
        print('decode ok:', enc)
        break
    except UnicodeDecodeError:
        continue
if text is None:
    text = raw.decode('utf-8', 'ignore')
    print('decode fallback ignore')

# 去 Gutenberg 头尾
s = text.find('第一回')
if s < 0:
    s = text.find('第一回')  # 兜底
    s = text.find('第一')
e = text.find('*** END')
tail = text.find('全文完')
for mark in (tail, e):
    if mark > s:
        text = text[s:mark]
        break
else:
    text = text[s:] if s >= 0 else text

# 拆章：匹配 第X回
pat = re.compile(r'^(第[一二三四五六七八九十百零两\d]{1,7}回[^\n]{0,40})$', re.M)
matches = [(m.start(), m.group(1).strip()) for m in pat.finditer(text)]
print('chapter matches:', len(matches))
if len(matches) < 10:
    # 宽松版
    pat = re.compile(r'(第[一二三四五六七八九十百零两\d]{1,7}回[^\n]{0,50})')
    matches = [(m.start(), m.group(1).strip()) for m in pat.finditer(text)]
    print('loose matches:', len(matches))

chapters = []
for i, (pos, title) in enumerate(matches):
    end = matches[i+1][0] if i+1 < len(matches) else len(text)
    body = text[pos+len(title):end].strip()
    body = re.sub(r'\n{3,}', '\n\n', body)
    if body:
        chapters.append({'title': title, 'text': body[:8000]})

book = {
    'title': '三国演义',
    'author': '罗贯中',
    'genre': '古典',
    'date': '公版·古登堡 #25223',
    'created_at': int(time.time()*1000),
    'chapters': chapters,
}
fp = os.path.join(BOOKS, 'sanguo.novel.json')
tmp = fp + '.tmp'
with open(tmp, 'w', encoding='utf-8') as f:
    json.dump(book, f, ensure_ascii=False, indent=1)
os.replace(tmp, fp)
print('chapters:', len(chapters), 'chars:', sum(len(c['text']) for c in chapters))

# 更新 index.json
idx_fp = os.path.join(OUT_DIR, 'index.json')
idx = {'books': []}
if os.path.exists(idx_fp):
    try:
        idx = json.load(open(idx_fp, encoding='utf-8'))
    except Exception:
        idx = {'books': []}
books = [b for b in idx.get('books', []) if b.get('file') != 'sanguo.novel.json']
books.insert(0, {
    'title': '三国演义',
    'file': 'sanguo.novel.json',
    'genre': '古典',
    'chapters': len(chapters),
    'date': '公版·罗贯中',
    'updated_at': int(time.time()*1000),
})
# 顺手清掉冒烟测试书
books = [b for b in books if b.get('file') != 'smoke.novel.json']
idx['books'] = books
tmp = idx_fp + '.tmp'
with open(tmp, 'w', encoding='utf-8') as f:
    json.dump(idx, f, ensure_ascii=False, indent=1)
os.replace(tmp, idx_fp)
# 删除冒烟测试书文件
smoke = os.path.join(BOOKS, 'smoke.novel.json')
if os.path.exists(smoke):
    os.remove(smoke)
    print('removed smoke')
print('index updated, books:', [b['title'] for b in books])
