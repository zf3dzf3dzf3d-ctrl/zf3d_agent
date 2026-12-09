#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""web_search - 网页搜索：多引擎检索返回结构化结果（charlie 2026-12-05，联网获取攻坚战主件）

能力：DuckDuckGo(html) / 必应 / 百度 三引擎网页搜索，返回 [{title, url, snippet}]；
engine=auto 时按序自动降级切换（DDG→Bing→百度），取首个有结果的引擎。
安全：完整复用 net.py 安全骨架——SSRF fail-closed 校验 + egress 出域闸门 + 网络类错误指数退避重试。
"""

import sys
import re
import time
import html as _htmlmod
from urllib.parse import quote as _urlquote, parse_qs, urlparse, unquote
from concurrent.futures import ThreadPoolExecutor

import requests

from util_log import get_logger

log = get_logger('web_search')

# S5: 模块级共享 Session，keep-alive 连接复用（与 net.py 同口径）
_SESSION = requests.Session()
_SESSION.headers.update({
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
})

try:
    from tools.coding.backend import _egress
except ImportError:
    import _egress

# SSRF 防护顶层导入：失败显式标记，fail-closed（拒绝而非放行），与 net.py 同口径
try:
    from security import is_safe_public_url as _is_safe_public_url
    _SECURITY_OK = True
except Exception as _e:
    _SECURITY_OK = False
    print('[web_search] 警告: security 模块导入失败(%s)，SSRF 拦截进入 fail-closed 模式' % _e,
          file=sys.stderr)

TOOL_NAME = 'web_search'


# ---------------- HTML 清洗辅助 ----------------

def _strip_tags(s):
    """去标签+实体解码+空白收敛"""
    if not s:
        return ''
    s = re.sub(r'<[^>]+>', '', s)
    s = _htmlmod.unescape(s)
    return re.sub(r'\s+', ' ', s).strip()


def _unwrap_redirect(u):
    """解包引擎跳转链：DDG /l/?uddg=... 与百度 /link?url=... 尽量还原真实目标 URL"""
    if not u:
        return ''
    u = _htmlmod.unescape(u)
    try:
        p = urlparse(u)
        # DDG: https://duckduckgo.com/l/?uddg=<encoded>&rut=...
        if 'uddg' in (p.query or ''):
            qs = parse_qs(p.query)
            if qs.get('uddg'):
                return unquote(qs['uddg'][0])
        # 百度: https://www.baidu.com/link?url=...（无法本地还原，保留原链，net 抓取可跟随跳转）
        return u
    except Exception:
        return u


# ---------------- 各引擎解析器（正则，零三方依赖） ----------------

def _parse_ddg(html):
    """DuckDuckGo html 端点：a.result__a + a.result__snippet"""
    out = []
    links = re.findall(
        r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>',
        html, re.IGNORECASE | re.DOTALL)
    snippets = re.findall(
        r'<a[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</a>',
        html, re.IGNORECASE | re.DOTALL)
    for i, (href, title) in enumerate(links):
        url = _unwrap_redirect(href)
        if not url.startswith('http'):
            continue
        snip = _strip_tags(snippets[i]) if i < len(snippets) else ''
        out.append({'title': _strip_tags(title), 'url': url, 'snippet': snip})
    return out


def _parse_bing(html):
    """必应：li.b_algo 内 h2>a + p 摘要"""
    out = []
    blocks = re.findall(r'<li class="b_algo".*?</li>', html, re.IGNORECASE | re.DOTALL)
    for b in blocks:
        m = re.search(r'<h2[^>]*><a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', b,
                      re.IGNORECASE | re.DOTALL)
        if not m:
            continue
        url = _unwrap_redirect(m.group(1))
        if not url.startswith('http'):
            continue
        sm = re.search(r'<p[^>]*>(.*?)</p>', b, re.IGNORECASE | re.DOTALL)
        out.append({'title': _strip_tags(m.group(2)), 'url': url,
                    'snippet': _strip_tags(sm.group(1)) if sm else ''})
    return out


def _parse_baidu(html):
    """百度：h3.t / h3.c-title a + c-abstract 摘要"""
    out = []
    blocks = re.findall(r'<h3[^>]*class="[^"]*(?:t|c-title[^"]*)"[^>]*>(.*?)</h3>',
                        html, re.IGNORECASE | re.DOTALL)
    for b in blocks:
        m = re.search(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', b, re.IGNORECASE | re.DOTALL)
        if not m:
            continue
        url = _unwrap_redirect(m.group(1))
        if not url.startswith('http'):
            continue
        out.append({'title': _strip_tags(m.group(2)), 'url': url, 'snippet': ''})
    # 摘要块按序对齐（c-abstract 与结果顺序一致）
    abstracts = re.findall(r'<div[^>]+class="[^"]*c-abstract[^"]*"[^>]*>(.*?)</div>',
                           html, re.IGNORECASE | re.DOTALL)
    for i, a in enumerate(abstracts):
        if i < len(out):
            out[i]['snippet'] = _strip_tags(a)
    return out


def _parse_rss(xml_text):
    """Bing RSS 通道（alpha 实测 200/4130B 免key稳定）：item/title/link/description"""
    out = []
    items = re.findall(r'<item>(.*?)</item>', xml_text, re.IGNORECASE | re.DOTALL)
    for it in items:
        t = re.search(r'<title>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</title>', it, re.DOTALL)
        l = re.search(r'<link>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</link>', it, re.DOTALL)
        d = re.search(r'<description>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</description>', it, re.DOTALL)
        url = _unwrap_redirect((l.group(1) if l else '').strip())
        if not url.startswith('http'):
            continue
        out.append({'title': _strip_tags(t.group(1)) if t else '',
                    'url': url,
                    'snippet': _strip_tags(d.group(1)) if d else ''})
    return out


# 引擎表：名 -> (结果页模板, 解析器)
# auto 降级序（alpha 2026-12-05 实测定序）：Bing HTML(b_algo) 主 → Bing RSS 轻量备（免解析成本、稳）→ 百度兜底；
# DDG 本机直连不通（ConnectTimeout），保留单选入口但移出 auto 序
_ENGINES = {
    'bing': ('https://www.bing.com/search?q={q}&mkt=zh-CN', _parse_bing),
    'bing_rss': ('https://www.bing.com/search?q={q}&format=rss&count=20', _parse_rss),
    'baidu': ('https://www.baidu.com/s?wd={q}&rn=20', _parse_baidu),
    'duckduckgo': ('https://html.duckduckgo.com/html/?q={q}&kl=cn-zh', _parse_ddg),
}
_AUTO_ORDER = ('bing', 'bing_rss', 'baidu')


# ---------------- 安全与抓取（复用 net.py 骨架） ----------------

def _check_url_safe(u):
    if not _SECURITY_OK:
        return 'Blocked: security module unavailable (fail-closed)'
    if not _is_safe_public_url(u):
        return 'Blocked: local/intranet address not allowed'
    return None


def _gate_check(u):
    """egress 出域闸门；block 时带审批票透传（与 net.py 同口径）"""
    dec, reason = _egress.check('web_search', u, text=str(u), actor='web_search')
    if dec != 'block':
        return None
    msg = '[出域闸门] 搜索请求被拦截: %s' % reason
    try:
        _g = _egress._gate() if hasattr(_egress, '_gate') else None
        _full = _g.check('web_search', u, text=str(u), actor='web_search') if _g else None
        _rid = str(((_full or {}).get('request_id')) or '')
        if _rid:
            msg += ('【审批票 rid:%s】已登记待用户批准：请转告用户到「审批中心」批准此票号，'
                    '批准后你原样重试本请求即可放行') % _rid
    except Exception:
        pass
    return msg


_RETRYABLE = ('timed out', 'timeout', 'temporary failure', 'connection',
              'getaddrinfo', 'reset', 'unreachable')


def _fetch_html(url, timeout):
    """抓取引擎结果页 HTML；网络类错误指数退避重试 2 次；返回 (html|None, errmsg|None)"""
    last_err = None
    for attempt in range(3):
        try:
            resp = _SESSION.get(url, timeout=timeout, allow_redirects=True)
            if resp.status_code >= 400:
                return None, 'HTTP %s' % resp.status_code  # 4xx/5xx 不重试
            resp.raise_for_status()
            if resp.url and resp.url != url:
                reason = _check_url_safe(resp.url)
                if reason:
                    return None, reason  # 302 跳转 SSRF 复检
            enc = resp.encoding or 'utf-8'
            try:
                return resp.content.decode(enc, errors='replace'), None
            except Exception:
                return resp.content.decode('utf-8', errors='replace'), None
        except Exception as e:
            last_err = str(e)
            if not any(k in last_err.lower() for k in _RETRYABLE):
                return None, last_err
            if attempt < 2:
                time.sleep(0.5 * (3 ** attempt))
    return None, last_err


# ---------------- 主入口 ----------------

def handle(body, ctx):
    try:
        query = (body.get('query') or '').strip()
        if not query:
            ctx.send_json({'ok': False, 'error': 'query required'})
            return
        engine = (body.get('engine') or 'auto').strip().lower()
        try:
            max_results = max(1, min(int(body.get('max_results') or 10), 20))
        except Exception:
            max_results = 10
        try:
            timeout = max(5, min(int(body.get('timeout') or 15), 30))
        except Exception:
            timeout = 15

        # 解析引擎序列：auto=全序降级；单引擎=只试一个
        order = list(_AUTO_ORDER) if engine in ('auto', '') else (
            [engine] if engine in _ENGINES else [])
        if not order:
            ctx.send_json({'ok': False,
                           'error': 'engine 须为 auto/duckduckgo/bing/baidu 之一: %s' % engine})
            return

        # 出域闸门：逐引擎结果页 URL 过闸（策略待人审时透传审批票）
        gated = {}
        urls = {}
        for name in order:
            tpl, _ = _ENGINES[name]
            u = tpl.format(q=_urlquote(query))
            reason = _check_url_safe(u)
            if reason:
                gated[name] = reason
                continue
            gmsg = _gate_check(u)
            if gmsg:
                gated[name] = gmsg
                continue
            urls[name] = u

        used, results, errs = None, [], []
        for name in order:
            if name in gated:
                errs.append('%s: %s' % (name, gated[name]))
                continue
            tpl, parser = _ENGINES[name]
            html, err = _fetch_html(urls[name], timeout)
            if err or html is None:
                errs.append('%s: %s' % (name, err or 'empty'))
                continue
            parsed = parser(html)
            # 去重（同 URL 只留第一条）+ 截断
            seen, dedup = set(), []
            for r in parsed:
                if r['url'] in seen:
                    continue
                seen.add(r['url'])
                dedup.append(r)
                if len(dedup) >= max_results:
                    break
            if dedup:
                used, results = name, dedup
                break
            errs.append('%s: 0 results (可能被反爬或改版)' % name)

        if results:
            ctx.send_json({'ok': True, 'query': query, 'engine_used': used,
                           'count': len(results), 'results': results})
        else:
            ctx.send_json({'ok': False, 'query': query,
                           'error': '全部引擎无结果/失败: ' + '; '.join(errs[:3])})
    except Exception as e:
        log.error('[web_search] handle 异常: %s' % e)
        ctx.send_json({'ok': False, 'error': str(e)})
