# -*- coding: utf-8 -*-
"""
pixel_forge.core — 复刻 meowa.ai 素材工程编排管线（纯图像处理核心，无 AI 依赖）
==============================================================================
源自对 meowa.ai 端点的逆向实测（2026-12-04）：
  pixel-gen template-info 实测 default_params 含 stage1_pixel_size:[6,6]、
  canvas_size:[2752,1536]（大画布底模出图 → 6px 网格降采样量化 → 像素画）。
  hd-gen 底模 = 平台侧 image2_5 / gpt-image-2.5-sunburst（编排壳，模型可替换）。

模块算法谱系（开源生态对齐）：
  · NEAREST 降采样 + 调色板量化 → perfect-pixel 像素化（meowa stage1 核心等价）
  · 网格切片 → sprite sheet 切分（对齐游戏开发通用做法）
  · 色差 alpha 粗抠 / 连通域 / 最近邻外扩 → 抠图与 alpha 软边标准做法
  · 连通域拆图集 → scipy.ndimage.label（缺 scipy 时 PIL 纯后备实现）
  · 调色板自动收敛 → 中位切分(PIL quantize) / 固定游戏调色板(GB/DB16)

依赖：Pillow + numpy（可选 scipy/rembg，缺则自动降级）
"""
import os
import sys
import json
import math
import argparse

try:
    from PIL import Image, ImageDraw
except ImportError:
    sys.exit("需要 Pillow：python\\python.exe -m pip install pillow")

try:
    import numpy as np
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

try:
    from scipy import ndimage
    HAS_SCIPY = True
except ImportError:
    HAS_SCIPY = False

try:
    from rembg import remove as _rembg_remove
    HAS_REMBG = True
except ImportError:
    HAS_REMBG = False

rembg_session = None


# ---------------------------------------------------------------------------
# 固定游戏调色板
# ---------------------------------------------------------------------------
GB_PALETTE = [
    (15, 56, 15), (48, 98, 48), (139, 172, 15), (155, 188, 15),
]
DB16_PALETTE = [
    (140, 143, 140), (32, 26, 34), (66, 33, 54), (156, 58, 73),
    (189, 74, 60), (246, 116, 56), (249, 159, 69), (250, 199, 100),
    (251, 238, 155), (167, 240, 129), (108, 204, 100), (69, 158, 100),
    (38, 108, 97), (23, 77, 92), (38, 70, 124), (38, 52, 150),
]


def _ensure_dir(p):
    os.makedirs(p, exist_ok=True)


