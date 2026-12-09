# -*- coding: utf-8 -*-
"""自动生成（server/tools/split_dispatch.py 机械拆分）：routes\api_dispatch_post.py 的
以 return 结尾精确 path 分支，逐支注册进路由注册表。

纯搬家：函数体来自原 if 分支逐行 dedent，未改任何语句。

【2026-12-07 路由治理·覆盖事故警示】本文件由拆分器「w 模式整体覆盖」维护：
历史上曾因重新生成把已积累的全部手工注册冲掉（本次事故把 362 条冲成 7 条，
幸有 git 头快照可恢复）。纪律：**禁止对 domain_legacy_*.py 直接跑拆分器重新生成**；
确需批量追加 handler 时，先 git 快照 + 事后源级双注册扫描。本文件已有
人工合并层（charlie 2026-12-07 终版 188 条）+ 机械迁移层，再生成即破坏。"""

from routes.dispatcher import route_post

# 公共 stdlib 兜底（机械迁移分支常用名；未被使用也无副作用）
import os
import sys
import json
import time
import threading
import re
import base64
import shutil
from datetime import datetime
from urllib.parse import parse_qs


def _dbg(where, e):
    """受控调试钩子（同款于 webview_client.py:73，2026-12-07 补）：
    默认 no-op（行为等价 pass）；ZF_DEBUG=1 时打印被吞异常。不引入日志洪水。"""
    if os.environ.get('ZF_DEBUG'):
        print('[dbg] %s: %s: %s' % (where, type(e).__name__, e))


def _make_tool_cap(outer=None, body=None):
    """共享的 ToolContext 捕获壳（与 api_dispatch_post.py:44 同款，2026-12-07 补）：
    send_json 结果收进 self._out；修复 ruff F821（迁移分支引用未定义名）。"""
    from tools.coding.backend.base import ToolContext

    class _ToolCap(ToolContext):
        def __init__(self, handler, body=None):
            try:
                super().__init__(handler, body)
            except Exception as e:
                _dbg("server/routes/domain_legacy_post.py:_make_tool_cap", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
            self._out = {}

        def send_json(self, obj, *a, **kw):
            self._out = obj or {}
    return _ToolCap(outer, body)


@route_post('/api/idol/save')
def _h_api_idol_save_1(self, path, parsed):
    # 原 do_POST 分支（path == '/api/idol/save'），机械搬家园
    self._handle_idol_save(self._read_body())
    return


@route_post('/api/idwatch/save')
def _h_api_idwatch_save_2(self, path, parsed):
    # 原 do_POST 分支（path == '/api/idwatch/save'），机械搬家园
    self._handle_idwatch_save(self._read_body())
    return


@route_post('/api/idwatch/refresh')
def _h_api_idwatch_refresh_3(self, path, parsed):
    # 原 do_POST 分支（path == '/api/idwatch/refresh'），机械搬家园
    self._handle_idwatch_refresh(self._read_body())
    return


@route_post('/api/idwatch/delete')
def _h_api_idwatch_delete_4(self, path, parsed):
    # 原 do_POST 分支（path == '/api/idwatch/delete'），机械搬家园
    self._handle_idwatch_delete(self._read_body())
    return


@route_post('/api/image-gen')
def _h_api_image_gen_5(self, path, parsed):
    # 原 do_POST 分支（path == '/api/image-gen'），机械搬家园
    from tools import get_handler
    try:
        body = self._read_body() or {}
        action = str(body.get('action') or 'generate')
        if action == 'status':
            from tools import get_handler
            from tools.coding.backend.base import ToolContext
            _mod = get_handler('image_gen')
            _cap = _make_tool_cap(self)
            _mod.handle({'action': 'status'}, _cap)
            _status = getattr(_cap, '_out', {})
            self._send_json({'ok': True, 'data': {'channels': [], 'providers': _status.get('providers', {}), 'total_today': 0, 'hint': '视觉模型与免费渠道已接入'}})
            return
        elif action in ('set_key', 'clear_key'):
            self._send_json({'ok': False, 'data': {'error': '请通过模型配置管理视觉模型密钥'}})
            return
        else:
            prompt = str(body.get('prompt', '') or '').strip()
            if action == 'edit':
                source_prompt = str(body.get('source_prompt', '') or '').strip()
                instruction = str(body.get('instruction', '') or prompt).strip()
                source_image = str(body.get('source_image', '') or body.get('image_url', '') or '').strip()
                prompt = (source_prompt + '\n修改要求：' + instruction).strip() if source_prompt else instruction
            if not prompt:
                self._send_json({'ok': False, 'data': {'error': '请输入图片描述或修改要求'}}, 400)
                return
            from tools import get_handler
            _mod = get_handler('image_gen')
            _cap = _make_tool_cap(self)
            _mod.handle({'action': 'generate', 'prompt': prompt, 'size': body.get('size', '1024x1024'), 'model': body.get('model') or None, 'image_url': (body.get('source_image') if action == 'edit' else None) or None}, _cap)
            result = getattr(_cap, '_out', {})
            if result.get('url'):
                self._send_json({'ok': True, 'data': {'tools': 'image_gen', 'images': [{'url': result.get('url')}], 'url': result.get('url'), 'provider': result.get('provider'), 'model': result.get('model'), 'channel': result.get('provider'), 'channel_name': result.get('provider'), 'size': result.get('size'), 'bytes': result.get('bytes', '')}})
            else:
                self._send_json({'ok': False, 'data': {'error': result.get('error', '图片生成失败')}})
    except Exception as e:
        self._send_json({'ok': False, 'data': {'error': str(e)}})
    return


@route_post('/api/zf3d/site-config')
def _h_api_zf3d_site_config_6(self, path, parsed):
    # 原 do_POST 分支（path == '/api/zf3d/site-config'），机械搬家园
    self._handle_zf3d_site_config()
    return


# [golf 2026-12-07 紧急回填] 2776b208 收编 clobber 丢失（lost-update：本块 12-04 人工增补晚于机械迁移基线，重写时被覆盖）。P0 停止通道，前端 agent-00-send-status.js 活调用。
@route_post('/api/agent_loop/stop')
def _h_api_agent_loop_stop_187(self, path, parsed):
    # 【2026-12-04 delta·停止循环区】P0：生产主环停止通道。
    # 此前用户点停止只 abort 前端 HTTP 连接，服务端 agent 循环（最长
    # 50 轮×6 段续命）无感知继续调上游烧 token。此处登记停止意图，
    # run_agent_loop 循环顶部检查后安全退出（协作式，一轮内必达）。
    # 幂等；带 session_id/box_id 定向停，不带则停最近一路（单用户控制台常态）。
    try:
        raw = self._read_body()
        body = raw if isinstance(raw, dict) else json.loads(raw or '{}')
    except (OSError, ValueError, TypeError, UnicodeDecodeError):
        body = {}
    from engines.common import agent_loop as _al
    _n = _al.request_stop(
        session_id=str(body.get('session_id') or body.get('_session_id') or ''),
        box_id=str(body.get('box_id') or body.get('_box_id') or ''))
    self._send_json({'ok': True, 'registered': _n})
    return
