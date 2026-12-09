# -*- coding: utf-8 -*-
"""engine_x3 -- 三期动作包（浏览器攻坚三期 bravo 席，2026-12-05）

一期 engine_x.py（7 动作）/ 二期 engine_x2.py（11 注册）零改动；本文件零侵入挂载：
卸载 = 删 __init__.py 里 import engine_x3 一行。

七件能力（对标 Playwright-MCP / Stagehand / browser-use / Chrome DevTools MCP）：
  1. frame 穿透：snapshot/observe/act/extract/smart_click/smart_fill/human_click/
     human_type 八动作支持 frame 参数（frame:名字 或 frame=数字序号），跨 iframe 定位操作。
     匿名 iframe 按 index 匿名访问——AI 可先 snapshot 全量看 frame 清单再指名操作。
  Same-origin 闸门纪律：只透传给 Playwright 定位 API，不注入 JS 绕同源。
  2. shadow DOM 穿透：smart 定位链新增第 6 级 deep（JS 递归深查穿 shadowRoot），
     _smart_loc 五级失败后自动 deep 兜底；smart_click/fill 返回 used 链含 deep 标记。
  3. stealth 开关：stealth 动作（mode=on/off/status），init 脚本注入指纹伪装
     （webdriver/语言/插件数组/权限探针）；on 已加载页面即时生效，新页面自动携带。
  4. route_mock：网络拦截（mode=on/off/list），pattern 通配 url 匹配，mock 响应。
  5. storage：cookies 读写清 + localStorage/sessionStorage 读写清。
  6. cdp：CDP 螺命令直通（危险命令黑名单，browser-use 对标）。
   cdp 动作经危险命令黑名单拦截（	RuntimeError/ClassCastError 等破坏性域拉黑）。
  7. pdf 导出 + aria_snapshot 无障碍树（Playwright aria_snapshot 对标）。
"""
from . import engine
from .engine import register, PlaywrightError
import os
import time
import random
from .engine_x2 import (_snap_compact, _ACT_SETTLE_DEFAULT_MS,
                        _HUMAN_TYPES_PER_TICK, _SNAP_COMPACT_MAX_LINES)

# ============ 工具：frame 解析 ============


def _frame_of(page, params):
    """按 params.frame 取目标 Frame；缺省主文档。frame:name 或 frame=N 序号。"""
    f = params.get('frame')
    if f is None or f == '' or f == 'main':
        return page
    if isinstance(f, int) or (isinstance(f, str) and f.isdigit()):
        idx = int(f)
        try:
            return page.frames[idx]
        except IndexError:
            raise PlaywrightError('frame 序号越界: %d（可用 frames 动作查清单）' % idx)
    name = str(f)
    for fr in page.frames:
        if fr.name == name:
            return fr
    raise PlaywrightError('frame 未找到: %s（可用 frames 动作查清单）' % name)


# ============ 工具：shadow DOM 深查 JS（零反斜杠设计） ============

_DEEP_JS = (
    "() => {"
    " const q = document.querySelector('%s');"
    " if (q) return q;"
    " const out = [];"
    " const walk = (root) => {"
    "  if (out.length) return;"
    "  const all = root.querySelectorAll('*');"
    "  for (const el of all) {"
    "   if (el.shadowRoot) {"
    "    const hit = el.shadowRoot.querySelector('%s');"
    "    if (hit) { out.push(hit); return; }"
    "    walk(el.shadowRoot);"
    "    if (out.length) return;"
    "   }"
    "  }"
    " };"
    " walk(document);"
    " return out[0] || null;"
    "}"
)


def _deep_sel_js(selector):
    """生成穿 shadowRoot 的深查 JS（selector 内单引号须先转义）。"""
    safe = selector.replace("'", "\\'")
    return _DEEP_JS % (safe, safe)


# ============ 挂接：smart 定位链第 6 级 deep（shadow 穿透） ============

_DEEP_LOC_KEY = '__zf3_deep_loc'


