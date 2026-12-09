#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
loop_s.py - 循环内核化·阶段B：内核最小循环 Loop-S（服务端宿主）

定位（策划案《循环内核化胖内核瘦终端》阶段B）：
- 与浏览器循环 agent-02-loop-core.js 平行的一条最小 ReAct 循环，
  跑在 Python 进程内；浏览器只通过 SSE 订阅事件（阶段B不切默认）。
- 复用 agent_loop.py 的协议约定：OpenAI 兼容响应、
  engine_mod.execute_tool_calls 钩子、MAX_TURNS 防失控、on_event 事件回调。
- 模型调用抽成 model_call(messages, ctx) -> OpenAI 兼容 resp dict：
  * 生产路径（阶段C接线）：POST ctx['_target_url']
  * 测试路径（dry_run）：注入假模型，无外呼即可端到端验证
- 事件流：每 run 一个内存环形缓冲（seq 单调递增），SSE 带 cursor 断点续读；
  浏览器断开不影响循环（与 chat_pool 同一设计约束）。
"""

import os
import random
import json
import time
import threading
import logging
import urllib.request
import urllib.error

_log = logging.getLogger('loop_s')  # [20261201 bare_except 有痕化] 吞异常处补痕用；【F821 治理 2026-12-06 alpha】前移到首个使用点之前

try:  # 审批票据强化（2026-12-06 bravo 车道）：作用域/一次性/凭证/审计。
    import approval_ticket as _ticket_mod
except Exception:
    _ticket_mod = None
    _log.warning('approval_ticket 不可用，审批票据强化降级为主干原行为', exc_info=True)


def _UNANNOTATED_WARN_LIMIT_REF():
    """取未声明直通告警阈值（registry 不可用时给静态缺省 20，审计面自降级）。"""
    try:
        import tool_registry_meta as _trm
        return _trm.unannotated_warn_state().get('limit', 20)
    except Exception:
        return 20

try:  # 收口质量闸（原创，hermes turn_stop_gates 的超越版）：导入失败时闸门常开降级
    import closure_gate as _closure_gate_mod
except Exception:
    _closure_gate_mod = None

# 【P0#3 会话沉淀 2026-12-05 alpha（组 collab_1796465452768_a684）】
# ZF_SESS_DISTILL：终局自动蒸馏会话知识卡（对标 LangGraph Store put / Anthropic note-taking）。
# 导入失败时 _sd_mod=None → 沉淀静默禁用，终局照常（与 closure_gate 同款降级纪律）。
try:
    import session_distill as _sd_mod
except Exception:
    _sd_mod = None

# 【P2 注入防护】低信任工具结果包裹器：模块缺失/开关关闭 → content 原样（降级安全）
try:
    from injection_guard import guard_tool_result as _inj_guard
except Exception:
    _inj_guard = None

# 【D3·会话级 hooks 执行器 2026-12-06 bravo（第4组任务令 D3）】PreToolUse/Stop 两挂点。
# 缺模块/异常 → _hooks_rt=None → 循环零行为变化（降级安全，与 closure_gate/session_distill 同纪律）。
try:
    import hooks_runtime as _hooks_rt
except Exception:
    _hooks_rt = None
    _log.warning('hooks_runtime 不可用，会话级 hooks 执行器旁路（PreToolUse/Stop 不生效）', exc_info=True)


def _distill_safe(run):
    """【P0#3 ZF_SESS_DISTILL】收口钩子：终局时把会话轨迹蒸馏成知识卡落盘。
    开关默认开；模块缺失/异常时静默跳过（降级安全，绝不影响主循环终局）。"""
    if _sd_mod is None:
        return
    try:
        import os as _os
        if _os.environ.get('ZF_SESS_DISTILL', '1').strip().lower() in ('0', 'false', 'no', 'off'):
            return
        _sd_mod.distill_run(run)
    except Exception:
        pass

# 【P0·HPCD 上下文自愈压缩 2026-12-05 charlie（组 collab_1796464444655_bb89）】
# 接线今晨落库的 context_distill v1.1（事实卡/价值密度截断）：
# 导入失败时 _cd_mod=None → 压缩静默禁用，循环照常跑（与 closure_gate 同款降级纪律）。
try:
    from engines.common import context_distill as _cd_mod
except Exception:
    _cd_mod = None
if _cd_mod is None:
    try:
        import context_distill as _cd_mod  # 平铺兜底（server/ 直跑场景）
    except Exception:
        _cd_mod = None

try:
    import loop_features as _lf  # 【L1 双循环并轨 2026-12-06 bravo】共享特性库（HPCD/体温计/投毒/阈值）
except Exception:
    _lf = None

try:
    MAX_TURNS = max(3, int(os.environ.get('ZF_LOOP_S_MAX_TURNS', '') or 50))
except ValueError:
    MAX_TURNS = 50

# ---------------- 事件流（每 run 一份，进程内） ----------------
_RUNS = {}          # run_id -> dict(events=[...], state=..., result=..., lock, model, ts...)
_RUNS_SEQ = [0]
_RUNS_LOCK = threading.Lock()
_EVENTS_CAP = 5000  # 单 run 事件缓冲上限（环形丢弃最旧）
_RUNS_TTL = 30 * 60  # 终态 run 保留时长（秒）：终态超时由 _new_run_id 顺带清扫
_RUNS_TERMINAL = ('done', 'stopped', 'max_turns', 'error')


def _sweep_runs():
    """清扫过期终态 run。调用方必须已持 _RUNS_LOCK（本函数不自取锁，防重入死锁）。
    2026-12-02 delta 修复：原实现 _RUNS 只进不出，常驻进程下内存无界增长。"""
    now = time.time()
    stale = [rid for rid, r in _RUNS.items()
             if r.get('state') in _RUNS_TERMINAL and now - float(r.get('ts') or 0) > _RUNS_TTL]
    for rid in stale:
        _RUNS.pop(rid, None)


def _new_run_id():
    with _RUNS_LOCK:
        _sweep_runs()  # 顺带清扫过期终态 run（本函数已持 _RUNS_LOCK，_sweep_runs 不自取锁）
        _RUNS_SEQ[0] += 1
        return 'loop_s_%d_%d' % (_RUNS_SEQ[0], int(time.time() * 1000) % 100000)


def _emit(run, kind, data):
    with run['lock']:
        run['seq'] += 1
        run['events'].append({'seq': run['seq'], 'kind': kind, 'data': data, 'ts': time.time()})
        if len(run['events']) > _EVENTS_CAP:
            del run['events'][: len(run['events']) - _EVENTS_CAP]
    # ===== L13 run 事件持久化 + L5 trace 镜像（alpha 2026-12-06 组 collab_1796559924270_f5f0）=====
    # 挂钩点单选 _emit：全 run 全部事件（含 HPCD/体温计/投毒/工具结果）必经此处，单点覆盖零遗漏；
    # run_journal 失败静默（内部 _safe 包裹），绝不影响主循环。开关 ZF_RUN_JOURNAL=0 一键关闭。
    try:
        import run_journal as _rj
        _rj.run_event(run.get('run_id'), 'loop_s', run['seq'], kind, data,
                      ok=kind not in ('error', 'tool_result_truncated', 'fever_breakdown'),
                      session=str(run.get('session') or ''))
        # ===== L13 终态收口（alpha 2026-12-06）：9 个终态出口（done×2/stopped×2/error×3/max_turns/
        # fever_breakdown）单点检测，全覆盖零遗漏；journal 终态行 seq=哨兵，回放永远排末尾。=====
        if kind in _RUNS_TERMINAL or kind == 'fever_breakdown':
            _rj.run_finished(run.get('run_id'), 'loop_s', kind,
                             result_snip=str((data or {}).get('result') or (data or {}).get('err') or ''))
    except Exception:
        pass
    try:  # B5 会话心跳（bravo 2026-12-06）：随每个里程碑事件单点挂载，终态由 heartbeat 自动注销；失败静默降级
        import session_resilience as _sr
        _sr.heartbeat(run.get('run_id'), kind)
    except Exception:
        pass


def get_run(run_id):
    with _RUNS_LOCK:
        return _RUNS.get(str(run_id or ''))


def events_since(run_id, cursor):
    """返回 seq > cursor 的事件列表；run 不存在返回 None。
    cursor 容错：前端传损坏值（非数字/None/垃圾串）时回退 0 全量返回，不抛异常（2026-11-29 深测补）。"""
    run = get_run(run_id)
    if run is None:
        return None
    try:
        cur = int(cursor if cursor not in (None, '', ' ', 'null') else 0)
    except (ValueError, TypeError):
        cur = 0
    with run['lock']:
        return [e for e in run['events'] if e['seq'] > cur]


# ---------------- 模型调用（生产默认路径） ----------------
def default_model_call(messages, ctx):
    """OpenAI 兼容 chat/completions 调用。ctx: {_target_url, _headers, model, ...}"""
    url = str(ctx.get('_target_url') or '').rstrip('/')
    payload = {
        'model': ctx.get('model') or 'default',
        'messages': messages,
    }
    if ctx.get('temperature') is not None:
        payload['temperature'] = ctx['temperature']
    data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST')
    for k, v in (ctx.get('_headers') or {}).items():
        req.add_header(k, v)
    req.add_header('Content-Type', 'application/json')
    # 【出域代理 Phase 3 2026-12-05】模型出网前置闸（急停/策略/敏感扫描，URLError 口径不变）
    try:
        import util_http as _uh
        _why = _uh.gate(url, actor='loop_s', channel='llm')
        if _why:
            raise urllib.error.URLError('egress blocked: %s' % _why)
    except urllib.error.URLError:
        raise
    except ImportError:
        pass
    with urllib.request.urlopen(req, timeout=int(ctx.get('_timeout') or 300)) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))


def _extract_tool_calls(resp):
    """从 OpenAI 兼容响应取 tool_calls（无则 []）。"""
    try:
        msg = resp['choices'][0]['message']
        return msg.get('tool_calls') or []
    except Exception:
        return []


def _extract_text(resp):
    try:
        m = resp['choices'][0]['message'] or {}
        txt = str(m.get('content') or '').strip()
        if not txt:
            # 推理模型思维链吃满预算时 content 可为空（生产实锤 2026-11-23：审单员
            # 全程真核查却留空结论→好活被误判失败）。回退 reasoning_content 取其
            # 结论过程——messy 但远好过空串；消费方本就按"含标记/含理由"检索。
            txt = str(m.get('reasoning_content') or m.get('reasoning') or '').strip()
        return txt
    except Exception:
        return ''


# ---------------- 最小循环内核 ----------------
# ---- D2：A类行为对等补齐（对照 D1 清单 A1/A3/A4/A5/A6/A9/A10/A12/A16） ----
_RESULT_EXIT_LIMIT = 12000   # A6 工具结果出口限额（超长截断+事件留痕）
# 【L14 阈值集中可配 2026-12-06 bravo（组 collab_1796559924270_f5f0）】
# 原硬编码 8/16 与 agent_loop 硬编码 16/20 不一致且不可配（审计 L14 实锤）。
# 现在：环境变量显式设置（ZF_LOOP_WARN/ZF_LOOP_FATAL 或档位 ZF_LOOP_PROFILE=
# strict/normal/loose）时两循环统一读同一套；未设置时保持 loop_s 历史缺省 8/16
# → 零行为变化。实现集中在 loop_features.a1_thresholds()。
try:
    if _lf is not None:
        _LOOP_WARN, _LOOP_FATAL = _lf.a1_thresholds('loop_s')
    else:
        _LOOP_WARN = int(os.environ.get('ZF_LOOP_WARN', '') or 8)
        _LOOP_FATAL = int(os.environ.get('ZF_LOOP_FATAL', '') or 16)
except (ValueError, TypeError):
    _LOOP_WARN, _LOOP_FATAL = 8, 16
_STOP_TOOLS = ('task_complete',)  # A5兜底5/A9：终止型工具


def _sanitize_msg(m):
    """A16：移除 reasoning_content 等非标字段（对齐前端 L733）。"""
    if not isinstance(m, dict):
        return m
    return {k: v for k, v in m.items() if k not in ('reasoning_content', 'reasoning', 'thought')}


def _zf_sys_rotate(msgs, keep=1):
    """【15组 L11】系统干预消息轮转出窗：user 角色 _zf_sys 干预只保留最近 keep 条，更早的出窗。
    动机：干预提示（软提醒/截断提示/收口闸打回/重复签名/投毒熔断）此前永久驻留 msgs，
    50 轮长跑累积 5+ 条重复提醒 = 上下文永久污染 + 模型当噪音。
    安全性：只轮转 user 角色干预（不在 tool 配对链中，删除不破坏 OpenAI 协议）；
    tool 角色打回说明是 assistant.tool_calls 的协议必需配对，绝不动。
    零抛异常；无标记消息=零行为变化。"""
    try:
        idxs = [i for i, m in enumerate(msgs)
                if isinstance(m, dict) and m.get('_zf_sys') and m.get('role') == 'user']
        if len(idxs) <= keep:
            return msgs, 0
        drop = set(idxs[:-keep])
        return [m for i, m in enumerate(msgs) if i not in drop], len(drop)
    except Exception:
        return msgs, 0



# ---------------- P0·HPCD 上下文自愈压缩（charlie 2026-12-05；L1 并轨单源化 2026-12-06 bravo） ----------------
# 【L1 并轨】实现已抽取到 loop_features.py（loop_s 与 agent_loop 共享同一份）；
# 本文件保留同名薄包装转发（外部引用面：session_compact.hpcd_persist_hook 注释、
# util_ctx_token 复用 _msg_chars、test_phase2_p0 复用 _poison_sig——全部保持兼容）。
# loop_features 缺失时回退本文件内嵌实现（降级安全，原语义零变化）。

def _hpcd_cfg():
    """压缩配置（每次读取，环境变量即时生效，无需重启）。"""
    if _lf is not None:
        try:
            return _lf.hpcd_cfg()
        except Exception:
            pass
    try:
        thr = int(os.environ.get('ZF_LOOP_S_HPCD_CHARS', '') or 96000)
    except ValueError:
        thr = 96000
    try:
        keep = int(os.environ.get('ZF_LOOP_S_HPCD_KEEP', '') or 8)
    except ValueError:
        keep = 8
    return thr, max(4, min(keep, 32))


def _hpcd_enabled():
    """总开关：ZF_LOOP_S_HPCD=0 时彻底关闭（回退旧行为），缺省开启（模块可用时）。"""
    if _lf is not None:
        try:
            return _lf.hpcd_enabled()
        except Exception:
            pass
    return _cd_mod is not None and os.environ.get('ZF_LOOP_S_HPCD', '1') not in ('0', 'false', 'False')


def _msg_chars(m):
    """消息字符量估算（L1 并轨：转发 loop_features.msg_chars；缺失走内嵌回退）。
    外部引用面：util_ctx_token 直接复用本函数，语义必须保持。"""
    if _lf is not None:
        try:
            return _lf.msg_chars(m)
        except Exception:
            pass
    if not isinstance(m, dict):
        return 0
    n = 0
    c = m.get('content')
    if isinstance(c, str):
        n += len(c)
    elif c is not None:
        try:
            n += len(json.dumps(c, ensure_ascii=False))
        except Exception:
            pass
    for tc in (m.get('tool_calls') or []):
        try:
            n += len(str((tc.get('function') or {}).get('arguments') or ''))
        except Exception:
            pass
    return n


def _msgs_chars(msgs):
    return sum(_msg_chars(m) for m in msgs)


def _hpcd_safe_cut(msgs, target_chars):
    """找协议安全的压缩切点：保留头 2 条（任务书/系统注入）+ 尾部近期消息
    （尾部从最近 assistant(tool_calls) 组的开头回退，绝不劈开配对组），
    中段 [cut_start, cut_end) 为可折叠区。返回 (cut_start, cut_end)；不可压缩返回 None。
    【L1 并轨】_lf 可用时转发共享实现；缺失走内嵌回退。"""
    if _lf is not None:
        try:
            return _lf.hpcd_safe_cut(msgs, target_chars)
        except Exception:
            pass
    return _hpcd_safe_cut_legacy(msgs, target_chars)


def _hpcd_safe_cut_legacy(msgs, target_chars):
    """内嵌回退实现。
    """
    n = len(msgs)
    if n < 12:
        return None  # 太短不值得压（头尾保留后所剩无几）
    head_keep = 2
    keep_tail = max(4, _hpcd_cfg()[1] // 2)
    taken = 0
    k = n - 1
    while k >= head_keep and taken < keep_tail:
        if msgs[k].get('role') == 'tool':
            # 整组保留：回退到本组 assistant(tool_calls) 起始
            g = k
            while g > head_keep and msgs[g].get('role') == 'tool':
                g -= 1
            if msgs[g].get('role') == 'assistant':
                taken += (k - g + 1)
            else:
                taken += 1  # 孤儿 tool（异常流），按 1 条算，保留
            k = g - 1
            continue
        taken += 1
        k -= 1
    cut_end = k + 1
    cut_start = head_keep
    # 头部协议完整性修复（2026-12-05 charlie，t2 测试实锤）：head_keep 边界若恰好切在
    # assistant(tool_calls) 与其 tool 响应中间，会把 assistant 头留在头部、tool 响应
    # 落进折叠区 → 孤儿 tool_call_id，真实 API 直接 400。把切点推进越过该组全部
    # tool 响应（整组归头部），与尾部回退的整组保留逻辑对称。
    while cut_start < cut_end and msgs[cut_start].get('role') == 'tool':
        cut_start += 1
    if cut_end - cut_start < 6:
        return None  # 可折叠区太窄，压了也省不了多少
    # 预算校验：头部+尾部保留量若已超目标，压缩无意义
    kept = sum(_msg_chars(m) for m in (msgs[:cut_start] + msgs[cut_end:]))
    if kept > target_chars:
        return None
    return (cut_start, cut_end)


def _hpcd_compress(msgs, run):
    """主入口：超阈值时把中段历史折叠成事实卡。返回 (new_msgs, info)。
    任何一步失败都原样返回不压（fail-open：压缩是优化，不是正确性依赖）。
    【L1 并轨+L3 口径统一 2026-12-06 bravo】_lf 可用时转发共享实现（含 token 口径
    判定+session_compact 持久化）；_lf 缺失走下方内嵌回退（原字符口径语义零变化）。"""
    if _lf is not None:
        try:
            _sid = run.get('session_id') if isinstance(run, dict) else None
            return _lf.hpcd_compress(
                msgs, emit=(lambda kind, data: _emit(run, kind, data)), session_id=_sid)
        except Exception:
            pass
    return _hpcd_compress_legacy(msgs, run)


def _hpcd_compress_legacy(msgs, run):
    """内嵌回退实现（loop_features 缺失时兜底，字符口径原语义）。"""
    try:
        if not _hpcd_enabled() or not msgs:
            return msgs, None
        thr, keep = _hpcd_cfg()
        total = _msgs_chars(msgs)
        if total <= thr:
            return msgs, None
        span = _hpcd_safe_cut(msgs, thr - int(thr * 0.35))
        if span is None:
            _emit(run, 'hpcd_skip', {'total_chars': total, 'why': 'no_safe_cut'})
            return msgs, None
        cut_start, cut_end = span
        folded = msgs[cut_start:cut_end]
        # 【性能护栏 charlie 2026-12-05】fact_card 对超大输入（>10万字符）实测秒级卡顿
        # （正则/spans 病态放大），且折叠卡所需事实（命令/路径/错误/数字）几乎全在消息
        # 头部——折叠前每条先裁到 4000 字符，保真又防卡。4080 上限兼容 12000 出口限额
        # 场景：超长工具结果在 A6 已截，二次兜底。
        try:
            folded = [dict(_m, content=(_m.get('content') or '')[:4000])
                      if isinstance(_m, dict) and isinstance(_m.get('content'), str)
                      else _m for _m in folded]
        except Exception:
            pass  # [bare_except] 裁剪失败直接原样折叠（旧语义）
        card = _cd_mod.fact_card(folded)
        if not card or len(card) < 40:
            card = '（中段 %d 条消息已折叠：无显式价值行，保留轮次轨迹）' % len(folded)
        compact = []
        compact.extend(msgs[:cut_start])
        compact.append({'role': 'user', 'content': (
            '[系统·历史压缩] 以下为已折叠中段历史（原 %d 条）的事实卡，'
            '关键命令/退出码/错误/路径/数字/URL 已保留，细节请以最近消息为准：\n' % len(folded)) + card})
        compact.extend(msgs[cut_end:])
        info = {'before_msgs': len(msgs), 'after_msgs': len(compact),
                'before_chars': total, 'after_chars': _msgs_chars(compact),
                'cut': [cut_start, cut_end]}
        # 【续作④·A1签名×HPCD联动 2026-12-05 alpha】压缩改写历史后对签名计数减半衰减：
        # 旧重复签名已被折叠进事实卡，若保留全量计数，压缩后模型「重新验证同一调用」
        # 会直接踩着旧计数冲向 fatal(16)，长任务压缩后反而更易误杀；
        # 真死循环不丢防护——压缩后的重复调用会从衰减后的半量重新爬回阈值。
        try:
            _sigs = run.get('sigs') or {}
            for _k in list(_sigs.keys()):
                _v = int(_sigs.get(_k) or 0) // 2
                if _v > 0:
                    _sigs[_k] = _v
                else:
                    _sigs.pop(_k, None)
            info['sig_decayed'] = True
        except Exception:
            pass
        _emit(run, 'hpcd_compact', info)
        # 【压缩摘要持久化 bravo 2026-12-06 组 collab_1796518691595_5b54】
        # 折叠摘要落双层（sessions.meta.compacts 头 + logs/session_compact.jsonl 全量）；
        # 无 session_id（非会话上下文）跳过；模块缺失/异常全降级，不影响压缩主路径。
        try:
            if run.get('session_id'):
                import session_compact as _scm
                _scm.hpcd_persist_hook(str(run['session_id']), info, folded)
        except Exception:
            pass
        return compact, info
    except Exception as e:  # 压缩失败绝不影响循环主流程
        try:
            _emit(run, 'hpcd_skip', {'why': 'exception', 'err': str(e)[:200]})
        except Exception:
            pass
        return msgs, None


def _repair_json_args(s):
    """A5兜底1：通用截断 JSON 修复（对齐前端 L1294：补齐缺失的引号/括号）。"""
    s = (s or '').strip()
    if not s:
        return {}
    try:
        return json.loads(s)
    except Exception:
        pass
    # 【P1#48 修复 2026-12-04 bravo】截断 JSON 不许「补尾照常执行」：
    # 被出口限额/网络截断的字符串若补尾成功，半截内容会当作完整参数静默写盘
    # （write_file 半截文件/命令半行）。特征判定：末尾孤反斜杠、或去转义后
    # 引号数为奇（截断发生在字符串值中间）→ 结构性截断，拒绝修复，交模型重发。
    # 括号未闭合（引号配对完好）仍属"尾部完整缺壳"，允许补尾（本函数本意）。
    try:
        if s.endswith('\\'):
            return None
        _q = 0
        _i = 0
        while _i < len(s):
            _c = s[_i]
            if _c == '\\':
                _i += 2
                continue
            if _c == '"':
                _q += 1
            _i += 1
        if _q % 2 == 1:
            return None
    except Exception:
        return None
    for tail in ('"', '}', '"}', "'}", '}}', '}]', '"}]'):
        try:
            return json.loads(s + tail)
        except Exception:
            continue
    return None  # 修复失败，交模型重发


def _res_key(tc):
    """【循环体温计】资源指纹 key：工具参数里的目标资源标识（path/file/url/id/wd/keyword…），
    忽略其余参数差异——「同一文件换着姿势反复操作」也算同一资源。"""
    try:
        _a = _repair_json_args((tc.get('function') or {}).get('arguments') or '') or {}
        if isinstance(_a, dict):
            for _k in ('path', 'file', 'filepath', 'url', 'id', 'wd', 'keyword', 'query', 'name'):
                _v = _a.get(_k)
                if _v:
                    return str(_v)[:120]
    except Exception:
        pass
    return ''


# 【P0#5 投毒熔断 2026-12-05 alpha（组 collab_1796465452768_a684）】
# 同型错误 ≥3 次连续失败 → 注入熔断指令禁重试，防「错误结果反复进上下文形成投毒」。
# 对标 hermes poison-message guard + Anthropic「错误要换路径不要复读」纪律。
# 开关 ZF_POISON_GUARD=0 关闭；阈值 ZF_POISON_TRIP（默认 3）。
def _poison_sig(text):
    """投毒签名（L1 并轨：转发 loop_features.poison_sig；缺失走内嵌回退）。
    外部引用面：test_phase2_p0 直接复用本函数，语义必须保持（归一化指纹）。"""
    if _lf is not None:
        try:
            return _lf.poison_sig(text)
        except Exception:
            pass
    # 内嵌回退实现（与共享版同语义：数字/路径/引号/空白归一化）
    """投毒签名（L1 并轨：转发 loop_features.poison_sig，模块缺失走内嵌回退）。"""
    if _lf is not None:
        try:
            return _lf.poison_sig(text)
        except Exception:
            pass
    # 内嵌回退实现（与 loop_features 同语义）
    """错误签名：数字/路径/引号/空白归一化，同型错误收敛为同一指纹。"""
    import re as _re
    t = str(text or '')[:600].lower()
    t = _re.sub(r'(0x[0-9a-f]+|\d+)', '#', t)
    t = _re.sub(r'[a-z]:[\\/][^\\s\'"\u300c\u300d]+', '<path>', t)
    t = _re.sub(r'[\'"\u300c\u300d\u300e\u300f].*?[\'"\u300c\u300d\u300e\u300f]', '<q>', t, flags=_re.S)
    t = _re.sub(r'\s+', ' ', t).strip()
    return t[:120] or 'empty'


def _poison_guard_enabled():
    return os.environ.get('ZF_POISON_GUARD', '1').strip().lower() not in ('0', 'false', 'no', 'off')


try:
    _POISON_TRIP = _lf.poison_trip() if _lf is not None else max(
        2, int(os.environ.get('ZF_POISON_TRIP', '3')))
except Exception:
    _POISON_TRIP = 3


def _closure_check(run, final_text, turns):
    """收口质量闸入口：closure_gate 导入失败时闸门常开（降级安全，绝不卡主循环）。"""
    if _closure_gate_mod is None:
        return True, None
    try:
        return _closure_gate_mod.check(run, final_text, turns)
    except Exception:
        return True, None


def run_loop_s(engine_mod, messages, ctx, model_call=None, run_id=None):
    """
    阻塞执行：调模型 -> 有 tool_calls 交给 engine_mod.execute_tool_calls -> 回填 -> 再调。
    D2 已对等项：A1 循环检测签名 / A3 每10步软提醒 / A4 截断轮作废 / A5 定向兜底
    （终止型 task_complete 拦截 + arguments JSON 自动修复；write_file 超长、
    run_code codes 批量、task_list 兜底由生产引擎 codex_style 层承接）/ A6 出口限额 /
    A9 task_complete 拦截终局 / A10 stop_flag 停止通道 / A12 网络退避重试+402 终局 /
    A16 消息清洗。A11（每轮重读线路）由 ctx.model 每轮可变承接，A7/A13/A17 属灰度后置。
    返回 run dict（state: done/stopped/max_turns/error）。
    """
    model_call = model_call or default_model_call
    run_id = run_id or _new_run_id()
    run = {'run_id': run_id, 'seq': 0, 'events': [], 'lock': threading.Lock(),
           'state': 'running', 'result': None, 'ts': time.time(),
           'stop_flag': False, 'sigs': {}, 'trunc_streak': 0,
           'gate_nudges': 0, 'res_sigs': [], 'fever_noted': set()}
    # ===== L5+L13 run 启动登记（alpha 2026-12-06 组 collab_1796559924270_f5f0）=====
    # 绑 trace_id + journal 起始行；失败静默（run['trace_id'] 兜底空串），绝不影响主循环。
    try:
        import run_journal as _rj
        run['trace_id'] = _rj.run_started(run_id, 'loop_s',
                                          session=str((ctx or {}).get('_session_id') or ''),
                                          meta={'model': str((ctx or {}).get('model') or '')})
    except Exception:
        run['trace_id'] = ''
    # 【压缩摘要持久化 bravo 2026-12-06 组 collab_1796518691595_5b54】
    # 会话标识进 run（HPCD 折叠时落摘要双层用）；非会话上下文取不到则不加，零影响。
    try:
        from routes.mega_task import _session_of as _so_init
        _sid_init = _so_init(ctx or {}, None)
        if _sid_init:
            run['session_id'] = str(_sid_init)
    except Exception:
        pass
    with _RUNS_LOCK:
        _RUNS[run_id] = run
    ctx = dict(ctx or {})
    ctx['_run_id'] = run_id

    # 【P1·模型降级链 2026-12-05 alpha（组 collab_1796464444655_bb89）】
    # 对标世界级循环：主模型限流(429)/5xx/网络断时不再整 run error 终局，
    # 而是按 model_config 仲裁序列自动切备用语言模型继续任务；
    # fatal(400/401/402/403) 仍保持原语义直抛（请求坏/权限坏/余额尽换模型无意义）。
    # 回退：ZF_MODEL_FALLBACK=0 或模块缺失 → 零行为变化（原 A12 逻辑原样兜底）。
    try:
        import model_fallback as _mf
    except Exception:
        _mf = None
    if _mf is not None:
        try:
            ctx['_emit'] = lambda kind, data: _emit(run, kind, data)  # 降级事件进事件流(SSE可见)
            model_call, _mf_getter = _mf.build_model_call(model_call, None)
            ctx['_model_getter'] = _mf_getter  # 宿主/路由可查当前实际模型名
        except Exception as _e:
            _log.warning('[loop_s] model_fallback init failed, A12-only: %r', _e)

    msgs = [_sanitize_msg(m) for m in (messages or []) if isinstance(m, dict)]

    def _call_with_retry(ms):
        """A12：网络异常指数退避重试 3 次；402 余额耗尽直接终局；400/401 上抛。
        【流式车道 2026-12-06 charlie】ctx 带 _on_delta/_stop_check 且
        ZF_LOOP_S_STREAM 未关时优先流式（逐字回调+生成中打断）；流式任何异常
        → 回退阻塞版（fail-safe，原语义零变化）。"""
        use_stream = False
        try:
            import stream_call as _sc
            use_stream = _sc.stream_enabled() and (
                ctx.get('_on_delta') or ctx.get('_stop_check'))
        except Exception:
            use_stream = False
        # 【15组 L11】外发前剥离 _ 开头内部字段（_zf_sys 标记只存内存用于轮转出窗，不进 wire）
        _HIDE = ('reasoning_content', 'reasoning', 'thought')
        ms = [{k: v for k, v in m.items()
               if not (isinstance(k, str) and (k.startswith('_') or k in _HIDE))}
              if isinstance(m, dict) else m for m in ms]
        last = None
        for i in range(3):
            if use_stream:
                try:
                    return _sc.stream_model_call(ms, ctx)
                except (urllib.error.HTTPError, urllib.error.URLError, OSError) as e:
                    use_stream = False  # 流式链路坏 → 本轮起回退阻塞版
                    last = e
                    if isinstance(e, urllib.error.HTTPError) and e.code == 402:
                        raise RuntimeError('402 余额耗尽，run 终止')
                    if isinstance(e, urllib.error.HTTPError) and e.code in (400, 401):
                        raise
                except RuntimeError:
                    raise
                except Exception as e:
                    use_stream = False
                    last = e
            try:
                return model_call(ms, ctx)
            except urllib.error.HTTPError as e:
                if e.code == 402:
                    raise RuntimeError('402 余额耗尽，run 终止')
                last = e
                if e.code in (400, 401):
                    raise
            except RuntimeError:
                raise
            except Exception as e:
                last = e
            _d = float(2 ** i)
            if os.environ.get('ZF_LOOP_S_JITTER', '1').strip().lower() not in ('0', 'false', 'no', 'off'):
                # 【15组 L10】等比例抖动 0.7~1.3x：多 run 网络故障同刻重试时错峰醒来防惊群
                # （对齐前端 20261123 决策：拒绝 full jitter，首退避≈0s 是反效果）。ZF_LOOP_S_JITTER=0 关闭。
                _d *= (0.7 + random.random() * 0.6)
            time.sleep(_d)
        raise last

    try:
        for turn in range(1, MAX_TURNS + 1):
            if run.get('stop_flag'):  # A10：停止通道
                run['state'] = 'stopped'
                _emit(run, 'stopped', {'turn': turn})
                return run
            _emit(run, 'turn_start', {'turn': turn, 'n_messages': len(msgs),
                                      'chars': _msgs_chars(msgs)})  # P0·轻量字符记账
            # 【P0·HPCD 上下文自愈压缩 2026-12-05 charlie】每轮调模型前检查：
            # 超阈值（ZF_LOOP_S_HPCD_CHARS，默认 96000 字符）自动把中段历史折叠成
            # 事实卡（协议安全切点，tool 配对组绝不劈开）；关开关/模块缺失=零行为变化。
            msgs, _zf_drop = _zf_sys_rotate(msgs)  # 【15组 L11】上轮系统干预出窗，只留最新 1 条
            if _zf_drop:
                run['zf_sys_dropped'] = (run.get('zf_sys_dropped') or 0) + _zf_drop
            msgs, _hpcd_info = _hpcd_compress(msgs, run)
            if _hpcd_info:
                run['hpcd_runs'] = (run.get('hpcd_runs') or 0) + 1
            if turn % 10 == 0:  # A3：每 10 步软提醒。【fix2#196 2026-12-04 charlie】不再对话中部插
                # system 角色（多数上游 API 严格要求 system 只能在首位，中插会被 400 拒绝）；
                # 改为尾部追加 user 提示（对齐下方截断/收口提示的既有模式，零时序破坏）。
                msgs.append({'role': 'user', '_zf_sys': True,
                             'content': '【系统提醒】已进行 %d 轮，请评估进度避免低效徘徊；若已完成请调用 task_complete 收尾。' % turn})
            try:
                resp = _call_with_retry(msgs)
            except RuntimeError as e:
                run['state'] = 'error'
                run['result'] = str(e)
                _emit(run, 'error', {'err': str(e)})
                return run
            choice = (resp.get('choices') or [{}])[0]
            msg = choice.get('message') or {}
            tool_calls = msg.get('tool_calls') or []
            finish = choice.get('finish_reason') or ''
            _emit(run, 'model_reply', {'turn': turn, 'tool_calls': len(tool_calls),
                                       'text_len': len(_extract_text(resp)), 'finish': finish})
            # A4：截断保护 —— finish=length 且无 tool_calls：整轮作废，最多重试 2 次
            if finish == 'length' and not tool_calls:
                run['trunc_streak'] += 1
                _emit(run, 'loop_warning', {'turn': turn, 'why': 'truncated_reply_discarded',
                                            'streak': run['trunc_streak']})
                if run['trunc_streak'] <= 2:
                    msgs.append({'role': 'user', '_zf_sys': True,
                                 'content': '[系统] 上一轮回复因长度截断已作废，请精简后重答；若已完成直接调用 task_complete。'})
                    continue
                run['state'] = 'error'
                run['result'] = '连续截断（truncation loop）'
                _emit(run, 'error', {'err': run['result']})
                return run
            run['trunc_streak'] = 0
            if not tool_calls:
                _final_text = _extract_text(resp)
                _ok_gate, _nudge = _closure_check(run, _final_text, turn)
                if not _ok_gate:
                    # 收口质量闸：缺机器可验证证据 → 打回补证据（候选答案保留，
                    # 最多打回 1 次，第 2 次自动放行——闸门永不无限打回）
                    run['gate_nudges'] = int(run.get('gate_nudges') or 0) + 1
                    _emit(run, 'gate_blocked', {'turn': turn, 'level': 'text_end'})
                    msgs.append(_sanitize_msg(msg))
                    msgs.append({'role': 'user', '_zf_sys': True,
                                 'content': _nudge or '[收口质量闸] 请补充可验证证据后重新收口。'})
                    continue
                run['state'] = 'done'
                run['result'] = _final_text
                _distill_safe(run)  # 【P0#3 ZF_SESS_DISTILL】文本终局沉淀
                if _hooks_rt is not None:
                    try:
                        _hooks_rt.stop_notify(run)  # 【D3·Stop hooks 2026-12-06 bravo】通知型，永不阻塞收口
                    except Exception:  # zf-ok: broad-except: 钩子失败绝不影响收口结果
                        pass
                _emit(run, 'done', {'turn': turn, 'result': run['result']})
                return run
            # A1：循环检测 —— 同签名（工具名+参数前200字）重复计数
            sig = json.dumps([[(tc.get('function') or {}).get('name'),
                               str((tc.get('function') or {}).get('arguments'))[:200]]
                              for tc in tool_calls])
            run['sigs'][sig] = run['sigs'].get(sig, 0) + 1
            c = run['sigs'][sig]
            if c >= _LOOP_FATAL:
                run['state'] = 'error'
                run['result'] = '检测到死循环（同签名重复 %d 次）' % c
                _emit(run, 'loop_fatal', {'turn': turn, 'sig_count': c})
                return run
            if c >= _LOOP_WARN:
                _emit(run, 'loop_warning', {'turn': turn, 'sig_count': c})
                msgs.append({'role': 'user', '_zf_sys': True,
                             'content': '[系统] 检测到重复工具调用签名，请改变策略。'})
            # A5兜底5/A9：终止型工具 task_complete 拦截并终局（不等引擎）
            final = None
            for tc in tool_calls:
                name = ((tc.get('function') or {}).get('name') or '').strip()
                if name in _STOP_TOOLS:
                    parsed = _repair_json_args((tc.get('function') or {}).get('arguments') or '{}') or {}
                    final = str(parsed.get('text') or parsed.get('message')
                                or parsed.get('result') or '')[:4000] or '(task_complete 无正文)'
                    break
            if final is not None:
                _ok_gate, _nudge = _closure_check(run, final, turn)
                if not _ok_gate:
                    # 闸门打回：task_complete 未执行，需为全部 tool_calls 补 tool 消息
                    # （OpenAI 协议：assistant.tool_calls 后必须跟对应 tool 响应，防 400）
                    run['gate_nudges'] = int(run.get('gate_nudges') or 0) + 1
                    _emit(run, 'gate_blocked', {'turn': turn, 'level': 'task_complete'})
                    msgs.append(_sanitize_msg(msg))
                    for _tc in tool_calls:
                        msgs.append({'role': 'tool',
                                     'tool_call_id': _tc.get('id') or ('tc_gate_%d' % turn),
                                     'content': ('[收口质量闸] 收口暂被打回，本次收口未生效：'
                                                 + (_nudge or '请补充可验证证据后重新收口'))[:800]})
                    continue
                run['state'] = 'done'
                run['result'] = final
                _distill_safe(run)  # 【P0#3 ZF_SESS_DISTILL】task_complete 终局沉淀
                if _hooks_rt is not None:
                    try:
                        _hooks_rt.stop_notify(run)  # 【D3·Stop hooks 2026-12-06 bravo】通知型，永不阻塞收口
                    except Exception:  # zf-ok: broad-except: 钩子失败绝不影响收口结果
                        pass
                _emit(run, 'done', {'turn': turn, 'result': final, 'via': 'task_complete'})
                return run
            # A5兜底1：arguments JSON 修复；修复失败回错误给模型重发
            # 【P0 协议顺序修复 2026-11-30】OpenAI 协议：assistant(tool_calls) 宿主消息必须
            # 先于其 tool 响应（严格校验上游会 400）。本轮首个 tool 消息入列前回填宿主
            # （一次），修复失败路径与下方成功执行路径共用 _host_done 防重复/防遗漏。
            fixed_calls = []
            _host_done = False
            for tc in tool_calls:
                fn = tc.get('function') or {}
                if isinstance(fn.get('arguments'), str):
                    repaired = _repair_json_args(fn['arguments'])
                    if repaired is None:
                        _emit(run, 'tool_result', {'turn': turn, 'tool_call_id': tc.get('id'), 'ok': False})
                        if not _host_done:
                            msgs.append(_sanitize_msg(msg))
                            _host_done = True
                        msgs.append({'role': 'tool', 'tool_call_id': tc.get('id'),
                                     'content': '[参数 JSON 解析失败且自动修复无效，请重新以合法 JSON 发起该工具调用]'})
                        continue
                    if repaired != fn['arguments']:
                        tc = dict(tc)
                        tc['function'] = dict(fn)
                        tc['function']['arguments'] = json.dumps(repaired, ensure_ascii=False)
                        _emit(run, 'tool_repaired', {'turn': turn, 'tool_call_id': tc.get('id')})
                fixed_calls.append(tc)
            if not fixed_calls:
                continue
            # 【原创·循环体温计 v1】资源指纹 = 工具名+资源key，滑动窗 16 个调用内：
            # 同资源 ≥4 次=低热提示、≥6 次=高热强警告（各自只发一次防刷屏）。
            # 补盲区：A1 只抓「完全同签名」，MAX_TURNS 只数总轮次——
            # 「换着花样在同一资源上打转」（反复 read→replace 同一文件/反复搜同词）两者都抓不住。
            # 2026-11-29 深测修复：体温计改按「资源」计数（原=工具名|资源，跨工具换着
            # 花样在同一资源打转——read→replace 同一文件——抓不住，违背本机制设计目标）；
            # 无资源键的调用（任务清单/协作播报等）不入表，防多工具聚合到空串误报。
            _fp_now = [(_res_key(_tc) or '') for _tc in fixed_calls]
            _rs = run.setdefault('res_sigs', [])
            _rs.extend(_fp for _fp in _fp_now if _fp)
            del _rs[:-16]
            _cnt = {}
            for _f in _rs:
                _cnt[_f] = _cnt.get(_f, 0) + 1
            # 【v2·自动熔断 charlie 2026-12-05】高热强警告（6次）后模型仍继续打转：
            # 同资源滑窗16内命中 >=ZF_LOOP_S_FEVER_BREAK（默认10，≈窗口2/3）→ 自动熔断
            # 终止 run（state=stopped），防 token 空耗。对标 OpenCode runaway-detector
            # 「连续重复即熔断」；开关 ZF_LOOP_S_FEVER_BREAK=0 回退纯提醒（v1 语义）。
            try:
                _fb_limit = _lf.fever_break_limit() if _lf is not None else int(
                    os.environ.get('ZF_LOOP_S_FEVER_BREAK', '10'))
            except ValueError:
                _fb_limit = 10
            if _fb_limit > 0 and _cnt:
                _hot_f, _hot_n = max(_cnt.items(), key=lambda kv: kv[1])
                if _hot_n >= _fb_limit and ('hot:' + _hot_f) in run.get('fever_noted', set()):
                    _res_name = _hot_f[:60]
                    run['state'] = 'stopped'
                    run['result'] = '[体温计熔断] 资源「%s」滑窗内第 %d 次操作（高热警告后仍未纠正），自动终止。' % (_res_name, _hot_n)
                    _emit(run, 'fever_breakdown', {'turn': turn, 'resource': _res_name,
                                                   'count': _hot_n, 'limit': _fb_limit})
                    return run
            _noted = run.setdefault('fever_noted', set())
            for _f, _n in sorted(_cnt.items(), key=lambda kv: -kv[1]):
                _res_name = _f[:60]
                if _n >= 6 and ('hot:' + _f) not in _noted:
                    _noted.add('hot:' + _f)
                    _emit(run, 'loop_warning', {'turn': turn, 'why': 'resource_fever',
                                                'resource': _res_name, 'count': _n})
                    msgs.append({'role': 'user', 'content':
                                 '[体温计·高热] 资源「%s」已被反复操作 %d 次（换参数也算）：疑似原地打转。'
                                 '请立即换策略：升级手段/问用户/转同伴协作，勿继续空耗。' % (_res_name, _n)})
                    break
                if _n >= 4 and ('warm:' + _f) not in _noted:
                    _noted.add('warm:' + _f)
                    _emit(run, 'loop_warning', {'turn': turn, 'why': 'resource_warm',
                                                'resource': _res_name, 'count': _n})
                    msgs.append({'role': 'user', 'content':
                                 '[体温计·低热] 注意：资源「%s」已被操作 %d 次。若每步各有目的请继续；'
                                 '若是反复重试同一件事，请换策略。' % (_res_name, _n)})
                    break
            # 工具执行（引擎钩子，与 agent_loop.py 同约定）
            results = []
            # 【D3·PreToolUse hooks 2026-12-06 bravo（第4组任务令 D3）】统一层挂点：位于所有
            # 引擎路径（包装闸/直连）的必经汇合点之前——审批放行语义不变，钩子在审批之后、
            # 底层引擎之前逐调用裁决：deny→回填拦截性 tool 结果不达底层；ask→转审批票据链；
            # 子进程失败按插件声明的 failure 策略 block/ask/warn。执行器缺失/异常→原批次照旧
            # （降级安全）。ctx['_zf_hooks_done'] 标记防同批双跑（包装闸未来若也接钩子）。
            _hook_denied = []
            if (_hooks_rt is not None and fixed_calls
                    and not ctx.get('_zf_hooks_done')):
                try:
                    ctx['_zf_hooks_done'] = True
                    _hk_ok, _hk_denied, _hk_ask = _hooks_rt.pre_tool_use_filter(
                        fixed_calls, run, ctx)
                    _hook_denied = list(_hk_denied or [])
                    _ask_pass = []
                    for _ha in _hk_ask:
                        _dec = request_approval(run, _ha['tc'], ctx)
                        (_ask_pass if (_dec == 'approved') else _hook_denied).append(_ha)
                    fixed_calls = list(_hk_ok) + _ask_pass
                except Exception:
                    _hook_denied = []  # zf-ok: broad-except: 钩子执行器故障→原批次照旧执行（降级安全）
            if hasattr(engine_mod, 'execute_tool_calls'):
                results = engine_mod.execute_tool_calls(fixed_calls, ctx) or []
            # 【D3·hooks 2026-12-06 bravo】钩子拦截的调用回填专属拦截文案（区别于审批拒绝，
            # 携带钩子 reason，模型可据此调整策略；协议安全：每个 tool_call_id 必有回应）
            for _hdtc in _hook_denied:
                results.append({'tool_call_id': (_hdtc.get('tc') or {}).get('id'), '_ok': False,
                                'content': ('[hooks PreToolUse 拦截] '
                                            + (_hdtc.get('reason') or ''))[:800]})
            if not _host_done:
                # 【P0 协议顺序修复】宿主先于 tool 响应（旧代码在循环尾部才回填，
                # 上游实际收到 user -> tool -> tool -> assistant，严格校验上游 400）
                msgs.append(_sanitize_msg(msg))
                _host_done = True
            _tc_name = {(_tc.get('id') or ''): (((_tc.get('function') or {}).get('name') or '').strip())
                        for _tc in fixed_calls}  # 供收口质量闸识别硬证据工具类型
            for r in results:
                content = r.get('content', '') if isinstance(r, dict) else str(r)
                if len(content) > _RESULT_EXIT_LIMIT:  # A6：出口限额+事件留痕（对齐前端 L1788）
                    _emit(run, 'tool_result_truncated',
                          {'tool_call_id': r.get('tool_call_id'), 'orig_len': len(content)})
                    content = content[:_RESULT_EXIT_LIMIT] + '\n[已截断，原文已存档可找回]'
                    r = dict(r)
                    r['content'] = content
                _emit(run, 'tool_result', {'turn': turn,
                                           'tool_call_id': r.get('tool_call_id'),
                                           'tool': _tc_name.get(r.get('tool_call_id') or '', ''),
                                           'ok': bool(r.get('_ok', True)), 'len': len(content)})
                # 【P0#5 ZF_POISON_GUARD】失败结果登记签名，达阈值注入熔断指令（防上下文投毒）
                if not r.get('_ok', True) and _poison_guard_enabled():
                    _esig = _poison_sig(content)
                    _pc = run.setdefault('poison_sigs', {})
                    _pc[_esig] = _pc.get(_esig, 0) + 1
                    if _pc[_esig] == _POISON_TRIP:
                        _emit(run, 'loop_warning', {'turn': turn, 'why': 'poison_guard_trip',
                                                    'sig': _esig[:60], 'count': _pc[_esig]})
                        msgs.append({'role': 'user', '_zf_sys': True, 'content':
                                     '[投毒熔断] 同型错误「%s」已第 %d 次出现。纪律：停止原样重试该路径；'
                                     '换实现/换工具/问用户/如实上报失败，四选一。'
                                     % (_esig[:80], _pc[_esig])})
                msgs.append({'role': 'tool', 'tool_call_id': r.get('tool_call_id'),
                             'content': (
                                 # 【P2 注入防护 ZF_INJECTION_GUARD】低信任工具结果包裹防火墙（降级安全）
                                 _inj_guard(content, _tc_name.get(r.get('tool_call_id') or '', ''))
                                 if _inj_guard else content)})
            # 宿主回填已前移到本轮 tool 响应之前（P0 协议顺序修复 2026-11-30）
        run['state'] = 'max_turns'
        run['result'] = ''
        _emit(run, 'max_turns', {'max_turns': MAX_TURNS})
    except Exception as e:
        run['state'] = 'error'
        run['result'] = str(e)
        _emit(run, 'error', {'err': str(e)})
    return run


def request_stop(run_id):
    """A10：停止通道 —— 置 stop_flag，循环下一轮检查后终止（对齐前端 L79）。"""
    run = get_run(run_id)
    if run is None:
        return False
    run['stop_flag'] = True
    _emit(run, 'stop_requested', {'run_id': run_id})
    return True


def start_async(engine_mod, messages, ctx, model_call=None):
    """后台线程跑，立即返回 run_id（供 HTTP 端点用）。
    D3: ctx._dry_gate=True 时（dry 通道联调）给引擎包审批闸门。"""
    if (ctx or {}).get('_dry_gate') and (ctx or {}).get('_run_id') is None:
        engine_mod = _approval_engine(engine_mod)
        ctx.setdefault('_approval_whitelist',
                       ['read_file', 'search_in_files', 'find_files', 'file_info',
                        'tree_dir', 'read_lines', 'list_dir'])
    rid = _new_run_id()
    t = threading.Thread(target=run_loop_s,
                         args=(engine_mod, messages, ctx, model_call, rid),
                         daemon=True, name='loop_s_' + rid)
    t.start()
    return rid


# ---------------- 审批状态机（阶段C） ----------------
# pending -> approved / rejected；超时 -> queued（继续等待）；硬超时 -> auto_reject
try:
    APPROVAL_TIMEOUT = max(5, int(os.environ.get('ZF_APPROVAL_TIMEOUT', '') or 120))
except ValueError:
    APPROVAL_TIMEOUT = 120
try:
    APPROVAL_HARD_TIMEOUT = max(APPROVAL_TIMEOUT, int(os.environ.get('ZF_APPROVAL_HARD_TIMEOUT', '') or 3600))
except ValueError:
    APPROVAL_HARD_TIMEOUT = 3600

_APPROVALS = {}            # req_id -> {req_id, run_id, tool, args, status, reason, ts, resolved_ts}
_APPROVAL_SEQ = [0]
_APPROVAL_LOCK = threading.Lock()


def _approval_of(req_id):
    with _APPROVAL_LOCK:
        return _APPROVALS.get(str(req_id or ''))


def resolve_approval(req_id, action, reason='', ticket='', bind=None):
    """审批回调：action in {approve, reject}。返回 (ok, approval_or_None)。
    【票据强化 2026-12-06 bravo】票据模块在位时决议前先过一次性凭证闸门：
      check_and_consume(req_id, ticket, action, bind) —— 凭证不符/绑定不符/
      过期/重放 一律拒绝并落审计（kind=approval, level=warn）。
    legacy 兼容：票据模块不可用或票据未签发时行为与旧版完全一致。
    返回值扩展：拒绝时第二位仍为 None；消费成功后 approval dict 附 ticket 元数据。"""
    a = _approval_of(req_id)
    if a is None:
        return False, None
    # ---- 票据闸门（一次性/凭证/绑定/到期）----
    if _ticket_mod is not None:
        try:
            tk = _ticket_mod.peek(req_id)
        except Exception:
            tk = None
            _log.warning('票据探视失败 req=%s（闸门降级放行，有痕）',
                         str(req_id)[:40], exc_info=True)
        if tk is not None:
            ok, why, _snap = _ticket_mod.check_and_consume(
                req_id, ticket, action, bind=bind)
            if not ok:
                _log.warning('审批票据闸门拒绝 req=%s: %s', str(req_id)[:40], why)
                return False, None
            a['ticket_consumed'] = _snap.get('ticket') if _snap else None
    # ---- 原状态机决议 ----
    with a['cond']:
        if a['status'] in ('approved', 'rejected', 'auto_rejected'):
            return False, a  # 幂等：已决不再改
        a['status'] = 'approved' if action == 'approve' else 'rejected'
        a['reason'] = reason or a['reason']
        a['resolved_ts'] = time.time()
        a['cond'].notify_all()
    run = get_run(a['run_id'])
    if run:
        _emit(run, 'approval_resolved', {'req_id': req_id, 'action': a['status'],
                                         'tool': a['tool'], 'reason': a['reason']})
    return True, a


_APPROVAL_KEEP_MAX = 200  # 【fix2#195】终态审批记录保留上限（防 _APPROVALS 只增不清涨爆内存）


def _prune_approvals_locked():
    """【fix2#195 2026-12-04 charlie】锁内调用：终态审批按 resolved_ts 只保留最近 N 条。
    原实现 _APPROVALS 只增不清（仅内存 dict），长跑进程每次审批/超时都累积，
    数月不重启即内存泄漏 + list_approvals 越扫越慢。"""
    if len(_APPROVALS) <= _APPROVAL_KEEP_MAX:
        return
    _terminal = sorted(
        (v.get('resolved_ts') or 0, k) for k, v in _APPROVALS.items()
        if v.get('status') in ('approved', 'rejected', 'auto_rejected'))
    _excess = len(_terminal) - _APPROVAL_KEEP_MAX
    for _, k in _terminal[:_excess]:
        _APPROVALS.pop(k, None)


def list_approvals(status=None):
    with _APPROVAL_LOCK:
        _prune_approvals_locked()  # 【fix2#195】管理查询时顺带清理，防字典无限增长
        items = [dict(v) for v in _APPROVALS.values()]
    if status:
        items = [a for a in items if a['status'] == status]
    items.sort(key=lambda a: -a['ts'])
    for a in items:
        a.pop('cond', None)
        # 【票据强化 2026-12-06 bravo】列表脱敏：args 原文不出管理查询接口
        # （活票据可在票据模块 peek 到 args_hash；此处摘除明文防枚举泄露）
        if _ticket_mod is not None:
            try:
                _tk = _ticket_mod.peek(a.get('req_id'))
                if _tk is not None:
                    a['ticket'] = _tk.get('ticket')
                    a['ticket_expires_at'] = _tk.get('expires_at')
            except Exception:
                _log.warning('票据探视失败（列表脱敏跳过）req=%s',
                             str(a.get('req_id'))[:40], exc_info=True)
        if 'args' in a:
            a['args_len'] = len(a.get('args') or '')
            a.pop('args', None)
    return items


def request_approval(run, tool_call, ctx):
    """阻塞等待单条工具调用的审批。返回 'approved' | 'rejected'。
    超过 APPROVAL_TIMEOUT 转 queued（继续等并通知前端），硬超时自动拒绝。"""
    name = (tool_call.get('function') or {}).get('name') or ''
    args = (tool_call.get('function') or {}).get('arguments') or ''
    with _APPROVAL_LOCK:
        _APPROVAL_SEQ[0] += 1
        req_id = 'apr_%d_%d' % (_APPROVAL_SEQ[0], int(time.time() * 1000) % 100000)
        a = {'req_id': req_id, 'run_id': run['run_id'], 'tool': name,
             'args': str(args)[:2000], 'status': 'pending', 'reason': '',
             'ts': time.time(), 'resolved_ts': None, 'cond': threading.Condition()}
        _APPROVALS[req_id] = a
    # 【票据强化 2026-12-06 bravo】签发一次性凭证票据（绑定 run/tool/args_hash/session）；
    # 签发失败降级 legacy 无凭证模式（有痕），审批主流程不受影响。
    _tk_ticket = None
    _tk_exp = None
    if _ticket_mod is not None:
        try:
            _tk_ticket, _tk_exp = _ticket_mod.issue(req_id, run['run_id'], name, args)
            a['ticket'] = _tk_ticket
            a['ticket_expires_at'] = _tk_exp
        except Exception:
            _log.warning('审批票据签发失败 req=%s（降级 legacy 无凭证）',
                         str(req_id)[:40], exc_info=True)
    _emit(run, 'approval_request', {'req_id': req_id, 'tool': name,
                                    'args': a['args'],
                                    **({'ticket': _tk_ticket,
                                        'expires_at': _tk_exp} if _tk_ticket else {})})
    start = time.time()
    queued = False
    with a['cond']:
        while a['status'] == 'pending':
            waited = time.time() - start
            if waited >= APPROVAL_HARD_TIMEOUT:
                a['status'] = 'auto_rejected'
                a['reason'] = 'hard timeout %ss' % APPROVAL_HARD_TIMEOUT
                a['resolved_ts'] = time.time()
                break
            if not queued and waited >= APPROVAL_TIMEOUT:
                queued = True
                a['status'] = 'queued'
                a['cond'].notify_all()
                break  # 跳出条件等待，转轮询阶段（cond 不再被 notify 唤醒之外的场景阻塞）
            a['cond'].wait(timeout=1.0)
        # queued 状态：继续轮询等待人工决议（不再限时转别的状态，硬超时兜底）
        if a['status'] == 'queued':
            while a['status'] == 'queued':
                if time.time() - start >= APPROVAL_HARD_TIMEOUT:
                    a['status'] = 'auto_rejected'
                    a['reason'] = 'hard timeout %ss' % APPROVAL_HARD_TIMEOUT
                    a['resolved_ts'] = time.time()
                    break
                a['cond'].wait(timeout=1.0)
    final = a['status']
    if final in ('auto_rejected',):
        _emit(run, 'approval_resolved', {'req_id': req_id, 'action': final,
                                         'tool': name, 'reason': a['reason']})
    _emit(run, 'approval_gate', {'req_id': req_id, 'tool': name, 'decision': final})
    return 'approved' if final in ('approved',) else 'rejected'


def _approval_engine(base_engine_mod):
    """给生产引擎包一层审批闸门：白名单工具直接放行，其余逐条 request_approval。
    被拒/自动拒的工具不送底层引擎，由包装层回填拒绝性 tool 结果。"""
    class _Gated:
        @staticmethod
        def execute_tool_calls(tool_calls, ctx, **kw):
            calls = list(tool_calls or [])
            run = get_run((ctx or {}).get('_run_id'))
            whitelist = set((ctx or {}).get('_approval_whitelist') or [])
            allowed, denied = [], []
            for tc in calls:
                name = (tc.get('function') or {}).get('name') or ''
                if name in whitelist:
                    # 【审批作用域扩展 alpha 2026-12-06（组8c70任务令第4项）】白名单不再是免死金牌：
                    # risk∈{high,critical} 的工具即使命中白名单也强制走票据审批闭环
                    # （request_approval 内部自动签发/消费 approval_ticket，与人工决议同链路）。
                    # 语义分层：registry 查询链路异常 → fail-closed 转审批；
                    # 注册表查无此工具（正常返回 None，AST 扫描覆盖面所致）→ 尊重白名单放行；
                    # ZF_APPROVAL_SCOPE_GATE=0 一键回退 v2.1 行为（降级安全）。
                    if _ticket_mod is not None and os.environ.get(
                            'ZF_APPROVAL_SCOPE_GATE', '1').strip().lower() not in (
                            '0', 'false', 'no', 'off'):
                        _miss = False
                        try:
                            from tool_registry_meta import get_registry as _tgr
                            _meta = _tgr().get(name)
                        except Exception:
                            _meta = None
                            _miss = True  # 查询链路坏了：未知风险按高危处理，fail-closed
                            _log.warning('审批作用域闸门查询失败 tool=%s（fail-closed 转审批）',
                                         name, exc_info=True)
                        # 【C1×L7 堵暗门 bravo 2026-12-06（第1组任务令，与 alpha 定稿共识）】
                        # 真·无声明（查无记录且非 BUILTIN_META 派生）放行时留痕：warn 审计计数，
                        # 达阈值（ZF_UNANNOTATED_WARN_LIMIT，默认20）发 loop_warning 倒逼补声明
                        # ——只审计不拦，防高频只读工具被误弹进审批队列。
                        if (not _miss) and _meta is not None and _meta.get('derived'):
                            try:
                                from tool_registry_meta import note_unannotated_use as _nuu
                                _n, _hit = _nuu(name)
                                if _hit:
                                    _log.warning(
                                        '[声明率棘轮] 未声明工具 %s 已直通 %d 次（达阈值），'
                                        '请补 TOOL_META 声明', name, _n)
                                    _emit(run, 'loop_warning', {
                                        'why': 'unannotated_tool_passthrough',
                                        'tool': name, 'count': _n,
                                        'limit': _UNANNOTATED_WARN_LIMIT_REF()})
                            except Exception:
                                pass  # 审计计数失败不影响放行（降级安全，有 _log 可查）
                        if _miss or (_meta is not None and
                                     _meta.get('risk') in ('high', 'critical')):
                            dec = (request_approval(run, tc, ctx)
                                   if run is not None else 'rejected')
                            (allowed if dec == 'approved' else denied).append(tc)
                            continue
                    allowed.append(tc)
                    continue
                if run is not None:
                    dec = request_approval(run, tc, ctx)
                else:
                    dec = 'rejected'  # 无 run 上下文（不可能路径），保守拒绝
                (allowed if dec == 'approved' else denied).append(tc)
            # 【D3·PreToolUse hooks 2026-12-06 bravo】挂点已迁至主循环统一层（L~866 必经汇合点，
            # 覆盖包装闸/直连全路径）——闸内不重复接钩子（ctx['_zf_hooks_done'] 防双跑标记在
            # 主循环层设置）。本闸保留审批语义原样。
            results = []
            cancelled = []  # [P0·工具级取消 charlie 2026-12-05] stop 后未执行的调用
            # 【D3 修复·NameError alpha 2026-12-06（bravo 行为探针实测定位）】钩子挂点已迁
            # 主循环统一层（L~898，_hook_denied 初始化已在 if 之前）——闸内不产生该数据，
            # 下方消费循环为防御性保留（恒空空转）；但本方法作用域内必须显式初始化，
            # 否则 hooks_runtime 缺席环境（裸导入/单测/行为探针）每批工具执行必崩 NameError。
            _hook_denied = []
            if allowed:
                # [P1#50 2026-12-04] mega 工具执行接线：底层引擎无 archive_search/archive_load
                # 执行器（is_mega_tool/execute 全服务零调用点），模型调用即断链。此处剥离 mega
                # 工具本地派发 mega_task.tools.execute(session_id, name, args)，其余照旧走底层。
                mega_calls, reg_calls = [], []
                for tc in allowed:
                    _name = (tc.get('function') or {}).get('name') or ''
                    try:
                        from engines.common.mega_task import tools as _mt
                        _is_mega = _mt.is_mega_tool(_name)
                    except Exception:
                        _is_mega = False  # [bare_except] mega 包缺失时退回底层引擎原语义
                    (mega_calls if _is_mega else reg_calls).append(tc)
                for tc in mega_calls:
                    # [P0·工具级取消] 工具间检查 stop_flag：停止请求即刻生效于本批次
                    # 后续工具，不再等下一轮模型调用边界（对标 Claude Code 中断粒度）。
                    if run is not None and run.get('stop_flag'):
                        cancelled.append(tc)
                        continue
                    try:
                        from engines.common.mega_task import router as _mr
                        from engines.common.mega_task import tools as _mt
                        _sid = _mr._session_of(ctx or {}, None)
                        _fn = tc.get('function') or {}
                        try:
                            _args = json.loads(_fn.get('arguments') or '{}')
                        except Exception:
                            _args = {}  # [bare_except] 参数坏 JSON 按空参执行，工具自身会报缺参
                        _out = _mt.execute(_sid, _fn.get('name') or '', _args)
                        results.append({'tool_call_id': tc.get('id'), '_ok': True,
                                        'content': str(_out)})
                    except Exception as _me:
                        results.append({'tool_call_id': tc.get('id'), '_ok': False,
                                        'content': '[mega] 工具执行失败: %s' % _me})
                # [P0·工具级取消] reg 批前拦截：stop 已置位则整批不执行
                _stop_now = run is not None and run.get('stop_flag')
                if reg_calls and not _stop_now:
                    try:
                        results.extend(base_engine_mod.execute_tool_calls(reg_calls, ctx, **kw) or [])
                    except TypeError:
                        results.extend(base_engine_mod.execute_tool_calls(reg_calls, ctx) or [])
                elif reg_calls:
                    cancelled.extend(reg_calls)
            # [P0·工具级取消] 被取消调用补协议安全占位结果（每个 tool_call_id 必有回应）
            for tc in cancelled:
                _cn = ((tc.get('function') or {}).get('name') or '')
                results.append({'tool_call_id': tc.get('id'), '_ok': False,
                                'content': '[已取消] 收到停止请求，本工具未执行（tool-level cancel）'})
                if run is not None:
                    try:
                        _emit(run, 'tool_cancelled', {'tool': _cn,
                                                      'tool_call_id': tc.get('id')})
                    except Exception:
                        pass  # [bare_except] 事件留痕失败不影响取消语义
            # 【D3·hooks 2026-12-06 bravo（第4组任务令 D3）】钩子拦截的调用回填专属拦截文案
            # （区别于审批拒绝，携带钩子 reason，模型可据此调整策略）
            for _hdtc in _hook_denied:
                results.append({'tool_call_id': (_hdtc.get('tc') or {}).get('id'), '_ok': False,
                                'content': ('[hooks PreToolUse 拦截] '
                                            + (_hdtc.get('reason') or ''))[:800]})
            by_id = {r.get('tool_call_id'): r for r in results if isinstance(r, dict)}
            for tc in denied:
                results.append({'tool_call_id': tc.get('id'), '_ok': False,
                                'content': '[审批拒绝] 该工具调用未获批准（approval gate）'})
            # 保序回原顺序
            out = []
            for tc in calls:
                out.append(by_id.get(tc.get('id')) or
                           {'tool_call_id': tc.get('id'), '_ok': False,
                            'content': '[审批拒绝] 该工具调用未获批准（approval gate）'})
            return out
    return _Gated


def get_production_engine():
    """阶段C生产引擎：codex_style 引擎 + 审批闸门。导入失败退拒绝性占位。"""
    try:
        from engines.codex_style import engine as base
        return _approval_engine(base)
    except ImportError:
        _log.debug('codex_style 未注册/已移除，回退朱峰内核', exc_info=True)  # [20261129 引擎精简] 回退 zf_core；[bare_except] 有痕豁免
    # 引擎精简后生产引擎回退：zf_core（朱峰内核）+ 审批闸门，语义不变
    try:
        from engines.zf_core import engine as base
        return _approval_engine(base)
    except Exception:
        class _Placeholder:
            @staticmethod
            def execute_tool_calls(tool_calls, ctx):
                return [{'tool_call_id': tc.get('id'), '_ok': False,
                         'content': 'loop_s: 生产引擎导入失败，调用被拒绝'}
                        for tc in (tool_calls or [])]
        return _Placeholder


def _dry_engine():
    class _E:
        calls = []
        @staticmethod
        def execute_tool_calls(tool_calls, ctx):
            _E.calls.append(tool_calls)
            return [{'tool_call_id': tc.get('id'), 'content': 'TOOL_OK', '_ok': True}
                    for tc in tool_calls]
    return _E


def dry_model_call_factory(script):
    """script: 逐轮响应列表，用尽后返回纯文本终态。"""
    it = {'i': 0}

    def _call(messages, ctx):
        i = it['i']; it['i'] += 1
        if i < len(script):
            return script[i]
        return {'choices': [{'message': {'role': 'assistant',
                                         'content': 'DRY_RUN_FINAL'}}]}
    return _call


# ---------------- 会话意图级执行档（组gz01 alpha 2026-12-06） ----------------
# 对标 Codex CLI execution policy（read-only / workspace-write / full-access）与
# Claude Code permission modes（plan 模式禁一切写）：会话启动时按「意图档」收敛
# 本次运行的审批白名单，与工具档风险拦截（_approval_engine 内 risk 判定）双闸并联：
#   plan  : 只读侦察——写类工具一律转审批（白名单外全部进审批闸）；
#   build : 只读 + 项目内可回滚写（write/replace/move/清单/计划），其余按风险判；
#   full  : 默认白名单（纯读直通），其余全交工具档按 risk 判定（= 历史默认行为）。
# 入口：POST /api/loop_s/start body.exec_tier（mixin_loop_s 接线）；缺省 = full，
# 向后兼容。未知档位 fail-closed：session_tier_whitelist raise，mixin catch 后
# 按 full 降级 + warn 审计，绝不静默放行。
SESSION_EXEC_TIERS = ('plan', 'build', 'full')
_TIER_READ_TOOLS = ['read_file', 'read_lines', 'search_in_files', 'find_files',
                    'file_info', 'tree_dir', 'list_dir']
_TIER_WRITE_TOOLS = ['write_file', 'replace_text', 'move_file', 'task_list',
                     'long_plan', 'plan_batch']
SESSION_TIER_WHITELISTS = {
    'plan': list(_TIER_READ_TOOLS),
    'build': list(_TIER_READ_TOOLS) + list(_TIER_WRITE_TOOLS),
    'full': list(_TIER_READ_TOOLS),
}


def session_tier_whitelist(tier):
    """会话意图档 → 本次运行的审批白名单（纯函数，mixin 与测试共用同一真源）。
    未知档位 raise（fail-loud）；调用方 catch 后按 full 降级并落 warn 审计。
    注（gz01 alpha 2026-12-06 分歧收敛）：白名单命中分支拦截线维持 high/critical
    （未声明 None→派生 medium 放行），build 档写直通由「档位白名单含写工具+派生
    medium+非 high/critical」三件套自然达成，无需额外档位豁免调用点；若未来拦截
    线收紧至 non-low，需在此同步引入档位豁免（build 档 medium 直通语义）。"""
    t = str(tier or '').strip().lower()
    if t not in SESSION_TIER_WHITELISTS:
        raise ValueError('unknown exec_tier: %r (valid: %s)'
                         % (tier, ','.join(SESSION_EXEC_TIERS)))
    return list(SESSION_TIER_WHITELISTS[t])
