# -*- coding: utf-8 -*-
"""验证脚手架：打桩 _post_chat/_resolve_model（不真调上游），功能级实测檄文修复。
覆盖：#1 超额提交留痕 / #2 截断重试与失败标记 / #5 明细账 / #7 报告落盘 / #8 兜底总结语境"""
import sys, os, time, importlib

sys.path.insert(0, r'E:\朱峰智能体无限\朱峰智能体无限_6.3.0\server')


class FakeResp:
    def __init__(self, body):
        self._b = body
        self.status_code = 200  # 防御：_chat 400剥离分支会读它

    def raise_for_status(self):
        pass

    def json(self):
        return self._b


SCENARIO = {'mode': 'normal'}
CALLS = []


def fake_post_chat(url, payload, key, timeout):
    CALLS.append(payload)
    m = SCENARIO['mode']
    if m == 'normal':
        return FakeResp({'choices': [{'message': {'role': 'assistant', 'content': '结论：OK'}, 'finish_reason': 'stop'}]})
    if m == 'trunc_x3':
        return FakeResp({'choices': [{'message': {'role': 'assistant', 'content': '截断产物'}, 'finish_reason': 'length'}]})
    if m == 'trunc_recover':
        if len(CALLS) <= 1:
            return FakeResp({'choices': [{'message': {'role': 'assistant', 'content': '截断产物'}, 'finish_reason': 'length'}]})
        return FakeResp({'choices': [{'message': {'role': 'assistant', 'content': '最终结论：恢复成功'}, 'finish_reason': 'stop'}]})
    if m == 'always_empty':
        return FakeResp({'choices': [{'message': {'role': 'assistant', 'content': ''}, 'finish_reason': 'stop'}]})
    if m == 'empty_then_ok':
        if len(CALLS) <= 1:
            return FakeResp({'choices': [{'message': {'role': 'assistant', 'content': '   '}, 'finish_reason': 'stop'}]})
        return FakeResp({'choices': [{'message': {'role': 'assistant', 'content': '兜底总结完成'}, 'finish_reason': 'stop'}]})
    raise RuntimeError('unknown mode')


swarm = importlib.import_module('dispatch_swarm')
swarm._post_chat = fake_post_chat
MODEL = {'name': 'fake', 'base': 'http://fake', 'key': '', 'model_id': 'fake'}
swarm._resolve_model = lambda *a, **k: dict(MODEL)


def wait_done(bid, limit=20.0):
    t0 = time.time()
    while time.time() - t0 < limit:
        st = swarm.status(bid)
        if st['status'] == 'done':
            return st
        time.sleep(0.15)
    return swarm.status(bid)


# ---------- CASE1: 超额提交留痕 ----------
tasks = [{'goal': 'T%02d' % i, 'files': []} for i in range(1, 26)]
bid1 = swarm.submit(tasks=tasks, model_name='fake')
st1 = wait_done(bid1)
rj = st1.get('rejected') or []
print('CASE1 受理=%s rejected=%s' % (st1['total'], len(rj)))
assert st1['total'] == 20 and len(rj) == 5
assert rj[0]['no'] == 21 and rj[0]['goal'] == 'T21' and rj[-1]['no'] == 25
print('CASE1 PASS: 21~25 显式留痕不静默')

# ---------- CASE2: 连续截断=failed ----------
SCENARIO['mode'] = 'trunc_x3'
CALLS.clear()
bid2 = swarm.submit(tasks=[{'goal': '截断任务', 'files': []}], model_name='fake')
st2 = wait_done(bid2)
t2 = st2['tasks'][0]
print('CASE2 状态=%s 调用轮=%s' % (t2['status'], len(CALLS)))
assert len(CALLS) == 3, '截断应重试3轮'
assert t2['status'] == 'failed' and '截断' in t2['output']
print('CASE2 PASS: 连续截断不静默标done')

# CASE2 附带验证 #7 报告落盘（报告由 collect() 落盘，先调 collect 再验文件）
col2 = swarm.collect(bid2, wait_sec=1)
fp = os.path.join(swarm._SWARM_WORKDIR, '蜂群回收', bid2 + '.md')
assert os.path.exists(fp), 'done 批经 collect 后应有回收报告落盘'
assert (st2.get('rejected') or []) == [] and col2.get('saved_to'), 'collect 返回应含 saved_to'
print('CASE7 PASS: 报告已落盘 ->', os.path.basename(fp))

# CASE2 附带验证 #5 明细账（3轮调用均有占位行、usage 全缺→可判"上游剥字段"）
import swarm_token_meter as stm
td = stm.sum_batch_detail(bid2)
print('CASE5 明细:', td)
assert td and td['has_rows'] and td['rows'] == 3 and td['zero_rows'] == 3 and td['total'] == 0
print('CASE5 PASS: rows/zero_rows/notes 可区分真零与缺账')

# ---------- CASE2b: 截断后恢复=done ----------
SCENARIO['mode'] = 'trunc_recover'
CALLS.clear()
bid3 = swarm.submit(tasks=[{'goal': '恢复任务', 'files': []}], model_name='fake')
st3 = wait_done(bid3)
print('CASE2b 状态=%s 调用轮=%s' % (st3['tasks'][0]['status'], len(CALLS)))
assert len(CALLS) == 2 and st3['tasks'][0]['status'] == 'done'
assert '恢复成功' in st3['tasks'][0]['output']
print('CASE2b PASS: 截断重试后恢复=done')

# ---------- CASE8: 兜底总结带原始目标 ----------
# _chat 内部空回复会自行重试4次(attempt0-3)，全空才返回''→worker才走兜底总结路径。
# always_empty：_post_chat 永远回空 → _chat#1 烧 CALLS[0..3]，兜底 _chat#2 烧 CALLS[4..7]。
SCENARIO['mode'] = 'always_empty'
CALLS.clear()
bid4 = swarm.submit(tasks=[{'goal': '验证兜底语境-原始目标XYZ', 'files': []}], model_name='fake')
st4 = wait_done(bid4, limit=40.0)
# 兜底调用=messages 里含免工具指令的那个请求（不依赖精确次数，抗重试次数变化）
fb = [c for c in CALLS if any('不要调用任何工具' in str(m.get('content')) for m in c['messages'])]
print('CASE8 调用总数=%s 兜底类请求=%s' % (len(CALLS), len(fb)))
assert fb, '应存在兜底总结请求'
fb_msgs = fb[0]['messages']
joined = ''.join(str(m.get('content')) for m in fb_msgs)
has_goal = '原始目标XYZ' in joined
has_instr = '不要调用任何工具' in joined
print('CASE8 兜底轮msgs数=%s 含原始目标=%s 含指令=%s' % (len(fb_msgs), has_goal, has_instr))
assert has_goal, '兜底总结必须带原始目标语境'
assert has_instr, '兜底总结必须带免工具指令'
td4 = stm.sum_batch_detail(bid4)
print('CASE8b 入账分布:', td4['notes'])
assert td4['has_rows'] and 'fallback_summary' in td4['notes'], '兜底总结应带批次入账(fallback_summary)'
print('CASE8 PASS: 兜底语境完整+入账(fallback_summary)')

print('== ALL CASES PASS ==')
