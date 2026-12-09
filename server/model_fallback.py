#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
model_fallback.py — 智能体核心循环·模型降级链（攻坚组 bb89 P1，alpha 2026-12-05）

【对标差距】世界级智能体循环（Claude Code / DeepResearch 类）在主模型不可用时
不会让整条 run 直接 error 终局，而是按优先级自动降级到备用模型继续任务。
本系统 loop_s 的 _call_with_retry（A12）只做「同一 URL 同一模型」指数退避 3 次
（最长 7 秒），遇到主模型限流/宕机/网络断即整 run 报错丢弃。本模块把
dispatch_swarm 已生产验证的「仲裁备用模型」思路抽成独立可复用模块，供
loop_s（及未来其他宿主循环）一行接线。

【设计】
- 纯标准库（urllib），与 agent_registry 同级约束：不碰 server 启动 import 链，
  宿主函数内延迟 import 接线，热更新即可生效。
- 三档错误分类（classify_error）：
    fatal          400/401/402/403（请求坏/权限坏/余额尽，换模型无意义）
    retryable_same 429/500/502/503/504 瞬时故障（同模型退避重试，读
                   Retry-After 头，节奏 1s/2s/4s，尊重服务器节流指令）
    try_fallback   其余 HTTP 码 / URLError 网络断 / 同模型重试耗尽
- 备用序列仲裁（fallback_model_names）：复用 dispatch_swarm._fallback_models
  同款过滤（enabled+language+排除当前+排除向量化/语音/视频/识图/生图/视觉），
  读 model_config.load_models_config(include_key=True) 解析 url/key，不自行拼密钥。
- 每 run 记忆降级状态（getter）：降级成功后宿主可固定走已验证可用的备用模型，
  避免每轮都在死模型上浪费重试时间。
- 全程透明：宿主经 ctx['_emit'](kind, data) 注入发射器（未注入则静默）；
  事件 fallback_started / fallback_switched / fallback_exhausted；
  同时写 server/logs/fallback_events.jsonl 观测日志（log_rotate 有界追加）。
- 回退开关 ZF_MODEL_FALLBACK=0 完全关闭（零行为变化）；默认开启。
- 开关 ZF_MODEL_FALLBACK_ONLY=1 时跳过同模型重试直接进降级链（激进模式，可选）。
- 【F2 循环体温计 2026-12-05 bravo】滑动窗口自动熔断（Resilience4j 三态对标）：
  每模型维护近 ZF_FB_BREAKER_WINDOW 秒（默认300）调用结果，样本 ≥
  ZF_FB_BREAKER_MIN（默认4）且失败率 ≥ ZF_FB_BREAKER_RATE（默认0.8）→
  熔断（后续调用跳过主模型+同模型重试直入降级链，省 7s+ 退避时间）；
  ZF_FB_BREAKER_COOLDOWN（默认120s）后半开放行一个探测：成功闭合
  （breaker_closed 事件）、失败重新熔断。主/备模型统一进体温计。
  ZF_FB_BREAKER=0 完全关闭（零行为变化）。

