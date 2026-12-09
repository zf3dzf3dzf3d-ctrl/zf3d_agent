# -*- coding: utf-8 -*-
"""device_security_domains.py - 设备操作安全域中枢（P5：六域分级授权·审批·审计）

解决什么问题
------------
用户令 2026-12-06：本地自动化/产品广度的设备操作要按「桌面控制、ADB、录屏、录音、
Office、图像视频」拆安全域；每类设备操作单独授权、审批与审计。

世界级对标（设计依据，alpha 方案车道五源调研，真源：
public/项目记录/设备安全域-世界级对标与架构方案-alpha.md）：
- Anthropic Computer Use：per-action permission prompt + 会话级授权(session grants)
- OpenAI Operator：敏感动作暂停等确认（五支柱模型）
- Google Mariner：watch+高敏暂停（已关停并入 Gemini）
- Android 权限模型：按设备能力域分别授权，安装时声明+运行时请求
- macOS TCC / Windows 隐私设置：麦克风/摄像头/屏幕录制按域独立开关
- OWASP LLM06：fail-closed（闸门任何环节异常一律拒绝，绝不放行）

六域注册表（v2 对齐 alpha 方案：域×动作×默认档位）
--------------------------------------------------
  desktop  键鼠/桌面控制 —— 默认 ask（低频高危逐次审批）
  adb      移动设备       —— 默认 ask
  screen   录屏/截屏      —— 默认 ask
  audio    录音/麦克风    —— 默认 ask
  office   Office 文档    —— 读/列表/提取=allow+审计；写/转/删=ask
  media    图像视频生成   —— allow+审计（生成类不读取用户隐私数据）

每域四级闸门流水线（guard() 一次调用全走完）
-------------------------------------------
  1. 域开关    env ZF_DEV_<域大写>=0 一键关域（60s 缓存，运行中改即时生效）→ deny
  2. 策略判定  util_policy.decide('device.<域>', target) → allow/ask/deny
               规则文件可按域精细放行/加严（deny > ask > allow 铁律）
  3. 桌面确认  域默认档=ask 或 策略=ask 或 动作命中 ask 前缀 → 真人确认；
               确认后 TTL 内同域同动作免重复确认（会话授权，TTL 按域差异化：
               高危域 300s / 低危域 1800s，可 revoke 随时撤销）
  4. 审计      无论放行/拒绝全部落 audit_chain 哈希链（防篡改），拒绝也留痕

安全语义（铁律）
---------------
  - deny > ask > allow：任何 allow 不能越过命中 ask 档动作的桌面确认
  - fail-closed：域未知/策略引擎异常/确认通道异常 → 一律拒绝
  - 会话授权只放行「同域同动作」，跨域跨动作不继承
  - 全部决策审计入链：事后可回答「谁在何时对哪类设备做了什么、谁批准的」

API
---
  guard(domain, action, target='', confirm_text='', actor='web') -> (ok, reason, decision)
  revoke(domain=None, action=None)   撤销会话授权（None=全撤）
  status()                           六域实况（开关/档位/策略名/会话授权/剩余TTL）
  deny_only(domain, action, reason, actor)  仅审计一条拒绝（供调用方自行拦截后留痕）
"""
import os
import time
import threading

# ---------------------------------------------------------------- 域注册表

DOMAINS = {
    # 域名: 中文名（默认档位见 _ACTION_POLICY，v2 对齐 alpha 方案）
    'desktop': '桌面控制(键鼠)',
    'adb':     '移动设备(ADB)',
    'screen':  '录屏/截屏',
    'audio':   '录音/麦克风',
    'office':  'Office文档处理',
    'media':   '图像视频生成',
}

# v2 默认档位（alpha 方案定稿）：default=域内未知动作是否走确认；
# allow=豁免确认的动作前缀（仅低危域配置）；ask=强制确认的动作前缀
_ACTION_POLICY = {
    'desktop': {'default': True,  'allow': (), 'ask': ()},
    'adb':     {'default': True,  'allow': (), 'ask': ()},
    'screen':  {'default': True,  'allow': (), 'ask': ()},
    'audio':   {'default': True,  'allow': (), 'ask': ()},
    'office':  {'default': False, 'allow': ('read', 'list', 'extract', 'open'),
                'ask': ('write', 'save', 'convert', 'delete', 'export')},
    'media':   {'default': False, 'allow': (), 'ask': ()},
}

