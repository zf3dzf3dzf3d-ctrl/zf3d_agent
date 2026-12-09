# -*- coding: utf-8 -*-
"""annotation_gate - P2 增量注解门禁（评分卡 P2：新增函数必须带返回值注解）。

作者：bravo（2026-12-04，评分卡冲刺组 collab_1796334101476_218d 分工板 v1）
定位：独立可跑脚本，交由 alpha 评估合并进 run_checks.py / pre-commit 链；
      若接入高频快照路径，可参照 count_antipatterns.py 加 size+mtime 指纹缓存。

语义（照 type_baseline.py 的基线哲学，与反模式计数器同一思路）：
  - annotation_baseline.json 按【文件】锁定「带返回值注解的函数数」；
  - 基线内的文件：带注解函数数【只许涨不许降】（存量只许变好，曲线自然收敛）；
  - 基线外的新文件：全部函数必须 100% 带返回值注解（新增函数必须带注解）；
  - 现值 > 基线：自由（鼓励消化），下次 --baseline 可把存量写高；
  - AST 解析失败不归本门禁管（parse_errors 指标在 count_antipatterns 已执法）。

范围：只扫 server/ 与 tools/ 的产品 .py；test_*.py / tests/ 目录不强制
      （评分卡 P2 口径：定向投放核心路径，不做全仓一刀切）。

用法：
  py tools/quality/annotation_gate.py             # 检查（门禁步，退出码 0/1）
  py tools/quality/annotation_gate.py --baseline  # 重新锁定存量（需在报告里说明理由）
"""
import ast
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[2]
BASELINE = Path(__file__).resolve().parent / 'annotation_baseline.json'
SCAN_ROOTS = ('server', 'tools')
SKIP_DIR_NAMES = {'__pycache__', 'tests', 'test', 'archive', 'zf-trash', 'node_modules',
                  'data'}   # +data：server/data/ 是蜂群运行时生成物目录（同 count_antipatterns.py SKIP_DIRS 'data' 口径，2026-12-04 alpha），wt-m26a 等 worktree 副本不是产品源码，计入会把新文件指标打成永久假红


def _is_target(fp: Path) -> bool:
    if fp.suffix != '.py':
        return False
    parts = {p.lower() for p in fp.parts}
    if parts & SKIP_DIR_NAMES:
        return False
    return not fp.name.lower().startswith('test')


def count_file(fp: Path) -> Optional[Tuple[int, int]]:
    """返回 (函数总数, 带返回值注解数)；解析失败返回 None。"""
    try:
        tree = ast.parse(fp.read_text(encoding='utf-8'))
    except (SyntaxError, ValueError, UnicodeDecodeError):
        return None
    total = with_ret = 0
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            total += 1
            if node.returns is not None:
                with_ret += 1
    return total, with_ret


def scan_all() -> Dict[str, int]:
    cur = {}
    for root in SCAN_ROOTS:
        for fp in sorted((ROOT / root).rglob('*.py')):
            if not _is_target(fp):
                continue
            r = count_file(fp)
            if r is None:
                continue  # 语法坏文件由 parse_errors 门禁负责
            total, with_ret = r
            if total > 0:
                cur[str(fp.relative_to(ROOT)).replace('\\', '/')] = with_ret
    return cur


def compare(base: dict, cur: dict) -> Tuple[List[str], List[str]]:
    declined, new_bad = [], []
    for f, n in sorted(cur.items()):
        b = int(base.get(f, 0))
        if f not in base:
            # 新文件：无法判定"函数总数"历史值，用现值口径=全带注解才放行
            # （scan_all 已只录 total>0 的文件；若该文件有裸函数，其 with_ret<total，
            #  但基线没存 total——这里退化为"新文件必须 100% 注解"用二次扫描判定）
            r = count_file(ROOT / f)
            if r and r[0] > r[1]:
                new_bad.append('%s: 新文件 %d/%d 函数缺返回值注解（P2：新增函数必须带注解）'
                               % (f, r[0] - r[1], r[0]))
        elif n < b:
            declined.append('%s: 注解函数 %d → %d（存量只许涨不许降）' % (f, b, n))
    return declined, new_bad


def main() -> int:
    t0 = time.time()
    cur = scan_all()
    total_annot = sum(cur.values())
    if '--baseline' in sys.argv:
        BASELINE.write_text(json.dumps(dict(sorted(cur.items())), indent=1), encoding='utf-8')
        print('注解基线已锁定: %d 个文件 / %d 个带返回值注解的函数（%.0fs）'
              % (len(cur), total_annot, time.time() - t0))
        return 0
    if not BASELINE.exists():
        print('[SKIP] 无注解基线（首次请 --baseline 锁定）')
        return 0
    base = json.loads(BASELINE.read_text(encoding='utf-8'))
    declined, new_bad = compare(base, cur)
    print('== 注解门禁 ==（%.0fs，server+tools 共 %d 文件 / %d 个带注解函数）'
          % (time.time() - t0, len(cur), total_annot))
    for line in new_bad[:10]:
        print('  [新文件] ' + line)
    for line in declined[:10]:
        print('  [倒退] ' + line)
    if new_bad or declined:
        print('[FAIL] 注解门禁拦截: 新文件 %d、倒退 %d' % (len(new_bad), len(declined)))
        print('       处置：新文件补注解到 100%%；存量文件注解数只许涨。')
        return 1
    print('[OK] 注解门禁全绿（无裸奔新文件、无注解倒退）')
    return 0


if __name__ == '__main__':
    sys.exit(main())
