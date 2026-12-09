# -*- coding: utf-8 -*-
"""路由模块共享依赖：常量、锁、缓存、通用 import。
所有 routes/mixin_*.py 通过 `from routes._shared import *` 取得所需名称。"""

def _dbg(where, e):
    """受控调试钩子【吞异常治理 2026-12-02 bravo】：默认 no-op（行为等价 pass）；
    设 ZF_DEBUG=1 时打印被吞掉的异常，供排查。不引入日志洪水。
    【吞异常治理 2026-12-06 charlie】logging 自带 handler 异常隔离（不向调用方抛），
    去 try 直调。【拷贝同步 2026-12-07 delta】charlie 演进原先只落在 api_dispatch_post.py
    一份副本（72 份拷贝漂移 71 份），本次把演进同步回唯一真源 _shared.py，全路由对齐。"""
    import os
    if os.environ.get("ZF_DEBUG"):
        log.info(f"[zf-dbg] {where}: {type(e).__name__}: {e}")

import os
import sys
import json
import ssl
import socket
import time
import shutil
import subprocess
import threading
import traceback
import urllib.request
import urllib.error
from urllib.parse import urlparse, parse_qs

from config import BASE_DIR, DB_PATH, CONFIG_PATH, PUBLIC_DIR, MIME_TYPES, HOST, PORT, _db_lock, VERSION
from db import get_db, init_db, db_read
from util_log import get_logger

log = get_logger('_shared')

# 循环模式配置 json 路径（前端可读可写）
_LOOP_MODE_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', 'chat_loop_mode.json'
)
_LOOP_MODE_CONFIG_LOCK = threading.Lock()

# 健康守护配置 json 路径
_HEALTH_CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', 'health_guard.json'
)
_HEALTH_CONFIG_LOCK = threading.Lock()

# 工具结果出口限额配置 json 路径
_TOOL_RESULT_LIMITS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', 'tool_result_limits.json'
)
_TOOL_RESULT_LIMITS_LOCK = threading.Lock()

# ===== 用户设置 =====
_USER_SETTINGS_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', '用户设置', 'user_settings.json'
)
_USER_SETTINGS_LOCK = threading.Lock()
_USER_SETTINGS_MAX_KEYS = 500

_USER_PREFERENCES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', '用户设置', 'user_preferences.json')
_USER_PREFERENCES_LOCK = threading.Lock()

# ===== 画布背景/特效配置（独立 JSON，避免混入主设置） =====
_BACKGROUND_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', '用户设置', 'background.json')
# 聊天附件暂存（待发图片/粘贴卡片，跨重启恢复）
_CHAT_ATTACHMENTS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', '用户设置', 'chat_attachments.json')
_CHAT_ATTACHMENTS_LOCK = threading.Lock()
_BACKGROUND_LOCK = threading.Lock()

# ===== 宏库（智能体 OS 指挥台：宏 JSON 步骤库，服务端落盘，跨设备/供服务端智能体读写） =====
_MACRO_LIB_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', '用户设置', 'macro_lib.json'
)
_MACRO_LIB_LOCK = threading.Lock()

# ===== 用户自定义工具库（三期自举：register_tool 受控造工具，审核通过才启用） =====
# data/user_tools/<name>.js 存代码，user_tools.json 存元数据（status: pending/enabled/disabled）
_USER_TOOLS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'data', 'user_tools')
_USER_TOOLS_META_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'data', 'user_tools', 'user_tools.json')
_USER_TOOLS_LOCK = threading.Lock()

# ===== 工作日志（AI 每完成一个任务自动记录，按日期归档，供对话时注入"今天做了什么"）=====
_WORKLOG_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', '用户设置', 'worklog.json'
)
_WORKLOG_LOCK = threading.Lock()
_WORKLOG_MAX_DAYS = 30
_WORKLOG_MAX_ENTRIES_PER_DAY = 200

# 提示词注入相关路径与缓存
_PUBLIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'public')
_PROMPTS_CACHE = {}  # {mode_id_str: (mtime, content)}
_PROMPTS_CACHE_LOCK = threading.Lock()
_LOOP_MODE_DIR = {
    '1': '模式1_直接聊天',
    '2': '模式2_工具循环',
}

