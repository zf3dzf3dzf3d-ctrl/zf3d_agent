#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow_runtime 通用 DAG 引擎·行为级测试契约（alpha 2026-12-06 工作流编排攻坚）。

TDD 契约先行：本文件按设计稿（public/项目记录/工作流编排攻坚-全球调研与架构设计-alpha.md）
4.2/4.3 节的 FlowSpec 与状态机契约编写，flow_runtime.py 落地后必须全绿。
纯行为级断言：不 mock 不打桩（临时 SQLite 库 + 真实睡眠假节点），风格与
tests/test_cron_expr.py 一致：断言计数、失败即打印、exit code 表达结果。

覆盖设计稿标准：S1(通用DAG并行/条件边) S2(断点续跑) S3(人工门) S4(重试/死信) S5(事件流)。
施工归属：flow_runtime.py 参考实现=alpha；bravo 施工车道接线 agent 适配器后此套件为回归弹药。
"""

import sys
import os
import json
import time
import subprocess
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))

PASS = 0
FAIL = 0


def ok(name, cond, detail=''):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print('  FAIL %s %s' % (name, detail))


def _fresh_runtime():
    import flow_runtime
    fd, dbp = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    rt = flow_runtime.FlowRuntime(db_path=dbp)
    return rt, dbp


def _cleanup(dbp):
    try:
        os.remove(dbp)
    except OSError:
        pass


# ── T01 环检测 fail-closed（解析期拒绝，不起跑）──
def t01_cycle_reject():
    rt, dbp = _fresh_runtime()
    try:
        spec = {
            'id': 'cyc', 'version': 1,
            'nodes': [{'id': 'a', 'type': 'function', 'fn': 'test.echo'},
                      {'id': 'b', 'type': 'function', 'fn': 'test.echo'}],
            'edges': [{'from': 'a', 'to': 'b'}, {'from': 'b', 'to': 'a'}],
        }
        try:
            rt.submit(spec, goal='环检测')
            ok('T01 环spec提交应被拒', False, '环图未被拒绝')
        except ValueError as e:
            ok('T01 环spec提交应被拒', True, str(e)[:80])
    finally:
        _cleanup(dbp)


# ── T02 线性 DAG 串行全绿 + 事件留痕 + 拓扑序 ──
def t02_linear_dag():
    rt, dbp = _fresh_runtime()
    try:
        spec = {
            'id': 'lin', 'version': 1,
            'nodes': [{'id': 'a', 'type': 'function', 'fn': 'test.echo'},
                      {'id': 'b', 'type': 'function', 'fn': 'test.echo'}],
            'edges': [{'from': 'a', 'to': 'b'}],
        }
        run_id = rt.submit(spec, goal='线性')
        rt.run_to_completion(run_id, timeout_s=30)
        st = rt.status(run_id)
        ok('T02 run 终态 done', st['status'] == 'done', st['status'])
        nodes = st['nodes']
        ok('T02 两节点全 done', all(n['status'] == 'done' for n in nodes.values()),
           json.dumps({k: v['status'] for k, v in nodes.items()}))
        ok('T02 拓扑序 a 先于 b',
           (nodes['a']['finished_at'] or 0) <= (nodes['b']['started_at'] or 0) + 0.01,
           'a_fin:%s b_start:%s' % (nodes['a']['finished_at'], nodes['b']['started_at']))
        events = rt.events(run_id)
        kinds = [e['kind'] for e in events]
        ok('T02 事件流含 run+node', 'run' in kinds and 'node' in kinds, str(set(kinds)))
    finally:
        _cleanup(dbp)


# ── T03 并行 DAG：菱形（S1：并行铁证=峰值并发≥2；汇流等最慢支路）──
def t03_diamond_parallel():
    import flow_runtime
    rt, dbp = _fresh_runtime()
    try:
        spec = {
            'id': 'dia', 'version': 1,
            'nodes': [
                {'id': 'a', 'type': 'function', 'fn': 'test.echo'},
                {'id': 'b', 'type': 'function', 'fn': 'test.track_conc', 'input': {'ms': 400}},
                {'id': 'c', 'type': 'function', 'fn': 'test.track_conc', 'input': {'ms': 50}},
                {'id': 'd', 'type': 'function', 'fn': 'test.echo'},
            ],
            'edges': [{'from': 'a', 'to': 'b'}, {'from': 'a', 'to': 'c'},
                      {'from': 'b', 'to': 'd'}, {'from': 'c', 'to': 'd'}],
        }
        run_id = rt.submit(spec, goal='菱形并行')
        rt.run_to_completion(run_id, timeout_s=30)
        st = rt.status(run_id)
        ok('T03 菱形 done', st['status'] == 'done', st['status'])
        peak = getattr(flow_runtime, '_LAST_PEAK_CONCURRENCY', 0)
        nodes = st['nodes']
        conc_peaks = [nodes['b'].get('output_snapshot', {}).get('_conc_peak_snapshot', 0),
                      nodes['c'].get('output_snapshot', {}).get('_conc_peak_snapshot', 0)]
        ok('T03 并行铁证(节点真实并发>=2)', max(conc_peaks) >= 2,
           'conc_peaks=%s engine_peak=%s' % (conc_peaks, peak))
        ok('T03 汇流等最慢支路',
           (nodes['d']['started_at'] or 0) >= (nodes['b']['finished_at'] or 0) - 0.01,
           'd_start:%s b_fin:%s' % (nodes['d']['started_at'], nodes['b']['finished_at']))
    finally:
        _cleanup(dbp)


# ── T04 条件边（S1：条件路由，不满足→skipped 级联）──
def t04_condition_edge():
    rt, dbp = _fresh_runtime()
    try:
        spec = {
            'id': 'cond', 'version': 1,
            'nodes': [
                {'id': 'gate', 'type': 'function', 'fn': 'test.set_verdict',
                 'input': {'v': 'fail'}},
                {'id': 'go', 'type': 'function', 'fn': 'test.echo'},
                {'id': 'redo', 'type': 'function', 'fn': 'test.echo'},
            ],
            'edges': [
                {'from': 'gate', 'to': 'go', 'condition': "{{ctx.verdict}} == 'pass'"},
                {'from': 'gate', 'to': 'redo', 'condition': "{{ctx.verdict}} == 'fail'"},
            ],
        }
        run_id = rt.submit(spec, goal='条件边')
        rt.run_to_completion(run_id, timeout_s=30)
        nodes = rt.status(run_id)['nodes']
        ok('T04 pass边不满足->skipped', nodes['go']['status'] == 'skipped',
           nodes['go']['status'])
        ok('T04 fail边命中->done', nodes['redo']['status'] == 'done', nodes['redo']['status'])
    finally:
        _cleanup(dbp)


# ── T05 重试：指数退避后成功（S4；2 败 1 成，retry 事件=2）──
def t05_retry_backoff():
    rt, dbp = _fresh_runtime()
    try:
        spec = {
            'id': 'retry', 'version': 1,
            'nodes': [{'id': 'flaky', 'type': 'function', 'fn': 'test.flaky',
                       'retry': {'max': 3, 'backoff_ms': 80, 'factor': 2}}],
            'edges': [],
        }
        run_id = rt.submit(spec, goal='重试')
        rt.run_to_completion(run_id, timeout_s=30)
        st = rt.status(run_id)
        ok('T05 flaky 终态 done', st['status'] == 'done', st['status'])
        ok('T05 尝试次数=3(2败1成)', st['nodes']['flaky']['attempts'] == 3,
           str(st['nodes']['flaky']['attempts']))
        retried = [e for e in rt.events(run_id) if e['kind'] == 'retry']
        ok('T05 retry 事件2条', len(retried) == 2, str(len(retried)))
    finally:
        _cleanup(dbp)


# ── T06 重试超限→死信，run=failed（S4 终败路径；封顶=max+1 次尝试）──
def t06_retry_dead():
    rt, dbp = _fresh_runtime()
    try:
        spec = {
            'id': 'dead', 'version': 1,
            'nodes': [{'id': 'boom', 'type': 'function', 'fn': 'test.always_fail',
                       'retry': {'max': 1, 'backoff_ms': 40, 'factor': 2}}],
            'edges': [],
        }
        run_id = rt.submit(spec, goal='死信')
        rt.run_to_completion(run_id, timeout_s=30)
        st = rt.status(run_id)
        ok('T06 run=failed', st['status'] == 'failed', st['status'])
        ok('T06 节点 attempts=2 封顶(max+1)', st['nodes']['boom']['attempts'] == 2,
           str(st['nodes']['boom']['attempts']))
        dead_ev = [e for e in rt.events(run_id)
                   if e['kind'] == 'node' and e['payload'].get('event') == 'dead']
        ok('T06 死信事件在案', len(dead_ev) == 1, str(len(dead_ev)))
    finally:
        _cleanup(dbp)


# ── T07 人工门 interrupt→resume（S3 人机协同）──
def t07_gate_interrupt_resume():
    rt, dbp = _fresh_runtime()
    try:
        spec = {
            'id': 'gate', 'version': 1,
            'nodes': [
                {'id': 'prep', 'type': 'function', 'fn': 'test.echo'},
                {'id': 'human', 'type': 'gate', 'gate': 'human', 'prompt': '请裁决'},
                {'id': 'after', 'type': 'function', 'fn': 'test.echo'},
            ],
            'edges': [{'from': 'prep', 'to': 'human'}, {'from': 'human', 'to': 'after'}],
        }
        run_id = rt.submit(spec, goal='人工门')
        rt.run_until_interrupted(run_id, timeout_s=30)
        st = rt.status(run_id)
        ok('T07 run=interrupted', st['status'] == 'interrupted', st['status'])
        ok('T07 gate 节点=interrupted', st['nodes']['human']['status'] == 'interrupted',
           st['nodes']['human']['status'])
        ok('T07 后继未跑', st['nodes']['after']['status'] == 'pending',
           st['nodes']['after']['status'])
        intr_ev = [e for e in rt.events(run_id) if e['kind'] == 'interrupt']
        ok('T07 interrupt 事件在案', len(intr_ev) == 1, str(len(intr_ev)))
        rt.resume(run_id, node_id='human', verdict={'verdict': 'pass'})
        rt.run_to_completion(run_id, timeout_s=30)
        st = rt.status(run_id)
        ok('T07 resume 后 done', st['status'] == 'done', st['status'])
        ok('T07 verdict 写入 ctx', st.get('ctx', {}).get('verdict') == 'pass',
           json.dumps(st.get('ctx', {}), ensure_ascii=False))
    finally:
        _cleanup(dbp)


# ── T08 断点续跑：进程死亡后跨进程 resume，已完成节点不重跑（S2 核心）──
def t08_crash_resume():
    """父进程跑到 b 完成即软停（模拟崩溃快照点）→ 子进程凭同一 SQLite 恢复。
    契约：跨进程 resume 必须传 spec（引擎从 spec 重建拓扑）。"""
    fd, dbp = tempfile.mkstemp(suffix='.db')
    os.close(fd)
    try:
        spec = {
            'id': 'crash', 'version': 1,
            'nodes': [{'id': 'a', 'type': 'function', 'fn': 'test.echo'},
                      {'id': 'b', 'type': 'function', 'fn': 'test.sleep',
                       'input': {'ms': 150}},
                      {'id': 'c', 'type': 'function', 'fn': 'test.echo'}],
            'edges': [{'from': 'a', 'to': 'b'}, {'from': 'b', 'to': 'c'}],
        }
        import flow_runtime
        rt = flow_runtime.FlowRuntime(db_path=dbp)
        run_id = rt.submit(spec, goal='崩溃恢复')
        rt.run_partial(run_id, stop_after_node='b', timeout_s=30)
        st1 = rt.status(run_id)
        ok('T08 a/b 已 done', st1['nodes']['a']['status'] == 'done'
           and st1['nodes']['b']['status'] == 'done',
           json.dumps({k: v['status'] for k, v in st1['nodes'].items()}))
        ok('T08 c 未跑', st1['nodes']['c']['status'] == 'pending',
           st1['nodes']['c']['status'])
        ok('T08 run=interrupted(快照点)', st1['status'] == 'interrupted', st1['status'])

        here = os.path.dirname(os.path.abspath(__file__))
        server_dir = os.path.abspath(os.path.join(here, '..', 'server'))
        code = (
            "import sys, os, json\n"
            "sys.path.insert(0, %r)\n"
            "import flow_runtime\n"
            "spec = json.loads(%r)\n"
            "rt = flow_runtime.FlowRuntime(db_path=%r)\n"
            "rt.resume(%r, spec=spec)\n"
            "rt.run_to_completion(%r, timeout_s=30)\n"
            "st = rt.status(%r)\n"
            "print(json.dumps({'status': st['status'], "
            "'a_att': st['nodes']['a']['attempts'], "
            "'b_att': st['nodes']['b']['attempts'], "
            "'c_att': st['nodes']['c']['attempts']}))\n"
        ) % (server_dir, json.dumps(spec), dbp, run_id, run_id, run_id)
        r = subprocess.run([sys.executable, '-c', code], capture_output=True,
                           text=True, timeout=40)
        ok('T08 子进程 resume 跑通', r.returncode == 0, (r.stderr or '')[-300:])
        if r.returncode == 0:
            out = json.loads(r.stdout.strip().splitlines()[-1])
            ok('T08 终态 done', out['status'] == 'done', out['status'])
            ok('T08 a 不重跑(attempts=1)', out['a_att'] == 1, str(out['a_att']))
            ok('T08 b 不重跑(attempts=1)', out['b_att'] == 1, str(out['b_att']))
            ok('T08 c 补跑(attempts=1)', out['c_att'] == 1, str(out['c_att']))
    finally:
        _cleanup(dbp)


# ── T09 并发背压：max_workers 上限生效（S1 背压）──
def t09_concurrency_cap():
    import flow_runtime
    rt, dbp = _fresh_runtime()
    try:
        nodes = [{'id': 'n%d' % i, 'type': 'function', 'fn': 'test.track_conc',
                  'input': {'ms': 120}} for i in range(6)]
        spec = {'id': 'conc', 'version': 1, 'nodes': nodes, 'edges': []}
        run_id = rt.submit(spec, goal='并发上限', max_workers=2)
        rt.run_to_completion(run_id, timeout_s=60)
        nodes = rt.status(run_id)['nodes']
        peaks = [nodes['n%d' % i].get('output_snapshot', {}).get('_conc_peak_snapshot', 0)
                 for i in range(6)]
        ok('T09 峰值并发=上限2(节点真实观测)', max(peaks) == 2,
           'peaks=%s' % peaks)
    finally:
        _cleanup(dbp)


# ── T10 事件流结构化（S5：run/node/retry/interrupt 四类事件可查、seq 有序）──
def t10_events_schema():
    rt, dbp = _fresh_runtime()
    try:
        spec = {
            'id': 'ev', 'version': 1,
            'nodes': [{'id': 'a', 'type': 'function', 'fn': 'test.echo'},
                      {'id': 'boom', 'type': 'function', 'fn': 'test.always_fail',
                       'retry': {'max': 1, 'backoff_ms': 30, 'factor': 2}},
                      {'id': 'g', 'type': 'gate', 'gate': 'human', 'prompt': 'x'}],
            'edges': [{'from': 'a', 'to': 'g'}],
        }
        run_id = rt.submit(spec, goal='事件结构')
        rt.run_until_interrupted(run_id, timeout_s=30)
        rt.resume(run_id, node_id='g', verdict={'verdict': 'pass'})
        rt.run_to_completion(run_id, timeout_s=30)
        events = rt.events(run_id)
        kinds = {e['kind'] for e in events}
        ok('T10 四类事件齐', {'run', 'node', 'retry', 'interrupt'} <= kinds, str(kinds))
        ok('T10 事件有序(seq递增)',
           [e['seq'] for e in events] == sorted(e['seq'] for e in events))
        ok('T10 非run事件含node_id字段',
           all(e.get('node_id') for e in events if e['kind'] != 'run'))
    finally:
        _cleanup(dbp)


def main():
    t01_cycle_reject()
    t02_linear_dag()
    t03_diamond_parallel()
    t04_condition_edge()
    t05_retry_backoff()
    t06_retry_dead()
    t07_gate_interrupt_resume()
    t08_crash_resume()
    t09_concurrency_cap()
    t10_events_schema()
    print('PASS=%d FAIL=%d' % (PASS, FAIL))
    sys.exit(0 if FAIL == 0 else 1)


if __name__ == '__main__':
    main()
