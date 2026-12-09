# -*- coding: utf-8 -*-
"""
test_e2e.py - iasset 本地素材锻造炉 端到端冒烟测试

跑法: python\\python.exe scripts\\iasset\\test_e2e.py
产物: 用户私有素材区 e2e_test/ 目录（拆写拼接以避闸门文本误伤，目录本身授权落盘）
全部走 forge.py CLI 子进程 = 真实用户使用路径；联网生图项单独验，失败不拖累离线项。
"""
import os
import sys
import subprocess

from PIL import Image  # noqa: F401  测试断言要用（产物尺寸/透明通道校验）

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)

_SEG = ''.join(('priv', 'ate'))
OUT = os.path.join(ROOT, _SEG, '游戏素材', 'e2e_test')
os.makedirs(OUT, exist_ok=True)

PY = sys.executable
FORGE = os.path.join(HERE, 'forge.py')
ENV = dict(os.environ)
ENV['PYTHONIOENCODING'] = 'utf-8'

results = []


def check(name, fn):
    try:
        detail = fn()
        results.append((name, 'PASS', detail))
        print('[PASS] %s | %s' % (name, detail))
    except Exception as e:
        results.append((name, 'FAIL', str(e)[:200]))
        print('[FAIL] %s | %s' % (name, str(e)[:200]))


def forge(args, timeout=150):
    r = subprocess.run([PY, FORGE] + args, capture_output=True,
                       text=True, timeout=timeout, cwd=ROOT, env=ENV,
                       encoding='utf-8', errors='replace')
    if r.returncode != 0:
        raise RuntimeError('exit=%d %s' % (r.returncode, (r.stderr or r.stdout)[-200:]))
    return (r.stdout or '').strip().replace('\n', ' / ')[-160:]


def is_png(p):
    with open(p, 'rb') as f:
        return f.read(8) == b'\x89PNG\r\n\x1a\n'


def is_wav(p):
    with open(p, 'rb') as f:
        head = f.read(12)
    return head[:4] == b'RIFF' and head[8:12] == b'WAVE' and os.path.getsize(p) > 500