# 全局复用 SSL 上下文：默认严格校验证书（防中间人窃取 API Key）。
# 如确有自签名证书需求，可在 private/port.json 加 "ssl_verify": false 关闭。
_SSL_CTX = ssl.create_default_context()
try:
    _verify_cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'private', 'port.json')
    _verify_cfg = json.load(open(_verify_cfg_path, 'r', encoding='utf-8-sig')) if os.path.exists(_verify_cfg_path) else {}
    if isinstance(_verify_cfg, dict) and _verify_cfg.get('ssl_verify') is False:
        _SSL_CTX.check_hostname = False
        _SSL_CTX.verify_mode = ssl.CERT_NONE
        log.warning('[Security] WARNING: SSL certificate verification is DISABLED (ssl_verify=false)')
except Exception as e:  # 吞异常治理 2026-12-02 bravo
    _dbg("server/routes/_shared.py:L96", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】

# ===== SSRF 防护：禁止代理请求打到内网/本机 =====
def _ssrf_check_url(url):
    """校验代理目标 URL，内网地址返回 False。本机自身端口放行（前端代理自身模型端点）。
    【P0-2 补强 2026-11-23】域名目标补 DNS 解析校验：解析出内网/保留/链路本地 IP 的
    域名一律拒绝（防 DNS 重绑定绕过，对齐 security.is_safe_public_url）；解析失败
    fail-closed（请求本就无法送达）。localhost/127.0.0.1/::1 的放行是本地模型
    （Ollama 等）的正常用途，维持不变；域名解析到回环视为同策略放行。"""
    try:
        p = urlparse(url)
        host = (p.hostname or '').lower()
        if not host:
            return False
        if p.scheme not in ('http', 'https'):
            return False
        if host in ('localhost',):
            return True  # 本机模型代理属正常用途
        if host == '127.0.0.1' or host == '::1':
            return True
        import ipaddress as _ip
        try:
            ip = _ip.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None:
            if ip.is_loopback:
                return True   # 允许 127.0.0.1 本机端口（本地模型如 Ollama）
            if (ip.is_private or ip.is_link_local or ip.is_reserved
                    or ip.is_multicast or ip.is_unspecified):
                return False
            return True
        # 防域名解析到内网的简单拦截：阻止明显的内网域名段
        if host.endswith(('.internal', '.local', '.lan', '.corp')):
            return False
        # 【P0-2 补强 2026-11-23】DNS 解析校验：任一解析 IP 落内网/保留段即拒绝
        import socket as _socket
        for info in _socket.getaddrinfo(host, None):
            rip = _ip.ip_address(info[4][0])
            if rip.is_loopback:
                return True   # 域名解析到本机：与字面 127.0.0.1 同策略放行
            if (rip.is_private or rip.is_link_local or rip.is_reserved
                    or rip.is_multicast or rip.is_unspecified):
                return False
        return True
    except Exception:
        return False


# ===== 官方中转线路凭据注入白名单（P0-2 修复 2026-11-23）=====
# 旧实现用子串 'zf_models_relay' in url 判定是否注入 X-ZF-Key/X-ZF-User（用户真实
# zf3d key+uid），攻击者构造 https://evil.com/?x=zf_models_relay 即可骗走凭据出域。
# 规范实现收敛到 security.is_zf_relay_url（engines/dual_protocol 与 engine.relay-auth
# 插件同源消费，防多处判定漂移），此处别名再导出，保持既有 star-import 契约不变。
from security import is_zf_relay_url as _is_zf_relay_url  # noqa: E402
from security import _ZF_RELAY_HOSTS  # noqa: E402,F401


# ===== 死代理探测：本机回环代理(如Clash)挂起时会导致所有上游请求卡死 =====
_proxy_dead_checked = False
_proxy_dead = False
def _loopback_proxy_dead():
    """快速探测系统代理是否为本机回环端口且已死（1.5s 连不上即判死，结果缓存）。"""
    global _proxy_dead_checked, _proxy_dead
    if _proxy_dead_checked:
        return _proxy_dead
    _proxy_dead_checked = True
    _proxy_dead = False
    try:
        px = urllib.request.getproxies()
        host = port = None
        for scheme in ('https', 'http'):
            u = px.get(scheme)
            if u:
                p = urlparse(u)
                h = p.hostname or ''
                if h in ('127.0.0.1', '::1', 'localhost'):
                    host, port = '127.0.0.1', p.port or (80 if scheme == 'http' else 443)
                    break
        if host:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(1.5)
            try:
                s.connect((host, port))
                connect_ok = True
            except Exception:
                connect_ok = False
                _proxy_dead = True
                log.info('[Proxy] 检测到本机回环代理 %s:%s 已失联，本次运行将绕过代理直连上游' % (host, port))
            finally:
                s.close()
            # 端口连得上 ≠ 代理可用：半死代理（端口监听但转发挂死）会让请求悬挂数分钟。
            # 再做一次真实 HTTP 验证（3s 超时），不通即判死，永久绕过。
            if connect_ok:
                try:
                    proxy_url = px.get('http') or px.get('https')
                    probe_opener = urllib.request.build_opener(urllib.request.ProxyHandler({
                        'http': proxy_url, 'https': proxy_url}))
                    probe_req = urllib.request.Request(
                        'http://www.msftconnecttest.com/connecttest.txt', method='HEAD')
                    probe_opener.open(probe_req, timeout=3)
                except Exception:
                    _proxy_dead = True
                    log.error('[Proxy] 本机回环代理 %s:%s 端口可连但转发验证失败(3s)，判定为半死代理，本次运行绕过直连上游' % (host, port))
    except Exception as e:  # 吞异常治理 2026-12-02 bravo
        _dbg("server/routes/_shared.py:L201", e)  # 受控钩子(ZF_DEBUG默认no-op) 【吞异常治理 2026-12-02 bravo】
    return _proxy_dead

def _direct_opener():
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=_SSL_CTX))

