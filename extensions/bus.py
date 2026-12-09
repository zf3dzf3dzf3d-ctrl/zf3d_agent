#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extensions/bus.py - 统一扩展总线（2026-12-05 扩展生态攻坚·alpha 主做）

定位（独树一帜点）：
  本系统扩展有三形态——①内核插件（server/kernel_mgr.py，ctx.tool.register）
  ②MCP 外部工具（extensions/mcp.py 出向网关） ③技能包（extensions/skills.py SKILL.md）。
  三形态此前各自为政：插件工具注册后引擎从未消费（T3 桥 list_tools 有定义面无调用方），
  MCP 无健康台账（server 故障静默吞掉），技能无工具面视图。

  本总线做三件事：
  1. snapshot/overview：三形态全量工具面一份清单看清（给面板/外部 MCP 客户端/调试）。
  2. agent_tool_schemas：把「内核插件工具 + 动态注册工具」转成 OpenAI function calling
     schema 供引擎注入对话（engine 侧 agent_loop 已接线）——打通 T3 桥最后一公里。
  3. health：三形态健康度（插件 enabled/error、MCP server 连通台账、技能合法性）。

边界（对齐 extensions 包纪律）：
  - 本文件是桥接层，只读内核注册表与 MCP 健康台账，不写不改；
  - 内核 import 失败（如独立部署）自动降级为空视图，不炸；
  - 不修改主工具注册表，主工具零污染。