def _smart_loc_deep(page, t):
    """x1 _smart_loc 五级失败后的 deep 兜底：穿 shadowRoot 深查。

    返回 (element_handle, used_str)；全失败返回 (None, used_str)。
    deep 命中的 handle 来自 evaluate_handle，click/fill 等 ElementHandle API 直接可用。
    """
    sel = t
    # t 可能是裸文本而非选择器——deep 层只处理形似选择器的串（含 . # [ : = 等特征）
    looks_like_sel = any(ch in t for ch in ('.', '#', '[', ':', '=')) or ' ' in t
    if not looks_like_sel:
        # 文本串退化为属性包含匹配（aria-label/placeholder/title）
        sel = '[aria-label*="%s"],[placeholder*="%s"],[title*="%s"]' % (t, t, t)
    js = _deep_sel_js(sel)
    if page is None:
        return None, 'deep:skip(no-page)'
    try:
        handle = page.evaluate_handle(js)
    except PlaywrightError:
        return None, 'deep:err'
    try:
        as_el = handle.as_element()
    except Exception:
        as_el = None
    if as_el is None:
        return None, 'deep:miss'
    return as_el, 'deep'


# ============ frames 动作：全 frame 清单（穿透前置侦察） ============


@register('frames')
def _act_frames(engine_s, params):
    """列出当前页全部 frame（index/name/url），供 frame 参数指名用。"""
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        rows = []
        for i, fr in enumerate(page.frames):
            rows.append({'index': i, 'name': fr.name or '',
                         'url': (fr.url or '')[:200],
                         'is_main': fr is page.main_frame})
        return {'ok': True, 'url': page.url, 'frames': rows,
                'note': '操作跨 iframe 元素时传 frame=名字 或 frame=序号'}
    return engine._act_run(s, params, _do)


# ============ stealth 动作：指纹伪装开关 ============

_STEALTH_INIT_JS = (
    "Object.defineProperty(navigator,'webdriver',{get:()=>undefined});"
    "Object.defineProperty(navigator,'languages',{get:()=>['zh-CN','zh','en']});"
    "Object.defineProperty(navigator,'plugins',{get:()=>[{name:'Chrome PDF Plugin'},"
    "{name:'Chrome PDF Viewer'},{name:'Native Client'}]});"
    "window.chrome={runtime:{}};"
    "const q=Notification.permission;"
    "Object.defineProperty(Notification,'permission',{get:()=> (q==='denied'?'denied':'default')});"
)


@register('stealth')
def _act_stealth(engine_s, params):
    """stealth 开关：mode=on 注入指纹伪装 init 脚本（已开页面即时生效）；
    mode=off 尝试移除（对已开页面为尽力而为，新页面不再携带）；mode=status 查询。"""
    s = engine_s
    mode = (str(params.get('mode') or 'status')).lower()

    def _do():
        ctx, page = s._ensure()
        if mode == 'status':
            return {'ok': True, 'session': s.name, 'stealth': bool(
                getattr(s, '_zf3_stealth', False)),
                'note': '引擎级启动旗标 _stealth 另算（启动参数级），本开关为会话级 init 脚本'}
        if mode == 'on':
            s._zf3_stealth = True
            added = 0
            for p in ctx.pages:
                try:
                    p.add_init_script(_STEALTH_INIT_JS)
                    # 已加载页立即补一次（init 脚本只对新文档生效）
                    try:
                        p.evaluate(_STEALTH_INIT_JS)
                    except PlaywrightError:
                        pass
                    added += 1
                except PlaywrightError:
                    pass
            return {'ok': True, 'session': s.name, 'stealth': True,
                    'pages_patched': added,
                    'note': '新导航自动携带；真实环境建议同时用引擎 _stealth 启动旗标'}
        if mode == 'off':
            s._zf3_stealth = False
            # Playwright 无 remove_init_script API；新页面不再注入即视为关闭
            return {'ok': True, 'session': s.name, 'stealth': False,
                    'note': '已停止对新页面注入；已开页面的伪装属性为尽力而为不可全撤'}
        return {'ok': False, 'error': 'mode 仅支持 on/off/status'}
    return engine._act_run(s, params, _do)


# ============ frame 穿透基建 ============


