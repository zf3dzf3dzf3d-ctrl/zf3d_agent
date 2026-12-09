# -*- coding: utf-8 -*-
"""G02 修复契约测试（2026-12-01）：机器闸/审核失败必须让流水线退出码诚实化。

背景（PDF 报告 G02 故障）：九个失败场景的流水线退出码全部收敛到 0。
钉死契约（与 stage5 验收契约最终版对齐）：
  A swarm_gates._run_machine_gates note 载荷含 ok/failed/results（stage5 判定依据）
  B 闸失败去向三分支：
     B1 feed_review=False 且无 allow_fail → 无人把关，退出码 1
     B5 feed_review 默认开 → 交审核裁决（adjudicated='feed_review'），stage5 不再单判
  B3 审核开启轮耗尽未过 → 退出码 1（G02「审核失败退出 0」堵截）
  C allow_fail 显式放宽 → 照旧退出 0，留痕 adjudicated='allow_fail'（零回归红线）
  D 全部干净 → 退出码 0

无外部依赖：A 用真实 cmd /c exit N（无害瞬时），B/C/D 直接调 stage5 并
monkeypatch _REPORT_DIR 到系统临时目录 + _mirror_md 置空，不写仓库、不发模型请求。
用法：python tests/test_g02_exit_contract.py   （打印 PASS/FAIL，退出码 0=全过）
"""
import importlib.util
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'server'))   # swarm_pipeline 头部按裸名 import 同级模块

_fail = []


def check(name, cond, detail=''):
    print('[%s] %s %s' % ('PASS' if cond else 'FAIL', name, detail))
    if not cond:
        _fail.append(name)


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, str(ROOT / rel))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gates = _load('g02_gates', 'server/swarm_gates.py')
pipeline = _load('g02_pipeline', 'server/swarm_pipeline.py')

# ---------- A. gates note 载荷 ----------
_notes = []
gates._run_machine_gates(
    {'machine_gate': {'commands': [
        {'name': 'g_pass', 'cmd': 'cmd /c exit 0'},
        {'name': 'g_fail', 'cmd': 'cmd /c exit 3'}]}},
    str(ROOT), [], lambda n, d: _notes.append(d), lambda *a: None)
note = _notes[0] if _notes else {}
check('A1 note.ok=False', note.get('ok') is False, repr(note.get('ok')))
check('A2 note.failed=[g_fail]', note.get('failed') == ['g_fail'], repr(note.get('failed')))
check('A3 note.enabled=True', note.get('enabled') is True, repr(note.get('enabled')))
check('A4 results 不含 output', all('output' not in r for r in note.get('results', [])), '')

_notes2 = []
_ok2, _ = gates._run_machine_gates(
    {'machine_gate': {'commands': [{'name': 'g', 'cmd': 'cmd /c exit 0'}]}},
    str(ROOT), [], lambda n, d: _notes2.append(d), lambda *a: None)
check('A5 全过 ok=True/failed=[]', _ok2 is True and _notes2[0].get('failed') == [],
      'ok=%r' % _ok2)

# ---------- B/C/D. stage5 验收契约（隔离副作用） ----------
pipeline._REPORT_DIR = tempfile.mkdtemp(prefix='zf_g02_')
pipeline._mirror_md = lambda *a, **k: None


def _mk_report(mg_note):
    return {'id': 'g02test', 'goal': '契约测试', 'cwd': str(ROOT),
            'stages': {'machine_gate': mg_note} if mg_note else {}, 't0': time.time()}


def _run5(cfg, report, n_rv=0, review_pass=False, reviews=None, rounds=None):
    return pipeline._pipeline_stage5_summary(
        cfg, False, '', '契约目标', '裁决', reviews or [], report, str(ROOT),
        'g02test', rounds or [], lambda *a: None, lambda *a: None, lambda *a: None,
        n_rv=n_rv, review_pass=review_pass)


# B1 闸失败 + feed_review=False + 无 allow_fail → 无人把关 → 退出码 1
code1, rep1 = _run5({'machine_gate': {'feed_review': False, 'commands': [
    {'name': 'g_fail', 'cmd': 'x'}]}},
    _mk_report({'ok': False, 'failed': ['g_fail'], 'results': [{'name': 'g_fail', 'rc': 3}]}))
check('B1 无人把关退出码1', code1 == 1, 'code=%r' % code1)
check('B2 fail_reasons 含机器闸', any('机器闸' in r for r in rep1.get('fail_reasons', [])),
      str(rep1.get('fail_reasons'))[:120])

# B5 闸失败 + feed_review 默认开 → 交审核裁决，stage5 不单判（照旧 0）
code5, rep5 = _run5({'machine_gate': {'commands': [{'name': 'g_fail', 'cmd': 'x'}]}},
                    _mk_report({'ok': False, 'failed': ['g_fail'], 'results': []}))
check('B5 feed_review 裁决退出0', code5 == 0, 'code=%r' % code5)
check('B5b 留痕 adjudicated=feed_review',
      rep5.get('machine_gate_adjudicated') == 'feed_review',
      repr(rep5.get('machine_gate_adjudicated')))

# B3 审核开启轮耗尽未过 → 退出码 1
code3, rep3 = _run5({}, _mk_report({}), n_rv=2, review_pass=False,
                    reviews=['不合格'], rounds=[{'scores': [50]}])
check('B3 审核耗尽退出码1', code3 == 1, 'code=%r' % code3)
check('B4 fail_reasons 含审核', any('审核' in r for r in rep3.get('fail_reasons', [])),
      str(rep3.get('fail_reasons'))[:120])

# C allow_fail 显式放宽 → 照旧退出 0 + 留痕
codeC, repC = _run5({'machine_gate': {'commands': [
    {'name': 'g_fail', 'cmd': 'x', 'allow_fail': True}]}},
    _mk_report({'ok': False, 'failed': ['g_fail'], 'results': []}))
check('C1 allow_fail 照旧退出0', codeC == 0, 'code=%r' % codeC)
check('C2 留痕 adjudicated=allow_fail',
      repC.get('machine_gate_adjudicated') == 'allow_fail',
      repr(repC.get('machine_gate_adjudicated')))

# D 干净路径 → 退出码 0
codeD, _ = _run5({}, _mk_report({}), n_rv=2, review_pass=True,
                 reviews=['通过'], rounds=[{'scores': [90]}])
check('D 干净路径退出0', codeD == 0, 'code=%r' % codeD)

print('TOTAL FAIL: %d' % len(_fail))
sys.exit(1 if _fail else 0)
