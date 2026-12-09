# -*- coding: utf-8 -*-
"""协作通道一键全量回归入口（v24 工程化加强 2026-12-01 alpha·用户令「协作师做工程化加强」）。

用法：
    python\\python.exe -X utf8 tests/run_collab_all.py           # 全量 8 套件 + 静态体检
    python\\python.exe -X utf8 tests/run_collab_all.py --quick   # 只跑 tests/ 下 6 套件（跳过插件内 2 个）

聚合全部协作测试套件（每套件独立子进程隔离，沿用历史上各自单跑的口径），
加一项静态质量体检（裸 except / open 缺 encoding 扫描）。
任一套件失败或静态体检不干净 → 退出码 1；全绿 → 退出码 0。
CI/巡检/改动后自验统一入口，不再需要逐个文件手工跑。
"""
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SUITES = [
    ('tests/test_collab_channel.py', '通道核心'),
    ('tests/test_collab_deadletter.py', '死信切除'),
    ('tests/test_collab_health.py', '体检单'),
    ('tests/test_collab_feed_synth.py', '耳流合成'),
    ('tests/test_collab_usersay.py', '用户输入台'),
    ('tests/test_collab_gc.py', '僵尸组GC'),
    ('tests/test_collab_triage.py', '免审判定'),
    ('plugins/collab-watchdog/test_watchdog.py', '看门狗'),
    ('plugins/route.collab/tests/test_collab_prune.py', '档案修剪'),
]

# 静态体检范围：协作通道全部后端模块（通道层含 stream/watchdog 心跳线程，time.sleep 属合理用法不清点）
SCAN_FILES = [
    'plugins/route.collab/collab_channel.py',
    'plugins/route.collab/collab_board.py',
    'plugins/route.collab/collab_flow.py',
    'plugins/route.collab/collab_inject.py',
    'plugins/route.collab/collab_lifecycle.py',
    'plugins/route.collab/collab_stream.py',
    'plugins/route.collab/collab_triage.py',
    'plugins/route.collab/collab_manager_llm.py',
    'plugins/route.collab/main.py',
    'tools/minimal/backend/collab.py',
]

SUMMARY_PAT = re.compile(
    r'(ALL_PASS \(\d+ checks\)|ALL \d+ TESTS PASS|PASS=\d+ FAIL=\d+|===RESULT ok=\d+ fail=\d+===)')


def run_suite(rel):
    """独立子进程跑一个套件；exit=0 且无 FAIL 行/Traceback 才算过。"""
    t0 = time.time()
    p = subprocess.run([sys.executable, '-X', 'utf8', os.path.join(ROOT, rel)],
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', cwd=ROOT, timeout=180)
    dur = time.time() - t0
    out = (p.stdout or '') + '\n' + (p.stderr or '')
    bad = [l for l in out.splitlines()
           if re.match(r'\s*FAIL[:=\s]', l) or 'Traceback' in l]
    m = SUMMARY_PAT.search(out)
    if m:
        summary = m.group(1)
    else:
        n = len([l for l in out.splitlines() if l.strip().startswith('PASS')])
        summary = '%d PASS lines' % n
    ok = (p.returncode == 0) and not bad
    return ok, summary, dur, out


def static_scan():
    """静态质量体检：裸 except（吞一切异常难排错）+ open 缺 encoding（跨机乱码雷）。
    返回问题清单（空=干净）。"""
    issues = []
    for rel in SCAN_FILES:
        fp = os.path.join(ROOT, rel)
        if not os.path.isfile(fp):
            issues.append('%s 文件缺失' % rel)
            continue
        with open(fp, encoding='utf-8', errors='replace') as f:
            src = f.read()
        for i, l in enumerate(src.splitlines(), 1):
            if re.search(r'except\s*:', l):
                issues.append('%s@L%d bare-except' % (rel, i))
            elif re.search(r"open\([^)]*\)", l) and 'encoding' not in l and \
                    not re.search(r'[\'"]rb[\'"]|[\'"]wb[\'"]', l) and not l.strip().startswith('#'):
                issues.append('%s@L%d open-no-encoding' % (rel, i))
    return issues


def main():
    quick = '--quick' in sys.argv
    print('== 协作通道一键全量回归（root=%s）==' % ROOT)
    results = []
    for rel, name in SUITES:
        if quick and rel.startswith('plugins/'):
            print('%-4s %-12s %-48s  --quick 跳过' % ('SKIP', name, rel))
            results.append((rel, name, True, 'skipped', 0.0, ''))
            continue
        try:
            ok, summary, dur, out = run_suite(rel)
        except subprocess.TimeoutExpired:
            ok, summary, dur, out = False, 'TIMEOUT>180s', 180.0, '子进程超时'
        results.append((rel, name, ok, summary, dur, out))
        print('%-4s %-12s %-48s %5.1fs  %s' % ('PASS' if ok else 'FAIL', name, rel, dur, summary))
        if not ok:
            tail = [l for l in out.strip().splitlines() if l.strip()][-15:]
            print('\n'.join('    | ' + l for l in tail))

    issues = static_scan()
    print('%-4s %-12s 裸except/open缺encoding 问题数=%d' % ('PASS' if not issues else 'FAIL', '静态体检', len(issues)))
    for it in issues[:20]:
        print('    | ' + it)

    total = len(results) + 1
    n_pass = sum(1 for r in results if r[2]) + (0 if issues else 1)
    print('== 汇总: %d/%d 项通过 ==' % (n_pass, total))
    return 0 if n_pass == total else 1


if __name__ == '__main__':
    sys.exit(main())
