# -*- coding: utf-8 -*-
"""
engine_x2 —— 浏览器自动化二期动作包（浏览器攻坚二期 bravo 席）

一期 engine_x.py 零改动；本文件零侵入覆盖/扩展：
  * snapshot 双档升级：override 覆盖内置 snapshot，默认 compact 省 token，full=1 全量
  * har_record：context 级 recordHar 真·保真 HAR 录制（复用 _rec_ctx 独立 context 模式）
  * observe / act / extract：Stagehand 三原语对标
  * human_click / human_type：ghost-cursor 对标（贝塞尔轨迹+非匀速步进+落点微偏）
  * smart_click/smart_fill 覆盖升级：五级链全败后规则级兜底（滚入视野重试+强制点击）
  * actions_doc：D2 动态 schema 联动（AI 可查最新动作全集+用法）
  * download_check：下载落盘验证/路径查询（对已有 _on_download 基建的验收动作）

零侵入纪律：engine.py / engine_x.py 一行不改；卸载 = 删 __init__ 里 import engine_x2 一行。
"""
import json
import logging
import math
import os
import random
import time

from . import engine
from .engine import register, PlaywrightError

log = logging.getLogger('browser_x2')

_SNAP_COMPACT_MAX_LINES = 60   # compact 档行数上限，超出截断并提示 full=1
_ACT_SETTLE_DEFAULT_MS = 1200  # act 派发后默认 settle 等待
_HUMAN_STEP_MS = (6, 22)       # 鼠标每步间隔随机区间 ms
_HUMAN_JITTER = 1.6            # 每步随机抖动半径 px
_HUMAN_LANDOFF = 2.0           # 落点微偏半径 px
_HUMAN_TYPES_PER_TICK = (1, 4) # human_type 每次派发敲击数区间


# ============ 1. snapshot 双档升级（override 覆盖内置版） ============
_SNAP_COMPACT_JS = (
    "() => {"
    "  const out = []; let n = 0;"
    "  const sels = 'a[href],button,input,select,textarea,[role=button],[role=link],"
    "[role=tab],[role=checkbox],[role=textbox],[role=combobox],[onclick]';"
    "  document.querySelectorAll(sels).forEach(el => {"
    "    if (n >= 150) return;"
    "    const st = getComputedStyle(el);"
    "    const r = el.getBoundingClientRect();"
    "    if (r.width < 2 || r.height < 2 || st.visibility === 'hidden' || st.display === 'none') return;"
    "    const label = (el.innerText || el.value || el.getAttribute('aria-label') ||"
    "                   el.getAttribute('name') || el.placeholder || el.getAttribute('title') || el.alt || '')"
    "                  .trim().slice(0, 60).replace(/\\s+/g, ' ');"
    "    const tag = el.tagName.toLowerCase();"
    "    const type = (el.getAttribute('type') || '').toLowerCase();"
    "    let role = el.getAttribute('role');"
    "    if (!role) {"
    "      if (tag === 'a') role = 'link';"
    "      else if (tag === 'button' || (tag === 'input' && ['button','submit'].includes(type))) role = 'button';"
    "      else if (tag === 'input' || tag === 'textarea') role = 'textbox' + (type ? ':' + type : '');"
    "      else if (tag === 'select') role = 'combobox';"
    "      else role = tag;"
    "    }"
    "    const ref = 'e' + (++n);"
    "    el.setAttribute('data-zfref', ref);"
    "    out.push('- ' + role + ' \"' + (label || '(无文字)') + '\" [ref=' + ref + ']');"
    "  });"
    "  return out.join('\\n') || '(页面无可交互元素)';"
    "}"
)


def _snap_compact(page):
    """compact 档快照：与原版同格式（ref 语义完全兼容），仅去几何采样差异。"""
    try:
        return page.evaluate(_SNAP_COMPACT_JS)
    except PlaywrightError:
        return None


