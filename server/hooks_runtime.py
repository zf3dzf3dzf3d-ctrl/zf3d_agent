#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hooks_runtime - 会话级 Hooks 执行器（D3·P0，bravo 车道 2026-12-06）

对标 Claude Code hooks（PreToolUse/Stop/SessionStart/...）的本地实现，差异点（超越项）：
  1. 声明源走插件 manifest.exposes.hooks[]（plugin_caps spec3 声明闸先行校验 on 合法性），
     而非全局 settings.json——钩子能力随插件启停自动挂载/卸载（kernel 热插拔语义）。
  2. 授权走 plugin_policy.policy_for(pid).hooks.allowed 统一裁决出口（policy 层完善后自动收紧；
     policy 模块异常时 fail-closed：该插件全部钩子跳过，宁可不跑也不跑未授权钩子）。
  3. 执行模型与 Claude Code 同构：每钩子独立子进程，stdin 喂 JSON 上下文、stdout 回 JSON 决议，
     超时强杀——插件崩溃/卡死不伤主循环（进程隔离）。
  4. 失败策略三分支标准化：block（fail-closed 拒绝）/ ask（转 loop_s 审批票据链）/ warn（放行+事件留痕）。

接线点（loop_s 侧，均降级安全——本模块缺失/关开关=零行为变化）：
  - PreToolUse（声明词 tool.before）：_approval_engine._Gated 审批放行后、底层引擎执行前逐调用裁决；
    deny → 回填拦截性 tool 结果（OpenAI 协议安全，每个 tool_call_id 必有回应）。
  - Stop（声明词 session.end）：run_loop_s 两处 done 终局（文本终局/task_complete 终局）通知型触发；
    通知钩子永不改变收口结果、永不阻塞（超时即弃）。

纵深防御四层：
  ① plugin_caps._HOOK_TRIGGERS 声明闸（词表白名单，manifest 校验期）
  ② 本模块 policy_for 授权过滤（运行期，fail-closed）
  ③ matcher 工具名正则过滤（缩小钩子触发面）
  ④ ZF_HOOKS_RUNTIME=0 全局一键回退（默认开）
