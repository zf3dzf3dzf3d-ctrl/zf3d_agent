#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ip_geo - IP 归属地查询（公网 IP 地理/ISP 信息，ip-api 免费接口）"""

import json
import urllib.request


TOOL_META = {
    'capability': ['network'],
    'risk': 'medium',
    'rw': 'x',
    'idempotent': True,
    'scope': 'ip_geo handler',
}

TOOL_NAME = 'ip_geo'


def handle(body, ctx):
    ip = (body.get('ip') or '').strip()
    # 【修复 2026-12-04·foxtrot车道 #116b】参数校验：ip 仅允许 IPv4/IPv6 字面量字符，
    # 防拼接进 url 的路径注入（如 "x/../../admin"）
    import re as _re
    if ip and not _re.match(r'^[0-9a-fA-F.:]+$', ip):
        ctx.send_json({'ok': False, 'ip': ip, 'error': 'ip 格式非法'})
        return
    url = 'http://ip-api.com/json/' + (ip or '') + '?lang=zh-CN'
    # 【修复 #116b 续】出域闸门接线（同范式：fail-open 留痕）
    try:
        from tools.coding.backend import _egress as _eg
        if _eg is not None and hasattr(_eg, 'check'):
            _dec, _reason = _eg.check('net', url, text=url, actor='ip_geo')
            if _dec == 'block':
                ctx.send_json({'ok': False, 'ip': ip,
                               'error': '[出域闸门] 归属地查询被拦截: %s' % _reason})
                return
    except Exception:
        pass
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'ip_geo/1.0'}), timeout=10) as resp:
            data = json.loads(resp.read(4096).decode('utf-8', 'replace'))
        if data.get('status') != 'success':
            ctx.send_json({'ok': False, 'error': data.get('message', '查询失败'), 'ip': ip})
            return
        ctx.send_json({'ok': True, 'query_ip': data.get('query'),
                       'country': data.get('country'), 'region': data.get('regionName'),
                       'city': data.get('city'), 'isp': data.get('isp'),
                       'org': data.get('org'), 'as': data.get('as'),
                       'lat': data.get('lat'), 'lon': data.get('lon'),
                       'timezone': data.get('timezone')})
    except Exception as e:
        ctx.send_json({'ok': False, 'ip': ip, 'error': str(e)})
