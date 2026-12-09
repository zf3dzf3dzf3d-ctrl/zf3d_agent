#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""browser_control - 内置浏览器工具（画布版）【合一改造版】。

★ 与画布「内置浏览器节点」彻底共用同一个浏览器引擎/会话/profile：
  本模块不再自己启动 Playwright，所有动作转调
  server/browser_plugin/engine.py（画布节点用的就是它）。
  → 画布里登录的网站 AI 立即可用；AI 打开的页面画布实时可见。
  会话固定走 engine 的 default 会话（profile:
  server/browser_plugin/data/profiles/default），与画布节点一致。

对外契约保持不变（前端 browser_control.js / 工具描述无需改动）：
- open/goto 打开网页、back 后退、screenshot 截图（返回给画布面板展示）
- click/type/press/fill 页面交互（可用于登录、发帖）
- content 读取页面文本、eval 执行 JS、close 关闭会话
- file 直接读取截图文件（旧 browser_shots 与新 engine shots 均可）
- track_save / track_note 浏览跟踪记录（逻辑保留，正文改由引擎取）

兼容性说明：
- headless 参数不再生效（统一由 browser_plugin/config.json 控制），
  保证 AI 与画布永远看的是同一个浏览器实例。
- 旧独立 profile（server/data/browser_profile）弃用；需要旧登录态时
  把该目录内容拷到 server/browser_plugin/data/profiles/default 即可。
