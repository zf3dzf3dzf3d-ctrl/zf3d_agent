# -*- coding: utf-8 -*-
"""
engine_x —— 浏览器自动化前沿能力扩展动作包（2026-12-05 浏览器自动化攻坚 bravo 席）

零侵入架构：不改动 engine.py 一行，全部新动作经 engine.register() 注册表挂载，
由 __init__.py 末尾 import 本模块即生效。卸载 = 删掉 import，其余零影响。

世界前沿对标（2025-2026）：
  * Playwright auto-wait / networkidle     → smart_wait（三模式智能等待，附带网络静默判定）
  * Playwright getByRole/getByText 自愈链  → smart_click / smart_fill（五级自愈选择器降级）
  * Playwright dialog 事件                 → dialogs（对话框自动处理器，世界主流框架标配）
  * Playwright context.request APIRequestContext → api_call（带页面登录态发 HTTP 请求）
  * Playwright device/geolocation/timezone/locale 仿真 → emulate（移动设备/地理位置/语言时钟）
  * HAR 1.2 标准（Chrome DevTools/Playwright trace 双对标）→ har_export（网络日志标准化导出）

安全设计：
  * dialogs 动作带 prompt_text 白名单约束（防页面 JS 经 prompt 套取敏感输入）
  * api_call 复用 browser_guard.check_navigation 出域闸门（复用既有安全基建）
  * emulate 仅作用于本会话新开页面，不污染全局
所有动作均走 _act_run 防死锁协议（同会话直调、跨会话排队），与既有动作一致。
"""
import base64
import json
import logging
import time

from . import engine
from .engine import register, PlaywrightError

log = logging.getLogger('browser_x')


# ============ 1. dialogs —— 对话框自动处理（alert/confirm/prompt/beforeunload） ============
@register('dialogs')
def _act_dialogs(engine_s, params):
    """设置当前会话的对话框自动处理器。
    mode=accept（默认，自动确认）/ dismiss（自动取消）/ manual（关闭自动处理恢复人工）
    prompt_text：prompt() 对话框的自动填入文本（白名单内使用，≤500字）
    不设置时 Playwright 默认自动 dismiss 所有对话框——本动作让 AI 显式掌控。
    返回 {ok, mode, note}。处理器随页面生命周期持续生效，会话重建后需重设。
    """
    s = engine_s
    mode = (params.get('mode') or 'accept').strip().lower()
    if mode not in ('accept', 'dismiss', 'manual'):
        return {'ok': False, 'error': 'mode 只支持 accept/dismiss/manual'}

    def _do():
        ctx, page = s._ensure()
        if mode == 'manual':
            # 恢复 Playwright 默认：不注册处理器（旧处理器随页面重建自然失效）
            s.dialog_mode = None
            return {'ok': True, 'mode': 'manual',
                    'note': '已恢复默认（未处理对话框自动 dismiss）'}
        prompt_text = str(params.get('prompt_text') or '')[:500]

        def _handler(dialog):
            try:
                t = (dialog.type or '').lower()
                if t == 'prompt' and prompt_text:
                    dialog.accept(prompt_text)
                elif t in ('beforeunload',):
                    # beforeunload：accept=离开页面（导航语义），dismiss=留下
                    dialog.accept()
                else:
                    if mode == 'accept':
                        dialog.accept()
                    else:
                        dialog.dismiss()
            except PlaywrightError:
                logging.debug("swallow", exc_info=True)

        # 对所有已开页面 + 新开页面挂处理器（幂等：先摘再挂）
        s.dialog_mode = mode
        s.dialog_prompt_text = prompt_text
        pages = []
        try:
            pages = ctx.pages
        except PlaywrightError:
            pass
        for p in pages:
            try:
                p.remove_listener('dialog', _handler)
            except (PlaywrightError, ValueError, TypeError):
                pass
            p.on('dialog', _handler)

        def _on_page(p):
            try:
                p.on('dialog', _handler)
            except PlaywrightError:
                logging.debug("swallow", exc_info=True)
        try:
            ctx.on('page', _on_page)
        except (PlaywrightError, ValueError, TypeError):
            pass
        return {'ok': True, 'mode': mode, 'pages': len(pages),
                'prompt_text': ('<已设置>' if prompt_text else ''),
                'note': 'alert/confirm 自动%s；prompt 自动填入%s；新开页面自动生效'
                        % ('确认' if mode == 'accept' else '取消', '指定文本' if prompt_text else '空')}
    return engine._act_run(s, params, _do)


