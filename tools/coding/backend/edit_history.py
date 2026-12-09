#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
edit_history - 编辑历史查询（编辑精度三期 G6，bravo 2026-12-06）

定位：_editjournal（二期 U，只增日志 + undo_last_edit 链）的只读查询面。
undo_last 动作已挂 replace_text（二期 alpha 交付）；本工具补齐「看」的能力：
  - AI 连续编辑后自检：这个文件被改了几次、最近一次何时
  - undo 前先查：确认回滚目标与备份存在，防盲撤销
  - 多窗协作审计：查同文件被改过几轮

纯只读：绝不写 journal、绝不改文件、绝不执行 undo（undo 仍走 replace_text undo_last）。
journal 条目只含 ts + backup 路径，不含内容快照与作者，审计粒度以日志为准。
"""


TOOL_META = {
    'capability': ['meta'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'edit_history handler',
}
TOOL_NAME = 'edit_history'


def handle(body, ctx):
    paths = body.get('paths') or []
    if not paths:
        p = body.get('path', '')
        paths = [p] if p else []
    try:
        limit = max(1, min(50, int(body.get('limit', 10))))
    except (TypeError, ValueError):
        limit = 10

    if not paths:
        return ctx.send_error('edit_history: 需要传 path 或 paths')

    from tools.coding.backend import _editjournal

    results = []
    for p in paths:
        if not p or not isinstance(p, str):
            results.append({'path': p, 'ok': False, 'error': 'invalid path'})
            continue
        try:
            hist = _editjournal.history(p, limit=limit)
            k = _editjournal._key(p)
            results.append({'path': p, 'ok': True, 'key': k,
                            'count': len(hist), 'history': hist})
        except Exception as ex:
            results.append({'path': p, 'ok': False, 'error': str(ex)})

    ok_all = all(r.get('ok') for r in results)
    return ctx.send_json({'ok': ok_all, 'results': results})