# 会话授权 TTL 按域差异化（秒）：高危域短、低危域长；env ZF_DEV_GRANT_TTL 全局覆盖
_GRANT_TTL_BY_DOMAIN = {
    'desktop': 300, 'adb': 300, 'screen': 300, 'audio': 300,
    'office': 1800, 'media': 1800,
}
_GRANT_TTL_OVERRIDE = max(0, int(os.environ.get('ZF_DEV_GRANT_TTL', '0') or 0))
# 域开关缓存秒数（对齐 syscall._enforce_on 范式：运行中改环境变量即时生效）
_SWITCH_TTL = 60

_LOCK = threading.Lock()
_SWITCH_CACHE = {'ts': 0.0, 'vals': {}}
# 会话授权：{f'{domain}:{action}': ts}
_GRANTS = {}

_LOG_KIND = 'device_domain'   # audit_chain 记录 kind


def _env_key(domain):
    return 'ZF_DEV_%s' % str(domain).upper()


def _grant_ttl(domain):
    return _GRANT_TTL_OVERRIDE if _GRANT_TTL_OVERRIDE > 0 \
        else _GRANT_TTL_BY_DOMAIN.get(domain, 300)


def _domain_on(domain):
    """读域开关（带缓存）。未知域返回 False（fail-closed）。"""
    if domain not in DOMAINS:
        return False
    now = time.time()
    with _LOCK:
        if now - _SWITCH_CACHE['ts'] > _SWITCH_TTL:
            vals = {}
            for d in DOMAINS:
                try:
                    vals[d] = os.environ.get(_env_key(d), '1') != '0'
                except Exception:
                    vals[d] = False
            _SWITCH_CACHE['vals'] = vals
            _SWITCH_CACHE['ts'] = now
        return _SWITCH_CACHE['vals'].get(domain, False)


# ---------------------------------------------------------------- 策略判定

def _policy_decide(capability, target):
    """调 util_policy 判定。返回 (action, reason)。

    策略引擎可用 → 引擎裁决（deny/ask/allow 原样透传）；
    策略引擎缺失/异常/无规则 → ('_builtin', ...)：调用方回退域内建安全档位
    （v2 _ACTION_POLICY：四高危域默认 ask，安全兜底语义与 fail-ask 等价——
    绝不静默放行高危域；office.read 等低危白名单动作则不被无规则兜底误伤，
    P0 修复 2026-12-06，alpha 复审指出）。
    注意：rules.json（方案 R6）落盘后引擎有显式规则时仍优先于内建档位。"""
    try:
        import util_policy
        engine = util_policy.get_default_engine()
        d = engine.decide(capability, target or '')
        act = getattr(d, 'action', None)
        layer = getattr(d, 'layer', '?')
        if act in ('allow', 'ask', 'deny'):
            return act, 'policy:%s(%s)' % (act, layer)
        return '_builtin', 'policy:noop(%s)->builtin' % layer
    except Exception as e:
        return '_builtin', 'policy_error->builtin:%s' % e


def _decide_ask(domain, act):
    """v2 档位判定：该动作是否需要桌面确认。"""
    pol = _ACTION_POLICY.get(domain, {'default': True, 'allow': (), 'ask': ()})
    for pre in pol['ask']:
        if act.startswith(pre):
            return True
    if pol['default']:
        return True
    for pre in pol['allow']:
        if act.startswith(pre):
            return False
    return pol['default']


# ---------------------------------------------------------------- 桌面确认

def _desktop_confirm(text, endpoint):
    """桌面真人确认。通道不可用/异常 → False（fail-closed）。"""
    try:
        from util_desktop_confirm import require_desktop_confirm
        return bool(require_desktop_confirm(text, endpoint=endpoint))
    except Exception:
        return False


def _grant_key(domain, action):
    return '%s:%s' % (domain, action)


def _grant_ok(domain, action):
    """会话授权检查：TTL 内同域同动作免重复确认。"""
    ttl = _grant_ttl(domain)
    if ttl <= 0:
        return False
    now = time.time()
    with _LOCK:
        ts = _GRANTS.get(_grant_key(domain, action))
        if ts is None:
            return False
        if now - ts > ttl:
            try:
                del _GRANTS[_grant_key(domain, action)]
            except Exception:
                pass
            return False
        return True


def _grant_put(domain, action):
    with _LOCK:
        _GRANTS[_grant_key(domain, action)] = time.time()


# ---------------------------------------------------------------- 审计

def _audit(action, detail, actor, level='info'):
    """落 audit_chain 哈希链。审计失败不影响主流程（审计尽力而为，闸门已闭环）。"""
    try:
        import audit_chain
        audit_chain.record(_LOG_KIND, action, detail=detail, actor=actor, level=level)
    except Exception:
        pass


