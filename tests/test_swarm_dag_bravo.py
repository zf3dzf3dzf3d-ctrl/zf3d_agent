# -*- coding: utf-8 -*-
"""[P0-DAG 2026-12-05 bravo] 蜂群任务间依赖（depends_on + Kahn 环检测 + 结果引用 + 级联失败）测试。
打桩 _post_chat/_resolve_model（不真调上游），参照 tests/test_swarm_xiwen_fixes.py 脚手架。
覆盖：D1 时序（后继必须等前置终态）/ D2 结果引用注入 / D3 环拒绝 / D4 越界与空goal拒绝
     D5 前置失败级联跳过 / D6 ZF_SWARM_DAG=0 完全回退 / D7 无依赖批旧行为兼容 + 落盘字段。"""
import sys, os, time, importlib

sys.path.insert(0, r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0\server')

swarm = importlib.import_module('dispatch_swarm')

CALLS = []
SCENARIO = {'mode': 'dag_ok'}


class FakeResp:
    def __init__(self, body, status=200):
        self._b = body
        self.status_code = status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError('HTTP %s' % self.status_code)

    def json(self):
        return self._b


def _resp(content):
    return FakeResp({'choices': [{'message': {'role': 'assistant', 'content': content},
                                  'finish_reason': 'stop'}]})


def fake_post_chat(url, payload, key, timeout):
    joined = ''.join(str(m.get('content')) for m in payload.get('messages', []))
    CALLS.append(joined)
    m = SCENARIO['mode']
    if m == 'dag_ok':
        if 'TASK-ONE' in joined:
            return _resp('ONE-OUTPUT-MARKER-XYZ 前置结论')
        if 'TASK-TWO' in joined:
            # D1 时序证明：T2 开跑时，其前置 T1 在批次表里必须已是 done 终态
            _t1_done = False
            for b in list(swarm._BATCHES.values()):
                gs = [str(t.get('goal')) for t in b.get('tasks', [])]
                if any('TASK-ONE' in g for g in gs) and any('TASK-TWO' in g for g in gs):
                    _t1_done = any(t.get('status') == 'done' for t in b['tasks']
                                   if 'TASK-ONE' in str(t.get('goal')))
            assert _t1_done, 'D1 时序违例：TASK-TWO 开跑时 TASK-ONE 尚未终态'
            return _resp('TWO-结论（已引用前置）')
        return _resp('OK')
    if m == 'cascade':
        if 'FAIL-TASK' in joined:
            return FakeResp({'error': 'boom'}, status=500)  # raise_for_status 抛错 → 任务 failed
        return _resp('不应执行')
    return _resp('OK')


swarm._post_chat = fake_post_chat
MODEL = {'name': 'fake', 'base': 'http://fake', 'key': '', 'model_id': 'fake'}
swarm._resolve_model = lambda *a, **k: dict(MODEL)


def wait_done(bid, limit=30.0):
    t0 = time.time()
    while time.time() - t0 < limit:
        st = swarm.status(bid)
        if st and st.get('status') == 'done':
            return st
        time.sleep(0.15)
    raise RuntimeError('批次超时未收口: %s -> %s' % (bid, swarm.status(bid)))


# ---- D1+D2：依赖时序 + 结果引用 ----
bid = swarm.submit(tasks=[
    {'goal': 'TASK-ONE 计算前置产出', 'context': ''},
    {'goal': 'TASK-TWO 汇总后继产出', 'context': '', 'depends_on': [1]},
], model_name='fake')
st = wait_done(bid)
assert st['total'] == 2 and st['done'] == 2, 'D1: 全批应收口 2/2，实际 %s' % st
t2 = [t for t in st['tasks'] if 'TASK-TWO' in t['goal']][0]
t2_calls = [c for c in CALLS if 'TASK-TWO' in c]
assert t2_calls, 'D2: TASK-TWO 应有模型调用'
assert '[前置任务' in t2_calls[0] and 'ONE-OUTPUT-MARKER-XYZ' in t2_calls[0], \
    'D2: 后继 context 应注入前置产出摘要，实际头200字：%s' % t2_calls[0][:200]
print('D1 PASS: T2 等 T1 终态才开跑（时序证明在桩内断言）')
print('D2 PASS: T2 context 注入了前置产出（ONE-OUTPUT-MARKER-XYZ 命中）')

# ---- 落盘字段（seq_no/deps 持久化）----
import json as _json
_fp = os.path.join(swarm._SWARM_STATE_DIR, 'batch-%s.json' % bid)
_d = _json.load(open(_fp, encoding='utf-8'))
assert any(t.get('seq') == 2 and t.get('deps') == [1] for t in _d['tasks']), \
    '落盘应含 seq/deps 字段'
print('D2b PASS: 批次落盘含 seq/deps（快照可对账）')

# ---- D3：环拒绝 ----
try:
    swarm.submit(tasks=[
        {'goal': 'A', 'depends_on': [2]},
        {'goal': 'B', 'depends_on': [1]},
    ], model_name='fake')
    raise SystemExit('D3 FAIL: 成环依赖未被拒绝')
except ValueError as _e3:
    assert '环' in str(_e3), 'D3: 拒单原因应含「环」，实际 %s' % _e3
    print('D3 PASS: 成环依赖拒单（%s）' % _e3)

# ---- D4：越界 + 依赖空 goal ----
try:
    swarm.submit(tasks=[{'goal': 'A', 'depends_on': [5]}], model_name='fake')
    raise SystemExit('D4 FAIL: 越界依赖未被拒绝')
except ValueError:
    pass
try:
    swarm.submit(tasks=[{'goal': 'A', 'depends_on': [2]}, {'goal': '   '}], model_name='fake')
    raise SystemExit('D4b FAIL: 依赖空 goal 未被拒绝')
except ValueError as e:
    assert 'goal 为空' in str(e)
print('D4 PASS: 越界/依赖空 goal 拒单')

# ---- D5：前置失败级联跳过 ----
CALLS.clear()
SCENARIO['mode'] = 'cascade'
bid2 = swarm.submit(tasks=[
    {'goal': 'FAIL-TASK 前置必败', 'context': ''},
    {'goal': 'ORPHAN-TASK 后继应被级联跳过', 'context': '', 'depends_on': [1]},
], model_name='fake')
st2 = wait_done(bid2)
_t1 = [t for t in st2['tasks'] if 'FAIL-TASK' in t['goal']][0]
_t2c = [t for t in st2['tasks'] if 'ORPHAN' in t['goal']][0]
assert _t1['status'] == 'failed', 'D5: 前置应 failed，实际 %s' % _t1['status']
assert _t2c['status'] == 'cancelled' and '[DAG级联]' in str(_t2c.get('output', '')), \
    'D5: 后继应级联 cancelled，实际 %s/%s' % (_t2c['status'], _t2c.get('output'))
assert not any('ORPHAN' in c for c in CALLS), 'D5: 被级联跳过的任务不应有模型调用'
print('D5 PASS: 前置失败 → 后继级联 cancelled（且未浪费模型调用）')
SCENARIO['mode'] = 'dag_ok'

# ---- D6：ZF_SWARM_DAG=0 完全回退（成环也不再拒绝，旧行为）----
os.environ['ZF_SWARM_DAG'] = '0'
try:
    bid3 = swarm.submit(tasks=[
        {'goal': 'R1', 'depends_on': [2]},
        {'goal': 'R2', 'depends_on': [1]},
    ], model_name='fake')
    st3 = wait_done(bid3)
    assert st3['done'] == 2, 'D6: 开关关闭时应按旧行为全并行收口'
except SystemExit:
    raise
finally:
    os.environ.pop('ZF_SWARM_DAG', None)
print('D6 PASS: ZF_SWARM_DAG=0 回退旧行为（成环不再拒绝、全并行跑完）')

# ---- D7：无依赖批零影响（batch 无 dag 表）----
bid4 = swarm.submit(tasks=[{'goal': 'P1 平行甲'}, {'goal': 'P2 平行乙'}], model_name='fake')
st4 = wait_done(bid4)
assert st4['done'] == 2
_b = swarm._BATCHES.get(bid4) or {}
assert not _b.get('dag'), 'D7: 无依赖批不应构建 dag 表'
print('D7 PASS: 无依赖批零开销（无 dag 表，行为与旧版一致）')

print('== ALL DAG CASES PASS ==')
