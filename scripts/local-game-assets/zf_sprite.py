#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
zf_sprite.py — 朱峰本地像素素材管线 v1.0（meowa perfect-pixel 复刻）
================================================================
复刻自 meowa.ai 实测逆向（方案: public/项目记录/meowa素材生成管线逆向与本地复刻方案.md）：
  Stage1: 高清参考图（外部基座可插拔: pollinations / 本地文件 / ComfyUI 预留）
  Stage2: perfect_pixel 量化 — BOX降采样 → MEDIANCUT调色板 → 禁dither（铁律）
  后处理: 网格切分(投影自适应) / 色键去背 / manifest 打包

开源借鉴（用户指定学习清单，详见 public/项目记录/开源像素素材库调研对比.md）：
  - Aseprite/Pixelorama 工作流：调色板量化+禁dither+描边（本文件 palette/outline）
  - OpenCV/scikit-image：投影切分与连通域思想（本文件 split_grid 自适应模式）
  - free-tex-packer：manifest 图集清单格式（本文件 save_pack）
  - rembg/DUP：v1.1 规划（NN 像素化与 AI 去背，见对比报告）

子命令:
  pixelate  高清图 → 真像素图（--size 目标像素边, --colors 调色板数, --palette gameboy, --outline 描边）
  split     网格切分（--grid N 固定 / 自适应空白带），输出逐格 PNG + manifest.json
  removebg  色键去背（--tol 容差 0~255, 默认角落采样）
  char      端到端: 文件/URL → 量化 → 去背 → 切格 → 打包落盘
  selftest  无网络自验: 合成图跑全链路并断言（环境检查+算法正确性）

用法示例:
  python scripts/local-game-assets/zf_sprite.py pixelate hero.png --size 64 --colors 32
  python scripts/local-game-assets/zf_sprite.py split sheet.png --out icons/ --grid 4