@register('snapshot', override=True)
def _act_snapshot_v2(engine_s, params):
    """快照 v2：默认 compact 档（省 token，行式 ref 清单），full=1 逃生到原版全量。
    行格式与原版完全一致：- role "label" [ref=eN]，click/fill 的 ref 直接兼容。"""
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        full = str(params.get('full', '0')).lower() in ('1', 'true', 'yes')
        snap = engine._snap(page) if full else _snap_compact(page)
        meta = {'mode': 'full' if full else 'compact'}
        if isinstance(snap, str):
            lines = snap.count('\n') + 1 if snap else 0
            if not full and lines > _SNAP_COMPACT_MAX_LINES:
                kept = '\n'.join(snap.split('\n')[:_SNAP_COMPACT_MAX_LINES])
                snap = kept + '\n…(共 %d 行，已截断；需要全部请传 full=1)' % lines
                meta['truncated'] = True
                meta['total_lines'] = lines
            meta['lines'] = lines
        return {'ok': True, 'url': page.url, 'title': page.title(),
                'snapshot': snap if snap is not None else '(快照失败，可用 content 兜底)',
                'meta': meta}
    return engine._act_run(s, params, _do)


# ============ 2. har_record —— context 级保真 HAR 录制 ============
@register('har_record')
def _act_har_record(engine_s, params):
    """Playwright recordHar 真录制：start 新开录制 context（独立标签共享登录态），
    stop 关闭 context 落盘标准 HAR 1.2（含请求头/响应头/时序，保真度远超 net_dump 拼装）。
    参数：action=start|stop(默认 start)，url=start 时可选先导航，path=stop 时落盘路径(可选)。"""
    s = engine_s

    def _do():
        act = (params.get('action') or 'start').lower()
        if act == 'start':
            if getattr(s, '_har_ctx', None):
                return {'ok': False, 'error': '已在 HAR 录制中，先 action=stop'}
            ctx, page = s._ensure()
            har_dir = os.path.join(os.path.dirname(s.profile_dir), '..', 'har')
            har_dir = os.path.normpath(har_dir)
            os.makedirs(har_dir, exist_ok=True)
            try:
                state = ctx.storage_state()
            except (AttributeError, TypeError):
                state = None
            kw = dict(record_har_path=os.path.join(
                har_dir, 'har_%d.har' % int(time.time())))
            if state:
                kw['storage_state'] = state
            s._har_ctx = ctx.browser.new_context(**kw)
            s._har_path = kw['record_har_path']
            p = s._har_ctx.new_page()
            url = params.get('url')
            if url:
                p.goto(url, timeout=60000)
            return {'ok': True, 'started': True, 'dir': har_dir,
                    'note': 'HAR 录制中（独立标签页），结束请再调 har_record 且 action=stop'}
        if act == 'stop':
            hc = getattr(s, '_har_ctx', None)
            if not hc:
                return {'ok': False, 'error': '当前没有进行中的 HAR 录制'}
            path = getattr(s, '_har_path', None)
            try:
                hc.close()  # HAR 在 context 关闭时才最终写盘
            finally:
                s._har_ctx = None
                s._har_path = None
            if not path:
                # 兜底：record_har_path 模式下文件名已知，找不到再扫目录
                har_dir = os.path.join(os.path.dirname(s.profile_dir), '..', 'har')
                har_dir = os.path.normpath(har_dir)
                try:
                    import glob as _glob
                    hars = sorted(_glob.glob(os.path.join(har_dir, '*.har')), key=os.path.getmtime)
                    if hars:
                        path = hars[-1]
                except (OSError, ValueError):
                    pass
            entries = None
            if path and os.path.exists(path):
                try:
                    with open(path, 'r', encoding='utf-8') as f:
                        entries = len(json.load(f).get('log', {}).get('entries', []))
                except (OSError, ValueError):
                    entries = None
            return {'ok': True, 'path': path, 'entries': entries,
                    'note': '保真 HAR 已落盘，含请求头/时序，可导入 Chrome DevTools 回放'}
        return {'ok': False, 'error': 'action 仅支持 start/stop'}
    return engine._act_run(s, params, _do)


