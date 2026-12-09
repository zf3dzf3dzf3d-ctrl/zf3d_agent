# -*- coding: utf-8 -*-
"""net_guard — 出站抓取公共安全模块（i图片案新增收敛，2026-11-11 v1.1 裁决）

背景：全仓曾有 6 处分散 proxy/SSRF 实现（api_dispatch_get/post 各处各自复制
_iv_is_private_host）。本模块为「新增收敛、不动旧代码」的第一个公共实现：
- is_private_host：SSRF 拦截（内网/回环/链路本地/组播），IPv4 优先判定
  （规避 Python3.13 将 Teredo 2001::/23 误判 private 杀公网站点的坑，i视频案实测）
- guard_fetch：出站抓取统一入口，默认 verify=True（证书校验，禁止降级）
- 白名单模式：allow_domains 非空时仅放行名单内域名（i图片 proxy 用）
验收钩子（课题池 pending）：旧 6 处迁移以「全仓 grep 出站 requests/urlopen
调用点指向本模块的数量」为验收标准，非本文件存在本身。

【锁审计】无锁。_REGISTRY 兼容：本模块为纯函数集，无共享可变状态，无线程安全问题。
"""
import ipaddress
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.request

_UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126 Safari/537.36'
# i图片专用上下文：证书必须校验（v1.1 裁决硬规则，S6 门禁 grep verify=False 须 0 命中）
_CTX = ssl.create_default_context()

# [2026-11-30 性能] 代理探测结果缓存：TTL 30 秒。此前 guard_fetch 每次出站都调
# _get_proxy，无代理环境下每次都要真实探测 7897 端口一次（0.3s），串行请求线程
# （如 AI 逐张取图）每次出站平白多 ~0.3s。
_PROXY_CACHE = {'ts': 0.0, 'val': None}
_PROXY_TTL = 30.0
_PROXY_LOCK = threading.Lock()   # 仅护 _PROXY_CACHE 读写，不包网络探测（锁审计见 _get_proxy docstring）


def is_private_host(hostname):
    """拦截内网/回环/链路本地/组播地址，防 SSRF。解析失败一律拒绝。
    IPv4 优先判定：存在任一 IPv4 地址即以 IPv4 结论为准（忽略 IPv6 保留段误杀）。"""
    try:
        infos = socket.getaddrinfo(hostname, None)
    except Exception:
        return True
    has_v4 = False
    v4_bad = False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return True
        if ip.version == 4:
            has_v4 = True
            if (ip.is_private or ip.is_loopback or ip.is_link_local
                    or ip.is_multicast):
                v4_bad = True
    if has_v4:
        return v4_bad
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return True
        if (ip.is_private or ip.is_loopback or ip.is_link_local
                or ip.is_multicast):
            return True
    return False


def _get_proxy():
    """出站代理（2026-11-16 新增）：国内直连 wallhaven/yande.re/e621 等图源会被墙，
    走本机代理（如 Clash 7897）即可通。优先级：环境变量 ZF_HTTP_PROXY > private/net_proxy.json >
    默认探测本机 7897 端口（Clash 常用）。返回 None 表示直连。
    [2026-11-30 性能] 探测结果缓存 30 秒（_PROXY_CACHE）：无代理环境每次出站省 ~0.3s 探测连接。
    [锁审计 2026-11-30] _PROXY_LOCK 仅护缓存读写，探测在锁外执行；唯一调用点
    guard_fetch 调用时未持任何其他锁，无重入风险（check_no_exec 门禁不受影响）。"""
    now = time.time()
    with _PROXY_LOCK:
        if now - _PROXY_CACHE['ts'] < _PROXY_TTL:
            return _PROXY_CACHE['val']
    val = _get_proxy_probe()
    with _PROXY_LOCK:
        _PROXY_CACHE['ts'] = now
        _PROXY_CACHE['val'] = val
    return val


def _get_proxy_probe():
    """真实探测（缓存未命中才执行；逻辑与 2026-11-16 版一致，未改动行为）。"""
    import os, json as _json
    p = os.environ.get('ZF_HTTP_PROXY')
    if p:
        return p
    try:
        cfg = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '..', 'private', 'net_proxy.json')
        if os.path.exists(cfg):
            d = _json.load(open(cfg, encoding='utf-8'))
            if d.get('proxy'):
                return d['proxy']
    except Exception:
        pass
    # 默认探测 127.0.0.1:7897（Clash Verge 常用混合端口），探测超时 300ms，失败即直连
    try:
        import socket
        s = socket.create_connection(('127.0.0.1', 7897), timeout=0.3)
        s.close()
        return 'http://127.0.0.1:7897'
    except Exception:
        return None


