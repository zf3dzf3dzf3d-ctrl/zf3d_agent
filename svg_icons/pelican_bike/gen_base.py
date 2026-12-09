# -*- coding: utf-8 -*-
"""SVG 生成基础模块：调色板、辅助函数、天空/太阳/山丘/道路/谷仓"""

C = dict(
    sky1='#2b1a3d', sky2='#7b3f61', sky3='#c96f5a', sky4='#f2a65a',
    sun1='#ffe9a8', sun2='#ffbb56', sun3='#ff8f4d',
    hill_far='#5d4a66', hill_mid='#8a5a4f', hill_near='#6d4c35', ground='#4a3628',
    road='#3a2d26', road_edge='#c9a86a', road_line='#f5e6c8',
    barn1='#8f2f24', barn2='#b8452e', barn_roof='#5a3a2b', barn_trim='#f2e8d5',
    bike1='#c9452c', bike2='#e8a03e', bike_dark='#2f2620',
    pelican1='#f7f3ea', pelican2='#e8dfce', pelican3='#d9cbae',
    beak1='#f2b23a', beak2='#e08e2b', pouch='#f2c14e',
    cap1='#33556e', cap2='#22384a',
    shirt='#3f6e8c', bandana='#b8452e', boot='#5a3a2b',
    wheat1='#d9a441', wheat2='#f0c96a',
    cloud='#e9d9c4', dust='#c9b8a0')

def g(id_, stops):
    s = ''.join(f'<stop offset="{o}%" stop-color="{c}" stop-opacity="{op}"/>'
                for o, c, op in stops)
    return f'<linearGradient id="{id_}" x1="0" y1="0" x2="0" y2="1">{s}</linearGradient>'

def radial(id_, cx, cy, r, stops):
    s = ''.join(f'<stop offset="{o}%" stop-color="{c}" stop-opacity="{op}"/>'
                for o, c, op in stops)
    return f'<radialGradient id="{id_}" cx="{cx}" cy="{cy}" r="{r}">{s}</radialGradient>'

def defs():
    out = ['<defs>']
    out.append(g('sky', [(0, C['sky1'], 1), (35, C['sky2'], 1), (70, C['sky3'], 1), (100, C['sky4'], 1)]))
    out.append(radial('sunGlow', .5, .5, .5, [(0, C['sun1'], .95), (55, C['sun2'], .55), (100, C['sun2'], 0)]))
    out.append(g('sunB', [(0, C['sun1'], 1), (100, C['sun3'], 1)]))
    out.append(g('hillF', [(0, C['hill_far'], 1), (100, '#473a52', 1)]))
    out.append(g('hillM', [(0, C['hill_mid'], 1), (100, '#6b4238', 1)]))
    out.append(g('hillN', [(0, C['hill_near'], 1), (100, '#523826', 1)]))
    out.append(g('roadG', [(0, '#4a3a30', 1), (100, C['road'], 1)]))
    out.append(g('barnG', [(0, C['barn2'], 1), (100, C['barn1'], 1)]))
    out.append(g('roofG', [(0, '#6b4633', 1), (100, C['barn_roof'], 1)]))
    out.append(g('bikeG', [(0, C['bike2'], 1), (100, C['bike1'], 1)]))
    out.append(g('bodyG', [(0, C['pelican1'], 1), (100, C['pelican3'], 1)]))
    out.append(g('capG', [(0, C['cap1'], 1), (100, C['cap2'], 1)]))
    out.append(g('beakG', [(0, C['beak1'], 1), (100, C['beak2'], 1)]))
    out.append(g('shirtG', [(0, '#4d81a3', 1), (100, C['shirt'], 1)]))
    out.append(radial('dustG', .5, .5, .5, [(0, C['dust'], .5), (100, C['dust'], 0)]))
    out.append(radial('vig', .5, .5, .75, [(0, '#000', 0), (78, '#000', 0), (100, '#120a18', .55)]))
    out.append('</defs>')
    return '\n'.join(out)

def sky(W, H):
    return f'<rect width="{W}" height="{H}" fill="url(#sky)"/>'