# ===== 上游请求重试：吸收网络抖动（SSL 中断/连接重置） =====
def _urlopen_retry(req, timeout, attempts=6, backoff=1.0, tag='Proxy'):
    """带重试的 urlopen。仅对"连接阶段"瞬时故障重试（此时请求未到达上游，重放安全）：
    - URLError(非 HTTPError)：TLS 握手被中断(UNEXPECTED_EOF)/连接被重置/DNS 抖动等
    - ConnectionError / ssl.SSLError：连接被对端断开
    - HTTP 502/503/504 Bad Gateway：网关瞬时故障，连接阶段即返回，重放安全
    超时不重试（重试会让等待时间翻倍）。重试全部失败后把最后一个异常抛给调用方。"""
    # 【fix3#P0-11-01 2026-12-04 bravo】出域闸：kill_switch+策略+敏感扫描。
    # 杠杆点：proxy/proxy_stream/zf3d×3/models3d/pool_worker/zf3d_login/novel 等全部
    # 上游请求经此函数出网，一处接闸全组收口（P0#11 闸①）。
    # 策略：闸 import 失败降级放行（防闸自损坏瘫痪全部上游调用）；
    # 闸 check 调用异常= fail-closed 保守拦截（闸本身出问题宁可断网）。
    try:
        from egress_gate import check as _eg_check
    except ImportError as _e:
        # 【v52 收敛 2026-12-04】import 失败降级放行 → fail-closed（红线2a）。
        # 原「防闸自损坏瘫痪上游」取舍与红线冲突且与 _egress.py/util_net_guard 口径相悖；
        # 闸损坏属执法只读件被破坏的极端态，宁可断网不可静默放行。
        raise urllib.error.URLError('[egress] 出域闸不可用，fail-closed 拒绝: %r' % (_e,))
    try:
        _eg = _eg_check('llm', 'upstream', getattr(req, 'full_url', ''), actor='routes._shared')
        _eg_blocked = (_eg.get('decision') == 'block')
    except (OSError, ValueError, TypeError) as _ge:
        _eg_blocked = True  # 闸自身异常：fail-closed（未覆盖异常直接上抛，同样拒绝）
        _eg = {'reason': '闸调用异常 fail-closed: %r' % (_ge,)}
    if _eg_blocked:
        # 【可观测性 2026-12-05】抛错带真实原因与目标：笼统话术让一次排障烧掉整晚
        # （闸明明返回了具体 reason，却只上抛三选一谜语）。规则不变化，仅增信息量。
        raise urllib.error.URLError('egress blocked: %s | target=%s' % (
            str((_eg or {}).get('reason') or 'unknown')[:160],
            str(getattr(req, 'full_url', ''))[:120]))
    last = None
    _skip_proxy = _loopback_proxy_dead()
    for i in range(max(1, attempts)):
        try:
            if _skip_proxy:
                return _direct_opener().open(req, timeout=timeout)
            return urllib.request.urlopen(req, timeout=timeout, context=_SSL_CTX)
        except urllib.error.HTTPError as e:
            if e.code in (502, 503, 504) and i < attempts - 1:
                last = e
                log.info('[%s] 上游网关 HTTP %d，%.1fs 后重试(%d/%d)' % (
                    tag, e.code, backoff, i + 1, attempts - 1))
                time.sleep(backoff)
                backoff *= 2
                continue
            raise
        except (urllib.error.URLError, ConnectionError, ssl.SSLError) as e:
            last = e
            reason = getattr(e, 'reason', e)
            if isinstance(reason, socket.timeout):
                # 超时多为本机代理(如Clash)出站挂死：立刻绕过代理直连兜底，
                # 不再空转重试（走死代理重试只会让等待时间翻倍）。
                break
            if i < attempts - 1:
                log.error('[%s] 上游连接失败，%.1fs 后重试(%d/%d): %s' % (
                    tag, backoff, i + 1, attempts - 1, str(reason)[:160]))
                time.sleep(backoff)
                backoff *= 2
    # 兜底：所有重试耗尽后，绕过系统/环境代理直连再试一次。
    # 根因场景：本机走 Clash 等本地代理（127.0.0.1:7897），代理切换节点/重启瞬间
    # 会出现 SSL EOF / 10054 / 10061 / getaddrinfo failed，表现为"对话断网"。
    # 代理挂掉但直连可用时，这一次兜底可以救回请求，根治断网。
    try:
        log.info('[%s] 重试耗尽，尝试绕过代理直连兜底...' % tag)
        return _direct_opener().open(req, timeout=timeout)
    except Exception as e2:
        log.error('[%s] 直连兜底也失败: %s' % (tag, str(e2)[:160]))
        raise last


