# -*- coding: utf-8 -*-
"""
hash_assets —— 页面资源版本号自动化（工程基建总纲 Phase 4.1 20261123；v2 20261207 golf 车道G1）。

把 public/*.html 里本地 <script src>/<link href> 的 ?v= 从人肉 bump 改为
内容哈希（sha1 前 8 位）：改文件 -> 跑本工具 -> 刷新即生效，全程不需要手改版本号。

用法：
  py tools/quality/hash_assets.py            # 检查模式：缺失/无版本号/重复/版本戳过期/孤儿副本清单
  py tools/quality/hash_assets.py --fix      # 重写全部本地资源的 ?v= 为当前内容哈希（全部页面）
  py tools/quality/hash_assets.py --lock     # 锁定三基线：defer(入口页)/孤儿副本/次级页无版本号

  【版本戳过期】文件改了而 ?v= 没刷（改完忘跑 --fix）——缓存了旧地址的浏览器会继续跑旧
  脚本。20261124 前检查模式不查这项，靠人记；现在过期与缺失/重复一样计入退出码。

  【v2 扩面（golf 20261207，对标 ZCode 评审类16）】
  1. 扫描面从 index.html 扩到 public/*.html 全部 14 页（次级页面此前是检查盲区，
     "9+ 个次级页面不在检查范围"即指此洞）；
  2. 孤儿副本检测：public/js/ 顶层按内容 MD5 分组，字节级重复对里零引用的一份即孤儿
     （历史事故：app-core-923.js 与 app-filetree.js 172,731 字节完全相同长期共存）。
     执法用棘轮：孤儿基线 orphan_baseline.json 只降不升，净新增孤儿 = FAIL；
  3. 次级页 no_ver 棘轮：nover_baseline.json 只降不升，净新增无版本号引用 = FAIL
     （此前 no_ver 只打印不拦，是"版本戳过期"洞的孪生入口）；
  4. defer 纪律仍只对入口页 index.html 执法（次级页脚本加载模型不同，暂不并入）。

说明：
  - 仅处理本地相对路径（js/ css/ 开头）；外链 URL 不动；
  - 同一资源多处引用会被统一改成同一哈希（消除"两处版本号漂移"隐患）；
  - 重复加载由计数器 html_dup_script 指标把关，本工具只提示不拦截。

  【defer 纪律（20261202 bravo 前端工程提分）】306 个外部 script 全同步加载是首屏
  白屏的直接原因。新入库 script 必须带 defer；存量不做批量改写（IIFE/window 全局
  与 3 个内联块和加载顺序紧耦合，批量改有运行时风险），执法采用「基线棘轮」口径：
  无 defer 标签清单落 tools/quality/defer_baseline.json，只降不升——净新增即 FAIL，
  存量豁免（与 ruff_baseline / F821 基线同哲学）。不用净新增 vs HEAD：蜂群并行窗
  推进 HEAD 存在竞态（20261202 实测净新增 1→2 漂移）。
"""
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / 'public'
INDEX = PUBLIC / 'index.html'
BASELINE = ROOT / 'tools' / 'quality' / 'defer_baseline.json'
ORPHAN_BASELINE = ROOT / 'tools' / 'quality' / 'orphan_baseline.json'
NOVER_BASELINE = ROOT / 'tools' / 'quality' / 'nover_baseline.json'
RE_ASSET = re.compile(
    r'(<script[^>]*?\bsrc=")([^"]+)(")|(<=?link[^>]*?\bhref=")([^"]+)(")',
    re.I)
LOCAL_PREFIXES = ('js/', 'css/', 'assets/', 'i桌面/', 'canvas/')
HASH_LEN = 8

def _pages():
    """全部入口/次级页面（public/*.html）。"""
    return sorted(PUBLIC.glob('*.html'))

# ---- defer 纪律（20261202 bravo）：基线棘轮执法（仅入口页） ----
# 无 defer 的 <script src> 标签清单落 defer_baseline.json（只降不升）：
# 净新增即 rc=1；从基线消失的条目用 --lock 出清（与 ruff_ratchet 修完出清同流程）。
# 版本戳 ?v= 哈希变化不算新增（归一化后比对），防止 --fix 刷新版本号造成假阳性。
RE_SCRIPT_SRC = re.compile(r'<script\b[^>]*?\bsrc=[^>]*>', re.I)
RE_HAS_DEFER = re.compile(r'\bdefer\b', re.I)
RE_VHASH = re.compile(r'\?v=[0-9a-f]{1,12}', re.I)


def script_defer_violations(text=None):
    """给定 HTML（缺省读入口页）里不带 defer 的外部 <script> 标签（归一化 ?v= 后的键）。"""
    if text is None:
        try:
            text = INDEX.read_text(encoding='utf-8-sig')
        except OSError:
            return []
    text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
    return [RE_VHASH.sub('', m.group(0))
            for m in RE_SCRIPT_SRC.finditer(text)
            if not RE_HAS_DEFER.search(m.group(0))]