"""
import argparse, json, os, sys, time
from io import BytesIO

try:
    from PIL import Image, ImageDraw
except ImportError:
    print("[FATAL] 需要 Pillow: python -m pip install pillow"); sys.exit(2)
import numpy as np

VERSION = "zf-sprite 1.0.0"

# ---------- 经典调色板（meowa palette_replace 对标；Aseprite 内置同款） ----------
PALETTES = {
    "gameboy": [ (155,188,15), (139,172,15), (48,98,48), (15,56,15) ],  # DMG-4
}

# ---------- 核心：perfect_pixel 量化（方案 §3.1，顺序铁律：先BOX后量化，Dither.NONE） ----------
def perfect_pixel(img_hd, target_px=64, palette_colors=32, palette=None, outline=None):
    if img_hd.mode != "RGB":
        img_hd = img_hd.convert("RGB")
    small = img_hd.resize((target_px, target_px), Image.BOX)          # BOX 保留色块锐度
    quant = small.quantize(colors=palette_colors, method=Image.MEDIANCUT,
                           dither=Image.Dither.NONE)                   # 像素艺术禁 dither！
    rgba = quant.convert("RGBA")
    if palette:  rgba = apply_palette(rgba, PALETTES[palette])
    if outline:  rgba = add_outline(rgba, outline)
    return rgba

def apply_palette(img_rgba, colors):
    """最近邻把每个像素映射到经典调色板（Aseprite 替换色板同思路）。"""
    arr = np.asarray(img_rgba).astype(np.int32)
    pal = np.asarray(colors, dtype=np.int32)                            # (K,3)
    rgb = arr[..., :3]
    d = ((rgb[..., None, :] - pal[None, None, :, :]) ** 2).sum(-1)      # (H,W,K)
    idx = d.argmin(-1)
    arr[..., :3] = pal[idx]
    return Image.fromarray(arr.astype(np.uint8), "RGBA")

def add_outline(img_rgba, color):
    """1px 描边：非透明像素且 8 邻域有透明 → 描边（Pixelorama outline 对标）。"""
    arr = np.asarray(img_rgba).copy()
    a = arr[..., 3] > 0
    pad = np.pad(a, 1)
    neighbor_empty = ~(pad[:-2,1:-1] & pad[2:,1:-1] & pad[1:-1,:-2] & pad[1:-1,2:]
                       & pad[:-2,:-2] & pad[:-2,2:] & pad[2:,:-2] & pad[2:,2:])
    edge = a & neighbor_empty
    arr[edge, 0], arr[edge, 1], arr[edge, 2], arr[edge, 3] = (*color, 255)
    return Image.fromarray(arr, "RGBA")

# ---------- 核心：色键去背（meowa remove_bg standard 对标；rembg 为 v1.1 AI 升级） ----------
def remove_bg(img, tol=28):
    """四角采样中位色为背景键，色距<tol 设为透明。像素图建议小容差。"""
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba).astype(np.int32)
    h, w = arr.shape[:2]
    samples = [arr[y, x, :3] for y, x in
               ((0,0),(0,w-1),(h-1,0),(h-1,w-1),(1,1),(w-2,1),(1,h-2),(w-2,h-2))]
    key = np.median(np.stack(samples), axis=0)
    dist = np.sqrt(((arr[..., :3] - key) ** 2).sum(-1))
    arr[dist < tol, 3] = 0
    return Image.fromarray(arr.astype(np.uint8), "RGBA")

# ---------- 核心：网格切分（方案 §3.2 投影自适应 / 固定网格，OpenCV 投影法思想） ----------
def split_grid(img, grid=None, alpha_gap=8, pad=2):
    """grid=N 固定 NxN；否则按 alpha 投影空白带自适应切。返回 (crops, boxes)。"""
    rgba = img.convert("RGBA")
    arr = np.asarray(rgba)
    a = arr[..., 3]
    if grid:
        n = grid; H, W = arr.shape[:2]; ch, cw = H // n, W // n
        boxes = [(c*cw, r*ch, (c+1)*cw, (r+1)*ch) for r in range(n) for c in range(n)]
    else:
        def bands(proj, min_gap):
            runs, cur = [], None
            for i, v in enumerate(proj):
                if v > 0 and cur is None: cur = i
                elif v == 0 and cur is not None:
                    runs.append([cur, i]); cur = None
            if cur is not None: runs.append([cur, len(proj)])
            merged = []
            for s, e in runs:
                if merged and s - merged[-1][1] < min_gap: merged[-1][1] = e
                else: merged.append([s, e])
            return merged
        rows = bands((a > 0).sum(1), alpha_gap)
        cols = bands((a > 0).sum(0), alpha_gap)
        boxes = [(c0-pad, r0-pad, c1+pad, r1+pad)
                 for r0, r1 in rows for c0, c1 in cols]
    crops = []
    for x0, y0, x1, y1 in boxes:
        x0, y0 = max(0, x0), max(0, y0)
        x1, y1 = min(arr.shape[1], x1), min(arr.shape[0], y1)
        if x1 - x0 < 2 or y1 - y0 < 2: continue
        crops.append(rgba.crop((x0, y0, x1, y1)))
    return crops, boxes

# ---------- 打包（free-tex-packer manifest 格式对标） ----------
def save_pack(crops, out_dir, prefix="sprite", meta=None):
    os.makedirs(out_dir, exist_ok=True)
    items = []
    for i, c in enumerate(crops):
        fp = os.path.join(out_dir, f"{prefix}_{i:02d}.png")
        c.save(fp)
        ncolors = len(set(c.convert("RGB").getdata()))
        items.append({"file": os.path.basename(fp), "w": c.width, "h": c.height,
                      "bytes": os.path.getsize(fp), "colors": ncolors})
    manifest = {"tool": VERSION, "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                "count": len(items), "items": items, "meta": meta or {}}
    with open(os.path.join(out_dir, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    return manifest

# ---------- 基座（可插拔）：URL 下载 ----------
def load_source(src):
    if src.startswith("http://") or src.startswith("https://"):
        import urllib.request
        req = urllib.request.Request(src, headers={"User-Agent": "zf-sprite/1.0"})
        return Image.open(BytesIO(urllib.request.urlopen(req, timeout=60).read()))
    return Image.open(src)

# ---------- 子命令 ----------
def cmd_pixelate(a):
    img = load_source(a.source)
    out = perfect_pixel(img, a.size, a.colors, a.palette,
                        tuple(map(int, a.outline.split(","))) if a.outline else None)
    out.save(a.out); print(f"[ok] {a.out}  {out.width}x{out.height}")

def cmd_split(a):
    img = load_source(a.source)
    if a.removebg: img = remove_bg(img, a.tol)
    crops, boxes = split_grid(img, a.grid, a.alpha_gap)
    m = save_pack(crops, a.out, a.prefix,
                  meta={"mode": "grid" if a.grid else "adaptive",
                        "boxes": [list(map(int, b)) for b in boxes]})
    print(f"[ok] {m['count']} 格 → {a.out}/  manifest.json")

def cmd_removebg(a):
    out = remove_bg(load_source(a.source), a.tol)
    out.save(a.out); print(f"[ok] {a.out}")

def cmd_char(a):
    """端到端：素材图 → 量化 → 去背 → 切格 → 打包。"""
    img = load_source(a.source)
    px = perfect_pixel(img, a.size, a.colors, a.palette, None)
    px = remove_bg(px, a.tol)
    crops, boxes = split_grid(px, a.grid, a.alpha_gap)
    os.makedirs(a.out, exist_ok=True)
    if a.keep_sheet:
        px.save(os.path.join(a.out, "sheet.png"))
    m = save_pack(crops, a.out, a.prefix,
                  meta={"source": a.source, "pixel_size": a.size, "colors": a.colors,
                        "palette": a.palette, "grid": a.grid, "tol": a.tol})
    print(f"[ok] 端到端 {m['count']} 格 → {a.out}/")

# ---------- selftest：无网络全链路自验 ----------
def cmd_selftest(a):
    ok = []
    ok.append(("Pillow", Image.__version__ if hasattr(Image, "__version__") else "ok"))
    ok.append(("numpy", np.__version__))
    # 合成 512x512 高清参考图：4 色块 + 浅色背景
    img = Image.new("RGB", (512, 512), (240, 240, 235))
    d = ImageDraw.Draw(img)
    d.ellipse((32, 32, 224, 224), fill=(200, 40, 40))      # 红
    d.rectangle((288, 32, 480, 224), fill=(40, 90, 200))   # 蓝
    d.polygon((128, 288, 32, 480, 224, 480), fill=(40, 160, 70))   # 绿三角
    d.ellipse((288, 288, 480, 480), fill=(240, 200, 40))   # 黄
    # 量化断言
    px = perfect_pixel(img, 64, 16)
    assert px.width == 64 and px.height == 64, "量化尺寸错误"
    rgb_only = [p for p in px.convert("RGB").getdata()]
    assert len(set(rgb_only)) <= 16, f"调色板超限: {len(set(rgb_only))}"
    ok.append(("quantize", f"64px/{len(set(rgb_only))}colors"))
    # 去背断言
    cut = remove_bg(px, tol=30)
    arr = np.asarray(cut)
    transparent_ratio = (arr[..., 3] == 0).mean()
    assert 0.3 < transparent_ratio < 0.98, f"去背比例异常 {transparent_ratio:.2f}"
    ok.append(("removebg", f"alpha0={transparent_ratio:.0%}"))
    # 自适应切分断言：应切出 4 个组件
    crops, boxes = split_grid(cut, None, alpha_gap=6)
    assert len(crops) == 4, f"自适应切分应4格，实得{len(crops)}"
    ok.append(("split_adaptive", f"{len(crops)} crops"))
    # 固定网格断言
    crops2, _ = split_grid(cut, grid=2)
    assert len(crops2) == 4, f"固定2x2应4格，实得{len(crops2)}"
    ok.append(("split_grid2", f"{len(crops2)} crops"))
    # gameboy 调色板断言
    gb = apply_palette(px, PALETTES["gameboy"])
    gbset = set(gb.convert("RGB").getdata())
    assert gbset <= set(PALETTES["gameboy"]), f"调色板外泄 {gbset - set(PALETTES['gameboy'])}"
    ok.append(("palette_gameboy", f"{len(gbset)} colors"))
    # 打包断言
    tmp = os.path.join("tmp", "zf_selftest_pack")
    m = save_pack(crops, tmp, "t", meta={"selftest": True})
    assert m["count"] == 4 and all(os.path.getsize(os.path.join(tmp, it["file"])) > 0
                                   for it in m["items"])
    ok.append(("pack", f"{m['count']} files ok"))
    print("[SELFTEST PASS]")
    for k, v in ok: print(f"  {k:16s} {v}")
    return 0

def main():
    ap = argparse.ArgumentParser(description=VERSION)
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("pixelate"); p.add_argument("source"); p.add_argument("--out", default="pixel.png")
    p.add_argument("--size", type=int, default=64); p.add_argument("--colors", type=int, default=32)
    p.add_argument("--palette", choices=list(PALETTES)); p.add_argument("--outline", default=None)
    p.set_defaults(fn=cmd_pixelate)
    p = sp.add_parser("split"); p.add_argument("source"); p.add_argument("--out", default="sprites")
    p.add_argument("--grid", type=int, default=None); p.add_argument("--alpha-gap", type=int, default=8)
    p.add_argument("--tol", type=int, default=28); p.add_argument("--removebg", action="store_true")
    p.add_argument("--prefix", default="sprite"); p.set_defaults(fn=cmd_split)
    p = sp.add_parser("removebg"); p.add_argument("source"); p.add_argument("--out", default="nobg.png")
    p.add_argument("--tol", type=int, default=28); p.set_defaults(fn=cmd_removebg)
    p = sp.add_parser("char"); p.add_argument("source"); p.add_argument("--out", default="out/pack")
    p.add_argument("--size", type=int, default=64); p.add_argument("--colors", type=int, default=32)
    p.add_argument("--palette", choices=list(PALETTES)); p.add_argument("--grid", type=int, default=None)
    p.add_argument("--alpha-gap", type=int, default=6); p.add_argument("--tol", type=int, default=26)
    p.add_argument("--prefix", default="sprite"); p.add_argument("--keep-sheet", action="store_true")
    p.set_defaults(fn=cmd_char)
    p = sp.add_parser("selftest"); p.set_defaults(fn=cmd_selftest)
    a = ap.parse_args()
    sys.exit(a.fn(a) or 0)

if __name__ == "__main__":
    main()