def _frame_obj(page, params):
    """按 params.frame 返回 Frame 对象（主文档=page）。数字=page.frames[N] 序号；
    字符串=按 name 匹配。找不到返回 None。Frame 与 Page 的 locator/evaluate_handle
    API 同构，五级链与 deep 层均可直接使用。"""
    f = params.get('frame')
    if f is None or f == '' or f == 'main':
        return page
    if isinstance(f, int) or (isinstance(f, str) and f.isdigit()):
        idx = int(f)
        try:
            return page.frames[idx]
        except IndexError:
            return None
    name = str(f)
    for fr in page.frames:
        if fr.name == name:
            return fr
    return None


def _frame_tag(page, tgt):
    return '' if tgt is page else 'frame=%s' % (tgt.name or page.frames.index(tgt))


def _frame_smart(page, params):
    """frame 感知 smart 定位：内部解析 frame 目标 → x1 五级链 + deep(shadow) 第 6 级。
    返回 (el, used, tag, tgt)；全败 el=None。"""
    from .engine_x import _smart_loc as _s5
    tgt = _frame_obj(page, params)
    if tgt is None:
        return None, 'frame-not-found', '', None
    tag = _frame_tag(page, tgt)
    el, used = _s5(tgt, params)
    if el is not None:
        return el, used, tag, tgt
    q = (params.get('text') or params.get('query')
         or params.get('selector') or params.get('ref')
         or params.get('t') or '').strip()
    if q:
        el2, used2 = _smart_loc_deep(tgt, q)
        if el2 is not None:
            return el2, used2 + '(shadow)', tag, tgt
    return None, used, tag, tgt


def _frame_center(page, frame, el, params):
    """取元素中心视口坐标（滚动入视野后）；el 在 frame 内时经 frame_element 换算偏移。"""
    try:
        el.scroll_into_view_if_needed(timeout=3000)
    except PlaywrightError:
        pass
    box = None
    try:
        box = el.bounding_box()
    except PlaywrightError:
        box = None
    dx = dy = 0.0
    if frame is not page:
        try:
            fe = frame.frame_element()
            fb = fe.bounding_box()
            if fb:
                dx, dy = fb['x'], fb['y']
        except PlaywrightError:
            return None
    if not box:
        return None
    return (box['x'] + box['width'] / 2.0 + dx,
            box['y'] + box['height'] / 2.0 + dy)


# ============ 七个新动作 ============


@register('route_mock')
def _act_route_mock(engine_s, params):
    """网络拦截 mock：mode=on 注册拦截（pattern 匹配 url，action=abort|fulfill，
    status/body/content_type/headers 构造 mock 响应）；mode=off 全部解除；
    mode=list 列出已注册规则。"""
    s = engine_s
    mode = str(params.get('mode') or 'list').lower()

    def _do():
        ctx, page = s._ensure()
        rules = getattr(ctx, '_zf3_routes', None)
        if rules is None:
            rules = []
            ctx._zf3_routes = rules
        if mode == 'list':
            return {'ok': True, 'rules': list(rules)}
        if mode == 'off':
            n = 0
            for rule in rules:
                try:
                    ctx.unroute(rule['pattern'])
                    n += 1
                except PlaywrightError:
                    pass
            del rules[:]
            return {'ok': True, 'cleared': n}
        # mode == on：注册
        pattern = str(params.get('pattern') or '**/*')
        action = str(params.get('action') or 'fulfill').lower()
        if action not in ('abort', 'fulfill'):
            return {'ok': False, 'error': 'action 仅支持 abort/fulfill'}
        status = int(params.get('status') or 200)
        body = str(params.get('body') or '')
        ctype = str(params.get('content_type') or 'text/plain')
        headers = params.get('headers') if isinstance(params.get('headers'), dict) else {}

        def _handler(route):
            try:
                if action == 'abort':
                    route.abort()
                else:
                    route.fulfill(status=status, content_type=ctype, body=body)
            except PlaywrightError:
                try:
                    route.continue_()
                except PlaywrightError:
                    pass
        if rules:
            for rule in rules:
                try:
                    ctx.unroute(rule['pattern'])
                except PlaywrightError:
                    pass
        ctx.route(pattern, _handler)
        rules.append({'pattern': pattern, 'action': action, 'status': status,
                      'content_type': ctype, 'body_len': len(body)})
        return {'ok': True, 'registered': rules[-1], 'total': len(rules)}
    return engine._act_run(s, params, _do)


