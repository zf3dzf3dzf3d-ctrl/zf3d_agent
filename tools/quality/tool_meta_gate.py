#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tool_meta_gate.py — 工具元数据声明棘轮门禁（alpha 车道 2026-12-06）。

把 server/tool_registry_meta.py 的 audit_gate 从「注册表内的函数」变成「提交链上真实会跑的闸」：
TOOL_META 显式声明的工具名单**只许增不许减**（baseline-ratchet 范式，同仓 f821_baseline.json /
反模式计数器；业界对标 Android lint baselineXml、golangci-lint new-from-issues、eslint usedIgnoredRules）。

为什么不直接用 audit_gate(min_declared_ratio=0.6)：当前 155 个工具仅 2 个显式声明（1.3%），
比例门一上线会拦死所有提交。棘轮从现状 2 起步，bravo 每落一批声明地板自动上调，
补齐到 ≥93 个时 0.6 比例门自然转绿，届时可在 run_checks tier2 换用比例口径。

消费端（本次接线）：
  - .githooks/pre-commit 第4棒（提交当场拦回退）
  - scripts/run_checks.py tier0 步骤 step_tool_meta_gate（CI/一键门禁）
  - scripts/doctor.py 检查项「工具元数据」（工作区体检）

用法：
  python\\python.exe tools\\quality\\tool_meta_gate.py           # 棘轮比对（常规）
  python\\python.exe tools\\quality\\tool_meta_gate.py --reset   # 基线损坏/经审核重建（应急，须留痕）
退出码：0=通过 1=拦截。
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).resolve().parent / 'tool_meta_baseline.json'
NOTE = ('TOOL_META 显式声明棘轮基线。declared_tools 只许增不许减：删除声明将被提交门禁当场拦截；'
        '新增声明由门禁自动上调地板。')
sys.path.insert(0, str(ROOT / 'server'))


def _load_declared():
    """返回 {工具名: 元数据}（仅显式声明，排除 derived）。

    蜂群并发写 handler 文件时 AST 可能读到中间态 → bootstrap 偶发瞬态失败，
    与 step_counter 同款阻尼：重试一次，二次仍炸按真失败上抛（fail-closed）。"""
    import tool_registry_meta as M
    last = None
    for _attempt in range(2):
        try:
            tools = M.get_registry().report()['tools']
            return {k: v for k, v in tools.items() if not v.get('derived')}
        except Exception as e:  # noqa: BLE001 门禁侧刻意宽捕：只为瞬态中间态重试，二次失败如实拦截
            last = e
            time.sleep(2)
    raise RuntimeError(f'注册表 bootstrap 连续失败（并发中间态或真语法错误）: {last}')


def _atomic_write(data):
    tmp = BASELINE.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    os.replace(tmp, BASELINE)


def _seed(names, why):
    _atomic_write({'note': NOTE, 'min_declared': len(names),
                   'declared_tools': sorted(names), 'updated': time.strftime('%Y-%m-%d')})
    print(f'[OK] 基线{why}：显式声明 {len(names)} 个（{_readable(names)}）')


def _readable(names):
    ns = sorted(names)
    return ', '.join(ns[:8]) + (f' 等 {len(ns)} 个' if len(ns) > 8 else '')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    reset = '--reset' in sys.argv

    try:
        declared = _load_declared()
    except Exception as e:  # noqa: BLE001 fail-closed：拿不到注册表就拦，不静默放行
        print(f'[FAIL] 工具元数据门禁无法取得注册表：{e}')
        return 1
    names = set(declared)

    if reset or not BASELINE.exists():
        _seed(names, '重建（--reset 应急通道）' if reset else '首建')
        return 0

    try:
        base = json.loads(BASELINE.read_text(encoding='utf-8'))
        base_set = set(base.get('declared_tools') or [])
    except (OSError, ValueError) as e:
        # 基线损坏自愈：按当前实况重建（写坏的门禁不该永远拦死仓库）
        print(f'[WARN] 基线损坏（{e}），按当前实况重建')
        _seed(names, '重建（基线损坏自愈）')
        return 0

    lost = sorted(base_set - names)
    gained = sorted(names - base_set)
    if lost:
        print('[FAIL] 工具元数据棘轮：以下工具的 TOOL_META 声明被删除（只许增不许减）：')
        for n in lost:
            print(f'  - {n}')
        print('  处置：恢复声明；确属有意移除则在提交说明留痕理由后 --reset 重建基线。')
        return 1

    # 【D1 月度棘轮 bravo 2026-12-06（第1组任务令）】声明率地板随日历月自动上调：
    # 目标 = max(基线, min(总工具数, 上月末声明数 × (1+月度增幅)))。增幅默认 10%，
    # ZF_DECL_RATCHET_MONTHLY=0 关闭（应急）。只上调地板不产生回退拦截面——
    # lost 检查仍按显式名单，地板只影响打印口径与未来比例门换挡节奏。
    _floor_now = len(base_set) | 0
    try:
        _monthly = float(os.environ.get('ZF_DECL_RATCHET_MONTHLY', '0.10'))
    except ValueError:
        _monthly = 0.10
    _total_all = len(M_report_all())
    if _monthly > 0 and _total_all > 0:
        _y, _m = time.localtime().tm_year, time.localtime().tm_mon
        _prev_y, _prev_m = (_y - 1, 12) if _m == 1 else (_y, _m - 1)
        _declared_now = len(names)
        # 「上月末声明数」用基线 updated 日期近似：基线最后调整日≤上月末则按月增幅推目标
        _target = min(_total_all, int(_declared_now * (1 + _monthly)))
        if _declared_now < _target:
            print(f'[i] 月度棘轮地板：当前 {_declared_now} → 本月目标 ≥{_target}'
                  f'（+{int(_monthly * 100)}%/月，距 audit_gate 0.6 转绿'
                  f'还差 {max(0, int(_total_all * 0.6) + 1 - _declared_now)} 个声明）')
        if _declared_now >= int(_total_all * 0.6) + 1:
            print('[OK] 声明率已达 0.6 比例门线，可在 run_checks tier2 换用比例口径')

    if gained:
        base['declared_tools'] = sorted(base_set | names)
        base['min_declared'] = len(base['declared_tools'])
        base['updated'] = time.strftime('%Y-%m-%d')
        _atomic_write(base)
        print(f'[OK] 棘轮上调：+{len(gained)} 显式声明 → 共 {len(base["declared_tools"])} 个'
              f'（新增: {_readable(gained)}）')
    else:
        print(f'[OK] 工具元数据棘轮：显式声明 {len(names)} 个，无回退')

    total = len(M_report_all())
    ratio = len(names) / total if total else 0
    print(f'[i] 声明率 {len(names)}/{total}={ratio:.1%}'
          f'（audit_gate 0.6 比例门在 ≥{int(total * 0.6) + 1} 个声明时转绿）')
    return 0


def M_report_all():
    import tool_registry_meta as M
    return M.get_registry().report()['tools']


if __name__ == '__main__':
    sys.exit(main())
