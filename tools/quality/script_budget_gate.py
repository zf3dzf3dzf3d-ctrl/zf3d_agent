# -*- coding: utf-8 -*-
"""
P1 架构天花板·index.html 标签预算棘轮门禁 v2（alpha 2026-12-05 缺陷修复轮）
执法口径：public/index.html 的静态 <script src=...> 标签数不得超过棘轮基线；
  基线落盘 script_budget_ratchet.json（与本脚本同目录，并入 git，唯一放松通道=改该文件+commit 说明理由）。

真棘轮语义（修复 v1 硬编码 BUDGET=241 的「5 个标签免费回弹空间」缺陷，charlie 篡改实测暴露）：
  - 首跑（状态文件缺失）→ 自举：基线锁定为当前实测数（2026-12-05 = 236），并入 git，此后任何上涨即 RED；
  - 计数下降 → 基线自动收紧（治理红利锁死，免管理），打印 [TIGHTENED]；
  - 计数上涨 → [RED] 退出码 1。新功能三选一：
      ① 并入既有 bundle 组（改 bundle_groups.json 后 bundle_assets.py --plan/--apply + hash_assets.py --fix）
      ② public/js/modules/ 新代码区（原生 ES module，另有 newjs_line_limit.py 800 行门禁）
      ③ 申请放松：改状态文件 budget 字段为新值，commit message 写明理由（唯一上涨通道，git diff 全程可见）。
  - 状态文件损坏（非法 json）→ 退出码 1 fail-closed，提示 git 恢复；绝不静默重锚基线。

用法: python tools/quality/script_budget_gate.py
接线: scripts/run_checks.py step_script_budget() 子进程调用；单测 tests/test_script_budget_gate.py
  （step_script_tests 的 test_*.py glob 自动收编，改动本门禁行为必须保持该测试全绿）。
"""
import datetime
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / 'public' / 'index.html'
STATE = Path(__file__).resolve().parent / 'script_budget_ratchet.json'


def count_scripts(html: str) -> int:
    """静态外链 script 标签计数（统计口径与 v1 完全一致，篡改对比口径不变）。"""
    return len(re.findall(r'<script[^>]*\bsrc=', html))


def _write_state(budget: int, note: str) -> None:
    STATE.write_text(json.dumps({
        'budget': budget,
        'locked': datetime.datetime.now().strftime('%Y-%m-%d %H:%M'),
        'note': note,
    }, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def main() -> int:
    html = INDEX.read_text(encoding='utf-8')
    n = count_scripts(html)

    if not STATE.exists():
        _write_state(n, '首跑自举：基线锁定为当时实测数（v2 自举棘轮）')
        budget = n
        print('[script-budget][INIT] 首跑自举：基线锁定 %d（状态文件并入 git，此后任何上涨即 RED）' % n)
    else:
        try:
            budget = int(json.loads(STATE.read_text(encoding='utf-8'))['budget'])
        except (ValueError, TypeError, KeyError):
            print('[script-budget][RED] 状态文件 %s 损坏（非法 json）——请 git restore 该文件，门禁拒读不静默重锚' % STATE.name)
            return 1

    print('[script-budget] index.html 静态 script 标签 = %d / 棘轮基线 %d' % (n, budget))
    if n > budget:
        print('[script-budget][RED] 超预算 +%d —— 三选一：并入 bundle 组 / modules 区 / 申请放松（改 %s budget 字段）'
              % (n - budget, STATE.name))
        return 1
    if n < budget:
        print('[script-budget][TIGHTENED] 计数下降 %d → %d，基线自动收紧（治理红利锁死）' % (budget, n))
        _write_state(n, '计数下降自动收紧')
        budget = n
    print('[script-budget][GREEN] 达标（余量 %d）' % (budget - n))
    return 0


if __name__ == '__main__':
    sys.exit(main())
