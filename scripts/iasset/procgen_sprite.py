# -*- coding: utf-8 -*-
"""
procgen_sprite.py - 程序化像素精灵生成器（纯本地零依赖 AI，同款思路开源项目：pixel-sprite-generator）

算法（经典 procgen，可复现）：
  1. 半边模板：在 w/2 x h 网格上按体态模板约束随机填充（身体/头部区域概率高，边缘低）
  2. 水平镜像 → 天然左右对称的像素小怪轮廓
  3. 调色板着色：按行距分带（顶部高光/中部主色/底部阴影）+ 描边
  4. NEAREST 放大锐利输出
体态模板：slime/goblin/bird/robot/critter 五种
"""
import os
import random

import numpy as np
from PIL import Image

TEMPLATES = {
    # (body_x0,body_x1, head_y0,head_y1, body_y0,body_y1) 半边网格内的概率区
    'slime':   dict(head=(0.30, 0.90, 0.05, 0.55), body=(0.15, 0.95, 0.45, 0.95), fill=0.92),
    'goblin':  dict(head=(0.25, 0.85, 0.05, 0.40), body=(0.20, 0.80, 0.40, 0.90), fill=0.85),
    'bird':    dict(head=(0.30, 0.85, 0.10, 0.45), body=(0.25, 0.75, 0.40, 0.85), fill=0.80),
    'robot':   dict(head=(0.20, 0.80, 0.05, 0.35), body=(0.15, 0.85, 0.35, 0.90), fill=0.88),
    'critter': dict(head=(0.35, 0.90, 0.10, 0.50), body=(0.20, 0.80, 0.45, 0.95), fill=0.78),
}

PALETTES = {
    'green':  ((60, 220, 120), (34, 150, 80), (18, 90, 50), (240, 250, 240)),
    'fire':   ((255, 170, 60), (230, 90, 40), (140, 40, 30), (255, 240, 210)),
    'ice':    ((120, 210, 255), (60, 140, 220), (30, 70, 150), (235, 250, 255)),
    'purple': ((190, 120, 240), (130, 70, 180), (70, 35, 110), (245, 235, 255)),
    'gold':   ((255, 220, 90), (220, 160, 50), (140, 90, 30), (255, 250, 225)),
}


def _half_mask(tpl, w, h, rng):
    """半边占据掩码：head/body 概率区内高概率填充，区内加噪声抖动"""
    m = np.zeros((h, w), dtype=bool)
    hd, bd = tpl['head'], tpl['body']
    for gy in range(h):
        ny = gy / max(1, h - 1)
        for gx in range(w):
            nx = gx / max(1, w - 1)
            p = 0.0
            if hd[0] <= nx <= hd[1] and hd[2] <= ny <= hd[3]:
                p = tpl['fill']
            if bd[0] <= nx <= bd[1] and bd[2] <= ny <= bd[3]:
                p = max(p, tpl['fill'] * 0.9)
            if p > 0 and rng.random() < p:
                m[gy, gx] = True
    # 清除悬浮孤点（无任何邻域支撑的像素）
    for gy in range(h):
        for gx in range(w):
            if m[gy, gx]:
                s = 0
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        yy, xx = gy + dy, gx + dx
                        if 0 <= yy < h and 0 <= xx < w and m[yy, xx] and not (dx == 0 and dy == 0):
                            s += 1
                if s == 0:
                    m[gy, gx] = False
    return m


def _shade(ix, iy, w, h, pal):
    """按高度分带着色：顶部高光、中部主色、底部暗色"""
    t = iy / max(1, h - 1)
    if t < 0.33:
        return pal[3] if t < 0.18 else pal[0]
    if t < 0.72:
        return pal[0] if t < 0.5 else pal[1]
    return pal[2]


def generate(kind='slime', palette='green', grid=16, scale=8, seed=None, out='sprite.png', outline=True):
    """生成对称像素精灵。seed=None 随机；同 seed 同参数必出同图（可复现）"""
    if kind not in TEMPLATES:
        raise ValueError('未知体态 %s（可选: %s）' % (kind, ','.join(TEMPLATES)))
    if palette not in PALETTES:
        raise ValueError('未知色板 %s（可选: %s）' % (palette, ','.join(PALETTES)))
    rng = random.Random(seed if seed is not None else random.randrange(1 << 30))
    tpl = TEMPLATES[kind]
    pal = PALETTES[palette]
    half_w = (grid + 1) // 2

    mask = _half_mask(tpl, half_w, grid, rng)
    # 水平镜像合成全图
    full = np.zeros((grid, grid), dtype=bool)
    for gy in range(grid):
        for gx in range(half_w):
            v = mask[gy, gx]
            full[gy, gx] = v
            full[gy, grid - 1 - gx] = v

    # 上色（含描边：与透明相邻的实体像素外圈描深色）
    img = Image.new('RGBA', (grid, grid), (0, 0, 0, 0))
    px = img.load()
    dark = tuple(max(0, c - 45) for c in pal[2]) + (255,)
    for gy in range(grid):
        for gx in range(grid):
            if full[gy, gx]:
                c = _shade(gx, gy, grid, grid, pal) + (255,)
                px[gx, gy] = c
    if outline:
        edge = []
        for gy in range(grid):
            for gx in range(grid):
                if not full[gy, gx]:
                    near = any(
                        0 <= gy + dy < grid and 0 <= gx + dx < grid and full[gy + dy, gx + dx]
                        for dy in (-1, 0, 1) for dx in (-1, 0, 1))
                    if near:
                        edge.append((gx, gy))
        for gx, gy in edge:
            px[gx, gy] = dark

    big = img.resize((grid * scale, grid * scale), Image.NEAREST)
    d = os.path.dirname(os.path.abspath(out))
    os.makedirs(d, exist_ok=True)
    big.save(out)
    return out, full.sum()


if __name__ == '__main__':
    import sys as _s
    a = _s.argv
    if len(a) >= 2:
        kw = {}
        kinds = [k for k in TEMPLATES if k in a]
        pals = [p for p in PALETTES if p in a]
        if kinds:
            kw['kind'] = kinds[0]
        if pals:
            kw['palette'] = pals[0]
        for i, x in enumerate(a):
            if x == '--seed' and i + 1 < len(a):
                kw['seed'] = int(a[i + 1])
            if x == '--out' and i + 1 < len(a):
                kw['out'] = a[i + 1]
        print('OK', generate(**kw))
    else:
        print('用法: python procgen_sprite.py slime green [--seed 7 --out sprite.png]')