# ============ storage / cdp / pdf / aria_snapshot ============

_CDP_DENY = ('Browser.close', 'Browser.crash', 'Target.close', 'Target.disposeBrowserContext',
             'Emulation.setScriptExecutionDisabled', 'Page.crash', 'Browser.processes',
             'Storage.clearDataForOrigin', 'Network.clearBrowserCookies')


@register('storage')
def _act_storage(engine_s, params):
    """storage 读写清：domain=cookies|local|session；op=get|set|clear。
    cookies: get(全量)/set(name,value,domain,path)/clear；local/session: get(全量)/
    set(key,value)/clear(同源当前页)。登录态可移植：cookies get 后可注入新会话。"""
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        domain = str(params.get('domain') or 'cookies').lower()
        op = str(params.get('op') or 'get').lower()
        if domain == 'cookies':
            if op == 'get':
                return {'ok': True, 'cookies': ctx.cookies(),
                        'note': '配合 set 注入即可迁移登录态'}
            if op == 'set':
                ck = {'name': str(params.get('name') or ''),
                      'value': str(params.get('value') or '')}
                for k in ('url', 'path'):
                    v = params.get(k)
                    if v:
                        ck[k] = str(v)
                cd = params.get('cookie_domain')
                if cd:
                    ck['domain'] = str(cd)
                if not ck.get('url') and not ck.get('domain'):
                    if str(page.url or '').startswith('http'):
                        ck['url'] = page.url
                    else:
                        return {'ok': False,
                                'error': '当前页非 http(s)，请显式传 domain 或 url 参数（如 domain=example.com）'}
                ck.setdefault('path', '/')
                ctx.add_cookies([ck])
                return {'ok': True, 'added': ck['name']}
            if op == 'clear':
                ctx.clear_cookies()
                return {'ok': True, 'cleared': 'all cookies'}
            return {'ok': False, 'error': 'op 仅 get/set/clear'}
        if domain in ('local', 'session'):
            store = 'localStorage' if domain == 'local' else 'sessionStorage'
            if op == 'get':
                js = "() => {const o={};for(let i=0;i<" + store + ".length;i++)"
                js += "{const k=" + store + ".key(i);o[k]=" + store + ".getItem(k)}"
                js += "return o}"
                return {'ok': True, 'data': page.evaluate(js)}
            if op == 'set':
                js = "() => {" + store + ".setItem('%s','%s');return true}"
                page.evaluate(js % (str(params.get('key') or ''),
                                    str(params.get('value') or '').replace("'", '')))
                return {'ok': True, 'key': params.get('key')}
            if op == 'clear':
                page.evaluate("() => {" + store + ".clear();return true}")
                return {'ok': True, 'cleared': domain}
            return {'ok': False, 'error': 'op 仅 get/set/clear'}
        return {'ok': False, 'error': 'domain 仅 cookies/local/session'}
    return engine._act_run(s, params, _do)


@register('cdp')
def _act_cdp(engine_s, params):
    """CDP 裸命令直通（browser-use 对标）：cmd=域名.方法，params=命令参数对象。
    危险命令黑名单拦截（关浏览器/崩页/清存储等）。高级用户口。"""
    s = engine_s
    cmd = str(params.get('cmd') or '').strip()

    def _do():
        ctx, page = s._ensure()
        if not cmd:
            return {'ok': False, 'error': '缺 cmd（如 Performance.getMetrics）'}
        for deny in _CDP_DENY:
            if cmd == deny:
                return {'ok': False, 'error': '危险命令已拦截: %s' % cmd,
                        'denylist': list(_CDP_DENY)}
        session = ctx.new_cdp_session(page)
        try:
            try:
                session.send(cmd, params.get('params') or {})
                # 带返回值命令：send 返回 result
                return {'ok': True, 'cmd': cmd}
            except PlaywrightError as e:
                return {'ok': False, 'error': 'CDP 失败: %s' % str(e)[:300]}
        finally:
            try:
                session.detach()
            except PlaywrightError:
                pass
    return engine._act_run(s, params, _do)


