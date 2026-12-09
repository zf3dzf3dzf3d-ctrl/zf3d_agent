# -*- coding: utf-8 -*-
"""rembg 去背实测 v2：真实照片为主判定 + 合成图对照（暴露 u2net 对纯色合成图的局限）"""
import os, sys, time, urllib.request
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'python', 'pylibs_rembg')))
# 模型目录固定到项目内（U2NET_HOME 是 rembg 官方支持项）
os.environ.setdefault('U2NET_HOME', os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', 'private', 'models', 'rembg')))

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
PHOTO = os.path.join(HERE, 'test_photo.jpg')
PHOTO_URL = 'https://picsum.photos/id/237/256/256'  # id237=金毛犬照片（显著性主体明确）

def alpha_stats(rgba):
    """alpha 直方图统计：全透明/羽化/不透明占比"""
    hist = rgba.getchannel('A').histogram()
    total = sum(hist)
    transparent, feathered, opaque = hist[0], sum(hist[1:255]), hist[255]
    return total, transparent, feathered, opaque

def run_case(name, img, lo, hi, session):
    t0 = time.time()
    out = rembg_remove(img, session)
    dt = time.time() - t0
    dst = os.path.join(HERE, 'test_output_%s.png' % name)
    out.save(dst)
    total, trans, feather, opaque = alpha_stats(out.convert('RGBA'))
    keep = 100.0 * (total - trans) / total
    ok = lo <= keep <= hi
    print('[%s] 保留 %.1f%%（羽化 %d px）耗时 %.2fs -> %s %s'
          % (name, keep, feather, dt, dst, 'PASS' if ok else 'OUT-OF-RANGE'))
    return ok, keep

def rembg_remove(img, session):
    from rembg import remove
    return remove(img, session=session)

def make_test_image():
    """合成对照图：渐变彩色背景 + 白圆/黑三角/红方块"""
    img = Image.new('RGB', (256, 256))
    px = img.load()
    for y in range(256):
        for x in range(256):
            px[x, y] = (x, (x + y) // 2, 255 - y)
    d = ImageDraw.Draw(img)
    d.ellipse([80, 40, 176, 136], fill=(255, 255, 255))
    d.polygon([(128, 200), (60, 240), (196, 240)], fill=(10, 10, 10))
    d.rectangle([40, 150, 100, 210], fill=(220, 30, 30))
    return img

def old_colorkey_alpha(img):
    """旧 iasset 色键法对照：取左上角当键 -> 对彩色渐变必然失效"""
    px = img.load()
    key = px[0, 0]
    n = 0
    for y in range(img.height):
        for x in range(img.width):
            r, g, b = px[x, y]
            if abs(r - key[0]) + abs(g - key[1]) + abs(b - key[2]) < 40:
                n += 1
    return 100.0 * n / (img.width * img.height)

def main():
    if not os.path.exists(PHOTO) or os.path.getsize(PHOTO) < 5000:
        print('[下载] 测试照片 %s ...' % PHOTO_URL)
        req = urllib.request.Request(PHOTO_URL, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=30) as r, open(PHOTO, 'wb') as f:
            f.write(r.read())
        print('  已保存 %d bytes' % os.path.getsize(PHOTO))

    print('[加载] u2net session（模型 %s）' % os.environ['U2NET_HOME'])
    t0 = time.time()
    from rembg import new_session
    session = new_session('u2net')
    print('  session 就绪 %.1fs' % (time.time() - t0))

    photo = Image.open(PHOTO).convert('RGB')
    synth = make_test_image()
    synth.save(os.path.join(HERE, 'test_input.png'))

    ok1, keep_photo = run_case('photo', photo, 20, 85, session)   # 犬类主体占比中等
    ok2, keep_synth = run_case('synth', synth, 1, 100, session)   # 合成图仅记录不设窄门
    old = old_colorkey_alpha(synth)
    print('[对照] 旧色键法在合成渐变图上判定背景 %.1f%%（≈0 即失效，证明必须上 AI 去背）' % old)
    png_ok = open(os.path.join(HERE, 'test_output_photo.png'), 'rb').read(4) == b'\x89PNG'
    print('[校验] 输出 PNG 魔数:', png_ok)
    verdict = ok1 and png_ok
    print('RESULT:', 'PASS' if verdict else 'FAIL')
    return 0 if verdict else 1

if __name__ == '__main__':
    sys.exit(main())