# ============ 3. observe / act / extract —— Stagehand 三原语 ============
_OBSERVE_JS = (
    "() => {"
    "  const out = []; let n = 0;"
    "  const sels = 'a[href],button,input,select,textarea,[role],[onclick],[tabindex]:not([tabindex=\"-1\"])';"
    "  document.querySelectorAll(sels).forEach(el => {"
    "    if (n >= 80) return;"
    "    const st = getComputedStyle(el);"
    "    const r = el.getBoundingClientRect();"
    "    if (r.width < 2 || r.height < 2 || st.visibility === 'hidden' || st.display === 'none') return;"
    "    const tag = el.tagName.toLowerCase();"
    "    const type = (el.getAttribute('type') || '').toLowerCase();"
    "    let role = el.getAttribute('role');"
    "    if (!role) {"
    "      if (tag === 'a') role = 'link';"
    "      else if (tag === 'button' || (tag === 'input' && ['button','submit'].includes(type))) role = 'button';"
    "      else if (tag === 'input' || tag === 'textarea') role = 'textbox' + (type ? ':' + type : '');"
    "      else if (tag === 'select') role = 'combobox';"
    "      else role = tag;"
    "    }"
    "    const label = (el.innerText || el.value || el.getAttribute('aria-label') ||"
    "                   el.getAttribute('name') || el.placeholder || el.getAttribute('title') || el.alt || '')"
    "                  .trim().slice(0, 80).replace(/\\s+/g, ' ');"
    "    const ref = 'e' + (++n);"
    "    el.setAttribute('data-zfref', ref);"
    "    out.push({ref: ref, role: role, label: label, tag: tag,"
    "              href: (tag === 'a' && el.href) ? el.href.slice(0, 200) : '',"
    "              placeholder: el.placeholder || '', value: (tag === 'input' && type !== 'password') ? String(el.value || '').slice(0, 80) : ''});"
    "  });"
    "  return out;"
    "}"
)


@register('observe')
def _act_observe(engine_s, params):
    """结构化观察（Stagehand observe 对标）：返回可交互元素 JSON 清单
    [{ref, role, label, tag, href, placeholder, value}]，比 snapshot 行式更适合 AI 推理。"""
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        try:
            items = page.evaluate(_OBSERVE_JS)
        except PlaywrightError as e:
            return {'ok': False, 'error': 'observe 失败: %s' % str(e)[:200]}
        return {'ok': True, 'url': page.url, 'title': page.title(),
                'count': len(items or []), 'elements': items or []}
    return engine._act_run(s, params, _do)


@register('act')
def _act_act(engine_s, params):
    """自然语言动作原语（Stagehand act 对标）：
    action=click|fill|press|scroll|check|uncheck|select，配合 ref/selector/text 定位
    （复用 smart 五级自愈链，规则兜底），value 用于 fill/select，option 用于 select。
    派发后自动 settle 等待（可传 settle_ms 覆盖）。"""
    s = engine_s

    def _do():
        from .engine_x import _smart_loc  # 复用一期五级自愈定位
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = engine._tgt(page, params)
        act = (params.get('action') or 'click').lower()
        el, used = _smart_loc(t, params)
        if el is None:
            return {'ok': False, 'error': 'act 定位失败：ref/selector/text 均未命中（建议先 observe）',
                    'action': act}
        timeout = max(1000, min(int(params.get('timeout') or 10000), 30000))
        try:
            if act == 'click':
                el.click(timeout=timeout)
            elif act == 'fill':
                el.fill(str(params.get('value') or ''), timeout=timeout)
            elif act == 'press':
                el.press(str(params.get('key') or 'Enter'), timeout=timeout)
            elif act == 'scroll':
                el.scroll_into_view_if_needed(timeout=timeout)
            elif act in ('check', 'uncheck'):
                (el.check if act == 'check' else el.uncheck)(timeout=timeout)
            elif act == 'select':
                el.select_option(str(params.get('option') or params.get('value') or ''), timeout=timeout)
            else:
                return {'ok': False, 'error': 'action 仅支持 click/fill/press/scroll/check/uncheck/select'}
        except PlaywrightError as e:
            return {'ok': False, 'error': 'act 执行失败: %s' % str(e)[:200], 'used': used, 'action': act}
        settle = max(0, min(int(params.get('settle_ms') or _ACT_SETTLE_DEFAULT_MS), 10000))
        engine._wait_idle(page, settle)
        r = {'ok': True, 'used': used, 'action': act, 'url': page.url}
        if act in ('click', 'press') and engine._want_snapshot(params):
            try:
                r['snapshot'] = _snap_compact(page)
            except (PlaywrightError, TypeError):
                r['snapshot'] = None
        return r
    return engine._act_run(s, params, _do)


