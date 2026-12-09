# -*- coding: utf-8 -*-
"""browser_plugin.actions_data —— 数据管理域（书签/凭据/画像模式/下载/流）。

[20261206 第9组-B2 bravo] 自 engine.py AST 精确搬出（函数体字节级原样），
经 engine.register 挂载注册表；导入 engine 前置完成，无循环导入。
"""

from .engine import PlaywrightError, _act_run, _load_bookmarks, _save_bookmarks, _walk_chrome_folder, json, logging, os
from .engine import register


@register('credentials_save')
def _act_credentials_save(engine, params):
    """把当前页所在域的登录态（cookies+localStorage）存入凭据表。"""
    s = engine
    sn = params.get('session') or 'default'
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        from browser_plugin.credentials import credentials_save
        return credentials_save(ctx, page, session=sn,
                                note=params.get('note', ''))
    return _act_run(s, params, _do)


@register('credentials_restore')
def _act_credentials_restore(engine, params):
    """把凭据表中该域的登录态恢复到当前会话，然后刷新页面生效。
    from_key: 可指定借用其他工作台的登录态（形如 wb2:zf3d.com）。"""
    s = engine
    sn = params.get('session') or 'default'
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        from browser_plugin.credentials import credentials_restore
        r = credentials_restore(ctx, page, session=sn,
                                from_key=params.get('from_key'))
        if r.get('ok'):
            try:
                page.reload(timeout=30000)
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
        return r
    return _act_run(s, params, _do)


@register('credentials_query')
def _act_credentials_query(engine, params):
    """B1: 查询某域名的全部历史登录态（含其他工作台，供打开网站前提示/借用）。"""
    from browser_plugin.credentials import credentials_query
    domain = params.get('domain') or ''
    if not domain:
        return {'ok': False, 'error': '需要 domain 参数'}
    return {'ok': True, 'domain': domain,
            'entries': credentials_query(domain, exclude_session=params.get('session'))}


# ---- B3: IE缓存模式（profile 整档 zip 存取） ----
@register('profile_mode_save')
def _act_profile_mode_save(engine, params):
    """把当前浏览器 profile 整体打包为登录态档案（含缓存/IndexedDB，比快照更彻底）。"""
    from browser_plugin.login_state import profile_save
    return profile_save(params.get('name') or 'default')


@register('profile_mode_restore')
def _act_profile_mode_restore(engine, params):
    """还原登录态档案到 profile（建议先 close 浏览器会话再还原）。"""
    from browser_plugin.login_state import profile_restore
    return profile_restore(params.get('name') or '')


@register('profile_mode_list')
def _act_profile_mode_list(engine, params):
    from browser_plugin.login_state import profile_list
    return {'ok': True, 'states': profile_list()}


@register('profile_mode_delete')
def _act_profile_mode_delete(engine, params):
    from browser_plugin.login_state import profile_delete
    name = params.get('name') or ''
    if not name:
        return {'ok': False, 'error': '需要 name 参数'}
    return profile_delete(name)


@register('credentials_list')
def _act_credentials_list(engine, params):
    from browser_plugin.credentials import credentials_list
    return {'ok': True, 'entries': credentials_list()}


@register('credentials_delete')
def _act_credentials_delete(engine, params):
    from browser_plugin.credentials import credentials_delete
    key = params.get('key') or ''
    if not key:
        return {'ok': False, 'error': '需要 key（形如 default:zf3d.com）'}
    return credentials_delete(key)


@register('stream_start')
def _act_stream_start(engine, params):
    """启动 CDP screencast：Chromium 画面变化时主动推帧（worker 线程内）。"""
    s = engine
    def _do():
        return s.stream_start(params.get('quality') or 60)
    return _act_run(s, params, _do)


@register('stream_stop')
def _act_stream_stop(engine, params):
    s = engine
    def _do():
        return s.stream_stop()
    return _act_run(s, params, _do)


