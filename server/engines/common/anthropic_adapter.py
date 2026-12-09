#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
common/anthropic_adapter.py - Anthropic Messages 协议适配器
（v5.1.3 新增：让用户可为大模型线路选择 Anthropic 协议格式）

背景：
    部分模型服务（Claude 官方、Claude Code 专用中转、部分 GLM 网关等）
    只提供 Anthropic Messages 协议（POST {base}/v1/messages）。
    本适配器把系统内部的 OpenAI Chat Completions 格式
    <-> Anthropic Messages 格式互转，两条链路均接入：
      1) 后端 agent_loop（dual_protocol.call_upstream，非流式）
      2) 前端对话代理（/api/proxy 非流式 + /api/proxy_stream 流式）

设计原则：
    - 纯函数式转换，无状态、无 IO（网络由调用方执行）
    - 输出严格归一化为 OpenAI Chat Completions 格式，下游零改动
    - 任何转换异常都不致命：调用方捕获后回退原有直连逻辑

对外接口：
    is_anthropic_endpoint(url)          -> bool（按 URL 路径判断）
    to_anthropic_request(cc_payload)    -> (url_suffix, anth_payload)
    from_anthropic_response(anth_resp)  -> OpenAI 非流式响应 dict
    anthropic_sse_to_openai_events(raw_line) -> OpenAI 流式 chunk dict | None
    stream_adapter_reset()              -> 流式状态机复位（每次请求前调用）