def _load_set(path):
    """基线清单；缺省基线视为空集（首次运行即把存量锁定为基线）。"""
    try:
        return set(json.loads(path.read_text(encoding='utf-8')))
    except (OSError, ValueError):
        return set()


def _load_baseline():
    return _load_set(BASELINE)


def new_defer_violations(now=None, base=None):
    """净新增违规 = 当前违规集 - 基线集。基线文件缺失时先按当前锁定，不拦（首跑建基线）。"""
    now = set(script_defer_violations()) if now is None else set(now)
    if base is None:
        if not BASELINE.exists():
            return []
        base = _load_baseline()
    return sorted(now - base)


# ---- v2：次级页 no_ver 棘轮 ----
def page_nover_keys(pages=None):
    """全部页面里无 ?v= 的本地资源引用键（'page.html: url' 形态）。"""
    keys = []
    for page in (_pages() if pages is None else pages):
        try:
            text = re.sub(r'<!--.*?-->', '', page.read_text(
                encoding='utf-8-sig', errors='replace'), flags=re.S)
        except OSError:
            continue
        for m in RE_ASSET.finditer(text):
            url = m.group(2) if m.group(1) is not None else m.group(5)
            if not url:
                continue
            base = url.split('?', 1)[0]
            if not any(base.startswith(p) for p in LOCAL_PREFIXES):
                continue
            if '?v=' not in url:
                keys.append('%s: %s' % (page.name, base))
    return keys


def new_nover_violations(now=None):
    if now is None:
        now = page_nover_keys()
    if not NOVER_BASELINE.exists():
        return []
    return sorted(set(now) - _load_set(NOVER_BASELINE))


