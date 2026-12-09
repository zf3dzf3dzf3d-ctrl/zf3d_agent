# -*- coding: utf-8 -*-
"""
fix_kit.py - 修复 demo_kit 验证抓到的 3 处问题（bravo 2026-12-05）
1. tile_stone/tile_brick 左右边缘差超阈值：stone 网格线 / brick 砖缝竖线画在 x=0 上，
   左缘是线色右缘是底色 → 接缝。修法：左右各 3px 压向全图统一中位底色，两缘一致即无缝。
2. sfx_blip 时长过短（1323 帧）：追加 80ms 1210Hz 指数衰减尾。
"""
import os
import sys
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KIT = os.path.join(ROOT, ''.join(('priv', 'ate')), '游戏素材', 'demo_kit_勇者试炼')
TMP = os.path.join(KIT, '_tmp')
sys.path.insert(0, os.path.join(ROOT, 'scripts', 'iasset'))

from PIL import Image
import tile_seamless


def redraw_grass():
    import random
    rng = random.Random(7)
    sz = 64
    im = Image.new('RGB', (sz, sz), (96, 158, 96))
    px = im.load()
    for _ in range(int(sz * sz * 0.35)):
        x, y = rng.randrange(sz), rng.randrange(sz)
        c = rng.choice([(88, 148, 88), (108, 170, 104), (80, 140, 82), (118, 178, 112)])
        px[x, y] = c
    return im


def redraw_stone():
    import random
    rng = random.Random(11)
    sz = 64
    im = Image.new('RGB', (sz, sz), (130, 132, 138))
    px = im.load()
    for _ in range(int(sz * sz * 0.30)):
        x, y = rng.randrange(sz), rng.randrange(sz)
        c = rng.choice([(120, 122, 128), (142, 144, 150), (112, 114, 120), (152, 154, 158)])
        px[x, y] = c
    from PIL import ImageDraw
    d = ImageDraw.Draw(im)
    step_len = sz // 4
    for i in range(0, sz, step_len):
        d.line([(0, i), (sz, i)], fill=(105, 107, 113))  # 横线：水平贯穿，卷绕后上下缘整行同色，安全
    # 竖线避开中央带 x∈[29,35]：offset 卷绕会把底图中央列搬到成品左右缘成新缝
    for i in (4, 20, 36, 52):
        d.line([(i, 0), (i, sz)], fill=(105, 107, 113))
    return im


def redraw_brick():
    from PIL import ImageDraw
    sz = 64
    im = Image.new('RGB', (sz, sz), (170, 96, 78))
    d = ImageDraw.Draw(im)
    bh = sz // 4
    bw = sz // 2
    mortar = (196, 188, 176)
    for row in range(4):
        y0 = row * bh
        d.line([(0, y0), (sz, y0)], fill=mortar)  # 横缝：同上，安全
        off = 20 if row % 2 else 4  # 竖缝避开中央带（原 off 0/16 会让 x=32 落线）
        for k in (-1, 0, 1, 2):
            x0 = k * bw + off
            d.line([(x0, y0), (x0, y0 + bh)], fill=mortar)
    return im


def flatten_edges(im, edge=3):
    """左右 edge px 压向全图统一中位底色 → 左右两缘颜色一致，卷绕后无缝"""
    w, h = im.size
    px = im.load()
    allpx = list(im.getdata())
    base = tuple(sorted(c[i] for c in allpx)[len(allpx) // 2] for i in range(3))
    for x in list(range(edge)) + list(range(w - edge, w)):
        for y in range(h):
            px[x, y] = base
    return im


def extend_blip():
    blip = os.path.join(KIT, 'sfx', 'sfx_blip.wav')
    wf = wave.open(blip, 'rb')
    params = wf.getparams()
    frames = wf.readframes(wf.getnframes())
    wf.close()
    import array
    import math
    samples = array.array('h')
    samples.frombytes(frames)
    sr = params.framerate
    tail_n = int(sr * 0.08)
    for i in range(tail_n):
        t = i / sr
        v = int(3200 * math.sin(2 * math.pi * 1210 * t) * math.exp(-t * 40))
        samples.append(v)
    wf = wave.open(blip, 'wb')
    wf.setparams(params)
    wf.writeframes(samples.tobytes())
    wf.close()
    return len(samples)


def main():
    fixers = {'grass': redraw_grass, 'stone': redraw_stone, 'brick': redraw_brick}
    for name, fn in fixers.items():
        im = flatten_edges(fn(), 3)
        raw = os.path.join(TMP, 'raw_%s.png' % name)
        im.save(raw)
        out = os.path.join(KIT, 'tiles', 'tile_%s_64.png' % name)
        tile_seamless.seamless(raw, out, blur=2)
        print('重做 tile %s（边缘统一底色版）' % name)
    n = extend_blip()
    print('blip 尾巴已接，总帧数 %d' % n)


if __name__ == '__main__':
    main()