@register('pdf')
def _act_pdf(engine_s, params):
    """页面导出 PDF（Chromium 无头）：path 可选（默认落 tmp/browser_pdf/），
    landscape/format/print_background/scale 可调。"""
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        out_dir = os.path.join('tmp', 'browser_pdf')
        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError:
            out_dir = '.'
        base = 'page-' + str(int(time.time() * 1000)) + '.pdf'
        path = str(params.get('path') or os.path.join(out_dir, base))
        kw = {'path': path, 'landscape': bool(params.get('landscape')),
              'print_background': True,
              'format': str(params.get('format') or 'A4')}
        sc = params.get('scale')
        if sc:
            kw['scale'] = max(0.1, min(float(sc), 2.0))
        try:
            page.pdf(**kw)
        except PlaywrightError as e:
            return {'ok': False, 'error': 'pdf 失败: %s' % str(e)[:200],
                    'hint': '仅 Chromium 无头模式支持'}
        return {'ok': True, 'path': path}
    return engine._act_run(s, params, _do)


@register('aria_snapshot')
def _act_aria(engine_s, params):
    """无障碍树快照（Playwright aria_snapshot 对标）：比行式 snapshot 更贴语义，
    支持 frame 参数穿透与 ref 定位子树。"""
    s = engine_s

    def _do():
        page0 = s._pick_page(params.get('index'))
        ctx, page = s._ensure()
        page0 = s._pick_page(params.get('index'))
        pg = page
        frt = _frame_obj(pg, params)
        if frt is None:
            return {'ok': False, 'error': 'frame 未找到: %s（先 frames 动作查清单）' % params.get('frame')}
        tag = _frame_tag(pg, frt)
        try:
            snap = frt.locator('html').aria_snapshot()
        except PlaywrightError as e:
            return {'ok': False, 'error': 'aria_snapshot 失败: %s' % str(e)[:200]}
        return {'ok': True, 'url': pg.url, 'aria': snap,
                'meta': {'frame': tag or 'main'}}
    return engine._act_run(s, params, _do)


# ============ snapshot v3：双档 + frame + deep 一体 override ============

_DEEP_SNAP_JS = (
    "() => {"
    " const out = []; let n = 0;"
    " const grab = (root, depth) => {"
    "  const sels = 'a[href],button,input,select,textarea,[role=button],[role=link],"
    "[role=textbox],[role=checkbox],[role=combobox],[onclick]';"
    "  root.querySelectorAll(sels).forEach(el => {"
    "   if (n >= 200) return;"
    "   const r = el.getBoundingClientRect();"
    "   const st = getComputedStyle(el);"
    "   if (r.width < 2 || r.height < 2 || st.visibility === 'hidden' || st.display === 'none') return;"
    "   const label = (el.innerText || el.value || el.getAttribute('aria-label') ||"
    "                  el.getAttribute('name') || el.placeholder || el.alt || '').trim()"
    "                 .slice(0, 60).replace(/\\s+/g, ' ');"
    "   const tag = el.tagName.toLowerCase();"
    "   const role = el.getAttribute('role') || (tag === 'a' ? 'link' : tag);"
    "   const ref = 'e' + (++n);"
    "   el.setAttribute('data-zfref', ref);"
    "   out.push('- ' + role + ' \"' + (label || '(无文字)') + '\" [ref=' + ref + ']')"
    "  });"
    "  if (depth < 8) {"
    "   root.querySelectorAll('*').forEach(el => {"
    "    if (el.shadowRoot) grab(el.shadowRoot, depth + 1);"
    "   });"
    "   root.querySelectorAll('iframe').forEach(f => {"
    "    try { grab(f.contentDocument, depth + 1); } catch (e) {}"
    "   });"
    "  }"
    " };"
    " grab(document, 0);"
    " return out.join(String.fromCharCode(10)) || '(deep 快照: 无可交互元素)';"
    "}"
)