# ---- v2：孤儿副本检测（内容重复 + 零引用） ----
def _bundle_sources():
    """打包器源文件全集（bundle_groups.json 各组 files）——这些文件的生命由打包器管理：
    页面不直接引用它们（页面引组合包），但删掉任何一个都会让下次打包产物缺内容。
    历史事故教训（golf 20261207 实查）：app-filetree.js 零页面引用但属 app-core-923
    组合包源文件，若无此保护名单，孤儿检测会误导执法者删活源。"""
    try:
        data = json.loads((ROOT / 'tools' / 'quality' / 'bundle_groups.json')
                          .read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return set()
    groups = data.get('groups', data) if isinstance(data, dict) else data
    src = set()
    for g in groups if isinstance(groups, list) else []:
        for f in (g.get('files') or []) if isinstance(g, dict) else []:
            src.add(f if not str(f).startswith('js/') else str(f)[3:])
    return src


def _all_pages_text():
    """全页面去注释后的拼接文本（引用判定用：文件名出现在任一页面即算被引用）。"""
    parts = []
    for page in _pages():
        try:
            parts.append(re.sub(r'<!--.*?-->', '', page.read_text(
                encoding='utf-8-sig', errors='replace'), flags=re.S))
        except OSError:
            pass
    return '\n'.join(parts)


def find_orphans():
    """public/js 顶层字节级重复对里、文件名零页面引用、且非打包器源文件 → 孤儿清单。

    只查顶层散件不查 bundles/（bundle 文件名由打包器生成，页面只引 bundle 不引散件）。
    打包源文件（bundle_groups.json files 全集）永远不判孤儿——见 _bundle_sources。
    """
    js_dir = PUBLIC / 'js'
    if not js_dir.is_dir():
        return []
    protected = _bundle_sources()
    groups = {}
    for f in sorted(js_dir.glob('*.js')):
        try:
            h = hashlib.md5(f.read_bytes()).hexdigest()
        except OSError:
            continue
        groups.setdefault(h, []).append(f.name)
    text = _all_pages_text()
    orphans = []
    for h, names in groups.items():
        if len(names) < 2:
            continue
        dup = sorted(names)
        referenced = [n for n in dup if ('js/%s' % n) in text]
        dead = [n for n in dup
                if n not in referenced and n not in protected]
        orphans.extend('js/%s' % n for n in dead)
    return sorted(orphans)


def new_orphan_violations(now=None):
    if now is None:
        now = find_orphans()
    if not ORPHAN_BASELINE.exists():
        return []
    return sorted(set(now) - _load_set(ORPHAN_BASELINE))


def _asset_path(base_dir, url):
    url = url.split('?', 1)[0]
    if not any(url.startswith(p) for p in LOCAL_PREFIXES):
        return None
    p = (PUBLIC / url)
    return p if p.is_file() else None


def _sha1(p):
    return hashlib.sha1(p.read_bytes()).hexdigest()[:HASH_LEN]


def scan_page(page):
    """单页 [(属性起, url, 属性终), ...]（已剥离 HTML 注释——注释掉的死标签不算引用）。"""
    text = page.read_text(encoding='utf-8-sig', errors='replace')
    text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
    out = []
    for m in RE_ASSET.finditer(text):
        if m.group(1) is not None:
            out.append((m.group(1), m.group(2), m.group(3)))
        else:
            out.append((m.group(4), m.group(5), m.group(6)))
    return out


def scan():
    """兼容旧调用方：入口页 assets。"""
    return scan_page(INDEX)


def main():
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    pages = _pages()
    fix = '--fix' in sys.argv
    if '--lock' in sys.argv:
        cur = script_defer_violations()
        BASELINE.write_text(json.dumps(cur, ensure_ascii=False, indent=1),
                            encoding='utf-8')
        print('[LOCK] defer 基线已锁定 %d 个（tools/quality/defer_baseline.json，只降不升）'
              % len(cur))
        orph = find_orphans()
        ORPHAN_BASELINE.write_text(json.dumps(orph, ensure_ascii=False, indent=1),
                                   encoding='utf-8')
        print('[LOCK] 孤儿副本基线已锁定 %d 个（tools/quality/orphan_baseline.json，只降不升）'
              % len(orph))
        nv = page_nover_keys()
        NOVER_BASELINE.write_text(json.dumps(sorted(nv), ensure_ascii=False, indent=1),
                                  encoding='utf-8')
        print('[LOCK] 次级页无版本号基线已锁定 %d 个（tools/quality/nover_baseline.json，只降不升）'
              % len(nv))
        return 0
    missing, no_ver, dups, stale = [], [], {}, []
    rewrites = {}
    for page in pages:
        rewrite = page.read_text(encoding='utf-8-sig', errors='replace')
        rewrites[page] = rewrite
        for lead, url, tail in scan_page(page):
            base = url.split('?', 1)[0]
            # v2 口径修正：重复加载=同一页面内同一资源被引多次（页内冗余）；
            # 跨页面各引一次（如 button-fancy.css 13 页各引 1 次）是正常设计不算 DUP
            # ——v1 只扫入口页时此问题天然不存在，扩 14 页后必须按 (page, url) 计数。
            key = (page.name, base)
            dups.setdefault(key, 0)
            dups[key] += 1
            p = _asset_path(page.parent, url)
            if p is None:
                if any(url.startswith(pre) for pre in LOCAL_PREFIXES):
                    missing.append('%s: %s' % (page.name, url))
                continue
            h = _sha1(p)
            if '?v=' not in url:
                no_ver.append('%s: %s' % (page.name, base))
            new_url = base + '?v=' + h
            if url != new_url:
                if not fix:
                    stale.append('%s: %s' % (page.name, url))
                rewrites[page] = rewrites[page].replace('"%s"' % url, '"%s"' % new_url)
    dup = {'%s: %s' % k: v for k, v in dups.items() if v > 1}
    if fix:
        for page, text in rewrites.items():
            page.write_text(text, encoding='utf-8', newline='\n')
        print('[FIX] 已重写全部页面 ?v= 为内容哈希（%d 页）' % len(rewrites))
    orphans = find_orphans()
    orphan_new = new_orphan_violations(orphans)
    nover_new = new_nover_violations(no_ver)
    defer_all = script_defer_violations()
    defer_new = new_defer_violations(defer_all)
    local_cnt = sum(1 for pg in pages for a in scan_page(pg)
                    if any(a[1].startswith(p) for p in LOCAL_PREFIXES))
    print('页面 %d 个，本地资源 %d 个：缺失 %d，无版本号 %d（净新增 %d），重复加载 %d，'
          '版本戳过期 %d，孤儿副本 %d（净新增 %d），'
          '入口页无 defer 的 script %d（其中净新增 %d）'
          % (len(pages), local_cnt, len(missing), len(no_ver), len(nover_new),
             len(dup), len(stale), len(orphans), len(orphan_new),
             len(defer_all), len(defer_new)))
    for u in missing:
        print('  [MISSING]', u)
    if stale:
        print('  [STALE] %s（改了文件没刷版本号，缓存用户会拿到旧脚本；--fix 可补）'
              % ', '.join(stale[:6]))
    if no_ver:
        print('  [NO-VER]', ', '.join(no_ver[:6]),
              '（--fix 可补）' if fix else '（py tools/quality/hash_assets.py --fix 可补）')
    if nover_new:
        print('  [NO-VER-NEW] 净新增 %d 个无版本号引用（棘轮拦截）：' % len(nover_new))
        for u in nover_new[:5]:
            print('    ', u)
    if dup:
        print('  [DUP]', dup, '（重复加载由计数器 html_dup_script 硬把关）')
    if orphans:
        print('  [ORPHAN] 孤儿副本 %d 个（内容与其他文件字节级重复且零页面引用）：' % len(orphans))
        for u in orphans[:6]:
            print('    ', u)
    if orphan_new:
        print('  [ORPHAN-NEW] 净新增 %d 个孤儿副本（棘轮拦截）：' % len(orphan_new))
    if defer_new:
        print('  [NO-DEFER] 净新增 %d 个无 defer 的 script（首屏阻塞；基线 %d 个豁免）：'
              % (len(defer_new), len(defer_all) - len(defer_new)))
        for t in defer_new[:5]:
            print('    ', t[:100])
    rc = 1 if (missing or dup or stale or defer_new or orphan_new or nover_new) else 0
    print('[OK] 检查完成' if rc == 0 else '[FAIL] 有缺失/重复/版本戳过期/孤儿副本资源')
    return rc


if __name__ == '__main__':
    sys.exit(main())
