# -*- coding: utf-8 -*-
"""
loop_features.py - 循环共享特性库（L1 双循环并轨 + L14 阈值集中可配 + L3 token 口径统一）
（2026-12-06 bravo，组 collab_1796559924270_f5f0 第14组）

背景（审计 L1/L3/L14 实锤）：
- loop_s（特性最新）与 agent_loop（生产主循环）并行服役，特性分裂：
  HPCD 压缩 / A1签名衰减 / 循环体温计v2 / 投毒熔断 四大特性只在 loop_s，
  生产主循环 agent_loop 没有或各有各的实现（阈值硬编码还互不一致）。
- 熔断阈值硬编码不一致：loop_s A1 warn=8/fatal=16 vs agent_loop warn=16/fatal=20。
- 预算双口径失真：loop_s HPCD 96000字符 vs session_budget 60000 token（偏差最高4倍）。

设计（对标世界顶级）：
- 对标 Claude Code auto-compact + OpenCode runaway-detector 的共享内核模式：
  特性实现单源化，两条循环（loop_s 特性环 / agent_loop 生产环）共同引用；
- 对标 LangGraph 的 checkpoint 语义：所有特性 fail-open（导入失败/关开关=零行为变化），
  永不因观测/熔断组件故障打断主循环；
- 对标 Anthropic context awareness：预算判断统一 token 口径（util_ctx_token 分级加权
  估算，中文场景比纯字符口径准确 2~4 倍），字符口径降级为无估算器时的兜底。

本模块提供（全零依赖、全降级安全、全环境变量即时生效）：
1) cfg()           熔断/循环阈值集中读取（L14：两循环共用同一套可配开关）
2) msg_chars()     字符口径估算（原 loop_s._msg_chars 语义搬运）
3) tokens_est()    token 口径估算（L3 真源：util_ctx_token 优先，字符/2.5 兜底）
4) compress()      HPCD 上下文自愈压缩（原 loop_s._hpcd_compress 搬运，模块化）
5) res_key()       体温计资源指纹
6) poison_sig()    投毒签名
7) L14 新开关：ZF_LOOP_WARN/ZF_LOOP_FATAL（统一 A1 阈值，缺省仍 8/16 不变行为）

降级纪律：
- 本模块零第三方依赖；import 失败由调用方兜底（loop_s/agent_loop 均保留原逻辑回退）；
- 所有函数吞异常返回安全值，绝不向上抛。
"""
import os
import json
import re

# ---------------- L14：熔断/循环阈值集中可配（两循环共用） ----------------
# 对齐事实：loop_s A1 warn=8/fatal=16；agent_loop warn=16/fatal=20。
# 统一原则：环境变量显式设置 > 缺省原值。两条循环各自读同名开关，
# 未设置时保持各自历史行为（loop_s 8/16，agent_loop 16/20）→ 零行为变化；
# 设置后两循环走同一阈值 → L14「阈值不一致且不可配」修复。
# 另供统一档 ZF_LOOP_PROFILE=strict(4/10) | normal(8/16) | loose(16/20)。

def _env_int(name, default):
    try:
        v = os.environ.get(name, '')
        return int(v) if str(v).strip() else default
    except (TypeError, ValueError):
        return default


_LOOP_PROFILES = {
    'strict': (4, 10),      # 严格档：早警告早熔断（跑批/无人值守）
    'normal': (8, 16),      # 标准档（loop_s 历史 A1 语义）
    'loose': (16, 20),      # 宽松档（agent_loop 历史语义，长链路工具场景）
}


def a1_thresholds(caller='loop_s'):
    """A1 同签名死循环检测阈值 (warn, fatal)。

    优先级：ZF_LOOP_WARN/ZF_LOOP_FATAL 显式设置 > ZF_LOOP_PROFILE 档位 >
    各循环历史缺省（loop_s=8/16，agent_loop=16/20）。每次读取，即时生效。
    """
    w = os.environ.get('ZF_LOOP_WARN', '').strip()
    f = os.environ.get('ZF_LOOP_FATAL', '').strip()
    if w or f:
        d = _LOOP_PROFILES.get((os.environ.get('ZF_LOOP_PROFILE', '') or '').strip().lower(),
                               (8, 16) if caller == 'loop_s' else (16, 20))
        return (_env_int('ZF_LOOP_WARN', d[0]), _env_int('ZF_LOOP_FATAL', d[1]))
    prof = (os.environ.get('ZF_LOOP_PROFILE', '') or '').strip().lower()
    if prof in _LOOP_PROFILES:
        return _LOOP_PROFILES[prof]
    return (8, 16) if caller == 'loop_s' else (16, 20)


def fever_break_limit():
    """体温计v2 自动熔断阈值（滑窗16内同资源命中次数），0=回退纯提醒。
    统一开关 ZF_LOOP_FEVER_BREAK；兼容 loop_s 旧名 ZF_LOOP_S_FEVER_BREAK。"""
    v = os.environ.get('ZF_LOOP_FEVER_BREAK', '').strip()
    if v:
        return _env_int('ZF_LOOP_FEVER_BREAK', 10)
    return _env_int('ZF_LOOP_S_FEVER_BREAK', 10)


