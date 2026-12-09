# -*- coding: utf-8 -*-
"""
朱峰技能反向导入器（对标 hermes-agent 的迁移导入器：从外部 SKILL.md 吃进技能包）
与 export_skills.py 配对成双向流通：导出（我方经验→开放标准）+ 导入（开放标准→我方）。

输入: 本地技能包目录（含 SKILL.md）或 .md 文件，或 http(s) URL（网络可达时）。
输出: private/skills-import/<技能名>/SKILL.md + IMPORT_INDEX.md 登记簿

用法:
  python import_skills.py <路径或URL> [更多路径...]
  python import_skills.py --list          # 查看已导入清单
"""
import os, sys, io, re, argparse, shutil, time, json

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
IN_DIR = os.path.join(ROOT, 'private', 'skills-import')
FRONT_RE = re.compile(r'\A---\s*\n(.*?)\n---\s*\n', re.S)
NAME_RE = re.compile(r'^name:[ \t]*(\S.*)$', re.M)  # 2026-11-29 深测修复：\s*→[ \t]*，防 $ 前跨行吞掉下一行 description 当名字
DESC_RE = re.compile(r'^description:\s*(.+)$', re.M)


def safe_name(name):
    n = re.sub(r'[\\/:*?"<>|\s]+', '-', name).strip('-')[:60]
    if n in ('', '.', '..') or n.startswith('.'):  # 2026-11-29 深测修复：拦纯点/点点，防 os.path.join 逃逸到上级目录
        return 'unnamed'
    return n


def parse_skill_md(text, fallback_name):
    """解析 SKILL.md frontmatter，返回 (name, description, body) 或 None"""
    m = FRONT_RE.match(text)
    if not m:
        return None
    fm = m.group(1)
    nm = NAME_RE.search(fm)
    ds = DESC_RE.search(fm)
    if not nm:
        return None
    return (safe_name(nm.group(1).strip()),
            (ds.group(1).strip() if ds else '')[:200],
            text[m.end():].strip())


def fetch(src):
    """读取来源（本地文件/目录 或 URL），返回 [(名字候选, 全文)]"""
    out = []
    if src.startswith('http://') or src.startswith('https://'):
        import urllib.request
        req = urllib.request.Request(src, headers={'User-Agent': 'zf3d-import/1.0'})
        with urllib.request.urlopen(req, timeout=10) as r:
            out.append((os.path.basename(src) or 'remote', r.read().decode('utf-8', 'replace')))
        return out
    p = os.path.abspath(src)
    if os.path.isdir(p):
        top = os.path.join(p, 'SKILL.md')
        if os.path.isfile(top):
            out.append((os.path.basename(p), open(top, encoding='utf-8', errors='replace').read()))
            return out
        for fn in sorted(os.listdir(p)):
            full = os.path.join(p, fn)
            if os.path.isdir(full):
                sf = os.path.join(full, 'SKILL.md')
                if os.path.isfile(sf):
                    out.append((fn, open(sf, encoding='utf-8', errors='replace').read()))
            elif fn.lower().endswith('.md') and os.path.isfile(full):
                out.append((fn.rsplit('.', 1)[0], open(full, encoding='utf-8', errors='replace').read()))
    elif os.path.isfile(p):
        out.append((os.path.basename(p).rsplit('.', 1)[0], open(p, encoding='utf-8', errors='replace').read()))
    return out


def unique_dir(base):
    """防重名：已存在则追加序号"""
    d = base
    n = 2
    while os.path.exists(d):
        d = '%s-imported%d' % (base, n)
        n += 1
    return d


def rebuild_index():
    lines = ['# 朱峰已导入技能包索引', '', '> 来源：外部 SKILL.md 开放标准包，经 import_skills.py 导入。', '']
    for d in sorted(os.listdir(IN_DIR)):
        p = os.path.join(IN_DIR, d)
        if os.path.isdir(p):
            f = os.path.join(p, 'SKILL.md')
            if os.path.exists(f):
                head = open(f, encoding='utf-8', errors='replace').read(400)
                desc = ''
                ds = DESC_RE.search(head)
                if ds:
                    desc = ds.group(1)[:80]
                lines.append('- **%s** — %s' % (d, desc))
    with open(os.path.join(IN_DIR, 'IMPORT_INDEX.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('sources', nargs='*', help='本地目录/文件 或 URL')
    ap.add_argument('--list', action='store_true')
    a = ap.parse_args()
    os.makedirs(IN_DIR, exist_ok=True)
    if a.list or not a.sources:
        rebuild_index()
        print('已导入技能包（%s）:' % IN_DIR)
        for d in sorted(os.listdir(IN_DIR)):
            if os.path.isdir(os.path.join(IN_DIR, d)):
                print('  -', d)
        return 0
    ok, fail = 0, 0
    for src in a.sources:
        try:
            items = fetch(src)
        except Exception as e:
            print('[fail] 取源失败 %s: %s' % (src, e))
            fail += 1
            continue
        for cand, text in items:
            parsed = parse_skill_md(text, cand)
            if not parsed:
                print('[skip] 非 SKILL.md 标准（缺 frontmatter/name）: %s' % cand)
                fail += 1
                continue
            name, desc, body = parsed
            d = unique_dir(os.path.join(IN_DIR, name))
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, 'SKILL.md'), 'w', encoding='utf-8') as f:
                f.write(text)
            # 登记元数据
            meta = {'name': name, 'description': desc, 'source': src,
                    'imported_at': time.strftime('%Y-%m-%d %H:%M:%S')}
            with open(os.path.join(d, 'import_meta.json'), 'w', encoding='utf-8') as f:
                json.dump(meta, f, ensure_ascii=False, indent=2)
            print('[ok] 导入 %s → %s' % (name, os.path.relpath(d, ROOT)))
            ok += 1
    rebuild_index()
    print('完成：成功 %d，失败/跳过 %d；索引已更新 IMPORT_INDEX.md' % (ok, fail))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
