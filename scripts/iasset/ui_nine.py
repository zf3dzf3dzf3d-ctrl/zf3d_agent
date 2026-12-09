# -*- coding: utf-8 -*-
"""
ui_nine.py - UI 九宫格切片（复刻 meowa ui_output 的 9-slice 输出）

把 UI 框图按 border 边距切成 9 块：四角保真、四边可拉伸、中心可平铺。
输出 9 个 png + .9meta.json（元数据，前端/引擎可读）。
"""
import json
import os
from PIL import Image

# 9 块命名：row-major
_NAMES = ['tl', 'tc', 'tr', 'ml', 'mc', 'mr', 'bl', 'bc', 'br']


def nine_slice(src, border, outdir):
    im = Image.open(src).convert('RGBA')
    b = int(border)
    w, h = im.size
    if not (0 < b * 2 < min(w, h)):
        raise ValueError('border=%d 不合法（需 0 < 2*border < min(%d,%d)）' % (b, w, h))
    os.makedirs(outdir, exist_ok=True)
    xs = [(0, b), (b, w - b), (w - b, w)]
    ys = [(0, b), (b, h - b), (h - b, h)]
    k = 0
    for y0, y1 in ys:
        for x0, x1 in xs:
            im.crop((x0, y0, x1, y1)).save(os.path.join(outdir, '%s.png' % _NAMES[k]))
            k += 1
    meta = {
        'source': os.path.basename(src), 'size': [w, h], 'border': b,
        'slices': {n: '%s.png' % n for n in _NAMES},
        'stretch': {'top': 'tc', 'bottom': 'bc', 'left': 'ml', 'right': 'mr'},
        'center': 'mc',
    }
    with open(os.path.join(outdir, '.9meta.json'), 'w', encoding='utf-8') as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    return outdir


if __name__ == '__main__':
    import sys as _s
    if len(_s.argv) >= 4:
        print('OK', nine_slice(_s.argv[2], int(_s.argv[3]),
                               _s.argv[4] if len(_s.argv) > 4 else _s.argv[2] + '_nine'))
    else:
        print('用法: python ui_nine.py nine <in.png> <border> [outdir]')
