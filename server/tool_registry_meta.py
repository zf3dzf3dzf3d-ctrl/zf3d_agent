#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tool_registry_meta.py — 统一工具元数据注册表（alpha 车道）

设计目标（任务：工具生态广度保留+去重+每工具声明能力/风险/读写范围/幂等性+统一 registry）：

1. 单一真源：后端 handler 模块用 TOOL_META 声明元数据；前端 defs 用 TOOLS_META 声明。
   本模块提供两侧共用的 schema、校验、聚合 API。
2. 世界顶级范式对标：
   - MCP (Model Context Protocol)  : annotations.readonlyHint / destructiveHint / idempotentHint / openWorldHint
   - OpenAI function calling       : strict schema / parameters JSON Schema
   - Anthropic tool use            : input_schema / cache_control
   - Claude Code / LangChain Tools : @tool 装饰器 + StructuredTool 元数据类属性
   本项目元数据模型取各家交集并本地化：capability / risk / rw / idempotent / cost / scope。
3. 设计原则：
   - 兼容渐进：TOOL_META 缺失时按 SAFE_DEFAULTS 推导（保守缺省=低风险假设不成立时宁可拦），
     不强迫 181 个 handler 一次性补齐。
   - fail-loud 校验：声明了就校验，字段值非法直接 raise，不让烂元数据静默进生产。
   - 与既有 tools/__init__.py get_handler 分发器协作而非替代（它管装载，本模块管元数据+导出）。
