# -*- coding: utf-8 -*-
"""自动生成（server/tools/split_dispatch.py 机械拆分）：routes\api_dispatch_get.py 的
以 return 结尾精确 path 分支，逐支注册进路由注册表。

纯搬家：函数体来自原 if 分支逐行 dedent，未改任何语句；
重新生成会整体覆盖本文件。"""

from routes.dispatcher import route_get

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


@route_get('/api/matrix/board')
def _h_api_matrix_board_1(self, path, parsed):
    # 原 do_GET 分支（path == '/api/matrix/board'），机械搬家园
    from routes.matrix_board_api import json_payload as _bjp, render_html as _brh
    from routes.matrix_board_api import json_payload as _bjp, render_html as _brh
    try:
        from routes.matrix_board_api import json_payload as _bjp, render_html as _brh
        if 'view=html' in (parsed.query or ''):
            _body = _brh().encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(_body)))
            self.end_headers()
            self.wfile.write(_body)
        else:
            self._send_json(_bjp())
    except Exception:
        try:
            self._send_json({'ok': False, 'error': 'board hook failed'}, 500)
        except Exception as e:
            _dbg('server/routes/api_dispatch_get.py:L51', e)
    return


# [golf 2026-12-07 紧急回填] 2776b208 收编 clobber 丢失（lost-update 同因）。monitor=会话活跃度面板，turns=agent_turns 读取接口。
@route_get('/api/agent/turns')
def _h_api_agent_turns_51(self, path, parsed):
    # 原 do_GET 分支（path == '/api/agent/turns'），机械搬家园
    from db import get_agent_turns
    qs = parse_qs(parsed.query)
    sid = (qs.get('session_id') or [''])[0]
    if not sid:
        self._send_json({'ok': False, 'err': 'missing session_id'}, 400)
        return
    try:
        from db import get_agent_turns
        rows = get_agent_turns(sid)
        self._send_json({'ok': True, 'session_id': sid, 'turns': rows})
    except Exception as e:
        self._send_json({'ok': False, 'err': str(e)}, 500)
    return


@route_get('/api/agent/monitor')
def _h_api_agent_monitor_52(self, path, parsed):
    # 原 do_GET 分支（path == '/api/agent/monitor'），机械搬家园
    from db import db_read
    qs = parse_qs(parsed.query)
    try:
        limit = min(max(int((qs.get('limit') or ['20'])[0]), 1), 200)
    except ValueError:
        limit = 20
    try:
        from db import db_read
        rows = db_read("\n                    SELECT session_id,\n                           COUNT(*) AS msg_count,\n                           SUM(CASE WHEN role='tool_call' OR role='tool' THEN 1 ELSE 0 END) AS tool_count,\n                           SUM(CASE WHEN role='error' THEN 1 ELSE 0 END) AS error_count,\n                           MAX(created_at) AS last_ts\n                    FROM agent_turns\n                    WHERE created_at > ?\n                    GROUP BY session_id\n                    ORDER BY last_ts DESC\n                    LIMIT ?", (int(time.time()) - 86400 * 7, limit))
        sessions = []
        now = int(time.time())
        for r in rows:
            sid = r['session_id']
            n, tools, errs = (r.get('msg_count') or 0, r.get('tool_count') or 0, r.get('error_count') or 0)
            last_ts = r.get('last_ts')
            last = db_read('SELECT role, content FROM agent_turns WHERE session_id=? ORDER BY id DESC LIMIT 1', (sid,), fetch='one')
            last_role = (last or {}).get('role', '')
            last_content = ((last or {}).get('content') or '')[:200]
            if last_role == 'error':
                status = 'error'
            elif last_role == 'assistant' and now - int(last_ts or 0) > 600:
                status = 'done'
            elif now - int(last_ts or 0) > 3600:
                status = 'stalled'
            else:
                status = 'running'
            sessions.append({'session_id': sid, 'status': status, 'msg_count': n or 0, 'tool_count': tools or 0, 'error_count': errs or 0, 'last_ts': last_ts, 'last_role': last_role, 'last_content': last_content})
        self._send_json({'ok': True, 'now': now, 'sessions': sessions})
    except Exception as e:
        self._send_json({'ok': False, 'err': str(e)}, 500)
    return
