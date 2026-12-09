#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""sensitive_file_probe - 自有站点敏感文件/目录暴露自检（探测常见泄漏路径是否可公开访问）"""

import urllib.request
import urllib.error


TOOL_META = {
    'capability': ['network'],
    'risk': 'medium',
    'rw': 'x',
    'idempotent': True,
    'scope': 'sensitive_file_probe handler',
}


def _egress_gated_urlopen(req, timeout):
    """【fix3#P0-11-06 2026-12-04 bravo】出域闸：kill_switch/策略/敏感扫描，命中抛 URLError。
    闸 import 失败降级放行；闸 check 异常 fail-closed（与 server 侧闸①~⑤同策略）。"""
    import urllib.request as _uq
    import urllib.error as _ue
    try:
        from egress_gate import check as _egc
    except Exception:
        return _uq.urlopen(req, timeout=timeout)
    try:
        _eg = _egc('tool', 'outbound', getattr(req, 'full_url', ''), actor='sensitive_file_probe')
        if _eg.get('decision') == 'block':
            raise _ue.URLError('egress blocked: kill_switch on / policy deny / sensitive scan')
    except _ue.URLError:
        raise
    except Exception:
        raise _ue.URLError('egress blocked: gate check failed (fail-closed)')
    return _uq.urlopen(req, timeout=timeout)

TOOL_NAME = 'sensitive_file_probe'

# 常见敏感路径（只做存在性检查，不做内容利用）
_COMMON_PATHS = [
    'robots.txt', 'sitemap.xml', '.env', '.git/config', '.git/HEAD',
    '.DS_Store', 'backup.zip', 'backup.sql', 'db.sql', 'dump.sql',
    'config.php.bak', 'wp-config.php.bak', '.htaccess', 'web.config',
    'admin/', 'phpinfo.php', 'test.php', 'debug/', 'actuator/health',
]

_UA = {'User-Agent': 'sensitive_file_probe/1.0'}


def _check(base, path):
    url = base.rstrip('/') + '/' + path
    try:
        req = urllib.request.Request(url, method='HEAD', headers=_UA)
        with _egress_gated_urlopen(req, timeout=8) as resp:
            return url, resp.status, int(resp.headers.get('Content-Length') or 0)
    except urllib.error.HTTPError as e:
        # 有些站点禁 HEAD，退回 GET
        if e.code in (405, 501):
            try:
                req = urllib.request.Request(url, headers=_UA)
                with _egress_gated_urlopen(req, timeout=8) as resp:
                    return url, resp.status, int(resp.headers.get('Content-Length') or 0)
            except Exception:
                return url, None, 0
        return url, None, 0
    except Exception:
        return url, None, 0


def handle(body, ctx):
    url = (body.get('url') or '').strip()
    if not url:
        ctx.send_json({'ok': False, 'error': 'url required'})
        return
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    # 【fix2#116 2026-12-04 delta车道】出域闸门接线（#116a-d 同范式：fail-open 留痕；
    # foxtrot 车道已接 http_probe/http_headers/dns_query/ip_geo 四件，本件补最后一件）
    try:
        from tools.coding.backend import _egress as _eg
        if _eg is not None and hasattr(_eg, 'check'):
            _dec, _reason = _eg.check('net', url, text=url, actor='sensitive_file_probe')
            if _dec == 'block':
                ctx.send_json({'ok': False, 'url': url,
                               'error': '[出域闸门] 敏感文件探测被拦截: %s' % _reason})
                return
    except Exception as _ee:
        import sys as _sys
        print('[sensitive_file_probe] 出域闸门异常(放行): %r' % (_ee,), file=_sys.stderr)
    paths = body.get('paths') or _COMMON_PATHS
    if not isinstance(paths, list) or not paths:
        paths = _COMMON_PATHS
    paths = paths[:30]
    found = []
    for p in paths:
        u, status, size = _check(url, p)
        if status and 200 <= status < 300:
            found.append({'path': u, 'status': status, 'size': size})
    ctx.send_json({'ok': True, 'base_url': url, 'checked': len(paths),
                   'exposed': found,
                   'exposed_count': len(found),
                   'advice': 'exposed 中出现 .env/.git/backup 等即为高危泄漏，应立即从 Web 目录移除并在服务器配置中屏蔽。仅用于自有/授权站点自检。'})
