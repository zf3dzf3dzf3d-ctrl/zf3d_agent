#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""net_allowlist - 出网域名档位闸（第3组 C6 增强项 · 2026-12-06 bravo）

背景：任务原文「增强：出网域名 default-deny + 用户 allowlist 档位」。
C6 主闸（alpha 的 security.is_safe_public_url）拦的是**危险目的地**（私网/元数据），
本模块是**策略档位**——用户可声明「智能体只允许访问这些域名」的正面清单，
两闸叠加 = 世界级出网纵深（deny by policy + deny by destination）。

档位（ZF_NET_MODE 环境变量 / private/沙箱配置.json {"net_mode": ...}）：
- off（默认）：不启用域控，零行为变更——现网一切照旧
- allowlist：default-deny，仅 ZF_NET_ALLOW（逗号分隔）命中的域名放行
  * 支持「后缀通配」：.example.com 命中 a.example.com 与 example.com 本身
  * 私网/元数据判定**不因 allowlist 放行而豁免**（C6 主闸仍先行拦截——
    allowlist 是必要条件不是充分条件）
- 本模块只做判定，不做网络 IO；调用方（browser api_call/net/goto 等）拿到
  deny 必须拒绝发起请求（fail-closed 于策略，fail-open 于故障：本模块抛异常
  时调用方按 off 处理并留痕，不能因档位模块故障瘫痪出网）

设计对标：Claude Code / enterprise proxy egress control 的 default-deny + allowlist
范式；判定纯 stdlib（urlparse），无三方依赖。
"""

import json
import os
from urllib.parse import urlparse

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
CFG_PATH = os.path.join(ROOT, 'private', '沙箱配置.json')


def _load_cfg():
    """读 private/沙箱配置.json 的 net_mode/net_allow（存在且合法才生效）。"""
    try:
        with open(CFG_PATH, encoding='utf-8') as f:
            c = json.load(f)
        return c.get('net_mode'), c.get('net_allow')
    except Exception:
        return None, None


def _parse_allow(raw):
    """allow 来源：环境变量 ZF_NET_ALLOW（优先）或配置 json net_allow（list 或逗号串）。"""
    env = os.environ.get('ZF_NET_ALLOW')
    if env is not None:
        return [x.strip().lower() for x in env.split(',') if x.strip()]
    if isinstance(raw, list):
        return [str(x).strip().lower() for x in raw if str(x).strip()]
    if isinstance(raw, str) and raw.strip():
        return [x.strip().lower() for x in raw.split(',') if x.strip()]
    return []


def net_mode():
    """当前档位：'off'（默认）| 'allowlist'。环境变量优先，配置 json 次之。"""
    v = (os.environ.get('ZF_NET_MODE') or '').strip().lower()
    if v in ('off', 'allowlist'):
        return v
    cfg_mode, _ = _load_cfg()
    if cfg_mode in ('off', 'allowlist'):
        return cfg_mode
    return 'off'


def _host_allowed(host, allow):
    """后缀通配判定：'.example.com' 命中子域与裸域；精确项全等命中。"""
    host = (host or '').lower().rstrip('.')
    for pat in allow:
        if pat.startswith('.'):
            if host.endswith(pat) or host == pat[1:]:
                return True
        elif host == pat:
            return True
    return False


def check_url(url):
    """出网前档位判定。返回 dict(allowed, mode, reason, host)。
    - mode=off → allowed=True（档位未启用，零行为变更）
    - mode=allowlist → host 命中 ZF_NET_ALLOW 才放行；未配置 allow 时**全拒**
      （default-deny 的严格语义：开了档却没配名单=不出网）
    非法 URL 视为不允许（解析不出 host 无法判定 → fail-closed 于策略）。"""
    try:
        mode = net_mode()
        if mode == 'off':
            return {'allowed': True, 'mode': mode, 'reason': '', 'host': ''}
        host = (urlparse(url if '://' in url else 'https://' + url).hostname or '').lower()
        if not host:
            return {'allowed': False, 'mode': mode, 'host': '',
                    'reason': '【出网域控·拒绝】无法解析目标主机名，allowlist 档下拒绝出网'}
        allow = _parse_allow(_load_cfg()[1])
        if _host_allowed(host, allow):
            return {'allowed': True, 'mode': mode, 'host': host, 'reason': ''}
        return {'allowed': False, 'mode': mode, 'host': host,
                'reason': ('【出网域控·拒绝】allowlist 档位已启用（ZF_NET_MODE=allowlist），'
                           '域名 %s 不在用户放行名单内（ZF_NET_ALLOW=%s 或 private/沙箱配置.json net_allow）。'
                           '如需访问请让用户把域名加入名单。' % (host, ','.join(allow) or '未配置=全部拒绝'))}
    except Exception as e:
        # 档位模块自身故障：按 off 放行（不瘫痪出网），reason 留痕语义
        return {'allowed': True, 'mode': 'off', 'host': '',
                'reason': 'net_allowlist 内部异常(%s)按off放行' % type(e).__name__}


def deny_reason(url):
    """便捷封装：命中拒绝时返回 reason 字符串，否则 ''（调用方一行接线用）。"""
    r = check_url(url)
    return '' if r['allowed'] else r['reason']
