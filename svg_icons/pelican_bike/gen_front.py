# -*- coding: utf-8 -*-
"""前景模块：木栅栏、风车、电线杆、飞鸟、尘埃粒子"""

def fence():
    out = ['<g opacity=".95">']
    posts_y = 742
    for i in range(13):
        x = 0 + i * 128
        h = 74 - abs(i - 6) * 1.2
        out.append(f'<g transform="translate({x},{posts_y})">'
                   f'<rect x="-7" y="{-h}" width="14" height="{h+12}" rx="2" fill="#7a5a3a"/>'
                   f'<rect x="-7" y="{-h}" width="5" height="{h+12}" rx="2" fill="#93714c"/>'
                   f'<path d="M-9,{-h} L0,{-h-10} L9,{-h} Z" fill="#5e4530"/>'
                   f'<circle cx="0" cy="{-h*0.5:.0f}" r="1.8" fill="#4a3628"/>'
                   f'<circle cx="0" cy="{-h*0.5+16:.0f}" r="1.8" fill="#4a3628"/></g>')
    for row, yy in [(0, posts_y - 58), (1, posts_y - 30)]:
        out.append(f'<rect x="-10" y="{yy}" width="1556" height="10" rx="3" fill="#6b4d31"/>'
                   f'<rect x="-10" y="{yy}" width="1556" height="3.5" rx="2" fill="#8a6a45"/>')
    return ''.join(out)

def windmill():
    out = ['<g transform="translate(1420,392)" opacity=".95">']
    out.append('<path d="M-26,300 L-13,-10 L13,-10 L26,300 Z" fill="#8a6a45"/>')
    out.append('<path d="M-26,300 L-13,-10 L-7,-10 L-18,300 Z" fill="#9d7d55"/>')
    out.append('<circle cx="0" cy="-16" r="10" fill="#5e4530"/>')
    out.append('<g transform="translate(0,-16)">')
    for i in range(4):
        out.append(f'<g transform="rotate({i*90})">'
                   f'<rect x="-4" y="-104" width="8" height="104" rx="3" fill="#6b4d31"/>'
                   f'<rect x="4" y="-96" width="30" height="10" rx="3" fill="#93714c"/>'
                   f'<rect x="4" y="-74" width="30" height="10" rx="3" fill="#93714c"/>'
                   f'<rect x="4" y="-52" width="30" height="10" rx="3" fill="#93714c"/>'
                   f'<animateTransform attributeName="transform" type="rotate" from="{i*90} 0 0" to="{i*90+360} 0 0" dur="9s" repeatCount="indefinite"/></g>')
    out.append('</g><circle cx="0" cy="-16" r="4" fill="#3a2a1a"/></g>')
    return ''.join(out)

def powerpole():
    out = ['<g opacity=".9">']
    for x in (520, 900):
        out.append(f'<g transform="translate({x},0)">'
                   f'<rect x="-5" y="330" width="10" height="420" fill="#4a3628"/>'
                   f'<rect x="-46" y="352" width="92" height="9" rx="3" fill="#5e4530"/>'
                   f'<rect x="-30" y="376" width="60" height="8" rx="3" fill="#5e4530"/>'
                   f'<circle cx="-38" cy="366" r="4" fill="#3a2a1a"/><circle cx="0" cy="366" r="4" fill="#3a2a1a"/><circle cx="38" cy="366" r="4" fill="#3a2a1a"/>'
                   f'</g>')
    sag = 'M520,370 Q710,404 900,370'
    out.append(f'<path d="{sag}" fill="none" stroke="#2c2018" stroke-width="2.5" opacity=".8"/>')
    out.append('<path d="M480,392 Q710,430 940,392" fill="none" stroke="#2c2018" stroke-width="2.5" opacity=".8"/>')
    out.append('</g>')
    return ''.join(out)

def birds():
    out = ['<g stroke="#2c2030" stroke-width="3" fill="none" stroke-linecap="round" opacity=".75">']
    for i, (bx, by, s, d) in enumerate([(250, 150, 1.0, 0), (330, 190, .8, .6), (1210, 170, .9, 1.1), (1290, 210, .7, .4)]):
        f = f'<path d="M{bx-16*s:.0f},{by} Q{bx-8*s:.0f},{by-10*s:.0f} {bx:.0f},{by} Q{bx+8*s:.0f},{by-10*s:.0f} {bx+16*s:.0f},{by}">'
        f += f'<animate attributeName="d" dur="{2.2+d:.1f}s" repeatCount="indefinite" values="M{bx-16*s:.0f},{by} Q{bx-8*s:.0f},{by-10*s:.0f} {bx:.0f},{by} Q{bx+8*s:.0f},{by-10*s:.0f} {bx+16*s:.0f},{by}; M{bx-16*s:.0f},{by+6*s:.0f} Q{bx-8*s:.0f},{by-2*s:.0f} {bx:.0f},{by+3*s:.0f} Q{bx+8*s:.0f},{by-2*s:.0f} {bx+16*s:.0f},{by+6*s:.0f}; M{bx-16*s:.0f},{by} Q{bx-8*s:.0f},{by-10*s:.0f} {bx:.0f},{by} Q{bx+8*s:.0f},{by-10*s:.0f} {bx+16*s:.0f},{by}"/></path>'
        out.append(f)
    out.append('</g>')
    return ''.join(out)

def dust(cx, cy):
    import random
    random.seed(5)
    out = [f'<g transform="translate({cx},{cy})">']
    for i in range(16):
        r = random.uniform(4, 13)
        dx = random.uniform(-90, 90); dy = random.uniform(-46, 4)
        dur = round(random.uniform(1.6, 2.6), 2)
        out.append(f'<circle r="{r:.1f}" fill="url(#dustG)">'
                   f'<animateTransform attributeName="transform" type="translate" values="{-dx:.0f} 0; {-dx*0.3:.0f} {-dy:.0f}; {dx*0.4:.0f} {-dy*1.6:.0f}" dur="{dur}s" begin="{i*0.12:.2f}s" repeatCount="indefinite"/>'
                   f'<animate attributeName="opacity" values=".7;0" dur="{dur}s" begin="{i*0.12:.2f}s" repeatCount="indefinite"/></circle>')
    out.append('</g>')
    return ''.join(out)