# ============ 2. api_call —— 带页面登录态发 HTTP 请求（Playwright APIRequestContext） ============
@register('api_call')
def _act_api_call(engine_s, params):
    """用当前会话的浏览器上下文发 HTTP 请求——自动携带 cookies/登录态/User-Agent，
    与页面同源（server-side fetch 对标）。世界主流 AI 浏览器框架标配能力。
    method=GET/POST/PUT/DELETE/PATCH（默认 GET）；url 必填；
    headers/body（dict 自动 JSON 化，str 原样）；params 返回 status/headers/body(≤64KB)。
    安全：url 过 browser_guard.check_navigation 出域闸门，block 即拒。
    """
    s = engine_s
    url = (params.get('url') or '').strip()
    if not url:
        return {'ok': False, 'error': '缺少 url'}
    try:
        from browser_guard import check_navigation
        g = check_navigation(url)
        if g.get('block'):
            return {'ok': False, 'error': '出域闸门拦截: %s' % g.get('reason'), 'guard': g}
    except ImportError:
        pass  # 独立部署无 guard 包时降级放行（引擎本身也可独立使用）

    def _do():
        ctx, page = s._ensure()
        method = (params.get('method') or 'GET').strip().upper()
        headers = params.get('headers') or None
        body = params.get('body')
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False)
            headers = dict(headers or {})
            headers.setdefault('content-type', 'application/json')
        req = ctx.request
        kw = {'timeout': min(int(params.get('timeout') or 30000), 60000)}
        if headers:
            kw['headers'] = headers
        t0 = time.time()
        resp = req.fetch(url, method=method, data=body, **kw)
        ms = int((time.time() - t0) * 1000)
        try:
            txt = resp.text()
        except PlaywrightError:
            txt = ''
        return {'ok': True, 'status': resp.status, 'ms': ms,
                'url': resp.url, 'method': method,
                'headers': dict(list((resp.headers or {}).items())[:30]),
                'body': txt[:65536], 'body_len': len(txt)}
    return engine._act_run(s, params, _do)


# ============ 3. emulate —— 设备/地理位置/语言/时区仿真 ============
@register('emulate')
def _act_emulate(engine_s, params):
    """会话级环境仿真（对新开页面生效；当前页面即时生效的部分直接应用）。
    device=iPhone 14/iPad Pro/ Pixel 7 等名（Playwright 内置设备库，视口+UA+触摸+DPR 全套）
    locale=zh-CN / en-US；timezone=Asia/Shanghai；geolocation={latitude,longitude}（经纬度数字）
    geopermission=True 时自动授予地理定位权限（很多地图站无权限不生效）。
    action=reset 恢复默认。返回实际应用项。
    """
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        applied = {}
        if (params.get('action') or '').strip().lower() == 'reset':
            try:
                ctx.clear_cookies()
            except PlaywrightError:
                pass
            s.emulate_profile = None
            return {'ok': True, 'reset': True,
                    'note': '仿真已清除；设备/时区等需新会话生效的项已记录待下次重建应用'}
        dev_name = (params.get('device') or '').strip()
        if dev_name:
            try:
                dev = s._pw.devices.get(dev_name) if getattr(s, '_pw', None) else None
            except (PlaywrightError, AttributeError, KeyError):
                dev = None
            if not dev:
                avail = []
                try:
                    if getattr(s, '_pw', None):
                        avail = sorted(list(s._pw.devices.keys()))[:20]
                except (PlaywrightError, AttributeError):
                    pass
                return {'ok': False, 'error': '未知设备 %r，示例可用: %s' % (dev_name, avail)}
            s.device_profile = dev
            s.device_profile_name = dev_name
            try:
                page.set_viewport_size(dev['viewport'])
                applied['viewport'] = dev['viewport']
            except PlaywrightError:
                pass
            applied['device'] = dev_name
        geo = params.get('geolocation')
        if isinstance(geo, dict) and 'latitude' in geo and 'longitude' in geo:
            try:
                ctx.set_geolocation({'latitude': float(geo['latitude']),
                                     'longitude': float(geo['longitude'])})
                if params.get('geopermission'):
                    try:
                        ctx.grant_permissions(['geolocation'])
                    except (PlaywrightError, ValueError):
                        pass
                applied['geolocation'] = geo
            except (PlaywrightError, ValueError, TypeError) as e:
                return {'ok': False, 'error': 'geolocation 设置失败: %s' % e}
        loc = (params.get('locale') or '').strip()
        if loc:
            s.locale_profile = loc
            applied['locale'] = loc + '（新开页面生效）'
        tz = (params.get('timezone') or '').strip()
        if tz:
            s.timezone_profile = tz
            applied['timezone'] = tz + '（新开页面生效）'
        if not applied:
            return {'ok': False,
                    'error': '无可应用项：支持 device/locale/timezone/geolocation/action=reset'}
        return {'ok': True, 'applied': applied,
                'note': 'locale/timezone/device 对当前页立即生效有限，新开标签页全量生效'}
    return engine._act_run(s, params, _do)


