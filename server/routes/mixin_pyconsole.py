# -*- coding: utf-8 -*-
"""Mixin: 内部 Python 工作台（指挥台第 2 个 tab 的后端）。

路由：POST /api/pyconsole/exec | GET /api/pyconsole/history
安全：仅接受 127.0.0.1 本机请求；30s 超时；输出截断 64KB；
     环境变量 ZF_PYCONSOLE=off 可整体禁用。
回显：run_code 钩子（dispatch_swarm_seg1）会把智能体后台执行的命令
     写入环形缓冲 pyconsole_history，工作台可读（只读回显，可看可输入）。
"""

def _dbg(where, e):
    """受控调试钩子【吞异常治理 2026-12-02 bravo】：默认 no-op（行为等价 pass）；
    设 ZF_DEBUG=1 时打印被吞掉的异常，供排查。不引入日志洪水。
    【吞异常治理 2026-12-06 charlie】logging 自带 handler 异常隔离（不向调用方抛），
    去 try 直调。【拷贝同步 2026-12-07 delta】全路由 72 份受控钩子对齐唯一真源 _shared.py。"""
    import os
    if os.environ.get("ZF_DEBUG"):
        log.info(f"[zf-dbg] {where}: {type(e).__name__}: {e}")

import os
import json
import threading
import time
from collections import deque
from routes._shared import *
from routes.mixin_base import MixinBase

from util_log import get_logger

log = get_logger('pyconsole')
_PYCONSOLE_TIMEOUT = 30          # 秒
_PYCONSOLE_MAX_OUT = 64 * 1024   # 输出截断
_pyconsole_enabled = None        # None=未求值
_pyconsole_token = None          # 一次性 exec token（缺失会致 _pyconsole_token_state NameError）

# 环形回显缓冲（智能体 run_code 钩子 + 用户工作台共用）
_pyconsole_history = deque(maxlen=100)
_pyconsole_hist_lock = threading.Lock()


