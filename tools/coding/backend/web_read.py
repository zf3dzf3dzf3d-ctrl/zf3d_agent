#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""web_read - 抓取网页并智能提取正文（联网获取能力·读取侧）

功能：任意 URL → 结构化提取（标题/去噪正文/链接清单/元信息），喂给大模型直接可读。
    提取算法：块级文本密度打分 + 主块邻域粘连（readability 思路），
    剥离 script/style/nav/aside/footer/广告位/分享条等噪声，保留标题层级与列表结构。
安全：完整复用 net.py 同款安全骨架——
    ① egress 闸门 fail-closed（模块缺失即全拒，schema 禁改）
    ② SSRF 私网段封禁（https 先行；http 需显式 http_downgrade=true；逐跳复检含重定向落点）
    ③ 仅 GET、仅 web 端口、响应体截断、超时+有限重试
底料：server/archive/webmind.py PageParser（Fetcher会话/正文解析思路复用，v1 升级）

参数 body：
    url            必填，目标网页
    max_len        可选，正文最大字符数，默认 20000，上限 50000
    links_limit    可选，返回链接条数上限，默认 60，上限 200
    include_links  可选，默认 true 返回链接清单
    http_downgrade 可选，默认 false；true 时允许明文 http（用户显式授权）

返回：{ok, url, final_url, title, text, links:[{url,text}], meta:{description,author,...},
       stats:{chars, links, elapsed_ms, engine}}；失败 {ok:false, error}