"""

import io
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

_log = logging.getLogger('hooks_runtime')

# ---------------- 全局开关与预算 ----------------

def runtime_enabled():
    """ZF_HOOKS_RUNTIME=0/false/no/off 时全局旁路（降级安全）。"""
    return os.environ.get('ZF_HOOKS_RUNTIME', '1').strip().lower() not in (
        '0', 'false', 'no', 'off')

# PreToolUse 是热路径：钩子缓存 TTL（秒）+ 单次调用最大并发钩子数
_CACHE_TTL = 10.0
_MAX_PAR = 4
# 单钩子默认超时：PreToolUse 在工具执行前，必须快（Claude Code 默认 60s 对交互太长）
_DEFAULT_TIMEOUT_MS = 3000
_STOP_TIMEOUT_MS = 2000
_VALID_FAILURE = ('block', 'ask', 'warn')

_cache_lock = threading.Lock()
_hooks_cache = {}   # trigger -> (ts, [hook_record])


def _get_kernel():
    """内核单例入口（测试可 monkeypatch 注入 fake kernel）。"""
    from kernel import get_kernel
    return get_kernel()


def _policy_for(pid):
    """统一权限出口（alpha 车道 plugin_policy）；异常向上抛由调用方 fail-closed。"""
    import plugin_policy
    return plugin_policy.policy_for(pid)


def _authorized(pid, hook_name):
    """运行期授权过滤：True=可跑。策略模块异常 → False（fail-closed）。

    语义分层：
      - policy_for 给出 hooks.allowed 列表 → hook name 必须在列（严格）
      - policy_for 可用但未声明 hooks 视图（policy 层尚未完善）→ 尊重 manifest
        caps 含 'hooks' 能力声明即放行（声明闸已校验 on 词表合法性）
    """
    try:
        pol = _policy_for(pid) or {}
    except Exception:
        _log.warning('hooks 授权查询失败 pid=%s（fail-closed 跳过该插件全部钩子）', pid, exc_info=True)
        return False
    hooks_view = pol.get('hooks')
    if isinstance(hooks_view, dict) and isinstance(hooks_view.get('allowed'), (list, tuple, set)):
        return hook_name in set(hooks_view['allowed'])
    # policy 层未完善：回退 manifest caps 能力声明
    from kernel import get_kernel as _gk
    try:
        info = (_gk().plugins or {}).get(pid) or {}
        caps = ((info.get('manifest') or {}).get('caps')) or []
        return 'hooks' in caps
    except Exception:
        return False


def _parse_hook(pid, h):
    """manifest.exposes.hooks[] 单条 → hook_record；非法声明返回 None（防御式跳过）。"""
    if not isinstance(h, dict):
        return None
    name = str(h.get('name') or '').strip()
    cmd = h.get('cmd')
    if not name or not isinstance(cmd, (list, tuple)) or not cmd:
        # cmd 必须是 argv 列表（拒绝字符串命令——杜绝 shell 注入面）
        if isinstance(cmd, str):
            _log.warning('hook[%s.%s] cmd 为字符串已拒绝（仅接受 argv 列表）', pid, name)
        return None
    failure = str(h.get('failure') or 'warn').strip().lower()
    if failure not in _VALID_FAILURE:
        failure = 'warn'
    try:
        timeout_ms = int(h.get('timeout_ms') or _DEFAULT_TIMEOUT_MS)
    except (TypeError, ValueError):
        timeout_ms = _DEFAULT_TIMEOUT_MS
    timeout_ms = max(100, min(timeout_ms, 15000))  # 夹取 0.1s~15s
    matcher = h.get('matcher')
    return {'pid': pid, 'name': name, 'cmd': [str(c) for c in cmd],
            'timeout_ms': timeout_ms, 'failure': failure,
            'on': str(h.get('on') or ''),  # 审计留痕用（alpha 互审建议 2026-12-06）
            'matcher': str(matcher) if matcher else None}


def list_hooks(trigger):
    """枚举声明了指定触发词且获授权的钩子（带 TTL 缓存；全局开关关闭时恒空）。"""
    if not runtime_enabled() or not trigger:
        return []
    now = time.time()
    with _cache_lock:
        hit = _hooks_cache.get(trigger)
        if hit and (now - hit[0]) < _CACHE_TTL:
            return hit[1]
    hooks = []
    try:
        k = _get_kernel()
        with k._lock:
            plugins = {pid: dict(info) for pid, info in (k.plugins or {}).items()}
    except Exception:
        _log.warning('hooks 枚举：内核不可用（返回空）', exc_info=True)
        plugins = {}
    for pid, info in plugins.items():
        if info.get('status') != 'enabled':
            continue
        manifest = info.get('manifest') or {}
        exposes = manifest.get('exposes') or {}
        for h in (exposes.get('hooks') or []):
            if not isinstance(h, dict) or str(h.get('on') or '') != trigger:
                continue
            rec = _parse_hook(pid, h)
            if rec is None:
                continue
            if not _authorized(pid, rec['name']):
                continue
            hooks.append(rec)
    with _cache_lock:
        _hooks_cache[trigger] = (now, hooks)
    return hooks


def invalidate_cache():
    """热插拔后可手动失效缓存（kernel.enable/disable/reload 侧后续可挂）。"""
    with _cache_lock:
        _hooks_cache.clear()


# ---------------- 子进程执行 ----------------

def _spawn_one(rec, payload):
    """跑单个钩子子进程。返回 (ok, decision, reason, err)。

    stdout 协议：逐行尝试 JSON parse，取最后一个合法 JSON 对象（容忍插件打日志）。
    decision: 'deny' | 'approve' | 'ask'（缺省 approve）。
    崩溃/超时/坏输出 → (False, None, None, err)，由上层按 failure 策略裁决。
    """
    creationflags = 0
    if os.name == 'nt':
        creationflags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        proc = subprocess.run(
            rec['cmd'],
            input=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
            capture_output=True, timeout=rec['timeout_ms'] / 1000.0,
            creationflags=creationflags)
    except subprocess.TimeoutExpired:
        return (False, None, None, 'timeout(%dms)' % rec['timeout_ms'])
    except OSError as e:
        return (False, None, None, 'spawn: %s' % e)
    if proc.returncode != 0:
        return (False, None, None, 'exit=%d stderr=%s' % (
            proc.returncode, (proc.stderr or b'')[:200].decode('utf-8', 'replace')))
    decision, reason = 'approve', ''
    parsed_any = False
    for raw in (proc.stdout or b'').splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            obj = json.loads(line.decode('utf-8', 'replace'))
        except Exception:
            continue  # 非法行（插件日志）忽略，继续找后面的 JSON
        if isinstance(obj, dict):
            decision = str(obj.get('decision') or 'approve').strip().lower()
            reason = str(obj.get('reason') or '')[:500]
            parsed_any = True
    if not parsed_any:
        return (False, None, None, 'no-json-output')
    if decision not in ('deny', 'approve', 'ask'):
        decision = 'approve'
    return (True, decision, reason, None)


def _matcher_hit(rec, tool_name):
    m = rec.get('matcher')
    if not m:
        return True
    try:
        return bool(re.search(m, tool_name or ''))
    except re.error:
        return True  # 坏正则按全匹配（声明闸未来可拦）


def _audit_hook(rec, ok, detail):
    """钩子触发审计（同内核启停审计通道，失败不影响主流程）。"""
    try:
        k = _get_kernel()
        k._audit('hook.fire', rec['pid'], ok=ok,
                 detail='%s/%s %s' % (rec.get('on') or '', rec['name'], detail))
    except Exception:
        pass


# ---------------- 挂点一：PreToolUse ----------------

def pre_tool_use_filter(tool_calls, run=None, ctx=None):
    """对一批已过审批的工具调用逐个跑 PreToolUse 钩子。

    返回 (allowed, denied, ask) 三桶；元素结构：
      allowed: [tc, ...]                    原样放行
      denied:  [{'tc': tc, 'reason': str}]  拦截（loop_s 回填拦截性 tool 结果）
      ask:     [{'tc': tc, 'reason': str}]  转 loop_s 审批票据链
    任何异常都被 loop_s 侧 try/except 兜底放行原批次（本函数自身也尽量不抛）。
    """
    calls = list(tool_calls or [])
    if not calls or not runtime_enabled():
        return (calls, [], [])
    hooks = list_hooks('tool.before')
    if not hooks:
        return (calls, [], [])

    denied, ask, allowed = [], [], []
    for tc in calls:
        fn = tc.get('function') or {}
        tool_name = (fn.get('name') or '').strip()
        try:
            tool_args = json.loads(fn.get('arguments') or '{}')
        except Exception:
            tool_args = {}
        mine = [h for h in hooks if _matcher_hit(h, tool_name)]
        verdict = 'approve'   # approve > ask > deny（取最严）
        reason = ''
        for rec in mine:
            payload = {'hook': 'tool.before', 'tool_name': tool_name,
                       'tool_input': tool_args,
                       'run_id': (run or {}).get('run_id'),
                       'ts': time.time()}
            ok, dec, why, err = _spawn_one(rec, payload)
            if not ok:
                # 失败策略：block=拒绝 / ask=转审批 / warn=放行+留痕
                if rec['failure'] == 'block':
                    verdict, reason = 'deny', '[hook:%s 失败策略block] %s' % (rec['name'], err)
                    _audit_hook(rec, False, 'fail->deny %s' % err)
                    break
                if rec['failure'] == 'ask':
                    if verdict != 'deny':
                        verdict, reason = 'ask', '[hook:%s 失败策略ask] %s' % (rec['name'], err)
                    continue
                _audit_hook(rec, False, 'fail->warn %s' % err)
                continue
            _audit_hook(rec, True, '%s %s' % (dec, (why or '')[:80]))
            if dec == 'deny':
                verdict, reason = 'deny', (why or '[hook:%s deny]' % rec['name'])
                break
            if dec == 'ask' and verdict == 'approve':
                verdict, reason = 'ask', (why or '[hook:%s ask]' % rec['name'])
        if verdict == 'deny':
            denied.append({'tc': tc, 'reason': reason or '[hooks PreToolUse 拦截]'})
        elif verdict == 'ask':
            ask.append({'tc': tc, 'reason': reason})
        else:
            allowed.append(tc)
    return (allowed, denied, ask)


# ---------------- 挂点二：Stop（session.end） ----------------

def stop_notify(run):
    """会话收口通知钩子：通知型，永不阻塞收口、永不改变结果。

    并发跑全部 session.end 钩子（单钩 2s 封顶），一切失败静默。
    """
    if not runtime_enabled():
        return
    hooks = list_hooks('session.end')
    if not hooks:
        return
    result = str((run or {}).get('result') or '')
    payload = {'hook': 'session.end',
               'run_id': (run or {}).get('run_id'),
               'state': (run or {}).get('state'),
               'result_head': result[:400],
               'ts': time.time()}
    stop_rec = [dict(h, timeout_ms=min(h['timeout_ms'], _STOP_TIMEOUT_MS)) for h in hooks]
    with ThreadPoolExecutor(max_workers=_MAX_PAR) as pool:
        futures = {pool.submit(_spawn_one, rec, payload): rec for rec in stop_rec}
        for fut, rec in futures.items():
            try:
                ok, dec, why, err = fut.result(timeout=_STOP_TIMEOUT_MS / 1000.0 + 1)
                _audit_hook(rec, ok, ('%s %s' % (dec, (why or '')[:60])) if ok
                            else ('fail %s' % err))
            except Exception as e:
                _audit_hook(rec, False, 'stop-notify: %s' % e)
