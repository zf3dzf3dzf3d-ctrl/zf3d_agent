# -*- coding: utf-8 -*-
"""eval_history —— 评测历史序列 + flaky 自动隔离 + 趋势看板（E5，alpha 2026-12-06）。

替代布尔基线快照（server/data/eval/eval-baseline.json 只存 {case_id: true/false}
一次快照，无趋势无 flaky 检测）的世界级方案：

【JSONL 历史序列】每轮评测追加一行 JSON 到 eval-history.jsonl：
  {ts, run_id, summary:{cases,pass,fail,error,pass_rate}, results:{case_id:{status,ms}}}
  永不覆盖，天然时序数据库（对标 CI 系统 build 历史表）。

【flaky 自动隔离】滑动窗口统计每个用例最近 N 轮的翻转次数：
  连续 3 次「非 pass→pass 或 pass→非 pass」翻转 → 标记 quarantined。
  隔离用例仍照跑并记录，但不计入退化判定与 pass_rate（隔离区可见可治理，
  对标 Google Test 的 flaky 管理与 Build Cop 制度）。

【HTML 趋势看板】读全量 JSONL 渲染单文件 dashboard.html：
  pass_rate 趋势曲线（内联 SVG，零依赖）+ 每用例状态热力表 + 隔离区清单。

【用法】
  python\\python.exe -X utf8 tests/eval_history.py record <eval-report.json>  # 记录一轮
  python\\python.exe -X utf8 tests/eval_history.py flaky [--window 8]         # flaky 检测
  python\\python.exe -X utf8 tests/eval_history.py board                      # 生成看板
  python\\python.exe -X utf8 tests/eval_history.py trend --last 10            # 近 N 轮趋势
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

HISTORY_PATH = os.path.join(ROOT, 'server', 'data', 'eval', 'eval-history.jsonl')
BOARD_PATH = os.path.join(ROOT, 'server', 'data', 'eval', 'eval-dashboard.html')
QUARANTINE_PATH = os.path.join(ROOT, 'server', 'data', 'eval', 'flaky-quarantine.json')
FLIP_THRESHOLD = 3   # 连续翻转次数达标 → 隔离
DEFAULT_WINDOW = 8   # 滑动窗口轮数


# ────────────────────────── 记录 ──────────────────────────
def record_report(report_path):
    """把 eval_harness --json 产出的报告追加进历史序列，返回 run_id。"""
    with open(report_path, encoding='utf-8') as f:
        report = json.load(f)
    results = {r['id']: {'status': r['status'], 'ms': r.get('ms', 0)}
               for r in report.get('results', [])}
    run_id = time.strftime('%Y%m%d-%H%M%S')
    line = {'run_id': run_id,
            'ts': report.get('ts') or time.strftime('%Y-%m-%d %H:%M:%S'),
            'summary': report.get('summary', {}),
            'results': results}
    parent = os.path.dirname(HISTORY_PATH)
    if not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(HISTORY_PATH, 'a', encoding='utf-8') as f:
        f.write(json.dumps(line, ensure_ascii=False) + '\n')
    print('RECORDED: %s -> %s (%s cases)'
          % (run_id, os.path.basename(HISTORY_PATH), len(results)))
    return run_id


def load_history(path=None):
    path = path or HISTORY_PATH
    if not os.path.exists(path):
        return []
    runs = []
    with open(path, encoding='utf-8') as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                runs.append(json.loads(ln))
            except Exception:
                continue  # 坏行跳过（写入中断容错），不炸历史
    return runs


# ────────────────────────── flaky 检测与隔离 ──────────────────────────
def detect_flaky(runs=None, window=DEFAULT_WINDOW, threshold=FLIP_THRESHOLD):
    """滑动窗口逐用例统计状态翻转，返回 {case_id: flips}（仅 flips>=threshold）。"""
    runs = runs if runs is not None else load_history()
    runs = runs[-window:]
    seqs = {}
    for r in runs:
        for cid, info in r.get('results', {}).items():
            seqs.setdefault(cid, []).append(info['status'])
    flaky = {}
    for cid, seq in seqs.items():
        if len(seq) < 2:
            continue
        flips = 0
        cur = 0
        for i in range(1, len(seq)):
            a = seq[i - 1] == 'pass'
            b = seq[i] == 'pass'
            if a != b:
                cur += 1
                flips = max(flips, cur)
            else:
                cur = 0
        if flips >= threshold:
            flaky[cid] = flips
    return flaky


def update_quarantine(flaky, runs=None):
    """合并更新隔离清单：新 flaky 入册；连续稳定（近窗全 pass 且无翻转）出册。"""
    runs = runs if runs is not None else load_history()
    q = {}
    if os.path.exists(QUARANTINE_PATH):
        try:
            q = json.load(open(QUARANTINE_PATH, encoding='utf-8'))
        except Exception:
            q = {}
    for cid, flips in flaky.items():
        q[cid] = {'flips': flips, 'quarantined_at':
                  time.strftime('%Y-%m-%d %H:%M:%S')}
    # 出册：历史里该用例最近 window 轮全部 pass 且不在本轮 flaky
    recent = runs[-DEFAULT_WINDOW:]
    for cid in list(q.keys()):
        if cid in flaky:
            continue
        seq = [r['results'].get(cid, {}).get('status')
               for r in recent if cid in r.get('results', {})]
        if seq and all(s == 'pass' for s in seq) and len(seq) >= 3:
            del q[cid]
    parent = os.path.dirname(QUARANTINE_PATH)
    if not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(QUARANTINE_PATH, 'w', encoding='utf-8') as f:
        json.dump(q, f, ensure_ascii=False, indent=1)
    return q


def quarantined_ids():
    if not os.path.exists(QUARANTINE_PATH):
        return set()
    try:
        return set(json.load(open(QUARANTINE_PATH, encoding='utf-8')).keys())
    except Exception:
        return set()


# ────────────────────────── 趋势 ──────────────────────────
def trend(runs=None, last=10):
    runs = (runs if runs is not None else load_history())[-last:]
    return [{'run_id': r.get('run_id'), 'ts': r.get('ts'),
             'pass_rate': r.get('summary', {}).get('pass_rate', 0),
             'cases': r.get('summary', {}).get('cases', 0)}
            for r in runs]


# ────────────────────────── HTML 看板 ──────────────────────────
def _svg_spark(values, w=560, h=90, color='#2ecc71'):
    """pass_rate 折线 sparkline（内联 SVG 零依赖）。"""
    if not values:
        return ''
    mx, mn = 100.0, 0.0
    span = (mx - mn) or 1.0
    step = w / max(1, len(values) - 1)
    pts = []
    for i, v in enumerate(values):
        x = i * step
        y = h - (float(v) - mn) / span * (h - 12) - 6
        pts.append('%.1f,%.1f' % (x, y))
    poly = ' '.join(pts)
    return ('<svg width="%d" height="%d" style="background:#141824;'
            'border-radius:8px"><polyline points="%s" fill="none" '
            'stroke="%s" stroke-width="2"/><text x="8" y="16" '
            'fill="#8aa" font-size="11">pass_rate %%</text></svg>'
            % (w, h, poly, color))


def render_board(runs=None, out_path=None):
    runs = runs if runs is not None else load_history()
    q = quarantined_ids()
    t = trend(runs, last=len(runs) or 1)
    rate_series = [x['pass_rate'] for x in t]
    # 全用例最近状态热力表（取最近 12 轮）
    recent = runs[-12:]
    all_cases = []
    seen = set()
    for r in reversed(recent):
        for cid in r.get('results', {}):
            if cid not in seen:
                seen.add(cid)
                all_cases.append(cid)
    rows = []
    for cid in all_cases:
        cells = []
        for r in recent:
            st = r.get('results', {}).get(cid, {}).get('status', '-')
            bg = {'pass': '#1e4620', 'fail': '#5a1e1e', 'error': '#5a441e'}.get(st, '#222')
            mark = {'pass': '✓', 'fail': '✗', 'error': '!'}.get(st, '·')
            cells.append('<td style="background:%s;text-align:center">%s</td>' % (bg, mark))
        tag = ' <span style="color:#e67e22">[隔离]</span>' if cid in q else ''
        rows.append('<tr><td style="padding:2px 8px">%s%s</td>%s</tr>'
                    % (cid, tag, ''.join(cells)))
    qrows = ''.join('<li>%s — 翻转 %s 次，%s 入册</li>' % (
        c, d.get('flips'), d.get('quarantined_at')) for c, d in
        json.load(open(QUARANTINE_PATH, encoding='utf-8')).items()
        if os.path.exists(QUARANTINE_PATH)) or '<li>无</li>'
    html = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>评测趋势看板</title><style>
body{font-family:'Microsoft YaHei',sans-serif;background:#0d1117;color:#dfe6ee;margin:24px}
h1{font-size:20px} h2{font-size:15px;color:#8aa;margin-top:24px}
table{border-collapse:collapse;font-size:12px;background:#141824;border-radius:8px}
td{padding:2px 6px;border:1px solid #232a38}
.kpi{display:inline-block;margin-right:18px;padding:8px 14px;background:#141824;
border-radius:8px;font-size:13px}.kpi b{font-size:22px;color:#2ecc71}
</style></head><body>
<h1>评测趋势看板（E5 eval_history）</h1>
<div>
<span class="kpi">累计轮次 <b>%(runs)d</b></span>
<span class="kpi">最新 pass_rate <b>%(rate)s%%</b></span>
<span class="kpi">隔离区用例 <b style="color:#e67e22">%(quar)d</b></span>
</div>
<h2>pass_rate 趋势（近 %(shown)d 轮）</h2>
%(spark)s
<h2>用例状态热力表（近 %(rec)d 轮，✓过 ✗败 !错 ·未跑）</h2>
<table><tr><th style="text-align:left;padding:2px 8px">用例</th>%(hdr)s</tr>%(rows)s</table>
<h2>flaky 隔离区（连翻 %(thr)d 次入册；稳定 3 轮自动出册）</h2>
<ul>%(qrows)s</ul>
<p style="color:#667;font-size:11px">生成于 %(now)s · 数据源 %(src)s</p>
</body></html>""" % {
        'runs': len(runs), 'rate': rate_series[-1] if rate_series else 0,
        'quar': len(q), 'shown': len(t), 'spark': _svg_spark(rate_series),
        'rec': len(recent),
        'hdr': ''.join('<th>%s</th>' % r.get('run_id', '?')[-6:] for r in recent),
        'rows': ''.join(rows), 'thr': FLIP_THRESHOLD, 'qrows': qrows,
        'now': time.strftime('%Y-%m-%d %H:%M:%S'),
        'src': os.path.relpath(HISTORY_PATH, ROOT).replace('\\', '/')}
    out_path = out_path or BOARD_PATH
    parent = os.path.dirname(out_path)
    if not os.path.isdir(parent):
        os.makedirs(parent, exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        f.write(html)
    print('BOARD: %s' % out_path)
    return out_path


# ────────────────────────── CLI ──────────────────────────
def main(argv):
    if '--help' in argv or len(argv) < 2:
        print(__doc__)
        return 0
    cmd = argv[1]
    if cmd == 'record':
        if len(argv) < 3:
            print('usage: record <eval-report.json>')
            return 2
        record_report(argv[2])
        # 记录后顺手刷新 flaky 隔离与看板，一条命令完成闭环
        flaky = detect_flaky()
        q = update_quarantine(flaky)
        if flaky:
            print('FLAKY: %s' % {k: '%d连翻' % v for k, v in flaky.items()})
        print('QUARANTINE: %d 用例在册' % len(q))
        render_board()
        return 0
    if cmd == 'flaky':
        window = DEFAULT_WINDOW
        if '--window' in argv:
            window = int(argv[argv.index('--window') + 1])
        flaky = detect_flaky(window=window)
        print('FLAKY-WINDOW=%d: %s' % (window, flaky or '无'))
        q = update_quarantine(flaky)
        print('QUARANTINE: %s' % sorted(q.keys()))
        return 0
    if cmd == 'board':
        render_board()
        return 0
    if cmd == 'trend':
        last = 10
        if '--last' in argv:
            last = int(argv[argv.index('--last') + 1])
        for x in trend(last=last):
            print('%s  %s  pass_rate=%s%%  cases=%s'
                  % (x['run_id'], x['ts'], x['pass_rate'], x['cases']))
        return 0
    print('unknown cmd: %s' % cmd)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