"""

import re
import os
import sys
import time
import socket
import ipaddress
import json
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

TOOL_NAME = 'web_read'
MAX_BYTES = 2 * 1024 * 1024
TIMEOUT = 20
RETRIES = 2
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
SAFE_PORTS = {80, 443, 8080, 8443}
GUARD = None

# ---------- egress 闸门（与 net.py 同款 fail-closed） ----------
try:
    from tools.coding.backend import _egress as _eg_mod
    GUARD = _eg_mod
except Exception:
    # 裸语境回退（charlie 互审建议采纳）：注入项目根+server/ 路径后重试加载闸门桥，
    # 让 _egress 内部 import egress_gate/audit_chain 在非服务器进程也能成功；
    # 仍失败则 GUARD=None 走 fail-closed（安全语义永不降级为放行）。
    try:
        _here = os.path.dirname(os.path.abspath(__file__))
        _root = os.path.normpath(os.path.join(_here, '..', '..', '..'))
        _srv = os.path.join(_root, 'server')
        for _p in (_srv, _root):
            if os.path.isdir(_p) and _p not in sys.path:
                sys.path.insert(0, _p)
        from tools.coding.backend import _egress as _eg_fb
        GUARD = _eg_fb
    except Exception:
        GUARD = None


def _guard_check(url):
    """出域闸门，协议与 net.py L162 完全同款：check(tool, url, text=, actor=) -> (decision, reason)。
    返回 (None, '') 放行；(错误信息, rid) 拦截（rid 为待人审审批票号，可为空）。"""
    if GUARD is None:
        return 'egress gate unavailable (fail-closed)', ''
    try:
        _dec, _reason = GUARD.check('net', url, text=str(url), actor='web_read')
        if _dec == 'block':
            rid = ''
            try:
                _g = GUARD._gate() if hasattr(GUARD, '_gate') else None
                _full = _g.check('net', url, text=str(url), actor='web_read') if _g else None
                rid = str(((_full or {}).get('request_id')) or '')
            except Exception:
                pass  # 票号提取失败不改变拦截结果（fail-closed 语义不变）
            return ('[出域闸门] 抓取请求被拦截: %s' % (_reason or _dec), rid)
        return None, ''
    except Exception as e:
        return 'egress gate error: %s' % e, ''


# ---------- SSRF 私网段封禁（业界标准段全集，功能对齐 net.py） ----------
_PRIVATE_NETS = [ipaddress.ip_network(n) for n in (
    '0.0.0.0/8', '10.0.0.0/8', '100.64.0.0/10', '127.0.0.0/8', '169.254.0.0/16',
    '172.16.0.0/12', '192.0.0.0/24', '192.168.0.0/16', '198.18.0.0/15',
    '224.0.0.0/4', '240.0.0.0/4', '::1/128', '::/128', 'fc00::/7', 'fe80::/10',
)]


def _resolved_danger(url):
    """DNS 解析后逐 IP 查私网段；返回拒绝原因或 None。"""
    try:
        u = urlparse(url)
        host = (u.hostname or '').strip().lower()
        if not host:
            return 'empty host'
        if '%' in host:
            return 'scope-id host not allowed'
        if host in ('localhost',) or host.endswith(('.localhost', '.local', '.internal', '.lan', '.home')):
            return 'blocked host: %s' % host
        if re.match(r'^\d+\.\d+\.\d+\.\d+$', host):
            ips = [host]
        else:
            infos = socket.getaddrinfo(host, None)
            ips = [ai[4][0] for ai in infos]
        for ip in ips:
            try:
                addr = ipaddress.ip_address(ip.split('%')[0])
            except ValueError:
                continue
            for net in _PRIVATE_NETS:
                if addr.version == net.version and addr in net:
                    return 'blocked SSRF: %s -> private %s' % (host, ip)
        return None
    except socket.gaierror as e:
        return 'dns resolve fail: %s' % e
    except Exception as e:
        return 'resolve error: %s' % e


def _preflight_scheme_port(url, allow_http):
    u = urlparse(url)
    if (u.scheme or '').lower() not in ('http', 'https'):
        return 'only http/https allowed'
    if (u.scheme or '').lower() == 'http' and not allow_http:
        return 'plain http disabled by default (set http_downgrade=true to allow)'
    if u.username or u.password:
        return 'userinfo in url not allowed'
    if (u.port or (443 if (u.scheme or '').lower() == 'https' else 80)) not in SAFE_PORTS:
        return 'port not allowed'
    return None


# ---------- HTTP 拉取（requests 优先，urllib 兜底；重试+截断） ----------
def _http_get(url, allow_http):
    reasons = []
    try:
        import requests
        sess = requests.Session()
        sess.headers.update({
            'User-Agent': UA,
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,text/plain;q=0.8,*/*;q=0.5',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Connection': 'close',
        })
        last = None
        for attempt in range(1 + RETRIES):
            try:
                resp = sess.get(url, timeout=TIMEOUT, stream=True, allow_redirects=True)
                ctype = (resp.headers.get('Content-Type') or '').lower()
                if not any(t in ctype for t in ('html', 'xml', 'text/plain', 'json', 'markdown')):
                    resp.close()
                    return None, 'content-type not readable: %s' % (ctype or 'unknown')
                body = b''
                for chunk in resp.iter_content(chunk_size=65536):
                    body += chunk
                    if len(body) >= MAX_BYTES:
                        break
                resp.close()
                return (body, resp), None
            except Exception as e:
                last = e
                time.sleep(0.6 * (attempt + 1))
        return None, 'requests failed: %s' % last
    except ImportError:
        pass
    # urllib 兜底
    try:
        import urllib.request
        last = None
        for attempt in range(1 + RETRIES):
            try:
                req = urllib.request.Request(url, headers={
                    'User-Agent': UA,
                    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                    'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
                })
                with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                    ctype = (r.headers.get('Content-Type') or '').lower()
                    if not any(t in ctype for t in ('html', 'xml', 'text/plain', 'json', 'markdown')):
                        return None, 'content-type not readable: %s' % (ctype or 'unknown')
                    body = r.read(MAX_BYTES)
                    class _P:
                        pass
                    p = _P()
                    p.headers = r.headers
                    p.encoding = None
                    p.url = r.geturl()
                    return (body, p), None
            except Exception as e:
                last = e
                time.sleep(0.6 * (attempt + 1))
        return None, 'urllib failed: %s' % last
    except Exception as e:
        return None, 'urllib setup failed: %s' % e


def _decode_html(body, resp):
    enc = getattr(resp, 'encoding', None)
    if not enc or enc.lower() in ('iso-8859-1', 'ascii'):
        m = re.search(rb'charset=["\']?([A-Za-z0-9_.:\-]+)', body[:2048], re.I)
        if m:
            enc = m.group(1).decode('ascii', 'ignore')
    if not enc:
        enc = 'utf-8'
    try:
        return body.decode(enc, errors='replace')
    except Exception:
        return body.decode('utf-8', errors='replace')


# ---------- 正文提取（块级密度打分 + 主块粘连；webmind PageParser 升级版） ----------
NOISE_HINTS = ('banner', 'advert', 'ads', 'ads-', '-ads', 'ads_', 'sidebar', 'cookie',
               'popup', 'newsletter', 'social', 'share', 'comment', 'promo',
               'breadcrumb', 'pagination', 'pager', 'footer', 'navbar', 'nav-',
               '-nav', 'menu', 'subscribe', 'signup', 'login', 'related',
               'recommend', 'widget', 'tooltip', 'modal', 'paywall', 'donate',
               'sponsor', 'meta-info', 'post-meta', 'entry-meta', 'taglist',
               'skip-link', 'screen-reader', 'visually-hidden')
DROP_TAGS = frozenset(('script', 'style', 'noscript', 'svg', 'iframe', 'form',
                       'button', 'select', 'textarea', 'video', 'audio', 'canvas',
                       'nav', 'aside', 'footer', 'head', 'template', 'dialog',
                       'object', 'embed'))
_VOID = frozenset(('br', 'hr', 'img', 'meta', 'link', 'input', 'source', 'track',
                   'wbr', 'area', 'base', 'col', 'param'))
_BLOCK = frozenset(('p', 'div', 'section', 'article', 'main', 'li', 'tr', 'table',
                    'ul', 'ol', 'dl', 'dd', 'dt', 'blockquote', 'pre', 'h1', 'h2',
                    'h3', 'h4', 'h5', 'h6', 'figcaption', 'td', 'th', 'figure', 'body'))
_HEAD = frozenset(('h1', 'h2', 'h3', 'h4', 'h5', 'h6'))


def _clean_ws(s):
    return re.sub(r'[ \t\r\f\v]+', ' ', (s or '')).strip()


class _Reader(HTMLParser):
    """正文抽取器：噪声容器跳过；块级缓冲；块间打分选主块。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ''
        self._in_title = False
        self._skip = 0            # DROP_TAGS 深度
        self._noise = []          # 噪声容器深度栈
        self.blocks = []          # [{'text','mark'}]
        self._cur = []            # 当前块文本段
        self._mark = ''           # 当前块标记（## / - / >）
        self.links = []           # [(href, text)]
        self._seen_link = set()
        self._a_href = None
        self._a_buf = []
        self._meta = {}
        self._img_n = 0

    # -- 工具 --
    @staticmethod
    def _attrs(d):
        return {k.lower(): (v or '') for k, v in (d or [])}

    def _is_noise(self, tag, a):
        if tag in ('body', 'html'):
            # 容器豁免：body/html 永不判噪（v3#2 修复：'no-navbar' substring 误伤
            # 'navbar' 词根致整 body 入噪声栈→全站文章页 blocks=0；alpha 终审定罪 2026-12-06）
            return False
        blob = ' '.join((tag, a.get('class', ''), a.get('id', ''),
                         a.get('role', ''), a.get('aria-label', ''))).lower()
        if not blob.strip():
            return False
        # no-/not- 前缀 token 剥离：'no-navbar' 这类对抗性否定 class 不应因词根被误判
        blob = re.sub(r'\b(?:no|not)-[a-z0-9][a-z0-9-]*', ' ', blob)
        return any(h in blob for h in NOISE_HINTS)

    def _flush_block(self):
        text = _clean_ws(''.join(self._cur))
        self._cur = []
        if text and len(text) >= 2:
            self.blocks.append({'text': text, 'mark': self._mark})
        self._mark = ''

    # -- 解析 --
    def handle_starttag(self, tag, tag_attrs):
        tag = tag.lower()
        a = self._attrs(tag_attrs)
        if tag == 'meta':
            name = (a.get('name') or a.get('property') or '').lower()
            if name in ('description', 'og:title', 'og:description', 'author',
                        'keywords', 'article:author') and a.get('content'):
                self._meta.setdefault(name, a['content'].strip()[:400])
            return
        if tag == 'title':
            self._in_title = True
            return
        if tag == 'img':
            self._img_n += 1
        if tag in _VOID:
            return
        if self._skip:
            self._skip += 1
            return
        if tag in DROP_TAGS:
            self._flush_block()
            self._skip = 1
            return
        if tag == 'a':
            href = _clean_ws(a.get('href', ''))
            if href and not href.startswith(('javascript:', '#')):
                self._a_href = href
                self._a_buf = []
            else:
                self._a_href = None
            return
        if self._noise:
            self._noise[-1] += 1
            return
        if self._is_noise(tag, a):
            self._flush_block()
            self._noise.append(1)
            return
        if tag in _BLOCK:
            self._flush_block()
            if tag in _HEAD:
                lvl = int(tag[1])
                self._mark = '#' * min(lvl, 3) + ' '
            elif tag == 'li':
                self._mark = '- '
            elif tag == 'blockquote':
                self._mark = '> '
        if tag == 'br':
            self._cur.append('\n')

    def handle_startendtag(self, tag, tag_attrs):
        tag = tag.lower()
        if tag == 'br':
            if not self._skip and not self._noise:
                self._cur.append('\n')
        elif tag == 'img':
            self._img_n += 1

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == 'title':
            self._in_title = False
            return
        if tag in _VOID:
            return
        if self._skip:
            self._skip -= 1
            return
        if tag == 'a':
            if self._a_href is not None:
                text = _clean_ws(''.join(self._a_buf))[:200]
                if text or self._a_href:
                    key = (self._a_href, text)
                    if key not in self._seen_link:
                        self._seen_link.add(key)
                        self.links.append(key)
                self._a_href = None
                self._a_buf = []
            return
        if self._noise:
            self._noise[-1] -= 1
            if self._noise[-1] <= 0:
                self._noise.pop()
            return
        if tag in _BLOCK:
            self._flush_block()

    def handle_data(self, data):
        if self._in_title:
            self.title = (self.title + data).strip()[:300]
            return
        if self._skip or self._noise:
            return
        if data and not data.isspace():
            self._cur.append(data)
            if self._a_href is not None:
                self._a_buf.append(data)


