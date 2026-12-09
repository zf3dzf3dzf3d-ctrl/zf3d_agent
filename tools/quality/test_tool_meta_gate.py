#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_tool_meta_gate.py — 工具元数据棘轮门禁单测（alpha 车道 2026-12-06）。

策略：不启动子进程、不改门禁源码，直接 import 门禁模块并 monkeypatch 其
BASELINE / _load_declared / M_report_all 三个接缝，逐行为断言。
覆盖：基线缺失自建、无回退绿、回退拦截(1)、增量上调、--reset 强制重建、
基线损坏自愈、bootstrap 瞬态阻尼重试（一次抖动过/连续炸 fail-closed）。

用法：python\\python.exe tools\\quality\\test_tool_meta_gate.py   # 全绿打印 ALL_GREEN
"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tool_meta_gate as G

_checks = []


def ok(cond, msg):
    _checks.append((bool(cond), msg))
    assert cond, f'FAIL: {msg}'


class _Sandbox:
    """隔离沙箱：临时基线文件 + 可编程的注册表假数据。"""

    def __init__(self, declared, total_extra=()):
        self.dir = tempfile.TemporaryDirectory()
        self.path = Path(self.dir.name) / 'tool_meta_baseline.json'
        self.declared = dict(declared)          # {名: 元数据} 显式声明
        self.derived = {n: {'derived': True} for n in total_extra}  # derived 标志件（计入总数不计入声明）
        self.boom_times = 0                     # >0 时 _load_declared 先炸 N 次
        self._orig = (G.BASELINE, G._load_declared, G.M_report_all)

    def __enter__(self):
        G.BASELINE = self.path
        # 关键接缝：门禁 _load_declared 内部 `import tool_registry_meta as M` 拿到的是
        # 同一模块对象 → 替换其 get_registry 属性即可注入假注册表，且门禁自身的
        # except+sleep(2)+重试阻尼逻辑原封不动被测到。
        import tool_registry_meta as TRM
        self._trm = TRM
        self._orig_get = TRM.get_registry
        self._orig_baseline = G.BASELINE

        class _FakeReg:
            def report(self_inner):
                if self.boom_times > 0:
                    self.boom_times -= 1
                    raise RuntimeError('simulated transient AST intermediate state')
                return {'tools': dict(self.declared, **self.derived)}
        TRM.get_registry = lambda: _FakeReg()
        return self

    def __exit__(self, *exc):
        self._trm.get_registry = self._orig_get
        G.BASELINE = self._orig_baseline
        self.dir.cleanup()


def _run_main(args=()):
    """捕获 main() 的退出码与 stdout。"""
    import io
    import contextlib
    buf = io.StringIO()
    argv_backup = sys.argv
    sys.argv = ['tool_meta_gate.py'] + list(args)
    t0 = time.time()
    try:
        with contextlib.redirect_stdout(buf):
            rc = G.main()
    finally:
        sys.argv = argv_backup
    assert time.time() - t0 < 30, 'main() 疑似死循环'
    return rc, buf.getvalue()


A = {'risk': 'high', 'rw': 'w', 'idempotent': False}
B = {'risk': 'low', 'rw': 'r', 'idempotent': True}
DECLARED = {'tool_a': A, 'tool_b': B}
DERIVED = ('tool_x', 'tool_y')

# ── 用例 1：基线缺失 → 自动建基线（绿，退出 0） ─────────────────
with _Sandbox(DECLARED, DERIVED) as sb:
    rc, out = _run_main()
    ok(rc == 0, '基线缺失时自建基线且退出码 0')
    ok('自建' in out or '基线' in out, f'自建提示语出现（out 头部: {out[:80]!r}）')
    data = json.loads(sb.path.read_text(encoding='utf-8'))
    ok(data['min_declared'] == 2, '基线 min_declared=2')
    ok(sorted(data['declared_tools']) == ['tool_a', 'tool_b'], 'declared_tools 恰为声明名单')
    ok('tool_x' not in data['declared_tools'], 'derived 工具不混入基线')
    ok(bool(data.get('note')), '基线带说明 note')