@register('extract')
def _act_extract(engine_s, params):
    """结构化数据抽取原语（Stagehand extract 对标）：
    selector=容器选择器(可选,默认全文)，fields=逗号分隔字段名提示(可选)。
    返回 {text, items}：text 为容器内文本，items 为容器内链接/按钮结构化列表。"""
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        sel = params.get('selector')
        fields = [f.strip() for f in str(params.get('fields') or '').split(',') if f.strip()]
        js = (
            "(sel) => {"
            "  const root = sel ? document.querySelector(sel) : document.body;"
            "  if (!root) return null;"
            "  const text = (root.innerText || '').slice(0, 12000);"
            "  const links = [];"
            "  root.querySelectorAll('a[href]').forEach(a => {"
            "    if (links.length >= 60) return;"
            "    const t = (a.innerText || '').trim().slice(0, 80);"
            "    if (t) links.push({text: t, href: a.href.slice(0, 300)});"
            "  });"
            "  const inputs = [];"
            "  root.querySelectorAll('input,textarea,select').forEach(i => {"
            "    if (inputs.length >= 40) return;"
            "    inputs.push({tag: i.tagName.toLowerCase(), name: i.name || '',"
            "                 type: i.getAttribute('type') || '', placeholder: i.placeholder || ''});"
            "  });"
            "  return {text: text, links: links, inputs: inputs};"
            "}"
        )
        try:
            data = page.evaluate(js, sel)
        except PlaywrightError as e:
            return {'ok': False, 'error': 'extract 失败: %s' % str(e)[:200]}
        if data is None:
            return {'ok': False, 'error': '容器未找到: %s' % sel}
        return {'ok': True, 'url': page.url, 'fields': fields,
                'text': data.get('text', ''), 'links': data.get('links', []),
                'inputs': data.get('inputs', [])}
    return engine._act_run(s, params, _do)


# ============ 4. human_click / human_type —— 人性化鼠标键盘 ============
def _quad_bezier(p0, p1, p2, t):
    """二次贝塞尔插值。"""
    mt = 1.0 - t
    x = mt * mt * p0[0] + 2 * mt * t * p1[0] + t * t * p2[0]
    y = mt * mt * p0[1] + 2 * mt * t * p1[1] + t * t * p2[1]
    return x, y


def _human_move(page, tx, ty, s=None):
    """ghost-cursor 对标：贝塞尔轨迹 + 非匀速步进 + 随机抖动 + 落点微偏。
    s 为会话对象（可选）：维护 _human_pos 位置缓存（Playwright py 无 mouse.position）。"""
    cur = getattr(s, '_human_pos', None) or (0.0, 0.0)
    x0, y0 = float(cur[0]), float(cur[1])
    dx, dy = tx - x0, ty - y0
    dist = math.hypot(dx, dy)
    if dist < 2:
        page.mouse.move(tx + random.uniform(-_HUMAN_LANDOFF, _HUMAN_LANDOFF),
                        ty + random.uniform(-_HUMAN_LANDOFF, _HUMAN_LANDOFF))
        return
    # 控制点：垂直于连线方向随机偏移，产生弧形轨迹
    bend = random.uniform(-dist * 0.25, dist * 0.25)
    cx = x0 + dx * 0.5 - (dy / dist) * bend
    cy = y0 + dy * 0.5 + (dx / dist) * bend
    steps = max(8, min(int(dist / random.uniform(6.0, 14.0)) + random.randint(4, 9), 90))
    for i in range(steps + 1):
        # 非匀速：先慢后快再慢（ease-in-out），加随机相位
        t = i / float(steps)
        te = t * t * (3 - 2 * t) + random.uniform(-0.012, 0.012)
        te = max(0.0, min(1.0, te))
        x, y = _quad_bezier((x0, y0), (cx, cy), (tx, ty), te)
        x += random.uniform(-_HUMAN_JITTER, _HUMAN_JITTER)
        y += random.uniform(-_HUMAN_JITTER, _HUMAN_JITTER)
        try:
            page.mouse.move(x, y)
        except PlaywrightError:
            return
        time.sleep(random.uniform(*_HUMAN_STEP_MS) / 1000.0)
    # 落点微偏（人手不可能像素级精确）
    fx = tx + random.uniform(-_HUMAN_LANDOFF, _HUMAN_LANDOFF)
    fy = ty + random.uniform(-_HUMAN_LANDOFF, _HUMAN_LANDOFF)
    page.mouse.move(fx, fy)
    if s is not None:
        try:
            s._human_pos = (fx, fy)
        except (AttributeError, TypeError):
            pass


