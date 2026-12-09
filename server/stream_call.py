# -*- coding: utf-8 -*-
"""
stream_call —— 模型流式调用内核（charlie 车道 2026-12-06，组 bb89 三轮攻坚）

【背景】loop_s.default_model_call 纯阻塞（urlopen 一次 read 到底）：
- 用户等待无反馈：长生成几十秒黑盒转圈，对标 Claude Code/GPT 系逐字输出体验差距最大项；
- 生成中无法打断：A10 stop_flag 只能等本轮模型调用返回后才检查，最长卡 300s。

【方案】OpenAI 兼容 SSE 流式（stream:true）：
- 逐 chunk 解析 delta.content / delta.tool_calls，经 ctx['_on_delta'] 回调实时上屏；
- 生成中打断：每 chunk 后查 ctx['_stop_check']，打断即关连接，返回已生成部分；
- 拼装出与阻塞版【完全同构】的 resp dict（choices[0].message.content/tool_calls +
  finish_reason），下游 _extract_tool_calls/_extract_text/主循环零改动；
- fail-safe：本函数任何异常 → 调用方捕获后回退阻塞版（零行为变化保底）；
- 开关：ZF_LOOP_S_STREAM=0 一键回退纯阻塞。

【协议】callbacks 约定（都在 ctx 里，宿主可只传其一）：
- _on_delta(text)       正文增量回调（str）
- _on_tool_delta(idx, name, args_delta)  工具调用增量回调（可选）
- _stop_check() -> bool  生成中打断探针（True=立即中断，保留 partial）
"""

import json
import os
import time
import urllib.request
import urllib.error

_STREAM_ENV = 'ZF_LOOP_S_STREAM'


def stream_enabled():
    """开关：ZF_LOOP_S_STREAM=0 → 回退阻塞。默认开。"""
    v = (os.environ.get(_STREAM_ENV, '') or '').strip()
    if v == '':
        return True
    return v not in ('0', 'false', 'off')


def _sse_lines(resp):
    """urlopen 响应 → 逐 data: 行产出（跨 chunk 缓冲）。

    【alpha 终审修复 2026-12-06】字节级缓冲 + 行边界 decode。
    原版逐 chunk decode('utf-8','replace') 会把 read(4096) 边界上的多字节
    汉字切成两半 → U+FFFD 污染 + 该行 JSON parse 失败被静默丢弃（正文大片丢失）。
    实证：10939 字节纯中文流丢 1198 字符（tmp/zf-trash/alpha-review-20261206/ 探针16）。
    SSE 帧以 \\n 分行，UTF-8 多字节序列不含 0x0A，按字节分割行永远是安全字符边界。
    """
    buf = b''
    while True:
        chunk = resp.read(4096)
        if not chunk:
            break
        buf += chunk
        while b'\n' in buf:
            raw_line, buf = buf.split(b'\n', 1)
            line = raw_line.strip().decode('utf-8', 'replace')
            if line.startswith('data:'):
                yield line[5:].strip()
    tail = buf.strip()
    if tail.startswith(b'data:'):
        yield tail[5:].decode('utf-8', 'replace').strip()


def stream_model_call(messages, ctx):
    """流式调用并拼装阻塞版同构 resp。任何异常上抛，由调用方回退阻塞版。"""
    url = str(ctx.get('_target_url') or '').rstrip('/')
    payload = {
        'model': ctx.get('model') or 'default',
        'messages': messages,
        'stream': True,
        'stream_options': {'include_usage': True},
    }
    if ctx.get('temperature') is not None:
        payload['temperature'] = ctx['temperature']

    data = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    req = urllib.request.Request(url, data=data, method='POST')
    for k, v in (ctx.get('_headers') or {}).items():
        req.add_header(k, v)
    req.add_header('Content-Type', 'application/json')

    # 出域闸（与阻塞版同闸同口径，URLError 语义一致）
    try:
        import util_http as _uh
        _why = _uh.gate(url, actor='loop_s_stream', channel='llm')
        if _why:
            raise urllib.error.URLError('egress blocked: %s' % _why)
    except urllib.error.URLError:
        raise
    except ImportError:
        pass

    resp = {'choices': [{'message': {'role': 'assistant', 'content': '',
                                     'tool_calls': []},
                         'finish_reason': ''}], 'stream_assembled': True}
    on_delta = ctx.get('_on_delta')
    on_tool_delta = ctx.get('_on_tool_delta')
    stop_check = ctx.get('_stop_check')

    tc_acc = {}  # index -> {id, type, function:{name, arguments}}
    finish = ''
    usage = None
    interrupted = False
    t0 = time.time()

    r = urllib.request.urlopen(req, timeout=int(ctx.get('_timeout') or 300))
    try:
        for data_line in _sse_lines(r):
            if data_line == '[DONE]':
                break
            try:
                obj = json.loads(data_line)
            except Exception:
                continue
            ch = (obj.get('choices') or [{}])
            ch0 = ch[0] if ch else {}
            delta = ch0.get('delta') or {}
            # 正文增量
            txt = delta.get('content')
            if txt:
                resp['choices'][0]['message']['content'] += txt
                if on_delta:
                    try:
                        on_delta(txt)
                    except Exception:
                        pass
            # 工具调用增量（index 分组拼装）
            for tcd in (delta.get('tool_calls') or []):
                idx = tcd.get('index') or 0
                acc = tc_acc.setdefault(idx, {'id': '', 'type': 'function',
                                              'function': {'name': '', 'arguments': ''}})
                if tcd.get('id'):
                    acc['id'] = tcd['id']
                if tcd.get('type'):
                    acc['type'] = tcd['type']
                fn = tcd.get('function') or {}
                if fn.get('name'):
                    acc['function']['name'] += fn['name']
                if fn.get('arguments'):
                    acc['function']['arguments'] += fn['arguments']
                if on_tool_delta:
                    try:
                        on_tool_delta(idx, fn.get('name') or '', fn.get('arguments') or '')
                    except Exception:
                        pass
            if ch0.get('finish_reason'):
                finish = ch0['finish_reason']
            if obj.get('usage'):
                usage = obj['usage']
            # 生成中打断探针：打断即关连接，保留 partial
            if stop_check and stop_check():
                interrupted = True
                break
    finally:
        try:
            r.close()
        except Exception:
            pass

    # 拼装 tool_calls（阻塞版同构：list[dict]）
    if tc_acc:
        resp['choices'][0]['message']['tool_calls'] = [
            {'id': acc['id'] or ('call_%d' % i),
             'type': acc['type'],
             'function': {'name': acc['function']['name'],
                          'arguments': acc['function']['arguments']}}
            for i, acc in sorted(tc_acc.items())]

    # finish 归一：partial 打断也给合法 finish（防下游误判 length 截断）
    if interrupted:
        resp['stream_interrupted'] = True
        if not finish:
            finish = 'stop'
    if not finish:
        finish = 'tool_calls' if tc_acc else 'stop'
    resp['choices'][0]['finish_reason'] = finish
    resp['stream_elapsed_ms'] = int((time.time() - t0) * 1000)
    if usage:
        resp['usage'] = usage
    return resp
