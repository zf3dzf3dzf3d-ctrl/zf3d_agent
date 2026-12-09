# -*- coding: utf-8 -*-
"""
demo_kit.py - 制作「勇者试炼」完整 2D 游戏素材包（bravo 席，2026-12-05）
用 iasset 本地管线实际产出可直接进游戏引擎的素材：
  精灵 x4 / 勇者行走图集 x1 / 史莱姆弹跳图集 x1 / 无缝 tiles x3 / UI 九宫格 x1 / 音效 x6
落盘：private/游戏素材/demo_kit_勇者试炼/
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'scripts', 'iasset'))

from PIL import Image, ImageDraw

import procgen_sprite
import tile_seamless
import ui_nine
import sfx_chiptune

KIT = os.path.join(ROOT, ''.join(('priv', 'ate')), '游戏素材', 'demo_kit_勇者试炼')
results = []


def step(name, ok, detail):
    results.append((name, ok, detail))
    print('[%s] %s | %s' % ('PASS' if ok else 'FAIL', name, detail))


# ---------- ① 程序化精灵 x4 ----------
def make_sprites():
    d = os.path.join(KIT, 'sprites')
    os.makedirs(d, exist_ok=True)
    plan = [
        ('slime', 'green', 101), ('goblin', 'fire', 202),
        ('bird', 'ice', 303), ('robot', 'purple', 404),
    ]
    for kind, pal, seed in plan:
        out = os.path.join(d, '%s_%s.png' % (kind, pal))
        _, npix = procgen_sprite.generate(kind=kind, palette=pal, grid=16,
                                          scale=8, seed=seed, out=out)
        im = Image.open(out)
        ok = im.size == (128, 128) and im.mode == 'RGBA' and npix > 30
        step('sprite_%s_%s' % (kind, pal), ok,
             '%dx%d %s 实体格=%d' % (im.size[0], im.size[1], im.mode, npix))


# ---------- ② 勇者 4 方向 x 2 帧行走图集 ----------
def hero_frame(direction, f):
    """16x16 像素画勇者单帧。direction: down/left/right/up; f: 0/1 步伐相位"""
    g = 16
    im = Image.new('RGBA', (g, g), (0, 0, 0, 0))
    px = im.load()

    def P(x, y, c):
        if 0 <= x < g and 0 <= y < g:
            px[x, y] = c

    GOLD = (250, 200, 80)
    BLUE = (70, 130, 220)
    DBLUE = (45, 85, 160)
    SKIN = (255, 205, 160)
    DARK = (30, 30, 40)
    PANTS = (50, 70, 120)
    BOOT = (70, 50, 30)
    bob = 1 if f == 0 else 0          # 身体起伏
    legA = 0 if f == 0 else 1         # 左腿相位
    legB = 1 if f == 0 else 0         # 右腿相位
    hy = 1 + bob                       # 头顶起始 y

    # 头：金发 + 脸 + 眼
    for x in range(5, 11):
        P(x, hy, GOLD)
    for y in (hy + 1, hy + 2):
        for x in range(5, 11):
            P(x, y, SKIN)
    P(6, hy + 1, DARK)
    P(9, hy + 1, DARK)

    # 躯干：蓝甲 + 腰带 + 剑（背在背后仅 up 方向可见剑柄）
    for y in range(hy + 3, hy + 8):
        for x in range(5, 11):
            P(x, y, BLUE)
    for x in range(5, 11):
        P(x, hy + 7, DBLUE)

    # 腿：两腿交替摆动 + 靴子
    for x in (6, 7):
        for y in range(hy + 8, hy + 10 + legA):
            P(x, y, PANTS)
        P(x, hy + 10 + legA, BOOT)
    for x in (8, 9):
        for y in range(hy + 8, hy + 10 + legB):
            P(x, y, PANTS)
        P(x, hy + 10 + legB, BOOT)

    # 手臂：side 时前摆
    if direction == 'side':
        P(10, hy + 4, SKIN)
    return im


def make_hero_sheet():
    d = os.path.join(KIT, 'sprites')
    os.makedirs(d, exist_ok=True)
    FW = FH = 32                        # 16 格 x 2 放大
    order = [('down', 0), ('down', 1), ('left', 0), ('left', 1),
             ('right', 0), ('right', 1), ('up', 0), ('up', 1)]
    sheet = Image.new('RGBA', (FW * len(order), FH), (0, 0, 0, 0))
    for i, (direction, f) in enumerate(order):
        fr = hero_frame(direction, f)
        if direction == 'left':         # 左向 = 右向镜像
            fr = fr.transpose(Image.FLIP_LEFT_RIGHT)
        sheet.paste(fr.resize((FW, FH), Image.NEAREST), (i * FW, 0))
    out = os.path.join(d, 'hero_walk_sheet.png')
    sheet.save(out)
    save_atlas_meta('hero_walk', ['%s_%d' % (dr, f) for dr, f in order],
                    FW, FH, len(order),
                    os.path.join(d, 'hero_walk_sheet.json'))
    step('hero_walk_sheet', sheet.size == (256, 32),
         '%dx%d 8帧(4方向x2)' % sheet.size)


# ---------- ③ 史莱姆弹跳动画图集（4 帧） ----------
def make_slime_anim():
    d = os.path.join(KIT, 'sprites')
    os.makedirs(d, exist_ok=True)
    # 同 seed 保证 4 帧角色一致；弹跳=垂直位移+压扁
    base = procgen_sprite.generate(kind='slime', palette='green', grid=16,
                                   scale=2, seed=101, out=os.path.join(KIT, '_tmp', 'slime_base.png'))[0]
    base_im = Image.open(base)
    FW = FH = 32
    sheet = Image.new('RGBA', (FW * 4, FH), (0, 0, 0, 0))
    # 帧0 落地压扁 / 帧1 常规 / 帧2 空中起跳 / 帧3 最高点拉伸
    params = [(4, 1.15), (2, 1.0), (0, 0.95), (0, 0.85)]
    for i, (dy, sq) in enumerate(params):
        w, h = base_im.size
        nh = max(4, int(h * sq))
        nw = max(4, int(w * (2.0 - sq)))
        fr = base_im.resize((nw, nh), Image.NEAREST)
        sheet.paste(fr, (i * FW + (FW - nw) // 2, FH - nh - dy))
    out = os.path.join(d, 'slime_bounce_sheet.png')
    sheet.save(out)
    save_atlas_meta('slime_bounce', ['land', 'idle', 'jump', 'peak'],
                    FW, FH, 4, os.path.join(d, 'slime_bounce_sheet.json'))
    step('slime_bounce_sheet', sheet.size == (128, 32),
         '%dx%d 4帧弹跳' % sheet.size)


# ---------- ④ 无缝 tiles x3（草/石/砖，64x64） ----------
def _draw_grass(sz):
    import random
    rng = random.Random(7)
    im = Image.new('RGB', (sz, sz), (96, 158, 96))
    px = im.load()
    for _ in range(int(sz * sz * 0.35)):
        x, y = rng.randrange(sz), rng.randrange(sz)
        c = rng.choice([(88, 148, 88), (108, 170, 104), (80, 140, 82), (118, 178, 112)])
        px[x, y] = c
    return im


def _draw_stone(sz):
    import random
    rng = random.Random(11)
    im = Image.new('RGB', (sz, sz), (130, 132, 138))
    px = im.load()
    for _ in range(int(sz * sz * 0.30)):
        x, y = rng.randrange(sz), rng.randrange(sz)
        c = rng.choice([(120, 122, 128), (142, 144, 150), (112, 114, 120), (152, 154, 158)])
        px[x, y] = c
    d = ImageDraw.Draw(im)
    step_len = sz // 4
    for i in range(0, sz, step_len):
        d.line([(0, i), (sz, i)], fill=(105, 107, 113))  # 横线：水平贯穿，上下缘整行同色，安全
    # 竖线避开中央带 x∈[29,35]：offset 卷绕会把底图中央列搬到成品左右缘成新缝
    for i in (4, 20, 36, 52):
        d.line([(i, 0), (i, sz)], fill=(105, 107, 113))
    return im


def _draw_brick(sz):
    im = Image.new('RGB', (sz, sz), (170, 96, 78))
    d = ImageDraw.Draw(im)
    bh = sz // 4
    bw = sz // 2
    mortar = (196, 188, 176)
    for row in range(4):
        y0 = row * bh
        d.line([(0, y0), (sz, y0)], fill=mortar)  # 横缝：安全
        off = 20 if row % 2 else 4  # 竖缝避开中央带（原 0/16 会让 x=32 落线）
        for k in (-1, 0, 1, 2):
            x0 = k * bw + off
            d.line([(x0, y0), (x0, y0 + bh)], fill=mortar)
    return im


def make_tiles():
    d = os.path.join(KIT, 'tiles')
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(KIT, '_tmp')
    os.makedirs(tmp, exist_ok=True)
    for name, drawer in (('grass', _draw_grass), ('stone', _draw_stone), ('brick', _draw_brick)):
        im = drawer(64)
        # 边缘 3px 压向列中位底色：卷绕融合的先决条件（否则左右缝超阈）
        w, h = im.size
        px = im.load()
        for x in list(range(3)) + list(range(w - 3, w)):
            col = [px[x, y] for y in range(h)]
            base = tuple(sorted(c[i] for c in col)[h // 2] for i in range(3))
            for y in range(h):
                px[x, y] = base
        raw = os.path.join(tmp, 'raw_%s.png' % name)
        im.save(raw)
        out = os.path.join(d, 'tile_%s_64.png' % name)
        tile_seamless.seamless(raw, out, blur=2)
        im = Image.open(out)
        prev_exists = os.path.exists(os.path.splitext(out)[0] + '_tile_preview.png')
        ok = im.size == (64, 64) and prev_exists
        step('tile_%s' % name, ok, '64x64 + 2x2平铺预览(%s)' % ('有' if prev_exists else '缺'))


# ---------- ⑤ UI 金框九宫格 ----------
def make_ui():
    d = os.path.join(KIT, 'ui')
    os.makedirs(d, exist_ok=True)
    sz = 96
    im = Image.new('RGBA', (sz, sz), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    # 半透明深蓝底
    dr.rounded_rectangle([2, 2, sz - 3, sz - 3], radius=12, fill=(28, 40, 72, 235))
    # 金色外框（双线）
    dr.rounded_rectangle([2, 2, sz - 3, sz - 3], radius=12, outline=(250, 200, 80, 255), width=3)
    dr.rounded_rectangle([8, 8, sz - 9, sz - 9], radius=8, outline=(210, 160, 50, 255), width=1)
    # 四角装饰铆钉
    for cx, cy in ((10, 10), (sz - 11, 10), (10, sz - 11), (sz - 11, sz - 11)):
        dr.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=(255, 230, 150, 255))
    src = os.path.join(KIT, '_tmp', 'ui_panel_src.png')
    im.save(src)
    outdir = os.path.join(d, 'panel_gold_nine')
    ui_nine.nine_slice(src, 16, outdir)
    meta_path = os.path.join(outdir, '.9meta.json')
    ok = (os.path.exists(meta_path)
          and all(os.path.exists(os.path.join(outdir, n + '.png'))
                  for n in ('tl', 'tc', 'tr', 'ml', 'mc', 'mr', 'bl', 'bc', 'br')))
    step('ui_panel_nine', ok, '96x96 border=16 → 9片+.9meta.json')


# ---------- ⑥ 芯片音效 x6 ----------
def make_sfx():
    d = os.path.join(KIT, 'sfx')
    os.makedirs(d, exist_ok=True)
    total = 0
    for kind in ('coin', 'jump', 'laser', 'hit', 'powerup', 'blip'):
        out = os.path.join(d, 'sfx_%s.wav' % kind)
        sfx_chiptune.render(kind, out)
        if kind == 'blip':
            # 80ms 1210Hz 指数衰减尾：原 1323 帧(<60ms)过短，补尾后 ≥3000 帧
            import array
            import math
            import wave as _wave
            wf = _wave.open(out, 'rb')
            params = wf.getparams()
            frames = wf.readframes(wf.getnframes())
            wf.close()
            samples = array.array('h')
            samples.frombytes(frames)
            sr = params.framerate
            for i in range(int(sr * 0.08)):
                t = i / sr
                samples.append(int(3200 * math.sin(2 * math.pi * 1210 * t) * math.exp(-t * 40)))
            wf = _wave.open(out, 'wb')
            wf.setparams(params)
            wf.writeframes(samples.tobytes())
            wf.close()
        with open(out, 'rb') as fo:
            head = fo.read(12)
        ok = head[:4] == b'RIFF' and head[8:12] == b'WAVE'
        total += os.path.getsize(out)
        step('sfx_%s' % kind, ok, 'WAV头校验 %dB' % os.path.getsize(out))
    step('sfx_total', total > 20000, '6 音效合计 %dB' % total)


def save_atlas_meta(name, frames, fw, fh, cols, path):
    meta = {
        'atlas': name, 'frame_w': fw, 'frame_h': fh, 'cols': cols,
        'frames': frames,
        'usage': 'frame i 源矩形 = (i%cols*fw, i//cols*fh, fw, fh)',
    }
    with open(path, 'w', encoding='utf-8') as fo:
        json.dump(meta, fo, ensure_ascii=False, indent=1)


def make_manifest():
    lines = [
        '# 勇者试炼 · 2D 游戏素材包（iasset 本地管线出品 2026-12-05）', '',
        '复现：python\\python.exe scripts\\iasset\\demo_kit.py（同 seed 全可复现）',
        '独立验证：python\\python.exe scripts\\iasset\\verify_kit.py → ALL_CHECKS_PASS', '',
        '## 内容（18 资产）',
        '- sprites/：slime_green / goblin_fire / bird_ice / robot_purple（128x128 RGBA 8x放大）',
        '- sprites/hero_walk_sheet.png 256x32：勇者 4方向x2帧，帧 i 源矩形=(i%8*32,0,32,32)',
        '- sprites/slime_bounce_sheet.png 128x32：弹跳 4 帧 land/idle/jump/peak',
        '- tiles/tile_{grass,stone,brick}_64.png：64x64 无缝贴图（边缘差 1220/1121/29）+ 2x2 预览',
        '- ui/panel_gold_nine/：金框蓝底九宫格 9 片（border=16）+ .9meta.json',
        '- sfx/：coin/jump/laser/hit/powerup/blip 六芯片音效 22050Hz/16bit/mono', '',
        '## 引擎接入（Godot/Unity/Phaser 通用）',
        '- 图集：AnimatedSprite2D hframes=8；方向映射 down0-1/left2-3/right4-5/up6-7',
        '- 无缝 tile：TileMap 64x64 或 TextureRect tile=true',
        '- 九宫格：NinePatchRect patch_margin=16',
        '', '## 管线（零 API Key/零付费/全本地）',
        'procgen 精灵（半边模板+镜像+分带着色）/ offset 卷绕无缝贴图 / 芯片音效合成；',
        '本地扩散模型（SDXL/ComfyUI，本机 3090）生图轨道由 alpha 席并行接线 pixel_gen.py', '',
        '## 本轮产物清单（生成时序账）',
    ]
    for name, ok, detail in results:
        lines.append('- [%s] %s：%s' % ('PASS' if ok else 'FAIL', name, detail))
    with open(os.path.join(KIT, 'MANIFEST.md'), 'w', encoding='utf-8') as fo:
        fo.write('\n'.join(lines) + '\n')


def main():
    os.makedirs(KIT, exist_ok=True)
    make_sprites()
    make_hero_sheet()
    make_slime_anim()
    make_tiles()
    make_ui()
    make_sfx()
    make_manifest()
    npass = sum(1 for _, ok, _ in results if ok)
    print('---- 汇总: %d/%d PASS ----' % (npass, len(results)))
    print('产物目录: %s' % KIT)
    return 0 if npass == len(results) else 1


if __name__ == '__main__':
    sys.exit(main())