# ===== 对话模式限制规则 =====
try:
    import chat_mode_rules
except Exception as _e:
    log.info('[ModeRules] import failed: %s' % _e)
    chat_mode_rules = None

__all__ = [
    'os', 'sys', 'json', 'ssl', 'socket', 'time', 'shutil', 'subprocess',
    'threading', 'traceback', 'urllib', 'urlparse', 'parse_qs',
    'BASE_DIR', 'DB_PATH', 'CONFIG_PATH', 'PUBLIC_DIR', 'MIME_TYPES', 'HOST', 'PORT',
    '_db_lock', 'VERSION', 'get_db', 'init_db', 'db_read',
    '_LOOP_MODE_CONFIG_PATH', '_LOOP_MODE_CONFIG_LOCK',
    '_HEALTH_CONFIG_PATH', '_HEALTH_CONFIG_LOCK',
    '_TOOL_RESULT_LIMITS_PATH', '_TOOL_RESULT_LIMITS_LOCK',
    '_USER_SETTINGS_PATH', '_USER_SETTINGS_LOCK', '_USER_SETTINGS_MAX_KEYS',
    '_USER_PREFERENCES_PATH', '_USER_PREFERENCES_LOCK',
    '_MACRO_LIB_PATH', '_MACRO_LIB_LOCK',
    '_USER_TOOLS_DIR', '_USER_TOOLS_META_PATH', '_USER_TOOLS_LOCK',
    '_BACKGROUND_PATH', '_BACKGROUND_LOCK',
    '_CHAT_ATTACHMENTS_PATH', '_CHAT_ATTACHMENTS_LOCK',
    '_WORKLOG_PATH', '_WORKLOG_LOCK', '_WORKLOG_MAX_DAYS', '_WORKLOG_MAX_ENTRIES_PER_DAY',
    '_PUBLIC_DIR', '_PROMPTS_CACHE', '_PROMPTS_CACHE_LOCK', '_LOOP_MODE_DIR',
    '_SSL_CTX', '_ssrf_check_url', '_is_zf_relay_url', '_ZF_RELAY_HOSTS',
    '_urlopen_retry', 'chat_mode_rules',
]