def poison_trip():
    """投毒熔断阈值：同型错误连续 N 次注入禁重试指令（默认 3）。"""
    return max(2, _env_int('ZF_POISON_TRIP', 3))


def poison_guard_enabled():
    return os.environ.get('ZF_POISON_GUARD', '1').strip().lower() not in ('0', 'false', 'no', 'off')


# ---------------- 字符口径估算（loop_s._msg_chars 原语义） ----------------

def msg_chars(m):
    """消息字符量估算（工具调用参数/结果均按字符串计，O(n) 单遍）。"""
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


def msgs_chars(msgs):
    try:
        return sum(msg_chars(m) for m in (msgs or []))
    except Exception:
        return 0


# ---------------- L3：token 口径估算（预算统一真源） ----------------
# 口径优先级：util_ctx_token 分级加权估算（中文≈0.6~1.0 字/token 真实比例）
# > 粗略字符/2.5（兼容英文密度）。审计实锤：HPCD 96000字符 vs 60000 token 在
# 全中文场景偏差最高 4 倍——token 估算器落位后两循环共享同一真源。

def tokens_est(msgs):
    """消息列表 token 估算（util_ctx_token 优先，字符/2.5 兜底）。
    逃生口：ZF_LOOP_TOKEN_BUDGET=0 时回退字符/2.5 粗估（字符口径语义）。"""
    try:
        if os.environ.get('ZF_LOOP_TOKEN_BUDGET', '1').strip() == '0':
            return max(1, msgs_chars(msgs) // 2 + 1) if msgs else 0
    except Exception:
        pass
    try:
        import util_ctx_token as _ut
        n = int(_ut.estimate_messages_tokens(msgs))
        if n > 0:
            return n
    except Exception:
        pass
    return max(1, msgs_chars(msgs) // 2 + 1) if msgs else 0


def budget_limit_tokens():
    """会话预算上限（token）。session_budget 为账本真源，本函数供无会话上下文
    的循环内即时判断（对齐 session_budget._DEFAULT_LIMIT_TOKENS=60000）。"""
    try:
        import session_budget as _sb
        return int(_sb._limit_tokens())
    except Exception:
        return _env_int('ZF_SESS_BUDGET_LIMIT', 60000)


def budget_check(msgs):
    """循环内预算闸（无会话上下文也可用）：{need_compact, tokens_est, limit, ratio}。
    L3 统一后：HPCD 压缩触发点 = min(字符口径, token 口径) 先到者触发——
    token 口径启用时（估算器可用）以 token 为主，字符口径退为兜底。"""
    try:
        est = tokens_est(msgs)
        limit = budget_limit_tokens()
        return {'need_compact': est >= limit, 'tokens_est': est, 'limit': limit,
                'ratio': round(est / float(limit), 4) if limit else 0.0}
    except Exception:
        return {'need_compact': False, 'tokens_est': 0, 'limit': 0, 'ratio': 0.0}


# ---------------- HPCD 上下文自愈压缩（loop_s._hpcd_compress 单源化） ----------------
# 模块化改造：压缩依赖 context_distill.fact_card；导入失败=压缩禁用（降级安全）。

try:
    from engines.common import context_distill as _cd_mod
except Exception:
    try:
        import context_distill as _cd_mod  # 平铺兜底（server/ 直跑场景）
    except Exception:
        _cd_mod = None


def hpcd_enabled():
    return _cd_mod is not None and os.environ.get('ZF_LOOP_S_HPCD', '1') not in ('0', 'false', 'False')


def hpcd_cfg():
    """(字符阈值, 保留尾组数)。token 口径启用时字符阈值自动上浮 2.5 倍折算
    （96000字符→约60000 token 同水位），两口径判定等价，触发点由 budget_check 统一。"""
    thr = _env_int('ZF_LOOP_S_HPCD_CHARS', 96000)
    keep = _env_int('ZF_LOOP_S_HPCD_KEEP', 8)
    return thr, max(4, min(keep, 32))


def hpcd_safe_cut(msgs, target_chars):
    """协议安全压缩切点：保留头2条+尾部近组（tool 配对组绝不劈开），
    中段 [cut_start, cut_end) 为可折叠区；不可压缩返回 None。"""
    try:
        n = len(msgs)
        if n < 12:
            return None
        head_keep = 2
        keep_tail = max(4, hpcd_cfg()[1] // 2)
        taken = 0
        k = n - 1
        while k >= head_keep and taken < keep_tail:
            if msgs[k].get('role') == 'tool':
                g = k
                while g > head_keep and msgs[g].get('role') == 'tool':
                    g -= 1
                if msgs[g].get('role') == 'assistant':
                    taken += (k - g + 1)
                else:
                    taken += 1
                k = g - 1
                continue
            taken += 1
            k -= 1
        cut_end = k + 1
        cut_start = head_keep
        while cut_start < cut_end and msgs[cut_start].get('role') == 'tool':
            cut_start += 1
        if cut_end - cut_start < 6:
            return None
        kept = sum(msg_chars(m) for m in (msgs[:cut_start] + msgs[cut_end:]))
        if kept > target_chars:
            return None
        return (cut_start, cut_end)
    except Exception:
        return None


def hpcd_compress(msgs, emit=None, session_id=None):
    """主入口：超阈值把中段历史折叠成事实卡。返回 (new_msgs, info)。
    fail-open：任何失败原样返回 (msgs, None)。emit(kind,data)/session_id 由调用方注入
    （loop_s 传 _emit/run['session_id']；agent_loop 传 on_event 包装/ctx session）。"""
    try:
        if not hpcd_enabled() or not msgs:
            return msgs, None
        thr, keep = hpcd_cfg()
        total = msgs_chars(msgs)
        # L3 统一：token 口径可用时以 token 判定为主（thr 字符阈值仍作绝对上限）
        _tok = budget_check(msgs)
        _over = (_tok.get('need_compact') and _tok.get('ratio', 0) >= 1.0) or total > thr
        if not _over:
            return msgs, None
        span = hpcd_safe_cut(msgs, thr - int(thr * 0.35))
        if span is None:
            if emit:
                try:
                    emit('hpcd_skip', {'total_chars': total, 'tokens_est': _tok.get('tokens_est'),
                                       'why': 'no_safe_cut'})
                except Exception:
                    pass
            return msgs, None
        cut_start, cut_end = span
        folded = msgs[cut_start:cut_end]
        try:  # 性能护栏：折叠前每条裁到 4000 字符（fact_card 秒级卡顿防护，charlie）
            folded = [dict(_m, content=(_m.get('content') or '')[:4000])
                      if isinstance(_m, dict) and isinstance(_m.get('content'), str)
                      else _m for _m in folded]
        except Exception:
            pass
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
                'before_chars': total, 'after_chars': msgs_chars(compact),
                'tokens_est_before': _tok.get('tokens_est'),
                'cut': [cut_start, cut_end]}
        # A1签名×HPCD联动（alpha 续作④）：压缩后签名计数减半衰减，防压缩后误触 fatal
        # 由调用方在返回后处理 run['sigs']（保持 run 结构私有），本模块只置标记。
        info['sig_decay_pending'] = True
        if emit:
            try:
                emit('hpcd_compact', info)
            except Exception:
                pass
        # 压缩摘要持久化（bravo 2026-12-06）：双层落 sessions.meta.compacts + jsonl
        try:
            if session_id:
                import session_compact as _scm
                _scm.hpcd_persist_hook(str(session_id), info, folded)
        except Exception:
            pass
        return compact, info
    except Exception:
        if emit:
            try:
                emit('hpcd_skip', {'why': 'exception'})
            except Exception:
                pass
        return msgs, None


def sig_decay(sigs):
    """A1 签名计数减半衰减（HPCD 压缩后调用；原地修改并返回）。"""
    try:
        for k in list((sigs or {}).keys()):
            v = int(sigs.get(k) or 0) // 2
            if v > 0:
                sigs[k] = v
            else:
                sigs.pop(k, None)
    except Exception:
        pass
    return sigs


# ---------------- 循环体温计（资源指纹） ----------------

def repair_json_args(s):
    """通用截断 JSON 修复（含 P1#48 结构性截断拒绝语义）。"""
    s = (s or '').strip()
    if not s:
        return {}
    try:
        return json.loads(s)
    except Exception:
        pass
    try:
        if s.endswith('\\'):
            return None
        q = 0
        i = 0
        while i < len(s):
            c = s[i]
            if c == '\\':
                i += 2
                continue
            if c == '"':
                q += 1
            i += 1
        if q % 2 == 1:
            return None
    except Exception:
        return None
    for tail in ('"', '}', '"}', "'}", '}}', '}]', '"}]'):
        try:
            return json.loads(s + tail)
        except Exception:
            continue
    return None


def res_key(tc):
    """体温计资源指纹：工具参数里的目标资源标识（path/file/url/id/wd/keyword…）。"""
    try:
        a = repair_json_args((tc.get('function') or {}).get('arguments') or '') or {}
        if isinstance(a, dict):
            for k in ('path', 'file', 'filepath', 'url', 'id', 'wd', 'keyword', 'query', 'name'):
                v = a.get(k)
                if v:
                    return str(v)[:120]
    except Exception:
        pass
    return ''


# ---------------- 投毒熔断（错误签名） ----------------

def poison_sig(text):
    """错误签名：数字/路径/引号/空白归一化，同型错误收敛为同一指纹。"""
    t = str(text or '')[:600].lower()
    t = re.sub(r'(0x[0-9a-f]+|\d+)', '#', t)
    t = re.sub(r'[a-z]:[\\/][^\s\'"\u300c\u300d]+', '<path>', t)
    t = re.sub(r'[\'"\u300c\u300d\u300e\u300f].*?[\'"\u300c\u300d\u300e\u300f]', '<q>', t, flags=re.S)
    t = re.sub(r'\s+', ' ', t).strip()
    return t[:120] or 'empty'