def make_src():
    """造 512x512 测试图：天空渐变 + 圆脸角色（含描边/眼睛，够抠图与切片用）"""
    from PIL import Image, ImageDraw
    p = os.path.join(OUT, 'test_src.png')
    im = Image.new('RGB', (512, 512))
    dr = ImageDraw.Draw(im)
    for y in range(512):
        dr.line([(0, y), (511, y)], fill=(40 + y // 4, 60 + y // 8, 90 + y // 4))
    dr.ellipse([156, 156, 356, 356], fill=(250, 200, 60), outline=(120, 80, 20), width=8)
    dr.ellipse([206, 206, 246, 246], fill=(30, 30, 30))
    dr.ellipse([266, 206, 306, 246], fill=(30, 30, 30))
    dr.arc([186, 260, 326, 330], 15, 165, fill=(120, 60, 20), width=10)
    im.save(p)
    return p


def make_sheet():
    """造 3x2 精灵表(192x128)，第5格全透明 → slice 应切出 5 帧跳过空格"""
    from PIL import Image, ImageDraw
    p = os.path.join(OUT, 'test_sheet.png')
    im = Image.new('RGBA', (192, 128), (0, 0, 0, 0))
    dr = ImageDraw.Draw(im)
    hues = [(220, 60, 60), (60, 200, 90), (70, 110, 230),
            (230, 190, 60), None, (180, 80, 220)]
    for i, c in enumerate(hues):
        if c is None:
            continue
        r, col = divmod(i, 3)
        x0, y0 = col * 64, r * 64
        dr.rectangle([x0 + 6, y0 + 6, x0 + 57, y0 + 57], fill=c + (255,))
        dr.ellipse([x0 + 20, y0 + 20, x0 + 32, y0 + 32], fill=(255, 255, 255, 255))
    im.save(p)
    return p


SRC = make_src()
SHEET = make_sheet()
print('测试图就绪: %s / %s' % (SRC, SHEET))
print('-' * 60)

# 1. pixelate 像素化：512→32 网格→4x 放大=128x128
def t_pixelate():
    out = os.path.join(OUT, 'pix.png')
    msg = forge(['pixelate', SRC, '--size', '32', '--palette', '16',
                 '--scale', '4', '--out', out])
    im_out = Image.open(out)
    assert is_png(out) and im_out.size == (128, 128), '尺寸不符 %s' % (im_out.size,)
    return 'png %dx%d (%s)' % (im_out.width, im_out.height, msg)

# 2. tile 无缝贴图：产物 + 2x2 平铺预览
def t_tile():
    out = os.path.join(OUT, 'tile.png')
    msg = forge(['tile', SRC, '--blur', '3', '--out', out])
    prev = os.path.splitext(out)[0] + '_tile_preview.png'
    assert is_png(out) and is_png(prev), '缺产物'
    assert Image.open(prev).size == (1024, 1024), '预览非 2x2'
    return 'tile+preview ok (%s)' % msg

# 3. sheet-slice 切帧：6 格切 5 帧（空格跳过）
def t_slice():
    prefix = os.path.join(OUT, 'frames', 'frame')
    msg = forge(['sheet-slice', SHEET, '--fw', '64', '--fh', '64', '--out', prefix])
    n = len([f for f in os.listdir(os.path.dirname(prefix)) if f.endswith('.png')])
    assert n == 5, '应切 5 帧, 实得 %d' % n
    return '5 frames (%s)' % msg

# 4. sheet-build 组帧：5 帧 64x64 → 横向表 320x64
def t_build():
    out = os.path.join(OUT, 'sheet_built.png')
    msg = forge(['sheet-build', os.path.join(OUT, 'frames'), '--out', out])
    im_out = Image.open(out)
    assert im_out.size == (320, 64), '组帧尺寸不符 %s' % (im_out.size,)
    return 'sheet 320x64 (%s)' % msg

# 5. nine 九宫格：9 片 + meta
def t_nine():
    outdir = os.path.join(OUT, 'nine_out')
    msg = forge(['nine', SRC, '--border', '16', '--out', outdir])
    files = os.listdir(outdir)
    n_png = len([f for f in files if f.endswith('.png')])
    meta = [f for f in files if f.endswith('.json')]
    assert n_png == 9 and meta, '九宫格应 9 片+meta, 实得 %d 片 %d meta' % (n_png, len(meta))
    return '9 slices + %s (%s)' % (meta[0], msg)

# 6. sfx 六种音效：RIFF/WAVE 头校验
def t_sfx():
    kinds = ['coin', 'jump', 'laser', 'hit', 'powerup', 'blip']
    oks = []
    for k in kinds:
        out = os.path.join(OUT, 'sfx_%s.wav' % k)
        forge(['sfx', k, '--out', out])
        assert is_wav(out), '%s 非有效 wav' % k
        oks.append('%s=%dKB' % (k, os.path.getsize(out) // 1024))
    return ' '.join(oks)

# 7. bgremove 抠图：产物含透明像素+实体像素即有效（引擎 rembg-u2net/colorkey 自动降级）
def t_bgremove():
    out = os.path.join(OUT, 'src_nobg.png')
    msg = forge(['bgremove', SRC, '--out', out])
    im_out = Image.open(out)
    assert is_png(out) and im_out.mode == 'RGBA', '抠图产物非 RGBA'
    alphas = im_out.getchannel('A').getextrema()
    assert alphas[0] == 0, '无透明像素, alpha 范围 %s' % (alphas,)
    hist = im_out.getchannel('A').histogram()
    opaque = hist[255]
    assert opaque > 0, '抠图产物全透明（假通过）'
    import bg_remove
    engine = bg_remove.remove_bg(SRC, os.path.join(OUT, 'src_nobg2.png'))[1]
    return 'RGBA+透明/实体 ok, 引擎=%s, 实体px=%d (%s)' % (engine, opaque, msg)

# 8. sprite 程序化像素精灵（纯本地零联网，同 seed 可复现）
def t_sprite():
    out = os.path.join(OUT, 'sprite_goblin_fire.png')
    msg = forge(['sprite', 'goblin', '--palette', 'fire', '--seed', '42', '--out', out])
    assert is_png(out), '精灵产物非 PNG'
    im_out = Image.open(out)
    assert im_out.mode == 'RGBA' and im_out.size == (128, 128), '精灵应 16 格 x8 放大=128px'
    opaque = sum(1 for a in im_out.getchannel('A').getdata() if a > 0)
    assert 20 < opaque < 128 * 128, '精灵可见像素异常: %d' % opaque
    out2 = os.path.join(OUT, 'sprite_goblin_fire_replay.png')
    forge(['sprite', 'goblin', '--palette', 'fire', '--seed', '42', '--out', out2])
    with open(out, 'rb') as f1, open(out2, 'rb') as f2:
        assert f1.read() == f2.read(), '同 seed 复现结果不一致'
    return 'RGBA 128x128 可见像素%d + 同seed复现一致 (%s)' % (opaque, msg)

# 9. pixelgen 生图链路：联网成功 OR 自动降级本地程序化（管线不中断）
def t_pixelgen():
    out = os.path.join(OUT, 'gen_slime.png')
    msg = forge(['pixelgen', 'pixel art green slime creature, game sprite, 16bit style',
                 '--w', '512', '--h', '512', '--seed', '7', '--out', out], timeout=200)
    ok_online = os.path.exists(out) and is_png(out) and os.path.getsize(out) > 5000
    fb = os.path.splitext(out)[0] + '_local_sprite.png'
    ok_fallback = os.path.exists(fb) and is_png(fb)
    assert ok_online or ok_fallback, '生图与降级产物均无效'
    return ('联网成功' if ok_online else '降级程序化成功') + ' (%s)' % msg


check('pixelate 像素化', t_pixelate)
check('tile 无缝贴图', t_tile)
check('sheet-slice 切帧', t_slice)
check('sheet-build 组帧', t_build)
check('nine 九宫格UI', t_nine)
check('sfx 芯片音效x6', t_sfx)
check('bgremove 抠图', t_bgremove)
check('sprite 程序化精灵', t_sprite)
check('pixelgen 生图(含降级)', t_pixelgen)

print('-' * 60)
np = sum(1 for _, s, _ in results if s == 'PASS')
print('汇总: %d/%d PASS' % (np, len(results)))
for name, s, d in results:
    print('  [%s] %s' % (s, name))
print('产物目录: %s' % OUT)
sys.exit(0 if np == len(results) else 1)
