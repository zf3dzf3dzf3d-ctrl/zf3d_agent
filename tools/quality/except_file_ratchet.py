# -*- coding: utf-8 -*-
"""except_file_ratchet — 按文件的宽泛 except 棘轮（工程底座清偿驱动 2026-12-05）。

背景：全局反模式棘轮（count_antipatterns）只锁总量不涨——一个文件恶化可以藏在
另一个文件的改善后面，"改到哪清哪"因此没有牙齿。本工具把棘轮下沉到**文件粒度**：
每个文件的 `except Exception` 计数单独只许降不许涨，谁改红的文件谁自己看见。

口径：
  - 扫描范围与计数器同源：server/ 与 tools/（不含 matrix/runs、archive 等生成物）
  - 只数宽泛 except（裸 except / Exception / BaseException 及含其元组，含 as 别名），
    经 import 直接复用 count_antipatterns 的 AST 语义计数（count_file）——单一真源，
    与全局计数器 except_exception 指标逐文件同数；【20261205 alpha AST 化】注释/
    字符串里的字面量不再计入（旧正则 r'except\s+Exception' 会把文档注释当代码，
    正是"改措辞骗计数器"漏洞的来源，本轮根治）
  - 竞态防护与 F821 同款：失败时 3 次扫描（间隔 3s）取每文件最小值，吸收蜂群
    并发写入的瞬态虚高，持续真上涨才拦

基线：tools/quality/except_file_baseline.json（{文件: 计数}）。
  - 首次运行自动锁定；此后新文件按首次计数入册，存量文件只许降（降了自动收紧）
用法: python tools/quality/except_file_ratchet.py [--lock]
退出码: 0 达标；1 有文件上涨（列出 Top 恶化项）
"""
import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).resolve().parent / 'except_file_baseline.json'
SKIP_DIRS = {'private', '__pycache__', 'archive', 'node_modules', '历史版本', 'data',
             'runs', 'wt-'}
# 【20261205 alpha AST 化】旧 PATTERN 正则退役：与全局计数器共用 AST 语义计数，
# 杜绝"双尺子漂移"（旧正则把注释里的 except Exception 字样也计数，正是本轮攻坚对象）。
_COUNTER = None


def _counter_mod():
    """按路径加载全局计数器模块（与 pre_commit_gate.check_counter 同款接线）。"""
    global _COUNTER
    if _COUNTER is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            'zf_count_antipatterns',
            str(ROOT / 'tools' / 'quality' / 'count_antipatterns.py'))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _COUNTER = mod
    return _COUNTER


def _scan_once():
    """单轮扫描：{相对路径: 计数}。范围与 count_antipatterns 同源。"""
    mod = _counter_mod()
    counts = {}
    for base in ('server', 'tools'):
        root = ROOT / base
        for p in root.rglob('*.py'):
            rel = p.relative_to(ROOT).as_posix()
            if any(part in SKIP_DIRS or part.startswith('wt-') for part in p.parts):
                continue
            try:
                file_counts, _exec, _dup, _ok, _imp = mod.count_file(
                    p, count_print=False, count_moji=False)
                counts[rel] = file_counts['except_exception']
            except (OSError, SyntaxError):
                continue
    return counts


def _scan_stable():
    """竞态吸收：有上涨嫌疑时 3 轮取每文件最小值（与 F821 同款防护）。"""
    c1 = _scan_once()
    c = dict(c1)
    for _ in range(2):
        time.sleep(3)
        c2 = _scan_once()
        for k, v in c2.items():
            if v < c.get(k, v):
                c[k] = v
    return c, c1


def main() -> int:
    lock = '--lock' in sys.argv
    cur, first = _scan_stable()

    base = None
    if BASELINE.exists():
        try:
            base = json.loads(BASELINE.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            base = None
    if base is None or lock:
        BASELINE.write_text(json.dumps(cur, ensure_ascii=False, indent=1,
                                       sort_keys=True), encoding='utf-8')
        total = sum(cur.values())
        print('[except_file_ratchet] 基线已锁定：%d 个文件，总量 %d（此后每文件只许降不许涨）'
              % (len(cur), total))
        return 0

    # 逐文件对比：涨 = 红；降 = 棘轮自动收紧；新文件 = 首见入册不拦
    worse, better, new = [], [], []
    for rel, n in cur.items():
        old = base.get(rel)
        if old is None:
            new.append(rel)
        elif n > old:
            worse.append((rel, old, n))
        elif n < old:
            better.append((rel, old, n))
    if worse:
        worse.sort(key=lambda x: x[1] - x[2], reverse=True)
        print('[FAIL] 按文件宽泛 except 上涨 %d 个（全局棘轮拦不住的文件级恶化）：' % len(worse))
        for rel, old, n in worse[:10]:
            print('  %s: %d -> %d' % (rel, old, n))
        print('  处置：当场消化（收窄异常类型 / 补日志说明吞的理由）；不许上调基线。')
        return 1

    for rel, old, n in better:
        base[rel] = n
    for rel in new:
        base[rel] = cur[rel]
    base['locked'] = time.strftime('%Y-%m-%d %H:%M')
    BASELINE.write_text(json.dumps(base, ensure_ascii=False, indent=1, sort_keys=True),
                        encoding='utf-8')
    total = sum(v for k, v in base.items() if isinstance(v, int))
    print('[PASS] 文件级棘轮达标（总量 %d，本轮 %d 个文件改善已自动收紧，%d 个新文件入册）'
          % (total, len(better), len(new)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
