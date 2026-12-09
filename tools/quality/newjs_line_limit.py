# -*- coding: utf-8 -*-
"""
P1 前端解构·新 JS 行数上限门禁（delta 2026-12-04，交接 run_checks.py 接线人：alpha）
执法口径：public/js/modules/ 是「无构建体系」下的新代码区（原生 ES module），
  该区任一 .js 文件超过 LIMIT 行即红（exit 1）；目录外存量 JS 不在本门禁范围
  （存量巨石由 tools/quality/bigfile_check.py 的 js>2000 红线另管，双门互补）。
用法: python tools/quality/newjs_line_limit.py
接线: run_checks.py 检查序列中 subprocess 调用本脚本，退出码非 0 即整检失败。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ZONE = ROOT / 'public' / 'js' / 'modules'
LIMIT = 800


def main() -> int:
    if not ZONE.is_dir():
        print('[newjs_line_limit] 试点区不存在（尚未创建 public/js/modules/），跳过')
        return 0
    bad = []
    files = sorted(ZONE.rglob('*.js'))
    for p in files:
        try:
            n = sum(1 for _ in open(p, 'rb'))
        except OSError:
            continue
        rel = p.relative_to(ROOT)
        print('%s %6d 行  %s' % ('OK  ' if n <= LIMIT else 'OVER', n, rel))
        if n > LIMIT:
            bad.append((rel, n))
    print('=== 新 JS 行数门禁（public/js/modules/ 上限 %d 行，共 %d 个文件）===' % (LIMIT, len(files)))
    if bad:
        print('[FAIL] 超限 %d 个：' % len(bad))
        for rel, n in bad:
            print('  %s = %d 行（>%d），请拆分或移回存量区评审' % (rel, n, LIMIT))
        return 1
    print('[PASS] 全部达标')
    return 0


if __name__ == '__main__':
    sys.exit(main())
