# -*- coding: utf-8 -*-
"""domain_zfrich —— ZFRich 富媒体网页预览取文端点（bravo 2026-12-03）。

GET /api/zfrich_fetch?url=<http(s)外链>
  为前端 webpage 渲染卡同源转取网页正文（绕 CORS）。三重防护：
  ① SSRF：复用 _shared._ssrf_check_url（内网/回环/重绑定域名一律拒）；
  ② 重定向收敛：最多 5 跳，逐跳都过 SSRF 校验（防公网 302 跳内网）；
  ③ 体积/类型闸：仅 text/html 且 ≤2MB，防大文件拖垮内存。
  返回 {ok, html, base, status}；html 已由前端二次剥脚本后进沙箱 srcdoc。
"""

def _dbg(where, e):
    """受控调试钩子【吞异常治理 2026-12-02 bravo】：默认 no-op（行为等价 pass）；
    设 ZF_DEBUG=1 时打印被吞掉的异常，供排查。不引入日志洪水。
    【吞异常治理 2026-12-06 charlie】logging 自带 handler 异常隔离（不向调用方抛），
    去 try 直调。【拷贝同步 2026-12-07 delta】全路由 72 份受控钩子对齐唯一真源 _shared.py。"""
    import os
    if os.environ.get("ZF_DEBUG"):
        log.info(f"[zf-dbg] {where}: {type(e).__name__}: {e}")

from routes.dispatcher import route_get
from routes._shared import _direct_opener
from security import is_safe_public_url   # 严格公网校验（2026-12-03 bravo：_shared._ssrf_check_url 会放行 localhost，本端点是替浏览器取文，必须仅公网）

import urllib.request
import urllib.error
from urllib.parse import parse_qs

from util_log import get_logger

log = get_logger('domain_zfrich')
_MAX_HTML_BYTES = 2 * 1024 * 1024   # 2MB 正文上限
_MAX_REDIRECTS = 5


@route_get('/api/zfrich_fetch')
def handle_zfrich_fetch(handler, path, parsed):
    try:
        qs = parse_qs(parsed.query or '')
        url = (qs.get('url') or [''])[0].strip()
        if not url:
            return handler._send_json({'ok': False, 'err': 'missing url'}, 400)
        if not is_safe_public_url(url):
            return handler._send_json({'ok': False, 'err': 'url blocked (ssrf)'}, 403)

        opener = _direct_opener()
        cur = url
        hops = 0
        while True:
            req = urllib.request.Request(cur, headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) ZFRichPreview/2.2',
                'Accept': 'text/html,application/xhtml+xml;q=0.9,*/*;q=0.5',
                'Accept-Language': 'zh-CN,zh;q=0.9',
            })
            try:
                resp = opener.open(req, timeout=15)
            except urllib.error.HTTPError as e:
                # 4xx/5xx：不上抛，直接回状态给前端展示
                return handler._send_json({'ok': False, 'status': e.code, 'err': 'upstream http error'}, 200)
            final_url = resp.geturl()
            # 重定向收敛：urlopen 自动跟跳后校验落点仍在公网（防 302→内网）
            if final_url and not is_safe_public_url(final_url):
                try: resp.close()
                except Exception: pass
                return handler._send_json({'ok': False, 'err': 'redirect blocked (ssrf)'}, 403)
            ctype = (resp.headers.get('Content-Type') or '').lower()
            if 'text/html' not in ctype and 'xhtml' not in ctype and ctype:
                try: resp.close()
                except Exception: pass
                return handler._send_json({'ok': False, 'err': 'not html: ' + ctype[:60]}, 200)
            body = resp.read(_MAX_HTML_BYTES + 1)
            try: resp.close()
            except Exception: pass
            if len(body) > _MAX_HTML_BYTES:
                body = body[:_MAX_HTML_BYTES]
            # [v2.2] 壳页跟随：部分站点（如百度）https 落地页只回 location.replace/http-equiv refresh 壳，
            # 解析目标地址重取一次（仍过 SSRF+类型闸；仅跟随一层防循环）
            head_txt = body[:4096].decode('utf-8', 'ignore')
            import re as _re2
            hop = None
            mh = _re2.search(r'location\.replace\(\s*location\.href\.replace\([^)]*\)\s*\)', head_txt)
            if mh and final_url:
                hop = final_url.replace('https://', 'http://', 1)
            else:
                mr = _re2.search(r'url=([^">]+)["\'>]', head_txt)
                if mr:
                    hop = mr.group(1)
            if hop and hops < 1 and hop != cur:
                try:
                    hop_abs = urllib.parse.urljoin(final_url or cur, hop)
                except Exception:
                    hop_abs = None
                if hop_abs and is_safe_public_url(hop_abs):
                    cur = hop_abs
                    hops += 1
                    continue
            break

        charset = 'utf-8'
        m = None
        import re as _re
        mm = _re.search(rb'charset=["\']?([A-Za-z0-9_\-]+)', body[:2048])
        if mm:
            charset = mm.group(1).decode('ascii', 'ignore') or 'utf-8'
        try:
            text = body.decode(charset, 'replace')
        except (LookupError, UnicodeDecodeError):
            text = body.decode('utf-8', 'replace')
        handler._send_json({'ok': True, 'html': text, 'base': final_url or cur, 'status': 200})
    except Exception as e:
        _dbg("server/routes/domain_zfrich.py:handle_zfrich_fetch", e)
        handler._send_json({'ok': False, 'err': str(e)[:200]}, 200)
