# -*- coding: utf-8 -*-
"""攻坚二期 P0 三件套行为级测试（alpha，2026-12-05）：跑完即删式自验脚本。
D1: session_distill.distill_run 产出知识卡+台账行
D2: compress_audit.log_event 落账+tail 读回
D3: loop_s._poison_sig 同型错误归一收敛
D4: loop_s._distill_safe 开关关闭时零落盘
"""
import os, sys, json, time, tempfile, io
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))
os.environ['ZF_SESS_DISTILL'] = '1'
os.environ['ZF_COMPRESS_AUDIT'] = '1'

# ---- D3 先测（纯函数）----
import loop_s
sig_a = loop_s._poison_sig("Permission denied: E:\\app\\data\\file123.txt")
sig_b = loop_s._poison_sig("Permission denied: E:\\app\\data\\file999.txt")
sig_c = loop_s._poison_sig("HTTP 404 not found")
assert sig_a == sig_b, 'D3 FAIL: same-type errors should converge, got %r vs %r' % (sig_a, sig_b)
assert sig_a != sig_c, 'D3 FAIL: different errors should differ'
print('D3 PASS: poison_sig convergence (%r)' % sig_a[:50])

# ---- D1 沉淀管道（真实落盘到仓库目录，测后清理）----
import session_distill as sd
fake_run = {
    'run_id': 't_distill_%d' % int(time.time()), 'state': 'done',
    'result': '完成某任务，改了 3 个文件', 'res_sigs': ['path/a.py', 'path/b.py'],
    'events': [
        {'kind': 'turn_start', 'data': {'turn': 1}},
        {'kind': 'turn_start', 'data': {'turn': 2}},
        {'kind': 'tool_result', 'data': {'tool': 'read_file', 'ok': True}},
        {'kind': 'tool_result', 'data': {'tool': 'write_file', 'ok': True}},
        {'kind': 'tool_result', 'data': {'tool': 'run_code', 'ok': False}},
        {'kind': 'loop_warning', 'data': {'turn': 2, 'why': 'resource_warm', 'resource': 'path/a.py'}},
    ]}
p = sd.distill_run(fake_run, final_text='测试收口结论')
assert p and os.path.exists(p), 'D1 FAIL: card not written, got %r' % p
card_txt = open(p, encoding='utf-8').read()
assert '测试收口结论' in card_txt and 'read_file' in card_txt, 'D1 FAIL: card content incomplete'
idx = sd.search_recent(5)
assert any(i.get('run_id') == fake_run['run_id'] for i in idx), 'D1 FAIL: ledger row missing'
print('D1 PASS: card=%s (%d bytes), ledger rows=%d' % (os.path.basename(p), os.path.getsize(p), len(idx)))

# ---- D4 开关关闭零落盘 ----
os.environ['ZF_SESS_DISTILL'] = '0'
n_before = len(sd.search_recent(1000))
sd.distill_run({'run_id': 't_off', 'state': 'done', 'events': []})
n_after = len(sd.search_recent(1000))
assert n_before == n_after, 'D4 FAIL: ledger grew while disabled'
os.environ['ZF_SESS_DISTILL'] = '1'
print('D4 PASS: switch off -> no ledger growth')

# ---- D2 压缩审计 ----
import compress_audit as ca
ca.log_event('fold_history_test', engine='test', n_folded=3, n_keep=6)
ca.log_event('smart_clip_test', engine='test', orig=1000, clipped=400, mode='smart')
rows = ca.tail(5)
assert any(r.get('site') == 'fold_history_test' for r in rows), 'D2 FAIL: fold row missing'
assert any(r.get('site') == 'smart_clip_test' and r.get('orig') == 1000 for r in rows), 'D2 FAIL: clip row missing'
print('D2 PASS: audit rows=%d (tail5)' % len(rows))

print('ALL_PASS: D1+D2+D3+D4')
