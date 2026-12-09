# -*- coding: utf-8 -*-
"""browser_plugin.actions_misc —— 其余动作（拆包未归类，待后续归域）。

[20261206 第9组-B2 bravo] 自 engine.py AST 精确搬出（函数体字节级原样），
经 engine.register 挂载注册表；导入 engine 前置完成，无循环导入。
"""

from .engine import PlaywrightError, _ARCHIVE_DIR, _LINK_JS, _act_run, _domain_of, _run_in, _safe_name, _sessions
from .engine import _site_mem_touch, close_session, get_session, logging, os, re, register, time


@register('close')
def _act_close(engine, params):
    s = engine
    sn = params.get('session') or 'default'
    if params.get('close_session'):
        return close_session(sn)
    s = _sessions.get(sn)
    if not s:
        return {'ok': True, 'closed': False}
    # 只关浏览器上下文，保留会话对象（同会话直接执行，不再排队）
    def _do(s=s):
        if s._ctx:
            try:
                s._ctx.close()
            except PlaywrightError:  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)
        s._ctx = None
        s.active = None
        return {'ok': True, 'closed': True}
    if s is engine or (engine and sn == engine.name):
        return _do()
    return s.run(_do)


@register('evaluate')
def _act_evaluate(engine, params):
    s = engine
    def _do():
        ctx, page = s._ensure()
        page = s._pick_page(params.get('index'))
        return {'ok': True, 'result': page.evaluate(params.get('expr') or '1')}
    return _act_run(s, params, _do)


@register('map_site')
def _act_map_site(engine, params):
    """抓取当前页面同域全部链接。params: session, index, limit"""
    sn = params.get('session') or 'default'
    s = get_session(sn)
    limit = max(1, min(int(params.get('limit') or 500), 2000))

    def _do():
        page = s._pick_page(params.get('index'))
        entry = page.url
        try:
            title = page.title()
        except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            title = ''
        links = page.evaluate(_LINK_JS) or []
        seen = set()
        out = []
        for it in links:
            href = it.get('href')
            if not href or href in seen:
                continue
            seen.add(href)
            out.append({'href': href, 'label': it.get('label') or ''})
            if len(out) >= limit:
                break
        return {'ok': True, 'entry_url': entry, 'title': title,
                'count': len(out), 'links': out}
    r = _run_in(sn, None, _do)
    try:
        _site_mem_touch(_domain_of(r.get('entry_url') or ''), 'map_site',
                        r.get('entry_url') or '', r.get('title') or '',
                        r.get('count') or 0)
    except (OSError, ValueError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        logging.debug("swallow", exc_info=True)
    return r


@register('archive_site')
def _act_archive_site(engine, params):
    """一键抓链接并落档。params: session, title, note, limit, mode('write'|'diff')"""
    sn = params.get('session') or 'default'
    s = get_session(sn)
    limit = max(1, min(int(params.get('limit') or 500), 2000))
    mode = params.get('mode') or 'write'

    def _do():
        page = s._pick_page(params.get('index'))
        entry = page.url
        try:
            title = page.title()
        except (AttributeError, TypeError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
            title = ''
        links = page.evaluate(_LINK_JS) or []
        seen = set()
        fresh = []
        for it in links:
            href = it.get('href')
            if not href or href in seen:
                continue
            seen.add(href)
            fresh.append({'href': href, 'label': it.get('label') or ''})
            if len(fresh) >= limit:
                break

        domain = _safe_name(_domain_of(entry))
        os.makedirs(_ARCHIVE_DIR, exist_ok=True)
        path = os.path.join(_ARCHIVE_DIR, domain + '.md')
        idx_path = os.path.join(_ARCHIVE_DIR, '_索引.md')

        old_hrefs = set()
        if os.path.isfile(path):
            try:
                with open(path, encoding='utf-8') as f:
                    for line in f:
                        m = re.match(r'^- \[(.*?)\]\((.*?)\)', line.strip())
                        if m:
                            old_hrefs.add(m.group(2))
            except (PlaywrightError, OSError, ValueError, TypeError, KeyError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
                logging.debug("swallow", exc_info=True)

        if mode == 'diff':
            new_links = [l for l in fresh if l['href'] not in old_hrefs]
            gone = sorted(old_hrefs - seen)
            return {'ok': True, 'mode': 'diff', 'domain': domain,
                    'archive': path, 'old_count': len(old_hrefs),
                    'fresh_count': len(fresh),
                    'new': [l['href'] for l in new_links],
                    'gone': gone}

        # write 模式：追加合并
        merged = dict(old_hrefs)
        added = []
        now = time.strftime('%Y-%m-%d %H:%M')
        lines = []
        if not os.path.isfile(path):
            lines.append('# 网站档案：' + (params.get('title') or title or domain))
            lines.append('')
            lines.append('- 入口URL: ' + entry)
            lines.append('- 首次建档: ' + now)
            lines.append('')
        lines.append('## 抓取记录 ' + now)
        if params.get('note'):
            lines.append('> ' + str(params['note']))
        lines.append('')
        for l in fresh:
            star = '' if l['href'] in merged else ' 🆕'
            if l['href'] not in merged:
                added.append(l['href'])
            merged.add(l['href'])
            lines.append('- [%s](%s)%s' % (l['label'] or l['href'], l['href'], star))
        lines.append('')
        with open(path, 'a', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')

        # 登记索引
        idx_line = '- [%s](%s) · %d 链接 · 更新 %s\n' % (
            domain, entry, len(merged), now)
        idx_exists = os.path.isfile(idx_path)
        idx_content = ''
        if idx_exists:
            with open(idx_path, encoding='utf-8') as f:
                idx_content = f.read()
        if ('(' + entry + ')') not in idx_content:
            if not idx_exists:
                idx_content = '# 网站档案索引\n\n'
            idx_content += idx_line
            with open(idx_path, 'w', encoding='utf-8') as f:
                f.write(idx_content)

        return {'ok': True, 'mode': 'write', 'domain': domain,
                'archive': path, 'index': idx_path,
                'fresh_count': len(fresh), 'total': len(merged),
                'added': len(added), 'entry_url': entry}
    r = _run_in(sn, None, _do)
    try:
        if r.get('mode') == 'write':
            _site_mem_touch(_domain_of(r.get('entry_url') or ''),
                            'archive_site', r.get('entry_url') or '',
                            params.get('note') or '')
    except (OSError, ValueError):  # 具体化(治理v2-P0措施3): 窄化捕获宽度,业务逻辑零改动;吞因:降级容错,原swallow日志保留
        logging.debug("swallow", exc_info=True)
    return r
