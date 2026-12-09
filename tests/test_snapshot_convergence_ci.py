# -*- coding: utf-8 -*-
"""L2/L4 快照收敛 CI 挂载壳（alpha 2026-12-06，组 collab_1796559674967_0c6e）。

真实测试体在 server/tests/test_snapshot_paths.py（23 断言脚本式，顶层 sys.exit）。
本壳用 subprocess 隔离 SystemExit，挂进统一 runner tests/run_tests.py：
  python tests/run_tests.py tests/test_snapshot_convergence_ci.py
"""
import subprocess
import sys

import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable or os.path.join(ROOT, 'python', 'python.exe')
TARGET = os.path.join(ROOT, 'server', 'tests', 'test_snapshot_paths.py')


def test_ci_snapshot_paths():
    r = subprocess.run([PY, '-S', TARGET], capture_output=True, timeout=120,
                       cwd=ROOT, env={**os.environ, 'PYTHONNOUSERSITE': '1'})
    out = (r.stdout or b'') + (r.stderr or b'')
    text = out.decode('utf-8', errors='replace')
    assert r.returncode == 0, 'snapshot regression failed rc=%s\n%s' % (r.returncode, text[-2000:])
    assert 'ALL_PASS' in text, 'ALL_PASS marker missing\n%s' % text[-2000:]