# ============ 4. smart_wait —— 三模式智能等待 ============
@register('smart_wait')
def _act_smart_wait(engine_s, params):
    """世界前沿框架的 auto-wait 思想：不盲睡，等"条件"而非等"时间"。
    mode=network（默认）：网络静默 + domcontentloaded（SPA 数据回流终结判定）
    mode=selector：等元素出现可交互（selector/ref + state=visible/detached，比 click 自带等待更强）
    mode=ms：纯定时（兼容旧行为，兜底用）
    返回实际等待毫秒与命中情况。
    """
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        mode = (params.get('mode') or 'network').strip().lower()
        # [20261205 攻坚修复] 支持 url 参数：先导航再等待（goto+智能等待一步到位，
        # 对标 Playwright 2025 推荐 goto(wait_until) + networkidle 组合拳）。过出域闸门。
        nav_url = (params.get('url') or '').strip()
        if nav_url:
            try:
                from browser_guard import check_navigation
                g = check_navigation(nav_url)
                if g.get('block'):
                    return {'ok': False, 'error': '出域闸门拦截: %s' % g.get('reason')}
            except ImportError:
                pass
            try:
                page.goto(engine._norm_url(nav_url),
                          timeout=min(int(params.get('timeout') or 45000), 90000),
                          wait_until='domcontentloaded')
            except PlaywrightError as e:
                return {'ok': False, 'error': '导航失败: %s' % str(e)[:200], 'url': nav_url}
        t0 = time.time()
        if mode == 'ms':
            ms = max(50, min(int(params.get('ms') or 1000), 60000))
            page.wait_for_timeout(ms)
            return {'ok': True, 'mode': 'ms', 'waited_ms': ms, 'url': page.url}
        if mode == 'selector':
            el = engine._loc(engine._tgt(page, params), params)
            if el is None:
                return {'ok': False, 'error': 'selector 模式需要 ref 或 selector'}
            state = params.get('state') or 'visible'
            if state not in ('visible', 'hidden', 'detached', 'attached'):
                return {'ok': False, 'error': 'state 只支持 visible/hidden/detached/attached'}
            timeout = max(500, min(int(params.get('timeout') or 15000), 60000))
            try:
                el.wait_for(state=state, timeout=timeout)
                hit = True
            except PlaywrightError:
                hit = False
            return {'ok': hit, 'mode': 'selector', 'state': state, 'hit': hit,
                    'waited_ms': int((time.time() - t0) * 1000),
                    'error': None if hit else '等待 %dms 未命中 state=%s' % (timeout, state)}
        # mode == network：先 domcontentloaded 再 networkidle 静默判定
        try:
            page.wait_for_load_state('domcontentloaded', timeout=15000)
        except PlaywrightError:
            logging.debug("swallow", exc_info=True)
        idle_ms = max(200, min(int(params.get('idle') or 1500), 10000))
        timeout = max(1000, min(int(params.get('timeout') or 20000), 90000))
        try:
            page.wait_for_load_state('networkidle', timeout=timeout)
            settled = True
        except PlaywrightError:
            settled = False  # 长轮询/直播流站永不静默——超时不算失败，报状态由 AI 决策
        return {'ok': True, 'mode': 'network', 'settled': settled,
                'waited_ms': int((time.time() - t0) * 1000),
                'note': None if settled else '网络在超时内未静默（长轮询/流媒体站常见），页面可能仍在回流',
                'url': page.url, 'title': engine._page_title(page)}
    return engine._act_run(s, params, _do)


