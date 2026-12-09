#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
common/syscall.py - 智能体OS系统调用表（P4 拦截已启用：dangerous 级需人工 approve）

统一工具网关：为所有引擎的工具调用建立「系统调用表 + 审计日志」。
- 系统调用表：运行时收集各引擎 Registry 登记的工具（名称/引擎/危险标记）
- 审计：每次调用追加一行到 server/private/logs/syscall.audit.jsonl
- 权限等级（P4 拦截自 20261106 起默认启用，ZF_SYSCALL_ENFORCE=0 退回只审计；
- 历史 P1 阶段"仅标注"的旧描述已过时，勿再引用）：
    public    普通读写/查询
    system    配置/内核模块相关
    dangerous 网络/删除/危险操作（与 tool_base 的 dangerous 标记对齐）

设计原则（与 tool_stats.py 一致）：
- 绝不抛错、绝不阻塞工具执行；文件追加带独立锁
- 降级开关：环境变量 ZF_SYSCALL=0 时完全静默关闭（不记审计、不建表）
- 零第三方依赖，单文件自包含
"""

import os
import io
import json
import time
import threading

_ENABLED = os.environ.get('ZF_SYSCALL', '1') != '0'

_LOCK = threading.Lock()
_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), 'private', 'logs', 'syscall.audit.jsonl')

# 系统调用表：{tool_name: {'engine': engine_id, 'level': str, 'dangerous': bool,
#                          'calls': int, 'errors': int, 'last_ts': float}}
_TABLE = {}

# 需要标为 system 级的工具名/前缀（P1 仅标注）
_SYSTEM_RULES = (
    ('config_', 'settings_', 'kernel_', 'engines_loader', 'switch_engine',
     'registry_', 'sysctl_', 'zf_config'),
)

# 需要标为 dangerous 级的前缀（对齐 safety_wall 的危险面）
# 【P1#13 修复 2026-12-04】补 edit_file/apply_patch/mkdir/rmdir：原表只按前缀
# 覆盖 del_/rm_/write_file 等，写文件类 edit_file/apply_patch 与目录增删
# mkdir/rmdir 不在表=免审批（enforce 下直接放行）。mkdir 亦拦：与 rmdir 成对，
# 建 C:\ 级目录/挂载点同属写盘面；批准一次 1 小时免审，日常工作影响可控。
_DANGEROUS_RULES = (
    ('del_', 'rm_', 'delete_', 'drop_', 'format_', 'network_', 'http_',
     'shell_', 'cmd_', 'terminal_', 'git_push', 'git_reset', 'vault',
     'run_code', 'move_file', 'write_file', 'replace_text',
     'edit_file', 'apply_patch', 'mkdir', 'rmdir'),
)


def classify(tool, dangerous=False):
    """P1 静态分级：dangerous > system > public。只标注，不拦截。"""
    t = str(tool or '').lower()
    if dangerous:
        return 'dangerous'
    for k in _DANGEROUS_RULES:
        if t.startswith(k):
            return 'dangerous'
    for k in _SYSTEM_RULES:
        if t.startswith(k):
            return 'system'
    return 'public'


def register(tool, engine_id, dangerous=False, description=''):
    """Registry 注册工具时同步登记到系统调用表。异常静默。"""
    if not _ENABLED:
        return
    try:
        with _LOCK:
            ent = _TABLE.get(tool)
            if ent is None:
                _TABLE[tool] = {
                    'engine': str(engine_id or '')[:40],
                    'level': classify(tool, dangerous),
                    'dangerous': bool(dangerous),
                    'description': str(description or '')[:200],
                    'calls': 0, 'errors': 0, 'last_ts': 0.0,
                }
            else:
                # 同名工具多引擎注册：保留首引擎，追加备用引擎标记
                ent.setdefault('also_engines', []).append(str(engine_id or '')[:40])
    except Exception:
        pass


def audit(tool, engine_id, ok, ms, level=None, err=''):
    """每次调用追加一条审计。任何异常静默吞掉，绝不影响工具执行。"""
    if not _ENABLED:
        return
    try:
        rec = {
            'ts': round(time.time(), 3),
            'tool': str(tool or '')[:80],
            'engine': str(engine_id or '')[:40],
            'level': level or classify(tool),
            'ok': bool(ok),
            'ms': round(float(ms), 1),
        }
        if err:
            rec['err'] = str(err)[:120]
        line = json.dumps(rec, ensure_ascii=False)
        with _LOCK:
            ent = _TABLE.get(tool)
            if ent is not None:
                ent['calls'] += 1
                ent['last_ts'] = rec['ts']
                if not ok:
                    ent['errors'] += 1
            os.makedirs(os.path.dirname(_LOG), exist_ok=True)
            with io.open(_LOG, 'a', encoding='utf-8') as f:
                f.write(line + '\n')
    except Exception:
        pass


def table():
    """返回系统调用表快照（供 /api/syscall/table 等接口用）。"""
    with _LOCK:
        return {k: dict(v) for k, v in _TABLE.items()}


def table_lines():
    """渲染人类可读的系统调用表。"""
    with _LOCK:
        rows = sorted(_TABLE.items())
    if not rows:
        return '(系统调用表为空)'
    out = ['%-28s %-16s %-9s %6s %6s' % ('TOOL', 'ENGINE', 'LEVEL', 'CALLS', 'ERRS')]
    for name, e in rows:
        out.append('%-28s %-16s %-9s %6d %6d' % (
            name[:28], e['engine'][:16], e['level'], e['calls'], e['errors']))
    return '\n'.join(out)


# ---------------------------------------------------------------- P4 权限拦截

# ZF_SYSCALL_ENFORCE=1 启用拦截（[20261106 安全收敛] 默认改为启用拦截，设 0 可退回只审计模式）。
# 实时读取环境变量（带 60s 缓存），运行中改动无需重启进程。
_ENFORCE_CACHE = {'ts': 0.0, 'val': False}
_ENFORCE_LOCK = threading.Lock()


def _enforce_on():
    now = time.time()
    with _ENFORCE_LOCK:
        if now - _ENFORCE_CACHE['ts'] > 60:
            _ENFORCE_CACHE['val'] = os.environ.get('ZF_SYSCALL_ENFORCE', '1') == '1'
            _ENFORCE_CACHE['ts'] = now
        return _ENFORCE_CACHE['val']

# dangerous 级白名单：登记过的确认记录 {tool: ts}，确认后默认 1 小时内免重复拦截。
# 【P1#14 修复 2026-12-04】①TTL 可配：ZF_SYSCALL_APPROVE_TTL（秒，默认 3600，最小 60）；
# ②可撤销：revoke(tool)/revoke_all() 供管理接口即时收回已批准授权（原实现全进程
# 1 小时硬编码且不可撤销，误批/泄批无法止损）。
_APPROVED = {}
_APPROVE_LOCK = threading.Lock()


def _approve_ttl():
    v = os.environ.get('ZF_SYSCALL_APPROVE_TTL', '3600')
    try:
        return max(60, int(v))
    except (ValueError, TypeError):
        return 3600


def revoke(tool):
    """撤销某工具的已批准授权（下次 dangerous 调用重新走审批）。"""
    with _APPROVE_LOCK:
        return _APPROVED.pop(str(tool), None) is not None


def revoke_all():
    """撤销全部已批准授权（紧急止损用）。返回撤销条数。"""
    with _APPROVE_LOCK:
        n = len(_APPROVED)
        _APPROVED.clear()
        return n


def check_permission(tool, level=None):
    """P4：检查该工具是否允许执行。返回 (ok, reason)。
    只拦 dangerous 级；未在确认白名单且开启拦截时拒绝并给出原因。
    ZF_SYSCALL_ENFORCE=1（[20261106] 新默认）拦截 dangerous 级；设 0 退回只审计放行。
    enforce 模式下：dangerous 级未确认拒绝；未登记/未知级别工具同样拒绝（收紧）。"""
    # 【M1.3】能力策略 sys.tool：用户规则 deny 即拦（先于本表逻辑——策略是用户在
    # 引擎之上的收紧层）。ask 过渡期放行但留 warn 审计（无审批 UI 前不打断内核工具）。
    # 策略模块缺失属授权类检查失效：fail-closed 拒绝。
    try:
        from util_policy import get_default_engine
        _pd = get_default_engine().decide('sys.tool', str(tool or ''))
        if _pd.action == 'deny':
            audit('syscall.policy_deny', 'kernel', False, 0.0, level='block',
                  err='tool=%s reason=%s' % (tool, (_pd.reason or '')[:80]))
            return False, ('POLICY_DENY: 工具 %s 被用户策略拒绝' % (tool,))
        if _pd.action == 'ask':
            audit('syscall.policy_ask', 'kernel', True, 0.0, level='warn',
                  err='tool=%s' % tool)
    except ImportError:
        return False, ('POLICY_UNAVAILABLE: 能力策略模块缺失，fail-closed 拒绝执行 %s' % (tool,))

    if not _ENABLED or not _enforce_on():
        return True, ''
    # 未登记工具收紧：不在系统调用表中则拒绝（防死代码漏放，classify 对未登记名返回 public）
    with _LOCK:
        ent = _TABLE.get(str(tool))
    if ent is None:
        return False, ('SYSCALL_UNREGISTERED_BLOCKED: 工具 %s 未在系统调用表登记，'
                       'enforce 模式下拒绝执行（登记后方可调用）' % (tool,))
    # 已登记工具直接用登记时定级的 level（classify 对已登记名不会返回 unknown，
    # 原 lv=='unknown' 分支为死代码，已删除）
    lv = level or ent.get('level') or 'system'
    if lv != 'dangerous':
        return True, ''
    with _APPROVE_LOCK:
        ts = _APPROVED.get(str(tool))
        if ts and time.time() - ts < _approve_ttl():
            return True, ''
    return False, ('SYSCALL_DANGEROUS_BLOCKED: 工具 %s 为 dangerous 级，'
                   '需人工确认（审批码已推送到用户手机；请把审批指引转告用户，'
                   '等待用户回复「同意 工具名 审批码」或由用户在服务器本机终端'
                   '人工批准后重试。AI 不得自行调用 syscall.approve 代批——'
                   '无审批码的批准请求会被拒绝）。' % (tool,))


def approve(tool, code=None, by='human'):
    """人工确认某 dangerous 工具（1 小时内免拦截）。
    【P0#10 修复 2026-12-04】审批码强制校验：code 必须与 approve_hook 未决审批单
    （推送时下发的随机短码）对账一致才放行——旧签名 approve(tool) 无身份校验，
    任何引擎内进程代码（含模型跑 run_code）都可一行自审批击穿全链（审计 P0#10）。
    对账经 bot_gateway.approve_hook.consume_pending（hmac 比对+一次性销单），
    无推送通道时由 _how_to_approve 指引人工在服务器本机终端批准（见下）。
    by 仅作审计标注，不构成放行依据。"""
    code = str(code or '').strip().upper()
    if not code:
        audit('syscall.approve', 'kernel', False, 0.0, level='block',
              err='tool=%s by=%s reason=no_code' % (tool, by))
        return {'ok': False, 'err': ('需要审批码：dangerous 工具批准必须携带推送到用户手机的'
                                     '随机审批码（AI 不得自行批准；未配置推送时请由用户在'
                                     '服务器本机终端人工批准）。')}
    try:
        from bot_gateway.approve_hook import consume_pending
        real_tool = consume_pending(tool, code)
    except ImportError:
        real_tool = None
    if not real_tool:
        audit('syscall.approve', 'kernel', False, 0.0, level='block',
              err='tool=%s by=%s reason=code_mismatch' % (tool, by))
        return {'ok': False, 'err': ('审批码校验未通过：无未决审批单/码不匹配/已过期'
                                     '（一次性，防重放）。')}
    tool = real_tool
    with _APPROVE_LOCK:
        _APPROVED[str(tool)] = time.time()
    audit('syscall.approve', 'kernel', True, 0.0, level='system',
          err='tool=%s by=%s' % (tool, by))
    return {'ok': True, 'tool': tool, 'ttl_sec': _approve_ttl()}


def gate(tool, engine_id, description=''):
    """统一确认原语辅助（[20261123 收口模型自填伪确认]）：登记为 dangerous 并检查权限。
    供 device_hub / iapp_tools 等外围写操作把「模型自填 confirmed/confirm_token」
    收口到本人工审批通道：未登记工具先按 dangerous 登记（enforce 下未登记即拒），
    再 check_permission —— 未批准返回 (False, reason)，人工 approve(tool) 后放行
    （1 小时内免重复）。ZF_SYSCALL=0 / ZF_SYSCALL_ENFORCE=0 为只审计放行（全局开关，
    与 sys_input 等既有 dangerous 工具语义一致）。"""
    register(tool, engine_id, True, description)
    return check_permission(tool)