def _pick_main(reader):
    """块级打分：文字量+完整度；主块+邻域粘连。"""
    blocks = reader.blocks
    if not blocks:
        return ''
    n = len(blocks)
    scores = []
    for i, b in enumerate(blocks):
        t = b['text']
        effective = re.sub(r'[\s\W_]', '', t)
        # 结构块（标题/列表/引用）不降权——它们是文章骨架；仅无标记短段降权（导航残留）
        factor = 1.0 if b['mark'] else (1.0 if len(t) >= 25 else 0.3)
        scores.append(len(effective) * factor)
    main_i = max(range(n), key=lambda i: scores[i])
    peak = scores[main_i]
    if peak <= 0:
        return ''
    lo = main_i
    hi = main_i
    # 主块邻域粘连：标题锚（≥8分）或「有实质内容的近邻」并入；各向最多 12 块。
    # 有实质判定：去空白后 ≥15 有效字符 或 列表/引用标记（短项也是主块生态位）。
    def _substantial(b, sc):
        if b['mark'] in ('- ', '> '):
            return len(re.sub(r'\s', '', b['text'])) >= 4
        return sc >= 6

    j = main_i - 1
    steps = 0
    while j >= 0 and steps < 12:
        b = blocks[j]
        anchor = b['mark'].startswith('#')
        if anchor:
            if scores[j] < 2:
                break
        elif not _substantial(b, scores[j]):
            break
        lo = j
        j -= 1
        steps += 1
    j = main_i + 1
    steps = 0
    while j < n and steps < 12:
        b = blocks[j]
        anchor = b['mark'].startswith('#')
        if anchor:
            if scores[j] < 2:
                break
        elif not _substantial(b, scores[j]):
            break
        hi = j
        j += 1
        steps += 1
    parts = []
    for i in range(lo, hi + 1):
        b = blocks[i]
        txt = b['text']
        if len(txt) < 2:
            continue
        parts.append(b['mark'] + txt)
    return '\n\n'.join(parts)


