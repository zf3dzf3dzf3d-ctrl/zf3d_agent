#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""job_wait — 等待后台 shell job 完成或超时（D6·alpha 车道 2026-12-06）

对标 Claude Code 任务等待 / OpenAI Responses job 检索：轮询 meta 状态至终态
（finished/failed/killed/lost）或 timeout_s 到期，返回快照 + 到期时的尾部输出。
配合 run_code(background=true) 使用。
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from tools.coding.backend import shell_job as _sj
except ImportError:
    import shell_job as _sj

TOOL_META = {
    'capability': ['shell', 'process'],
    'risk': 'low',                        # 只读轮询，不执行命令
    'rw': 'r',
    'idempotent': False,                  # 有等待时效，非幂等
    'scope': '本机 job 状态轮询',
    'params': {
        'type': 'object',
        'properties': {
            'job_id': {'type': 'string', 'description': '后台 job id（必填）'},
            'timeout_s': {'type': 'number', 'description': '最长等待秒数 1~600，默认 30；到期未终态则返回 wait_timeout=true'},
            'tail': {'type': 'integer', 'description': '到期时附带尾部输出行数，默认 20'},
        },
        'required': ['job_id'],
    },
}


def handle(body, ctx):
    job_id = body.get('job_id') or ''
    if not job_id:
        ctx.send_json({'ok': False, 'error': '缺 job_id'})
        return
    timeout_s = body.get('timeout_s')
    try:
        timeout_s = max(1, min(600, int(timeout_s if timeout_s not in (None, '') else 30)))
    except Exception:
        timeout_s = 30
    tail_lines = int(body.get('tail') or 20)

    deadline = time.time() + timeout_s
    snap = None
    while True:
        snap = _sj.snapshot(job_id)
        if snap is None:
            ctx.send_json({'ok': False, 'error': 'job 不存在: %s' % job_id})
            return
        if snap.get('state') not in ('running', None):
            break
        if time.time() >= deadline:
            break
        time.sleep(0.5)

    finished = bool(snap.get('state') not in ('running', None))
    result = {'ok': True, 'job_id': job_id, 'state': snap.get('state'),
              'exit_code': snap.get('exit_code'), 'finished': finished,
              'pid': snap.get('pid'), 'timed_out': snap.get('timed_out'),
              'out_bytes': snap.get('out_bytes'), 'err_bytes': snap.get('err_bytes'),
              'wait_timeout': (not finished)}
    if not finished:
        result['note'] = '仍在运行（wait %ss 到期）——可再次 job_wait 或 job_output 读增量输出' % timeout_s
    if tail_lines and tail_lines > 0:
        try:
            txt, _o, _x = _sj.read_stream(job_id, 'stdout', 0, 60000,
                                          tail_lines=int(tail_lines))
            result['tail'] = txt
        except Exception:
            pass
    ctx.send_json(result)
