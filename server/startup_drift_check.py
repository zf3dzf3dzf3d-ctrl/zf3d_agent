from typing import Any  # charlie: annotation_gate 红盘修复 2026-12-05
#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""startup_drift_check.py — 启动防漂移检查钩子（bravo 2026-12-04，对齐矩阵·同步机制3落地）

背景：i内核后台化改造期间（用户令2026-12-04），主对话引擎与 i内核无头线双线并进，
工具集（tools-defs-categories.js）与组账本（collab_channel.py）是两线的公共地基。
任何一侧改动若未同步登记，启动即报 DRIFT，防止两线各自漂移。

检查两项：
  1) 工具集基线：public/js/tools-defs-categories.js 各分类工具数 vs server/drift_baseline.json
     （node 实扫，口径=global.D.categories[k].tools.length）
  2) 组账本唯一真源：`def create_team(` 签名定义点必须且只能在白名单
     plugins/route.collab/collab_channel.py（全项目扫描，排除大目录；正则不误伤 create_team_tool）

用法：
  python\\python.exe server\\startup_drift_check.py                    # 校验 → PASS(exit 0)/DRIFT(exit 1)
  python\\python.exe server\\startup_drift_check.py --update-baseline  # 确认漂移为预期变更后刷新基线
首跑无基线时自动生成基线并报 BASELINE_CREATED(exit 0)。
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE_PATH = os.path.join(ROOT, 'server', 'drift_baseline.json')
TOOLDEFS_REL = os.path.join('public', 'js', 'tools-defs-categories.js')
TOOLDEFS_ABS = os.path.join(ROOT, TOOLDEFS_REL)
SIGNATURE = re.compile(r'^def create_team\(', re.M)
WHITELIST = ['plugins\\route.collab\\collab_channel.py']
SKIP_DIRS = {'.git', 'node_modules', '__pycache__', 'python', 'backup', 'logs', 'data', 'uploads'}
MAX_FILE_BYTES = 2 * 1024 * 1024  # 跳过 >2MB 的大文件，防扫库卡顿

NODE_SNIPPET = (
    "global.window={registerToolDefs:o=>global.D=o};"
    "require('./public/js/tools-defs-categories.js');"
    "for(const[k,v]of Object.entries(global.D.categories))"
    "console.log(k+' '+v.tools.length)"
)


def read_current_tool_counts() -> Any:
    """node 实扫工具定义真源，返回 {分类名: 工具数}"""
    r = subprocess.run(['node', '-e', NODE_SNIPPET], cwd=ROOT,
                       capture_output=True, text=True, timeout=60,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
    if r.returncode != 0:
        raise RuntimeError('node 扫描失败: %s' % (r.stderr or r.stdout).strip()[:300])
    counts = {}
    for line in r.stdout.strip().splitlines():
        parts = line.rsplit(' ', 1)
        if len(parts) == 2 and parts[1].isdigit():
            counts[parts[0]] = int(parts[1])
    if not counts:
        raise RuntimeError('node 扫描输出为空，无法建立工具数基线')
    return counts


def scan_create_team_defs() -> Any:
    """全项目扫描 def create_team( 定义点（排除大目录），返回相对路径列表"""
    hits = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if not fn.endswith('.py') or fn.endswith('.bak'):
                continue
            fp = os.path.join(dirpath, fn)
            try:
                if os.path.getsize(fp) > MAX_FILE_BYTES:
                    continue
                with open(fp, 'r', encoding='utf-8', errors='ignore') as f:
                    if SIGNATURE.search(f.read()):
                        hits.append(os.path.relpath(fp, ROOT))
            except OSError:
                continue
    return sorted(hits)


def load_baseline() -> Any:
    if os.path.exists(BASELINE_PATH):
        with open(BASELINE_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None


def write_baseline() -> Any:
    data = {
        'created_by': 'startup_drift_check.py',
        'created_at': __import__('datetime').datetime.now().isoformat(timespec='seconds'),
        'tool_counts': read_current_tool_counts(),
        'tooldefs_source': TOOLDEFS_REL.replace('\\', '/'),
        'create_team_whitelist': [w.replace('\\', '/') for w in WHITELIST],
    }
    with open(BASELINE_PATH, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return data


def main() -> Any:
    update_only = '--update-baseline' in sys.argv
    print('=== 启动防漂移检查（对齐矩阵·同步机制3） ===')
    print('项目根: %s' % ROOT)

    if update_only:
        data = write_baseline()
        print('[update] 基线已刷新 → %s' % os.path.relpath(BASELINE_PATH, ROOT))
        print('[update] tool_counts = %s' % json.dumps(data['tool_counts'], ensure_ascii=False))
        print('=== BASELINE_UPDATED (exit 0) ===')
        return 0

    baseline = load_baseline()
    drifts = []

    # [1/2] 工具集基线
    print('[1/2] 工具集基线（%s）' % TOOLDEFS_REL.replace('\\', '/'))
    try:
        current = read_current_tool_counts()
    except RuntimeError as e:
        print('  ✗ %s' % e)
        return 1
    if baseline is None:
        data = write_baseline()
        print('  ○ 首跑无基线 → 已生成（tool_counts = %s）' % json.dumps(data['tool_counts'], ensure_ascii=False))
        print('=== BASELINE_CREATED (exit 0) ===')
        return 0
    base_counts = baseline.get('tool_counts', {})
    for k in sorted(set(current) | set(base_counts)):
        c, b = current.get(k), base_counts.get(k)
        if c != b:
            drifts.append('工具集漂移: 分类[%s] 基线=%s 现值=%s' % (k, b, c))
    if not drifts:
        print('  ✓ OK  %s' % json.dumps(current, ensure_ascii=False))

    # [2/2] 组账本唯一真源
    print('[2/2] 组账本唯一真源断言（def create_team( 白名单唯一）')
    hits = scan_create_team_defs()
    wl_norm = set(w.replace('\\', '/') for w in WHITELIST)
    hits_norm = set(h.replace('\\', '/') for h in hits)
    wl_disp = ' / '.join(wl_norm)
    if hits_norm == wl_norm:
        print('  ✓ OK  def create_team → %s' % wl_disp)
    else:
        extra = sorted(hits_norm - wl_norm)
        missing = sorted(wl_norm - hits_norm)
        if extra:
            drifts.append('组账本漂移: def create_team 出现白名单外定义点: %s（组账本必须唯一真源，勿另起炉灶）' % ', '.join(extra))
        if missing:
            drifts.append('组账本漂移: 白名单文件签名丢失（def create_team 不在 %s）' % wl_disp)

    if drifts:
        for d in drifts:
            print('  ✗ DRIFT  %s' % d)
        print('处理：改动为预期变更 → python server\\startup_drift_check.py --update-baseline 刷新基线并同步对齐矩阵；')
        print('      非预期 → 回滚改动。')
        print('=== DRIFT (%d 项, exit 1) ===' % len(drifts))
        return 1

    print('=== PASS (exit 0) ===')
    return 0


if __name__ == '__main__':
    sys.exit(main())
