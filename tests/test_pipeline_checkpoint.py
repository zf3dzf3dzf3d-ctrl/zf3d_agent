# -*- coding: utf-8 -*-
"""tests/test_pipeline_checkpoint.py - 工作流编排·阶段级持久检查点 测试

[世界级编排攻坚 2026-12-06 bravo] 覆盖：
  T1 惰性建表三表齐全（workflow_runs/nodes/events）
  T2 run_start/node_done/get_run/has 闭环
  T3 build_recovery_plan 恢复矩阵（无cp零回归 / 复用converge / 复用build / 复用review /
     用户显式裁决优先 / 未开resume_from_checkpoint零回归）
  T4 体积护栏 _cap_json（超64KB截断）
  T5 run_finish + 崩溃对账 reconcile_interrupted_runs（含事件留痕）
  T6 成功收口 clear_run 清三表
  T7 checkpoint_summary API 摘要
  T8 swarm_pipeline.run_pipeline 新参数签名（inspect）
运行：python tests/test_pipeline_checkpoint.py（隔离：monkeypatch db.get_db → 临时库）
"""
import json
import os
import sqlite3
import sys
import tempfile
import inspect

_SERVER = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'server'))
sys.path.insert(0, _SERVER)

import db as _db                    # noqa: E402
import pipeline_checkpoint as pc    # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=''):
    global PASS, FAIL
    if cond:
        PASS += 1
        print('  PASS %s %s' % (name, extra))
    else:
        FAIL += 1
        print('  FAIL %s %s' % (name, extra))


