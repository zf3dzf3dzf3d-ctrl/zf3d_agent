# bravo 飞头 bug 专项验证 v2：量化头/水壶/颈屏幕包围盒，4 相位采样
# 判据：head_beak/head_eye/can_body/can_spout 屏幕中心 x>300（bug 状态会飞到左上角 x<300）
# 对照：neck（颈）x 应稳定在 ~600 上下
import sys, os, asyncio
from playwright.async_api import async_playwright

SVG = sys.argv[1] if len(sys.argv) > 1 else r"public/outputs/pelican-watering-tank.svg"
PROBES = {
    "head_beak":  '#pelicanActor path[fill="#F0A23C"]',
    "head_eye":   '#pelicanActor ellipse[fill="#2A2C31"]',
    "can_body":   '#pelicanActor path[fill="url(#canG)"]',
    "can_spout":  '#pelicanActor ellipse[fill="#31444F"]',
    "neck_ctrl":  '#pelicanActor > g > path[fill="url(#bodyG)"]',  # 取第一个命中=身体，同组参考
}

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1680, "height": 720})
        await pg.goto("file:///" + os.path.abspath(SVG).replace("\\", "/"))
        samples = {k: [] for k in PROBES}
        shot_done = False
        for wait_ms in [400, 800, 800, 800]:
            await pg.wait_for_timeout(wait_ms)
            for name, sel in PROBES.items():
                box = await pg.evaluate(
                    """(sel) => { const el = document.querySelector(sel);
                        if (!el) return null;
                        const r = el.getBoundingClientRect();
                        return {x: Math.round(r.x + r.width/2), y: Math.round(r.y + r.height/2)}; }""",
                    sel)
                samples[name].append(box)
            if not shot_done:
                await pg.screenshot(path="tmp/flyhead_fix_phase1.png")
                shot_done = True
        print("=== fly-head probe v2 (4 phases) ===")
        all_ok = True
        for name, arr in samples.items():
            xs = [b["x"] if b else None for b in arr]
            ys = [b["y"] if b else None for b in arr]
            is_target = name != "neck_ctrl"
            ok = all(x is not None and x > 300 for x in xs) if is_target else all(x is not None for x in xs)
            if is_target: all_ok = all_ok and ok
            tag = "OK " if ok else "FAIL"
            print(f"[{tag}] {name:10s} x={xs} y={ys}")
        print("VERDICT:", "PASS - head/can anchored on body across all phases" if all_ok else "FAIL - flew away")
        await b.close()
        sys.exit(0 if all_ok else 1)

asyncio.run(main())