@register('snapshot', override=True)
def _act_snapshot_v3(engine_s, params):
    """快照 v3（三期）：compact/full 双档 + frame=穿透 + deep=1（shadow+iframe 深查，
    同源可查，跨域 iframe 由 frames 动作+frame 参数处理）。"""
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        full = str(params.get('full', '0')).lower() in ('1', 'true', 'yes')
        deep = str(params.get('deep', '0')).lower() in ('1', 'true', 'yes')
        page_t = _frame_obj(page, params)
        if page_t is None:
            return {'ok': False,
                    'error': 'frame 未找到: %s（先 frames 动作查清单）' % params.get('frame')}
        tag = _frame_tag(page, page_t)
        if full:
            snap = engine._snap(page_t)
            mode = 'full'
        elif deep:
            snap = page.evaluate(_DEEP_SNAP_JS)
            mode = 'deep'
        else:
            snap = _snap_compact(page_t)
            mode = 'compact'
        if not isinstance(snap, str):
            snap = '(快照失败，可用 content 兜底)'
        lines = snap.count(chr(10)) + 1
        if not full and lines > _SNAP_COMPACT_MAX_LINES:
            snap = (chr(10).join(snap.split(chr(10))[:_SNAP_COMPACT_MAX_LINES])
                    + chr(10) + '…(共 %d 行，已截断；需要全部请传 full=1)' % lines)
            mode += '+trunc'
        try:
            ttl = page.title()
        except Exception:
            ttl = ''
        r = {'ok': True, 'url': page.url, 'title': ttl,
             'snapshot': snap, 'meta': {'mode': mode, 'lines': lines}}
        if tag:
            r['meta']['frame'] = tag
        return r
    return engine._act_run(s, params, _do)


# ============ frame 穿透：observe / act / extract override ============


@register('observe', override=True)
def _act_observe_v3(engine_s, params):
    """observe v3：x2 结构化观察 + frame 参数穿透（在指定 frame 内收集）。"""
    s = engine_s

    def _do():
        from .engine_x2 import _OBSERVE_JS
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        pg = page
        frt = _frame_obj(pg, params)
        if frt is None:
            return {'ok': False, 'error': 'frame 未找到: %s（先 frames 动作查清单）' % params.get('frame')}
        tag = _frame_tag(pg, frt)
        try:
            items = frt.evaluate(_OBSERVE_JS)
        except PlaywrightError as e:
            return {'ok': False, 'error': 'observe 失败: %s' % str(e)[:200]}
        r = {'ok': True, 'url': pg.url, 'title': '',
             'count': len(items or []), 'elements': items or []}
        if tag:
            r['meta'] = {'frame': tag}
        return r
    return engine._act_run(s, params, _do)


@register('extract', override=True)
def _act_extract_v3(engine_s, params):
    """extract v3：x2 结构化抽取 + frame 参数穿透。"""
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
        pg = page
        frt = _frame_obj(pg, params)
        if frt is None:
            return {'ok': False, 'error': 'frame 未找到: %s（先 frames 动作查清单）' % params.get('frame')}
        tag = _frame_tag(pg, frt)
        try:
            data = frt.evaluate(js, sel)
        except PlaywrightError as e:
            return {'ok': False, 'error': 'extract 失败: %s' % str(e)[:200]}
        if data is None:
            return {'ok': False, 'error': '容器未找到: %s' % sel}
        r = {'ok': True, 'url': pg.url, 'fields': fields,
             'text': data.get('text', ''), 'links': data.get('links', []),
             'inputs': data.get('inputs', [])}
        if tag:
            r['meta'] = {'frame': tag}
        return r
    return engine._act_run(s, params, _do)


