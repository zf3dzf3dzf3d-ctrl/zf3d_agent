#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wait - 智能等待（升级 v3：裸 sleep → 条件等待）

四种模式：
  sleep          经典睡眠（兼容旧用法，≤300s）
  until_task     等待 shell_bg 后台任务结束（轮询其状态，完成即返回快照，避免 AI 空转轮询）
  until_file     等待文件出现/被修改（长构建产物、下载落盘等场景）
  until_output   等待后台任务输出中出现匹配模式（服务就绪检测：listening on / Build complete 等，
                 命中即返回，对标 Claude Code 等服务就绪型智能等待）

设计原则：等待期间不阻塞服务器其他请求线程的时间片（分段 sleep），
返回值始终带 elapsed 与条件满足证据，AI 拿到即可继续推理，不再「再等 30 秒再试」式盲轮询。
"""
import os
import re
import time


TOOL_META = {
    'capability': ['meta'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'wait handler',
}

TOOL_NAME = 'wait'

_MAX_SLEEP = 300       # sleep 上限保持旧契约
_MAX_TOTAL = 600       # 条件等待总上限（轮询模式，分段让出时间片）
_POLL_INTERVAL = 2.0   # 轮询间隔秒


def _try_shell_bg():
    try:
        from tools.coding.backend import shell_bg as _bg
        return _bg
    except ImportError:
        import shell_bg as _bg
        return _bg


def handle(body, ctx):
    try:
        mode = str(body.get('mode', 'sleep') or 'sleep').lower()
        if mode == 'sleep':
            _do_sleep(body, ctx)
        elif mode == 'until_task':
            _do_until_task(body, ctx)
        elif mode == 'until_file':
            _do_until_file(body, ctx)
        elif mode == 'until_output':
            _do_until_output(body, ctx)
        else:
            ctx.send_error('不支持的 mode: %s（可用: sleep/until_task/until_file/until_output）' % mode)
    except Exception as e:
        ctx.send_error(str(e))


def _do_sleep(body, ctx):
    try:
        seconds = float(body.get('seconds', 0))
    except (TypeError, ValueError):
        seconds = 0
    actual = min(max(seconds, 0), _MAX_SLEEP)
    t0 = time.time()
    time.sleep(actual)
    ctx.send_json({
        'ok': True,
        'mode': 'sleep',
        'actual': actual,
        'seconds': seconds,
        'elapsed': round(time.time() - t0, 2),
    })


def _do_until_task(body, ctx):
    task_id = str(body.get('task_id', '') or '')
    timeout = body.get('timeout', _MAX_TOTAL)
    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        timeout = _MAX_TOTAL
    timeout = min(max(timeout, _POLL_INTERVAL), _MAX_TOTAL)

    _bg = _try_shell_bg()
    t0 = time.time()
    while True:
        t = _bg._get_task(task_id)
        if t is None:
            ctx.send_json({'ok': False, 'mode': 'until_task',
                           'error': '后台任务不存在: %s（可能已结束被 gc，用 shell_bg(action=list) 或 read 查历史）' % task_id})
            return
        snap = _bg._reap(t)
        if snap['status'] != 'running':
            ctx.send_json({
                'ok': True,
                'mode': 'until_task',
                'task': snap,
                'elapsed': round(time.time() - t0, 2),
                'new_output': _bg._clip(_bg._drain_new(t)) if snap['status'] in ('done', 'timeout', 'killed') else '',
            })
            return
        if time.time() - t0 >= timeout:
            ctx.send_json({
                'ok': False,
                'mode': 'until_task',
                'timeout': True,
                'task': snap,
                'elapsed': round(time.time() - t0, 2),
                'hint': '等待超时但任务仍在运行；可继续 wait(until_task) 或 shell_bg(action=poll) 增量收输出',
            })
            return
        time.sleep(_POLL_INTERVAL)


def _do_until_file(body, ctx):
    path = str(body.get('path', '') or '').strip()
    if not path:
        ctx.send_json({'ok': False, 'error': 'path 必填'})
        return
    p = os.path.abspath(path)
    # 项目目录内白名单（与文件工具边界一致；shell_bg 起的命令产物通常在项目内）
    proj = getattr(ctx, 'project_dir', None)
    if proj:
        proj = os.path.abspath(proj)
        if not (p == proj or p.startswith(proj + os.sep) or p.startswith(proj + '/')):
            # TEMP 目录放行（构建器常写 TEMP）
            tp = os.environ.get('TEMP', '')
            if not (tp and os.path.abspath(tp) and p.startswith(os.path.abspath(tp))):
                ctx.send_json({'ok': False, 'error': 'path 越界：仅允许项目目录内或 TEMP 下的文件'})
                return
    timeout = body.get('timeout', _MAX_TOTAL)
    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        timeout = _MAX_TOTAL
    timeout = min(max(timeout, _POLL_INTERVAL), _MAX_TOTAL)
    min_size = body.get('min_size', 0)
    try:
        min_size = int(min_size)
    except (TypeError, ValueError):
        min_size = 0

    t0 = time.time()
    while True:
        exists = os.path.exists(p)
        size = os.path.getsize(p) if exists else 0
        if exists and size >= min_size and size > 0:
            ctx.send_json({
                'ok': True,
                'mode': 'until_file',
                'path': p,
                'size': size,
                'elapsed': round(time.time() - t0, 2),
            })
            return
        if exists and size == 0 and min_size == 0:
            # 文件存在但 0 字节：短暂稳定确认（1s 后仍在且仍≥0 即算就绪）
            time.sleep(1.0)
            size2 = os.path.getsize(p) if os.path.exists(p) else -1
            ctx.send_json({
                'ok': True,
                'mode': 'until_file',
                'path': p,
                'size': size2,
                'elapsed': round(time.time() - t0, 2),
                'note': '文件存在（%d 字节）' % size2,
            })
            return
        if time.time() - t0 >= timeout:
            ctx.send_json({
                'ok': False,
                'mode': 'until_file',
                'timeout': True,
                'path': p,
                'exists': exists,
                'size': size,
                'elapsed': round(time.time() - t0, 2),
            })
            return
        time.sleep(_POLL_INTERVAL)


def _do_until_output(body, ctx):
    """v3 新增：等后台任务输出中出现匹配模式（轮询环形缓冲全文正则搜索），
    对标「等服务就绪」的智能等待——如等服务器打 listening on、等构建打 Build complete。
    匹配命中或任务结束即返回，避免 AI 盲轮询。"""
    task_id = str(body.get('task_id', '') or '')
    pattern = str(body.get('pattern', '') or '')
    if not task_id or not pattern:
        ctx.send_json({'ok': False, 'mode': 'until_output',
                       'error': 'task_id 与 pattern 均必填'})
        return
    try:
        rx = re.compile(pattern, re.IGNORECASE)
    except re.error as e:
        ctx.send_json({'ok': False, 'mode': 'until_output',
                       'error': '正则无效: %r' % e})
        return
    timeout = body.get('timeout', _MAX_TOTAL)
    try:
        timeout = float(timeout)
    except (TypeError, ValueError):
        timeout = _MAX_TOTAL
    timeout = min(max(timeout, _POLL_INTERVAL), _MAX_TOTAL)
    _bg = _try_shell_bg()
    if _bg is None:
        ctx.send_json({'ok': False, 'mode': 'until_output',
                       'error': 'shell_bg 模块不可用'})
        return
    t0 = time.time()
    while True:
        t = _bg._get_task(task_id)
        if t is None:
            ctx.send_json({'ok': False, 'mode': 'until_output',
                           'error': '后台任务不存在: %s' % task_id})
            return
        snap = _bg._reap(t)
        with _bg._LOCK:
            full = ''.join(ln for _, ln in t['lines'])
        m = rx.search(full)
        if m:
            ctx.send_json({
                'ok': True, 'mode': 'until_output', 'task_id': task_id,
                'matched': True, 'match': m.group(0)[:200],
                'line_no': full[:m.start()].count(chr(10)) + 1,
                'context': _bg._clip(full[max(0, m.start() - 200):m.end() + 200]),
                'task': snap,
                'elapsed': round(time.time() - t0, 2),
                'waited_for': pattern,
                'note': '输出中出现匹配，立即返回',
            })
            return
        if snap['status'] != 'running':
            ctx.send_json({
                'ok': True, 'mode': 'until_output', 'task_id': task_id,
                'matched': False, 'task': snap,
                'elapsed': round(time.time() - t0, 2),
                'note': '任务已结束（%s）但输出未出现匹配' % snap['status'],
            })
            return
        if time.time() - t0 >= timeout:
            ctx.send_json({
                'ok': False, 'mode': 'until_output', 'timeout': True,
                'task': snap, 'elapsed': round(time.time() - t0, 2),
                'hint': '超时未匹配；可继续 wait(until_output) 或 shell_bg read(mode=grep) 复查',
            })
            return
        time.sleep(_POLL_INTERVAL)
