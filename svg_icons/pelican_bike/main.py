# -*- coding: utf-8 -*-
"""主入口：组装 1600x1000 鹈鹕骑行乡村日暮 SVG → 纯内联 HTML"""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(os.path.dirname(os.path.abspath(__file__)))
from gen_base import defs, sky, stars, sun, clouds, hills, road, barn, ground, wheat
from gen_front import fence, windmill, powerpole, birds, dust
from gen_bike import bike
from gen_pelican import pelican_rider, rider_front

W, H = 1600, 1000
WX1, WY1 = 662, 812          # 前轮圆心
WX2, WY2 = 898, 812          # 后轮圆心
BB = (780, 812)              # 五通（曲柄中心）

svg_parts = []
svg_parts.append(defs())
svg_parts.append(sky(W, H))
svg_parts.append(stars())
svg_parts.append(sun())
svg_parts.append(clouds())
svg_parts.append(hills(W, H))
svg_parts.append(powerpole())
svg_parts.append(barn())
svg_parts.append(windmill())
svg_parts.append(road(W, H))
svg_parts.append(ground(W, H))
svg_parts.append(wheat())
svg_parts.append(fence())
svg_parts.append('<g class="rider-back">')
svg_parts.append(pelican_rider())
svg_parts.append('</g>')
svg_parts.append(bike(WX1, WY1, WX2, WY2, BB))
svg_parts.append('<g class="rider-front">')
svg_parts.append(rider_front())
svg_parts.append('</g>')
svg_parts.append(dust(780, 940))
svg_parts.append(f'<rect width="{W}" height="{H}" fill="url(#vig)" pointer-events="none"/>')

svg_body = '\n'.join(svg_parts)
svg_doc = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
           f'width="100%" style="display:block" role="img" '
           f'aria-label="美式乡村日暮下的鹈鹕骑自行车">'
           f'<title>鹈鹕骑行 · 美式乡村日暮</title>{svg_body}</svg>')

html = f'''<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>鹈鹕骑行 · 美式乡村日暮</title>
<style>
  * {{ margin: 0; padding: 0; box-sizing: border-box; }}
  html, body {{ height: 100%; }}
  body {{
    background: radial-gradient(1200px 700px at 50% 30%, #3a2340 0%, #241531 60%, #170d20 100%);
    display: flex; align-items: center; justify-content: center;
    min-height: 100vh; padding: 24px;
  }}
  .frame {{
    width: min(1500px, 96vw); aspect-ratio: 16 / 10;
    border: 10px solid #5a3a26;
    border-radius: 14px; overflow: hidden;
    box-shadow: 0 30px 80px rgba(0,0,0,.6), 0 0 0 2px #8a6a45 inset;
    background: #241531;
  }}
  .frame svg {{ width: 100%; height: 100%; }}
  @media (max-width: 640px) {{
    .frame {{ border-width: 6px; border-radius: 10px; }}
    body {{ padding: 10px; }}
  }}
</style>
</head>
<body>
  <figure class="frame">
    {svg_doc}
  </figure>
</body>
</html>'''

with open('pelican_bike.html', 'w', encoding='utf-8') as f:
    f.write(html)

print(f'HTML OK: {len(html)} chars, svg {len(svg_doc)} chars')
