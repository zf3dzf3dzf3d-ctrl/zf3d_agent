# -*- coding: utf-8 -*-
"""
pixel_gen.py - 生图（pollinations 免费源）+ 像素化（量化降采样，复刻 meowa pixel 线后处理）

生图：https://image.pollinations.ai/prompt/{prompt}?w=&h=&seed=&nologo=true
像素化：LANCZOS 缩小 → 中位切色板量化 → NEAREST 放大（锐利像素边）
"""
import os
import time
import urllib.request
import urllib.parse

from PIL import Image

_UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
       '(KHTML, like Gecko) Chrome/126.0 Safari/537.36')


def generate_image(prompt, w=768, h=768, seed=0, out='gen.png', timeout=120):
    """调用 pollinations 免费生图，成功返回 (路径, 字节数)，失败抛最后一次异常"""
    q = urllib.parse.quote(prompt)
    url = ('https://image.pollinations.ai/prompt/%s?width=%d&height=%d&seed=%d&nologo=true'
           % (q, w, h, seed))
    req = urllib.request.Request(url, headers={'User-Agent': _UA})
    last = None
    for attempt in (1, 2):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = r.read()
            if len(data) < 1000:
                raise RuntimeError('响应过小(%d bytes)，疑似错误页' % len(data))
            d = os.path.dirname(os.path.abspath(out))
            os.makedirs(d, exist_ok=True)
            with open(out, 'wb') as f:
                f.write(data)
            return out, len(data)
        except Exception as e:
            last = e
            time.sleep(2)
    raise last


def pixelate(src, out, size=32, palette=16, scale=4):
    """像素化三步：缩小(平均) → 色板量化 → 最近邻放大。复刻 meowa pixel_downscale 后处理"""
    im = Image.open(src).convert('RGB')
    # 保持宽高比缩到目标网格内
    ratio = min(size / im.width, size / im.height)
    sw, sh = max(1, round(im.width * ratio)), max(1, round(im.height * ratio))
    small = im.resize((sw, sh), Image.LANCZOS)
    if palette and palette < 256:
        small = small.quantize(colors=palette, method=Image.MEDIANCUT).convert('RGB')
    big = small.resize((sw * scale, sh * scale), Image.NEAREST)
    d = os.path.dirname(os.path.abspath(out))
    os.makedirs(d, exist_ok=True)
    big.save(out)
    return out, (sw, sh)


if __name__ == '__main__':
    import sys as _s
    a = _s.argv
    if len(a) >= 4 and a[1] == 'gen':
        p, n = generate_image(a[2], out=a[3])
        print('OK', p, n)
    elif len(a) >= 4 and a[1] == 'pixelate':
        print('OK', pixelate(a[2], a[3]))
    else:
        print('用法: python pixel_gen.py gen <prompt> <out.png> | pixelate <in> <out>')