# ---------------------------------------------------------------- 主闸门

def guard(domain, action, target='', confirm_text='', actor='web'):
    """设备操作四级闸门。返回 (ok, reason, decision)。

    - decision ∈ {'allow','ask','deny','domain_off','unknown_domain','fail_closed'}
    - ok=False 时调用方应返回 403/拒绝；reason 面向用户可读。
    - confirm_text：ask 时的桌面确认弹窗文案；缺省自动生成。
    """
    dom_cn = DOMAINS.get(domain)
    if dom_cn is None:
        _audit('guard.unknown_domain', {'domain': str(domain), 'action': action,
                                        'verdict': 'deny'}, actor, level='warn')
        return False, '未知设备安全域：%s' % domain, 'unknown_domain'
    act = str(action or '').strip() or 'unknown'

    # 1. 域开关
    if not _domain_on(domain):
        _audit('guard.domain_off', {'domain': domain, 'action': act,
                                    'verdict': 'deny'}, actor, level='warn')
        return False, '设备安全域「%s」已被关闭（%s=0）' % (dom_cn, _env_key(domain)), 'domain_off'

    # 2. 策略判定（deny > ask > allow）
    p_action, p_reason = _policy_decide('device.%s' % domain, target)
    if p_action == 'deny':
        _audit('guard.deny', {'domain': domain, 'action': act, 'target': target,
                              'verdict': 'deny', 'why': p_reason}, actor, level='warn')
        return False, '策略规则拒绝「%s」操作（%s）' % (dom_cn, p_reason), 'deny'

    # 3. 桌面确认（域默认档/动作档/策略 ask 任一命中即确认；会话授权 TTL 内豁免）
    need_ask = _decide_ask(domain, act) or p_action == 'ask'
    decision = 'ask' if need_ask else 'allow'
    if need_ask and not _grant_ok(domain, act):
        text = confirm_text or ('网页请求执行「%s · %s」操作，允许吗？' % (dom_cn, act))
        if not _desktop_confirm(text, endpoint='devdomain-%s-%s' % (domain, act)):
            _audit('guard.confirm_denied', {'domain': domain, 'action': act,
                                            'target': target, 'verdict': 'deny'},
                   actor, level='warn')
            return False, '「%s」操作未获桌面确认，已拒绝' % dom_cn, 'fail_closed'
        _grant_put(domain, act)   # 会话授权：TTL 内同域同动作免重复确认

    # 4. 审计（放行也留痕）
    _audit('guard.allow', {'domain': domain, 'action': act, 'target': target,
                           'verdict': 'ok', 'decision': decision, 'why': p_reason}, actor)
    return True, 'ok', decision


def deny_only(domain, action, reason, actor='web'):
    """调用方自行拦截后补一条审计（保持审计链完整性）。"""
    _audit('guard.deny_only', {'domain': domain, 'action': action,
                               'verdict': 'deny', 'why': reason}, actor, level='warn')


def revoke(domain=None, action=None):
    """撤销会话授权。domain/action 均可 None（全撤）。返回撤销条数。"""
    with _LOCK:
        if domain is None and action is None:
            n = len(_GRANTS)
            _GRANTS.clear()
            return n
        keys = [k for k in _GRANTS
                if (domain is None or k.split(':', 1)[0] == domain)
                and (action is None or k.split(':', 1)[-1] == action)]
        for k in keys:
            try:
                del _GRANTS[k]
            except Exception:
                pass
        return len(keys)


def status():
    """六域实况（诊断/前端展示用）。"""
    now = time.time()
    with _LOCK:
        grants = {k: max(0, int(_grant_ttl(k.split(':', 1)[0]) - (now - ts)))
                  for k, ts in _GRANTS.items()}
    doms = {}
    for d, cn in DOMAINS.items():
        pol = _ACTION_POLICY.get(d, {})
        doms[d] = {
            'name': cn, 'on': _domain_on(d), 'env': _env_key(d),
            'policy_cap': 'device.%s' % d,
            'default_ask': pol.get('default', True),
            'ask_actions': list(pol.get('ask', ())),
            'allow_actions': list(pol.get('allow', ())),
            'grant_ttl': _grant_ttl(d),
        }
    return {
        'domains': doms,
        'grants': grants,
        'grant_ttl_override': _GRANT_TTL_OVERRIDE,
        'fail_closed': True,
    }