"""

import json
import os
import re
import threading

from util_log import get_logger

# 【第8组·M1 2026-12-06 alpha】视觉通道公共件（占位文本 / images 规范化 / base64 打包）
from vision_channel import build_placeholder_text, normalize_images, load_image_b64

log = get_logger('anthropic_adapter')
# ============================================================
# 识别：URL 是否指向 Anthropic Messages 端点
# ============================================================

_ANT_PATH_MARKS = ('/v1/messages', '/messages')

def is_anthropic_endpoint(url):
    """按 URL 判断是否 Anthropic 协议端点。
    三种用户填法都支持：
      1) 官方/中转完整端点：https://host/v1/messages
      2) Anthropic 网关根：https://open.bigmodel.cn/api/anthropic（客户端自动拼 /v1/messages）
      3) 任何路径带 /messages 的地址"""
    try:
        u = str(url or '').lower()
    except Exception:
        return False
    if not u:
        return False
    if 'anthropic' in u:          # 网关根地址（GLM 等）
        return True
    from urllib.parse import urlparse
    try:
        path = urlparse(u).path
    except Exception:
        return False
    # 【fix2#204 2026-12-04 charlie】改路径段精确匹配：原 `'/messages' in path` 子串判定
    # 会把 /chat_messages、/get_messages 等偶合路径误判为 Anthropic 端点，错走协议转换
    # → 正常请求被上游 400。
    import re as _re
    return any(_re.search(r'(^|/)' + _re.escape(m) + r'(/|$)', path) for m in _ANT_PATH_MARKS)


# ============================================================
# 请求转换：OpenAI Chat Completions -> Anthropic Messages
# ============================================================

def _cc_content_to_anth(content):
    """OpenAI content（str 或 parts 数组）-> Anthropic content 数组。
    Anthropic 的 system 不能放进 messages，单独由调用方提取。"""
    if content is None:
        return []
    if isinstance(content, str):
        return [{'type': 'text', 'text': content}] if content else []
    parts = []
    if isinstance(content, list):
        for p in content:
            if not isinstance(p, dict):
                continue
            pt = p.get('type')
            if pt == 'text':
                parts.append({'type': 'text', 'text': str(p.get('text') or '')})
            elif pt == 'image_url':
                # data:image/png;base64,xxx -> Anthropic image block
                # 【第8组·M1 2026-12-06 alpha】except:pass 静默吞图修复：解析失败必须
                # log.warn + 模型可见占位文本（模型有权知道有一张图存在但没看到）。
                url = str((p.get('image_url') or {}).get('url') or '')
                if url.startswith('data:'):
                    try:
                        meta, b64 = url.split(',', 1)
                        mime = meta.split(':', 1)[1].split(';', 1)[0] or 'image/png'
                        if mime not in ('image/png', 'image/jpeg', 'image/jpg', 'image/webp', 'image/gif'):
                            raise ValueError('unsupported media_type: %s' % mime)
                        if not b64:
                            raise ValueError('empty base64 payload')
                        parts.append({'type': 'image',
                                      'source': {'type': 'base64',
                                                 'media_type': mime,
                                                 'data': b64}})
                    except Exception as _ie:
                        log.warning('[vision] image_url 解析失败，降级占位文本（原 %s...): %r',
                                    url[:48], _ie)
                        parts.append({'type': 'text',
                                      'text': build_placeholder_text('图片解析失败', str(_ie)[:120])})
                # http 图片 Anthropic 也支持 url source
                elif url.startswith('http'):
                    parts.append({'type': 'image',
                                  'source': {'type': 'url', 'url': url}})
                else:
                    # 既非 data: 也非 http(s) 的空/残缺 image_url——同样不许静默
                    log.warning('[vision] image_url 为空或非法（%r），降级占位文本', url[:48])
                    parts.append({'type': 'text',
                                  'text': build_placeholder_text('image_url 为空或非法', url[:80])})
    return parts


def _cc_tools_to_anth(tools):
    """OpenAI tools -> Anthropic tools（顶层 name/description/input_schema）"""
    out = []
    for t in tools or []:
        if not isinstance(t, dict) or t.get('type') != 'function':
            continue
        fn = t.get('function') or {}
        out.append({
            'name': fn.get('name') or '',
            'description': fn.get('description') or '',
            'input_schema': fn.get('parameters') or {'type': 'object', 'properties': {}},
        })
    return out


def to_anthropic_request(cc_payload, ctx=None):
    """OpenAI Chat Completions payload -> Anthropic Messages payload。
    返回 (anth_payload)。system 消息合并到顶层 system 字段。
    【第8组·M1 2026-12-06 alpha】ctx 可选：agent_loop 视觉闸把 anthropic 线的
    规范化图条目存 ctx['vision_pending_images']（按 tool 消息序对应），本函数
    优先从 ctx 取图挂 tool_result；无 ctx 时回退读消息自带 images 字段。"""
    msgs_in = cc_payload.get('messages') or []
    system_parts = []
    out_msgs = []
    _pend = []
    if isinstance(ctx, dict):
        _pend = list(ctx.get('vision_pending_images') or [])
    _pend_iter = iter(_pend)

    for m in msgs_in:
        if not isinstance(m, dict):
            continue
        role = m.get('role')
        if role == 'system':
            # system -> 顶层 system（数组则展开拼接）
            c = m.get('content')
            if isinstance(c, list):
                for p in c:
                    if isinstance(p, dict) and p.get('type') == 'text':
                        system_parts.append(str(p.get('text') or ''))
            elif c:
                system_parts.append(str(c))
        elif role == 'user':
            out_msgs.append({'role': 'user', 'content': _cc_content_to_anth(m.get('content'))})
        elif role == 'assistant':
            blocks = _cc_content_to_anth(m.get('content'))
            tcs = m.get('tool_calls') or []
            for tc in tcs:
                fn = tc.get('function') or {}
                try:
                    args = json.loads(fn.get('arguments') or '{}')
                except Exception:
                    args = {}
                blocks.append({'type': 'tool_use', 'id': tc.get('id') or ('call_' + str(len(blocks))),
                               'name': fn.get('name') or '', 'input': args})
            if blocks:
                out_msgs.append({'role': 'assistant', 'content': blocks})
        elif role == 'tool':
            # OpenAI tool 结果 -> Anthropic user 消息里的 tool_result block
            # 【第8组·M1 2026-12-06 alpha】images[] 视觉通道：图优先来自
            # ctx['vision_pending_images']（agent_loop 闸按序供给），回退读消息自带
            # images 字段；转官方 tool_result content 混合块（text+image）直达模型。
            _tr_blocks = [{'type': 'text', 'text': str(m.get('content') or '')}]
            _imgs, _img_errs = [], []
            _got_from_ctx = False
            if m.get('tool_call_id'):
                for _pi, _ent in enumerate(list(_pend)):
                    _imgs.append(_ent)
                    _got_from_ctx = True
                    break  # ctx 队列按序逐条消费（每条 tool 消息对齐 pending 队头）
                if _got_from_ctx:
                    _pend = _pend[1:]
            if not _got_from_ctx:
                _imgs, _img_errs = normalize_images(m.get('images'))
            for _ie in _img_errs:
                log.warning('[vision] tool images 解析失败: %s', _ie)
                _tr_blocks.append({'type': 'text',
                                   'text': build_placeholder_text('工具图像解析失败', _ie[:120])})
            for _ent in _imgs:
                if _ent['kind'] == 'url':
                    _tr_blocks.append({'type': 'image',
                                       'source': {'type': 'url', 'url': _ent['url']}})
                else:
                    _b64, _mime, _err = load_image_b64(_ent)
                    if _err:
                        log.warning('[vision] tool 图读取失败: %s', _err)
                        _tr_blocks.append({'type': 'text',
                                           'text': build_placeholder_text('工具图像读取失败', _err[:120])})
                    else:
                        _tr_blocks.append({'type': 'image',
                                           'source': {'type': 'base64',
                                                      'media_type': _mime,
                                                      'data': _b64}})
            out_msgs.append({'role': 'user', 'content': [{
                'type': 'tool_result',
                'tool_use_id': m.get('tool_call_id') or '',
                'content': _tr_blocks,
            }]})

    anth = {
        'model': cc_payload.get('model') or '',
        'messages': out_msgs,
        'max_tokens': int(cc_payload.get('max_tokens') or 8192),
    }
    if system_parts:
        anth['system'] = '\n\n'.join(system_parts)
    if cc_payload.get('temperature') is not None:
        anth['temperature'] = cc_payload['temperature']
    if cc_payload.get('top_p') is not None:
        anth['top_p'] = cc_payload['top_p']
    if cc_payload.get('stop'):
        stop = cc_payload['stop']
        anth['stop_sequences'] = stop if isinstance(stop, list) else [stop]
    tools = _cc_tools_to_anth(cc_payload.get('tools'))
    if tools:
        anth['tools'] = tools

    # ===================== Prompt Cache 断点（v5.4.6） =====================
    # 在 system 尾部 + 最后一个 tool_result 处打 cache_control 断点（≤4 个），
    # 让 Anthropic 前缀缓存命中，长会话重复 system/tools/历史的输入成本降 90%。
    # 开关：环境变量 ZF_CACHE_BREAKPOINTS=0 关闭（部分网关不认识该字段会 400）。
    if os.environ.get('ZF_CACHE_BREAKPOINTS', '1') != '0':
        try:
            _n_bp = 0
            # 1) system 尾：system 需为块数组才能挂 cache_control
            if system_parts and anth.get('system'):
                anth['system'] = [{'type': 'text', 'text': anth.pop('system'),
                                   'cache_control': {'type': 'ephemeral'}}]
                _n_bp += 1
            # 2) 最后一个 tool_result block（其所在 user 消息，从尾部向前找）
            for _m in reversed(anth['messages']):
                _c = _m.get('content')
                if isinstance(_c, list):
                    _trs = [b for b in _c if isinstance(b, dict) and b.get('type') == 'tool_result']
                    if _trs:
                        _trs[-1]['cache_control'] = {'type': 'ephemeral'}
                        _n_bp += 1
                        break
            if _n_bp:
                log.info('[anthropic_adapter] cache breakpoints injected: %d' % _n_bp)
        except Exception as _bp_e:   # noqa: BLE001 断点失败绝不影响请求
            log.info('[anthropic_adapter] cache breakpoint error: %s' % _bp_e)
    # =================== Prompt Cache 断点结束 ===================
    tc = cc_payload.get('tool_choice')
    if isinstance(tc, dict) and tc.get('type') == 'function':
        anth['tool_choice'] = {'type': 'tool', 'name': (tc.get('function') or {}).get('name') or ''}
    elif tc == 'required':
        anth['tool_choice'] = {'type': 'any'}
    elif tc == 'none':
        anth['tool_choice'] = {'type': 'auto'}
    # 其余字段（frequency_penalty 等）Anthropic 不支持，忽略
    return anth


def anthropic_headers(api_key):
    """Anthropic 协议必需头（覆盖 OpenAI 的 Authorization 用法）"""
    return {
        'x-api-key': str(api_key or ''),
        'anthropic-version': '2023-06-01',
        'Content-Type': 'application/json',
    }


# ============================================================
# 响应转换：Anthropic 非流式 -> OpenAI Chat Completions
# ============================================================

def from_anthropic_response(anth_resp, model=''):
    """Anthropic Messages 响应 -> OpenAI Chat Completions 格式。
    content 数组拼接 text；tool_use 转为 tool_calls。"""
    if not isinstance(anth_resp, dict):
        return {'choices': [{'index': 0, 'message': {'role': 'assistant', 'content': ''},
                             'finish_reason': 'stop'}]}
    text_parts = []
    reasoning_parts = []
    tool_calls = []
    msg_map = {}
    for b in anth_resp.get('content') or []:
        if not isinstance(b, dict):
            continue
        bt = b.get('type')
        if bt == 'text':
            text_parts.append(str(b.get('text') or ''))
        elif bt == 'thinking':
            reasoning_parts.append(str(b.get('thinking') or b.get('text') or ''))
            # 【P2 修复】Claude thinking 块的 signature 必须保留，多轮回放缺 signature 会报错
            if b.get('signature'):
                msg_map.setdefault('thinking_signature', str(b['signature']))
        elif bt == 'tool_use':
            tool_calls.append({
                'id': b.get('id') or '',
                'type': 'function',
                'function': {'name': b.get('name') or '',
                             'arguments': json.dumps(b.get('input') or {}, ensure_ascii=False)},
            })

    stop_map = {'end_turn': 'stop', 'tool_use': 'tool_calls', 'max_tokens': 'length',
                'stop_sequence': 'stop'}
    msg = {'role': 'assistant', 'content': ''.join(text_parts)}
    msg.update(msg_map)
    if reasoning_parts:
        msg['reasoning_content'] = ''.join(reasoning_parts)   # 兼容 GLM 风格思考字段
    if tool_calls:
        msg['tool_calls'] = tool_calls
    finish = stop_map.get(anth_resp.get('stop_reason') or '', 'stop')

    return {
        'id': anth_resp.get('id') or 'anthropic-adapted',
        'object': 'chat.completion',
        'created': 0,
        'model': anth_resp.get('model') or model,
        'choices': [{'index': 0, 'message': msg, 'finish_reason': finish}],
        'usage': {
            'prompt_tokens': ((anth_resp.get('usage') or {}).get('input_tokens') or 0),
            'completion_tokens': ((anth_resp.get('usage') or {}).get('output_tokens') or 0),
        },
    }


# ============================================================
# 流式转换：Anthropic SSE -> OpenAI Chat Completions chunk
# ============================================================

# 每请求一次的状态：threading.local 隔离（服务端 ThreadingHTTPServer 每请求独立线程，
# 并发流互不串线；且每个新请求线程拿到全新 dict，修复旧模块级单例 tool_idx 跨请求残留）
_STREAM_TLS = threading.local()

_EMPTY_STREAM_STATE = {'block_type': None, 'tool_idx': -1, 'tool_id': '', 'tool_name': ''}


def _stream_state():
    """取当前线程的流式状态机（首访自动新建，线程间互不可见）。"""
    st = getattr(_STREAM_TLS, 'state', None)
    if st is None:
        st = dict(_EMPTY_STREAM_STATE)
        _STREAM_TLS.state = st
    return st


def stream_adapter_reset():
    st = _stream_state()
    st.update(_EMPTY_STREAM_STATE)


def _mk_chunk(delta, finish=None, model=''):
    return {'id': 'chatcmpl-anth-adapted', 'object': 'chat.completion.chunk',
            'created': 0, 'model': model,
            'choices': [{'index': 0, 'delta': delta, 'finish_reason': finish}]}


def anthropic_event_to_openai_chunk(event):
    """Anthropic 流式事件 dict -> OpenAI chunk dict；无关事件返回 None。
    事件类型：message_start / content_block_start / content_block_delta /
              content_block_stop / message_delta / message_stop / ping / error"""
    if not isinstance(event, dict):
        return None
    st = _stream_state()
    et = event.get('type')
    model = (event.get('message') or {}).get('model') or ''

    if et == 'message_start':
        stream_adapter_reset()   # 每条流开头自动复位，线程/连接复用也不残留上一次状态
        return _mk_chunk({'role': 'assistant', 'content': ''}, model=model)

    if et == 'content_block_start':
        b = event.get('content_block') or {}
        bt = b.get('type')
        st['block_type'] = bt
        if bt == 'tool_use':
            st['tool_idx'] += 1
            st['tool_id'] = b.get('id') or ''
            st['tool_name'] = b.get('name') or ''
            return _mk_chunk({'tool_calls': [{'index': st['tool_idx'],
                                              'id': st['tool_id'], 'type': 'function',
                                              'function': {'name': st['tool_name'],
                                                           'arguments': ''}}]}, model=model)
        return None

    if et == 'content_block_delta':
        d = event.get('delta') or {}
        dt = d.get('type')
        if st['block_type'] == 'thinking' and dt in ('thinking_delta', 'text_delta'):
            return _mk_chunk({'reasoning_content': d.get('thinking') or d.get('text') or ''},
                             model=model)
        if dt == 'text_delta':
            return _mk_chunk({'content': d.get('text') or ''}, model=model)
        if dt == 'input_json_delta':
            return _mk_chunk({'tool_calls': [{'index': max(st['tool_idx'], 0),
                                              'function': {'arguments': d.get('partial_json') or ''}}]},
                             model=model)
        return None

    if et == 'content_block_stop':
        st['block_type'] = None
        return None

    if et == 'message_delta':
        d = event.get('delta') or {}
        sr = d.get('stop_reason')
        stop_map = {'end_turn': 'stop', 'tool_use': 'tool_calls', 'max_tokens': 'length',
                    'stop_sequence': 'stop'}
        if sr:
            return _mk_chunk({}, finish=stop_map.get(sr, 'stop'), model=model)
        return None

    if et == 'message_stop':
        return 'DONE'          # 特殊标记：调用方发 data: [DONE]

    return None


def anthropic_sse_line_to_openai_chunk(raw_line):
    """SSE 原始行（'data: {...}'）-> OpenAI chunk dict | 'DONE' | None"""
    line = (raw_line or '').strip()
    if not line.startswith('data:'):
        return None
    payload = line[5:].strip()
    if not payload or payload == '[DONE]':
        return None
    try:
        ev = json.loads(payload)
    except Exception:
        return None
    if ev.get('type') == 'error':
        return None
    return anthropic_event_to_openai_chunk(ev)


# ============================================================
# 代理链路一键接入：识别 + 转换请求（mixin_proxy / mixin_proxy_stream 用）
# ============================================================

def adapt_proxy_request(target_url, payload, headers):
    """(url, payload, headers) -> (url2, payload2, headers2, is_anthropic)
    识别规则：URL 带 anthropic 或 /messages 即转换；
    payload 里 api_format='openai' 可强制关闭，'anthropic' 可强制开启。"""
    fmt = ''
    if isinstance(payload, dict):
        fmt = str(payload.get('api_format') or '')
    is_anth = is_anthropic_endpoint(target_url)
    if fmt == 'openai':
        is_anth = False
    elif fmt == 'anthropic':
        is_anth = True
    if not is_anth:
        return target_url, payload, headers, False

    base = str(target_url or '').rstrip('/')
    if base.endswith('/v1/messages') or base.endswith('/messages'):
        url2 = base
    else:
        url2 = base + '/v1/messages'

    payload2 = dict(payload or {})
    payload2.pop('api_format', None)
    payload2.pop('stream', None)
    payload2 = to_anthropic_request(payload2)

    headers2 = dict(headers or {})
    # 从 Authorization: Bearer xxx 提取真实密钥（代理链路密钥在头里）
    key = ''
    for k, v in list(headers2.items()):
        if str(k).lower() == 'authorization':
            m = re.search(r'(?i)bearer\s+([^\s";]+)', str(v))
            if m:
                key = m.group(1)
            headers2.pop(k, None)
    if not key:
        key = str(headers2.pop('X-Real-Key', '') or '')
    out = anthropic_headers(key)
    if str(key).startswith('eyJ'):
        out['Authorization'] = 'Bearer ' + str(key)
    skip = {'content-type', 'accept', 'x-api-key', 'anthropic-version', 'authorization',
            'x-real-key', 'host', 'content-length', 'connection'}
    for k, v in headers2.items():
        if str(k).lower() not in skip:
            out[k] = v
    return url2, payload2, out, True
