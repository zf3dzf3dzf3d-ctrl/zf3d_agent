#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""job_kill — 终止后台 shell job（整树）（D6·alpha 车道 2026-12-06）

对标 Claude Code KillShell：Windows taskkill /T /F 整树；POSIX killpg。
只对已登记 pid 的 job 生效（防任意 pid 杀）；终态 job 幂等跳过。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from tools.coding.backend import shell_job as _sj
except ImportError:
    import shell_job as _sj

TOOL_META = {
    'capability': ['shell', 'process'],
    'risk': 'medium',                     # 杀进程树；仅限本系统登记的后台 job pid
    'rw': 'x',
    'idempotent': True,                   # 终态 job 再 kill 幂等跳过
    'scope': '本系统登记的后台 job 进程树',
    'params': {
        'type': 'object',
        'properties': {
            'job_id': {'type': 'string', 'description': '后台 job id（必填）'},
            'reason': {'type': 'string', 'description': '终止原因留痕（≤120字，默认 manual）'},
        },
        'required': ['job_id'],
    },
}


def handle(body, ctx):
    job_id = body.get('job_id') or ''
    if not job_id:
        ctx.send_json({'ok': False, 'error': '缺 job_id'})
        return
    try:
        ok, note = _sj.kill_job(job_id, reason=str(body.get('reason') or 'manual')[:120])
    except Exception as e:
        ctx.send_json({'ok': False, 'error': 'kill 失败: %r' % e})
        return
    snap = _sj.snapshot(job_id) or {}
    ctx.send_json({'ok': ok, 'job_id': job_id, 'note': note,
                   'state': snap.get('state'), 'exit_code': snap.get('exit_code')})
