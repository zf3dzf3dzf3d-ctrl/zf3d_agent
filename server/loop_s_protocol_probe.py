#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
loop_s_protocol_probe.py - loop_s.py OpenAI 协议顺序回归探针

背景（52ec 组 charlie 审计 P0，2026-11-30 修复）：run_loop_s 旧代码 tool 响应
先于 assistant(tool_calls) 宿主入列，上游实际收到 user -> tool -> tool -> assistant，
严格校验的上游会 400。修复后宿主必须先于本轮任何 tool 消息。

用法：python loop_s_protocol_probe.py
退出码：0 = 三场景协议违规全 0（通过）；1 = 存在违规（BUG-CONFIRMED）。
探针自证：进程内假引擎 + 校验型 mock 直连真实 loop_s.run_loop_s，无外呼；
closure_gate 置 None 让收口闸降级关闭，保证探针确定性（本探针只验协议顺序）。
"""
import sys, json, io, os

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

SERVER = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SERVER)
sys.modules['closure_gate'] = None  # 闸门降级，与本探针验证目标无关

import loop_s  # 真实被测对象


class ProtocolChecker(object):
    """校验型 mock：扫描每轮上游实际收到的 messages，统计协议违规数。"""
    def __init__(self):
        self.rounds = []       # 每轮上游视图
        self.violations = []   # (round, desc)

    def check_history(self, hist):
        """历史视角：任一 tool 消息之前必须有声明过其 id 的 assistant 宿主。"""
        rn = len(self.rounds)
        pending = set()
        for m in hist:
            role = m.get('role')
            if role == 'assistant':
                for tc in (m.get('tool_calls') or []):
                    pending.add(tc.get('id'))
            elif role == 'tool':
                tid = m.get('tool_call_id')
                if tid not in pending:
                    self.violations.append(
                        (rn, 'tool(id=%s) 无宿主 assistant 声明在先' % tid))
                else:
                    pending.discard(tid)

    def __call__(self, messages, ctx):
        self.rounds.append(list(messages))
        self.check_history(messages)
        n = len(self.rounds)
        if n == 1:
            mode = ctx.get('_probe_mode')
            if mode == 'repair_fail':
                # 场景1：两个 tool_calls 参数 JSON 全部不可修复（走 L305-327 失败路径）
                broken = '{"path": BROKEN_NOT_JSON'
                tcs = [
                    {'id': 'c1', 'type': 'function',
                     'function': {'name': 'read_file', 'arguments': broken}},
                    {'id': 'c2', 'type': 'function',
                     'function': {'name': 'read_file', 'arguments': broken[:-1] + '2'}},
                ]
            elif mode == 'mixed':
                # 场景3：c1 坏参数（修复失败）+ c2 合法（正常执行）混合路径
                tcs = [
                    {'id': 'c1', 'type': 'function',
                     'function': {'name': 'read_file',
                                  'arguments': '{"path": BROKEN_NOT_JSON'}},
                    {'id': 'c2', 'type': 'function',
                     'function': {'name': 'read_file',
                                  'arguments': json.dumps({'path': 'b.txt'})}},
                ]
            else:
                # 场景2：全部合法，多工具成功执行路径
                tcs = [
                    {'id': 'c1', 'type': 'function',
                     'function': {'name': 'read_file',
                                  'arguments': json.dumps({'path': 'a.txt'})}},
                    {'id': 'c2', 'type': 'function',
                     'function': {'name': 'read_file',
                                  'arguments': json.dumps({'path': 'b.txt'})}},
                ]
            return {'choices': [{'message': {'role': 'assistant', 'content': None,
                                             'tool_calls': tcs},
                                 'finish_reason': 'tool_calls'}]}
        # 第 2 轮：纯文本收口
        return {'choices': [{'message': {'role': 'assistant',
                                         'content': 'probe done'},
                             'finish_reason': 'stop'}]}


class FakeEngine(object):
    @staticmethod
    def execute_tool_calls(calls, ctx):
        return [{'tool_call_id': c.get('id'), 'content': 'ok', '_ok': True}
                for c in calls]


def main():
    total_bad = 0
    for mode, label in (('repair_fail', '场景1 参数修复失败路径'),
                        ('success',     '场景2 多工具成功路径'),
                        ('mixed',       '场景3 混合：坏参数+好参数')):
        chk = ProtocolChecker()
        run = loop_s.run_loop_s(FakeEngine,
                                [{'role': 'user', 'content': 'go'}],
                                {'_probe_mode': mode}, model_call=chk)
        view = ' -> '.join(m.get('role') or '?' for m in chk.rounds[1]) \
            if len(chk.rounds) > 1 else '(无第二轮)'
        print('[%s] state=%s 第2轮上游序列: %s 违规=%d'
              % (label, run['state'], view, len(chk.violations)))
        for rn, desc in chk.violations:
            print('   VIOLATION round%d: %s' % (rn, desc))
        total_bad += len(chk.violations)
    if total_bad == 0:
        print('ALL-CLEAN 协议违规=0')
        sys.exit(0)
    print('BUG-CONFIRMED 协议违规=%d (期望0)' % total_bad)
    sys.exit(1)


if __name__ == '__main__':
    main()