def main():
    # ---------- 隔离环境：临时 sqlite + monkeypatch db.get_db ----------
    tmpdir = tempfile.mkdtemp(prefix='zf_cp_test_')
    dbpath = os.path.join(tmpdir, 'test.sqlite')
    conn = sqlite3.connect(dbpath)
    conn.row_factory = sqlite3.Row
    _db.get_db = lambda: conn   # store 内部函数级 import db，运行期取到 patched 版

    store = pc.DbCheckpointStore()

    print('[T1] 惰性建表三表齐全')
    store.run_start('job-t1', goal='测试目标')
    for tbl in ('workflow_runs', 'workflow_nodes', 'workflow_events'):
        cur = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (tbl,))
        ok(cur.fetchone() is not None, 'table:%s' % tbl)

    print('[T2] run_start/node_done/get_run/has 闭环')
    ok(store.has('job-t1') is False, '空run无done节点不可恢复')
    store.node_done('job-t1', 'converge', {'verdict': '裁决文本', 'plans': ['p1']})
    ok(store.has('job-t1') is True, 'converge落库后可恢复')
    run = store.get_run('job-t1')
    ok(run and run['status'] == 'running', 'get_run状态running')
    nd = run['nodes'].get('converge') or {}
    ok(nd.get('status') == 'done' and nd['output'].get('verdict') == '裁决文本',
       'converge输出可读回')
    ok(store.get_node('job-t1', 'build') is None, '未完成节点get_node=None')
    ok(store.get_node('job-x', 'converge') is None, '不存在run返回None')

    print('[T3] build_recovery_plan 恢复矩阵')
    # 3a 未开 resume_from_checkpoint：全 False（零回归）
    p0 = pc.build_recovery_plan('job-t1', {}, store)
    ok(not p0['from_checkpoint'] and not p0['reuse_converge'], '未开开关=零回归路径')
    # 3b converge 复用
    p1 = pc.build_recovery_plan('job-t1', {'resume_from_checkpoint': True}, store)
    ok(p1['from_checkpoint'] and p1['reuse_converge'], '复用converge')
    ok(p1['resume_verdict'] == '裁决文本', '持久化裁决注入')
    # 3c 用户显式裁决优先
    p2 = pc.build_recovery_plan('job-t1', {'resume_from_checkpoint': True,
                                           'resume_verdict': '用户改判'}, store)
    ok(p2['resume_verdict'] == '用户改判', '用户显式裁决>持久化裁决')
    # 3d build 复用
    store.node_done('job-t1', 'build', {'build_results': ['产出A', '产出B']})
    p3 = pc.build_recovery_plan('job-t1', {'resume_from_checkpoint': True}, store)
    ok(p3['reuse_build'] and p3['build_results'] == ['产出A', '产出B'], '复用build')
    # 3e review 复用（passed）
    store.node_done('job-t1', 'review', {'review_passed': True,
                                         'reviews': ['r1'], 'review_rounds': [{'scores': [88]}]})
    p4 = pc.build_recovery_plan('job-t1', {'resume_from_checkpoint': True}, store)
    ok(p4['reuse_review'] and p4['reviews'] == ['r1'], '复用review(passed)')
    # 3f review 未通过不复用
    store.node_done('job-t1', 'review', {'review_passed': False, 'reviews': ['bad'],
                                         'review_rounds': []})
    p5 = pc.build_recovery_plan('job-t1', {'resume_from_checkpoint': True}, store)
    ok(not p5['reuse_review'], '审核未通过不复用审核')
    # 3g 不存在 job
    p6 = pc.build_recovery_plan('job-none', {'resume_from_checkpoint': True}, store)
    ok(not p6['from_checkpoint'], '无checkpoint全False')

    print('[T4] 体积护栏 _cap_json')
    big = {'verdict': 'x' * 100000, 'plans': ['y' * 100000]}
    slim = pc._cap_json(big, cap=64 * 1024)
    ok(len(json.dumps(slim, ensure_ascii=False)) <= 64 * 1024 + 100,
       '超64KB被截断', 'len=%d' % len(json.dumps(slim, ensure_ascii=False)))
    small = {'a': 'ok'}
    ok(pc._cap_json(small) == small, '小payload原样保留')

    print('[T5] run_finish + 崩溃对账 reconcile')
    store.run_finish('job-t1', 'failed')
    cur = conn.execute("SELECT status FROM workflow_runs WHERE run_id='job-t1'")
    ok(cur.fetchone()['status'] == 'failed', 'run_finish落终态')
    # 造一个僵尸 running
    store.run_start('job-zombie', goal='z')
    store.node_done('job-zombie', 'converge', {'verdict': 'v'})
    ids = store.reconcile_interrupted_runs()
    ok('job-zombie' in ids, '僵尸running被对账', 'ids=%s' % ids)
    cur = conn.execute("SELECT status FROM workflow_runs WHERE run_id='job-zombie'")
    ok(cur.fetchone()['status'] == 'interrupted', '对账后=interrupted')
    cur = conn.execute("SELECT COUNT(*) c FROM workflow_events WHERE run_id='job-zombie' "
                       "AND kind='interrupt'")
    ok(cur.fetchone()['c'] >= 1, '中断事件留痕(事件溯源)')
    cur = conn.execute("SELECT COUNT(*) c FROM workflow_nodes WHERE run_id='job-zombie' "
                       "AND status='done'")
    ok(cur.fetchone()['c'] == 1, 'interrupted后节点保留(可恢复)')

    print('[T6] 成功收口 clear_run 清三表')
    store.run_start('job-done', goal='d')
    store.node_done('job-done', 'converge', {'verdict': 'v'})
    store.clear_run('job-done')
    ok(store.has('job-done') is False, 'clear后不可恢复')
    cur = conn.execute("SELECT COUNT(*) c FROM workflow_runs WHERE run_id='job-done'")
    ok(cur.fetchone()['c'] == 0, 'runs表已清')

    print('[T7] checkpoint_summary API 摘要')
    store.run_start('job-sum', goal='s')
    store.node_done('job-sum', 'converge', {'verdict': 'v'})
    s = pc.checkpoint_summary('job-sum')
    ok(s and s.get('recoverable') is True and s.get('done_nodes') == ['converge'],
       'summary含done_nodes', json.dumps(s, ensure_ascii=False))
    ok(pc.checkpoint_summary('job-none') is None, '无记录返回None')

    print('[T8] swarm_pipeline.run_pipeline 新参数签名')
    import swarm_pipeline as sp
    sig = inspect.signature(sp.run_pipeline)
    ok('checkpoint_store' in sig.parameters and 'job_id' in sig.parameters,
       '内核签名含checkpoint_store/job_id',
       str([p for p in sig.parameters if 'checkpoint' in p or p == 'job_id']))
    ok(sig.parameters['checkpoint_store'].default is None, '默认None=旧调用零回归')

    conn.close()
    print('\n==== RESULT: PASS=%d FAIL=%d ====' % (PASS, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