def stars():
    import random
    random.seed(7)
    out = []
    for _ in range(90):
        x = random.uniform(0, 1600); y = random.uniform(0, 330)
        r = random.uniform(.6, 1.9); o = round(random.uniform(.25, .9), 2)
        d = round(random.uniform(0, 4), 1)
        op = f'<animate attributeName="opacity" values="{o};{o*0.2:.2f};{o}" dur="{d+2.5:.1f}s" repeatCount="indefinite"/>'
        out.append(f'<circle cx="{x:.0f}" cy="{y:.0f}" r="{r:.1f}" fill="#fff" opacity="{o}">{op}</circle>')
    return ''.join(out)

def sun(cx=1090, cy=430, r=150):
    rays = []
    for i in range(16):
        a = i * 22.5
        import math
        x2 = cx + math.cos(math.radians(a)) * (r + 60)
        y2 = cy + math.sin(math.radians(a)) * (r + 60)
        x1 = cx + math.cos(math.radians(a)) * (r + 18)
        y1 = cy + math.sin(math.radians(a)) * (r + 18)
        rays.append(f'<line x1="{x1:.0f}" y1="{y1:.0f}" x2="{x2:.0f}" y2="{y2:.0f}" stroke="{C["sun2"]}" stroke-width="7" stroke-linecap="round" opacity=".55"><animateTransform attributeName="transform" type="rotate" from="0 {cx} {cy}" to="360 {cx} {cy}" dur="90s" repeatCount="indefinite"/></line>')
    halo = f'<circle cx="{cx}" cy="{cy}" r="{r*2.2:.0f}" fill="url(#sunGlow)"><animate attributeName="r" values="{r*2.1:.0f};{r*2.4:.0f};{r*2.1:.0f}" dur="6s" repeatCount="indefinite"/></circle>'
    disk = f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="url(#sunB)"/><circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#fff3d0" stroke-width="3" opacity=".7"/>'
    return halo + ''.join(rays) + disk

def clouds():
    out = ['<g opacity=".8" fill="' + C['cloud'] + '">']
    for cx, cy, s, d in [(300, 260, 1.0, 0), (700, 210, .7, 1.2), (1350, 300, .9, 2.1), (190, 420, .55, 1.6)]:
        p = (f'<g transform="translate({cx},{cy}) scale({s})">'
             f'<ellipse cx="0" cy="0" rx="95" ry="34"/><ellipse cx="-70" cy="14" rx="60" ry="24"/>'
             f'<ellipse cx="75" cy="12" rx="65" ry="26"/><ellipse cx="10" cy="-26" rx="55" ry="28"/>'
             f'<animateTransform attributeName="transform" type="translate" additive="sum" values="0 0; 26 4; 0 0" dur="{14+d*4}s" repeatCount="indefinite"/>'
             f'</g>')
        out.append(p)
    out.append('</g>')
    return ''.join(out)

def hills(W, H):
    fy = 560
    far = (f'<path d="M0,{fy+40} L0,{fy} Q200,{fy-70} 400,{fy-20} T800,{fy-40} T1200,{fy-10} '
           f'T1600,{fy-35} L1600,{fy+40} Z" fill="url(#hillF)" opacity=".9"/>')
    mid = (f'<path d="M0,{fy+120} L0,{fy+60} Q260,{fy-10} 520,{fy+40} T1040,{fy+20} '
           f'T1600,{fy+55} L1600,{fy+120} Z" fill="url(#hillM)" opacity=".95"/>')
    return far + mid