def _human_center(page, el):
    """取元素中心视口坐标（滚动进入视野后）。"""
    try:
        el.scroll_into_view_if_needed(timeout=3000)
    except PlaywrightError:
        pass
    box = el.bounding_box()
    if not box:
        return None
    return box['x'] + box['width'] / 2.0, box['y'] + box['height'] / 2.0


@register('human_click')
def _act_human_click(engine_s, params):
    """人性化点击：贝塞尔轨迹移动 + 落点微偏 + 按下前随机延迟，模拟真人鼠标。
    定位参数与 smart_click 一致（ref/selector/text 五级自愈链）。"""
    s = engine_s

    def _do():
        from .engine_x import _smart_loc
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = engine._tgt(page, params)
        el, used = _smart_loc(t, params)
        if el is None:
            return {'ok': False, 'error': 'human_click 定位失败：ref/selector/text 均未命中'}
        pos = _human_center(page, el)
        if pos is None:
            return {'ok': False, 'error': '元素不可见（无 bounding box）', 'used': used}
        _human_move(page, pos[0], pos[1], s=s)
        time.sleep(random.uniform(0.04, 0.16))  # 按下前犹豫
        try:
            page.mouse.down()
            time.sleep(random.uniform(0.02, 0.09))  # 按住时长
            page.mouse.up()
        except PlaywrightError as e:
            return {'ok': False, 'error': '鼠标点击失败: %s' % str(e)[:200], 'used': used}
        engine._wait_idle(page, _ACT_SETTLE_DEFAULT_MS)
        return {'ok': True, 'used': used, 'url': page.url,
                'note': '人性化轨迹点击完成（贝塞尔+抖动+微偏）'}
    return engine._act_run(s, params, _do)


@register('human_type')
def _act_human_type(engine_s, params):
    """人性化输入：逐字符按真实节奏派发（随机 1~4 连击+间歇），点击聚焦也走人类轨迹。
    参数：text/value=要输入的内容，clear=1 先清空，定位同 smart 链。"""
    s = engine_s

    def _do():
        from .engine_x import _smart_loc
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = engine._tgt(page, params)
        el, used = _smart_loc(t, params)
        if el is None:
            return {'ok': False, 'error': 'human_type 定位失败：ref/selector/text 均未命中'}
        val = str(params.get('text') if params.get('text') is not None
                  else params.get('value') or '')
        if str(params.get('clear', '1')).lower() in ('1', 'true', 'yes'):
            try:
                el.fill('', timeout=3000)
            except PlaywrightError:
                pass
        pos = _human_center(page, el)
        if pos is not None:
            _human_move(page, pos[0], pos[1], s=s)
        try:
            el.click(timeout=3000)
        except PlaywrightError:
            pass
        typed = 0
        i = 0
        while i < len(val):
            burst = random.randint(*_HUMAN_TYPES_PER_TICK)
            for ch in val[i:i + burst]:
                try:
                    page.keyboard.type(ch, delay=random.randint(18, 95))
                    typed += 1
                except PlaywrightError:
                    break
            i += burst
            if i < len(val):
                time.sleep(random.uniform(0.05, 0.28))  # 词间间歇
        return {'ok': True, 'used': used, 'typed': typed, 'len': len(val), 'url': page.url}
    return engine._act_run(s, params, _do)


# ============ 5. smart_click / smart_fill 覆盖升级：规则级兜底 ============
def _rule_rescue(page, el, params):
    """五级链全败后的规则级兜底：滚入视野 → 常规点击 → 强制点击（JS 派发）。
    返回 (ok:bool, used:str)。"""
    try:
        el.scroll_into_view_if_needed(timeout=2000)
    except PlaywrightError:
        pass
    timeout = max(1000, min(int(params.get('timeout') or 10000), 30000))
    try:
        el.click(timeout=timeout)
        return True, 'rescue:visible_click'
    except PlaywrightError:
        pass
    try:
        el.evaluate("el => el.click()")  # DOM 级强制派发（绕过遮挡检测）
        return True, 'rescue:js_force_click'
    except PlaywrightError as e:
        log.debug('rule rescue failed: %s', e)
        return False, None


