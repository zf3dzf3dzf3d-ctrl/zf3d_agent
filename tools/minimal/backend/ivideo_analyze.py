#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ivideo_analyze - 视频理解：抽关键帧 + 本地 ASR + 视觉模型汇总（M4 alpha 2026-12-06）
引擎真源：server/video/video_analyze.py（本文件只是 AI 工具壳，对齐 video_status 模板）。"""

import os
import sys

TOOL_META = {
    'capability': ['ai', 'network'],
    'risk': 'medium',
    'rw': 'r',
    'idempotent': False,
    'scope': 'ivideo_analyze handler',
}

TOOL_NAME = 'ivideo_analyze'


def handle(body, ctx):
    try:
        body = body or {}
        source = str(body.get('source') or '').strip()
        if not source:
            ctx.send_json({'ok': False,
                           'error': 'source required（项目内本地路径或 https 直链）'})
            return
        here = os.path.dirname(os.path.abspath(__file__))                       # tools/minimal/backend
        root = os.path.dirname(os.path.dirname(os.path.dirname(here)))          # 项目根
        server_dir = os.path.join(root, 'server')
        if server_dir not in sys.path:
            sys.path.insert(0, server_dir)
        from video.video_analyze import analyze_video
        r = analyze_video(
            source,
            question=str(body.get('question') or '')[:500] or None,
            max_frames=body.get('max_frames') or 8,
            with_asr=body.get('with_asr', True))
        ctx.send_json(r)
    except Exception as e:
        ctx.send_json({'ok': False, 'error': str(e)})