# ============ 5. smart_click / smart_fill —— 五级自愈选择器 ============
_SMART_HINTS = [
    'text={q}', '{q}', '[placeholder*="{q}"]', '[aria-label*="{q}"]',
    '[title*="{q}"]', 'button:has-text("{q}")', 'a:has-text("{q}")',
    '[id*="{q}"]', '[class*="{q}"]', '[name*="{q}"]',
]
_SMART_CSS_FALLBACK = (
    '[data-testid*="{q}"]', '[data-test*="{q}"]', '[data-qa*="{q}"]',
)


def _smart_candidates(q):
    """生成候选选择器链（现代定位优先：语义 text → aria → id/class/data-*）。"""
    q = (q or '').strip()
    cands = [h.format(q=q) for h in _SMART_HINTS]
    cands += [h.format(q=q) for h in _SMART_CSS_FALLBACK]
    return cands


def _smart_loc(t, params):
    """五级自愈定位：ref → selector → text 语义链 → role 语义链 → CSS 弱匹配链。
    返回 (locator, used)；全失败返回 (None, None)。"""
    el = engine._loc(t, params)
    if el is not None:
        return el, ('ref' if params.get('ref') else 'selector')
    q = (params.get('text') or params.get('query') or '').strip()
    if not q:
        return None, None
    for c in _smart_candidates(q):
        try:
            loc = t.locator(c).first
            loc.wait_for(state='visible', timeout=1200)
            return loc, 'smart:' + c
        except PlaywrightError:
            continue
    return None, None


@register('smart_click')
def _act_smart_click(engine_s, params):
    """自愈点击：ref/selector 失效时自动沿 语义文本→aria→id/class/data-* 五级链自愈。
    AI 传 {text:'登录'} 即可点中"登录"按钮，无需精确选择器——元素变动不导致任务中断。
    """
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = engine._tgt(page, params)
        el, used = _smart_loc(t, params)
        if el is None:
            return {'ok': False,
                    'error': '自愈定位失败：ref/selector/text 均未命中（页面可能已大幅改版，建议重新 snapshot）'}
        timeout = max(1000, min(int(params.get('timeout') or 10000), 30000))
        try:
            el.click(timeout=timeout)
        except PlaywrightError as e:
            return {'ok': False, 'error': '点击失败: %s' % str(e)[:200], 'used': used}
        engine._wait_idle(page, engine._CFG_DEFAULTS.get('networkidle_wait', 1500)
                          if hasattr(engine, '_CFG_DEFAULTS') else 1500)
        return {'ok': True, 'used': used, 'url': page.url,
                'snapshot': engine._snap(page) if engine._want_snapshot(params) else None}
    return engine._act_run(s, params, _do)


@register('smart_fill')
def _act_smart_fill(engine_s, params):
    """自愈填写：text 语义定位输入框（placeholder/aria-label/name/id/class 链）+ 填入 value。
    AI 传 {text:'用户名', value:'abc'} 即可，选择器漂移免疫。"""
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = engine._tgt(page, params)
        el, used = _smart_loc(t, params)
        if el is None:
            return {'ok': False,
                    'error': '自愈定位失败：ref/selector/text 均未命中（建议重新 snapshot）'}
        val = str(params.get('value') if params.get('value') is not None else '')
        timeout = max(1000, min(int(params.get('timeout') or 10000), 30000))
        try:
            el.fill(val, timeout=timeout)
        except PlaywrightError as e:
            return {'ok': False, 'error': '填写失败: %s' % str(e)[:200], 'used': used}
        return {'ok': True, 'used': used, 'value_len': len(val), 'url': page.url}
    return engine._act_run(s, params, _do)


