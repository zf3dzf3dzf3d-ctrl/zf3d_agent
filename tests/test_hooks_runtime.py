#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""E2E 行为级探针（bravo D3）：PreToolUse 三策略 + Stop 通知 + 开关旁路 + matcher + TTL。
直连真实 loop_s.run_loop_s（假引擎/假模型，全进程内零外呼）。exit 0=全绿。"""
import io
import json
import os
import sys
import time
import threading

sys.path.insert(0, 'server')
os.environ['ZF_HOOKS_RUNTIME'] = '1'

import hooks_runtime as hr

PASS = []
FAIL = []


def check(name, cond, detail=''):
    (PASS if cond else FAIL).append(name)
    print('%s %s  %s' % ('PASS' if cond else 'FAIL', name, detail))


class FakeKernel:
    def __init__(self):
        self._lock = threading.RLock()
        self.plugins = {}
        self.audits = []

    def _audit(self, action, pid, ok=True, detail=None):
        self.audits.append((action, pid, ok, detail))


FAKE = FakeKernel()
FAKE.plugins['fakeplug'] = {
    'status': 'enabled',
    'manifest': {'caps': ['hooks'], 'exposes': {'hooks': []}}}
hr._get_kernel = lambda: FAKE
hr._policy_for = lambda pid: {'hooks': {'allowed': [
    'guard-deny', 'guard-ask', 'guard-block', 'guard-warn', 'stop-note']}}
hr.invalidate_cache()

PY = sys.executable


def hcmd(code):
    # 注意括号：(lambda x: {...})(stdin) —— 无括号时 lambda 体变成「对 dict 调用」必 TypeError
    return [PY, '-c', 'import sys,json;sys.stdout.write(json.dumps((' + code + ')(json.load(sys.stdin))))']


BAD = [PY, '-c', 'import sys;sys.stdout.write("not-json")]']


def tc(name):
    return {'id': 'tc1', 'function': {'name': name, 'arguments': '{}'}}


def set_hooks(hooks):
    FAKE.plugins['fakeplug']['manifest']['exposes']['hooks'] = hooks
    hr.invalidate_cache()


# S1 deny 决议拦截
set_hooks([{'name': 'guard-deny', 'on': 'tool.before',
            'cmd': hcmd('lambda x: {"decision":"deny","reason":"违规操作"}'), 'failure': 'warn'}])
a, d, k = hr.pre_tool_use_filter([tc('write_file')])
check('S1 deny拦截', not a and len(d) == 1 and '违规' in d[0]['reason'],
      'allowed=%d denied=%d' % (len(a), len(d)))

# S2 approve 决议放行（加 reason 区分「决议放行」与「崩溃 warn 放行」假阳性）
set_hooks([{'name': 'guard-ask', 'on': 'tool.before',
            'cmd': hcmd('lambda x: {"decision":"approve","reason":"ok-pass"}'), 'failure': 'warn'}])
a, d, k = hr.pre_tool_use_filter([tc('read_file')])
check('S2 approve放行', len(a) == 1 and not d and not k, 'allowed=%d' % len(a))
ok2 = [x for x in FAKE.audits if x[0] == 'hook.fire' and x[3] and 'approve ok-pass' in x[3]]
check('S2b 决议非崩溃', len(ok2) >= 1, 'audit=%s' % (ok2[-1][3][:40] if ok2 else 'NONE'))

# S3 ask 决议转审批桶
set_hooks([{'name': 'guard-ask', 'on': 'tool.before',
            'cmd': hcmd('lambda x: {"decision":"ask","reason":"需审批"}'), 'failure': 'warn'}])
a, d, k = hr.pre_tool_use_filter([tc('write_file')])
check('S3 ask转审批桶', len(k) == 1 and not a, 'ask=%d' % len(k))

# S4 声明词过滤（exit-stub 不入 tool.before 桶）
set_hooks([{'name': 'guard-block', 'on': 'exit-stub', 'cmd': BAD, 'failure': 'block'}])
check('S4 声明词过滤', hr.list_hooks('tool.before') == [],
      'len=%d' % len(hr.list_hooks('tool.before')))

# S5 子进程失败：block 策略拦截
set_hooks([{'name': 'guard-block', 'on': 'tool.before', 'cmd': BAD, 'failure': 'block'}])
a, d, k = hr.pre_tool_use_filter([tc('write_file')])
check('S5 失败block拦截', len(d) == 1, 'reason=%s' % (d[0]['reason'][:60] if d else ''))

# S6 子进程失败：warn 策略放行
set_hooks([{'name': 'guard-warn', 'on': 'tool.before', 'cmd': BAD, 'failure': 'warn'}])
a, d, k = hr.pre_tool_use_filter([tc('write_file')])
check('S6 失败warn放行', len(a) == 1 and not d and not k, 'allowed=%d' % len(a))

# S7 matcher 过滤：只拦 write_*
FAKE.plugins['p2'] = {'status': 'enabled', 'manifest': {'caps': ['hooks'], 'exposes': {'hooks': [
    {'name': 'guard-deny', 'on': 'tool.before',
     'cmd': hcmd('lambda x: {"decision":"deny"}'), 'matcher': '^write_', 'failure': 'warn'}]}}}
hr.invalidate_cache()
a, d, k = hr.pre_tool_use_filter([tc('read_file'), tc('write_file')])
check('S7 matcher只拦write', len(d) == 1 and a and a[0]['function']['name'] == 'read_file',
      'denied=%d' % len(d))
FAKE.plugins['p2']['manifest']['exposes']['hooks'] = []

# S8 全局开关旁路
set_hooks([{'name': 'guard-deny', 'on': 'tool.before',
            'cmd': hcmd('lambda x: {"decision":"deny"}'), 'failure': 'warn'}])
os.environ['ZF_HOOKS_RUNTIME'] = '0'
a, d, k = hr.pre_tool_use_filter([tc('write_file')])
check('S8 开关旁路', len(a) == 1 and not d and not k, 'allowed=%d' % len(a))
os.environ['ZF_HOOKS_RUNTIME'] = '1'

# S9 未授权插件钩子被过滤（policy_for 白名单不含此名）
set_hooks([{'name': '未授权钩子', 'on': 'tool.before',
            'cmd': hcmd('lambda x: {"decision":"deny"}'), 'failure': 'warn'}])
check('S9 授权过滤', hr.list_hooks('tool.before') == [], 'len=%d' % len(hr.list_hooks('tool.before')))

# S10 Stop 通知：不抛、快、审计落账
set_hooks([{'name': 'stop-note', 'on': 'session.end',
            'cmd': hcmd('lambda x: {"decision":"approve"}'), 'failure': 'warn'}])
t0 = time.time()
hr.stop_notify({'run_id': 'r1', 'state': 'done', 'result': 'x' * 1000})
check('S10 stop通知快', time.time() - t0 < 5, '%.2fs' % (time.time() - t0))
check('S10b 审计落账', any(x[0] == 'hook.fire' for x in FAKE.audits),
      'audits=%d' % len(FAKE.audits))

# S11 E2E：真实 run_loop_s，deny 钩子（matcher 只拦 write_）拦截 write_file、放行 read_file
print('---- E2E run_loop_s ----')
set_hooks([{'name': 'guard-deny', 'on': 'tool.before', 'matcher': '^write_',
            'cmd': hcmd('lambda x: {"decision":"deny","reason":"E2E拦截"}'), 'failure': 'warn'}])

import loop_s
loop_s._hooks_rt = hr          # 绑定到带假 kernel 的执行器
loop_s._closure_gate_mod = None  # 收口闸降级，保证探针确定性


class FakeEngine:
    seen = []

    @staticmethod
    def execute_tool_calls(calls, ctx):
        FakeEngine.seen.extend(c['function']['name'] for c in calls)
        return [{'tool_call_id': c.get('id'), '_ok': True,
                 'content': 'ran:' + c['function']['name']} for c in calls]


script = [
    {'tool_calls': [{'id': 'tcA', 'function': {'name': 'write_file', 'arguments': '{}'}},
                    {'id': 'tcB', 'function': {'name': 'read_file', 'arguments': '{}'}}]},
    {},  # 纯文本终局 → 触发 Stop 通知
]
n = {'i': 0}


def fake_model(msgs, ctx):
    out = script[min(n['i'], len(script) - 1)]
    n['i'] += 1
    return {'choices': [{'message': dict(out)}]}


FakeEngine.seen = []
run = loop_s.run_loop_s(FakeEngine, [{'role': 'user', 'content': 'go'}], {},
                        model_call=fake_model)
check('E1 state=done', run.get('state') == 'done', str(run.get('result'))[:40])
check('E2 deny未达底层', FakeEngine.seen == ['read_file'], '底层执行=%s' % FakeEngine.seen)

# S12 缓存 TTL：TTL 内枚举走缓存（不经 set_hooks——其内部会 invalidate_cache 干扰本场景）
FAKE.plugins['fakeplug']['manifest']['exposes']['hooks'] = [
    {'name': 'guard-deny', 'on': 'tool.before',
     'cmd': hcmd('lambda x: {"decision":"approve"}'), 'failure': 'warn'}]
hr.invalidate_cache()
h1 = hr.list_hooks('tool.before')
FAKE.plugins['fakeplug']['manifest']['exposes']['hooks'] = []  # 改声明但 TTL 未过、不清缓存
h2 = hr.list_hooks('tool.before')
check('S12 TTL缓存', len(h1) == 1 and len(h2) == 1, 'h1=%d h2=%d' % (len(h1), len(h2)))
hr.invalidate_cache()
h3 = hr.list_hooks('tool.before')
check('S12b 失效刷新', len(h3) == 0, 'len=%d' % len(h3))

print('')
print('===== RESULT: PASS=%d FAIL=%d =====' % (len(PASS), len(FAIL)))
if FAIL:
    print('FAILED:', FAIL)
sys.exit(1 if FAIL else 0)