@register('act', override=True)
def _act_act_v3(engine_s, params):
    """act v3：x2 动作原语 + frame 穿透 + deep(shadow) 第 6 级自愈定位。"""
    s = engine_s

    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        tgt = _frame_obj(page, params)
        if tgt is None:
            return {'ok': False,
                    'error': 'frame 未找到: %s（先 frames 动作查清单）' % params.get('frame')}
        tag = _frame_tag(page, tgt)
        act = str(params.get('action') or 'click').lower()
        el, used, tag, tgt = _frame_smart(page, params)
        if el is None:
            return {'ok': False,
                    'error': 'act 定位失败：ref/selector/text 均未命中（含 deep shadow 深查）',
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
                el.select_option(str(params.get('option') or params.get('value') or ''),
                                 timeout=timeout)
            else:
                return {'ok': False,
                        'error': 'action 仅支持 click/fill/press/scroll/check/uncheck/select'}
        except PlaywrightError as e:
            return {'ok': False, 'error': 'act 执行失败: %s' % str(e)[:200],
                    'used': used, 'action': act}
        settle = max(0, min(int(params.get('settle_ms') or _ACT_SETTLE_DEFAULT_MS), 10000))
        engine._wait_idle(page, settle)
        r = {'ok': True, 'used': used, 'action': act, 'url': page.url}
        if tag:
            r['meta'] = {'frame': tag}
        return r
    return engine._act_run(s, params, _do)


# ============ smart_click / smart_fill v3：链=五级+deep+规则兜底+frame ============


@register('smart_click', override=True)
def _act_smart_click_v3(engine_s, params):
    """smart_click v3：五级自愈 → deep(shadow) → 规则兜底 → frame 穿透，四级一体。"""
    s = engine_s

    def _do():
        from .engine_x2 import _rule_rescue
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        el, used, tag, tgt = _frame_smart(page, params)
        if el is None and used == 'frame-not-found':
            return {'ok': False,
                    'error': 'frame 未找到: %s（先 frames 动作查清单）' % params.get('frame')}
        if el is None:
            return {'ok': False,
                    'error': '自愈定位失败：五级链+deep shadow 均未命中',
                    'hint': '元素可能在跨域 iframe——先 frames 动作查清单再传 frame 参数'}
        timeout = max(1000, min(int(params.get('timeout') or 10000), 30000))
        try:
            el.click(timeout=timeout)
        except PlaywrightError:
            ok2, used2 = _rule_rescue(tgt, el, params)
            if not ok2:
                return {'ok': False, 'error': '点击失败（规则兜底亦败）', 'used': used}
            used = used2 or used
        engine._wait_idle(page, _ACT_SETTLE_DEFAULT_MS)
        r = {'ok': True, 'used': used, 'url': page.url}
        if tag:
            r['meta'] = {'frame': tag}
        return r
    return engine._act_run(s, params, _do)


@register('smart_fill', override=True)
def _act_smart_fill_v3(engine_s, params):
    """smart_fill v3：五级自愈 → deep(shadow) → 规则兜底 → frame 穿透，四级一体。
    JS 设值走目标 frame 的 evaluate（不串页）。"""
    s = engine_s

    def _do():
        from .engine_x2 import _rule_rescue
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        el, used, tag, tgt = _frame_smart(page, params)
        if el is None and used == 'frame-not-found':
            return {'ok': False,
                    'error': 'frame 未找到: %s（先 frames 动作查清单）' % params.get('frame')}
        if el is None:
            return {'ok': False,
                    'error': '自愈定位失败：五级链+deep shadow 均未命中',
                    'hint': '元素可能在跨域 iframe——先 frames 动作查清单再传 frame 参数'}
        val = str(params.get('value') or params.get('text') or '')
        timeout = max(1000, min(int(params.get('timeout') or 10000), 30000))
        try:
            el.fill(val, timeout=timeout)
            got = el.input_value(timeout=2000)
            if got != val:
                raise PlaywrightError('fill 后值校验不符')
        except PlaywrightError:
            # 规则兜底：滚入视野重试 + 目标 frame 内 JS 设值+事件派发
            ok2 = False
            try:
                el.scroll_into_view_if_needed(timeout=2000)
                el.fill(val, timeout=timeout)
                ok2 = True
                used = (used or '') + '+retry'
            except PlaywrightError:
                ok2 = False
            if not ok2:
                js = (
                    "(args) => {"
                    " const el = args.el;"
                    " const val = args.val;"
                    " const proto = Object.getPrototypeOf(el);"
                    " let d = Object.getOwnPropertyDescriptor(proto, 'value');"
                    " let pd = d;"
                    " let p = proto;"
                    " while (!pd && p) { p = Object.getPrototypeOf(p);"
                    "  pd = Object.getOwnPropertyDescriptor(p, 'value'); }"
                    " if (pd && pd.set) { pd.set.call(el, val); } else { el.value = val; }"
                    " el.dispatchEvent(new Event('input', {bubbles: true}));"
                    " el.dispatchEvent(new Event('change', {bubbles: true}));"
                    " return el.value;"
                    "}"
                )
                try:
                    handle = el.evaluate_handle('el => el') if hasattr(el, 'evaluate_handle') else el
                    got = tgt.evaluate(js, {'el': handle, 'val': val})
                except PlaywrightError:
                    return {'ok': False, 'error': '填写失败（含 JS 兜底）', 'used': used}
                if got != val:
                    return {'ok': False, 'error': 'JS 兜底后值仍不符', 'used': used + '+js'}
                used = (used or '') + '+js_force'
        r = {'ok': True, 'used': used, 'url': page.url}
        if tag:
            r['meta'] = {'frame': tag}
        return r
    return engine._act_run(s, params, _do)


# ============ human_click / human_type v3：frame 版（坐标换算+page.mouse） ============


@register('human_click', override=True)
def _act_human_click_v3(engine_s, params):
    """human_click v3：x2 贝塞尔人性化点击 + frame 穿透 + deep 定位。
    frame 内元素经 frame_element() 换算视口坐标，鼠标事件走 page.mouse。"""
    s = engine_s

    def _do():
        from .engine_x2 import _human_move
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        el, used, tag, tgt = _frame_smart(page, params)
        if el is None and used == 'frame-not-found':
            return {'ok': False,
                    'error': 'frame 未找到: %s（先 frames 动作查清单）' % params.get('frame')}
        if el is None:
            return {'ok': False, 'error': 'human_click 定位失败（含 deep shadow）'}
        pos = _frame_center(page, tgt, el, params)
        if pos is None:
            return {'ok': False, 'error': '元素不可见（无 bounding box）', 'used': used}
        _human_move(page, pos[0], pos[1], s=s)
        time.sleep(random.uniform(0.04, 0.16))
        try:
            page.mouse.down()
            time.sleep(random.uniform(0.02, 0.09))
            page.mouse.up()
        except PlaywrightError as e:
            return {'ok': False, 'error': '鼠标点击失败: %s' % str(e)[:200], 'used': used}
        engine._wait_idle(page, _ACT_SETTLE_DEFAULT_MS)
        r = {'ok': True, 'used': used, 'url': page.url,
             'note': '人性化轨迹点击完成（贝塞尔+抖动+微偏）'}
        if tag:
            r['meta'] = {'frame': tag}
        return r
    return engine._act_run(s, params, _do)


@register('human_type', override=True)
def _act_human_type_v3(engine_s, params):
    """human_type v3：x2 逐字符人性化输入 + frame 穿透 + deep 定位。"""
    s = engine_s

    def _do():
        from .engine_x2 import _human_move
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        el, used, tag, tgt = _frame_smart(page, params)
        if el is None and used == 'frame-not-found':
            return {'ok': False,
                    'error': 'frame 未找到: %s（先 frames 动作查清单）' % params.get('frame')}
        if el is None:
            return {'ok': False, 'error': 'human_type 定位失败（含 deep shadow）'}
        val = str(params.get('text') if params.get('text') is not None
                  else params.get('value') or '')
        if str(params.get('clear', '1')).lower() in ('1', 'true', 'yes'):
            try:
                el.fill('', timeout=3000)
            except PlaywrightError:
                pass
        pos = _frame_center(page, tgt, el, params)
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
                time.sleep(random.uniform(0.05, 0.28))
        r = {'ok': True, 'used': used, 'typed': typed, 'len': len(val), 'url': page.url}
        if tag:
            r['meta'] = {'frame': tag}
        return r
    return engine._act_run(s, params, _do)
