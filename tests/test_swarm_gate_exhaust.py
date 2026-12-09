# -*- coding: utf-8 -*-
"""蜂群审核门禁「耗尽即放行」fail-closed 回归（2026-12-07·审计第3项收口）。

背景：内部审计第3项指出 swarm_pipeline.py:572 max_review_rounds 轮次兜底「耗尽即放行」，
等于门禁可以靠「一直不达标」绕过。G02（2026-12-01）已让 stage5 对未通过返回退出码 1；
本次收口最后残余：
  ① stage4 轮耗尽未达标时日志/审计 verdict 不再自称「放行/forced_pass」，
     改为「未通过·升级人工接管」（verdict=escalated_on_max_rounds）——放行与通过分开记；
  ② stage4 尾 worktree 合回加闸：验收未通过（_gate_pass=False 且未显式
     allow_unpassed_review）不再合回主工作区，保留现场供人工接管——
     杜绝「验收失败但改动照样落地」。

用法：python\\python.exe -m pytest tests/test_swarm_gate_exhaust.py -q
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, 'server')
for _p in (SERVER, ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import swarm_pipeline as sp  # noqa: E402

_SRC = open(os.path.join(SERVER, 'swarm_pipeline.py'), encoding='utf-8').read()


def test_source_failclosed_wiring():
    """静态闸：fail-closed 三处接线在位，旧的「耗尽即放行」痕迹已清除。"""
    # ① merge 闸：验收未通过不合回（显式 allow_unpassed_review 除外）
    assert "_gate_pass or bool(cfg.get('allow_unpassed_review'))" in _SRC, \
        'worktree 合回闸缺失：验收未通过仍会无条件合回主工作区'
    assert 'review_not_passed_escalated' in _SRC, 'worktree 扣留留痕缺失'
    # ② verdict 措辞：不再自称 forced_pass（放行）
    assert 'escalated_on_max_rounds' in _SRC, '升级人工 verdict 缺失'
    assert 'forced_pass_on_max_rounds' not in _SRC, '旧「耗尽即放行」verdict 残留'
    # ③ stage5 验收契约在位（G02）：未通过且未显式放宽 → fail_reasons → exit 1
    assert "not review_pass and not bool(cfg.get('allow_unpassed_review'))" in _SRC, \
        'stage5 验收契约被移除'


def _run_stage5(review_pass, cfg=None, n_rv=2):
    report = {'t0': time.time(), 'stages': {}}
    rc, rep = sp._pipeline_stage5_summary(
        cfg=cfg or {}, do_sum=False, m_rv='', goal='pytest 门禁回归', verdict='收口',
        reviews=[], report=report, cwd=ROOT, session_id='pytest-gate-exhaust',
        review_rounds=[{'round': 1, 'scores': [70], 'pass': False}],
        persist=lambda *a, **k: None, note_stage=lambda *a, **k: None,
        log=lambda *a, **k: None, n_rv=n_rv, review_pass=review_pass)
    return rc, rep


def test_stage5_unpassed_exit_1():
    """审核轮耗尽未通过（无放宽配置）→ 退出码 1，fail_reasons 写明审核未通过。"""
    rc, rep = _run_stage5(review_pass=False)
    assert rc == 1, '未通过验收必须退出码 1（fail-closed），实测 %s' % rc
    assert any('审核' in r for r in (rep.get('fail_reasons') or [])), \
        'fail_reasons 未写明审核未通过: %s' % rep.get('fail_reasons')


def test_stage5_unpassed_with_explicit_allow_relaxed():
    """显式 allow_unpassed_review=True → 保留放宽语义（零回归），退出码 0。"""
    rc, _ = _run_stage5(review_pass=False, cfg={'allow_unpassed_review': True})
    assert rc == 0, '显式放宽项必须照旧返回 0（G02 零回归承诺），实测 %s' % rc


def test_stage5_passed_exit_0():
    """审核通过 → 退出码 0，无 fail_reasons。"""
    rc, rep = _run_stage5(review_pass=True)
    assert rc == 0
    assert not rep.get('fail_reasons')
