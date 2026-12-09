# -*- coding: utf-8 -*-
"""gen_assets.py — 本地扩散模型 2D 素材包生产编排（alpha 轨）
链路：local_diffusion 本地生图 → iasset pixelate 像素化量化 → 产物落 private/游戏素材/local_sd/
产出：角色精灵 4 态 + 道具 6 件 + tile 底图 4 张 + 帧表/清单 JSON
"""
import json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = os.path.join(ROOT, "python", "python.exe")
LD = os.path.join(ROOT, "scripts", "iasset", "local_diffusion.py")
OUT_RAW = os.path.join(ROOT, "tmp", "iasset_gen_raw")
OUT_FIN = os.path.join(ROOT, "private", "游戏素材", "local_sd")

SEED = 20261205
SIZE = 512

# (文件名, prompt)  面向 2D 素材：白底/纯色底、单主体、游戏美术风格
ITEMS = [
    ("hero_idle.png",  "game asset, chibi knight hero standing idle, full body, front view, clean white background, 16-bit JRPG style, crisp outlines"),
    ("hero_attack.png","game asset, chibi knight hero attacking with sword, action pose, side view, clean white background, 16-bit JRPG style"),
    ("hero_hurt.png",  "game asset, chibi knight hero hurt pose, knocked back, clean white background, 16-bit JRPG style"),
    ("item_potion.png","game asset, red health potion bottle, single item, centered, clean white background, 16-bit RPG icon style"),
    ("item_sword.png", "game asset, steel short sword, single item, centered, clean white background, 16-bit RPG icon style"),
    ("item_shield.png","game asset, wooden round shield with iron rim, single item, centered, clean white background, 16-bit RPG icon style"),
    ("item_key.png",   "game asset, golden key, single item, centered, clean white background, 16-bit RPG icon style"),
    ("item_coin.png",  "game asset, gold coin pile, single item, centered, clean white background, 16-bit RPG icon style"),
    ("item_chest.png", "game asset, wooden treasure chest closed, single item, centered, clean white background, 16-bit RPG icon style"),
    ("tile_grass.png", "seamless game tile texture, grass field top-down view, uniform, 16-bit RPG style, no objects"),
    ("tile_stone.png", "seamless game tile texture, stone brick floor top-down view, uniform, 16-bit RPG style"),
    ("tile_water.png", "seamless game tile texture, calm water top-down view, uniform blue tones, 16-bit RPG style"),
    ("tile_wood.png",  "seamless game tile texture, wooden plank floor top-down view, uniform, 16-bit RPG style"),
]


def run(args):
    r = subprocess.run([PY, LD] + args, capture_output=True, text=True, cwd=ROOT)
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    ok = r.returncode == 0
    print(("[OK] " if ok else "[FAIL] ") + " ".join(args[:4]), flush=True)
    if not ok:
        print("  stderr:", err[-400:], flush=True)
    return ok, out


def main():
    os.makedirs(OUT_RAW, exist_ok=True)
    manifest = {"model": "stabilityai/sd-turbo (local, diffusers)", "seed": SEED, "size": SIZE, "items": []}
    only = sys.argv[1] if len(sys.argv) > 1 else None
    for name, prompt in ITEMS:
        if only and only.split(".")[0] not in name:
            continue
        raw = os.path.join(OUT_RAW, name)
        ok, out = run(["gen", "--prompt", prompt, "--out", raw,
                       "--size", str(SIZE), "--seed", str(SEED), "--turbo"])
        if not ok:
            continue
        # 像素化量化 → 落 private 素材区（复用 iasset forge pixelate：8 倍降采样+16 色板）
        fin = os.path.join(OUT_FIN, name)
        os.makedirs(os.path.dirname(fin), exist_ok=True)
        r2 = subprocess.run([PY, os.path.join(ROOT, "scripts", "iasset", "forge.py"), "pixelate",
                             raw, fin, "--pixel", "8", "--colors", "16"],
                            capture_output=True, text=True, cwd=ROOT)
        ok2 = r2.returncode == 0
        print(("[PX-OK] " if ok2 else "[PX-FAIL] ") + fin, flush=True)
        if not ok2:
            print("  stderr:", (r2.stderr or "")[-400:], flush=True)
        manifest["items"].append({"name": name, "prompt": prompt,
                                  "raw": os.path.relpath(raw, ROOT),
                                  "final": os.path.relpath(fin, ROOT),
                                  "pixelated": ok2})
    with open(os.path.join(OUT_FIN, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    n_ok = sum(1 for it in manifest["items"] if it["pixelated"])
    print(f"DONE: {n_ok}/{len(manifest['items'])} pixelated -> {OUT_FIN}", flush=True)


if __name__ == "__main__":
    main()