@register('smart_click', override=True)
def _act_smart_click_v2(engine_s, params):
    """smart_click v2：五级自愈链 + 全败后规则级兜底（滚入视野重试/强制点击）。
    兜底也失败才报错，并附 hint 引导 observe 重定位。"""
    s = engine_s

    def _do():
        from .engine_x import _smart_loc
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = engine._tgt(page, params)
        el, used = _smart_loc(t, params)
        if el is None:
            # —— 规则级兜底最后一搏：纯坐标盲点（text 猜测无望时提示 observe）——
            return {'ok': False,
                    'error': '自愈定位失败：ref/selector/text 均未命中',
                    'hint': '页面可能已大幅改版，建议先调 observe 获取结构化元素清单后用 ref 重试',
                    'observe_tip': 'browser_control action=observe'}
        ok2, used2 = _rule_rescue(page, el, params)
        if not ok2:
            return {'ok': False, 'error': '点击失败（含规则兜底均失败）', 'used': used,
                    'hint': '元素可能被遮挡/在 iframe/在 shadow DOM，可尝试 frame 参数或人工检查'}
        engine._wait_idle(page, _ACT_SETTLE_DEFAULT_MS)
        return {'ok': True, 'used': used2 or used, 'url': page.url,
                'snapshot': engine._snap(page) if engine._want_snapshot(params) else None}
    return engine._act_run(s, params, _do)


@register('smart_fill', override=True)
def _act_smart_fill_v2(engine_s, params):
    """smart_fill v2：五级自愈链 + 失败后规则兜底（滚入视野重试 + JS 设值+事件派发）。"""
    s = engine_s

    def _do():
        from .engine_x import _smart_loc
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        t = engine._tgt(page, params)
        el, used = _smart_loc(t, params)
        if el is None:
            return {'ok': False, 'error': '自愈定位失败：ref/selector/text 均未命中',
                    'hint': '建议先调 observe 获取结构化元素清单后用 ref 重试'}
        val = str(params.get('value') if params.get('value') is not None else '')
        timeout = max(1000, min(int(params.get('timeout') or 10000), 30000))
        try:
            el.fill(val, timeout=timeout)
        except PlaywrightError:
            used = used + '+scrollretry'
            try:
                el.scroll_into_view_if_needed(timeout=2000)
                el.fill(val, timeout=timeout)
            except PlaywrightError:
                used = used + ':js_setvalue'
                try:
                    js = ("(el, v) => {"
                          "  let done = false;"
                          "  try {"
                          "    let proto = el.constructor && el.constructor.prototype;"
                          "    while (proto && !Object.getOwnPropertyDescriptor(proto, 'value')) "
                          "      proto = Object.getPrototypeOf(proto);"
                          "    const d = proto && Object.getOwnPropertyDescriptor(proto, 'value');"
                          "    if (d && d.set) { d.set.call(el, v); done = true; }"
                          "  } catch (e) {}"
                          "  if (!done) el.value = v;"  # JS 赋值不受 readonly/disabled 键盘限制
                          "  el.dispatchEvent(new Event('input', {bubbles: true}));"
                          "  el.dispatchEvent(new Event('change', {bubbles: true}));"
                          "}")
                    el.evaluate(js, val)
                except PlaywrightError as e:
                    return {'ok': False, 'error': '填写失败（含规则兜底）: %s' % str(e)[:200],
                            'used': used}
        # 值校验（React 受控组件场景：fill 报成功但值被框架重置）→ 不符则 JS 原生 setter 兜底
        try:
            if el.input_value(timeout=2000) != val:
                js = ("(el, v) => {"
                      "  const setter = Object.getOwnPropertyDescriptor("
                      "    el.constructor.prototype, 'value').setter;"
                      "  setter.call(el, v);"
                      "  el.dispatchEvent(new Event('input', {bubbles: true}));"
                      "  el.dispatchEvent(new Event('change', {bubbles: true}));"
                      "}")
                el.evaluate(js, val)
                if used.find('rescue') < 0:
                    used = used + '+rescue:js_setvalue'
                ok_final = el.input_value(timeout=2000) == val
                return {'ok': ok_final, 'used': used, 'value_len': len(val), 'url': page.url,
                        'note': None if ok_final else '兜底后值仍不符（框架强管控）'}
        except PlaywrightError:
            pass  # input_value 不可用（非文本控件）则跳过校验
        return {'ok': True, 'used': used, 'value_len': len(val), 'url': page.url}
    return engine._act_run(s, params, _do)


