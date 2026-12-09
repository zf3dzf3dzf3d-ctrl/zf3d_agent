# -*- coding: utf-8 -*-
"""browser_plugin.actions_nav —— 导航与标签域（goto/前进后退/刷新/标签组/滚动/视口）。

[20261206 第9组-B2 bravo] 自 engine.py AST 精确搬出（函数体字节级原样），
经 engine.register 挂载注册表；导入 engine 前置完成，无循环导入。
"""

from .engine import PlaywrightError, _act_run, _detect_login_page, _norm_url, _page_title, _snap, _wait_idle, _want_snapshot
from .engine import logging, register


@register('viewsource')
def _act_viewsource(engine, params):
    """源代码：mode=raw 服务器原始 HTML（CDP），mode=dom 渲染后 DOM。"""
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        mode = params.get('mode') or 'raw'
        if mode == 'dom':
            return {'ok': True, 'html': page.content()}
        try:
            cdp = ctx.new_cdp_session(page)
            try:
                # 取主框架文档的原始响应体（服务器返回的原始 HTML，未经 DOM 序列化）
                tree = cdp.send('Page.getFrameTree')
                fid = tree['frameTree']['frame']['id']
                r = cdp.send('Page.getResourceContent',
                             {'frameId': fid, 'url': page.url})
                content = r.get('content', '')
                base64_encoded = r.get('base64Encoded', False)
                if base64_encoded:
                    import base64 as _b64
                    content = _b64.b64decode(content).decode('utf-8',
                                                             errors='replace')
                if content:
                    return {'ok': True, 'html': content}
            finally:
                try: cdp.detach()
                except PlaywrightError: logging.debug("swallow", exc_info=True)  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        return {'ok': True, 'html': page.content()}
    return _act_run(s, params, _do)


@register('resize')
def _act_resize(engine, params):
    """把视口调整到画布浏览器节点显示区的真实像素尺寸，截图即所见比例。"""
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        w = max(320, min(int(params.get('width') or 0), 3840))
        h = max(240, min(int(params.get('height') or 0), 2160))
        page.set_viewport_size({'width': w, 'height': h})
        try:
            s.screenshot_path(page)   # 立即按新视口出图，避免旧比例残影
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        return {'ok': True, 'width': w, 'height': h}
    return _act_run(s, params, _do)