"""

import os
import json
import threading
import inspect

_DIR = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.Lock()

# 动态注册表（in-process，进程级临时工具：供插件/脚本/测试不经内核 manifest 直接挂工具）
_dynamic = {}   # name -> {'schema': {...}, 'exec': fn}


def register_tool(name, description='', parameters=None, exec_fn=None):
    """进程级动态注册一个工具（OpenAI function calling schema）。重启即失效（设计如此：临时实验工具不落盘）。
    命名建议 bus_<语义名>，与插件工具/MCP 工具冲突时注册失败返回 False。"""
    name = str(name or '').strip()
    if not name or ' ' in name:
        return False, 'name 必填且不含空格'
    with _LOCK:
        if name in _dynamic:
            return False, '工具已存在: ' + name
        _dynamic[name] = {
            'schema': {
                'type': 'function',
                'function': {
                    'name': name,
                    'description': str(description or ''),
                    'parameters': parameters if isinstance(parameters, dict) else
                    {'type': 'object', 'properties': {}},
                },
            },
            'exec': exec_fn,
        }
    return True, 'registered'


def unregister_tool(name):
    with _LOCK:
        return _dynamic.pop(str(name or ''), None) is not None


def list_dynamic():
    with _LOCK:
        return [n for n in sorted(_dynamic)]


def _kernel_tools():
    """读内核插件工具注册表定义面（T3 桥，剔 exec）。内核不可用时返回空。"""
    try:
        from kernel import get_kernel  # 桥接层本职：消费内核 T3 桥
        k = get_kernel()
        return k.list_tools() or {}
    except Exception:
        return {}


def _kernel_tools_raw():
    """读内核原始 tools 表（含 exec 执行体 + parameters schema）。
    仅只读引用；读 dict 本身 GIL 安全，exec 调用不持内核锁。list_tools 定义面无 exec，
    总线 schema 注入与执行必须走本入口（2026-12-05 E2E 实测 count=0 根因修正）。"""
    try:
        from kernel import get_kernel
        return get_kernel().tools or {}
    except Exception:
        return {}


def _to_schema(name, d, source):
    """内核 tool_def / 动态工具 → OpenAI function calling schema。防御式提取。"""
    params = d.get('parameters') or d.get('inputSchema')
    if not isinstance(params, dict):
        params = {'type': 'object', 'properties': {}}
    desc = d.get('description') or (d.get('exec').__doc__ if callable(d.get('exec')) else '') or ''
    return {
        'type': 'function',
        'function': {
            'name': name,
            'description': '[%s] %s' % (source, str(desc)[:300]),
            'parameters': params,
        },
    }


def agent_tool_schemas(exclude=None):
    """引擎注入用：返回 (schemas, exec_map)。
    来源 = 内核插件工具（带 _plugin 归属）+ 总线动态注册工具；exclude 里的名字跳过（防覆盖核心工具）。
    exec 签名适配：1 参 fn(args)；2 参 fn(args, ctx)；执行侧 bus.call_tool 统一入口。"""
    exclude = set(exclude or [])
    schemas, exec_map = [], {}
    # ① 内核插件工具（原始表：含 exec 与 parameters）；exec 经 _gated_exec 包装过权限闸门
    #   （防绕过：agent_loop 引擎执行段 L1039 直调 exec_map 里的 fn，不经过 call_tool）
    for name, d in _kernel_tools_raw().items():
        if name in exclude or not callable(d.get('exec')):
            continue
        try:
            schemas.append(_to_schema(name, d, 'plugin:' + str(d.get('_plugin', '?'))))
            exec_map[name] = _gated_exec(name, d['exec'])
        except Exception:
            continue
    # ② 总线动态工具
    with _LOCK:
        dyn = {n: dict(v) for n, v in _dynamic.items()}
    for name, v in dyn.items():
        if name in exclude or name in exec_map:
            continue
        schemas.append(v['schema'])
        if callable(v.get('exec')):
            exec_map[name] = v['exec']
    return schemas, exec_map


# ===== 权限闸门（2026-12-05 插件生态超级进化·alpha；契约适配 bravo plugin_caps 实际接口）=====
# bravo 侧强制点在【注册面】（ctx.tool.register 需 cap_check(tool.register)）；本文件是【调用面】双保险：
#   ① plugin_caps（server/ 顶层）可部署时：插件非 enabled 状态 → fail-closed 拒绝（禁用即断调）；
#     cap_check 异常/拒绝语义兼容（抛异常=拒绝，与本闸门一致）。
#   ② plugin_caps / kernel 未部署（ImportError）→ 降级 legacy 放行（存量 50+ 插件零权限字段，
#     MV3 式迁移收敛点②：两版本过渡期）。
# 覆盖两条执行路径：①引擎注入 exec_map（agent_loop L1039 直调 exec，曾绕过 call_tool）
#   经 _gated_exec 包装全部过闸；②HTTP 面板/调试 bus.call 走 call_tool 过闸。
# 动态注册工具（bus.register_tool，进程内可信代码）不过闸（注册面闸门归 plugin_caps.tool.register）。


def _plugin_of(name):
    """工具归属插件 id；动态工具/未知返回 None。"""
    d = _kernel_tools_raw().get(name)
    return (d or {}).get('_plugin')


def _gate(name):
    """调用面闸门：插件工具执行前校验内核状态（fail-closed）。

    - 插件在 kernel 中状态非 enabled（disabled/error/incompatible/missing-dep/不存在）
      → PermissionError 拒绝（禁用即断调，双保险面）；
    - kernel / plugin_caps 均不可用（ImportError，独立进程单测场景）→ legacy 放行；
    - 注册面能力校验（cap_check/tool.register）归 bravo 的 plugin_caps+kernel_ctx，
      本闸门不重复其职责（'tool.call' 不在其 KNOWN_CAPS 分类学，勿误调）。"""
    pid = _plugin_of(name)
    if not pid:
        return
    try:
        import plugin_caps  # noqa: F401  server/ 顶层，导入成功即视为权限体系已部署
    except ImportError:
        return  # 权限体系未部署：legacy 放行（迁移期语义，收敛点②）
    try:
        from kernel import get_kernel
        plugins = {p.get('id'): p for p in (get_kernel().list_plugins() or [])}
    except Exception as e:
        # kernel 都不可用却要求权限校验 → 无法证明插件已启用 → fail-closed
        raise PermissionError('权限闸门无法读取内核状态，fail-closed 拒绝: %s（%s: %s）'
                              % (pid, type(e).__name__, e))
    info = plugins.get(pid)
    status = (info or {}).get('status')
    if status != 'enabled':
        raise PermissionError(
            '权限闸门拒绝: 插件 %s 状态为 %s（工具 %s）。'
            ' remedy: 在插件面板启用该插件后重试。' % (pid, status or 'not-found', name))


def _gated_exec(name, fn):
    """包装 exec：先过闸再按 1/2 参签名自适应调用（引擎直调路径的闸门载体）。"""
    def _wrapped(args, ctx=None):
        _gate(name)
        try:
            n_params = len(inspect.signature(fn).parameters)
        except (TypeError, ValueError):
            n_params = 1
        return fn(args, ctx) if n_params >= 2 else fn(args)
    return _wrapped


def call_tool(name, arguments):
    """总线统一执行入口：签名自适应（1 参 fn(args) / 2 参 fn(args, ctx=None)）。过权限闸门。

    【2026-12-06 alpha·组6f61】补 mcp_* 名字空间分发：此前只查动态注册与内核工具，
    MCP 外部工具走不到统一总线闸门（外部 MCP 客户端经 snapshot 看到却调不动）。
    现按名字空间就近分发：mcp_<server>__<tool> → extensions/mcp.call_mcp_tool。"""
    # ① MCP 名字空间（mcp_<server>__<tool>）→ MCP 网关
    try:
        from extensions.mcp import is_mcp_tool, call_mcp_tool
        if is_mcp_tool(name):
            _gate(name)  # 过总线权限闸门再外呼
            return call_mcp_tool(name, arguments if isinstance(arguments, dict) else {})
    except ImportError:
        pass  # 独立部署无 mcp 子模块，降级继续
    # ② 动态注册
    fn = None
    with _LOCK:
        v = _dynamic.get(name)
        if v and callable(v.get('exec')):
            fn = v['exec']
    # ③ 内核插件工具
    if fn is None:
        d = _kernel_tools_raw().get(name)
        if d and callable(d.get('exec')):
            fn = d['exec']
    if fn is None:
        raise RuntimeError('总线无此工具: ' + name)
    _gate(name)
    args = arguments if isinstance(arguments, dict) else {}
    try:
        n_params = len(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        n_params = 1
    if n_params >= 2:
        return fn(args, None)
    return fn(args)


def _skills_view():
    """技能包视图（只读 _scan 结果，不触发 prompt 注入）。"""
    try:
        from extensions import skills as _skills
        data = _skills._scan() or {}
        out = []
        for sid, s in data.items():
            out.append({'id': sid, 'name': s.get('name', sid),
                        'description': (s.get('description') or '')[:160],
                        'enabled': bool(s.get('enabled', True)),
                        'source': s.get('source', ''), 'tools': s.get('tools') or []})
        return out
    except Exception:
        return []


def _mcp_view():
    try:
        from extensions import mcp as _mcp
        tools = []
        for s in _mcp.get_agent_tools():
            f = s.get('function', {})
            tools.append({'name': f.get('name', ''), 'description': (f.get('description') or '')[:160]})
        return {'tools': tools, 'health': _mcp.get_health()}
    except Exception as _e:
        return {'tools': [], 'health': {}, 'err': str(_e)[:200]}


def snapshot():
    """三形态全景（面板/外部 MCP 客户端/调试用）。"""
    kt = _kernel_tools()
    plugins = {}
    for name, d in kt.items():
        pid = str(d.get('_plugin', '?'))
        plugins.setdefault(pid, []).append(name)
    dyn = list_dynamic()
    mcpv = _mcp_view()
    skv = _skills_view()
    return {
        'ok': True,
        'plugins': {'count': len(plugins), 'tools_by_plugin': plugins,
                    'tool_total': sum(len(v) for v in plugins.values())},
        'mcp': {'tool_total': len(mcpv.get('tools', [])), 'tools': mcpv.get('tools', []),
                'health': mcpv.get('health', {})},
        'skills': {'count': len(skv), 'list': skv},
        'dynamic': {'count': len(dyn), 'tools': dyn},
        'total_tools': sum(len(v) for v in plugins.values()) + len(mcpv.get('tools', [])) + len(dyn),
    }


def health():
    """三形态健康度：插件 error 数 / MCP server 连通 / 技能禁用数。"""
    snap = snapshot()
    bad_plugins = []
    try:
        from kernel import get_kernel
        for p in (get_kernel().list_plugins() or []):
            if p.get('status') == 'error':
                bad_plugins.append({'id': p.get('id'), 'error': (p.get('error') or '')[:160]})
    except Exception:
        pass
    mcp_h = snap.get('mcp', {}).get('health', {})
    # get_health() 返回 {servers:{...}, ledger_tail:[...]}：servers 才是 per-server 字典
    servers_map = mcp_h.get('servers') if isinstance(mcp_h, dict) else None
    servers_map = servers_map if isinstance(servers_map, dict) else {}
    mcp_bad = [{'server': k, 'err': v.get('last_err', '')}
               for k, v in servers_map.items() if v.get('last_ok') is False]
    mcp_servers_n = len(servers_map)
    return {
        'ok': True,
        'plugins': {'bad': bad_plugins, 'bad_count': len(bad_plugins)},
        'mcp': {'bad': mcp_bad, 'bad_count': len(mcp_bad), 'servers': mcp_servers_n},
        'skills': {'disabled': sum(1 for s in snap.get('skills', {}).get('list', []) if not s.get('enabled'))},
        'total_tools': snap.get('total_tools', 0),
    }


# ---------------- HTTP 面（/api/ext/bus/*，由 extensions/__init__.py dispatch 进来） ----------------

def _send(handler, data, code=200):
    try:
        handler._send_json(data, code)
    except Exception:
        pass


def handle(handler, method, tail, body):
    action = tail[0] if tail else ''
    if method == 'GET' and action == 'overview':
        _send(handler, snapshot())
        return True
    if method == 'GET' and action == 'plugins':
        # 插件清单（id/状态/版本/error）——走进程内内核，不经 plugin-manager 的 token 闸门
        try:
            from kernel import get_kernel
            _send(handler, {'ok': True, 'plugins': get_kernel().list_plugins()})
        except Exception as e:
            _send(handler, {'ok': False, 'error': str(e)[:200]})
        return True
    if method == 'GET' and action == 'health':
        _send(handler, health())
        return True
    if method == 'GET' and action == 'tools':
        # 引擎视角全量 schema 平铺（含 MCP），调试/面板用
        try:
            from extensions import mcp as _mcp
            mcp_schemas = _mcp.get_agent_tools()
        except Exception:
            mcp_schemas = []
        schemas, _ = agent_tool_schemas()
        _send(handler, {'ok': True, 'count': len(schemas) + len(mcp_schemas),
                        'schemas': schemas + mcp_schemas})
        return True
    if method == 'POST' and action == 'call':
        # 总线统一执行入口（前端面板/调试用；引擎走进程内 call_tool，不走 HTTP）
        name = str(body.get('name') or '')
        try:
            r = call_tool(name, body.get('arguments') or {})
            _send(handler, {'ok': True, 'name': name, 'result': r})
        except Exception as e:
            _send(handler, {'ok': False, 'name': name, 'error': str(e)[:300]})
        return True
    _send(handler, {'ok': False, 'error': 'Unknown bus action: ' + str(action)}, 404)
    return True
