# -*- coding: utf-8 -*-
"""P1 黑岛主题化：logpanel.css / growth-panel.css 建局部主题变量（--lp-* / --gp-*）
深色默认值 = 原硬编码值（深色模式观感零变化），html[data-theme=light] 覆盖浅色值。
"""
import re, sys, io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0'

# ===== logpanel.css 映射（中性/文本/背景 -> --lp-*） =====
LP_MAP = {
    # 页面底色/面板底
    '#0f1116': 'var(--lp-bg)', '#0f141e': 'var(--lp-bg)', '#14161b': 'var(--lp-bg)',
    '#1a1d24': 'var(--lp-bg)', '#1d2027': 'var(--lp-bg)',
    '#1f2430': 'var(--lp-panel)', '#23262d': 'var(--lp-panel)', '#2a2d35': 'var(--lp-panel)',
    '#3a3f4a': 'var(--lp-line)', '#3a4150': 'var(--lp-line)', '#2d4a7a': 'var(--lp-line-sel)',
    # 文本主/次/弱
    '#cfd3dc': 'var(--lp-text)', '#cdd5e0': 'var(--lp-text)', '#e6e9ef': 'var(--lp-text)',
    '#e8ecf2': 'var(--lp-text)', '#e4e8ee': 'var(--lp-text)', '#d5dae2': 'var(--lp-text)',
    '#eef2f7': 'var(--lp-text-strong)', '#f4f6fa': 'var(--lp-text-strong)',
    '#e2e8f0': 'var(--lp-text-strong)', '#ffffff': 'var(--lp-text-strong)', '#fff': 'var(--lp-text-strong)',
    '#8b8f98': 'var(--lp-muted)', '#8b93a0': 'var(--lp-muted)', '#a8adb8': 'var(--lp-muted)',
    '#5a6472': 'var(--lp-faint)', '#666c78': 'var(--lp-faint)',
}

def patch_logpanel():
    fp = ROOT + r'\public\css\logpanel.css'
    with open(fp, 'r', encoding='utf-8') as f:
        src = f.read()
    n = [0]
    def repl(m):
        key = m.group(1).lower().replace(' ', '')
        if key in LP_MAP:
            n[0] += 1
            return LP_MAP[key]
        return m.group(1)
    out = re.sub(r'(#[0-9a-fA-F]{3,8}\b)', repl, src)
    block_dark = ':root{--lp-bg:#0f1116;--lp-panel:#1f2430;--lp-line:#3a4150;--lp-line-sel:#2d4a7a;--lp-text:#cdd5e0;--lp-text-strong:#f4f6fa;--lp-muted:#8b8f98;--lp-faint:#5a6472;}'
    block_light = ('html[data-theme="light"]{--lp-bg:#f4f6fa;--lp-panel:#ffffff;--lp-line:#d9dce3;--lp-line-sel:#bcd4f5;'
                   '--lp-text:#2c3340;--lp-text-strong:#141a24;--lp-muted:#5f6673;--lp-faint:#8a919e;}')
    out = block_dark + '\n' + block_light + '\n' + out
    with open(fp, 'w', encoding='utf-8', newline='') as f:
        f.write(out)
    print(f'logpanel.css: {n[0]} 处染色完成')

# ===== growth-panel.css 映射（中性/文本 -> --gp-*；品牌紫蓝黄绿/状态色保留） =====
GP_MAP = {
    '#1a2332': 'var(--gp-panel)', '#232f4a': 'var(--gp-panel-2)',
    '#dde6ff': 'var(--gp-text)', '#e7eeff': 'var(--gp-text)', '#cfe0ff': 'var(--gp-text)',
    '#cfd9ff': 'var(--gp-text)',
    '#7d8db0': 'var(--gp-muted)', '#8a9bb5': 'var(--gp-muted)', '#8899bb': 'var(--gp-muted)',
    '#8a99bb': 'var(--gp-muted)', '#9fb4e8': 'var(--gp-muted)', '#6b7f9e': 'var(--gp-faint)',
    '#778': 'var(--gp-faint)', '#889': 'var(--gp-faint)',
    'rgba(255,255,255,.08)': 'var(--gp-hover)',
    'rgba(255,255,255,.12)': 'var(--gp-hover-strong)',
    'rgba(255,255,255,.04)': 'var(--gp-subtle)',
    'rgba(255,255,255,.05)': 'var(--gp-subtle)',
    'rgba(255,255,255,.1)': 'var(--gp-hover)',
}

def patch_growth():
    fp = ROOT + r'\public\css\growth-panel.css'
    with open(fp, 'r', encoding='utf-8') as f:
        src = f.read()
    n = [0]
    def repl(m):
        key = m.group(1).lower().replace(' ', '')
        if key in GP_MAP:
            n[0] += 1
            return GP_MAP[key]
        return m.group(1)
    out = re.sub(r'(#[0-9a-fA-F]{3,8}\b|rgba?\([^)]+\)|hsla?\([^)]+\))', repl, src, flags=re.IGNORECASE)
    block_dark = ':root{--gp-panel:#1a2332;--gp-panel-2:#232f4a;--gp-text:#dde6ff;--gp-muted:#8a9bb5;--gp-faint:#6b7f9e;--gp-hover:rgba(255,255,255,.08);--gp-hover-strong:rgba(255,255,255,.12);--gp-subtle:rgba(255,255,255,.05);}'
    block_light = ('html[data-theme="light"]{--gp-panel:#ffffff;--gp-panel-2:#f2f5fb;--gp-text:#2a3350;--gp-muted:#5d6b8a;'
                   '--gp-faint:#8b96ad;--gp-hover:rgba(20,40,90,.07);--gp-hover-strong:rgba(20,40,90,.12);--gp-subtle:rgba(20,40,90,.04);}')
    out = block_dark + '\n' + block_light + '\n' + out
    with open(fp, 'w', encoding='utf-8', newline='') as f:
        f.write(out)
    print(f'growth-panel.css: {n[0]} 处染色完成')

patch_logpanel()
patch_growth()