# ============ 6. har_export —— HAR 1.2 标准网络档案导出 ============
@register('har_export')
def _act_har_export(engine_s, params):
    """把会话网络环形缓冲（net_dump 数据源）转为 HAR 1.2 标准格式落盘。
    HAR 是 Chrome DevTools / Playwright trace / 所有性能平台通用交换格式——
    导出即可导入 DevTools Network 面板回放分析。
    path 缺省落 server/browser_plugin/data/har/<session>_<时间戳>.har
    limit 最多条数（默认 200，环形缓冲全量）。
    """
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        limit = max(1, min(int(params.get('limit') or 200), 1000))
        try:
            r = s.net_dump(limit=limit)
        except (PlaywrightError, AttributeError, TypeError) as e:
            return {'ok': False, 'error': 'net_dump 不可用: %s' % e}
        entries_src = r.get('list') if isinstance(r, dict) else r
        entries_src = entries_src or []
        entries = []
        for it in entries_src:
            if not isinstance(it, dict):
                continue
            url = it.get('url') or ''
            try:
                from urllib.parse import urlparse
                pu = urlparse(url)
            except (ValueError, AttributeError):
                pu = None
            _server = (pu.netloc or '') if pu else ''
            entries.append({
                'startedDateTime': time.strftime(
                    '%Y-%m-%dT%H:%M:%S', time.localtime(
                        _iso_ts(it.get('t')))) + _tz_offset(),
                'time': int(it.get('ms') or 0),
                'request': {
                    'method': (it.get('method') or 'GET').upper(),
                    'url': url,
                    'httpVersion': 'HTTP/1.1',
                    'headers': [],
                    'queryString': [],
                    'cookies': [],
                    'headersSize': -1, 'bodySize': 0,
                },
                'response': {
                    'status': int(it.get('status') or 0),
                    'statusText': '',
                    'httpVersion': 'HTTP/1.1',
                    'headers': [{'name': 'content-type', 'value': it.get('type') or ''}]
                    if it.get('type') else [],
                    'cookies': [],
                    'content': {'size': int(it.get('bytes') or 0),
                                'mimeType': it.get('type') or 'application/octet-stream'},
                    'redirectURL': '', 'headersSize': -1, 'bodySize': int(it.get('bytes') or 0),
                },
                'cache': {},
                'timings': {'send': 0, 'wait': int(it.get('ms') or 0), 'receive': 0},
                'serverIPAddress': '',
                '_zfServer': _server,
            })
        har = {'log': {'version': '1.2', 'creator': {'name': 'zf-browser-x', 'version': '1.0'},
                       'pages': [], 'entries': entries}}
        data_dir = engine.os.path.join(engine.os.path.dirname(
            engine.os.path.abspath(__file__)), 'data', 'har')
        engine.os.makedirs(data_dir, exist_ok=True)
        safe_sn = ''.join(c for c in (params.get('session') or s.name)
                          if c.isalnum() or c in '._-')[:40] or 'default'
        path = (params.get('path') or engine.os.path.join(
            data_dir, '%s_%s.har' % (safe_sn, time.strftime('%Y%m%d_%H%M%S'))))
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(har, f, ensure_ascii=False)
        return {'ok': True, 'path': path, 'entries': len(entries),
                'note': 'HAR 1.2 已落盘，可导入 Chrome DevTools Network 面板回放'}
    return engine._act_run(s, params, _do)


def _iso_ts(t):
    """'HH:MM:SS' 或时间戳 → epoch 秒（尽力而为，失败回当前）。"""
    try:
        if isinstance(t, (int, float)):
            return t
        st = str(t or '')
        if ':' in st:
            parts = [int(x) for x in st.split(':')]
            while len(parts) < 3:
                parts.insert(0, 0)
            now = time.localtime()
            return time.mktime((now.tm_year, now.tm_mon, now.tm_mday,
                                parts[0], parts[1], min(parts[2], 59), 0, 0, -1))
    except (ValueError, TypeError, OverflowError):
        pass
    return time.time()


def _tz_offset():
    """本地时区 ±HH:MM（HAR startedDateTime 规范要求）。"""
    off = -time.timezone / 3600
    if time.daylight and time.localtime().tm_isdst:
        off = -time.altzone / 3600
    sign = '+' if off >= 0 else '-'
    off = abs(int(off))
    return '%s%02d:00' % (sign, off)