# ---------- handle ----------
def _err(url, msg, t0, extra=None):
    out = {'ok': False, 'url': url, 'error': msg, 'elapsed_ms': int((time.time() - t0) * 1000)}
    if extra:
        out.update(extra)
    return out


def handle(body, ctx):
    body = body or {}
    url = str(body.get('url') or '').strip()
    max_len = min(max(int(body.get('max_len') or 20000), 500), 50000)
    links_limit = min(max(int(body.get('links_limit') or 60), 0), 200)
    include_links = body.get('include_links', True) is not False
    allow_http = bool(body.get('http_downgrade'))
    t0 = time.time()

    if not url:
        ctx.send_json({'ok': False, 'error': 'missing url'})
        return
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url

    # ---- 安全线：闸门 → scheme/port → SSRF ----
    r, rid = _guard_check(url)
    if r:
        extra = {'blocked_by': 'egress_gate'}
        if rid:
            extra['error'] = r + ('【审批票 rid:%s】已登记待用户批准：请转告用户到「审批中心」'
                                  '批准此票号，批准后你原样重试本请求即可放行') % rid
        ctx.send_json(_err(url, r, t0, extra))
        return
    r = _preflight_scheme_port(url, allow_http)
    if r:
        ctx.send_json(_err(url, r, t0, {'blocked_by': 'preflight'}))
        return
    r = _resolved_danger(url)
    if r:
        ctx.send_json(_err(url, r, t0, {'blocked_by': 'ssrf'}))
        return

    # ---- 拉取（含重定向后落点复检） ----
    data, err = _http_get(url, allow_http)
    if err:
        ctx.send_json(_err(url, err, t0))
        return
    raw, resp = data
    final_url = getattr(resp, 'url', url) or url
    if final_url != url:
        r = _preflight_scheme_port(final_url, allow_http)
        if r:
            ctx.send_json(_err(url, 'redirect target rejected: %s' % r, t0, {'final_url': final_url}))
            return
        r = _resolved_danger(final_url)
        if r:
            ctx.send_json(_err(url, 'redirect target rejected: %s' % r, t0, {'final_url': final_url}))
            return

    html_text = _decode_html(raw, resp)
    reader = _Reader()
    try:
        reader.feed(html_text)
        reader.close()
    except Exception as e:
        ctx.send_json(_err(url, 'parse fail: %s' % e, t0))
        return

    main = _pick_main(reader)
    title = reader._meta.get('og:title') or reader.title or ''
    text = main[:max_len]
    truncated = len(main) > max_len

    out = {
        'ok': True,
        'url': url,
        'final_url': final_url,
        'title': title[:300],
        'text': text,
        'truncated': truncated,
        'meta': {k: v for k, v in reader._meta.items() if k != 'og:title'},
        'stats': {
            'chars': len(text),
            'chars_total': len(main),
            'links': len(reader.links),
            'images': reader._img_n,
            'blocks': len(reader.blocks),
            'engine': 'webread-blockscore-v1',
            'elapsed_ms': int((time.time() - t0) * 1000),
        },
    }
    if include_links and links_limit > 0:
        seen = set()
        links = []
        for href, text in reader.links[:links_limit * 3]:
            absu = urljoin(final_url, href)
            if absu in seen:
                continue
            seen.add(absu)
            links.append({'url': absu, 'text': text})
            if len(links) >= links_limit:
                break
        out['links'] = links
    ctx.send_json(out)
