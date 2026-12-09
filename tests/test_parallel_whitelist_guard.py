# -*- coding: utf-8 -*-
"""P2 并行白名单守卫（alpha 终审 2026-12-06，组 bb89）。

背景：READONLY_TOOLS 曾与 codex 引擎真实暴露工具名零交集（死代码），
且曾混入 task_list/long_plan/plan_batch 三件写工具（并发竞态风险）。
本套件锁住两条不变量，防未来漂移：
  G1 白名单 ∩ 引擎真实暴露集 非空（并行分支可达）
  G2 白名单不含已知写操作工具
跑法：python\\python.exe -X utf8 tests\\test_parallel_whitelist_guard.py
（由 tests/run_tests.py 收编：tests/run_tests.py tests/test_parallel_whitelist_guard.py）
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'server'))
os.environ.setdefault('ZF_PARALLEL_EXEC', '1')


def _engine_tool_names():
    from engines.codex_style.engine import get_tool_schemas
    names = []
    for s in get_tool_schemas():
        n = s.get('function', {}).get('name') or s.get('name') or ''
        if n:
            names.append(n)
    return set(names)


def test_guard_whitelist_intersects_engine_tools():
    """G1：白名单与引擎暴露集交集非空——并行分支生产可达。"""
    from engines.common.parallel_exec import READONLY_TOOLS
    names = _engine_tool_names()
    inter = names & READONLY_TOOLS
    assert inter, ('READONLY_TOOLS 与引擎暴露工具零交集，并行分支不可达（死代码）。'
                   'engine=%s whitelist=%s' % (sorted(names)[:8], sorted(READONLY_TOOLS)[:8]))


def test_guard_no_write_tools_in_whitelist():
    """G2：已知写操作工具禁止入白名单（并发两写会 git index.lock/半截快照）。"""
    from engines.common.parallel_exec import READONLY_TOOLS
    for w in ('task_list', 'long_plan', 'plan_batch', 'write_file', 'replace_text'):
        assert w not in READONLY_TOOLS, '写工具 %s 混入只读白名单' % w


def test_guard_codex_readonly_present():
    """G3：codex 引擎纯读件在白名单（终审并入件不被误删）。"""
    from engines.common.parallel_exec import READONLY_TOOLS
    for n in ('codex_read', 'codex_read_lines', 'codex_list_dir',
              'codex_diffstat', 'search_archive', 'swarm_status'):
        assert n in READONLY_TOOLS, 'codex 只读件 %s 从白名单丢失' % n


def test_guard_whitelist_all_readonly_in_engine():
    """G4：白名单内属于引擎暴露集的件，其实现必须无写副作用（抽样核验）。"""
    from engines.common.parallel_exec import READONLY_TOOLS
    t = open(os.path.join(ROOT, 'server', 'engines', 'codex_style', 'tools', '__init__.py'),
             encoding='utf-8', errors='ignore').read()
    import re
    for name in ('codex_read', 'codex_read_lines', 'codex_list_dir', 'codex_diffstat'):
        m = re.search(r'def ' + name + r'\(.*?(?=\ndef |\n@|\Z)', t, re.S)
        assert m, 'codex 工具 %s 实现未找到' % name
        body = m.group(0)
        bad = [l.strip()[:80] for l in body.splitlines()
               if re.search(r"open\([^)]*['\"][wa]\+?['\"]|\.write\(|os\.remove|os\.rename|shutil", l)]
        assert not bad, '%s 出现写副作用语句: %s' % (name, bad)


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    ok = 0
    for f in fns:
        try:
            f()
            print('PASS %s' % f.__name__)
            ok += 1
        except Exception as e:
            print('FAIL %s :: %s' % (f.__name__, e))
    print('TOTAL %d PASS %d FAIL %d' % (len(fns), ok, len(fns) - ok))
    sys.exit(0 if ok == len(fns) else 1)
