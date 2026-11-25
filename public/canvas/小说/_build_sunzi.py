# -*- coding: utf-8 -*-
import json, os, re, time, io, sys
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
# 数据源动态推导： novels_local 在本目录上级的项目根 server\data\ 下（6.0.0 时代写死旧盘路径已废除）；
# 找不到时提示到 6.x 老目录拷贝 novels_local 数据包
base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))  # 项目根（本脚本在 public\canvas\小说\ 下，向上 4 级）
if not os.path.isdir(os.path.join(base, 'server', 'data', 'novels_local')):
    print('[提示] 未找到 %s ，请从旧版本目录拷贝 novels_local 数据包后再运行' % os.path.join(base, 'server', 'data', 'novels_local'))
    sys.exit(1)
txt = open(os.path.join(base, 'server', 'data', 'novels_local', '孙子兵法', 'full.txt'), encoding='utf-8', errors='ignore').read()
i = txt.find('始計')
if i < 0:
    i = 3000
end = txt.rfind('***')
body = txt[i:end if end > i else len(txt)]
parts = re.split(r'\n(?=\s*[\u4e00-\u9fff]{1,4}篇第?[一二三四五六七八九十]?\s*\n)', body)
if len(parts) < 3:  # 兜底：按常见篇名切
    parts = re.split(r'\n(?=(?:始計|作戰|謀攻|軍形|兵勢|實虛|軍爭|九變|行軍|地形|九地|火攻|用間))', body)
chs = []
for p in parts:
    t = p.strip()
    if len(t) > 50:
        first = t.split('\n')[0].strip()[:20]
        chs.append({'title': first or ('第' + str(len(chs) + 1) + '篇'), 'content': t})
print('chapters:', len(chs))
book = {'title': '孙子兵法', 'author': '孙武', 'genre': '古典',
        'description': '春秋兵圣孙武十三篇，公版全本。百世兵家之师。',
        'chapters': chs, 'created_at': int(time.time() * 1000), 'updated_at': int(time.time() * 1000)}
books_dir = os.path.join(base, 'public', 'canvas', '小说', 'books')
os.makedirs(books_dir, exist_ok=True)
json.dump(book, open(os.path.join(books_dir, 'sunzi.novel.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
idx = os.path.join(base, 'public', 'canvas', '小说', 'index.json')
data = json.load(open(idx, encoding='utf-8-sig'))
bl = [b for b in (data.get('books') or []) if b.get('file') != 'sunzi.novel.json']
bl.append({'title': '孙子兵法', 'file': 'sunzi.novel.json', 'genre': '古典', 'chapters': len(chs),
           'date': '公版', 'updated_at': int(time.time() * 1000)})
data['books'] = bl
json.dump(data, open(idx, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('OK')