# ---------------------------------------------------------------------------
# 1) 像素化：底模大图 → 像素画（等价 meowa stage1_pixel_size 降采样量化）
# ---------------------------------------------------------------------------
def pixelate(src, out, grid=6, palette="median", keep_alpha=True):
    """将大图按 grid px 网格降采样并量化调色板。

    palette: median=中位切分自动收敛 | gb=GameBoy 4色 | db16=DB16 16色 | none=不量化
    返回 dict(尺寸/颜色数/输出路径)。
    """
    im = Image.open(src).convert("RGBA")
    if grid < 1:
        raise ValueError("grid 必须 >= 1（每格像素数，防止除零）")
    w, h = im.size
    nw, nh = max(1, w // grid), max(1, h // grid)
    # NEAREST 降采样 = 每 grid px 取代表色（meowa stage1 等价核心）
    small = im.resize((nw, nh), Image.NEAREST)

    ncolors = None
    if palette == "median":
        # 中位切分自动收敛（PIL 自带 quantize，MEDIANCUT）
        # Pillow>=10 不允许 MEDIANCUT 量化 RGBA（仅 FastOCTREE/libimagequant），
        # 故 RGB 通道单独量化、alpha 原样合并
        rgb = small.convert("RGB").quantize(colors=32, method=Image.MEDIANCUT).convert("RGB")
        small = Image.merge("RGBA", (*rgb.split(), small.split()[3]))
        ncolors = 32
    elif palette in ("gb", "db16"):
        pal = GB_PALETTE if palette == "gb" else DB16_PALETTE
        small = quantize_to_palette(small, pal)
        ncolors = len(pal)
    # palette == "none": 不量化

    small.save(out)
    return {"out": out, "w": nw, "h": nh, "palette": palette, "colors": ncolors}


def quantize_to_palette(im, pal):
    """把 RGBA 图逐像素吸附到给定调色板（纯 py/numpy 实现）。"""
    if HAS_NUMPY:
        arr = np.array(im).astype(np.int32)
        pal_arr = np.array(pal, dtype=np.int32)          # (P,3)
        px = arr[..., :3]                                 # (H,W,3)
        # 距离平方到每个调色板色 (H,W,P)
        d = ((px[..., None, :] - pal_arr[None, None, :, :]) ** 2).sum(-1)
        idx = d.argmin(-1)
        arr[..., :3] = pal_arr[idx]
        return Image.fromarray(arr.astype("uint8"), "RGBA")
    # 纯 PIL 后备：转 P 模式吸附
    rgb = im.convert("RGB")
    q = rgb.quantize(colors=len(pal), method=Image.MEDIANCUT)
    conv = q.convert("RGB")
    out = Image.merge("RGBA", (*conv.split(), im.split()[3]))
    return out


# ---------------------------------------------------------------------------
# 2) 网格切片：sprite sheet → 单帧序列（对齐 meowa sprite-packs 网格切分）
# ---------------------------------------------------------------------------
def _is_empty_cell(tile, tol=30):
    """空帧判据：整格全透明，或整格像素都等于主底色（四角中位色）。
    对不透明底色的 sprite sheet 同样能识别空格。"""
    ex = tile.getextrema()
    if ex[3][0] == 0:                       # alpha 全 0
        return True
    if tile.mode != "RGBA":
        return False
    rgb = tile.convert("RGB")
    px = rgb.load()
    w, h = rgb.size
    corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
    cs = sorted(corners, key=lambda c: sum(c))
    bg = cs[len(cs) // 2]
    t2 = tol * tol * 3
    for y in range(h):
        for x in range(w):
            r, g, b = px[x, y]
            if (r - bg[0]) ** 2 + (g - bg[1]) ** 2 + (b - bg[2]) ** 2 >= t2:
                return False                # 发现非底色像素 → 非空帧
    return True


def slice_grid(src, outdir, cols=4, rows=4, prefix="sprite", keep_json=True):
    """把网格排布的 sprite sheet 切成单张。返回切出清单。"""
    im = Image.open(src).convert("RGBA")
    w, h = im.size
    cw, ch = w // cols, h // rows
    _ensure_dir(outdir)
    manifest = []
    n = 0
    for r in range(rows):
        for c in range(cols):
            box = (c * cw, r * ch, (c + 1) * cw, (r + 1) * ch)
            tile = im.crop(box)
            # 空格帧检测：全透明 或 整格均为主底色（对不透明底 sheet 同样有效）
            if _is_empty_cell(tile):
                continue
            name = "%s_%02d.png" % (prefix, n)
            tile.save(os.path.join(outdir, name))
            manifest.append({"frame": n, "col": c, "row": r,
                             "file": name, "w": cw, "h": ch})
            n += 1
    if keep_json:
        with open(os.path.join(outdir, "manifest.json"), "w", encoding="utf-8") as f:
            json.dump({"src": src, "grid": [cols, rows],
                       "cell": [cw, ch], "frames": manifest}, f, ensure_ascii=False, indent=1)
    return {"outdir": outdir, "frames": n, "cell": [cw, ch]}


# ---------------------------------------------------------------------------
# 3) 去背景：rembg(AI) → 色差粗抠 → 透明兜底，三档对齐 meowa none/standard/advanced
# ---------------------------------------------------------------------------
def remove_bg(src, out, mode="auto", bg=None):
    """mode: rembg(AI 精抠) | color(色差粗抠) | none(只透单一底色) | auto(自动降级)"""
    im = Image.open(src).convert("RGBA")
    used = mode
    if mode in ("auto", "rembg"):
        if HAS_REMBG:
            global rembg_session
            if rembg_session is None:
                from rembg import new_session
                rembg_session = new_session("u2net")
            front = _rembg_remove(im, session=rembg_session)
            front.putalpha(front.split()[3])  # 保留 alpha
            front.save(out)
            used = "rembg"
            return {"out": out, "mode": used}
        if mode == "rembg":
            print("[warn] rembg 未安装，降级为 color 粗抠")
        # auto 降级链：rembg → color → none
        used = "color"
    if used == "color":
        rgba = chroma_key(im, bg=bg)
        rgba.save(out)
        return {"out": out, "mode": "color"}
    im.save(out)
    return {"out": out, "mode": "none"}


def chroma_key(im, bg=None, tol=42):
    """色差粗抠：以四角中位色为底色，RGB 距离 < tol 的像素置透明；
    边缘带做 alpha 软化 + 最近邻外扩修黑边（标准做法）。"""
    px = im.load()
    w, h = im.size
    if bg is None:
        corners = [px[0, 0], px[w - 1, 0], px[0, h - 1], px[w - 1, h - 1]]
        cs = sorted(corners, key=lambda c: c[0] + c[1] + c[2])
        bg = cs[len(cs) // 2][:3]
    out = Image.new("RGBA", im.size)
    op = out.load()
    tol2 = tol * tol * 3
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[x, y]
            d = (r - bg[0]) ** 2 + (g - bg[1]) ** 2 + (b - bg[2]) ** 2
            if d < tol2 * 0.55:
                op[x, y] = (0, 0, 0, 0)   # 全透区：RGB 也清零，防外扩把底色借进透明区
            if d < tol2:
                # 边缘带：alpha 软化
                alpha = int(255 * (d - tol2 * 0.55) / (tol2 * 0.45))
                op[x, y] = (r, g, b, max(0, min(255, alpha)))
            else:
                op[x, y] = (r, g, b, a)
    # 最近邻外扩：给半透明像素借邻近不透明色，消黑边
    if HAS_NUMPY:
        arr = np.array(out)
        alpha = arr[..., 3]
        rgb = arr[..., :3].astype(np.float64)
        # 简易腐蚀-外扩：透明像素取 4 邻域平均色
        m = alpha == 0
        if m.any():
            pad = np.pad(rgb, ((1, 1), (1, 1), (0, 0)), mode="edge")
            stack = (pad[:-2, 1:-1] + pad[2:, 1:-1] + pad[1:-1, :-2] + pad[1:-1, 2:]) / 4.0
            # 只借「不透明邻居」的颜色：透明邻居 RGB 已清零，参与平均会引入污染
            w_mat = (np.pad(alpha, 1, mode="edge")[:-2, 1:-1] +
                     np.pad(alpha, 1, mode="edge")[2:, 1:-1] +
                     np.pad(alpha, 1, mode="edge")[1:-1, :-2] +
                     np.pad(alpha, 1, mode="edge")[1:-1, 2:]) / 255.0
            good = w_mat > 0
            fill = stack.copy()
            fill[~good] = rgb[~good]          # 四邻全透明：保持原 RGB（反正 alpha=0 不可见）
            rgb[m] = fill[m]
            arr[..., :3] = rgb.astype("uint8")
        out = Image.fromarray(arr, "RGBA")
    return out


# ---------------------------------------------------------------------------
# 4) UI 图集拆分：连通域检测 → 边界框裁切（等价 meowa UI 智能拆分）
# ---------------------------------------------------------------------------
def split_ui(src, outdir, min_area=64, pad=0, prefix="ui"):
    im = Image.open(src).convert("RGBA")
    boxes = connected_boxes(im, min_area=min_area)
    _ensure_dir(outdir)
    manifest = []
    for i, (x0, y0, x1, y1) in enumerate(boxes):
        if pad:
            x0, y0 = max(0, x0 - pad), max(0, y0 - pad)
            x1, y1 = min(im.width, x1 + pad), min(im.height, y1 + pad)
        crop = im.crop((x0, y0, x1, y1))
        name = "%s_%02d.png" % (prefix, i)
        crop.save(os.path.join(outdir, name))
        manifest.append({"file": name, "bbox": [x0, y0, x1, y1],
                         "w": x1 - x0, "h": y1 - y0})
    with open(os.path.join(outdir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump({"src": src, "parts": manifest}, f, ensure_ascii=False, indent=1)
    return {"outdir": outdir, "parts": len(manifest)}


def connected_boxes(im, min_area=64, alpha_thresh=8):
    """非透明像素连通域（4 邻接）→ 外接框列表。
    scipy 可用走 ndimage.label 提速；否则退化纯 BFS 标注
    （旧行/列投影后备会把整行带并排元素误并成一块，已弃用）。"""
    w, h = im.size
    if HAS_NUMPY:
        mask = np.array(im.split()[3]) > alpha_thresh
        if HAS_SCIPY:
            lab, _ = ndimage.label(mask)
            out = []
            for sl in ndimage.find_objects(lab):
                y0, y1 = sl[0].start, sl[0].stop
                x0, x1 = sl[1].start, sl[1].stop
                if (x1 - x0) * (y1 - y0) >= min_area:
                    out.append((x0, y0, x1, y1))
            out.sort(key=lambda b: (b[1] // 24, b[0]))
            return out
        ys, xs = np.nonzero(mask)
        coords = list(zip(xs.tolist(), ys.tolist()))
    else:
        a = im.split()[3]
        pm = a.load()
        coords = [(x, y) for y in range(h) for x in range(w)
                  if pm[x, y] > alpha_thresh]
    return _bfs_boxes(coords, w, h, min_area)


def _bfs_boxes(coords, w, h, min_area):
    """纯 4 邻接 BFS 连通域标注 → (x0,y0,x1,y1) 右/下开界框，按 y 带再 x 排序稳定输出。"""
    ptset = set(coords)
    seen = set()
    boxes = []
    for seed in coords:
        if seed in seen:
            continue
        seen.add(seed)
        stack = [seed]
        x0 = x1 = seed[0]
        y0 = y1 = seed[1]
        while stack:
            cx, cy = stack.pop()
            if cx < x0: x0 = cx
            if cx > x1: x1 = cx
            if cy < y0: y0 = cy
            if cy > y1: y1 = cy
            for nx, ny in ((cx - 1, cy), (cx + 1, cy),
                           (cx, cy - 1), (cx, cy + 1)):
                if 0 <= nx < w and 0 <= ny < h and (nx, ny) in ptset \
                        and (nx, ny) not in seen:
                    seen.add((nx, ny))
                    stack.append((nx, ny))
        if (x1 - x0 + 1) * (y1 - y0 + 1) >= min_area:
            boxes.append((x0, y0, x1 + 1, y1 + 1))
    boxes.sort(key=lambda b: (b[1] // 24, b[0]))
    return boxes


# ---------------------------------------------------------------------------
# CLI 入口
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(
        description="pixel-forge：复刻 meowa 素材管线（像素化/切片/去背/UI拆分）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("pixelate", help="大图→像素画")
    p.add_argument("src"); p.add_argument("out")
    p.add_argument("--grid", type=int, default=6)
    p.add_argument("--palette", default="median",
                   choices=["median", "gb", "db16", "none"])

    p = sub.add_parser("slice", help="sprite sheet 网格切片")
    p.add_argument("src"); p.add_argument("outdir")
    p.add_argument("--cols", type=int, default=4)
    p.add_argument("--rows", type=int, default=4)
    p.add_argument("--prefix", default="sprite")

    p = sub.add_parser("remove-bg", help="去背景")
    p.add_argument("src"); p.add_argument("out")
    p.add_argument("--mode", default="auto",
                   choices=["auto", "rembg", "color", "none"])

    p = sub.add_parser("split-ui", help="UI 图集连通域拆分")
    p.add_argument("src"); p.add_argument("outdir")
    p.add_argument("--min-area", type=int, default=64)
    p.add_argument("--prefix", default="ui")

    args = ap.parse_args()
    if args.cmd == "pixelate":
        r = pixelate(args.src, args.out, args.grid, args.palette)
    elif args.cmd == "slice":
        r = slice_grid(args.src, args.outdir, args.cols, args.rows, args.prefix)
    elif args.cmd == "remove-bg":
        r = remove_bg(args.src, args.out, args.mode)
    else:
        r = split_ui(args.src, args.outdir, args.min_area, prefix=args.prefix)
    print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main()