def guard_fetch(url, timeout=12, max_bytes=16 * 1024 * 1024,
                allow_domains=None, require_https=True, referer=None):
    """安全出站抓取。返回 (data, content_type)。
    - SSRF：is_private_host 拦截
    - 白名单：allow_domains 非空时域名（含子域）必须在名单内
    - verify=True：默认 SSL 上下文，证书错误直接抛 SSLError（不许 verify=False 绕）
    - 大小上限：max_bytes（默认 16MB）
    - require_https=True 时仅放行 https（i图片图源全部 https）
    - 代理：URL 本身仍做 SSRF/白名单校验，代理只做出口转发（2026-11-16 新增）
    """
    sp = urllib.parse.urlsplit(url)
    if sp.scheme not in (('https', 'http') if not require_https else ('https',)):
        raise ValueError('scheme not allowed: %r' % sp.scheme)
    host = sp.hostname
    if not host or is_private_host(host):
        raise ValueError('blocked host')
    if allow_domains is not None:
        host_l = host.lower()
        if not any(host_l == d or host_l.endswith('.' + d) for d in allow_domains):
            raise ValueError('domain not in whitelist: %s' % host)
    # referer 可选：防盗链站需带源页 Referer 才放行（i采集案新增，默认 None 不带，行为不变）
    _hdrs = {'User-Agent': _UA}
    if referer:
        _hdrs['Referer'] = referer
    req = urllib.request.Request(url, headers=_hdrs)
    # [20261118 兼容性修复] 出网策略：先试探测到的代理，URLError 时自动降级直连
    # 兜底（直连用空 ProxyHandler 屏蔽环境变量代理，避免服务进程残留失效代理
    # 导致百度等国内站全部 fetch failed）。最后一层的异常带 reason 透出。
    proxy = _get_proxy()
    attempts = ([proxy] if proxy else []) + [None]
    last_err = None
    resp = None
    for p in attempts:
        try:
            handlers = [urllib.request.ProxyHandler({} if p is None else
                        {'http': p, 'https': p}),
                        urllib.request.HTTPSHandler(context=_CTX)]
            _opener = urllib.request.build_opener(*handlers)
            resp = _opener.open(req, timeout=timeout)
            break
        except Exception as e:
            last_err = e
            continue
    if resp is None:
        reason = getattr(last_err, 'reason', None) or last_err
        raise last_err if last_err is not None else IOError('fetch failed')
    ctype = (resp.headers.get('Content-Type') or '').split(';')[0].strip().lower()
    data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError('response too large')
    return data, ctype


def gated_urlopen(req, timeout=15, channel='net', text='', actor='util_net_guard'):
    """【v52 出域统一闸口·2026-12-04】全项目出网 urlopen 的唯一推荐入口（红线6收口）。

    检查序（全部 fail-closed，红线 2a：授权类检查不可用=不放行，绝不降级直连）：
      1. kill_switch 在位 → 拒绝（急停承诺：用户拉闸=禁止一切出网）
      2. egress_gate.check 决策非 allow → 拒绝
      3. 闸组件 import 失败 / check 抛异常 → 拒绝（fix3 复验定性：import 降级放行
         违反 2a，且项目已在 tools/coding/backend/_egress.py 桥把同款定性为漏洞）
    通过后原样 urllib.request.urlopen(req, timeout=timeout)（重定向由调用方按需复检——
    本函数不自动跟随重定向后的复检，变量 URL 场景请叠加 SSRF 校验，范本 mixin_download）。

    text：出域敏感扫描的内容体（POST body/prompt 等，只喂 URL 会漏请求体外泄）。
    """
    import urllib.error
    from kill_switch import is_on as _ks_on
    if _ks_on():
        raise urllib.error.URLError('[gated_urlopen] KILL_SWITCH 在位，出网已中止')
    url = getattr(req, 'full_url', None) or str(req)
    try:
        from egress_gate import check as _eg_check
    except Exception as exc:
        raise urllib.error.URLError('[gated_urlopen] 出域闸不可用，fail-closed 拒绝: %r' % (exc,))
    try:
        _dec = _eg_check(channel, url, text=text or '', actor=actor)
    except Exception as exc:
        raise urllib.error.URLError('[gated_urlopen] 出域闸检查异常，fail-closed 拒绝: %r' % (exc,))
    if not isinstance(_dec, dict) or _dec.get('decision') != 'allow':
        _why = _dec.get('reason') if isinstance(_dec, dict) else str(_dec)
        raise urllib.error.URLError('[gated_urlopen] egress blocked: %s' % _why)
    # 【出域代理 Phase 2.5 2026-12-05】传输切到唯一漏斗 util_http：ZF_EGRESS_BROKER 开启时
    # 真实出网在独立 broker 进程完成（本入口闸保留，漏斗闸与之同源，双闸幂等）；
    # 漏斗拦截语义是 ValueError，此处转回 URLError 契约。
    try:
        import util_http
        return util_http.gate_and_open(req, timeout=timeout, actor=actor, channel=channel)
    except ValueError as _blocked:
        raise urllib.error.URLError('[gated_urlopen] egress blocked: %s' % _blocked)
