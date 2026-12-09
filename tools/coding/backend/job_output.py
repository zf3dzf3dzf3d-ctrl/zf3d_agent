#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""job_output — 读后台 shell job 输出流（D6·alpha 车道 2026-12-06）

对标 Claude Code BashOutput：按 offset 增量读 / tail N 行 / 等新内容（wait_new_s）。
配合 run_code(background=true) 与 job_wait/job_kill 使用；job 元数据落
private/db/tool_jobs/<id>/meta.json，跨服务重启可续读。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from tools.coding.backend import shell_job as _sj
except ImportError:
    import shell_job as _sj

TOOL_META = {
    'capability': ['shell', 'process'],   # 读的是 shell job 的输出流
    'risk': 'low',                        # 只读 job 目录文件，不执行任何命令
    'rw': 'r',
    'idempotent': True,                   # 读流不改状态（offset 由调用方记账）
    'scope': '本机 job 输出（private/db/tool_jobs/）',
    'params': {
        'type': 'object',
        'properties': {
            'job_id': {'type': 'string', 'description': '后台 job id（run_code background=true 返回）；action=list/status/read 均需要'},
            'action': {'type': 'string', 'enum': ['read', 'list', 'status'], 'description': 'read=读输出流(默认) list=列出全部job status=查单job快照'},
            'offset': {'type': 'number', 'description': '字节偏移：从上次返回的 next_offset 续读增量'},
            'tail': {'type': 'integer', 'description': '只读尾部 N 行'},
            'wait_new_s': {'type': 'number', 'description': '最多等新内容秒数（0=立即返回）'},
            'which': {'type': 'string', 'enum': ['stdout', 'stderr'], 'description': '读哪条流，默认 stdout'},
            'max_bytes': {'type': 'integer', 'description': '单次返回字节上限，默认 60000'},
            'limit': {'type': 'integer', 'description': 'action=list 时返回条数上限，默认 20'},
        },
    },
}


def handle(body, ctx):
    action = (body.get('action') or 'read').strip().lower()
    job_id = body.get('job_id') or ''

    if action == 'list':
        jobs = _sj.list_jobs(limit=int(body.get('limit') or 20))
        brief = [{'job_id': j.get('job_id'), 'state': j.get('state'),
                  'cmd': (j.get('cmd') or '')[:80], 'pid': j.get('pid'),
                  'exit_code': j.get('exit_code'),
                  'started_at': j.get('started_at')} for j in jobs]
        ctx.send_json({'ok': True, 'jobs': brief, 'count': len(brief)})
        return

    if not job_id:
        ctx.send_json({'ok': False, 'error': '缺 job_id（后台任务由 run_code background=true 返回）；action=list 可列出全部 job'})
        return

    if action == 'status':
        snap = _sj.snapshot(job_id)
        if snap is None:
            ctx.send_json({'ok': False, 'error': 'job 不存在: %s' % job_id})
            return
        ctx.send_json({'ok': True, 'job': snap})
        return

    # 默认 read
    which = 'stderr' if str(body.get('which') or '').lower() in ('stderr', 'err', '2') else 'stdout'
    tail_lines = int(body.get('tail') or 0)
    offset = body.get('offset')
    wait_new_s = float(body.get('wait_new_s') or 0)
    max_bytes = int(body.get('max_bytes') or 60000)
    try:
        if tail_lines and tail_lines > 0:
            txt, new_off, extra = _sj.read_stream(
                job_id, which, 0, max_bytes, tail_lines=int(tail_lines))
            ctx.send_json({'ok': True, 'job_id': job_id, 'which': which,
                           'mode': 'tail', 'tail_lines': int(tail_lines),
                           'output': txt, 'offset': new_off, **extra})
            return
        off = int(offset) if offset not in (None, '') else 0
        txt, new_off, extra = _sj.read_stream(
            job_id, which, off, max_bytes, wait_new_s=wait_new_s)
        snap = _sj.snapshot(job_id)
        done = bool(snap and snap.get('state') not in ('running',))
        ctx.send_json({'ok': True, 'job_id': job_id, 'which': which,
                       'mode': 'incremental', 'output': txt,
                       'offset': new_off, 'next_offset': new_off,
                       'state': (snap or {}).get('state'),
                       'exit_code': (snap or {}).get('exit_code'),
                       'finished': done, **extra})
    except FileNotFoundError as e:
        ctx.send_json({'ok': False, 'error': str(e) + '（action=list 可列出全部 job）'})
    except ValueError as e:
        ctx.send_json({'ok': False, 'error': str(e)})
    except Exception as e:
        ctx.send_json({'ok': False, 'error': '读流失败: %r' % e})
