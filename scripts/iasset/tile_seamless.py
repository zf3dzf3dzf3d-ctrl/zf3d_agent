# -*- coding: utf-8 -*-
"""
tile_seamless.py - 无缝贴图（复刻 meowa tileset 线的 offset 融合法）

经典图形学做法：把图偏移半幅卷绕，接缝集中到画面中央十字带，
对十字带做高斯模糊融合 → 四边天然无缝。附 2x2 平铺预览图供肉眼验收。
"""
import os
from PIL import Image, ImageDraw, ImageFilter


def seamless(src, out, blur=3):
    im = Image.open(src).convert('RGB')
    w, h = im.size
    # 半幅偏移卷绕
    shifted = Image.new('RGB', (w, h))
    shifted.paste(im.crop((w // 2, h // 2, w, h)), (0, 0))
    shifted.paste(im.crop((0, h // 2, w // 2, h)), (w // 2, 0))
    shifted.paste(im.crop((w // 2, 0, w, h // 2)), (0, h // 2))
    shifted.paste(im.crop((0, 0, w // 2, h // 2)), (w // 2, h // 2))
    # 中央十字带模糊融合
    blurred = shifted.filter(ImageFilter.GaussianBlur(blur))
    bw = max(2, int(blur) * 4)
    mask = Image.new('L', (w, h), 0)
    dr = ImageDraw.Draw(mask)
    dr.rectangle([w // 2 - bw // 2, 0, w // 2 + bw // 2, h], fill=255)
    dr.rectangle([0, h // 2 - bw // 2, w, h // 2 + bw // 2], fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(blur))
    result = Image.composite(blurred, shifted, mask)
    d = os.path.dirname(os.path.abspath(out))
    os.makedirs(d, exist_ok=True)
    result.save(out)
    # 2x2 平铺预览
    prev = Image.new('RGB', (w * 2, h * 2))
    for x in (0, w):
        for y in (0, h):
            prev.paste(result, (x, y))
    prev.save(os.path.splitext(out)[0] + '_tile_preview.png')
    return out


if __name__ == '__main__':
    import sys as _s
    if len(_s.argv) >= 4:
        print('OK', seamless(_s.argv[2], _s.argv[3],
                             float(_s.argv[4]) if len(_s.argv) > 4 else 3))
    else:
        print('用法: python tile_seamless.py tile <in.png> <out.png> [blur]')
