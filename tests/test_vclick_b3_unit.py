# -*- coding: utf-8 -*-
"""B3 单元测试：_scale_ladder 方向 / meta 往返 / _match_in_region 多尺度命中精度"""
import sys, os, tempfile, json
sys.path.insert(0, os.path.abspath('server/browser_plugin'))
import importlib.util as u

spec = u.spec_from_file_location('x4u', os.path.abspath('server/browser_plugin/engine_x4.py'))
# 不能整体 import（会拉起 browser_plugin.engine 包依赖 Playwright 会话）——改为源码级加载纯函数
src = open(os.path.abspath('server/browser_plugin/engine_x4.py'), encoding='utf-8').read()
import numpy as np
from PIL import Image

# 手动执行到 _match_in_region 为止的顶层定义（跳过 register 装饰器区）
import types, re
ns = {}
exec_ns = {}
code_lines = src.splitlines()
# 取从 imports 之后到 "def _gray" 之前的 B3 帮助函数段 + _gray + _match_visual 系列到 vclick 之前
start = next(i for i, l in enumerate(code_lines) if l.startswith('def _vtpl_meta_load'))
end = next(i for i in range(start + 1, len(code_lines)) if code_lines[i].startswith('@register'))
frag = '\n'.join(code_lines[start:end])
# 提供 纯函数所需前置名（避免相对导入：register 装饰器在 @register 段之外不需要）
pre = "import os, io, re, time, json, random\nfrom PIL import Image\n_PRIVATE='.'\n_VTPL_DIR=os.path.join(_PRIVATE,'browser_vtpl')\n"
exec(compile(pre + frag, 'x4frag', 'exec'), exec_ns)

np_ = np
fails = []

def check(name, cond, detail=''):
    print(('PASS ' if cond else 'FAIL ') + name + ('  ' + detail if detail else ''))
    if not cond:
        fails.append(name)

# 1) ladder 方向
l1 = exec_ns['_scale_ladder'](1.0, 2.0)
l2 = exec_ns['_scale_ladder'](2.0, 1.0)
check('ladder cur=2xsave', 2.0 in l1, str(l1))
check('ladder cur=0.5xsave', 0.5 in l2, str(l2))
check('ladder has fallbacks', 0.8 in l1 and 1.25 in l1, str(l1))
check('ladder dp rexpr', exec_ns['_scale_ladder'](None, None) == [1.0, 0.8, 1.25])

# 2) meta 往返
td = tempfile.mkdtemp()
exec_ns['_vtpl_meta_save'](td, {'btn': {'dpr': 2.0, 'miss_streak': 1}})
rt = exec_ns['_vtpl_meta_load'](td)
check('meta roundtrip', rt.get('btn', {}).get('dpr') == 2.0, json.dumps(rt))
open(os.path.join(td, '_meta.json'), 'w').write('{broken')
check('meta corrupt-safe', exec_ns['_vtpl_meta_load'](td) == {})

# 3) 区域多尺度匹配：造 240x240 画布，在 (60,80) 放 30x30 纹理图案
img = Image.new('RGB', (240, 240), (250, 250, 250))
px = img.load()
for yy in range(80, 110):
    for xx in range(60, 90):
        px[xx, yy] = ((xx * 7) % 255, (yy * 13) % 255, (xx * yy) % 255)
tpl = img.crop((60, 80, 90, 110))
# 3a 原尺度
r = exec_ns['_match_in_region'](np, img, tpl, [55, 75, 40, 40], pad=8, scales=(1.0,))
check('region hit 1.0x', r and abs(r[0] - 75) <= 2 and abs(r[1] - 95) <= 2 and r[2] > 0.9,
      'cx=%.1f cy=%.1f score=%.3f' % (r[0], r[1], r[2]) if r else 'None')
# 3b DPI 补偿（诚实场景）：模板存于 dpr=1（1x 特征），截图是 dpr=2（图像 2x 化，目标在 (120,160) 60x60）
# 生产链路：模板按 cur/save=2.0 放大后与 2x 截图中的 2x 目标对齐
img2x = img.resize((480, 480), Image.LANCZOS)
r2 = exec_ns['_match_in_region'](np, img2x, tpl, [110, 150, 80, 80], pad=8, scales=(2.0,))
check('region hit 2.0x(DPI)', r2 and abs(r2[0] - 150) <= 4 and abs(r2[1] - 190) <= 4 and r2[2] > 0.8,
      'cx=%.1f cy=%.1f score=%.3f' % (r2[0], r2[1], r2[2]) if r2 else 'None')
# 3b' 反向：模板存于 dpr=2（2x 模板），截图 dpr=1 → 0.5 档缩回 1x 对齐
tpl2x = tpl.resize((60, 60), Image.LANCZOS)
r2b = exec_ns['_match_in_region'](np, img, tpl2x, [55, 75, 40, 40], pad=8, scales=(0.5,))
check('region hit 0.5x(DPI-rev)', r2b and abs(r2b[0] - 75) <= 3 and abs(r2b[1] - 95) <= 3 and r2b[2] > 0.8,
      'cx=%.1f cy=%.1f score=%.3f' % (r2b[0], r2b[1], r2b[2]) if r2b else 'None')
# 3c 远离候选区不命中（区域窗口外无目标）
img_far = Image.new('RGB', (240, 240), (10, 10, 10))
r3 = exec_ns['_match_in_region'](np, img_far, tpl, [55, 75, 40, 40], pad=8, scales=(1.0,))
check('region miss elsewhere', r3 is not None and r3[2] < 0.6,
      'score=%.3f' % (r3[2] if r3 else -1))

print('====')
print('ALL PASS' if not fails else 'FAILED: %r' % fails)
sys.exit(0 if not fails else 1)