# ============ 6. actions_doc —— D2 动态 schema 联动 ============
_ACTION_DOCS = {
    'dialogs': 'mode=accept|dismiss|manual, prompt_text=（prompt 自动填文，≤500字）——对话框自动处理',
    'api_call': 'url, method=GET|POST|…, headers={}, body=——带页面登录态发 HTTP（自动携 cookies/UA，过出域闸门）',
    'emulate': 'device=|geolocation={lat,lng}|locale=|timezone=——设备/地理/语言/时区仿真（新开页面生效）',
    'smart_wait': 'mode=network|selector|ms, selector=, ms=, url=（导航+等待一步到位），超时熔断 settled=false',
    'smart_click': 'ref|selector|text 五级自愈 + 规则兜底（滚入视野/强制点击）',
    'smart_fill': 'ref|selector|text + value；失败时 JS 设值兜底（兼容 React 受控组件）',
    'har_export': 'path=（可选）——net_dump 环形缓冲导出 HAR 1.2（快速轻量）',
    'har_record': 'action=start|stop, url=, path=——recordHar 真录制保真 HAR（含请求头/时序）',
    'snapshot': 'full=0|1, index=, selector=——v2 默认 compact 省 token；full=1 全量逃生',
    'observe': 'index=——结构化元素清单 [{ref,role,label,tag,href,placeholder,value}]（Stagehand 对标）',
    'act': 'action=click|fill|press|scroll|check|uncheck|select, ref|selector|text, value=, key=, option=, settle_ms=',
    'extract': 'selector=容器, fields=字段提示——抽取 {text, links[], inputs[]}',
    'human_click': 'ref|selector|text——人性化鼠标点击（贝塞尔轨迹+抖动+微偏，反自动化检测）',
    'human_type': 'text|value, clear=1——人性化逐字输入（真实节奏+词间间歇）',
    'download_check': 'limit=——查询下载落盘记录与保存目录（验证下载是否成功）',
    'download_list': 'limit=——（内置）下载记录',
    'shadow_deep': 'mode=tree(默认)|html|node, text=搜文本, backend_node_id=, max_lines=, click=——closed shadow DOM 穿透（CDP DOM.getDocument depth=-1 pierce）：穿透树/outerHTML/视口坐标+闭影直击',
    'net_capture': 'mode=on|off|status|list|clear, keyword=URL过滤, max_body_mb=——network 响应体全量落盘 private/browser_net/<会话>/',
    'tab_group': 'mode=list|close|reload|close_others, url=子串匹配, include_active=——标签组批量管理：域名聚合分组/批量关/批量刷新/留一关余（活动页默认保护）',
    'vclick': 'mode=save|match, template=名, image=路径, rect=[x,y,w,h], threshold=0.82, click=——视觉定位兜底：截图模板匹配（FFT-NCC+低方差RGB均值）+人性行为轨迹点击',
}


@register('actions_doc')
def _act_actions_doc(engine_s, params):
    """D2 动态文档：返回当前引擎全部动作全集 + 关键动作用法（免记 schema，即查即用）。"""
    def _do():
        acts = engine.list_actions()
        docs = {a: _ACTION_DOCS[a] for a in acts if a in _ACTION_DOCS}
        return {'ok': True, 'total': len(acts), 'actions': acts,
                'docs': docs, 'note': 'docs 只列关键新动作用法；全部动作可经通用透传直达'}
    return _do()


# ============ 7. download_check —— 下载验收动作 ============
@register('download_check')
def _act_download_check(engine_s, params):
    """查询本会话下载落盘记录（复用内置 _on_download 基建），支持 wait_s 等待新下载完成。
    参数：limit=条数(默认10)，wait_s=最多等待秒数(默认0不等待)。"""
    s = engine_s

    def _do():
        limit = max(1, min(int(params.get('limit') or 10), 100))
        wait_s = max(0, min(float(params.get('wait_s') or 0), 30))
        deadline = time.time() + wait_s
        last_n = -1
        while True:
            r = s.download_list(limit=limit)
            n = len(r.get('list') or [])
            if n != last_n or time.time() >= deadline:
                break
            last_n = n
            time.sleep(0.5)
        r = s.download_list(limit=limit)
        r['ok'] = True
        r['dir'] = r.get('dir') or getattr(s, '_dl_dir', None)
        return r
    return engine._act_run(s, params, _do)