"""
import os
import re
import json
import time
import sys
import base64
import threading
import urllib.parse

TOOL_NAME = 'browser_control'

# 目录定位必须先于所有模块级使用（修复：_STATS_PATH 曾在定义前引用 _SERVER_DIR）
_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_TOOLS_DIR)))
_SERVER_DIR = os.path.join(_PROJECT_ROOT, 'server')

# ---------- T0-S1 成功率统计（v1.3.2 策划案：browser_stats.json 按日落盘） ----------
# 内存计数 + 周期落盘（成功每30s/失败即落）；锁内读改写+tmp原子替换防并发覆盖。
# 统计口径：最终返回 ok / error / error含timeout 三类（前置参数校验错误不计入）。
_STATS_PATH = os.path.join(_SERVER_DIR, 'data', 'browser_stats.json')
_stats_lock = threading.Lock()
_stats_counter = {'ok': 0, 'fail': 0, 'timeout': 0}
_stats_last_flush = [0.0]


def _stats_record(kind):
    with _stats_lock:
        if kind not in _stats_counter:
            kind = 'fail'
        _stats_counter[kind] += 1
        now = time.time()
        if kind == 'ok' and now - _stats_last_flush[0] < 30:
            return
        _stats_last_flush[0] = now
        try:
            data = {}
            if os.path.exists(_STATS_PATH):
                try:
                    data = json.load(open(_STATS_PATH, encoding='utf-8'))
                except Exception:
                    data = {}
            day = time.strftime('%Y-%m-%d')
            d = data.setdefault(day, {'ok': 0, 'fail': 0, 'timeout': 0})
            for k, v in _stats_counter.items():
                d[k] = int(d.get(k, 0)) + v
                _stats_counter[k] = 0
            tmp = _STATS_PATH + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, _STATS_PATH)
        except Exception:
            pass

# 导入画布浏览器引擎（browser_plugin，与画布节点同一份代码）
if _SERVER_DIR not in sys.path:
    sys.path.insert(0, _SERVER_DIR)
from browser_plugin import engine as _engine  # noqa: E402

# 截图可直读的两个基础目录：旧的 browser_shots（历史截图）与引擎 shots
_LEGACY_SHOT_DIR = os.path.join(_SERVER_DIR, 'data', 'browser_shots')
_SHOT_DIRS = [_LEGACY_SHOT_DIR,
              os.path.join(_SERVER_DIR, 'browser_plugin', 'data', 'shots')]

_TRACK_DIR = os.path.join(_SERVER_DIR, 'data', 'browser_track')


def _norm_name(s):
    """会话名归一化：传入会话名则用之（支持挂到对话 slot），否则固定 default。"""
    return (str(s).strip() if s else '') or 'default'


def _d(kwargs, k, default=None):
    v = kwargs.get(k)
    return default if v is None else v


def _shot(session='default', kwargs=None):
    """对当前页面截图，返回统一结果字段（兼容旧前端 b64/path 两种取法）。"""
    r = _engine.dispatch('screenshot', {'session': session})
    out = {'ok': True, 'url': r.get('url'), 'title': r.get('title'),
           'data': r.get('data')}
    dataurl = r.get('data') or ''
    if ',' in dataurl:
        out['b64'] = dataurl.split(',', 1)[1]
    # 引擎截图落盘路径（供 file 动作/前端轮询用）
    try:
        shots = os.path.join(_SERVER_DIR, 'browser_plugin', 'data', 'shots',
                             session)
        if os.path.isdir(shots):
            files = [f for f in os.listdir(shots) if f.endswith('.png')]
            files.sort(key=lambda f: os.path.getmtime(os.path.join(shots, f)))
            if files:
                out['path'] = os.path.join(shots, files[-1]).replace('\\', '/')
    except Exception:
        pass
    return out


# ---------- 自访问拦截：禁止内置浏览器打开本智能体自身的 Web 服务 ----------
# 内置浏览器与画布浏览器节点共用同一个有头 Chromium 实例。AI 若用浏览器
# 打开 localhost:<本机服务端口>（即本智能体前端 SPA），会在同一内核里加载
# 整套重型前端并建立 WebSocket 长连接，与当前对话互相抢占 CPU/渲染，导致
# 整个工作台变卡（用户实测：速度 8 → 1）。这里在工具层（仅 AI 调用路径）
# 拦截本机服务端口，引导改用文件工具直接读取，不动引擎层不影响用户手动用浏览器。
_LOCAL_SERVICE_PORTS = None


def _local_service_ports():
    """从 private/port.json 动态读取本机所有服务端口（api/ws/tts/ai_proxy/remote 等）。
    缓存一次；读失败则用 5.5.x 默认段 8555-8559 兜底。"""
    global _LOCAL_SERVICE_PORTS
    if _LOCAL_SERVICE_PORTS is not None:
        return _LOCAL_SERVICE_PORTS
    ports = set()
    try:
        pj = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          '..', '..', '..', 'private', 'port.json')
        pj = os.path.normpath(pj)
        if os.path.isfile(pj):
            data = json.load(open(pj, 'r', encoding='utf-8-sig'))
            for v in data.values():
                if isinstance(v, int) and 1 <= v <= 65535:
                    ports.add(v)
                elif isinstance(v, dict):
                    pv = v.get('port')
                    if isinstance(pv, int):
                        ports.add(pv)
    except Exception:
        pass
    if not ports:
        ports = {8630, 8631, 8632, 8633, 8634}  # 兜底扫描段与 6.3.0 端口段一致
    _LOCAL_SERVICE_PORTS = ports
    return ports


def _is_self_access(url):
    """判断 url 是否指向本机智能体自身服务端口。命中返回端口，否则 None。"""
    try:
        u = url if '://' in url else ('http://' + url)
        parsed = urllib.parse.urlparse(u)
        host = (parsed.hostname or '').lower()
        if host not in ('localhost', '127.0.0.1', '0.0.0.0', '::1', '[::1]'):
            return None
        port = parsed.port
        if port is None:
            port = 443 if parsed.scheme == 'https' else 80
        return port if port in _local_service_ports() else None
    except Exception:
        return None


# 【2026-12-02 本地/脚本协议黑名单】file: 可直接渲染任意本地文件与目录列表
# （审计PoC：file:///C:/Windows/win.ini 渲染成截图、file:///C:/Users/ 枚举整个主目录）；
# javascript:/vbscript:/data:/blob: 可绕过页面边界执行脚本。命中即拒。
_LOCAL_SCHEMES = ('file:', 'javascript:', 'vbscript:', 'data:', 'blob:')


def _is_local_scheme(url):
    """url 命中本地/脚本协议返回 True。"""
    u = str(url or '').strip().lower()
    return u.startswith(_LOCAL_SCHEMES)


# [C6 2026-12-06 alpha] SSRF 公共层闸门：复用 server/security.is_safe_public_url
# （URL 级 scheme/hostname/云元数据黑名单 + DNS 解析后逐 IP 复检，fail-closed）。
# 逃生口 ZF_SSRF_ALLOW=1 与 run.py/shell 链路同语义（默认关）。
def _ssrf_guard(url):
    """返回 None=放行；返回字符串=拒绝原因（用于 send_error 文案）。"""
    try:
        from security import is_safe_public_url  # server/security.py，经 sys.path 已可达
    except Exception as _e:
        # 公共层不可达时 fail-closed：宁拒勿放（与 is_safe_public_url 自身语义一致）
        return 'SSRF 公共层加载失败（fail-closed）：' + str(_e)
    try:
        if is_safe_public_url(url, dns_fail='allow'):
            # [C6+ 2026-12-06 alpha 接线·bravo 交付 net_allowlist]
            # 主闸（危险目的地）之上再叠出网域名档位闸（default-deny allowlist 模式，
            # 默认 ZF_NET_MODE=off 零行为变更）；模块缺失/异常时降级跳过不破主闸。
            try:
                from net_allowlist import deny_reason as _na_reason
                _r = _na_reason(url)
                if _r:
                    return _r
            except Exception:
                pass
            return None
        return ('已禁止（SSRF 防线）：该地址解析为本机/内网/链路本地/云元数据端点，'
                '内置浏览器仅允许访问公网 http(s) 地址。'
                '如属误判可设环境变量 ZF_SSRF_ALLOW=1 后重试。')
    except Exception as _e:
        return 'SSRF 检查异常（fail-closed）：' + str(_e)


def _goto(url, wait_selector=None, session='default'):
    r = _engine.dispatch('goto', {'session': session, 'url': url})
    out = {'ok': True, 'url': r.get('url'), 'title': r.get('title')}
    # 打开页面后顺手截一张，画布面板与 AI 都能立刻看到
    try:
        out.update(_shot(session))
    except Exception:
        pass
    # 阶段2 读取挂钩：命中站点记忆时附带历史摘要（AI 零感知获得上下文）
    try:
        mem = _site_mem_read(_norm_domain(r.get('url') or url))
        if mem:
            out['site_memory'] = '📌 该站有历史记忆（private/记忆/站点/）：\n' + mem
    except Exception:
        pass
    return out


# ---------- 浏览跟踪记录（原逻辑保留，正文改由引擎取） ----------

def _track_file(name):
    os.makedirs(_TRACK_DIR, exist_ok=True)
    return os.path.join(_TRACK_DIR, '%s.md' % name)


def _track_write(name, note, content_r):
    fp = _track_file(name)
    html = (content_r or {}).get('html', '')
    # 去掉标签粗略取正文
    text = re.sub(r'<script[\s\S]*?</script>|<style[\s\S]*?</style>', '', html)
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'\s+', ' ', text).strip()
    line = '| %s | %s | %s |\n' % (
        time.strftime('%Y-%m-%d %H:%M:%S'),
        (note or '').replace('|', '\\|')[:200],
        text[:1500])
    head = ''
    if not os.path.isfile(fp):
        head = '# 浏览跟踪记录（会话: %s）\n\n| 时间 | 备注 | 页面正文 |\n|---|---|---|\n' % name
    with open(fp, 'a', encoding='utf-8') as f:
        f.write(head + line)
    return {'ok': True, 'path': fp, 'note': '已记录'}


def _track_note(name, note):
    fp = _track_file(name)
    head = ''
    if not os.path.isfile(fp):
        head = '# 浏览跟踪记录（会话: %s）\n\n| 时间 | 备注 | 页面正文 |\n|---|---|---|\n' % name
    with open(fp, 'a', encoding='utf-8') as f:
        f.write(head + '| %s | %s | （备注） |\n' % (
            time.strftime('%Y-%m-%d %H:%M:%S'),
            (note or '').replace('|', '\\|')[:2000]))
    return {'ok': True, 'path': fp, 'note': '已记录'}


# ---------- 站点知识记忆（private/记忆/站点/<域名>.md，隐私区，git 不跟踪） ----------
# 域名口径与 engine_seg4._domain_of 一致（netloc 原样，不去 www/端口），
# 保证 archive_site 与本文件写入同一份记忆文件，不分裂。

_SITE_MEM_DIR = os.path.join(_PROJECT_ROOT, 'private', '记忆', '站点')


def _norm_domain(url):
    try:
        return urllib.parse.urlparse(url or '').netloc or ''
    except Exception:
        return ''


def _site_mem_file(domain):
    safe = re.sub(r'[\\/:*?"<>|]', '_', domain) or 'unknown'
    return os.path.join(_SITE_MEM_DIR, safe + '.md')


def _site_mem_read(domain, limit=500):
    """读取站点记忆头部摘要（只读，失败静默，不打断浏览）"""
    if not domain:
        return ''
    fp = _site_mem_file(domain)
    if not os.path.isfile(fp):
        return ''
    try:
        with open(fp, encoding='utf-8') as f:
            return f.read(limit)
    except Exception:
        return ''


def _site_mem_append(domain, section, text, url=''):
    if not domain or not str(text or '').strip():
        return
    try:
        os.makedirs(_SITE_MEM_DIR, exist_ok=True)
        fp = _site_mem_file(domain)
        if not os.path.isfile(fp):
            with open(fp, 'w', encoding='utf-8') as f:
                f.write('# 站点记忆：%s\n'
                        '<!-- 密码靠浏览器 profile，此处严禁写密码 -->\n\n' % domain)
        line = '- [%s] %s%s\n' % (
            time.strftime('%Y-%m-%d %H:%M'),
            str(text).replace('\n', ' ')[:300],
            ('（' + url + '）') if url else '')
        with open(fp, 'a', encoding='utf-8') as f:
            f.write('## %s\n%s' % (section, line))
    except Exception:
        pass


def _site_mem_note(session, section, text, url=''):
    """写站点经验，url 为空时取当前页地址"""
    if not url:
        try:
            r = _engine.dispatch('evaluate', {'session': session,
                                              'expr': 'location.href'})
            url = r.get('result') or ''
        except Exception:
            pass
    domain = _norm_domain(url)
    _site_mem_append(domain, section, text, url)
    return {'ok': True, 'domain': domain, 'path': _site_mem_file(domain),
            'note': '站点记忆已更新'}


# ---------- 主入口 ----------

def handle(body, ctx):
    # 【默认跟随工作台】未显式传 session 且 payload 带 _chat_id 时，自动挂到该对话
    # 工作台抽屉的浏览器会话 wb_c_<chat_id>（与 app-workbench-drawer.js 抽屉 slot
    # 的 'wb_c_' + stable 拼接逐字符一致）→ AI 与工作台物理同页，AI 无需感知。
    # 显式 session（如 'default'/画布节点旧用法）优先不覆盖；_chat_id 空回退 default。
    if not str(body.get('session') or '').strip():
        _cid = str(body.get('_chat_id') or '').strip()
        if _cid:
            body['session'] = 'wb_c_' + _cid

    action = (body.get('action') or 'open').strip().lower()
    url = (body.get('url') or '').strip()
    ses = {'session': _norm_name(body.get('session'))}

    # 截图直读：file 动作不进浏览器线程，直接返回文件（兼容新旧截图目录）
    if action == 'file':
        fp = body.get('path') or ''
        real = os.path.realpath(fp)
        bases = [os.path.realpath(b) for b in _SHOT_DIRS if os.path.isdir(b)]
        if not any(real.startswith(b) for b in bases):
            return ctx.send_error('非法路径')
        if not os.path.isfile(real):
            return ctx.send_error('文件不存在')
        with open(real, 'rb') as f:
            return ctx.send_json({'ok': True,
                                  'b64': base64.b64encode(f.read()).decode()})

    try:
        if action in ('open', 'goto'):
            if not url:
                return ctx.send_error('缺少 url')
            _bad = _is_local_scheme(url)
            if _bad:
                return ctx.send_error(
                    '已拦截：内置浏览器禁止打开本地/脚本协议地址（file: 会直接渲染本地文件'
                    '与目录列表，javascript:/data:/blob: 可绕过页面边界执行脚本）。'
                    '查看本地文件请用 read_file / read_lines / search_in_files / tree_dir；'
                    '浏览网页请用 http(s):// 地址。')
            _self_port = _is_self_access(url)
            if _self_port:
                return ctx.send_error(
                    '已禁止：内置浏览器不能打开本智能体自身的界面 '
                    '(http://localhost:%d)。浏览器与画布共用同一内核，'
                    '在此加载整套前端会与当前对话抢资源、导致卡顿。'
                    '如需查看智能体自身代码/页面，请直接用文件工具读取'
                    '（如 read_file / search_in_files 读取 public/ 下的文件）；'
                    '浏览器仅用于访问外部网站。' % _self_port)
            # [C6 2026-12-06 alpha] SSRF 公共层闸：内网/云元数据/DNS 解析后私网 IP 全拦
            _ssrf_bad = _ssrf_guard(url)
            if _ssrf_bad:
                return ctx.send_error(_ssrf_bad)
            data = _goto(url, body.get('wait_selector'), ses['session'])
        elif action == 'back':
            r = _engine.dispatch('back', ses)
            data = {'ok': True, 'url': r.get('url'), 'title': r.get('title')}
            try:
                data.update(_shot(ses['session']))
            except Exception:
                pass
        elif action == 'content':
            r = _engine.dispatch('content', ses)
            data = {'ok': True, 'url': r.get('url'), 'title': r.get('title'),
                    'content': r.get('html', ''),
                    'text': re.sub(r'\s+', ' ', re.sub(
                        r'<script[\s\S]*?</script>|<style[\s\S]*?</style>|<[^>]+>',
                        ' ', r.get('html', ''))).strip()[:20000]}
        elif action == 'snapshot':
            # [20261203 快照接线修复] 轻量 ref 快照：引擎侧 _SNAP_JS 已内建，此处透传。
            # [20261205 二期攻坚 bravo] 引擎侧 snapshot 已升级 v2（compact 默认档省 token），
            # full=1 逃生到原版全量；此处透传 full 参数。
            data = _engine.dispatch('snapshot', dict(ses, index=body.get('index'),
                                                     full=body.get('full')))
        elif action == 'forward':
            r = _engine.dispatch('forward', ses)
            data = {'ok': True, 'url': r.get('url'), 'title': r.get('title')}
            try:
                data.update(_shot(ses['session']))
            except Exception:
                pass
        elif action == 'reload':
            r = _engine.dispatch('reload', ses)
            data = {'ok': True, 'url': r.get('url'), 'title': r.get('title')}
            try:
                data.update(_shot(ses['session']))
            except Exception:
                pass
        elif action == 'screenshot':
            data = _shot(ses['session'])
        elif action == 'click':
            p = {'session': ses['session']}
            if body.get('ref'):
                # [20261203 快照接线修复] ref 优先：snapshot 返回的 eN 精确定位
                p['ref'] = body['ref']
            elif body.get('x') is not None and body.get('y') is not None:
                p['x'], p['y'] = float(body['x']), float(body['y'])
            elif body.get('text'):
                p['text'] = body['text']
            elif body.get('selector'):
                p['selector'] = body['selector']
            else:
                return ctx.send_error('需要 ref / selector / text / x+y')
            r = _engine.dispatch('click', p)
            data = {'ok': True, 'url': r.get('url'), 'how': 'engine'}
            try:
                data.update(_shot(ses['session']))
            except Exception:
                pass
        elif action == 'scroll':
            if body.get('selector'):
                r = _engine.dispatch('evaluate', dict(
                    ses, expr="(function(){var e=document.querySelector(%s);"
                              "if(e)e.scrollIntoView();return true})()" %
                              __import__('json').dumps(body['selector'])))
            elif str(body.get('to')) == 'top':
                r = _engine.dispatch('evaluate', dict(
                    ses, expr="window.scrollTo(0,0),true"))
            elif str(body.get('to')) == 'bottom':
                r = _engine.dispatch('evaluate', dict(
                    ses, expr="window.scrollTo(0,document.body.scrollHeight),true"))
            else:
                r = _engine.dispatch('wheel', dict(
                    ses, deltaY=int(body.get('y') or 0)))
            data = {'ok': True}
        elif action == 'type':
            sel = body.get('selector') or ''
            text = body.get('text') or ''
            if sel:
                _engine.dispatch('fill', dict(ses, selector=sel, value=text))
            else:
                # 无选择器：向当前焦点元素插入文本
                import json as _json
                _engine.dispatch('evaluate', dict(
                    ses, expr="(function(){document.execCommand('insertText',"
                              "false,%s);return true})()" % _json.dumps(text)))
            data = {'ok': True}
        elif action == 'fill':
            if not (body.get('selector') or body.get('ref')):
                return ctx.send_error('需要 selector 或 ref')
            # [20261203 快照接线修复] fill 支持 ref 定位 + frame 穿透（引擎侧已内建）
            _engine.dispatch('fill', dict(ses, selector=body.get('selector') or '',
                                          ref=body.get('ref') or '',
                                          value=body.get('text') or '',
                                          frame=body.get('frame')))
            data = {'ok': True}
        elif action == 'press':
            _engine.dispatch('press', dict(ses,
                                           ref=body.get('ref') or '',
                                           selector=body.get('selector') or '',
                                           key=body.get('key') or 'Enter'))
            data = {'ok': True}
        elif action == 'key':
            # [20261203 快照接线修复] 原生单键（Escape/Tab/F1…），与 press 的 ref 定位回车互补
            if not body.get('key'):
                return ctx.send_error('缺少 key（如 Enter/Escape/Tab/F1）')
            r = _engine.dispatch('key', dict(ses, key=body['key']))
            data = {'ok': r.get('ok', True), 'result': r.get('result')}
        elif action == 'eval':
            expr = (body.get('expression') or body.get('script')
                    or body.get('code') or '')
            if not expr:
                return ctx.send_error('缺少 expression')
            r = _engine.dispatch('evaluate', dict(ses, expr=expr))
            data = {'ok': True, 'result': r.get('result')}
        elif action == 'tabs':
            r = _engine.dispatch('tabs', ses)
            data = {'ok': True, 'tabs': r.get('tabs', []),
                    'active': r.get('active', 0)}
        elif action == 'wheel':
            # [20261203 快照接线修复] 原生滚轮透传（与 scroll 的 evaluate 滚动互补）
            _engine.dispatch('wheel', dict(
                ses, deltaY=int(body.get('y') if body.get('y') is not None
                                else (body.get('delta') or 0))))
            data = {'ok': True}
        elif action == 'newtabs':
            # [20261203 快照接线修复] 批量开标签：urls 数组逐个过安全闸门，单失败不影响其余
            urls = body.get('urls') or []
            if not isinstance(urls, list) or not urls:
                return ctx.send_error('缺少 urls（网址数组，≤30 个）')
            if len(urls) > 30:
                return ctx.send_error('urls 超上限：最多 30 个')
            results = []
            for u in urls:
                u = (u or '').strip()
                try:
                    if not u:
                        raise ValueError('空 url')
                    _bad = _is_local_scheme(u)
                    if _bad:
                        raise ValueError('已拦截本地/脚本协议地址')
                    if _is_self_access(u):
                        raise ValueError('已禁止打开本智能体自身界面')
                    # [C6 2026-12-06 alpha] SSRF 公共层闸（批量开标签逐个过闸）
                    _ssrf_bad = _ssrf_guard(u)
                    if _ssrf_bad:
                        raise ValueError(_ssrf_bad)
                    _engine.dispatch('newtab', dict(ses, url=u))
                    results.append({'url': u, 'ok': True})
                except (ValueError, RuntimeError) as _e:
                    results.append({'url': u, 'ok': False, 'error': str(_e)})
            data = {'ok': True, 'results': results}
        elif action in ('tab_new', 'newtab'):
            _bad = _is_local_scheme(url)
            if _bad:
                return ctx.send_error(
                    '已拦截：内置浏览器禁止打开本地/脚本协议地址（file: 会直接渲染本地文件'
                    '与目录列表，javascript:/data:/blob: 可绕过页面边界执行脚本）。'
                    '查看本地文件请用 read_file / read_lines / search_in_files / tree_dir；'
                    '浏览网页请用 http(s):// 地址。')
            _self_port = _is_self_access(url) if url else None
            if _self_port:
                return ctx.send_error(
                    '已禁止：内置浏览器不能打开本智能体自身的界面 '
                    '(http://localhost:%d)。浏览器与画布共用同一内核，'
                    '在此加载整套前端会与当前对话抢资源、导致卡顿。'
                    '如需查看智能体自身代码/页面，请直接用文件工具读取。' % _self_port)
            # [C6 2026-12-06 alpha] SSRF 公共层闸
            _ssrf_bad = _ssrf_guard(url) if url else None
            if _ssrf_bad:
                return ctx.send_error(_ssrf_bad)
            _engine.dispatch('newtab', dict(ses, url=url))
            data = (_goto(url, session=ses['session']) if url else {'ok': True, 'url': 'about:blank'})
        elif action in ('tab_switch', 'switchtab'):
            r = _engine.dispatch('switchtab', dict(
                ses, index=int(body.get('index') or 0)))
            data = {'ok': True, 'url': r.get('url'), 'title': r.get('title')}
            try:
                data.update(_shot(ses['session']))
            except Exception:
                pass
        elif action in ('tab_close', 'closetab'):
            _engine.dispatch('closetab', dict(
                ses, index=int(body.get('index') or 0)))
            data = {'ok': True}
        elif action == 'track_save':
            c = _engine.dispatch('content', ses)
            data = _track_write(_norm_name(body.get('session')), body.get('text') or '', c)
        elif action == 'track_note':
            data = _track_note(_norm_name(body.get('session')), body.get('text') or '')
        elif action == 'site_note':
            # 站点知识记忆：沉淀操作经验/失败教训到 private/记忆/站点/<域名>.md
            text = (body.get('text') or body.get('note') or '').strip()
            if not text:
                return ctx.send_error('缺少 text（要沉淀的经验/教训）')
            data = _site_mem_note(ses['session'],
                                  body.get('section') or '操作经验',
                                  text, body.get('url') or '')
        elif action == 'site_memory':
            # 读取指定/当前站点的知识记忆
            dom = body.get('domain') or _norm_domain(url)
            if not dom:
                try:
                    r = _engine.dispatch('evaluate', dict(
                        ses, expr='location.href'))
                    dom = _norm_domain(r.get('result') or '')
                except Exception:
                    pass
            mem = _site_mem_read(dom, limit=3000)
            data = {'ok': True, 'domain': dom,
                    'memory': mem, 'path': _site_mem_file(dom)}
        elif action == 'map_site':
            # [20261203 快照接线修复] 引擎侧同域链接抓取（limit 1~2000）透传。
            # 引擎返回字段为 entry_url/count/links；error 必须透传，不许吞。
            r = _engine.dispatch('map_site', dict(ses, limit=body.get('limit')))
            data = {'ok': r.get('ok', False), 'url': r.get('entry_url'),
                    'title': r.get('title'), 'links': r.get('links', []),
                    'count': len(r.get('links', [])),
                    'error': r.get('error')}
        elif action == 'archive_site':
            # [20261203 快照接线修复] 一键抓链接落档网站档案（mode=write/diff）透传
            r = _engine.dispatch('archive_site', dict(
                ses, title=body.get('title'), note=body.get('note'),
                limit=body.get('limit'), mode=body.get('mode') or 'write'))
            data = r
        elif action in ('dialogs', 'api_call', 'emulate', 'smart_wait',
                        'smart_click', 'smart_fill', 'har_export', 'har_record', 'observe', 'act', 'extract', 'human_click', 'human_type', 'actions_doc', 'download_check',
                        'frames', 'stealth', 'route_mock', 'storage', 'cdp', 'pdf', 'aria_snapshot',
                        'shadow_deep', 'net_capture', 'tab_group', 'vclick'):
            # [20261205 浏览器自动化攻坚 bravo] 前沿扩展动作透传（server/browser_plugin/
            # engine_x.py 经 engine.register() 注册表挂载，零侵入）：
            #   dialogs    对话框自动处理（accept/dismiss/manual + prompt_text）
            #   api_call   带页面登录态发 HTTP（自动携 cookies/UA，引擎侧过出域闸门）
            #   emulate    设备/地理/语言/时区仿真
            #   smart_wait 三模式智能等待（network/selector/ms，等条件不盲睡）
            #   smart_click/smart_fill 五级自愈选择器（text语义→aria→id/class/data-*）
            #   har_export HAR 1.2 标准网络档案导出（可导入 DevTools 回放）
            # [20261206 三期攻坚 bravo] 新增七动作（engine_x3.py 零侵入挂载）：
            #   frames 全frame清单 / stealth 指纹伪装开关 / route_mock 网络拦截mock /
            #   storage cookies+localStorage读写清 / cdp CDP裸命令直通（黑名单） /
            #   pdf 页面导出 / aria_snapshot 无障碍树；snapshot/observe/act/extract/
            #   smart_click/smart_fill/human_click/human_type 升级 frame 穿透+deep shadow 深查
            _X_KEYS = ('mode', 'url', 'method', 'headers', 'body', 'timeout', 'idle',
                       'device', 'locale', 'timezone', 'geolocation', 'geopermission',
                       'action', 'ms', 'state', 'selector', 'ref', 'text', 'value',
                       'frame', 'index', 'path', 'limit', 'snapshot', 'prompt_text', 'full', 'clear', 'fields', 'option', 'key', 'settle_ms', 'wait_s',
                       'deep', 'cookie_domain', 'domain', 'op', 'cmd', 'cdp_params',
                       'landscape', 'format', 'scale', 'pattern', 'status', 'content_type',
                       'template', 'threshold', 'rect', 'backend_node_id', 'max_body_mb',
                       'keyword', 'image')
            xp = {k: body[k] for k in _X_KEYS if k in body}
            # [C6 2026-12-06 alpha] SSRF 公共层闸：透传动作凡带 url 参数（api_call/
            # smart_wait/net_wait 等网络出口）一律先过闸；无 url 的动作零影响
            _u = (body.get('url') or '').strip() if isinstance(body.get('url'), str) else ''
            if _u:
                _ssrf_bad = _ssrf_guard(_u)
                if _ssrf_bad:
                    return ctx.send_error(_ssrf_bad)
            data = _engine.dispatch(action, dict(ses, **xp))
        elif action == 'close':
            if body.get('all'):
                _engine.close_session(ses['session'])
                data = {'ok': True, 'note': '会话已关闭（登录态保留）'}
            else:
                try:
                    _engine.dispatch('closetab', dict(ses, index=body.get('index')))
                except Exception:
                    pass
                data = {'ok': True}
        else:
            # [20261205 攻坚 bravo] 通用透传：凡引擎注册表有而工具层无专属分支的动作
            # 自动直达引擎——upload_file/drag/shot_element/shot_jpeg/record_video/
            # net_wait/net_dump/console/download_list/ocr/solve_captcha/bookmarks_*/
            # credentials_*/profile_mode_*/settings_*/stream_*/evaluate/resize/scrollto/
            # scrollinfo/viewsource/human_status/touch_human/auto_relogin 等 30+ 个
            # 欠账一次闭环；未来引擎新增动作，工具层零改动即生效。
            # 参数整包透传：引擎各动作按需取键（.get()），多余键无害。
            try:
                _known = set(_engine.list_actions())
            except Exception:
                _known = set()
            if action in _known:
                xp = {k: v for k, v in body.items() if k != 'action'}
                # [C6 2026-12-06 alpha] SSRF 公共层闸：通用透传同样凡 url 必过闸
                _u = (body.get('url') or '').strip() if isinstance(body.get('url'), str) else ''
                if _u:
                    _ssrf_bad = _ssrf_guard(_u)
                    if _ssrf_bad:
                        return ctx.send_error(_ssrf_bad)
                data = _engine.dispatch(action, dict(ses, **xp))
            else:
                return ctx.send_error(
                    '未知 action: %s（工具层支持 open/goto/back/forward/reload/content/'
                    'snapshot/screenshot/click/scroll/wheel/type/fill/press/key/eval/'
                    'tabs/newtab/newtabs/switchtab/closetab/map_site/archive_site/'
                    'site_note/site_memory/dialogs/api_call/emulate/smart_wait/'
                    'smart_click/smart_fill/har_export/track_save/track_note/close/'
                    'file；其余引擎注册表动作（upload_file/drag/ocr/solve_captcha/'
                    'record_video/net_wait 等 30+）已自动透传直达引擎）' % action)
        # T0-S1 成功率统计：file/未知等前置校验路径不走这里；此处为真实执行结果
        try:
            if isinstance(data, dict):
                if data.get('ok', True):
                    _stats_record('ok')
                elif 'timeout' in str(data.get('error') or '').lower():
                    _stats_record('timeout')
                else:
                    _stats_record('fail')
        except Exception:
            pass
        return ctx.send_json(data)
    except Exception as e:
        try:
            _stats_record('timeout' if ('超时' in str(e) or 'timeout' in str(e).lower()) else 'fail')
        except Exception:
            pass
        msg = str(e)
        # 引擎 worker 卡死时的自救提示（与画布节点同款恢复手段）
        if '超时' in msg or 'timeout' in msg.lower():
            try:
                _engine.kill_session(ses['session'])
                msg += '（已自动重建会话，请重试该操作）'
            except Exception:
                pass
        return ctx.send_error('浏览器错误: %s' % msg)
