# -*- coding: utf-8 -*-
"""
pixel-forge 端到端自测：程序合成测试图（无外部依赖）→ 全链路跑四个子命令 → 断言产物。
通过标准：全部 PASS 且 exit 0。
"""
import os
import sys
import json
import shutil

BASE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(BASE, "_selftest_out")
sys.path.insert(0, BASE)
import core  # noqa: E402

from PIL import Image, ImageDraw

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("[PASS] " if cond else "[FAIL] ") + name + (" | " + detail if detail else ""))


# ------------------------------------------------------------------
# 准备：合成 256x256 sprite sheet（4x4 格，每格 64px，10 个非空帧），纯绿底
# ------------------------------------------------------------------
if os.path.isdir(TMP):
    shutil.rmtree(TMP)
os.makedirs(TMP)
sheet = Image.new("RGBA", (256, 256), (40, 160, 60, 255))
dr = ImageDraw.Draw(sheet)
expect_frames = 0
for r in range(4):
    for c in range(4):
        if (r + c) % 3 == 2:      # 跳过部分格子模拟空帧
            continue
        x0, y0 = c * 64 + 8, r * 64 + 8
        color = ((c * 60) % 256, (r * 70 + 40) % 256, (c * 30 + r * 90 + 120) % 256, 255)
        dr.rectangle([x0, y0, x0 + 44, y0 + 44], fill=color)
        dr.ellipse([x0 + 6, y0 + 6, x0 + 38, y0 + 24], fill=(250, 240, 200, 255))
        expect_frames += 1
sheet_png = os.path.join(TMP, "sheet.png")
sheet.save(sheet_png)

# 合成 UI 图集：透明底 + 3 个分离色块（按钮/面板/图标）
ui = Image.new("RGBA", (320, 200), (0, 0, 0, 0))
du = ImageDraw.Draw(ui)
du.rounded_rectangle([10, 10, 150, 60], 8, fill=(70, 130, 220, 255))      # 按钮
du.rounded_rectangle([180, 10, 310, 180], 10, fill=(240, 240, 245, 255))  # 面板
du.ellipse([20, 90, 100, 170], fill=(230, 90, 60, 255))                   # 圆图标
ui_png = os.path.join(TMP, "ui_atlas.png")
ui.save(ui_png)

# 合成带底色主角图（供去背测试）
hero = Image.new("RGBA", (128, 128), (245, 245, 245, 255))
dh = ImageDraw.Draw(hero)
dh.ellipse([24, 20, 104, 100], fill=(60, 60, 70, 255))
dh.rectangle([40, 100, 88, 120], fill=(200, 80, 60, 255))
hero_png = os.path.join(TMP, "hero.png")
hero.save(hero_png)

# ------------------------------------------------------------------
# 1) pixelate：三种调色板
# ------------------------------------------------------------------
try:
    r1 = core.pixelate(sheet_png, os.path.join(TMP, "px_median.png"), grid=6, palette="median")
    im = Image.open(r1["out"])
    check("pixelate.median 产出且尺寸=42x42", im.size == (42, 42),
          "src256/grid6 -> %s" % (im.size,))
except Exception as e:
    check("pixelate.median", False, repr(e))

try:
    r2 = core.pixelate(sheet_png, os.path.join(TMP, "px_gb.png"), grid=8, palette="gb")
    im = Image.open(r2["out"]).convert("RGB")
    w0, h0 = im.size
    px0 = im.load()
    colors = {px0[x, y] for y in range(h0) for x in range(w0)}
    gbset = set(tuple(c) for c in core.GB_PALETTE)
    unknown = colors - gbset
    check("pixelate.gb 全部颜色落在 GameBoy 4色调色板", len(unknown) == 0,
          "extra=%s" % (list(unknown)[:3],))
except Exception as e:
    check("pixelate.gb", False, repr(e))

try:
    r3 = core.pixelate(sheet_png, os.path.join(TMP, "px_db16.png"), grid=6, palette="db16")
    im = Image.open(r3["out"]).convert("RGB")
    w0, h0 = im.size
    px0 = im.load()
    colors = {px0[x, y] for y in range(h0) for x in range(w0)}
    dbset = set(tuple(c) for c in core.DB16_PALETTE)
    unknown = colors - dbset
    check("pixelate.db16 全部颜色落在 DB16 调色板", len(unknown) == 0,
          "extra=%s" % (list(unknown)[:3],))
except Exception as e:
    check("pixelate.db16", False, repr(e))

# ------------------------------------------------------------------
# 2) slice：网格切片 + 空帧跳过 + manifest
# ------------------------------------------------------------------
try:
    r4 = core.slice_grid(sheet_png, os.path.join(TMP, "frames"), cols=4, rows=4)
    mf = json.load(open(os.path.join(TMP, "frames", "manifest.json"), encoding="utf-8"))
    ok_n = r4["frames"] == expect_frames == len(mf["frames"])
    ok_file = all(os.path.isfile(os.path.join(TMP, "frames", f["file"])) for f in mf["frames"])
    check("slice 切片数=%d(期望%d) 文件齐全 manifest 在" % (r4["frames"], expect_frames),
          ok_n and ok_file, "cell=%sx%s" % tuple(r4["cell"]))
except Exception as e:
    check("slice", False, repr(e))

# ------------------------------------------------------------------
# 3) remove-bg：色差粗抠（绿色底应被抠掉，主体保留）
# ------------------------------------------------------------------
try:
    r5 = core.remove_bg(sheet_png, os.path.join(TMP, "hero_nobg.png"), mode="color")
    im = Image.open(r5["out"])
    px = im.load()
    corner_alpha = px[2, 2][3]          # 原绿底角落应透明
    center = px[32, 32]
    # 32,32 是第一格 sprite 区域（非空帧），应保留不透明
    check("remove-bg.color 底色透明/主体保留", corner_alpha == 0 and center[3] == 255,
          "corner_a=%d center=%s" % (corner_alpha, center))
except Exception as e:
    check("remove-bg.color", False, repr(e))

# ------------------------------------------------------------------
# 4) split-ui：连通域拆分（应得 3 块）
# ------------------------------------------------------------------
try:
    r6 = core.split_ui(ui_png, os.path.join(TMP, "ui_parts"), min_area=64)
    mf = json.load(open(os.path.join(TMP, "ui_parts", "manifest.json"), encoding="utf-8"))
    ok_files = all(os.path.isfile(os.path.join(TMP, "ui_parts", p["file"]))
                   for p in mf["parts"])
    check("split-ui 拆出3块(实际%d) 文件齐全" % r6["parts"],
          r6["parts"] == 3 and ok_files,
          "bboxes=%s" % [p["bbox"] for p in mf["parts"]])
except Exception as e:
    check("split-ui", False, repr(e))

# ------------------------------------------------------------------
# 汇总
# ------------------------------------------------------------------
fails = [r for r in results if not r[1]]
print("-" * 50)
print("依赖实况: numpy=%s scipy=%s rembg=%s" % (core.HAS_NUMPY, core.HAS_SCIPY, core.HAS_REMBG))
print("SELFTEST: %d/%d PASS" % (len(results) - len(fails), len(results)))
sys.exit(1 if fails else 0)
