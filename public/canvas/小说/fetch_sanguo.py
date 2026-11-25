# -*- coding: utf-8 -*-
"""稳健下载 pg23950：Range 断点续传 + 服务端确认 + 最终完整性校验"""
import urllib.request, os, time, ssl, re

DIR = os.path.dirname(__file__)
URL = 'https://www.gutenberg.org/cache/epub/23950/pg23950.txt'
FP = os.path.join(DIR, 'sanguo_raw.txt')
TOTAL = 1863656

ctx = ssl.create_default_context(); ctx.check_hostname=False; ctx.verify_mode=ssl.CERT_NONE

for attempt in range(40):
    have = os.path.getsize(FP) if os.path.exists(FP) else 0
    if have >= TOTAL:
        break
    try:
        req = urllib.request.Request(URL, headers={'User-Agent':'Mozilla/5.0','Range':f'bytes={have}-'})
        r = urllib.request.urlopen(req, timeout=60, context=ctx)
        # 校验服务端真的从 have 开始
        cr = r.headers.get('Content-Range','')
        code = r.getcode()
        if code == 206 and cr.startswith(f'bytes {have}-'):
            mode, start = 'ab', have
        else:
            mode, start = 'wb', 0  # 服务端不支持Range，从头来
        clen = r.headers.get('Content-Length')
        expect_end = start + int(clen) if clen else TOTAL
        with open(FP, mode) as f:
            got = 0
            while True:
                c = r.read(131072)
                if not c: break
                f.write(c); got += len(c)
        print(attempt, 'start', start, 'got', got, 'size', os.path.getsize(FP))
    except Exception as e:
        print(attempt, 'ERR', type(e).__name__, str(e)[:70], 'size', os.path.getsize(FP) if os.path.exists(FP) else 0)
        time.sleep(1.5)

size = os.path.getsize(FP) if os.path.exists(FP) else 0
print('FINAL', size, '/', TOTAL, 'complete=', size >= TOTAL)
if size:
    data = open(FP,'rb').read()
    text = None
    for enc in ('utf-8','gb18030','big5'):
        try: text = data.decode(enc); print('enc', enc); break
        except Exception: pass
    if text is None: text = data.decode('utf-8','ignore')
    m = re.search(r'Title:\s*(.+)', text)
    print('title:', m.group(1).strip() if m else '?', 'len', len(text))
    # 校验尾部完整（最后一回）
    print('tail200:', text[-200:].replace('\n','|'))
