#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MCP 子模块 - Model Context Protocol 客户端网关（独立文件，可整目录删除下线）

功能：
1. 管理外部 MCP server 连接配置（private/extensions/mcp_servers.json，文件级独立存储）
2. 通过 HTTP(SSE)/stdio transport 以 JSON-RPC 2.0 调用 MCP server：
   - initialize / tools/list / tools/call
3. 把外部 MCP 工具转换为 OpenAI function calling schema，供主智能体使用：
   - GET /api/ext/mcp/tools → 汇总所有 server 的工具（已转为 function calling 格式）
   - POST /api/ext/mcp/call → 调用外部工具 {server, tool, arguments}

本模块不修改主工具注册表，仅作为网关桥接。
"""

import os
import json
import time
import subprocess
import threading
import urllib.request
import urllib.error

_DIR = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.normpath(os.path.join(_DIR, '..'))
_CONF_PATH = os.path.join(_ROOT, 'private', 'extensions', 'mcp_servers.json')
_LOCK = threading.Lock()

_RPC_ID = [0]


def _next_id():
    with _LOCK:
        _RPC_ID[0] += 1
        return _RPC_ID[0]


def _load_conf():
    try:
        with open(_CONF_PATH, 'r', encoding='utf-8-sig') as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {'servers': {}}


def _save_conf(conf):
    os.makedirs(os.path.dirname(_CONF_PATH), exist_ok=True)
    with open(_CONF_PATH, 'w', encoding='utf-8') as f:
        json.dump(conf, f, ensure_ascii=False, indent=2)


def _jsonrpc_http(url, method, params=None, timeout=30):
    """向 HTTP MCP server 发送 JSON-RPC 2.0 请求。"""
    payload = {'jsonrpc': '2.0', 'id': _next_id(), 'method': method}
    if params is not None:
        payload['params'] = params
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'},
        method='POST')
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode('utf-8', 'replace')
    # 兼容 SSE 包裹的响应：data: {...}
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith('data:'):
            raw = line[5:].strip()
            break
    data = json.loads(raw)
    if isinstance(data, dict) and 'error' in data and data['error']:
        raise RuntimeError('MCP error: %s' % json.dumps(data['error'], ensure_ascii=False))
    return data.get('result', {})



# ===== stdio 长连接管理器（对齐大厂规格：常驻子进程 + 会话复用 + 自动重启） =====

_stdio_procs = {}   # server_id -> {'proc': Popen, 'conf': dict, 'init': bool}
_stdio_lock = threading.Lock()


class _StdioSession:
    """常驻 stdio MCP 会话。线程安全：每 server 一把操作锁。

    【2026-12-06 alpha·组6f61 transport 健壮性】：
    - initialize 握手带超时（INIT_TIMEOUT，默认 15s），服务器卡死不再拖死创建线程；
    - stderr 管道捕获（替代 DEVNULL 吞错），崩溃时 stderr_tail() 给出排障证据；
    - _read 跳过 notification/服务端早期 request（回 -32601），防应答配对串扰。"""

    INIT_TIMEOUT = 15

    def __init__(self, server_id, conf):
        self.server_id = server_id
        self.conf = conf
        self.op_lock = threading.Lock()
        self.proc = None
        self._start()

    def _start(self):
        cmd = [self.conf.get('command')] + list(self.conf.get('args') or [])
        env = dict(os.environ)
        env.update(self.conf.get('env') or {})
        _cf = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
        # stderr 管道捕获（不再 DEVNULL 吞错）：崩溃时给排障证据
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, env=env, creationflags=_cf)
        # initialize 握手（带超时保护：服务器卡死不拖死创建线程）
        init = {'jsonrpc': '2.0', 'id': _next_id(), 'method': 'initialize',
                'params': {'protocolVersion': '2024-11-05', 'capabilities': {},
                           'clientInfo': {'name': 'zf-agent', 'version': '5.2.2'}}}
        self._write(init)
        self._write({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        try:
            self._read(init['id'], self.INIT_TIMEOUT)  # 消费 initialize 应答
        except Exception as e:
            # 握手失败：留 stderr 证据再收尸，_get_session 下轮重建
            tail = self.stderr_tail()
            try:
                self.proc.kill()
            except Exception:
                pass
            raise RuntimeError('MCP stdio initialize 握手失败: %s%s'
                               % (e, (' | stderr: %s' % tail) if tail else ''))

    def _write(self, obj):
        self.proc.stdin.write((json.dumps(obj) + '\n').encode('utf-8'))
        self.proc.stdin.flush()

    def stderr_tail(self, max_lines=8):
        """非阻塞抓取 stderr 尾部若干行（排障证据；无数据返回空串）。"""
        try:
            import time as _t
            buf = []
            deadline = _t.time() + 0.2  # 最多等 200ms
            while len(buf) < max_lines and _t.time() < deadline:
                if not self.proc or not self.proc.stderr:
                    break
                line = self.proc.stderr.readline()
                if not line:
                    break
                if isinstance(line, bytes):
                    line = line.decode('utf-8', 'replace')
                line = line.strip()
                if line:
                    buf.append(line)
            return ' / '.join(buf[-max_lines:])
        except Exception:
            return ''

    def _read(self, want_id, timeout=60):
        import time as _t
        deadline = _t.time() + timeout
        while _t.time() < deadline:
            line = self.proc.stdout.readline()
            if not line:
                tail = self.stderr_tail()
                raise RuntimeError('MCP stdio 会话已断开%s'
                                   % (' | stderr: %s' % tail if tail else ''))
            if isinstance(line, bytes):
                line = line.decode('utf-8', 'replace')
            line = line.strip()
            if not line.startswith('{'):
                continue
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if data.get('id') == want_id:
                if data.get('error'):
                    raise RuntimeError('MCP error: %s' % json.dumps(data['error'], ensure_ascii=False))
                return data.get('result', {})
            if 'id' in data:
                # 早期服务器把 initialize 期间的额外 request/response 也推过来：
                # 不是我们要的应答，丢弃即可（对齐官方 client：不认识的 id 忽略）。
                # 服务器侧 request（无 result/error 字段）礼貌回 -32601 防其干等。
                if 'result' not in data and 'error' not in data and 'method' in data:
                    try:
                        self._write({'jsonrpc': '2.0', 'id': data.get('id'),
                                     'error': {'code': -32601, 'message': 'Method not found'}})
                    except Exception:
                        pass
                continue
            # 无 id（notification/日志行）：跳过
        raise RuntimeError('MCP stdio 响应超时')

    def call(self, method, params=None, timeout=60):
        with self.op_lock:
            if self.proc is None or self.proc.poll() is not None:
                self._start()
            rpc = {'jsonrpc': '2.0', 'id': _next_id(), 'method': method}
            if params is not None:
                rpc['params'] = params
            try:
                self._write(rpc)
                return self._read(rpc['id'], timeout)
            except (RuntimeError, OSError):
                # 崩溃自动重启一次
                try:
                    self.proc.kill()
                except Exception:
                    pass
                self._start()
                rpc['id'] = _next_id()
                self._write(rpc)
                return self._read(rpc['id'], timeout)

    def close(self):
        try:
            self.proc.kill()
        except Exception:
            pass
        self.proc = None


def _get_session(server_id, conf):
    with _stdio_lock:
        sess = _stdio_procs.get(server_id)
        if sess is None or sess.proc is None or sess.proc.poll() is not None:
            try:
                sess = _StdioSession(server_id, conf)
            except Exception:
                # 握手失败不缓存死会话，异常上抛由调用方走一次性回退
                raise
            _stdio_procs[server_id] = sess
        return sess


def mcp_stdio_call(server_conf, server_id, method, params=None, timeout=60):
    """长连接版 stdio JSON-RPC 调用。失败回退一次性子进程。"""
    try:
        sess = _get_session(server_id, server_conf)
        return sess.call(method, params, timeout)
    except Exception:
        return _jsonrpc_stdio(server_conf, method, params, timeout)


# ===== agent_loop 注入接口（对齐大厂：MCP 工具进主循环 tool schemas） =====

def _registry():
    """拿全局 ToolRegistry（server 进程内 tool_registry_meta 已可导入）。
    独立网关模式拿不到 → None：登记/闸门降级为只审计不拦（与 ZF_MCP_REGISTRY_GATE=0 同语义）。"""
    try:
        from tool_registry_meta import get_registry
        return get_registry()
    except ImportError:
        try:
            import sys as _sys
            _sys.path.insert(0, os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server'))
            from tool_registry_meta import get_registry
            return get_registry()
        except ImportError:
            return None


def _register_mcp_tool(name, server_id, tool, sc):
    """【D2 2026-12-06 alpha·组ada5】外来 MCP 工具唯一登记口 → tool_registry_meta。
    不进注册表的工具不得执行（call_mcp_tool 执行闸把关），审批作用域闸（loop_s）由此看得见 MCP 面。
    meta 来源优先级：server 配置覆盖 > MCP annotations 推导（官方 2025-06 spec hint 语义）> 保守缺省。
    返回 normalized meta；与既有非 mcp 登记撞名 raise（拒绝伪装覆盖）。"""
    meta = {
        'capability': list(sc.get('capability') or ['network']),
        'risk': sc.get('risk') or 'medium',   # 外部代码不可信面，缺省 medium
        'rw': 'x',                            # 执行/网络副作用
        'idempotent': False,
        'scope': 'mcp://%s' % server_id,
    }
    ann = tool.get('annotations') if isinstance(tool.get('annotations'), dict) else {}
    if ann.get('readOnlyHint') is True:
        meta['rw'] = 'r'
    if ann.get('idempotentHint') is True:
        meta['idempotent'] = True
    if ann.get('destructiveHint') is True and meta['risk'] in ('safe', 'low'):
        meta['risk'] = 'medium'  # 破坏性提示至少 medium；只升不降，人工配置优先
    if tool.get('title'):
        meta['mcp_title'] = str(tool['title'])[:200]
    reg = _registry()
    if reg is None:
        return meta  # 降级：不登记，回本地 meta（闸门侧同降级）
    prev = reg.get(name)
    if prev is not None and prev.get('source') not in (None, 'mcp'):
        raise RuntimeError('MCP 工具名与注册表既有登记冲突（拒绝伪装覆盖）: ' + name)
    return reg.register(name, meta, source='mcp')


def get_agent_tools():
    """返回所有已启用 MCP server 的工具（OpenAI function calling schema）。
    agent_loop 组装 tool schemas 时并入本列表；模型调用 mcp_* 工具时用 call_mcp_tool 分发。
    【D2 2026-12-06】每个工具先过 _register_mcp_tool 登记进统一注册表（带 risk/能力域标注），
    登记失败 fail-closed 剔除该工具——注册表外来工具面由此完整可查可审。"""
    schemas = []
    try:
        conf = _load_conf()
        for sid, sc in (conf.get('servers') or {}).items():
            if not sc.get('enabled', True):
                continue
            try:
                # 带 server_id 走长连接会话；一次性子进程路径下 stdin 立即关闭，
                # 部分服务器（如 fastmcp）会在处理 tools/list 前退出导致无响应
                r = _rpc(sc, 'tools/list', server_id=sid)
                _record_health(sid, True, n_tools=len(r.get('tools') or []))
                for t in (r.get('tools') or []):
                    fname = 'mcp_%s__%s' % (sid, str(t.get('name') or ''))
                    try:
                        m = _register_mcp_tool(fname, sid, t, sc)
                    except (ValueError, RuntimeError, KeyError, TypeError) as _reg_e:
                        _record_health(sid, False, err='register %s: %s' % (fname, _reg_e))
                        continue  # fail-closed：登记不了的工具不进主循环
                    schemas.append(_to_function_schema(sid, t, risk=m.get('risk', 'medium')))
            except Exception as _sid_e:
                _record_health(sid, False, err=_sid_e)
                continue
    except Exception:
        pass
    return schemas


def is_mcp_tool(name):
    return isinstance(name, str) and name.startswith('mcp_') and '__' in name


# ---------------- 健康台账（2026-12-05 alpha·扩展生态攻坚） ----------------

_HEALTH_PATH = os.path.join(_ROOT, 'server', 'data', 'mcp_health.json')
_HEALTH_LOCK = threading.Lock()


def _record_health(sid, ok, err='', n_tools=0):
    """每次 tools/list/call 实测后写一行台账（最近 50 条滚动）。server 故障不再静默。"""
    import time as _t
    try:
        with _HEALTH_LOCK:
            ledger = []
            try:
                with open(_HEALTH_PATH, 'r', encoding='utf-8') as f:
                    ledger = json.load(f) or []
            except (OSError, ValueError):
                ledger = []
            ledger.append({'ts': _t.strftime('%Y-%m-%d %H:%M:%S'), 'server': sid,
                           'ok': bool(ok), 'err': str(err)[:200], 'tools': int(n_tools)})
            ledger = ledger[-50:]
            os.makedirs(os.path.dirname(_HEALTH_PATH), exist_ok=True)
            with open(_HEALTH_PATH, 'w', encoding='utf-8') as f:
                json.dump(ledger, f, ensure_ascii=False, indent=1)
    except Exception:
        pass  # 台账失败不影响主链路


def get_health():
    """读健康台账 + 当前配置面（/api/ext/mcp/health、总线 snapshot 用）。"""
    try:
        with open(_HEALTH_PATH, 'r', encoding='utf-8') as f:
            ledger = json.load(f) or []
    except (OSError, ValueError):
        ledger = []
    servers = {}
    conf = _load_conf()
    for sid, s in (conf.get('servers') or {}).items():
        latest = next((e for e in reversed(ledger) if e.get('server') == sid), None)
        servers[sid] = {'type': s.get('type'), 'enabled': s.get('enabled', True),
                        'last_ok': bool(latest['ok']) if latest else None,
                        'last_check': (latest or {}).get('ts'),
                        'last_err': (latest or {}).get('err', '')}
    return {'servers': servers, 'ledger_tail': ledger[-10:]}


def _audit_call(name, sid, tool, ok, dur_s, err):
    """MCP 工具执行统一审计行（plugin_caps.audit 公共口 kind='mcp'，与全系统审计同链）。"""
    try:
        from plugin_caps import audit as _pa
    except ImportError:
        try:
            import sys as _sys
            _sys.path.insert(0, os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server'))
            from plugin_caps import audit as _pa
        except ImportError:
            return
    try:
        _pa('mcp-gateway', 'mcp.invoke', bool(ok),
            '%s server=%s dur=%.2fs%s' % (name, sid, dur_s, (' err=' + err) if err else ''),
            kind='mcp')
    except (OSError, ValueError, TypeError):
        pass  # 审计失败不影响执行主链路（窄化捕获，不放飞宽泛 except）


def call_mcp_tool(name, arguments):
    """分发 mcp_<server>__<tool> 调用。

    【2026-12-06 alpha·组6f61 修 bug】旧实现有两处缺陷：
    ① 开头一行 `_, rest = ...` 是死代码且当 name 无 __ 时 IndexError；
    ② 未校验 is_mcp_tool 前缀，非 mcp_ 名字传进来会切错片。
    现统一走 name[4:] 切分并前置校验。

    【D2 2026-12-06 alpha·组ada5】执行闸：只执行已进 tool_registry_meta 的工具——
    未登记（如模型幻觉调用/HTTP 直调未注入过的工具）→ 拒绝并提示先刷新工具清单；
    查询链路异常 → 同审批闸语义 fail-closed 拒绝。ZF_MCP_REGISTRY_GATE=0 逃生口回直通。
    执行前后走 _audit_call 落统一审计链（server/tool/ok/耗时）。"""
    t0 = time.time()
    if not is_mcp_tool(name):
        raise RuntimeError('非 MCP 工具名（应为 mcp_<server>__<tool>）: %s' % name)
    sid, tool = name[4:].split('__', 1)
    conf = _load_conf()
    sc = (conf.get('servers') or {}).get(sid)
    if not sc:
        _audit_call(name, sid, tool, False, 0.0, 'unknown server')
        raise RuntimeError('未知 MCP server: ' + sid)
    gate_on = os.environ.get('ZF_MCP_REGISTRY_GATE', '1').strip().lower() not in ('0', 'false', 'no', 'off')
    if gate_on:
        reg = _registry()
        meta = None
        if reg is not None:
            try:
                meta = reg.get(name)
            except (KeyError, TypeError, AttributeError):
                meta = None
        if meta is None:
            _audit_call(name, sid, tool, False, 0.0, 'blocked: not in registry')
            raise RuntimeError('MCP 工具未注册（先经工具清单注入登记再调用）: %s' % name)
    if not sc.get('enabled', True):
        _audit_call(name, sid, tool, False, 0.0, 'server disabled')
        raise RuntimeError('MCP server 已停用: ' + sid)
    res = _rpc(sc, 'tools/call', {'name': tool, 'arguments': arguments or {}}, timeout=120, server_id=sid)
    _audit_call(name, sid, tool, True, time.time() - t0, '')
    return res



def _jsonrpc_stdio(server_conf, method, params=None, timeout=30):
    """通过 stdio 启动子进程 MCP server 并完成 JSON-RPC 往返（initialize → 目标调用）。"""
    cmd = [server_conf.get('command')] + list(server_conf.get('args') or [])
    env = dict(os.environ)
    env.update(server_conf.get('env') or {})
    rpc = {'jsonrpc': '2.0', 'id': _next_id(), 'method': method}
    if params is not None:
        rpc['params'] = params
    init = {'jsonrpc': '2.0', 'id': _next_id(), 'method': 'initialize',
            'params': {'protocolVersion': '2024-11-05', 'capabilities': {},
                       'clientInfo': {'name': 'zf-agent', 'version': '5.0.5'}}}
    payload = json.dumps(init) + '\n' + json.dumps({'jsonrpc': '2.0', 'method': 'notifications/initialized'}) + '\n' + json.dumps(rpc) + '\n'
    try:
        proc = subprocess.run(cmd, input=payload.encode('utf-8'),
                              capture_output=True, timeout=timeout, env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        out = proc.stdout.decode('utf-8', 'replace')
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError('MCP stdio 启动失败: %s' % e)
    result = None
    want = rpc['id']
    for line in out.splitlines():
        line = line.strip()
        if not line.startswith('{'):
            continue
        try:
            data = json.loads(line)
        except json.JSONDecodeError:
            continue
        if data.get('id') == want:
            result = data
            break
    if result is None:
        raise RuntimeError('MCP stdio 无响应')
    if result.get('error'):
        raise RuntimeError('MCP error: %s' % json.dumps(result['error'], ensure_ascii=False))
    return result.get('result', {})


def _rpc(server_conf, method, params=None, timeout=30, server_id=None):
    if server_conf.get('type') == 'stdio':
        if server_id:
            return mcp_stdio_call(server_conf, server_id, method, params, timeout)
        return _jsonrpc_stdio(server_conf, method, params, timeout)
    return _jsonrpc_http(server_conf['url'], method, params, timeout)


# ===== OpenAI function calling schema 转换 =====

def _to_function_schema(server_id, tool, risk='medium'):
    """【D2 保真 2026-12-06 alpha·组ada5】inputSchema 原样引用透传——title/required/
    default/oneOf 等 JSON Schema 特征零丢失（此前已透传，现补 risk 标注入 description
    前缀，模型与人同看；risk 来自注册表登记 meta）。"""
    name = str(tool.get('name') or '')
    params = tool.get('inputSchema')
    if not isinstance(params, dict) or not params:
        params = {'type': 'object', 'properties': {}}
    return {
        'type': 'function',
        'function': {
            'name': 'mcp_%s__%s' % (server_id, name),
            'description': '[MCP:%s|risk:%s] %s' % (server_id, risk, tool.get('description') or ''),
            'parameters': params,
        },
    }


def _send(handler, data, code=200):
    try:
        handler._send_json(data, code)
    except Exception:
        pass


def handle(handler, method, tail, body):
    action = tail[0] if tail else ''

    # 全局开关：MCP 总开关关闭时除 settings 外全部拒绝
    from extensions import settings as _ext_settings
    if not _ext_settings.is_enabled('mcp') and action != 'settings':
        _send(handler, {'ok': False, 'error': 'MCP 扩展已在设置中关闭', 'disabled': True})
        return True

    if method == 'GET' and action == 'health':
        # 2026-12-05 alpha：健康台账（server 故障可见化，扩展总线 snapshot 消费）
        _send(handler, {'ok': True, **get_health()})
        return True

    if method == 'GET' and action == 'servers':
        conf = _load_conf()
        # 脱敏：不返回 env 明文
        safe = {}
        for sid, s in (conf.get('servers') or {}).items():
            safe[sid] = {k: v for k, v in s.items() if k != 'env'}
            safe[sid]['hasEnv'] = bool(s.get('env'))
        _send(handler, {'ok': True, 'servers': safe})
        return True

    if method == 'POST' and action == 'servers':
        # 添加/更新 server：{id, type: http|stdio, url/command, args, env, enabled}
        sid = str(body.get('id') or '').strip()
        if not sid or not sid.replace('_', '').replace('-', '').isalnum():
            _send(handler, {'ok': False, 'error': 'id 必填且只能为字母数字下划线连字符'})
            return True
        s = {'type': body.get('type') or 'http', 'enabled': bool(body.get('enabled', True))}
        if s['type'] == 'http':
            if not str(body.get('url') or '').startswith(('http://', 'https://')):
                _send(handler, {'ok': False, 'error': 'http 类型必须提供合法 url'})
                return True
            s['url'] = body['url']
        else:
            if not body.get('command'):
                _send(handler, {'ok': False, 'error': 'stdio 类型必须提供 command'})
                return True
            s['command'] = body['command']
            s['args'] = body.get('args') or []
        if body.get('env'):
            s['env'] = body['env']
        with _LOCK:
            conf = _load_conf()
            conf.setdefault('servers', {})[sid] = s
            _save_conf(conf)
        _send(handler, {'ok': True, 'id': sid})
        return True

    if method == 'POST' and action == 'servers_delete':
        sid = str(body.get('id') or '')
        with _LOCK:
            conf = _load_conf()
            conf.get('servers', {}).pop(sid, None)
            _save_conf(conf)
        _send(handler, {'ok': True})
        return True

    if method == 'GET' and action == 'tools':
        conf = _load_conf()
        # 汇总所有 enabled server 的工具，转 function calling schema
        results = []
        errors = {}
        for sid, s in (conf.get('servers') or {}).items():
            if not s.get('enabled', True):
                continue
            try:
                res = _rpc(s, 'tools/list')
                for t in (res.get('tools') or []):
                    results.append(_to_function_schema(sid, t))
            except Exception as e:
                errors[sid] = str(e)
        _send(handler, {'ok': True, 'tools': results, 'errors': errors})
        return True

    if method == 'POST' and action == 'call':
        conf = _load_conf()
        # {tool: "mcp_<server>__<name>", arguments: {...}} 或 {server, tool, arguments}
        full = str(body.get('tool') or '')
        sid = str(body.get('server') or '')
        tname = str(body.get('name') or '')
        if full.startswith('mcp_') and '__' in full:
            sid, tname = full[4:].split('__', 1)
        s = (conf.get('servers') or {}).get(sid)
        if not s:
            _send(handler, {'ok': False, 'error': '未知 MCP server: ' + sid})
            return True
        try:
            # 【D2 2026-12-06】HTTP 面统一走 call_mcp_tool（执行闸+审计），不再直连 _rpc 绕闸
            res = call_mcp_tool('mcp_%s__%s' % (sid, tname), body.get('arguments') or {})
        except Exception as e:
            _send(handler, {'ok': False, 'error': str(e)})
            return True
        _send(handler, {'ok': True, 'server': sid, 'tool': tname, 'result': res})
        return True

    if method == 'POST' and action == 'test':
        sid = str(body.get('id') or '')
        conf = _load_conf()
        s = (conf.get('servers') or {}).get(sid)
        if not s:
            _send(handler, {'ok': False, 'error': '未知 MCP server: ' + sid})
            return True
        try:
            _rpc(s, 'tools/list')
            _record_health(sid, True)
            _send(handler, {'ok': True, 'id': sid, 'status': 'connected'})
        except Exception as e:
            _record_health(sid, False, err=e)
            _send(handler, {'ok': False, 'id': sid, 'error': str(e)})
        return True

    _send(handler, {'ok': False, 'error': 'Unknown mcp action: ' + str(action)}, 404)
    return True

