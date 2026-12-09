# -*- coding: utf-8 -*-
"""browser_plugin.actions_content —— 内容与网络观测域（正文/快照/console/net/har/settings）。

[20261206 第9组-B2 bravo] 自 engine.py AST 精确搬出（函数体字节级原样），
经 engine.register 挂载注册表；导入 engine 前置完成，无循环导入。
"""

from .engine import _DEFAULT_SETTINGS, _ZF_EXTRACT_JS, _act_run, _load_settings, _save_settings, register


@register('content')
def _act_content(engine, params):
    """页面内容读取：mode=auto（默认）智能提取正文+可交互清单；mode=raw 兼容旧整页 HTML。"""
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        mode = (params.get('mode') or 'auto').lower()
        info = {'ok': True, 'url': page.url, 'title': page.title(), 'mode': mode}
        if mode == 'raw':
            info['html'] = page.content()[:300000]
            return info
        try:
            r = page.evaluate(_ZF_EXTRACT_JS)
            r['text'] = (r.get('text') or '')[:60000]
            info['container'] = r.get('container')
            info['stats'] = {'chars': r.get('chars'), 'bodyChars': r.get('bodyChars'),
                             'links': r.get('links'), 'actions': len(r.get('actions') or [])}
            info['text'] = r.get('text')
            info['actions'] = (r.get('actions') or [])[:150]
        except (AttributeError, TypeError) as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            # 提取失败自动回落 raw，保证不丢内容
            info['mode'] = 'raw(fallback)'
            info['fallback_reason'] = str(e)[:200]
            info['html'] = page.content()[:300000]
        return info
    return _act_run(s, params, _do)


@register('console')
def _act_console(engine, params):
    s = engine
    """读取页面控制台/错误日志（类似 F12 Console）。
    参数: level=error 只看错误; limit=N 条数; clear=true 读取后清空。"""
    def _do():
        ctx, page = s._ensure()
        logs = s.console_dump(level=params.get('level'),
                              limit=params.get('limit', 200),
                              clear=str(params.get('clear', '')).lower() in ('1', 'true', 'yes'))
        return {'ok': True, 'url': page.url, 'count': len(logs), 'logs': logs}
    return _act_run(s, params, _do)


@register('net_dump')
def _act_net_dump(engine, params):
    s = engine
    """读取最近网络响应（类似 F12 Network）。
    参数: keyword 按 URL/类型过滤; limit 条数; body_index=-1 时同时返回该条响应体(仅JSON/文本)。"""
    def _do():
        ctx, page = s._ensure()
        r = s.net_dump(keyword=params.get('keyword'),
                       limit=params.get('limit', 50),
                       body_index=params.get('body_index'))
        r['ok'] = 'error' not in r
        return r
    return _act_run(s, params, _do)


@register('net_wait')
def _act_net_wait(engine, params):
    s = engine
    """等待网络响应出现（用于提交后等结果接口）。
    参数: keyword=URL 关键词(必填); timeout=最长等待秒(默认30); poll=轮询间隔秒(默认0.5)。
    命中后可直接带 body=true 同时返回响应体。"""
    def _do():
        import time as _t
        ctx, page = s._ensure()
        kw = params.get('keyword')
        if not kw:
            return {'ok': False, 'error': '需要 keyword 参数（URL 关键词）'}
        timeout = float(params.get('timeout', 30) or 30)
        # 语义：先查历史缓冲（前一步触发的请求往往已完成），未命中再等待新响应
        deadline = _t.time() + timeout
        poll = max(0.2, float(params.get('poll', 0.5) or 0.5))
        want_body = str(params.get('body', '')).lower() in ('1', 'true', 'yes')
        fresh_only = str(params.get('fresh', '')).lower() in ('1', 'true', 'yes')
        with s._lock:
            start_count = 0 if not fresh_only else len(s.net_logs)
        hit = None
        while _t.time() < deadline:
            with s._lock:
                cand = list(s.net_logs)[start_count:]
            for x in cand:
                if kw.lower() in x['url'].lower() or kw.lower() in x.get('type', ''):
                    hit = x
                    break
            if hit:
                break
            _t.sleep(poll)
        if not hit:
            return {'ok': False, 'error': '等待超时(%ss)：未出现 URL 含 %r 的响应' % (int(timeout), kw)}
        r = {'ok': True, 'meta': hit}
        if want_body:
            # 按 hit 的完整 URL 精确过滤（URL 唯一），body_index=0 取过滤后唯一一条，避免 -1 拿错请求的 body
            body_r = s.net_dump(keyword=hit['url'], limit=1, body_index=0,
                                max_body=params.get('max_body', 100000))
            if 'body' in body_r:
                r['body'] = body_r['body']
        return r
    return _act_run(s, params, _do)


@register('settings_get')
def _act_settings_get(engine, params):
    return {'ok': True, 'settings': _load_settings()}


@register('settings_set')
def _act_settings_set(engine, params):
    cur = _load_settings()
    for k, v in (params.get('settings') or {}).items():
        if k in _DEFAULT_SETTINGS:
            cur[k] = v
    _save_settings(cur)
    return {'ok': True, 'settings': cur}