@register('stream_poll')
def _act_stream_poll(engine, params):
    """画布节点实时流轮询：驱动一次 pump（落盘最新帧），返回流帧签名。
    前端高频轮询本动作，签名变了才拉 /api/browser?action=shot&src=stream 图。"""
    s = engine
    def _do():
        sig = s.stream_pump()
        # 自愈：推流掉了（服务重启/会话回收/newtab 后未重启）且没有其他节点在推流时，自动重启
        streaming = bool(getattr(s, '_stream_on', False))
        if not streaming:
            try:
                r = s.stream_start(60)
                streaming = bool(r.get('streaming'))
                if streaming:
                    s.stream_pump()  # 立即落一帧，避免前端继续拉旧图
                    sig = s.stream_sig()
            except (PlaywrightError, OSError) as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                import logging
                _sid = getattr(s, 'sid', None) or getattr(s, 'name', None) or id(s)
                logging.getLogger(__name__).warning('stream 自愈重启失败(会话=%s): %s', _sid, e)
        url = ''
        try:
            url = s.active.url
        except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        # 标签跟随：URL 变了才回读一次标题（缓存），供前端标题栏立即同步
        title = ''
        try:
            if url and url != getattr(s, '_poll_url', None):
                s._poll_url = url
                s.last_title = s.active.title()
            title = getattr(s, 'last_title', '') or ''
        except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            logging.debug("swallow", exc_info=True)
        return {'ok': True, 'sig': sig, 'url': url, 'title': title,
                'streaming': bool(getattr(s, '_stream_on', False)),
                'human_active': s.human_active(), 'human_note': (s.human_note if s.human_active() else ''),
                'ai_active': s.ai_active()}
    return _act_run(s, params, _do)


@register('download_list')
def _act_download_list(engine, params):
    s = engine
    """查看已捕获的文件下载记录与保存目录。参数: limit 条数。"""
    def _do():
        ctx, page = s._ensure()
        r = s.download_list(limit=params.get('limit', 20))
        r['ok'] = True
        return r
    return _act_run(s, params, _do)


@register('bookmarks_list')
def _act_bookmarks_list(engine, params):
    return {'ok': True, 'bookmarks': _load_bookmarks()}


@register('bookmarks_add')
def _act_bookmarks_add(engine, params):
    url = (params.get('url') or '').strip()
    if not url:
        return {'ok': False, 'error': '缺少 url'}
    items = _load_bookmarks()
    if any(b.get('url') == url for b in items):
        return {'ok': True, 'duplicate': True, 'bookmarks': items}
    items.append({'title': params.get('title') or url, 'url': url})
    _save_bookmarks(items)
    return {'ok': True, 'bookmarks': items}


@register('bookmarks_del')
def _act_bookmarks_del(engine, params):
    url = (params.get('url') or '').strip()
    items = _load_bookmarks()
    n = len(items)
    items = [b for b in items if b.get('url') != url]
    if len(items) == n:
        return {'ok': False, 'error': '书签不存在'}
    _save_bookmarks(items)
    return {'ok': True, 'bookmarks': items}


@register('bookmarks_import_chrome')
def _act_bookmarks_import_chrome(engine, params):
    """从本机 Chrome / Edge / Brave 的收藏文件导入全部书签。

    params:
      browser: chrome / edge / brave（默认自动按 chrome→edge→brave 顺序找）
      profile: 浏览器 profile 名，默认 Default
      replace: true 则清空现有书签后导入（默认合并去重）
    """
    browser = (params.get('browser') or '').lower()
    profile = params.get('profile') or 'Default'
    local = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~\\AppData\\Local')
    candidates = []
    if browser:
        candidates.append(os.path.join(local, browser, 'User Data', profile, 'Bookmarks'))
    else:
        for b in ('Google\\Chrome', 'Microsoft\\Edge', 'BraveSoftware\\Brave-Browser'):
            candidates.append(os.path.join(local, b, 'User Data', profile, 'Bookmarks'))

    src = next((p for p in candidates if os.path.exists(p)), None)
    if not src:
        tried = '; '.join(candidates)
        return {'ok': False, 'error': '未找到浏览器收藏文件，尝试过: ' + tried}

    try:
        with open(src, encoding='utf-8-sig') as f:
            data = json.load(f)
    except PermissionError:
        return {'ok': False, 'error': '收藏文件被浏览器占用（浏览器正在运行）。请关闭浏览器后重试，或复制 Bookmarks 文件后指定路径。'}
    except (PlaywrightError, OSError, ValueError, TypeError, KeyError) as e:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        return {'ok': False, 'error': '读取收藏文件失败: %s' % e}

    roots = data.get('roots', {})
    out = []
    for key in ('bookmark_bar', 'other', 'synced'):
        node = roots.get(key)
        if node:
            fname = {'bookmark_bar': '收藏栏', 'other': '其他收藏', 'synced': '移动设备'}.get(key, key)
            _walk_chrome_folder(node, fname, out)

    if not out:
        return {'ok': False, 'error': '收藏文件中没有书签: ' + src}

    items = [] if params.get('replace') else _load_bookmarks()
    have = {b.get('url') for b in items}
    added = 0
    for b in out:
        if b['url'] not in have:
            items.append(b)
            have.add(b['url'])
            added += 1
    _save_bookmarks(items)
    return {'ok': True, 'source': src, 'found': len(out), 'added': added,
            'total': len(items), 'bookmarks': items}
