# -*- coding: utf-8 -*-
"""
sprite_sheet.py - 精灵图切分与组帧（复刻 meowa sprite 输出后处理）

slice_sheet: 把横向精灵表按帧宽高切开 → frame_00.png ...
build_sheet: 把目录里的帧图按文件名自然排序合成横向精灵表
"""
import os
import re
from PIL import Image


def _natkey(s):
    return [int(t) if t.isdigit() else t.lower()
            for t in re.split(r'(\d+)', os.path.basename(s))]


def slice_sheet(src, fw, fh, out_prefix):
    """按 fw x fh 网格从左到右、从上到下切片，返回帧数"""
    im = Image.open(src)
    fw, fh = int(fw), int(fh)
    if fw <= 0 or fh <= 0 or fw > im.width or fh > im.height:
        raise ValueError('帧尺寸不合法: %dx%d vs 图 %dx%d' % (fw, fh, im.width, im.height))
    cols, rows = im.width // fw, im.height // fh
    d = os.path.dirname(os.path.abspath(out_prefix))
    os.makedirs(d, exist_ok=True)
    n = 0
    for r in range(rows):
        for c in range(cols):
            box = (c * fw, r * fh, (c + 1) * fw, (r + 1) * fh)
            frame = im.crop(box)
            # 全透明空格子跳过：alpha 上界 == 0 即整帧无任何可见像素
            if frame.mode in ('RGBA', 'LA') and frame.getextrema()[-1][1] == 0:
                continue
            frame.save('%s_%02d.png' % (out_prefix, n))
            n += 1
    return n


def build_sheet(frames_dir, out, fw=None, fh=None):
    """目录内帧图（自然排序）合成横向精灵表；帧尺寸缺省取第一帧尺寸，
    传入 fw/fh 时把每帧居中贴到统一画布。返回 (帧数, 输出路径)"""
    exts = ('.png', '.jpg', '.jpeg', '.webp', '.bmp')
    files = sorted([os.path.join(frames_dir, f) for f in os.listdir(frames_dir)
                    if f.lower().endswith(exts)], key=_natkey)
    if not files:
        raise ValueError('目录无帧图: %s' % frames_dir)
    imgs = [Image.open(f) for f in files]
    cw = int(fw) if fw else max(i.width for i in imgs)
    ch = int(fh) if fh else max(i.height for i in imgs)
    mode = 'RGBA' if any(i.mode in ('RGBA', 'LA', 'P') for i in imgs) else 'RGB'
    sheet = Image.new(mode, (cw * len(imgs), ch), (0, 0, 0, 0))
    for k, im in enumerate(imgs):
        x = (cw - im.width) // 2
        y = (ch - im.height) // 2
        sheet.paste(im, (k * cw + x, y))
    d = os.path.dirname(os.path.abspath(out))
    os.makedirs(d, exist_ok=True)
    sheet.save(out)
    return len(imgs), out


if __name__ == '__main__':
    import sys as _s
    a = _s.argv
    if len(a) >= 5 and a[1] == 'slice':
        print('OK', slice_sheet(a[2], int(a[3]), int(a[4]), a[5] if len(a) > 5 else a[2] + '_frame'))
    elif len(a) >= 4 and a[1] == 'build':
        print('OK', build_sheet(a[2], a[3]))
    else:
        print('用法: python sprite_sheet.py slice <sheet.png> <fw> <fh> [prefix] | build <dir> <out.png>')
