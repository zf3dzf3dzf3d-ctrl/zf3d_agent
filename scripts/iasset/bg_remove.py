# -*- coding: utf-8 -*-
"""
bg_remove.py - 抠图去背景（复刻 meowa remove_bg 后处理）

首选 rembg（U2Net AI 抠图，pip install rembg onnxruntime）；未安装时
自动降级为色键抠图（取四角均色做背景色、容差去色）——优雅降级不中断。
"""
import os
import sys
from PIL import Image


def _bootstrap_rembg():
    """rembg 装在隔离库目录 python/pylibs_rembg（服务器运行锁住 PIL 无法直接 pip 装）；
    模型目录固定到 private/models/rembg（U2NET_HOME 为 rembg 官方环境变量），
    避开 C:\\Users\\<用户>\\.rembg 下可能存在的损坏残件。"""
    root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
    p = os.path.join(root, 'python', 'pylibs_rembg')
    if os.path.isdir(p) and p not in sys.path:
        sys.path.insert(0, p)
    os.environ.setdefault('U2NET_HOME', os.path.join(root, 'private', 'models', 'rembg'))


def _colorkey(src, out, tol=40):
    """色键降级抠图：四角采样均值当背景色，曼哈顿距离(RGB三分量绝对差之和)
    < tol*3 置透明——阈值与 0~765 总距同量纲，单通道饱和即可单独达标，非"双通道"。"""
    im = Image.open(src).convert('RGBA')
    w, h = im.size
    px = im.load()
    corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
    bg = tuple(sum(c[i] for c in corners) // 4 for i in range(3))
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            if abs(r - bg[0]) + abs(g - bg[1]) + abs(b - bg[2]) < tol * 3:
                px[x, y] = (r, g, b, 0)
    im.save(out)
    return out, 'colorkey'


def remove_bg(src, out):
    """AI 抠图优先，失败降级色键（降级原因打到 stderr，不再静默吞错）。返回 (路径, 引擎)"""
    _bootstrap_rembg()
    try:
        from rembg import remove, new_session
    except ImportError as e:
        print('WARN rembg 不可用(%s)，降级色键抠图' % e, file=sys.stderr)
        return _colorkey(src, out)
    try:
        im = Image.open(src).convert('RGB')
        result = remove(im, session=new_session('u2net'))
        d = os.path.dirname(os.path.abspath(out))
        os.makedirs(d, exist_ok=True)
        result.save(out)
        return out, 'rembg-u2net'
    except Exception as e:
        print('WARN rembg 执行失败(%s: %s)，降级色键抠图' % (type(e).__name__, str(e)[:80]), file=sys.stderr)
        return _colorkey(src, out)


if __name__ == '__main__':
    import sys as _s
    if len(_s.argv) >= 4:
        print('OK', remove_bg(_s.argv[2], _s.argv[3]))
    else:
        print('用法: python bg_remove.py bg <in.png> <out.png>')
