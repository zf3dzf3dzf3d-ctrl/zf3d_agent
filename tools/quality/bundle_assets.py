# -*- coding: utf-8 -*-
"""bundle_assets.py - 前端分组合包（fix4 白屏税治理第一步，对齐《改进清单》P2-1）

把 index.html 里一组相邻化后的 <script> 合成一个 bundle 文件，替换为单标签：
312 个同步/散装脚本 → 按组收敛（首个试点组：UI 增强三件套，全 defer 纯委托零业务耦合）。

安全性设计：
- 组定义在 tools/quality/bundle_groups.json（声明式，人审后生效）；
- --plan 只校验不动文件：成员存在、标签可定位、移动后语义安全（组内全 defer 才允许移动——
  defer 按文档序执行，移动 defer 标签不改变其相对执行序）；
- --apply 顺序拼接（保持原相对序，逐文件加来源分隔注释）→ public/js/bundles/<name>.js，
  原 N 个标签替换为 1 个（保留 defer 属性）；随后必须跑 hash_assets --fix 刷新戳。
- 不做语法转换、不引入构建链——拼接产物仍是静态文件，分发形态不变。

用法：
  py tools/quality/bundle_assets.py --plan    # 校验报告（不动文件）
  py tools/quality/bundle_assets.py --apply   # 应用全部通过校验的组
"""
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
INDEX = os.path.join(ROOT, 'public', 'index.html')
CONF = os.path.join(ROOT, 'tools', 'quality', 'bundle_groups.json')
OUT_DIR = os.path.join(ROOT, 'public', 'js', 'bundles')

_TAG_RE = re.compile(r'<script src="js/([^"?]+)(?:\?[^"]*)?"(\s+defer)?></script>(<!--.*?-->)?')


def _load_conf():
    with open(CONF, encoding='utf-8') as f:
        return json.load(f)


def _scan_tags(html):
    """按文档顺序列出所有本地 script 标签：[(行号, 文件名, defer, 原始行)]。"""
    out = []
    for i, line in enumerate(html.splitlines(), 1):
        m = _TAG_RE.search(line)
        if m:
            out.append((i, m.group(1), bool(m.group(2)), line))
    return out


def plan(html, groups):
    """校验每个组：成员存在、（允许移动时）组内全 defer。返回 (报告, 可应用组)。"""
    tags = _scan_tags(html)
    by_file = {}
    for ln, fn, defer, line in tags:
        by_file.setdefault(fn, []).append((ln, defer, line))
    report, ok_groups = [], []
    for g in groups:
        name = g['name']
        files = g['files']
        errs = []
        for fn in files:
            if fn not in by_file:
                errs.append('缺标签: %s' % fn)
            elif len(by_file[fn]) > 1:
                errs.append('重复标签: %s' % fn)
        not_defer = [fn for fn in files if fn in by_file and not by_file[fn][0][1]]
        if g.get('move') and not_defer:
            errs.append('move 组内存在非 defer 成员（移动会改变加载时序）: %s' % not_defer)
        if errs:
            report.append('[SKIP] %s: %s' % (name, '; '.join(errs)))
            continue
        # 拼接顺序 = 按 index.html 文档序（移动组保持声明序即可，此处按现文档序稳）
        ordered = sorted(files, key=lambda fn: by_file[fn][0][0])
        report.append('[OK] %s: %d 个成员 → bundles/%s.js（defer=%s）顺序=%s'
                      % (name, len(files), name, g.get('defer', True), ' → '.join(ordered)))
        ok_groups.append({'name': name, 'files': ordered, 'defer': g.get('defer', True)})
    return report, ok_groups


def apply(html, ok_groups):
    """对通过校验的组执行合并：拼文件、替换标签块。返回 (新html, 摘要)。"""
    lines = html.splitlines(True)
    done = []
    for g in ok_groups:
        # 拼接（组内保持文档序）
        parts = []
        for fn in g['files']:
            fp = os.path.join(ROOT, 'public', 'js', fn)
            with open(fp, encoding='utf-8', errors='replace') as f:
                body = f.read().rstrip()
            # 【ASI 防护 2026-12-05 alpha 架构攻坚】每段后补独立分号行：
            # 前文件以 } 收尾（如 App.x=function(){...} 无分号）+ 后文件以 ( 开头
            # （IIFE）会被解析成函数调用，语义崩坏。分号另起一行（防被行注释吞掉），
            # 双分号/空语句均无害，只斩断跨文件粘合。
            parts.append('/* ==== %s ==== */\n' % fn + body + '\n;\n')
        os.makedirs(OUT_DIR, exist_ok=True)
        out_fp = os.path.join(OUT_DIR, g['name'] + '.js')
        with open(out_fp, 'w', encoding='utf-8', newline='\n') as f:
            f.write('/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */\n'
                    + '\n'.join(parts))
        # 替换：删成员标签行（含行内注释），在首成员位置插入 bundle 标签
        member_lines = {}
        for i, line in enumerate(lines):
            m = _TAG_RE.search(line)
            if m and m.group(1) in g['files']:
                member_lines[i] = m.group(1)
        first_idx = min(member_lines)
        defer_attr = ' defer' if g['defer'] else ''
        note = ('<!-- 【fix4 白屏税治理】%s 组合包（%d→1，源文件见 public/js/bundles/%s.js 头部分隔注释） -->\n'
                % (g['name'], len(g['files']), g['name']))
        lines[first_idx] = note + '    <script src="js/bundles/%s.js"%s></script>\n' % (g['name'], defer_attr)
        for i in sorted(member_lines):
            if i != first_idx:
                lines[i] = ''
        done.append('%s (%d→1)' % (g['name'], len(g['files'])))
    return ''.join(lines), done


def main():
    argv = sys.argv[1:]
    groups = _load_conf().get('groups', [])
    with open(INDEX, encoding='utf-8') as f:
        html = f.read()
    report, ok_groups = plan(html, groups)
    for line in report:
        print(line)
    if '--plan' in argv or not ok_groups:
        total_members = sum(len(g['files']) for g in ok_groups)
        print('\n[PLAN] 可应用 %d 组，合并标签数 -%d' % (len(ok_groups), total_members - len(ok_groups)))
        return 0
    if '--apply' in argv:
        new_html, done = apply(html, ok_groups)
        with open(INDEX, 'w', encoding='utf-8', newline='\n') as f:
            f.write(new_html)
        print('\n[APPLIED] %s；标签净减 %d。请立即跑 py tools/quality/hash_assets.py --fix 刷新版本戳。'
              % ('、'.join(done), sum(len(g['files']) - 1 for g in ok_groups)))
        return 0
    print('\n用法：--plan 校验 / --apply 应用')
    return 0


if __name__ == '__main__':
    sys.exit(main())
