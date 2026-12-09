#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
bounded_read - 有界读取/注入（上下文攻坚二轮 D2，charlie 席 2026-12-05）
对标：Claude Code 记忆注入纪律（读回 CLAUDE.md 前 200 行封顶）、
Anthropic context engineering「bounded retrieval」——任何回灌进上下文的
材料必须有硬上限，防止一次 read 把整个窗口撑爆。

两把刀：
  1. clamp_text(text, ...)      纯函数：给任意文本加上界（行数/字节）
  2. handle(action='read_file')  工具面：读文件返回有界内容+降级说明
"""
import os


TOOL_META = {
    'capability': ['meta'],
    'risk': 'safe',
    'rw': 'r',
    'idempotent': True,
    'scope': 'bounded_read handler',
}

TOOL_NAME = 'bounded_read'

DEFAULT_MAX_LINES = 200
DEFAULT_MAX_BYTES = 25000


def clamp_text(text, max_lines=DEFAULT_MAX_LINES, max_bytes=DEFAULT_MAX_BYTES,
               label=''):
    """给文本加上界。超限截断并在尾部附一条显式提示（模型可见，知道被截了）。"""
    if not isinstance(text, str):
        text = '' if text is None else str(text)
    raw = text.encode('utf-8', errors='replace')
    truncated = False
    reasons = []

    # 先按行截
    lines = text.splitlines()
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        text = '\n'.join(lines)
        truncated = True
        reasons.append('lines %d→%d' % (len(lines) and lines and 0 or 0, max_lines))

    # 再按字节截（保守：从尾部回退，避免切破多字节字符）
    raw = text.encode('utf-8', errors='replace')
    if len(raw) > max_bytes:
        cut = max_bytes
        while cut > 0 and (raw[cut - 1] & 0xC0) == 0x80:
            cut -= 1
        text = raw[:cut].decode('utf-8', errors='replace')
        truncated = True
        reasons.append('bytes %d→%d' % (len(raw), max_bytes))

    if truncated:
        tag = '[有界注入:%s] 内容超过上限（%s），已截断。' \
              '如需全文请分段读取或用 search 定位。' % (
                  label or 'text', '; '.join(reasons))
        text = text + '\n\n' + tag
    return text


def read_bounded(path, max_lines=DEFAULT_MAX_LINES, max_bytes=DEFAULT_MAX_BYTES):
    """读文件返回 (内容, 元信息 dict)。文件不存在返回 (None, err)。"""
    if not os.path.isfile(path):
        return None, {'error': 'not found', 'path': path}
    size = os.path.getsize(path)
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        raw = f.read()
    text = clamp_text(raw, max_lines, max_bytes, label=os.path.basename(path))
    meta = {'path': path, 'file_bytes': size,
            'returned_bytes': len(text.encode('utf-8')),
            'clamped': len(text.encode('utf-8')) < size or size > max_bytes}
    return text, meta


def handle(body, ctx):
    action = body.get('action', 'read_file')
    if action == 'read_file':
        path = body.get('path', '')
        if not path:
            return {'ok': False, 'error': '缺少 path'}
        max_lines = int(body.get('max_lines', DEFAULT_MAX_LINES))
        max_bytes = int(body.get('max_bytes', DEFAULT_MAX_BYTES))
        text, meta = read_bounded(path, max_lines, max_bytes)
        if text is None:
            return {'ok': False, **meta}
        return {'ok': True, 'content': text, **meta}
    if action == 'clamp':
        # 纯文本有界化（供其他模块调用验证行为）
        return {'ok': True,
                'content': clamp_text(body.get('text', ''),
                                      int(body.get('max_lines', DEFAULT_MAX_LINES)),
                                      int(body.get('max_bytes', DEFAULT_MAX_BYTES)),
                                      body.get('label', ''))}
    return {'ok': False, 'error': '未知 action: %s' % action}
