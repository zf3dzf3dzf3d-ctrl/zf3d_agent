# -*- coding: utf-8 -*-
"""browser_plugin.actions_dom —— 页面交互域（点击/拖拽/填键/上传）。

[20261206 第9组-B2 bravo] 自 engine.py AST 精确搬出（函数体字节级原样），
经 engine.register 挂载注册表；导入 engine 前置完成，无循环导入。
"""

from .engine import PlaywrightError, _act_run, _loc, _snap, _tgt, _want_snapshot, logging, random
from .engine import register


@register('click')
def _act_click(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        if 'x' in params and 'y' in params:
            btn = {'right': 'right', 'middle': 'middle'}.get(params.get('button'), 'left')
            for _ in range(int(params.get('clickCount', 1))):
                page.mouse.click(params['x'], params['y'], button=btn)
            return {'ok': True, 'url': page.url}
        sel = params.get('selector') or ''
        ref = params.get('ref') or ''
        text = params.get('text')
        # frame 穿透：极验等验证码嵌在 iframe 里
        _t = page.frame_locator(params['frame']) if params.get('frame') else page
        if ref:
            # ref 来自最近一次快照注入的 data-zfref，同页面内解析保证原子性；
            # 失效（页面跳转/DOM 重建）时提示重新 snapshot
            loc = '[data-zfref="%s"]' % ref
            try:
                _t.locator(loc).first.click(timeout=8000)
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                return {'ok': False, 'error': 'ref %s 已失效（页面已跳转或 DOM 变化），请重新 snapshot 后再操作' % ref}
        elif text:
            page.get_by_text(text, exact=bool(params.get('exact'))).first.click(timeout=15000)
        elif sel:
            page.click(sel, timeout=15000)
        else:
            return {'ok': False, 'error': '需要 ref 或 selector 或 text 或 x/y'}
        page.wait_for_load_state('domcontentloaded', timeout=15000)
        r = {'ok': True, 'url': page.url}
        if _want_snapshot(params):
            r['snapshot'] = _snap(page) or '(快照不可用)'  # 点击后立刻给新快照，下一步可直接接力
        return r
    return _act_run(s, params, _do)


@register('fill')
def _act_fill(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        sel = params.get('selector') or ''
        ref = params.get('ref') or ''
        if not (sel or ref):
            return {'ok': False, 'error': '需要 ref 或 selector'}
        loc = '[data-zfref="%s"]' % ref if ref else sel
        _t = page.frame_locator(params['frame']) if params.get('frame') else page
        try:
            try:
                page.locator(loc).first.click(timeout=5000)
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)  # 点击聚焦失败不阻断，fill 本身也会定位
            page.fill(loc, params.get('value', ''), timeout=15000)
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            if ref:
                return {'ok': False, 'error': 'ref %s 已失效（页面已跳转或 DOM 变化），请重新 snapshot 后再操作' % ref}
            raise
        return {'ok': True}
    return _act_run(s, params, _do)


@register('press')
def _act_press(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        # 优先对最近操作目标（记录在 params 里，前端传 target ref/selector）或当前焦点元素按 Enter
        ref = params.get('ref') or ''
        sel = params.get('selector') or ''
        target = None
        if ref:
            target = '[data-zfref="%s"]' % ref
        elif sel:
            target = sel
        if target:
            try:
                page.locator(target).first.click(timeout=5000)
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
            try:
                page.locator(target).first.press(params.get('key') or 'Enter', timeout=5000)
                return {'ok': True, 'focused': True}
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
        else:
            # 无目标：对当前焦点元素按（聚焦 body 兜底）
            try:
                page.evaluate("document.activeElement && document.activeElement !== document.body ? document.activeElement : null")
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
        page.keyboard.press(params.get('key') or 'Enter')
        return {'ok': True}
    return _act_run(s, params, _do)


@register('key')
def _act_key(engine, params):
    """按键/文本输入：text=整段文本（含中文，逐字打进当前焦点元素）；
    key=单字符（type）或 Playwright 键名（Enter/Backspace/Control+a…）。"""
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = params.get('text')
        if t:
            # 整段输入（含中文/粘贴文本）：直接 type 到当前焦点元素
            try:
                delay = max(0, min(120, int(params.get('delay') or 12)))
            except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                delay = 12
            page.keyboard.type(str(t), delay=delay)
            return {'ok': True}
        k = params.get('key') or ''
        if len(k) == 1:
            page.keyboard.type(k)
        elif k:
            page.keyboard.press(k)
        # 防锁键保险：释放可能卡住的修饰键（press 内部 down+up，但异常中断可能残留 down 状态）
        for _mk in ('Control', 'Shift', 'Alt', 'Meta'):
            try:
                page.keyboard.up(_mk)
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
        return {'ok': True}
    return _act_run(s, params, _do)


@register('upload_file')
def _act_upload_file(engine, params):
    s = engine
    """向页面 file input 上传本地文件。
    参数: path=本地文件绝对路径(必填); selector=目标 input 选择器(可选, 默认 input[type=file])。"""
    def _do():
        ctx, page = s._ensure()
        return s.upload_file(selector=params.get('selector'), path=params.get('path'))
    return _act_run(s, params, _do)


@register('drag')
def _act_drag(engine, params):
    """真实鼠标拖拽（trusted 事件）：selector/ref 定位滑块，distance=水平拖动像素，
    或 target_selector/target_x 指定终点；轨迹带缓动+2~6px 过冲回拉，模拟人手。"""
    s = engine

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = _tgt(page, params)
        el = _loc(t, params)
        if el is None:
            return {'ok': False, 'error': '需要 ref 或 selector 定位拖拽起点'}
        try:
            el.wait_for(state='visible', timeout=8000)
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        box = el.bounding_box()
        if not box:
            return {'ok': False, 'error': '目标不可见或无 bounding_box'}
        sx = box['x'] + box['width'] / 2
        sy = box['y'] + box['height'] / 2
        # 终点计算
        if params.get('target_selector'):
            tb = t.locator(params['target_selector']).first.bounding_box()
            dx = tb['x'] + tb['width'] / 2 - sx
        elif params.get('target_x') is not None:
            dx = float(params['target_x']) - sx
        else:
            dx = float(params.get('distance') or 0)
        if not dx:
            return {'ok': False, 'error': '需要 distance 或 target_selector/target_x'}
        m = page.mouse
        m.move(sx, sy)
        m.down()
        # 缓动轨迹：先快后慢 + 抖动 + 过冲回拉
        total = int(abs(dx))
        direction = 1 if dx > 0 else -1
        steps = max(12, min(45, total // 6 or 12))
        moved = 0.0
        overshoot = min(6.0, max(2.0, total * 0.02))
        for i in range(1, steps + 1):
            # ease-out：前段快后段慢
            ratio = 1 - (1 - i / steps) ** 2
            jitter = random.uniform(-1.5, 1.5)
            moved = dx * ratio + jitter
            m.move(sx + moved, sy + random.uniform(-1.2, 1.2))
            page.wait_for_timeout(random.randint(8, 24))
        # 过冲再回拉
        m.move(sx + moved + direction * overshoot, sy)
        page.wait_for_timeout(random.randint(40, 90))
        m.move(sx + dx, sy)
        page.wait_for_timeout(random.randint(60, 140))
        m.up()
        return {'ok': True, 'from_x': sx, 'moved': dx, 'url': page.url}
    return _act_run(s, params, _do)