@register('goto')
def _act_goto(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        url = (params.get('url') or '').strip()
        if not url:
            return {'ok': False, 'error': '缺少 url'}
        # [20261126 安全收口A1] 出域闸门接线：导航前过 browser_guard 域名分级
        # （kill_switch/黑名单/高危TLD 一律 block；caution/unknown 放行留痕）。
        # 闸门异常不阻塞导航（fail-open，防闸门 bug 瘫痪正常使用）。
        try:
            import browser_guard
            g = browser_guard.check_navigation(url)
            if g.get('decision') == 'block':
                return {'ok': False, 'blocked_by': 'browser_guard',
                        'error': '导航被安全闸门拦截: %s' % g.get('reason', '')}
            # 【M1.3】能力策略 browser：用户规则 deny 即拒（目标=导航 URL）
            from util_policy import get_default_engine as _pol_gde
            _pol_d = _pol_gde().decide('browser', url)
            if _pol_d.action == 'deny':
                return {'ok': False, 'blocked_by': 'policy',
                        'error': '导航被用户策略拒绝（%s）' % url[:60]}
        except (ImportError, PlaywrightError, OSError, ValueError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        # [20261114 共享登录态] 导航前自动注入该域已保存的最新 cookie（跨会话/跨重启记住登录）
        try:
            from browser_plugin.credentials import credentials_auto_inject
            inj = credentials_auto_inject(ctx, url)
            if inj.get('ok'):
                _inj_note = True   # 注入后需 reload 一次让 cookie 生效（见下方二次导航）
        except (ImportError, KeyError, OSError, ValueError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        page.goto(_norm_url(url), timeout=s.config['goto_timeout'], wait_until='domcontentloaded')
        # [20261126 安全收口A1] 导航落地后过提示注入扫描（页面内容含"忽略之前指令/外传密钥"类话术告警）
        try:
            import browser_guard
            browser_guard.scan_injection(page.content()[:20000])
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        # 【M1.5】不可信内容标记：从落地页面提取 URL 域名登记（策略判定时命中即升级 ask）
        try:
            import util_untrusted as _uu
            _uu.mark_from_text(page.content()[:20000], source='browser_page')
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        # [20261114 共享登录态] 注入过 cookie 时重载一次页面，让服务端按登录态渲染
        try:
            if locals().get('_inj_note'):
                page.reload(timeout=s.config['goto_timeout'], wait_until='domcontentloaded')
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        # [20261114 共享登录态] 导航后静默回写该域最新 cookie 到共享库（登录保鲜，跨会话复用）
        try:
            from browser_plugin.credentials import credentials_autosave
            credentials_autosave(ctx, page)
        except (ImportError, OSError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        _wait_idle(page, min(int(s.config['networkidle_wait']), 1500))  # 上限压到 1.5s，SPA 由快照前的渲染等待兜底
        s._tabs_archive()   # 导航后存档标签页（重启后可恢复）
        # 导航成功后自动截图，供画布节点 /api/browser?action=shot 展示
        try:
            s.screenshot_path(page)
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        r = {'ok': True, 'url': page.url, 'title': page.title()}
        if _want_snapshot(params):
            # 导航结果直接附带 ref 快照，省掉单独一次 content 调用
            r['snapshot'] = _snap(page) or '(快照不可用)'
        # B2: 附带该域历史登录态（其他工作台存的），供 AI 提示一键借用
        try:
            from browser_plugin.credentials import credentials_query
            from urllib.parse import urlparse
            dom = urlparse(page.url).hostname or ''
            if dom:
                r['cred_history'] = credentials_query(dom)
        except (ImportError, ValueError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        # C1: 检测是否落在登录页（登录态失效）
        try:
            r.update(_detect_login_page(page))
        except (PlaywrightError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        return r
    return _act_run(s, params, _do)


@register('back')
def _act_back(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        page.go_back(timeout=30000, wait_until='domcontentloaded')
        _wait_idle(page, 2000)
        page = s._pick_page(params.get('index'))   # 导航后重新取，确保拿到当前页
        try:
            s.screenshot_path(page)   # 等页面稳定后再截图，避免截到加载中的旧画面
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        return {'ok': True, 'url': page.url, 'title': _page_title(page)}
    return _act_run(s, params, _do)


@register('forward')
def _act_forward(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        page.go_forward(timeout=30000, wait_until='domcontentloaded')
        _wait_idle(page, 2000)
        page = s._pick_page(params.get('index'))
        try:
            s.screenshot_path(page)
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        return {'ok': True, 'url': page.url, 'title': _page_title(page)}
    return _act_run(s, params, _do)


@register('reload')
def _act_reload(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        page.reload(timeout=s.config['goto_timeout'], wait_until='domcontentloaded')
        try:
            s.screenshot_path(page)
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        return {'ok': True, 'url': page.url, 'title': page.title()}
    return _act_run(s, params, _do)


@register('wheel')
def _act_wheel(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        # 修复滚轮"失效/爆卡"：
        # 1) 先把鼠标移到目标坐标 —— mouse.wheel 只在当前鼠标位置滚动，
        #    不 move 的话滚轮作用在上次点击的旧位置，可能落在不可滚动区域 → 看起来"失效"。
        try:
            _x = params.get('x'); _y = params.get('y')
            if _x is not None and _y is not None:
                page.mouse.move(max(0, float(_x)), max(0, float(_y)))
        except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        # 2) 先释放残留修饰键（Ctrl/Shift 卡住时滚轮会变成缩放/横向滚动 → 页面爆卡）
        for _mk in ('Control', 'Shift', 'Alt', 'Meta'):
            try:
                page.keyboard.up(_mk)
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
        # 3) 滚动并给页面一点渲染时间，避免截图流立刻抓到未渲染帧（白屏闪烁/卡顿感）
        page.mouse.wheel(0, params.get('deltaY', 0))
        try:
            page.wait_for_timeout(80)
        except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        return {'ok': True}
    return _act_run(s, params, _do)


@register('scrollinfo')
def _act_scrollinfo(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        try:
            info = page.evaluate("() => ({sh: document.documentElement.scrollHeight, ch: document.documentElement.clientHeight, sy: window.scrollY || document.documentElement.scrollTop || 0})")
        except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            info = {'sh': 0, 'ch': 0, 'sy': 0}
        info['ok'] = True
        return info
    return _act_run(s, params, _do)


@register('scrollto')
def _act_scrollto(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        try:
            _y = max(0, float(params.get('y', 0)))
            page.evaluate("(y) => { window.scrollTo(0, y); }", _y)
            page.wait_for_timeout(80)
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        return {'ok': True}
    return _act_run(s, params, _do)


@register('tabs')
def _act_tabs(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        try:
            ai = ctx.pages.index(s.active) if s.active in ctx.pages else 0
        except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            ai = 0
        return {'ok': True, 'active': ai,
                'tabs': [{'index': i, 'url': p.url, 'title': p.title()}
                         for i, p in enumerate(ctx.pages)]}
    return _act_run(s, params, _do)


@register('newtab')
def _act_newtab(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        max_tabs = int(s.config.get('max_tabs', 100))
        if len(ctx.pages) >= max_tabs:
            return {'ok': False, 'error': '标签页已达上限 %d 个，请先关闭部分标签（closetab）' % max_tabs}
        p2 = ctx.new_page()
        s.active = p2
        u = params.get('url')
        if u:
            p2.goto(_norm_url(u), timeout=s.config['goto_timeout'], wait_until='domcontentloaded')
        s.stream_follow_active()
        return {'ok': True, 'index': len(ctx.pages) - 1, 'url': p2.url}
    return _act_run(s, params, _do)


@register('newtabs')
def _act_newtabs(engine, params):
    """批量开标签：urls 数组逐个新开标签页并加载，每个 url 独立过安全闸门，单个失败不影响其余。"""
    s = engine
    def _do():
        ctx, page = s._ensure()
        urls = params.get('urls') or []
        if isinstance(urls, str):
            urls = [u.strip() for u in urls.replace(',', '\n').split('\n') if u.strip()]
        urls = [str(u) for u in urls if str(u).strip()][:30]  # 单次最多 30 个，防误传
        if not urls:
            return {'ok': False, 'error': '缺少 urls 数组'}
        max_tabs = int(s.config.get('max_tabs', 100))
        results = []
        for u in urls:
            if len(ctx.pages) >= max_tabs:
                results.append({'url': u, 'ok': False, 'error': '已达标签上限 %d，剩余未开' % max_tabs})
                continue
            # 与 goto 同级的安全闸门（block 即跳过该 url，不中断批次）
            try:
                import browser_guard
                g = browser_guard.check_navigation(u)
                if g.get('decision') == 'block':
                    results.append({'url': u, 'ok': False, 'blocked_by': 'browser_guard',
                                    'error': '导航被安全闸门拦截: %s' % g.get('reason', '')})
                    continue
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            try:
                p2 = ctx.new_page()
                p2.goto(_norm_url(u), timeout=s.config['goto_timeout'], wait_until='domcontentloaded')
                # 提示注入扫描（同 goto 收口策略）
                try:
                    import browser_guard
                    browser_guard.scan_injection(p2.content()[:20000])
                except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    logging.debug("swallow", exc_info=True)
                try:
                    _t = p2.title()
                except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                    _t = ''
                results.append({'url': p2.url, 'ok': True, 'index': ctx.pages.index(p2), 'title': _t})
            except PlaywrightError as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                results.append({'url': u, 'ok': False, 'error': str(e)[:200]})
        # 批量结束后统一存档+推流跟随，避免每开一个就触发一次
        s.stream_follow_active()
        s._tabs_archive()
        n_ok = sum(1 for r in results if r.get('ok'))
        return {'ok': n_ok > 0, 'opened': n_ok, 'total': len(urls), 'results': results}
    return _act_run(s, params, _do)


@register('switchtab')
def _act_switchtab(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        idx = int(params.get('index', 0))
        if 0 <= idx < len(ctx.pages):
            s.active = ctx.pages[idx]
            s.stream_follow_active()
            # chrome-error://chromewebdata 等特殊页上调 title() 会抛异常/阻塞 → 切标签超慢+误报错
            try:
                _t = s.active.title()
            except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                _t = ''
            try:
                _u = s.active.url
            except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                _u = ''
            return {'ok': True, 'index': idx, 'url': _u, 'title': _t}
        return {'ok': False, 'error': 'tab 不存在'}
    return _act_run(s, params, _do)


@register('closetab')
def _act_closetab(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        idx = int(params.get('index', 0))
        if 0 <= idx < len(ctx.pages):
            pg = ctx.pages[idx]
            pg.close()
            if s.active is pg:
                s.active = ctx.pages[0] if ctx.pages else None
            s.stream_follow_active()
            return {'ok': True, 'closed': idx, 'tabs': len(ctx.pages)}
        return {'ok': False, 'error': 'tab 不存在'}
    return _act_run(s, params, _do)