【公开接口】
- classify_error(e) -> 'fatal'|'retryable_same'|'try_fallback'
- retry_after_seconds(e, cap=30) -> int|None
- fallback_model_names(cur_name, limit) -> [name,...]
- resolve_model_ctx(name, ctx) -> 新 ctx 副本 | None
- build_model_call(base_call, cur_name) -> (caller(messages, ctx), getter)
"""
import os
import json
import time
import threading
from collections import deque
import urllib.request
import urllib.error

try:
    FB_MAX = max(1, int(os.environ.get('ZF_MODEL_FALLBACK_MAX', '') or 2))
except ValueError:
    FB_MAX = 2

_ENABLED = (os.environ.get('ZF_MODEL_FALLBACK', '1').strip()
            not in ('0', 'false', 'no'))
_ONLY_FALLBACK = (os.environ.get('ZF_MODEL_FALLBACK_ONLY', '').strip()
                  in ('1', 'true', 'yes'))

_RETRYABLE_CODES = {429, 500, 502, 503, 504}
_FATAL_CODES = {400, 401, 402, 403}

# =======【F2 循环体温计·自动熔断（bravo 2026-12-05，lp-20261205-205952 步骤5）=======
# 滑动窗口失败率超阈值 → 自动熔断：后续调用跳过主模型+同模型重试，直入降级链；
# 冷却到期后半开（放行一个探测），探测成功恢复闭合、失败重新熔断。
# 对标 Resilience4j/CircuitBreaker（open/half-open/closed 三态）。
# 开关 ZF_FB_BREAKER=0 关闭（默认开）；各阈值可用环境变量覆盖。
def _env_int(name, dflt):
    try:
        return max(1, int(os.environ.get(name, '') or dflt))
    except ValueError:
        return dflt


def _env_float(name, dflt):
    try:
        return float(os.environ.get(name, '') or dflt)
    except ValueError:
        return dflt


_BREAKER_ON = (os.environ.get('ZF_FB_BREAKER', '1').strip()
               not in ('0', 'false', 'no'))
_BREAKER_WIN = _env_int('ZF_FB_BREAKER_WINDOW', 300)          # 滑窗时长（秒）
_BREAKER_MIN = _env_int('ZF_FB_BREAKER_MIN', 4)               # 熔断最小样本数
_BREAKER_RATE = _env_float('ZF_FB_BREAKER_RATE', 0.8)         # 失败率阈值
_BREAKER_COOLDOWN = _env_int('ZF_FB_BREAKER_COOLDOWN', 120)   # 熔断冷却秒（后半开）
_brk_lock = threading.Lock()
_brk = {}   # model -> {'win': deque[(ts, ok)], 'opened_at': float|None, 'probe': bool}


def _breaker_state(model, now=None):
    """查熔断状态：closed / open / half_open（open 到期自动转 half_open 放行探测）。
    带锁读；不抛、不落盘。"""
    if not _BREAKER_ON:
        return 'closed'
    now = now if now is not None else time.time()
    with _brk_lock:
        st = _brk.get(model)
        if not st:
            return 'closed'
        opened = st.get('opened_at')
        if opened is None:
            return 'closed'
        if now - opened >= _BREAKER_COOLDOWN:
            st['probe'] = True          # 半开：放行探测调用
            return 'half_open'
        return 'open'


def _breaker_record(model, ok, now=None):
    """记录一次模型调用结果，维护滑窗并做三态迁移。
    返回 (state_after, info|None)；info 非空表示发生状态迁移（调用方应落观测日志）。"""
    if not _BREAKER_ON:
        return ('closed', None)
    now = now if now is not None else time.time()
    with _brk_lock:
        st = _brk.setdefault(model, {'win': deque(), 'opened_at': None, 'probe': False})
        win = st['win']
        win.append((now, bool(ok)))
        while win and (now - win[0][0]) > _BREAKER_WIN:
            win.popleft()
        opened = st.get('opened_at')
        if ok:
            if st.get('probe') and opened is not None:
                # 半开探测成功 → 恢复闭合
                st['opened_at'] = None
                st['probe'] = False
                win.clear()
                return ('closed', {'ev': 'breaker_closed',
                                   'detail': 'half-open probe ok, circuit closed'})
            return ('closed', None)
        # 失败分支
        if opened is not None:
            if st.get('probe'):
                # 半开探测失败 → 重新熔断
                st['opened_at'] = now
                st['probe'] = False
                return ('open', {'ev': 'breaker_open',
                                 'detail': 'half-open probe failed, re-open %ds' % _BREAKER_COOLDOWN})
            return ('open', None)       # 已熔断期间的失败（不该发生，防御）
        if len(win) >= _BREAKER_MIN:
            fails = sum(1 for _, o in win if not o)
            if fails / len(win) >= _BREAKER_RATE:
                st['opened_at'] = now
                st['probe'] = False
                return ('open', {'ev': 'breaker_open',
                                 'detail': 'fail rate %d/%d >= %s in %ds window, cooldown %ds'
                                           % (fails, len(win), _BREAKER_RATE, _BREAKER_WIN,
                                              _BREAKER_COOLDOWN)})
        return ('closed', None)
# ======= F2 结束 =======


def classify_error(e):
    """把模型调用异常分为三档。纯函数、零副作用、不抛。"""
    if isinstance(e, urllib.error.HTTPError):
        code = int(getattr(e, 'code', 0) or 0)
        if code in _FATAL_CODES:
            return 'fatal'
        if code in _RETRYABLE_CODES:
            return 'retryable_same'
        return 'try_fallback'          # 404/408/409/413/422 及未知码：换模型试
    if isinstance(e, urllib.error.URLError):
        return 'try_fallback'          # DNS/拒连/超时：网络层故障可换渠道
    return 'fatal'                     # 其余（协议坏等）保守终局


def retry_after_seconds(e, cap=30):
    """读 Retry-After 头（秒）；无/非法返回 None；上限 cap 防恶意长等。"""
    try:
        h = getattr(e, 'headers', None)
        raw = h.get('Retry-After') if h is not None and hasattr(h, 'get') else None
        if raw is None:
            return None
        return max(0, min(cap, int(str(raw).strip())))
    except (ValueError, TypeError, AttributeError):
        return None


def _load_models():
    try:
        import model_config as mc
        return (mc.load_models_config(include_key=True) or {}).get('list', []) or []
    except Exception:
        return []


_FB_HEALTH_ON = (os.environ.get('ZF_FB_HEALTH_SORT', '1').strip()
                 not in ('0', 'false', 'no'))


def _health_scores():
    """读 fallback_events.jsonl 近 200 条，按模型累计健康分。
    【合并实现 2026-12-05 alpha+charlie】行解析兼容两种格式：
    - JSON 行（alpha v2 _log_event / agent_loop 落盘同字段 ts/event/model/detail）
    - 旧文本行 "MM-DD HH:MM:SS <event> model=<name> detail=..."
    计分权重（charlie v2）：fallback_switched/fallback_ok=+2（降级成功实锤）/
    fallback_next=-1（该备用也挂）/ fallback_fatal=-2（fatal 通常配置坏）。
    读失败返回 {}（零影响）。"""
    if not _FB_HEALTH_ON:
        return {}
    try:
        path = os.environ.get('ZF_FALLBACK_LOG') or os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            'logs', 'fallback_events.jsonl')
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            lines = f.readlines()[-200:]
        score = {}
        for ln in lines:
            ln = ln.strip()
            if not ln:
                continue
            ev, name = '', ''
            # 优先 JSON 行（机读标准格式）
            if ln.startswith('{'):
                try:
                    r = json.loads(ln)
                    if isinstance(r, dict):
                        ev = str(r.get('event') or '')
                        name = str(r.get('model') or '')
                except Exception:
                    ev = name = ''
            if not name:  # 旧文本行兼容
                if 'model=' not in ln:
                    continue
                try:
                    head = ln.split('model=', 1)[1]
                    name = head.split(' ', 1)[0].strip()
                except Exception:
                    continue
                ev = ln.split()[2] if len(ln.split()) >= 3 else ''
            if not name:
                continue
            if ev in ('fallback_switched', 'fallback_ok'):
                score[name] = score.get(name, 0) + 2
            elif ev == 'fallback_next':
                score[name] = score.get(name, 0) - 1
            elif ev == 'fallback_fatal':
                score[name] = score.get(name, 0) - 2
        return score
    except Exception:
        return {}


def fallback_model_names(cur_name, limit=None):
    """仲裁备用模型序列（同款规则照搬 dispatch_swarm._fallback_models）。
    v2（bb89遗留①，charlie）：序列尾部按健康度动态排序——读
    server/logs/fallback_events.jsonl 近 200 条事件，按
    成功（fallback_switched）权重正、失败（fallback_next）权重负打分，
    稳定模型优先接管；无观测数据时保持原配置顺序（零行为变化）。
    开关 ZF_FB_HEALTH_SORT=0 回退纯静态序列。"""
    if not _ENABLED:
        return []
    limit = max(1, int(limit or FB_MAX))
    out, seen = [], {cur_name}
    for m in _load_models():
        n = m.get('name')
        if (n and n not in seen and m.get('enabled')
                and m.get('modelType', 'language') == 'language'
                and '向量化' not in n and '语音' not in n and '视频' not in n
                and '识图' not in n and '生图' not in n and '视觉' not in n):
            out.append(n)
            seen.add(n)
    # v2 健康度动态排序：仅对「候选数>limit 需要取舍」或「多模型有分化分数」
    # 时生效；无观测数据时保序（零行为变化）。
    if _FB_HEALTH_ON and len(out) > 1:
        try:
            hs = _health_scores()
            if hs and any(hs.get(x, 0) != 0 for x in out):
                out = sorted(out, key=lambda x: -hs.get(x, 0))
        except Exception:
            pass
    return out[:limit]


def resolve_model_ctx(name, ctx):
    """按模型名从 model_config 解析 url/key，产出可直呼的 ctx 副本。
    关键点：base 可能已含 /chat/completions（历史配置），要剥掉再统一拼，
    与 dispatch_swarm._resolve_model 同口径。解析不出返回 None。"""
    if not name:
        return None
    try:
        m = next((x for x in _load_models()
                  if x.get('name') == name and x.get('enabled')), None)
        if not m:
            return None
        key = m.get('key') or m.get('apiKey') or ''
        base = (m.get('baseUrl') or m.get('baseURL') or m.get('apiUrl')
                or '').rstrip('/')
        if not base:
            return None
        if base.endswith('/chat/completions'):
            base = base[:-len('/chat/completions')]
        nc = dict(ctx or {})
        nc['_target_url'] = base + '/chat/completions'
        headers = dict(ctx.get('_headers') or {})
        if key:
            headers['Authorization'] = 'Bearer %s' % key
        nc['_headers'] = headers
        nc['model'] = m.get('modelId') or name
        nc['_fallback_current'] = name
        nc.pop('_emit', None)          # 备用通道不重复发降级事件
        return nc
    except Exception:
        return None


def _fallback_log_path():
    """观测日志路径：ZF_FALLBACK_LOG 可覆盖（测试隔离用），默认 server/logs/。"""
    p = os.environ.get('ZF_FALLBACK_LOG')
    if p:
        return p
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        'logs', 'fallback_events.jsonl')


def _log_event(event, model, detail='', _path=None):
    """降级观测日志（JSON 行）：server/logs/fallback_events.jsonl（log_rotate 有界追加）。
    【续作①健康度排序 2026-12-05 alpha】由文本行升级为 JSON 行（model_health 可机读）；
    读取端兼容旧文本格式；观测失败绝不影响主流程。"""
    try:
        from log_rotate import append_capped
        rec = {'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'event': event,
               'model': model or '', 'detail': str(detail)[:300]}
        append_capped(_path or _fallback_log_path(),
                      json.dumps(rec, ensure_ascii=False) + '\n')
    except Exception:
        pass


def build_model_call(base_call, cur_name=None):
    """构造带降级链的模型调用器（闭包持有 per-run 状态）。
    base_call(messages, ctx)：宿主原模型调用函数（loop_s.default_model_call
    或注入的测试假模型），降级时复用它做裸调（保持出域闸/超时等宿主语义）。
    返回 (caller, getter)：getter() 返回当前实际使用的模型名。"""
    state = {'model': cur_name or ''}

    def getter():
        return state['model']

    def caller(messages, ctx):
        ctx = ctx or {}
        emit = ctx.get('_emit')
        cur = ctx.get('_fallback_current') or state['model'] or (ctx.get('model') or '')
        bs = _breaker_state(cur)   # 【F2 体温计】closed | open | half_open

        def _fire(kind, data):
            if callable(emit):
                try:
                    emit(kind, data)
                except Exception:
                    pass

        if _ONLY_FALLBACK and state.get('fb_ctx'):
            # 激进模式：已降级过就不再碰主模型
            nc = state['fb_ctx']
            return base_call(messages, nc)

        # 1) 主模型（【F2 体温计】熔断 open 时跳过主模型+同模型重试，直入降级链）
        last_err = None
        level = None
        waits = []
        if bs == 'open':
            e = RuntimeError('breaker open: %s (fail-rate>=%s, window %ds)'
                             % (cur, _BREAKER_RATE, _BREAKER_WIN))
        else:
            try:
                resp = base_call(messages, ctx)
                state['model'] = ctx.get('model') or cur
                _bst, _binfo = _breaker_record(cur, True)
                if _binfo:
                    _log_event(_binfo['ev'], cur, _binfo['detail'])
                return resp
            except Exception as _e:
                last_err = _e
                _breaker_record(cur, False)
            e = last_err
            level = classify_error(e)

            if level == 'fatal':
                _log_event('fallback_fatal', cur, repr(e)[:200])
                raise e

            # 2) 同模型退避重试（retryable_same；节奏 1/2/4s，尊重 Retry-After；
            #    熔断 open 时整个跳过——体温计已判死，别再浪费 7s）
            if level == 'retryable_same' and not _ONLY_FALLBACK:
                for i in range(3):
                    ra = retry_after_seconds(e)
                    w = ra if ra is not None else (2 ** i)
                    waits.append(min(w, 30))
                    time.sleep(min(w, 30))
                    try:
                        resp = base_call(messages, ctx)
                        state['model'] = ctx.get('model') or cur
                        _bst, _binfo = _breaker_record(cur, True)
                        if _binfo:
                            _log_event(_binfo['ev'], cur, _binfo['detail'])
                        return resp
                    except Exception as e2:
                        if classify_error(e2) == 'fatal':
                            _log_event('fallback_fatal', cur, repr(e2)[:200])
                            raise
                        _breaker_record(cur, False)
                        e = e2

        # 3) 降级链：按仲裁序列逐个换备用模型
        _fire('fallback_started', {'model': cur,
                                   'why': ('breaker_open: ' + str(e)[:100]) if bs == 'open'
                                          else str(e)[:120],
                                   'waits': waits})
        names = fallback_model_names(cur)
        last = e
        for fb in names:
            if fb == cur:
                continue
            nc = resolve_model_ctx(fb, ctx)
            if nc is None:
                continue
            _log_event('fallback_switch', fb, 'from=%s why=%s' % (cur, str(e)[:120]))
            try:
                resp = base_call(messages, nc)
                state['model'] = fb
                state['fb_ctx'] = nc
                _log_event('fallback_ok', fb, 'succeeded after switch')  # ①健康度数据源
                _bst, _binfo = _breaker_record(fb, True)   # 【F2】备用模型也进体温计
                if _binfo:
                    _log_event(_binfo['ev'], fb, _binfo['detail'])
                _fire('fallback_switched', {'from': cur, 'to': fb,
                                            'turn_model': fb})
                return resp
            except Exception as e2:
                last = e2
                _log_event('fallback_next', fb, repr(e2)[:200])
                _breaker_record(fb, False)                 # 【F2】备用失败也计窗
                continue               # 该备用也挂（或其配置坏），换下一个

        _fire('fallback_exhausted', {'tried': names, 'why': str(last)[:120]})
        raise last

    return caller, getter


def default_raw(messages, ctx):
    """无宿主时的最小 OpenAI 兼容直连（与 loop_s.default_model_call 同协议，
    含出域闸；仅供独立使用本模块时兜底，正常接线场景宿主传 base_call）。"""
    url = str(ctx.get('_target_url') or '').rstrip('/')
    payload = {'model': ctx.get('model') or 'default', 'messages': messages}
    if ctx.get('temperature') is not None:
        payload['temperature'] = ctx['temperature']
    data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST')
    for k, v in (ctx.get('_headers') or {}).items():
        req.add_header(k, v)
    req.add_header('Content-Type', 'application/json')
    try:
        import util_http as _uh
        _why = _uh.gate(url, actor='model_fallback', channel='llm')
        if _why:
            raise urllib.error.URLError('egress blocked: %s' % _why)
    except urllib.error.URLError:
        raise
    except ImportError:
        pass
    with urllib.request.urlopen(req, timeout=int(ctx.get('_timeout') or 300)) as r:
        return json.loads(r.read().decode('utf-8', 'replace'))
