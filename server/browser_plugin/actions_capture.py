# -*- coding: utf-8 -*-
"""browser_plugin.actions_capture —— 截图录制域（截图/元素截图/录像/OCR）。

[20261206 第9组-B2 bravo] 自 engine.py AST 精确搬出（函数体字节级原样），
经 engine.register 挂载注册表；导入 engine 前置完成，无循环导入。
"""

from .engine import PlaywrightError, _act_run, _elem_png_b64, _get_ocr, _glob_mod, _install_nav_guard, _loc, _os_mod
from .engine import _tgt, logging, os, register, time


@register('screenshot')
def _act_screenshot(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        p = s.screenshot_path(page, bool(params.get('full')))
        return {'ok': True, 'data': s.screenshot_data(p),
                'url': page.url, 'title': page.title(), 'ts': int(time.time())}
    return _act_run(s, params, _do)


@register('shot_jpeg')
def _act_shot_jpeg(engine, params):
    """轻量 JPEG 帧：给前端轮询推帧用（体积小、快）。"""
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        p = s.screenshot_jpeg_path(page, params.get('quality') or 80)
        return {'ok': True, 'path': p, 'sig': s.frame_sig(), 'url': page.url}
    return _act_run(s, params, _do)


@register('record_video')
def _act_record_video(engine, params):
    s = engine
    """录像当前页面操作过程（独立 context 录制，结束落盘 webm）。
    参数: action=start 开启录制(可选 url 先导航) / stop 结束并落盘。
    注意：同步 API 下视频只在 context 关闭时写盘，故 stop 通过关闭录制 context 落盘；
    录制 context 与主浏览 context 共享 storage_state（登录态），但标签独立。"""
    def _do():
        act = (params.get('action') or 'start').lower()
        if act == 'start':
            if getattr(s, '_rec_ctx', None):
                return {'ok': False, 'error': '已在录制中，先 action=stop'}
            ctx, page = s._ensure()
            rec_dir = os.path.join(os.path.dirname(s.profile_dir), '..', 'recordings')
            rec_dir = os.path.normpath(rec_dir)
            os.makedirs(rec_dir, exist_ok=True)
            try:
                state = ctx.storage_state()
            except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                state = None
            kw = dict(record_video_dir=rec_dir,
                      record_video_size={'width': 1280, 'height': 720},
                      viewport={'width': 1280, 'height': 720})
            if state:
                kw['storage_state'] = state
            s._rec_ctx = ctx.browser.new_context(**kw)
            # [C6 2026-12-06 alpha] 录制上下文同装运行时导航闸
            _install_nav_guard(s._rec_ctx)
            url = params.get('url')
            p = s._rec_ctx.new_page()
            if url:
                p.goto(url, timeout=60000)
            return {'ok': True, 'started': True, 'note': '录制中，结束请再调 record_video 且 action=stop'}
        if act == 'stop':
            rc = getattr(s, '_rec_ctx', None)
            if not rc:
                return {'ok': False, 'error': '当前没有进行中的录制'}
            path = None
            pages = list(rc.pages)
            try:
                rc.close()  # 视频在 context 关闭时才最终落盘，path 必须在 close 之后取
                for p in pages:
                    try:
                        path = p.video.path()
                    except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                        logging.debug("swallow", exc_info=True)
            finally:
                s._rec_ctx = None
            # 磁盘上限：保留最新 20 个录像
            try:
                vids = sorted(_glob_mod.glob(os.path.join(os.path.dirname(s.profile_dir), '..', 'recordings', '*.webm')),
                              key=_os_mod.path.getmtime)
                for f in vids[:-20]:
                    os.remove(f)
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            return {'ok': True, 'video': path, 'dir': os.path.normpath(os.path.join(os.path.dirname(s.profile_dir), '..', 'recordings'))}
        return {'ok': False, 'error': 'action 仅支持 start/stop'}
    return _act_run(s, params, _do)


@register('ocr')
def _act_ocr(engine, params):
    """识图验证码：selector/ref（页面内元素）或 path（本地图片）。
    滑块：bg=背景图selector + target=滑块图selector → 返回缺口 x 偏移 offset。"""
    s = engine

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = _tgt(page, params)
        bg = params.get('bg')
        tg = params.get('target')
        ocr = _get_ocr()
        # 滑块缺口模式：两张图 slide_match
        if bg and tg:
            b1, _ = _elem_png_b64(_loc(t, {'selector': bg}))
            b2, _ = _elem_png_b64(_loc(t, {'selector': tg}))
            import base64 as _b
            r = ocr.slide_match(_b.b64decode(b2), _b.b64decode(b1), simple_target=True)
            off = int(r['target'][0])
            return {'ok': True, 'mode': 'slide', 'offset_x': off, 'detail': r.get('target')}
        # 文字码模式
        el = _loc(t, params)
        if el is not None:
            b64, _p = _elem_png_b64(el)
        elif params.get('path'):
            with open(params['path'], 'rb') as f:
                raw = f.read()
            import base64 as _b
            b64 = _b.b64encode(raw).decode('ascii')
        else:
            return {'ok': False, 'error': '需要 selector/ref（验证码元素）或 path（图片文件）'}
        import base64 as _b
        text = ocr.classification(_b.b64decode(b64))
        return {'ok': True, 'mode': 'text', 'text': text}
    return _act_run(s, params, _do)


@register('shot_element')
def _act_shot_element(engine, params):
    """元素级截图：只截验证码等小元素，体积小识别准；ocr=True 时顺带返回识别文本。"""
    s = engine

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = _tgt(page, params)
        el = _loc(t, params)
        if el is None:
            return {'ok': False, 'error': '需要 ref 或 selector'}
        try:
            el.wait_for(state='visible', timeout=8000)
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        b64, p = _elem_png_b64(el)
        r = {'ok': True, 'data': b64, 'path': p, 'url': page.url, 'ts': int(time.time())}
        if params.get('ocr'):
            try:
                import base64 as _b
                r['text'] = _get_ocr().classification(_b.b64decode(b64))
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError) as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                r['ocr_error'] = str(e)
        return r
    return _act_run(s, params, _do)