# ── 用例 2：无变化 → 绿，且基线文件不被重写（mtime 不变） ────────
with _Sandbox(DECLARED, DERIVED) as sb:
    _run_main()  # 先建基线
    m0 = sb.path.stat().st_mtime_ns
    time.sleep(0.01)
    rc, out = _run_main()
    ok(rc == 0, '无变化退出码 0')
    ok('无回退' in out, '无回退提示')
    ok(sb.path.stat().st_mtime_ns == m0, '无变化时不重写基线文件')

# ── 用例 3：声明回退 → 拦截（退出 1），基线不被下调 ─────────────
with _Sandbox(DECLARED, DERIVED) as sb:
    _run_main()
    del sb.declared['tool_b']  # 模拟 handler 的 TOOL_META 被删
    rc, out = _run_main()
    ok(rc == 1, '回退被拦截退出码 1')
    ok('tool_b' in out, '拦截信息点名丢失声明 tool_b')
    data = json.loads(sb.path.read_text(encoding='utf-8'))
    ok(data['min_declared'] == 2 and 'tool_b' in data['declared_tools'],
       '基线地板不被回退下调')

# ── 用例 4：新增声明 → 棘轮自动上调 ────────────────────────────
with _Sandbox(DECLARED, DERIVED) as sb:
    _run_main()
    sb.declared['tool_c'] = {'risk': 'medium', 'rw': 'rw', 'idempotent': False}
    rc, out = _run_main()
    ok(rc == 0, '新增声明退出码 0')
    ok('棘轮上调' in out and 'tool_c' in out, '棘轮上调提示点名新声明')
    data = json.loads(sb.path.read_text(encoding='utf-8'))
    ok(data['min_declared'] == 3, '棘轮上调后 min_declared=3')
    ok('tool_c' in data['declared_tools'], '新声明入基线名单')

# ── 用例 5：--reset 经审核强制重建（收紧到更小名单，以此证明重建发生） ──
with _Sandbox(DECLARED, DERIVED) as sb:
    _run_main()
    del sb.declared['tool_b']
    rc, out = _run_main(args=['--reset'])
    ok(rc == 0, '--reset 重建退出码 0')
    data = json.loads(sb.path.read_text(encoding='utf-8'))
    ok(data['min_declared'] == 1, '--reset 按当前现实重建 min_declared=1')

# ── 用例 6：基线损坏（非法 JSON）→ 自愈重建且退出 0 ──────────────
with _Sandbox(DECLARED, DERIVED) as sb:
    _run_main()
    sb.path.write_text('{corrupted!!', encoding='utf-8')
    rc, out = _run_main()
    ok(rc == 0, '基线损坏时自愈且退出码 0')
    ok('损坏' in out or '重建' in out, '自愈提示语出现')
    data = json.loads(sb.path.read_text(encoding='utf-8'))
    ok(data['min_declared'] == 2, '自愈后基线恢复 2 声明')

# ── 用例 7：bootstrap 瞬态阻尼——炸 1 次→重试过（绿）；连炸→fail-closed ──
with _Sandbox(DECLARED, DERIVED) as sb:
    _run_main()
    sb.boom_times = 1
    t0 = time.time()
    rc, out = _run_main()
    ok(rc == 0, '单次瞬态抖动被阻尼重试吸收（绿）')
    ok(time.time() - t0 >= 1.5, '重试前有阻尼等待（非立即假绿）')

with _Sandbox(DECLARED, DERIVED) as sb:
    _run_main()
    sb.boom_times = 2
    rc, out = _run_main()
    ok(rc == 1, '连续瞬态 fail-closed：拦截退出码 1（main 兜底形态）')

# ── 用例 8：声明率提示行 ──────────────────────────────────────
with _Sandbox(DECLARED, DERIVED) as sb:
    _run_main()
    rc, out = _run_main()
    ok('2/4=' in out, '声明率按 显式/总数 计算（2/4）')

# ── 汇总 ─────────────────────────────────────────────────────
passed = sum(1 for c, _ in _checks if c)
print(f'PASS {passed}/{len(_checks)} 断言')
assert passed == len(_checks), f'有断言未过: {[m for c, m in _checks if not c]}'
print('ALL_GREEN')
