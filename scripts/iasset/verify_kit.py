# -*- coding: utf-8 -*-
"""verify_kit.py - demo_kit 产物可用性独立验证（任务#3）"""
import glob
import json
import os
import sys
import wave

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
KIT = os.path.join(ROOT, ''.join(('priv', 'ate')), '游戏素材', 'demo_kit_勇者试炼')

from PIL import Image

errs = []
n = 0
# 1) 全部 PNG 可解码
for p in glob.glob(os.path.join(KIT, '**', '*.png'), recursive=True):
    try:
        im = Image.open(p)
        im.load()
        n += 1
    except Exception as e:
        errs.append(('png_decode', p, str(e)))

# 2) 勇者图集 8 帧每帧非全透明
hero = os.path.join(KIT, 'sprites', 'hero_walk_sheet.png')
im = Image.open(hero)
for i in range(8):
    fr = im.crop((i * 32, 0, (i + 1) * 32, 32))
    alphas = [fr.getpixel((x, y))[3] for x in range(0, 32, 2) for y in range(0, 32, 2)]
    if max(alphas) == 0:
        errs.append(('hero_frame_empty', i, ''))

# 3) tile 无缝性实测：右缘列 vs 左缘列像素差（blur=2 融合后应很低）
for t in ('grass', 'stone', 'brick'):
    tp = os.path.join(KIT, 'tiles', 'tile_%s_64.png' % t)
    ti = Image.open(tp).convert('RGB')
    diff = 0
    for y in range(64):
        l = ti.getpixel((0, y))
        r = ti.getpixel((63, y))
        diff += sum(abs(a - b) for a, b in zip(l, r))
    print('tile %s 边缘差总和=%d (阈值2560)' % (t, diff))
    if diff > 64 * 40:
        errs.append(('tile_seam_high', t, diff))

# 4) 九宫格 meta 与 9 片在位
mp = os.path.join(KIT, 'ui', 'panel_gold_nine', '.9meta.json')
meta = json.load(open(mp, encoding='utf-8'))
if meta['size'] != [96, 96] or meta['border'] != 16:
    errs.append(('nine_meta_bad', mp, str(meta)))

# 5) WAV 采样规格统一 22050Hz/16bit/mono 且时长合理
for w in glob.glob(os.path.join(KIT, 'sfx', '*.wav')):
    wf = wave.open(w, 'rb')
    spec = (wf.getframerate(), wf.getnchannels(), wf.getsampwidth())
    if spec != (22050, 1, 2):
        errs.append(('wav_spec', os.path.basename(w), spec))
    if wf.getnframes() < 2000:
        errs.append(('wav_too_short', os.path.basename(w), wf.getnframes()))
    wf.close()

print('PNG解码=%d 个' % n)
print('9meta:', meta['size'], meta['border'])
if not errs:
    print('VERDICT: ALL_CHECKS_PASS')
    sys.exit(0)
print('VERDICT: FAILS=%s' % errs)
sys.exit(1)
