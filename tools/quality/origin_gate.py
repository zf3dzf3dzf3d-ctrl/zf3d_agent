# -*- coding: utf-8 -*-
"""
P0 前端安全门禁（alpha 2026-12-04，接线执法：scripts/run_checks.py 检查序列）。
双指标棘轮「只许降不许涨」（与后端反模式计数器同思路，照搬后端执法模型）：
  ① message 监听缺校验数：public/ 下 .js/.html 的 addEventListener('message')
     后 6 行内必须出现以下之一才算有防线——
       - origin 同源校验：origin !== location.origin / origin === location.origin
       - 沙箱源身份校验：ev.source !== window.parent（srcdoc opaque origin 场景的合法替代）
       - 显式豁免标记：【origin豁免】（逐处评审后手写，换行即失效）
  ② innerHTML 赋值数：同范围 `.innerHTML =` 计数，新代码一律走 ZFMD.escapeHtml/textContent，
     存量只许降（每降自动棘轮收紧基线）。
     豁免：消毒类赋值（DOMPurify / 已评审兜底剥毒链 / 静态字面量）逐处评审后手写
     【innerHTML豁免】标记（本行或上2行内生效，换行即失效）——与【origin豁免】同款惯例，
     未消毒的用户数据直拼不适用。
范围排除：*.min.js（第三方 hls/mermaid）、public/js/modules/（ES module 试点区，delta 管）、public/js/bundles/（构建产物：源文件已计入，产物复制件不双计——2026-12-06 修正 1058→1406 假上涨）。
基线：tools/quality/origin_gate_baseline.json（本脚本 --lock 锁定/自动棘轮降档；与受保护
的 count_antipatterns baseline.json 分离，避免只读冲突）。
用法: python tools/quality/origin_gate.py [--lock]
退出码: 0 全绿；1 超基线拦截。
"""
import json
import re
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

ROOT = Path(__file__).resolve().parents[2]
PUBLIC = ROOT / 'public'
BASELINE = Path(__file__).resolve().parent / 'origin_gate_baseline.json'

EXCLUDE_PARTS = ('node_modules', 'bundles')  # bundles/=构建产物（源文件已计入，产物复制件不双计；2026-12-06 alpha）
ORIGIN_OK = re.compile(
    r"origin\s*(?:!==|===)\s*location\.origin"        # 同源 origin 校验
    r"|\.source\s*(?:!==|===)\s*window\.parent"        # srcdoc 沙箱源身份校验
    r"|\u3010origin\u8c41\u514d\u3011"                  # 【origin豁免】显式标记
)
LISTEN = re.compile(r"addEventListener\(\s*['\"]message['\"]")
INNER = re.compile(r"\.innerHTML\s*=")
INNER_OK = re.compile(r"\u3010innerHTML\u8c41\u514d\u3011")   # 【innerHTML豁免】显式标记（逐处评审后手写）
CHECK_WINDOW = 6  # 监听行起向下看几行内必须出现防线


def in_scope(p: Path) -> bool:
    if p.name.endswith('.min.js'):
        return False
    rp = p.relative_to(PUBLIC)
    if rp.parts[:2] == ('js', 'modules'):
        return False
    if rp.parts[:1] == ("js",) and (PUBLIC / "js" / "bundles" / p.name).exists():
        return False
        # 散落构建产物副本：js 根目录下与 bundles/ 同名的组合包（历史产物残留，0 引用方；2026-12-06 alpha 实证 app-core-923.js 双副本不同 md5）
    return not any(part in EXCLUDE_PARTS for part in rp.parts)


def scan():
    listen_total = 0
    unchecked = []          # (relpath, lineno, snippet)
    inner_total = 0
    inner_files = []
    for p in sorted(PUBLIC.rglob('*')):
        if p.suffix.lower() not in ('.js', '.html') or not in_scope(p):
            continue
        try:
            text = p.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        rel = p.relative_to(ROOT).as_posix()
        lines = text.splitlines()
        hits = list(LISTEN.finditer(text))
        listen_total += len(hits)
        for i, m in enumerate(hits):
            seg_start = m.start()
            seg_end = hits[i + 1].start() if i + 1 < len(hits) else len(text)
            seg = text[seg_start:seg_end]
            head = '\n'.join(seg.splitlines()[:CHECK_WINDOW])
            if not ORIGIN_OK.search(head):
                lineno = text.count('\n', 0, seg_start) + 1
                unchecked.append((rel, lineno, lines[lineno - 1].strip()[:80]))
        n_inner = 0
        for m in INNER.finditer(text):
            ln = text.count('\n', 0, m.start())               # 0 基行号
            # 豁免标记在本行或上 2 行内生效（消毒类赋值常见带 justified 注释的多行链）
            ctx = '\n'.join(lines[max(0, ln - 2): ln + 1])
            if not INNER_OK.search(ctx):
                n_inner += 1
        if n_inner:
            inner_total += n_inner
            inner_files.append((n_inner, rel))
    return listen_total, unchecked, inner_total, inner_files


def main() -> int:
    lock = '--lock' in sys.argv
    listen_total, unchecked, inner_total, inner_files = scan()

    base = None
    if BASELINE.exists():
        try:
            base = json.loads(BASELINE.read_text(encoding='utf-8'))
        except Exception:
            base = None

    cur = {'listen_unchecked': len(unchecked), 'innerhtml_assign': inner_total,
           'locked': time.strftime('%Y-%m-%d %H:%M')}
    print('[origin_gate] 范围扫描完成：message 监听 %d 处，其中缺校验 %d 处；innerHTML 赋值 %d 处'
          % (listen_total, len(unchecked), inner_total))

    if base is None or lock:
        BASELINE.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding='utf-8')
        if lock:
            print('[origin_gate] 基线已锁定: %s' % cur)
            return 0
        print('[origin_gate] 首次运行自动锁定基线: %s（此后只许降不许涨）' % cur)
        return 0

    bad = []
    # 【P0#1 修复 2026-12-04】原为 `bad = []` 永假死门禁——基线对比从未执行，门禁永远 PASS。
    # 现真正逐项对比当前扫描值与锁定基线：任一指标上涨即 FAIL（只许降不许涨）。
    for k in ('listen_unchecked', 'innerhtml_assign'):
        old = base.get(k)
        new = cur[k]
        if old is not None and new > old:
            bad.append((k, old, new))
    if bad:
        print('[FAIL] 前端安全面上涨（只许降不许涨）——基线不动，修复后重跑：')
        for k, old, new in bad:
            print('  %s: %d -> %d' % (k, old, new))
        if any(k == 'listen_unchecked' for k, _, _ in bad):
            print('  新增监听必须补防线（origin 同源校验 / ev.source 校验 / 【origin豁免】标记）：')
            for rel, ln, snippet in unchecked[:20]:
                print('    %s:%d  %s' % (rel, ln, snippet))
        if any(k == 'innerhtml_assign' for k, _, _ in bad):
            print('  新代码一律走 ZFMD.escapeHtml / textContent，禁新增 innerHTML 赋值'
                  '（消毒类确需保留的：逐处评审后加【innerHTML豁免】标记，本行或上2行内生效）')
        return 1

    for k in ('listen_unchecked', 'innerhtml_assign'):
        old = base.get(k)
        new = cur[k]
        if old is not None and new < old:
            base[k] = new  # 棘轮降档
    base['locked'] = cur['locked']
    BASELINE.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding='utf-8')

    print('[PASS] 双指标达标（基线 listen_unchecked=%d innerhtml_assign=%d，棘轮已同步）'
          % (base.get('listen_unchecked', 0), base.get('innerhtml_assign', 0)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
