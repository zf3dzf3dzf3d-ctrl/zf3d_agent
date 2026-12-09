# -*- coding: utf-8 -*-
"""自行车：双轮（轮圈+32辐条）、车架、曲柄踏板链轮、车把；车轮 SMIL 旋转动画"""
import math


def _wheel(cx, cy, r, dur):
    """一个带 32 辐条的旋转车轮"""
    rim_parts = []
    # 外胎
    rim_parts.append(f'<circle r="{r}" fill="none" stroke="#1d1712" stroke-width="13"/>')
    rim_parts.append(f'<circle r="{r}" fill="none" stroke="#39302a" stroke-width="3" opacity=".8"/>')
    # 内圈钢圈
    rim_parts.append(f'<circle r="{r-11:.0f}" fill="none" stroke="#b8a06a" stroke-width="4"/>')
    rim_parts.append(f'<circle r="{r-16:.0f}" fill="none" stroke="#8a744a" stroke-width="2"/>')
    # 轮毂
    rim_parts.append('<circle r="13" fill="#c9b06a"/><circle r="6" fill="#5e4530"/>')
    # 32 根辐条（循环生成，交替颜色）
    spokes = []
    for i in range(32):
        a = i * 11.25
        x2 = math.cos(math.radians(a)) * (r - 15)
        y2 = math.sin(math.radians(a)) * (r - 15)
        col = '#d9c287' if i % 2 == 0 else '#a08b5a'
        spokes.append(f'<line x1="0" y1="0" x2="{x2:.1f}" y2="{y2:.1f}" stroke="{col}" stroke-width="1.7" opacity=".9"/>')
    rot = (f'<animateTransform attributeName="transform" type="rotate" '
           f'from="0" to="360" dur="{dur}s" repeatCount="indefinite"/>')
    return (f'<g transform="translate({cx},{cy})">'
            f'<g>{rot}{"".join(spokes)}{"".join(rim_parts)}</g>'
            f'<circle r="{r}" fill="none" stroke="none"/></g>')


def _crank(cx, cy, dur):
    """曲柄+踏板：链轮旋转，双侧踏板始终保持水平"""
    teeth = []
    for i in range(18):
        a = i * 20
        x1 = math.cos(math.radians(a)) * 16
        y1 = math.sin(math.radians(a)) * 16
        x2 = math.cos(math.radians(a)) * 21
        y2 = math.sin(math.radians(a)) * 21
        teeth.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#8a744a" stroke-width="2.5"/>')
    rot = (f'<animateTransform attributeName="transform" type="rotate" '
           f'from="0" to="360" dur="{dur}s" repeatCount="indefinite"/>')
    pedal_a = (f'<animateTransform attributeName="transform" type="rotate" '
               f'from="0" to="-360" dur="{dur}s" repeatCount="indefinite"/>')
    left = (f'<g transform="translate(-34,0)">{pedal_a}'
            f'<rect x="-16" y="-6" width="32" height="12" rx="3" fill="#2f2620"/>'
            f'<rect x="-16" y="-6" width="32" height="4" rx="2" fill="#4d4038"/></g>')
    right = (f'<g transform="translate(34,0)">{pedal_a}'
             f'<rect x="-16" y="-6" width="32" height="12" rx="3" fill="#2f2620"/>'
             f'<rect x="-16" y="-6" width="32" height="4" rx="2" fill="#4d4038"/></g>')
    return (f'<g transform="translate({cx},{cy})">'
            f'<g>{rot}'
            f'<circle r="18" fill="none" stroke="#c9b06a" stroke-width="5"/>'
            f'<circle r="7" fill="#5e4530"/>'
            f'<line x1="-34" y1="0" x2="34" y2="0" stroke="#7d6a4a" stroke-width="9" stroke-linecap="round"/>'
            f'<line x1="0" y1="-34" x2="0" y2="34" stroke="#7d6a4a" stroke-width="9" stroke-linecap="round" opacity="0"/>'
            f'{"".join(teeth)}'
            f'</g>'
            f'<g>{rot}{left}{right}</g>'
            f'</g>')