"""
import os
import re
import threading

# ---------------------------------------------------------------- 元数据 schema

RISK_LEVELS = ('safe', 'low', 'medium', 'high', 'critical')
READ_MODES = ('r', 'w', 'rw', 'x')  # x = 执行/网络副作用，落不了 rw 框架的
# 能力域（capability）：工具触达的资源面。取 MCP servers 分类 + 本项目实际面。
CAPABILITIES = (
    'fs',        # 文件系统
    'shell',     # 命令执行
    'network',   # 网络出访
    'db',        # 数据库
    'browser',   # 浏览器自动化
    'ai',        # AI 生成（图/文/视频）
    'ui',        # 前端/UI/画布
    'process',   # 进程/会话管理
    'collab',    # 协作/消息
    'meta',      # 工具系统自身（registry/task_list 等）
)

# 风险等级语义（对齐工具调用规则「谨慎/禁止」分级）：
#   safe    = 纯读项目内/纯计算，无副作用
#   low     = 写项目内可回滚（自动 .bak/自动快照兜底）
#   medium  = 写 private/public 大范围、发通知、进程管理
#   high    = 联网发送/定时任务/浏览器发帖等外副作用
#   critical= 删除/系统配置/需用户二次确认的不可逆操作
RISK_SEMANTICS = {
    'safe': '纯读/纯计算，零副作用',
    'low': '项目内写，自动备份可回滚',
    'medium': '大范围写/通知/进程操作',
    'high': '联网发送/定时/浏览器外副作用',
    'critical': '不可逆删除/系统配置，需用户二次确认',
}


class MetaError(ValueError):
    """工具元数据非法（fail-loud，禁止静默降级）。"""


_REQUIRED = ('capability', 'risk', 'rw', 'idempotent')
_VALID_RW = ('r', 'w', 'rw', 'x')


def validate_meta(name, meta):
    """校验单个工具元数据，非法 raise MetaError。"""
    if not isinstance(meta, dict):
        raise MetaError(f'{name}: TOOL_META 必须是 dict，实得 {type(meta).__name__}')
    for k in _REQUIRED:
        if k not in meta:
            raise MetaError(f'{name}: TOOL_META 缺必填字段 {k!r}（必填: {_REQUIRED}）')
    caps = meta['capability']
    if isinstance(caps, str):
        caps = [caps]
    if not caps or not isinstance(caps, (list, tuple)):
        raise MetaError(f'{name}: capability 必须为非空 str 或 list')
    for c in caps:
        if c not in CAPABILITIES:
            raise MetaError(f'{name}: capability {c!r} 不在能力域表 {CAPABILITIES}')
    if meta['risk'] not in RISK_LEVELS:
        raise MetaError(f'{name}: risk {meta["risk"]!r} 不在 {RISK_LEVELS}')
    if meta['rw'] not in _VALID_RW:
        raise MetaError(f'{name}: rw {meta["rw"]!r} 不在 {_VALID_RW}')
    if not isinstance(meta['idempotent'], bool):
        raise MetaError(f'{name}: idempotent 必须为 bool')
    sc = meta.get('scope')
    if sc is not None and not isinstance(sc, str):
        raise MetaError(f'{name}: scope 必须为 str（读写范围说明，如 "project://"）')
    # D7（bravo 2026-12-06）：可选 params 字段——参数 schema 单源声明（JSON Schema 形态，
    # 建议含 properties/required；前端镜像随 gen_tools_meta_mirror.py 自动下发，勿在前端手写）。
    pm = meta.get('params')
    if pm is not None and not isinstance(pm, dict):
        raise MetaError(f'{name}: params 必须为 dict（JSON Schema 形态：含 properties/required 的参数描述）')
    return True


# 缺省推导：声明缺失时给保守缺省并标 derived=True（渐进兼容，不强迫一次补齐 181 个）
SAFE_DEFAULTS = {'capability': ['meta'], 'risk': 'medium', 'rw': 'rw', 'idempotent': False}

# 【D1 声明率硬骨头 bravo 2026-12-06（第1组任务令）】内联工具声明表：
# read_file/write_file/run_code 三大核心工具的 handler 活在 server 内联
# （main_brain.py / dispatch_swarm.py 分支派发），AST 扫 tools/*/backend/*.py
# 找不到它们 → 永远 derived=True，声明率被这仨死压在 46.5%。
# 在此声明真实元数据（bootstrap 时注册进 registry，derived=False，与 RISK_SEMANTICS 对齐）。
BUILTIN_META = {
    'read_file': {'capability': ['fs'], 'risk': 'safe', 'rw': 'r',
                  'idempotent': True, 'scope': '项目内只读，8000字符截断'},
    'write_file': {'capability': ['fs'], 'risk': 'medium', 'rw': 'rw',
                   'idempotent': False, 'scope': '项目内写，自动 .bak 可回滚'},
    'run_code': {'capability': ['shell'], 'risk': 'high', 'rw': 'x',
                 'idempotent': False, 'scope': '任意 shell，可出网/改环境'},
}

# unannotated 直通审计计数（白名单分支消费）：查无声明但放行时计数，超阈值由调用方告警。
# 只审计不拦截——避免把高频只读工具误弹进审批队列（2026-12-06 与 alpha 定稿共识）。
_UNANNOTATED_WARN = {}
_UNANNOTATED_WARN_LOCK = threading.Lock()
_UNANNOTATED_WARN_LIMIT = max(
    5, int(os.environ.get('ZF_UNANNOTATED_WARN_LIMIT', '20')))


def note_unannotated_use(name):
    """未声明（derived）工具放行一次就计一笔。返回 (累计次数, 是否恰达告警阈值)。"""
    with _UNANNOTATED_WARN_LOCK:
        _UNANNOTATED_WARN[name] = _UNANNOTATED_WARN.get(name, 0) + 1
        return _UNANNOTATED_WARN[name], _UNANNOTATED_WARN[name] == _UNANNOTATED_WARN_LIMIT


def unannotated_warn_state():
    """审计只读视图（单测/audit 用）。"""
    with _UNANNOTATED_WARN_LOCK:
        return {'counts': dict(_UNANNOTATED_WARN), 'limit': _UNANNOTATED_WARN_LIMIT}


def normalize_meta(name, meta=None):
    """返回标准化元数据 dict；meta 为 None 时用保守缺省（derived）。"""
    if meta is None:
        m = dict(SAFE_DEFAULTS)
        m['derived'] = True
        return m
    validate_meta(name, meta)
    m = dict(meta)
    if isinstance(m.get('capability'), str):
        m['capability'] = [m['capability']]
    m['derived'] = False
    return m


# ---------------------------------------------------------------- 注册表

class ToolRegistry:
    """进程级统一工具注册表：元数据 + handler 装载协作 + schema 导出。

    与 tools/__init__.py 的分工：那边管「按目录扫描 import handler 模块」
    （含热同步 mtime 检测），本类管「元数据登记/校验/查询/导出」。
    registry 通过 set_loader 注入 loader 闭包，解耦不倒挂。
    """

    def __init__(self):
        self._meta = {}          # tool_name -> normalized meta dict
        self._loader = None      # callable(tool_name) -> handler module or None
        self._lock = threading.Lock()

    def set_loader(self, fn):
        """注入 handler 装载器（通常为 tools.get_handler），解耦目录扫描细节。"""
        self._loader = fn

    def register(self, name, meta=None, source='backend'):
        """登记工具元数据。source: backend=后端模块声明 / frontend=前端 defs 声明。"""
        m = normalize_meta(name, meta)
        m['source'] = source
        with self._lock:
            prev = self._meta.get(name)
            if prev is not None and prev.get('source') == 'backend' and source == 'frontend':
                # 后端声明优先：前端重复声明只补 frontend_seen 标记，不覆盖后端真源
                prev['frontend_seen'] = True
                return prev
            self._meta[name] = m
        return m

    def register_many(self, items, source='backend'):
        """批量登记：items = [(name, meta|None), ...]"""
        out = []
        for name, meta in items:
            out.append(self.register(name, meta, source=source))
        return out

    def get(self, name):
        with self._lock:
            return self._meta.get(name)

    def names(self):
        with self._lock:
            return sorted(self._meta.keys())

    def all(self):
        with self._lock:
            return dict(self._meta)

    def query(self, capability=None, risk=None, rw=None, idempotent=None):
        """按元数据维度筛工具（供门禁/审计/前端面板用）。"""
        with self._lock:
            items = list(self._meta.items())
        out = []
        for name, m in items:
            if capability and not (set(m.get('capability', [])) & set(
                    [capability] if isinstance(capability, str) else capability)):
                continue
            if risk and m.get('risk') != risk:
                continue
            if rw and m.get('rw') != rw:
                continue
            if idempotent is not None and m.get('idempotent') != bool(idempotent):
                continue
            out.append(name)
        return sorted(out)

    def _stats_of(self, items):
        """锁内快照 → 锁外聚合（禁止持锁调用其他带锁方法：report 曾因此自死锁）。"""
        by_risk = {}
        by_cap = {}
        derived = 0
        for _, m in items:
            by_risk[m['risk']] = by_risk.get(m['risk'], 0) + 1
            for c in m['capability']:
                by_cap[c] = by_cap.get(c, 0) + 1
            if m.get('derived'):
                derived += 1
        return {
            'total': len(items),
            'by_risk': by_risk,
            'by_capability': by_cap,
            'derived_default': derived,
            'declared': len(items) - derived,
        }

    def stats(self):
        """聚合统计：审计/仪表盘用。"""
        with self._lock:
            items = list(self._meta.items())
        return self._stats_of(items)

    # ---- schema 导出（给 LLM 的 tools 数组，字段对齐主流 API）----

    def openai_schema(self, name):
        """单工具 OpenAI function calling schema（元数据注入 description 尾部）。"""
        m = self.get(name)
        if not m:
            return None
        tag = f"[{m['risk']}|{m['rw']}|{'idem' if m['idempotent'] else 'non-idem'}]"
        return {'type': 'function', 'function': {'name': name, 'description': tag, 'parameters': {'type': 'object', 'properties': {}}}}

    def mcp_annotations(self, name):
        """导出 MCP annotations 视图（世界级互操作：readonly/destructive/idempotent hints）。"""
        m = self.get(name)
        if not m:
            return None
        return {
            'readonlyHint': m['rw'] == 'r',
            'destructiveHint': m['risk'] in ('high', 'critical'),
            'idempotentHint': m['idempotent'],
            'openWorldHint': 'network' in m['capability'] or 'browser' in m['capability'],
        }

    def report(self):
        """导出全量快照（审计落盘/前端拉取用）。锁内快照、锁外聚合，防自死锁。"""
        with self._lock:
            tools = {k: dict(v) for k, v in self._meta.items()}
        return {'tools': tools, 'stats': self._stats_of(list(tools.items()))}


# 进程级单例（与 config.py 哨兵保锁同范式：热重载安全）
_REGISTRY = None
_REGISTRY_LOCK = threading.Lock()
_BOOT_LOCK = threading.Lock()
_BOOTSTRAP_DONE = False


def ensure_bootstrapped():
    """惰性引导（bravo 审查意见接线方案 2026-12-06）：首次 get_registry 自动 AST 扫描，
    门禁/面板等消费方零接线成本、幂等可重入。
    锁审计（纪律五.4）：本函数持 _BOOT_LOCK 调 bootstrap_from_backend，后者只取
    _REGISTRY_LOCK（不回取 _BOOT_LOCK）→ 锁链无闭环，无重入死锁。
    调用方审计：get_registry(全项目入口)/__main__ 直跑 → 均未预持 _BOOT_LOCK。"""
    global _BOOTSTRAP_DONE
    if _BOOTSTRAP_DONE:
        return
    with _BOOT_LOCK:
        if _BOOTSTRAP_DONE:
            return
        try:
            bootstrap_from_backend()
        finally:
            _BOOTSTRAP_DONE = True


def get_registry():
    global _REGISTRY
    if _REGISTRY is None:
        with _REGISTRY_LOCK:
            if _REGISTRY is None:
                _REGISTRY = ToolRegistry()  # 锁内只建对象，不调用任何再取锁方法（防重入）
    ensure_bootstrapped()  # 锁外惰性引导，锁审计见 ensure_bootstrapped docstring
    return _REGISTRY


def bootstrap_from_backend(root=None):
    """启动引导：AST 静态扫描 tools/*/backend/*.py 的 TOOL_META 声明并登记。

    静态 AST 不 import 模块（零执行风险），TOOL_META 必须是字面量 dict 才可识别；
    识别不到就用保守缺省登记（derived=True），保证全量覆盖。
    """
    import ast
    import os
    global _REGISTRY
    root = root or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # 锁审计（纪律五.4）：取 _REGISTRY_LOCK 建单例后立即释放，全程不取 _BOOT_LOCK；
    # 被 ensure_bootstrapped(持 _BOOT_LOCK) 调用时锁链无闭环 → 无重入死锁。
    # 不经 get_registry() 是防递归：get_registry→ensure_bootstrapped→本函数→get_registry 自锁。
    with _REGISTRY_LOCK:
        if _REGISTRY is None:
            _REGISTRY = ToolRegistry()
    reg = _REGISTRY
    items = []
    cats = ('minimal', 'coding', 'writing', 'vision', 'dcc')
    for cat in cats:
        d = os.path.join(root, 'tools', cat, 'backend')
        if not os.path.isdir(d):
            continue
        for fn in sorted(os.listdir(d)):
            if not fn.endswith('.py') or fn.startswith('_'):
                continue
            path = os.path.join(d, fn)
            modname = fn[:-3]
            try:
                with open(path, 'r', encoding='utf-8-sig', errors='replace') as _fh:
                    src = _fh.read()
                tree = ast.parse(src)
            except SyntaxError:
                continue  # 语法错误件由 tools_audit.py 负责，这里跳过不挡道
            meta = None
            has_handle = False
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and node.name == 'handle':
                    has_handle = True
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id == 'TOOL_META' and isinstance(node.value, ast.Dict):
                            try:
                                meta = ast.literal_eval(node.value)
                            except (ValueError, MemoryError):
                                meta = None  # 非字面量（含表达式）：按缺省，tools_audit 会 WARN
            if has_handle:
                items.append((meta.get('name') if isinstance(meta, dict) and meta.get('name') else modname,
                              meta))
    reg.register_many(items, source='backend')
    # 【D1 bravo】内联工具（server 内派发、AST 扫不到）注册真实声明，消除 derived 缺口；
    # 若 backend 日后出现同名显式声明，上面 register_many 已后写覆盖本表（后端声明优先）。
    reg.register_many([(n, dict(m)) for n, m in BUILTIN_META.items()], source='builtin')
    return reg


# ---------------------------------------------------------------- 前端侧对称校验

def validate_frontend_defs(defs_path):
    """校验前端 tools-defs-*.js 里 TOOLS_META 声明与后端注册表一致性。

    前端规范（写入 defs 文件）：
        window.TOOLS_META = window.TOOLS_META || {};
        Object.assign(window.TOOLS_META, { tool_name: {capability:[...], risk:'low', rw:'w', idempotent:true} });
    本函数用 node 子进程解析（或纯文本提取字面量），报告缺失/冲突清单。
    """
    import json
    import subprocess
    import sys
    import os
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    probe = os.path.join(root, 'tmp', 'front_meta_probe.js')
    os.makedirs(os.path.dirname(probe), exist_ok=True)
    with open(probe, 'w', encoding='utf-8') as f:
        f.write(
            "const fs=require('fs');const path=require('path');"
            "const dir='public/js';global.window={registerToolDefs:()=>{}};"
            "window.TOOLS_META={};"
            "for(const f of fs.readdirSync(dir))if(/^tools-defs-.*\\.js$/.test(f)){"
            "try{require(path.resolve(dir,f))}catch(e){}}"
            "process.stdout.write(JSON.stringify(window.TOOLS_META))"
        )
    r = subprocess.run([sys.executable.replace('python.exe', 'node.exe') if False else 'node', probe],
                       capture_output=True, text=True, cwd=root, timeout=30,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
    if r.returncode != 0:
        return {'ok': False, 'err': r.stderr[:500]}
    try:
        front = json.loads(r.stdout or '{}')
    except json.JSONDecodeError as e:
        return {'ok': False, 'err': f'前端 TOOLS_META 解析失败: {e}'}
    backend = get_registry().all()
    missing = sorted(set(backend) - set(front))
    unknown = sorted(set(front) - set(backend))
    conflict = []
    for n in sorted(set(front) & set(backend)):
        b, f = backend[n], front[n]
        # D7（bravo 2026-12-06）：比对面扩到完整 schema——镜像多导 scope/params 后，
        # 镜像文件漏跑生成器也会在这里以 conflict 形态暴露（双保险，与 --check 门同向）。
        for k in ('risk', 'rw', 'idempotent', 'scope', 'params'):
            if k in f and k in b and f[k] != b[k]:
                conflict.append({'tool': n, 'field': k, 'backend': b[k], 'frontend': f[k]})
    return {'ok': not (missing or unknown or conflict),
            'backend_total': len(backend), 'frontend_total': len(front),
            'missing_in_frontend': missing[:50], 'unknown_to_backend': unknown[:50],
            'conflicts': conflict[:50]}


def audit_gate(min_declared_ratio=0.6):
    """审计门禁：声明覆盖率 + 派缺省比例报告。供 hygiene_gate/pre_release 接线。"""
    r = get_registry().report()
    st = r['stats']
    ratio = st['declared'] / st['total'] if st['total'] else 0
    return {
        'ok': ratio >= min_declared_ratio,
        'declared_ratio': round(ratio, 3),
        'stats': st,
        'gate': f'declared {st["declared"]}/{st["total"]} >= {min_declared_ratio}',
    }


if __name__ == '__main__':
    import json
    reg = bootstrap_from_backend()
    print(json.dumps(reg.report()['stats'], ensure_ascii=False, indent=2))
