# -*- coding: utf-8 -*-
"""B3 E2E：真实 chromium + 本地静态页 → 语义候选/区域匹配/DPI 2x 全链路验证
（不依赖 server engine 单例，直接拼装 engine_x4 的 B3 函数 + 原生 playwright）
"""
import os, sys, io, time, json, types, subprocess
import numpy as np
from PIL import Image

BASE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath('.')
URL = 'http://127.0.0.1:8699/vclick_b3_page.html'

# ---------- 0) 确保静态服务器活着 ----------
import urllib.request
try:
    urllib.request.urlopen(URL, timeout=2)
    print('SRV alive')
except Exception:  # zf-ok: broad-except: 静态服务器探活失败时兜底拉起，任何异常都应触发兜底
    DETACHED = 0x00000008
    NEWGRP = 0x00000200
    subprocess.Popen([r'python\python.exe', '-m', 'http.server', '8699', '--directory', 'tests/fixtures'],
                     creationflags=DETACHED | NEWGRP, cwd=ROOT,
                     stdout=open(os.path.join('tests/fixtures', 'b3srv.log'), 'w'), stderr=subprocess.STDOUT)
    time.sleep(1.5)
    urllib.request.urlopen(URL, timeout=3)
    print('SRV spawned')

# ---------- 1) 从 engine_x4 提取 B3 函数片段 ----------
src = io.open(os.path.join(ROOT, 'server/browser_plugin/engine_x4.py'), encoding='utf-8').read()
lines = src.splitlines()
start = next(i for i, l in enumerate(lines) if l.startswith('def _vtpl_meta_load'))
end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith('@register'))
frag = '\n'.join(lines[start:end])
pre = "import os, io, re, time, json, random\nfrom PIL import Image\n_PRIVATE='.'\n_VTPL_DIR='tests/fixtures'\n"
ns = {}
exec(compile(pre + frag, 'x4frag', 'exec'), ns)
print('FRAG loaded: %d funcs' % len([k for k in ns if not k.startswith('__')]))

# ---------- 2) 真实浏览器 ----------
from playwright.sync_api import sync_playwright
fails = []
def check(name, cond, detail=''):
    print(('PASS ' if cond else 'FAIL ') + name + ('  ' + str(detail)[:120] if detail else ''))
    if not cond:
        fails.append(name)

with sync_playwright() as pw:
    browser = pw.chromium.launch(headless=True)
    # —— 场景A：dpr=1 ——
    ctx1 = browser.new_context(viewport={'width': 800, 'height': 600}, device_scale_factor=1)
    page = ctx1.new_page()
    page.goto(URL)
    cands = ns['_semantic_candidates'](page)
    check('A1 semantic candidates >=4', len(cands) >= 4, 'n=%d' % len(cands))
    btns = [c for c in cands if c.get('tag') == 'button' and 'B1' in (c.get('text') or '')]
    check('A2 button B1 in candidates', bool(btns), json.dumps(cands[:2], ensure_ascii=False))
    b1 = btns[0]
    shot = page.screenshot()
    img = Image.open(io.BytesIO(shot))
    _bx, _by, _bw, _bh = b1['bbox']
    tpl = img.crop((_bx, _by, _bx + _bw, _by + _bh))  # dpr=1：物理==CSS
    r = ns['_match_in_region'](np, img, tpl, b1['bbox'], pad=10, scales=(1.0,))
    cx_e = b1['bbox'][0] + b1['bbox'][2] / 2.0
    cy_e = b1['bbox'][1] + b1['bbox'][3] / 2.0
    check('A3 region match hit', r and r[2] > 0.9 and abs(r[0] - cx_e) <= 2 and abs(r[1] - cy_e) <= 2,
          'score=%.3f c=(%.1f,%.1f) exp=(%.1f,%.1f)' % (r[2], r[0], r[1], cx_e, cy_e) if r else 'None')
    ctx1.close()

    # —— 场景B：dpr=2（截图物理 2x，候选 bbox 是 CSS）——
    ctx2 = browser.new_context(viewport={'width': 800, 'height': 600}, device_scale_factor=2)
    page2 = ctx2.new_page()
    page2.goto(URL)
    cands2 = ns['_semantic_candidates'](page2)
    b1b = next(c for c in cands2 if c.get('tag') == 'button' and 'B1' in (c.get('text') or ''))
    shot2 = page2.screenshot()
    img2 = Image.open(io.BytesIO(shot2))
    check('B1 dpr2 screenshot 2x', img2.size[0] == 1600, str(img2.size))
    bb_phys = [v * 2 for v in b1b['bbox']]
    r2 = ns['_match_in_region'](np, img2, tpl, bb_phys, pad=12, scales=(2.0,))  # 模板是 dpr1 存的 → cur/save=2.0 档
    cx2 = bb_phys[0] + bb_phys[2] / 2.0
    cy2 = bb_phys[1] + bb_phys[3] / 2.0
    check('B2 DPI2x semantic+scale hit', r2 and r2[2] > 0.8 and abs(r2[0] - cx2) <= 4 and abs(r2[1] - cy2) <= 4,
          'score=%.3f c=(%.1f,%.1f) exp=(%.1f,%.1f)' % (r2[2], r2[0], r2[1], cx2, cy2) if r2 else 'None')
    # B3 点击链：把匹配坐标 /2 回 CSS 后真点击 → 页面状态应变化（等价 vclick 成功路径）
    if r2:
        page2.mouse.move(r2[0] / 2, r2[1] / 2)
        page2.mouse.down(); page2.mouse.up()
        page2.wait_for_timeout(200)
        st = page2.eval_on_selector('#status', 'el=>el.textContent')
        check('B3 click via matched coords', st.startswith('HIT:B1'), st)
    else:
        fails.append('B3 click via matched coords')
    ctx2.close()
    browser.close()

print('====')
print('E2E ALL PASS' if not fails else 'E2E FAILED: %r' % fails)
sys.exit(0 if not fails else 1)