def pyconsole_push(kind, code, output, exit_code=None):
    """run_code 钩子调用：只读回显一条记录。try/except 全包，绝不影响主流程。"""
    try:
        with _pyconsole_hist_lock:
            _pyconsole_history.append({
                'ts': time.strftime('%H:%M:%S'),
                'kind': kind,       # 'agent' | 'user'
                'code': str(code)[:2000],
                'output': str(output or '')[:4000],
                'exit': exit_code,
            })
    except Exception as e:  # 吞异常治理 2026-12-02 bravo
        _dbg("server/routes/mixin_pyconsole.py:L42", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】


def pyconsole_history_snapshot(limit=50):
    with _pyconsole_hist_lock:
        return list(_pyconsole_history)[-limit:]


def _pyconsole_gate():
    """总开关 ZF_PYCONSOLE（进程内调用无 IP 概念，只查开关）。"""
    global _pyconsole_enabled
    if _pyconsole_enabled is None:
        _pyconsole_enabled = os.environ.get('ZF_PYCONSOLE', 'on').lower() != 'off'
    if not _pyconsole_enabled:
        return False, 'pyconsole 已禁用（设置环境变量 ZF_PYCONSOLE=on 可开启）'
    return True, ''


def pyconsole_exec_direct(code, cwd=None, kind='agent'):
    """供模型工具（console.exec）直接调用的执行通道：
    与 HTTP handler 同一套超时/截断/回显逻辑，不绕 HTTP、无 token 概念（进程内天然本机）。
    返回 dict: {ok, exit, output} 或 {ok: False, error}。"""
    ok, msg = _pyconsole_gate()
    if not ok:
        return {'ok': False, 'error': msg}
    code = str(code or '').strip()
    if not code:
        return {'ok': False, 'error': '缺少 code'}
    wd = str(cwd or '').strip() or os.getcwd()
    if not os.path.isdir(wd):
        return {'ok': False, 'error': 'cwd 不存在: %s' % wd}
    try:
        from engines.common.shell_exec import run_shell
        rc, _out_b, _err_b, _note = run_shell(code, timeout=_PYCONSOLE_TIMEOUT, cwd=wd)
        out = (_out_b.decode('utf-8', errors='replace')
               + _err_b.decode('utf-8', errors='replace'))
        if len(out) > _PYCONSOLE_MAX_OUT:
            out = out[:_PYCONSOLE_MAX_OUT] + '\n...(输出已截断)'
        if _note:
            out = (out + '\n[note] ' + _note)[:_PYCONSOLE_MAX_OUT + 200]
        pyconsole_push(kind, code, out, rc)
        return {'ok': True, 'exit': rc, 'output': out}
    except Exception as e:
        pyconsole_push(kind, code, 'error: %s' % e, -1)
        return {'ok': False, 'error': str(e)}


class MixinPyconsole(MixinBase):

    def _pyconsole_allowed(self):
        """仅本机 + 开关 + exec 一次性 token（阶段三·借鉴 DSB 报告 T4）。"""
        global _pyconsole_enabled
        if _pyconsole_enabled is None:
            _pyconsole_enabled = os.environ.get('ZF_PYCONSOLE', 'on').lower() != 'off'
        if not _pyconsole_enabled:
            return False, 'pyconsole 已禁用（设置环境变量 ZF_PYCONSOLE=on 可开启）'
        ip = self.client_address[0] if self.client_address else ''
        if ip not in ('127.0.0.1', '::1', 'localhost'):
            return False, 'pyconsole 仅限本机 127.0.0.1 调用'
        return True, ''

    @staticmethod
    def _pyconsole_token_state():
        """一次性 token：【2026-11-05 安全整改】默认 strict（缺失直接拒绝）；ZF_PYCONSOLE_TOKEN=warn 可降级为仅告警。
        token 由服务启动时生成并打印，前端工作台随请求带回 _token 字段。"""
        global _pyconsole_token
        strict = os.environ.get('ZF_PYCONSOLE_TOKEN', 'strict').lower() != 'warn'
        if not _pyconsole_token:
            _pyconsole_token = os.urandom(16).hex()
            log.info('[PyConsole] exec token: %s... (mode=%s)' % (
                _pyconsole_token[:8], 'strict' if strict else 'warn'))  # 只打印前8位，防全量 token 泄漏到日志
        return _pyconsole_token, strict

    def _handle_pyconsole_exec(self):
        ok, msg = self._pyconsole_allowed()
        if not ok:
            self._send_json({'ok': False, 'error': msg}, 403)
            return
        try:
            length = int(self.headers.get('Content-Length', 0) or 0)
            raw = self._cached_body(length) if length > 0 else b'{}'
            data = json.loads(raw.decode('utf-8') or '{}')
        except Exception as e:
            self._send_json({'ok': False, 'error': 'json 解析失败: %s' % e}, 400)
            return
        code = str(data.get('code') or '').strip()
        if not code:
            self._send_json({'ok': False, 'error': '缺少 code'}, 400)
            return
        wd = str(data.get('cwd') or '').strip() or os.getcwd()
        if not os.path.isdir(wd):
            self._send_json({'ok': False, 'error': 'cwd 不存在: %s' % wd}, 400)
            return
        # 一次性 token 校验（阶段三）：warn 模式缺失仅告警放行；strict 模式强制。
        # 【P1#28 修复 2026-12-04】比较改常量时间；warn 降级加底线：带浏览器 Origin
        # 的跨站请求一律拒绝（否则跨站页面可无 token 打任意 Python=提权原语），
        # 仅本机非浏览器调用方（CLI/curl）维持告警放行。
        tok, strict = self._pyconsole_token_state()
        given = str(data.get('_token') or '').strip()
        import hmac as _hmac
        if not _hmac.compare_digest(given, tok):
            if strict:
                self._send_json({'ok': False, 'error': 'pyconsole exec 需要有效一次性 token'}, 403)
                return
            try:
                from security import _is_cross_site_browser_request
                if _is_cross_site_browser_request(self):
                    self._send_json({'ok': False,
                                     'error': 'Forbidden: 跨站浏览器请求必须携带有效 token（warn 模式不豁免）'}, 403)
                    return
            except ImportError:
                pass  # security 模块缺失时维持原 warn 行为（仅本机可达）
            log.warning('[PyConsole] WARN exec without valid token (warn mode, same-machine non-browser)')
        else:
            # 用后即废
            globals()['_pyconsole_token'] = None
        try:
            r = pyconsole_exec_direct(code, wd, kind='user')
            if r.get('ok'):
                self._send_json({'ok': True, 'exit': r['exit'], 'output': r['output']}, 200)
            else:
                # 区分超时/其他错误与 HTTP 层校验错误（等价迁移自原内联逻辑）
                if '超时' in str(r.get('error', '')):
                    self._send_json({'ok': False, 'error': r['error']}, 200)
                elif 'cwd 不存在' in str(r.get('error', '')):
                    self._send_json({'ok': False, 'error': r['error']}, 400)
                else:
                    self._send_json({'ok': False, 'error': r['error']}, 200)
        except Exception as e:
            self._send_json({'ok': False, 'error': str(e)}, 200)

    def _handle_pyconsole_history(self):
        ok, msg = self._pyconsole_allowed()
        if not ok:
            self._send_json({'ok': False, 'error': msg}, 403)
            return
        # 【渗透修复 2026-12-01 bravo·M2】历史含智能体执行的命令与输出（可能含敏感信息）。
        # 不强制 exec 一次性 token（前端轮询历史会不断消耗 token，体验断裂），
        # 改为跨站浏览器请求检测：同源注入页 fetch 必带异源 Origin → 拒；
        # 纯本机 curl/工具调用不受影响（能直连回环者本就能读盘，历史不构成增量泄露面）。
        try:
            from security import _is_cross_site_browser_request
            if _is_cross_site_browser_request(self):
                self._send_json({'ok': False, 'error': 'Forbidden: cross-site request to loopback is not allowed'}, 403)
                return
        except Exception as e:  # 吞异常治理 2026-12-02 bravo
            _dbg("server/routes/mixin_pyconsole.py:L176", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
        self._send_json({'ok': True, 'history': pyconsole_history_snapshot()}, 200)