def road(W, H):
    y0 = 700
    d = (f'M-40,{H+20} L-40,{y0+60} C420,{y0-20} 900,{y0+40} 1660,{y0-70} '
         f'L1660,{y0-10} C900,{y0+120} 420,{y0+60} -40,{y0+150} Z')
    body = f'<path d="{d}" fill="url(#roadG)"/>'
    edge1 = (f'<path d="M-40,{y0+62} C420,{y0-16} 900,{y0+44} 1660,{y0-66}" fill="none" '
             f'stroke="{C["road_edge"]}" stroke-width="7" opacity=".85"/>')
    edge2 = (f'<path d="M-40,{y0+148} C420,{y0+62} 900,{y0+122} 1660,{y0-8}" fill="none" '
             f'stroke="{C["road_edge"]}" stroke-width="7" opacity=".7"/>')
    dashes = []
    for t in range(14):
        x = -20 + t * 125; y = y0 + 40 + t * 2
        dd = (f'M{x},{y+28} C{x+40},{y+18} {x+70},{y+16} {x+100},{y+8}')
        dashes.append(f'<path d="{dd}" stroke="{C["road_line"]}" stroke-width="6" fill="none" stroke-linecap="round" opacity=".75"><animate attributeName="opacity" values=".75;.3;.75" dur="2.4s" begin="{t*.17:.2f}s" repeatCount="indefinite"/></path>')
    return body + edge1 + edge2 + ''.join(dashes)

def barn():
    x, y, s = 140, 300, 1.0
    b = [f'<g transform="translate({x},{y}) scale({s})" opacity=".97">']
    b.append('<path d="M0,270 L0,120 L95,50 L190,120 L190,270 Z" fill="url(#barnG)"/>')
    b.append('<path d="M-8,128 L95,44 L198,128 L188,140 L95,66 L2,140 Z" fill="url(#roofG)"/>')
    b.append('<rect x="76" y="150" width="38" height="70" fill="#3a2317"/>')
    b.append('<path d="M76,150 L95,163 L114,150" fill="none" stroke="' + C['barn_trim'] + '" stroke-width="4"/>')
    b.append('<line x1="95" y1="163" x2="95" y2="220" stroke="' + C['barn_trim'] + '" stroke-width="3"/>')
    for i in range(4):
        b.append(f'<rect x="{18+i*44}" y="{168+i*6}" width="26" height="8" rx="2" fill="{C["barn_trim"]}" opacity=".8"/>')
    b.append(f'<rect x="140" y="86" width="20" height="24" rx="3" fill="{C["barn_trim"]}"/>')
    b.append('<path d="M150,86 L150,74 M150,86 L162,86" stroke="' + C['barn_trim'] + '" stroke-width="4"/>')
    b.append('<circle cx="41" cy="112" r="13" fill="#f2e8d5" opacity=".9"/>')
    b.append('<path d="M28,112 h26 M41,99 v26" stroke="' + C['barn1'] + '" stroke-width="3"/>')
    b.append('</g>')
    return ''.join(b)

def ground(W, H):
    return (f'<path d="M0,{H} L0,760 Q400,724 800,748 T1600,736 L1600,{H} Z" fill="{C["ground"]}"/>'
            f'<path d="M0,760 Q400,724 800,748 T1600,736" fill="none" stroke="#5e4530" stroke-width="3" opacity=".8"/>')

def wheat():
    import random
    random.seed(21)
    out = ['<g>']
    for i in range(120):
        x = random.uniform(0, 1600); y = random.uniform(770, 1005)
        h = random.uniform(26, 52); lean = random.uniform(-9, 9)
        sw = round(random.uniform(2.4, 5.0), 3) * 0.28
        c = C['wheat1'] if i % 2 else C['wheat2']
        d = f'M{x:.0f},{y:.0f} q{lean:.0f},{-h*.6:.0f} {lean*1.6:.0f},{-h:.0f}'
        out.append(f'<path d="{d}" stroke="{c}" stroke-width="{sw:.1f}" fill="none" stroke-linecap="round" opacity=".9">'
                   f'<animateTransform attributeName="transform" type="rotate" values="{-4:.0f} {x:.0f} {y:.0f}; 4 {x:.0f} {y:.0f}; -4 {x:.0f} {y:.0f}" dur="{3+ (i%5)*0.7:.1f}s" repeatCount="indefinite"/></path>')
        tx = x + lean * 1.6; ty = y - h
        out.append(f'<ellipse cx="{tx:.0f}" cy="{ty:.0f}" rx="3.2" ry="7" fill="{c}" opacity=".85" transform="rotate({lean:.0f} {tx:.0f} {ty:.0f})"/>')
    out.append('</g>')
    return ''.join(out)
