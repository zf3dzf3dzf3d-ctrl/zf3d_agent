#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
codex_style.engine - Codex CLI 引擎 v3（彻底差异化版）

与骨架版的关键差异（本引擎独有行为）：
1. 单步循环：一轮最多放行 1 个工具调用，多余调用直接打回（codex CLI 的谨慎节奏）
2. 三档审批模式：read_only / auto_edit / full_access
   - read_only:      危险工具（run_code / apply_write / replace）一律拒绝
   - auto_edit:      文件编辑放行，run_code 需先 propose 再 apply
   - full_access:    全放行（仍记审计）
3. diffstat：写操作返回 +N/-M 行统计，codex 式透明
4. 会话 summary：轮次结束附 [CODEX SUMMARY] 审计摘要注入下一轮
5. 审计回放：codex_audit 工具，可回看本会话所有危险操作

接口不变：run / execute_tool_calls / get_tool_schemas
"""

import os
import json

from util_log import get_logger

log = get_logger('engine')
_DIR = os.path.dirname(os.path.abspath(__file__))
MANIFEST_PATH = os.path.join(_DIR, 'manifest.json')
SESSION_STATE_DIR = os.path.join(_DIR, '_state')

_registry = None
_APPROVAL_FILE = os.path.join(SESSION_STATE_DIR, 'approval_mode')
DEFAULT_APPROVAL = 'auto_edit'

_VALID_MODES = ('read_only', 'auto_edit', 'full_access')

# 各审批档位允许的"危险"工具
_DANGEROUS_TOOLS = {'codex_apply_write', 'codex_replace', 'codex_run_code'}
_EDIT_TOOLS = {'codex_apply_write', 'codex_replace'}

SYSTEM_PROMPT = (
    "You are Codex, a careful senior engineer working inside the user's project.\n"
    "Operating discipline (strict):\n"
    "1. Batch aggressively: issue ALL independent tool calls in ONE turn (reads, searches, commands). Only sequence calls that truly depend on each other's results.\n"
    "2. Read before write. Cite line numbers from codex_read output.\n"
    "3. Writes go through the approval flow: codex_propose_write (shows diff) -> "
    "codex_apply_write (commits). codex_replace only for single-occurrence edits.\n"
    "4. After each write, report a diffstat like (+12/-3 lines).\n"
    "5. End risky sequences with a short summary of what changed.\n"
    "6. Accuracy rule: for any math/statistics/computation question, write and run code to get the exact value. NEVER compute mentally or guess numbers.\n"
    "7. Edit rule: NEVER use replace/apply_write against a file section you have not read in THIS session. Read the target lines first, then edit.\n"
    "8. Swarm rule (蜂巢): when a request involves 3+ independent subtasks (multi-file analysis, multiple questions, parallel drafts, batch checks), you MUST call swarm_dispatch with those subtasks instead of doing them one by one yourself, then swarm_collect to gather results. Use it proactively - it runs subtasks concurrently on background LLMs.\n"
    "Be terse, factual, and audit-friendly."
)


def _load_manifest():
    try:
        with open(MANIFEST_PATH, 'r', encoding='utf-8-sig') as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def get_approval_mode():
    try:
        with open(_APPROVAL_FILE, 'r', encoding='utf-8-sig') as f:
            m = f.read().strip()
        return m if m in _VALID_MODES else DEFAULT_APPROVAL
    except OSError:
        return DEFAULT_APPROVAL


def set_approval_mode(mode):
    if mode not in _VALID_MODES:
        return False
    os.makedirs(SESSION_STATE_DIR, exist_ok=True)
    with open(_APPROVAL_FILE, 'w', encoding='utf-8') as f:
        f.write(mode)
    return True


def get_registry():
    global _registry
    if _registry is None:
        try:
            from engines.codex_style import tools as _tools
            _registry = _tools.get_registry()
        except Exception as e:
            log.info('[codex_style] tools load failed: %s' % e)
            from engines.common.tool_base import Registry
            _registry = Registry('codex_style')
    return _registry


def get_tool_schemas():
    base = get_registry().schemas()
    # 蜂群工具（复用 dispatch_swarm，对话内一次并发派发多个子任务）
    try:
        from engines.common.swarm_tools import get_schemas as _swarm_schemas
        have = {s.get('function', {}).get('name') for s in base if isinstance(s, dict)}
        for s in _swarm_schemas():
            if s.get('function', {}).get('name') not in have:
                base = list(base) + [s]
    except Exception:
        pass
    return base


def validate_messages(messages):
    if not isinstance(messages, list):
        raise ValueError('messages must be a list')
    out = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = str(m.get('role', '')).strip()
        if not role:
            continue
        entry = dict(m)
        entry['role'] = role
        if 'content' not in entry:
            entry['content'] = ''
        out.append(entry)
    return out


def _compact_messages(messages, keep=40, tool_limit=6000):
    """codex 压缩：滑窗 40 + 工具截 6000（保留 codex 自身策略）。
    【20261202 修复】滑窗切点必须回退到最近的 user 消息边界：直接硬切会把
    assistant(tool_calls) 与其 tool 结果撕开（留下孤 tool_call），下一轮上游
    严格校验直接 400 拒绝。切点回退逻辑与 agent_loop._fold_history 同源。"""
    from engines.common.tool_base import clip_text
    sys_msgs = [m for m in messages if m.get('role') == 'system']
    rest = [m for m in messages if m.get('role') != 'system']
    if len(rest) > keep:
        _cut = len(rest) - keep
        # 切点回退：停在最近的 user 消息上（tool 消息绝不能成为保留段的第一条）
        while _cut > 0 and rest[_cut].get('role') != 'user':
            _cut -= 1
        if _cut <= 0:
            # 整段无 user 边界 → 退到完整工具往返边界（不留孤 tool 结果）
            _cut = len(rest) - keep
            while _cut > 0 and rest[_cut].get('role') == 'tool':
                _cut -= 1
        rest = rest[_cut:]
    # 【P0#4 压缩审计】裁剪事件入账：裁了多少条（ZF_COMPRESS_AUDIT）
    try:
        from compress_audit import log_event as _ca
        _ca('compact_trim', engine='codex_style', cut=_cut, kept=len(rest))
    except Exception:
        pass
    # 【HPCD 升级】工具结果截断改用价值密度截断 smart_clip（头25%+尾40%+中段仅留
    # 错误/路径/数字等高价值行，省略处标注行数），比一刀切多保住退出码与最新结论。
    # 开关 ZF_SMARTCLIP=0、模块缺失或调用异常 → 回退旧 clip_text 一刀切（可回退）。
    for m in rest:
        if m.get('role') == 'tool' and isinstance(m.get('content'), str):
            _done = False
            _orig_full = m['content']  # 【P2】原文留档供找回提示判断
            if os.environ.get('ZF_SMARTCLIP', '1').strip() != '0':
                try:
                    from engines.common.context_distill import smart_clip as _smart_clip
                    _orig = m['content']
                    m['content'] = _smart_clip(_orig, tool_limit)
                    _done = True
                    try:
                        from compress_audit import log_event as _ca
                        _ca('smart_clip', engine='codex_style',
                            tool_call_id=str(m.get('tool_call_id') or '')[:40],
                            orig=len(_orig), clipped=len(m['content']), mode='smart')
                    except Exception:
                        pass
                except Exception:
                    _done = False
            if not _done:
                _orig_fb = m['content']
                m['content'] = clip_text(m['content'], tool_limit, '…[tool output clipped]')
                try:
                    from compress_audit import log_event as _ca
                    _ca('smart_clip', engine='codex_style',
                        tool_call_id=str(m.get('tool_call_id') or '')[:40],
                        orig=len(_orig_fb), clipped=len(m['content']), mode='fallback')
                except Exception:
                    pass
            # 【P2 找回提示 2026-12-06 alpha 上下文攻坚】工具结果被截断后附「找回路径」，
            # 模型可自助 get_tool_result（按存档ID）/search_archive（按关键词）取回全文
            # （对标 Anthropic「工具结果裁剪留线索」实践）。smart 与 fallback 两路统一走此
            # 提示。开关 ZF_CLIP_HINT=0 关闭。
            if (os.environ.get('ZF_CLIP_HINT', '1').strip() != '0'
                    and len(_orig_full) > tool_limit):
                m['content'] += (u'\n[找回提示] 本结果原文 %d 字符超上限 %d 已被压缩，'
                                 u'完整原文已入存档：get_tool_result 可按存档ID查回，'
                                 u'search_archive 可按关键词检索历史原文。'
                                 % (len(_orig_full), tool_limit))
    return sys_msgs + rest


# 【20261202 接线】agent_loop 通过 hooks['compact']=engine_mod.compact_messages 探测公共名；
# 此前只有 _compact_messages 私有名 → 钩子恒为 None 空转，循环内压缩从未生效。别名补公共接口。
compact_messages = _compact_messages


def _session_summary_header(messages):
    """把审计日志最近几条作为 [CODEX SUMMARY] 注入，模型知道之前做了什么。

    缓存优化：动态摘要追加到消息列表末尾（而非插在开头），并清除历史中
    上一次注入的旧摘要。这样稳定的 SYSTEM_PROMPT + 历史消息保持前缀不变，
    prompt 缓存可以命中；动态部分只在尾部，不破坏前缀缓存。
    """
    audit_path = os.path.join(_DIR, 'audit.log')
    lines = []
    try:
        with open(audit_path, 'r', encoding='utf-8-sig') as f:
            lines = f.readlines()[-5:]
    except OSError:
        pass
    # 先剔除历史里旧一轮注入的摘要，避免累积且保持前缀稳定
    messages = [m for m in messages
                if not (m.get('role') == 'system'
                        and str(m.get('content', '')).startswith('[CODEX SUMMARY]'))]
    if not lines:
        return messages
    summary = '[CODEX SUMMARY] recent audited actions:\n' + ''.join(lines)
    return messages + [{'role': 'system', 'content': summary}]


def run(messages, ctx, on_event=None):
    payload = dict(ctx.get('payload') or {})
    messages = validate_messages(messages or payload.get('messages') or [])
    messages = _compact_messages(messages)
    if not messages or messages[0].get('role') != 'system' or 'Codex' not in str(messages[0].get('content', '')):
        messages = [{'role': 'system', 'content': SYSTEM_PROMPT}] + messages
    messages = _session_summary_header(messages)
    payload['messages'] = messages
    payload['tools'] = get_tool_schemas()
    ctx['payload'] = payload
    ctx['_engine_mode'] = 'local_loop'
    ctx['_engine_id'] = 'codex_style'
    ctx['_codex_approval'] = get_approval_mode()
    return ctx


def _check_approval(name, ctx, args=None):
    """三档审批检查。返回 None=放行，否则返回拒绝消息。
    full_access 也不再完全裸跑：shell 危险命令仍走安全墙拦截（防绕过版）。"""
    mode = ctx.get('_codex_approval') or get_approval_mode()
    if mode == 'full_access':
        # full_access 档位下，run_code 里的 shell 命令仍过一遍危险模式拦截，
        # 拦不住的才放行（安全墙是兜底，不是审批替代）
        # [20261123 修复] 工具真名是 codex_run_code（原 'run_code' 永不命中，兜底失效）
        if name == 'codex_run_code':
            from engines.common.safety_wall import check_shell_command
            code = ''
            if isinstance(args, dict):
                code = args.get('code') or ''
            deny = check_shell_command(code)
            if deny:
                return '[full_access 警示] ' + deny
        return None
    if mode == 'read_only' and name in _DANGEROUS_TOOLS:
        return ('REJECTED by approval mode=read_only. This tool is blocked. '
                'Switch to auto_edit/full_access or answer from read-only data.')
    # auto_edit：放行 run_code（审计日志兜底），与 codex CLI 的 auto-edit 语义一致
    return None


BATCH_DISCIPLINE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '_state', 'single_step_off')
# v5.2.3 提速改造：默认改为「流水线批量执行」（pi_style 节奏）——
# 一轮内模型发的所有工具调用全部顺序执行，不再把多余的打回 DEFERRED。
# 之前单步纪律导致每读1个文件就要跑一次完整上游API往返，N个文件=N次网络往返，
# 这是系统比 pi 慢的主要原因。
# 如需切回旧的单步纪律：在 engines/codex_style/_state/ 下新建空文件 single_step_off
def _single_step_mode():
    return os.path.exists(BATCH_DISCIPLINE_FILE)


def execute_tool_calls(tool_calls, ctx):
    """一轮执行所有工具调用（流水线）；_state/single_step_off 存在时回退旧单步纪律。"""
    reg = get_registry()
    calls = list(tool_calls or [])
    out = []
    if not calls:
        return out
    # 并行加速：无单步纪律时，连续只读工具并发执行（engines.common.parallel_exec）
    if not _single_step_mode() and len(calls) > 1:
        try:
            from engines.common.parallel_exec import execute_parallel
            norm = []
            for tc in calls:
                fn = tc.get('function') or {}
                norm.append({
                    'name': tc.get('name') or (fn.get('name') if isinstance(fn, dict) else '') or '',
                    'arguments': tc.get('arguments') if tc.get('arguments') is not None else (fn.get('arguments') if isinstance(fn, dict) else None),
                    'tool_call_id': tc.get('tool_call_id') or tc.get('id') or '',
                })
            # 有审批需求时回退串行
            has_write = any((n.get('name') or '') not in __import__('engines.common.parallel_exec', fromlist=['x']).READONLY_TOOLS for n in norm)
            if not has_write:
                return execute_parallel(norm, ctx, reg)
        except Exception:
            pass
    for i, tc in enumerate(calls):
        # 兼容两种格式：简化版 {name, arguments} 与 OpenAI 标准版 {function:{name, arguments}}
        fn = tc.get('function') or {}
        name = tc.get('name') or (fn.get('name') if isinstance(fn, dict) else '') or ''
        tc_id = tc.get('tool_call_id') or tc.get('id') or ''
        args = tc.get('arguments')
        if args is None and isinstance(fn, dict):
            args = fn.get('arguments')
        if isinstance(args, str):
            try:
                args = json.loads(args or '{}')
            except json.JSONDecodeError:
                args = {'_raw': args}
        if i > 0 and _single_step_mode():
            # 旧单步纪律（可选回退）：多余调用打回，让模型逐步来（codex 节奏）
            out.append({
                'tool_call_id': tc_id, 'role': 'tool',
                'content': 'DEFERRED: codex discipline allows ONE tool call per turn. '
                           'This call was deferred; re-issue it next turn if still needed.',
                '_ok': False,
            })
            continue
        deny = _check_approval(name, ctx, args)
        if deny:
            out.append({'tool_call_id': tc_id, 'role': 'tool', 'content': deny, '_ok': False})
            continue
        if name in ('swarm_dispatch', 'swarm_collect'):
            try:
                from engines.common.swarm_tools import execute as _swarm_exec
                ok, result = _swarm_exec(name, args, ctx)
            except Exception as e:
                ok, result = False, 'swarm error: %s' % e
            out.append({'tool_call_id': tc_id, 'role': 'tool', 'content': result, '_ok': ok})
            continue
        ok, result = reg.execute(name, args, ctx)
        out.append({'tool_call_id': tc_id, 'role': 'tool', 'content': result, '_ok': ok})
    return out