def bike(wx1, wy1, wx2, wy2, bb):
    """车架连接前后轮与五通；wb 段为链罩"""
    r = 86
    dur = 1.5
    dur_c = 4.5
    # 后上叉/后下叉（后轮→五通）、上管、下管、前叉、座管
    frame = []
    frame.append(f'<path d="M{wx2},{wy1} L{bb[0]},{bb[1]}" stroke="#a03424" stroke-width="11" stroke-linecap="round"/>')
    frame.append(f'<path d="M{bb[0]},{bb[1]} L{(wx1+wx2)/2:.0f},{(wy1+wy2)/2-118:.0f}" stroke="#a03424" stroke-width="11" stroke-linecap="round"/>')
    frame.append(f'<path d="M{wx1},{wy1} L{(wx1+wx2)/2:.0f},{(wy1+wy2)/2-118:.0f}" stroke="#a03424" stroke-width="10" stroke-linecap="round"/>')
    frame.append(f'<path d="M{(wx1+wx2)/2:.0f},{(wy1+wy2)/2-118:.0f} L{bb[0]},{bb[1]}" stroke="#b8452e" stroke-width="11" stroke-linecap="round"/>')
    frame.append(f'<path d="M{(wx1+wx2)/2:.0f},{(wy1+wy2)/2-118:.0f} L{wx1},{wy1}" stroke="#b8452e" stroke-width="10" stroke-linecap="round"/>')
    frame.append(f'<path d="M{wx1},{wy1} L{wx1+52},{wy1-128}" stroke="#a03424" stroke-width="9" stroke-linecap="round"/>')
    frame.append(f'<path d="M{wx1+52},{wy1-128} L{wx1-26},{wy1-118}" stroke="#8a6a45" stroke-width="10" stroke-linecap="round"/>')
    frame.append(f'<circle cx="{wx1+52}" cy="{wy1-128}" r="9" fill="#c9b06a"/>')
    frame.append(f'<path d="M{bb[0]},{bb[1]} L{bb[0]+40},{bb[1]-52}" stroke="#a03424" stroke-width="8" stroke-linecap="round"/>')
    frame.append(f'<path d="M{bb[0]+40},{bb[1]-52} L{bb[0]+92},{bb[1]-120}" stroke="#a03424" stroke-width="9" stroke-linecap="round"/>')
    # 链罩
    frame.append(f'<path d="M{bb[0]-6},{bb[1]-26} L{wx2-8},{wy1-30}" stroke="#5e4530" stroke-width="7" stroke-linecap="round" opacity=".9"/>')
    # 挡泥板
    frame.append(f'<path d="M{wx2-62},{wy1-52} A64,64 0 0 1 {wx2+62},{wy1-52}" fill="none" stroke="#c9452c" stroke-width="7" stroke-linecap="round"/>')
    frame.append(f'<path d="M{wx1-62},{wy1-52} A64,64 0 0 1 {wx1+62},{wy1-52}" fill="none" stroke="#c9452c" stroke-width="7" stroke-linecap="round"/>')
    # 车筐（后架）
    frame.append(f'<rect x="{bb[0]+58}" y="{bb[1]-208}" width="96" height="60" rx="6" fill="none" stroke="#8a6a45" stroke-width="5"/>')
    for i in range(1, 5):
        frame.append(f'<line x1="{bb[0]+58+i*19}" y1="{bb[1]-208}" x2="{bb[0]+58+i*19}" y2="{bb[1]-148}" stroke="#8a6a45" stroke-width="2.5" opacity=".8"/>')
    frame.append(f'<line x1="{bb[0]+58}" y1="{bb[1]-188}" x2="{bb[0]+154}" y2="{bb[1]-188}" stroke="#8a6a45" stroke-width="2.5" opacity=".8"/>')
    frame.append(f'<line x1="{bb[0]+58}" y1="{bb[1]-168}" x2="{bb[0]+154}" y2="{bb[1]-168}" stroke="#8a6a45" stroke-width="2.5" opacity=".8"/>')
    parts = []
    parts.append(_wheel(wx1, wy1, r, dur))
    parts.append(_wheel(wx2, wy1, r, dur))
    parts.append(''.join(frame))
    parts.append(_crank(bb[0], bb[1], dur_c))
    return ''.join(parts)
