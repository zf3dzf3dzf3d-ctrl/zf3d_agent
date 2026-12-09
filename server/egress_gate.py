#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
egress_gate.py - 四级隐私防护 P1-2：出域统一闸门（第1级 顶级门卫核心）

一切「数据离开本机」的动作（网络请求、邮件、发帖、上传）必须经此闸门：
1. kill_switch 检查：紧急停止开关打开时，一律拦截
2. 敏感信息扫描：token/密钥/密码/private/ 路径痕迹 → 拦截并打码建议
3. 审计留痕：放行/拦截都写入 audit_chain 哈希链

P1 策略：默认拦截「高敏感」、放行「低敏感」、可疑的放行但标 warn 留痕。
P4 再接入人工确认交互。

失败语义【fail-closed，2026-11-23 更正】：出域闸门是数据防泄漏的授权类检查——
扫描器自身异常时一律拒绝（原实现 except 后按"干净"放行，等于让扫描器出错即可绕过）。
闸门不可用的场景由 tools/coding/backend/_egress.py 同样 fail-closed。
审计留痕自身的失败不影响判定（audit_chain.record 内部已吞写盘异常）；
"绝不阻塞业务"的 fail-open 只保留给审计、统计、埋点这类非授权设施。

零第三方依赖，单文件自包含。

【批②v3 终审合稿 2026-12-05 alpha+bravo】M1.4 ask 票据化落地：
- meta._policy_ticket（人工批准后签发）在 check 入口一次性核销 → 放行留痕；
- ask 分支五级分流：票据 → degraded纯拒 → 逃生口 → 显式/工具面登记待批携 rid →
  零打扰面过渡放行（llm 模型链路永不打断，cb48 铁律）；
- _PRIVATE_FILE_REF 动态化：内置清单 ∪ private/ 实际条目（60s 缓存），批④C。
【备产说明】本文件为生产落盘备产版（生产路径被只读保护拦截时的即贴即用文本），
目标位置：server/egress_gate.py。与 tmp/alpha-gate/批②-v3-终审合稿-alpha.md 一致。
"""

import hashlib
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audit_chain

# ---- 紧急停止开关（P1-3 与本模块共用一个文件开关）----
_KILL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          'private', 'KILL_SWITCH')


def kill_switch_on():
    """紧急停止开关是否打开（文件存在=开）。绝不抛错。
    【2026-12-07 薄弱点#8尾 收口】查询异常按"开"处理（fail-safe，与 kill_switch.is_on
    同口径）：出域闸的急停检查属安全联锁，宁可误拦（用户删开关文件即恢复）不可漏拦。
    """
    try:
        return os.path.exists(_KILL_FILE)
    except OSError:
        return True
    except Exception:
        return True


# ---- 敏感信息模式（命中即拦截/标警）----
_SENSITIVE_PATTERNS = (
    # (名称, 正则, 级别 block/warn)
    ('api_key_bearer', re.compile(r'(sk-[A-Za-z0-9]{16,}|Bearer\s+[A-Za-z0-9\-_\.]{20,})'), 'block'),
    ('generic_key', re.compile(r'(?i)(api[_-]?key|secret|token|passwd?|password)["\']?\s*[:=]\s*["\']?[A-Za-z0-9\-_]{12,}'), 'block'),
    ('private_path', re.compile(r'(?i)(private[/\\](记忆|logs|keys|站点))'), 'block'),
    ('jwt', re.compile(r'eyJ[A-Za-z0-9\-_]{10,}\.eyJ[A-Za-z0-9\-_]{10,}\.[A-Za-z0-9\-_]{10,}'), 'block'),
    ('email_cred', re.compile(r'(?i)(smtp|imap)[^"]{0,30}(授权码|密码|password)'), 'block'),
    ('phone', re.compile(r'(?<!\d)1[3-9]\d{9}(?!\d)'), 'warn'),
    ('id_card', re.compile(r'(?<!\d)\d{17}[\dXx](?!\d)'), 'block'),
)

# ---- 私有凭据/隐私文件「按引用外传」（2026-11-23；批④C 动态化 2026-12-05）----
# 上面的模式只认"明文出现在文本里"。密钥库在盘上是 DPAPI 密文，明文从不进文本，
# 但 shell 可以按文件引用把整个文件发出去（curl -F f=@private/api_keys.json https://…）：
# 文本里只有路径、没有密钥 → 上面的模式全部漏过。
# 判定 = 同时命中【私有文件引用】与【外传特征】才拦截：
#   type / dir / 本地读取、以及只打本机回环地址的调用都不算外传，不受影响。
# 【批④C 动态化】内置清单 ∪ private/ 实际条目（60s 缓存）：用户在 private/ 新建
# 目录/文件（如 用户设置、idols）免改码即被拦截，不再打地鼠式改正则。
_PFR_STATIC_TAIL = r'internal_secret[.]txt|browser_profile|cookies[.]sqlite|login data'
_PFR_BUILTIN = 'api_keys|external_providers|port|remote_cmd|path_whitelist|file_protection|roles_db|db|日志|浏览器数据'
_PFR_CACHE = {'ts': 0.0, 'pat': None}


def _private_file_ref_re():
    import time as _time
    _now = _time.time()
    if _PFR_CACHE['pat'] is not None and _now - _PFR_CACHE['ts'] < 60.0:
        return _PFR_CACHE['pat']
    _names = set(_PFR_BUILTIN.split('|'))
    try:
        _priv = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'private')
        for _n in os.listdir(_priv):
            if _n and _n not in ('.', '..'):
                _names.add(_n)
    except OSError:
        pass  # private/ 不可列时退化为内置清单（仍含全部历史保护项）
    _alt = '|'.join(re.escape(_n) for _n in sorted(_names))
    _pat = re.compile(r'(?i)private[/\\]+(?:' + _alt + r')(?:[/\\]|[.]|$)|' + _PFR_STATIC_TAIL)
    _PFR_CACHE['ts'] = _now
    _PFR_CACHE['pat'] = _pat
    return _pat

_TRANSFER_TOOL_RE = re.compile(
    r'(?i)\b(?:curl|wget|invoke-webrequest|invoke-restmethod|iwr|irm|scp|sftp|pscp|ftp|tftp|'
    r'nc|ncat|netcat|socat|rsync|bitsadmin|ssh)\b|certutil\s+(?:-urlcache|-spliturlcache)')
_URL_RE = re.compile(r'(?i)\bhttps?://[^\s"\'<>]+')
# 回环目标（本机服务）不构成"数据离开本机"
_LOOPBACK_URL_RE = re.compile(
    r'(?i)^https?://(?:127\.\d{1,3}\.\d{1,3}\.\d{1,3}|localhost|\[::1\]|0\.0\.0\.0)(?::\d+)?(?:[/?#]|$)')
_BLOCK_HINTS = {
    'private_file_egress': '（命令同时引用了私有凭据/隐私文件与外传目标；私有文件不得按引用外传，'
                           '如确需导出请用户手动操作）',
}

# ---- M1.4 ask 票据化：通道/actor 分流（批②v3 终审合稿 2026-12-05）----
# 【F1 通道白名单·全仓 30 调用点实测（alpha probe_channels2 + bravo grep 交叉）】
# AI 直控出域原语：default 层 ask 也收人审（批③ defaults.net=ask 的生效点）。
#   net=AI 网络工具两份镜像/webrecon；shell=swarm 机器闸；run_code=shell_exec 批①
#   出域分支；email=send_email 纯外传原语（alpha A1 修正补入）。
_ASK_FLOW_CHANNELS = {'net', 'shell', 'run_code', 'email'}
# net 通道内按 actor 豁免（alpha A2 修正）：用户主动触发的功能面/模型链路不打断。
#   webproxy/proxy/proxy_stream=用户浏览器预览与页面代理；mixin_novel.py=用户小说功能；
#   server_llm=服务端直调模型（另有 meta.kind=='server_direct_llm' 双保险）。
#   豁免外 net actor（'net'、'webrecon'、未知新 actor）一律收人审（fail-closed 方向）。
_NET_ZERO_ACTORS = {'webproxy', 'proxy', 'proxy_stream', 'mixin_novel.py', 'server_llm'}
# 【2026-12-07 薄弱点#2a 收口】未登记渠道反转：从"不在 _ASK_FLOW_CHANNELS 即放行+warn
# （fail-open 到旧行为）"改为"AI 直控工具面显式登记、未登记一律收人审（fail-closed）"。
# 白名单收口原则：llm（cb48 铁律模型链路永不打断）+ 用户主动触发的功能面渠道豁免；
# browser/download/image_gen/video_gen/model3d_gen/updater/tool 等未知/新渠道全部收人审
# （登记待批，带 request_id 走 /policy-approve.html，用户可批准）。新渠道上线=来此登记，
# 缺省安全而非缺省放行。豁免清单变更走审计与评审，不静默扩表。
_AI_ASK_CHANNELS = {'net', 'shell', 'run_code', 'email', 'browser', 'download',
                    'image_gen', 'video_gen', 'model3d_gen', 'updater', 'tool'}
_USER_CHANNELS = {'llm'}  # 模型链路零打扰（cb48 铁律）；egress 自检走 util_http(net)


def _text_sha(text):
    """F2：出域内容全文 sha256 指纹（同长异文防挪用，取代 v2 的 text_len）。"""
    return hashlib.sha256(str(text or '').encode('utf-8', 'replace')).hexdigest()[:16]


def _stable_call_id(channel, target, text):
    """确定性 call_id：同 (channel,target,内容指纹) 重试 → 同 id，票据才能对上。"""
    return 'eg-' + hashlib.sha256(('%s|%s|%s' % (
        channel, str(target or ''), _text_sha(text))).encode('utf-8')).hexdigest()[:20]


def _stable_session(meta, call_sig):
    """票据 session 兜底：优先调用方真实会话，否则 gate 确定性推导（issue 要求非空）。"""
    m = meta if isinstance(meta, dict) else {}
    return str(m.get('session') or m.get('call_id') or ('gate:' + call_sig))


def _is_ask_flow(channel, actor, meta):
    """default 层 ask 是否收人审：AI 直控出域工具面 True；用户面/模型链路 False。
    【2026-12-07 薄弱点#2a 收口】未登记渠道从 fail-open 放行改为 fail-closed 收人审：
    _AI_ASK_CHANNELS 显式登记 AI 直控工具面（含 browser/download/image_gen/video_gen/
    model3d_gen/updater/tool 等原"零打扰放行"面），未知/未来新渠道缺省安全——不在登记表
    也不属用户面（llm）的一律 True（收人审，走登记待批）。新渠道上线=来此登记。
    """
    if channel in _USER_CHANNELS:
        return False
    if channel not in _AI_ASK_CHANNELS:
        return True
    if channel == 'net':
        if str(actor or '') in _NET_ZERO_ACTORS:
            return False
        if isinstance(meta, dict) and str(meta.get('kind') or '') == 'server_direct_llm':
            return False
    return True


def _has_egress_signal(s):
    """文本是否带"数据离开本机"的特征。"""
    urls = _URL_RE.findall(s)
    if any(not _LOOPBACK_URL_RE.match(u) for u in urls):
        return True                       # 出现非回环 URL
    if urls:
        return False                      # 只有回环 URL：本机调用
    return bool(_TRANSFER_TOOL_RE.search(s))   # 无 URL：看是否出现传输类工具


def scan_sensitive(text):
    """
    扫描文本中的敏感信息。返回 (level, hits)
    level: 'clean' / 'warn' / 'block'
    hits: [(名称, 级别, 命中片段前40字符打码), ...]
    """
    hits = []
    level = 'clean'
    s = str(text or '')
    for name, pat, lv in _SENSITIVE_PATTERNS:
        m = pat.search(s)
        if m:
            frag = m.group(0)[:40]
            # 打码：保留头尾各2字符
            if len(frag) > 8:
                frag = frag[:2] + '****' + frag[-2:]
            hits.append((name, lv, frag))
            if lv == 'block':
                level = 'block'
            elif level != 'block':
                level = 'warn'
    if level != 'block':
        m = _private_file_ref_re().search(s)
        if m and _has_egress_signal(s):
            frag = m.group(0)[:40]
            hits.append(('private_file_egress', 'block', frag[:2] + '****' + frag[-2:]))
            level = 'block'
    return level, hits


def check(channel, target, text='', actor='system', meta=None):
    """
    出域检查主入口。返回 dict：
    {'decision': 'allow'|'block', 'level': ..., 'hits': [...],
     'reason': str, 'request_id'?: str(仅 ask 待批时), 'ask_available'?: bool}

    channel: 'net' / 'email' / 'post' / 'upload' / ...
    target:  目标标识（URL / 收件人 / 平台名）
    text:    出域内容主体
    actor:   触发引擎/模块
    meta:    附加信息 dict（含 _policy_ticket 时走票据核销通路）
    """
    reason = ''
    level = 'clean'
    hits = []

    # 1. 紧急停止开关
    if kill_switch_on():
        audit_chain.record('egress', channel + '_blocked',
                           {'target': str(target)[:100], 'reason': 'kill_switch'},
                           actor=actor, level='block')
        return {'decision': 'block', 'level': 'killswitch', 'hits': [],
                'reason': '紧急停止开关已打开，禁止一切出域操作'}

    # 1.2 【M1.4 票据核销（批②v3 改动点A）】人工批准的 _policy_ticket 在此一次性核销。
    # 位置在 kill_switch 之后（开关绝对优先：开着时票据也不放行）。
    # 核销成功只记 _ticket_ok 标志、不立即放行——内容泄漏仍由下方 scan_sensitive
    # 独立拦截（票据只解锁"目标合法性"，不解锁"内容泄漏"，R6 语义）。
    _ticket_ok = False
    _tk = ''
    if isinstance(meta, dict):
        _tk = str(meta.get('_policy_ticket') or '')
    if _tk:
        _call_sig0 = _stable_call_id(channel, target, text)
        _sess0 = _stable_session(meta, _call_sig0)
        try:
            import util_ticket as _ut
            _okc, _rsc = _ut.consume(
                _tk, 'net',
                {'channel': channel, 'text_sha': _text_sha(text)},  # 同步修改锚点(F3)：与下方 register_request 的 params 逐键一致
                _sess0, _call_sig0)
            _ticket_ok = bool(_okc)
            if not _ticket_ok:
                audit_chain.record('egress', channel + '_ticket_rejected',
                                   {'target': str(target)[:100], 'why': str(_rsc)[:60]},
                                   actor=actor, level='warn')
        except (OSError, ValueError, RuntimeError) as _ce:
            audit_chain.record('egress', channel + '_ticket_error',
                               {'target': str(target)[:100], 'why': repr(_ce)[:60]},
                               actor=actor, level='warn')

    # 1.5 【M1.3】能力策略 net：用户规则 deny 即拦。ask 处理见下方五级分流。
    try:
        from util_policy import get_default_engine
        _pt = str(target or '')
        # 域名规则按 host 匹配（fnmatch 非域名感知，见 M1.1 已知限制）：URL 先取 host，
        # 与原文目标各判一次取更严者——域名规则与非 URL 目标（收件人等）都能命中
        _ph = ''
        try:
            import urllib.parse as _up
            _ph = (_up.urlparse(_pt).hostname or '')
        except ValueError:
            _ph = ''
        _eng = get_default_engine()
        _sev = {'allow': 0, 'ask': 1, 'deny': 2}
        _pd = _eng.decide('net', _pt)
        if _ph and _ph != _pt:
            _pd2 = _eng.decide('net', _ph)
            if _sev.get(_pd2.action, 0) > _sev.get(_pd.action, 0):
                _pd = _pd2
        if _pd.action == 'deny':
            audit_chain.record('egress', channel + '_blocked',
                               {'target': str(target)[:100], 'reason': 'policy_deny'},
                               actor=actor, level='block')
            return {'decision': 'block', 'level': 'policy', 'hits': [],
                    'reason': '能力策略拒绝出域目标（用户规则）'}
        if _pd.action == 'ask':
            # 【M1.4 票据化 2026-12-05（批②v3 终审合稿，取代 2026-12-04 分级修正）】
            # 五级分流：
            # 0) 有效票据已核销（_ticket_ok）→ 放行留痕（一次性；内容仍受 2 敏感扫描约束）
            # 1) 降级 ask（规则文件损坏 fail-ask；授权类 fail-closed，红线2a）→ 纯拒绝，无批准通道
            # 2) 运维逃生口 ZF_EGRESS_ASK_ALLOW=1 → 临时放行留 warn（degraded 不放）
            #    【2026-12-07 薄弱点#2b 收口】hatch 从"整体放行全部 ask"收窄为
            #    "只放 AI 直控工具面（_AI_ASK_CHANNELS 内）的 default 层 ask"：
            #    用户显式写的 ask 规则（layer≠default）与 degraded 语义优先级不变
            #    （前者收审批通道、后者 fail-closed），env 不再是绕开审批台的总开关。
            #    审批权仍锚在用户（审批页），模型不可自我放行（薄弱点#5 同源原则）。
            # 3) 显式 ask（用户规则/工作区规则/严格模式/不可信升级，layer≠default）→
            #    登记待批 + 拒绝携 request_id（M1.4 审批通路兑现：/policy-approve.html
            #    批准后换票据重试）——任何 channel 一视同仁（用户写的规则就该能批）
            # 4) 默认 ask + AI 直控出域工具面（_is_ask_flow：_AI_ASK_CHANNELS 登记渠道，
            #    net 内按 actor 豁免用户面与模型直调）→ 同 3 登记+拒绝（批③生效点）
            # 5) 默认 ask + 其余（llm 模型链路/net 用户功能面豁免 actor）→
            #    过渡放行 + warn 留痕（cb48 铁律：模型链路永不打断）
            #    【2026-12-07 薄弱点#2a 收口】browser/未登记渠道已不再属本档（收人审）
            import os as _os
            _ask_layer = str(getattr(_pd, 'layer', '') or '')
            _hatch = str(_os.environ.get('ZF_EGRESS_ASK_ALLOW', '')).strip() in ('1', 'true', 'True')
            _deg = _ask_layer in ('degraded', 'disabled')
            if _ticket_ok:
                audit_chain.record('egress', channel + '_ticket_redeemed',
                                   {'target': str(target)[:100]},
                                   actor=actor, level='warn')
            elif _deg:
                audit_chain.record('egress', channel + '_blocked',
                                   {'target': str(target)[:100], 'reason': 'policy_degraded'},
                                   actor=actor, level='block')
                return {'decision': 'block', 'level': 'policy', 'hits': [],
                        'reason': '策略规则异常（degraded）：按 fail-closed 拒绝出域（修复 rules.json 后重试）'}
            elif _hatch and channel in _AI_ASK_CHANNELS and _ask_layer == 'default':
                audit_chain.record('egress', channel + '_policy_ask',
                                   {'target': str(target)[:100],
                                    'note': 'ZF_EGRESS_ASK_ALLOW 逃生口放行（收窄档：仅AI工具面default层ask）'},
                                   actor=actor, level='warn')
            else:
                _need_ask = (_ask_layer != 'default') or _is_ask_flow(channel, actor, meta)
                if _need_ask:
                    _rid = ''
                    _call_sig = _stable_call_id(channel, target, text)
                    _sess = _stable_session(meta, _call_sig)
                    try:
                        import util_ticket as _ut
                        _req = _ut.register_request(
                            'net', str(target or '')[:200],
                            {'channel': channel, 'text_sha': _text_sha(text)},  # 同步修改锚点(F3)：与上方 consume 的 params 逐键一致
                            _sess, _call_sig)
                        _rid = str(_req.get('request_id') or '')
                    except Exception:
                        _rid = ''
                    audit_chain.record('egress', channel + '_policy_ask_pending',
                                       {'target': str(target)[:100], 'request_id': _rid,
                                        'layer': _ask_layer},
                                       actor=actor, level='warn')
                    if _rid:
                        return {'decision': 'block', 'level': 'policy', 'hits': [],
                                'request_id': _rid, 'ask_available': True,
                                'reason': ('出域需人工批准（策略层 ask）：请求编号 %s，'
                                           '请在审批页 /policy-approve.html 批准后携 '
                                           '_policy_ticket 重试（票据一次性，10 分钟有效）' % _rid)}
                    return {'decision': 'block', 'level': 'policy', 'hits': [],
                            'reason': '出域需人工批准（策略层 ask）：待批登记失败，fail-closed 拒绝'}
                audit_chain.record('egress', channel + '_policy_ask',
                                   {'target': str(target)[:100],
                                    'note': '默认ask过渡放行（零打扰面收口后仅剩：llm/net用户功能面豁免actor）'},
                                   actor=actor, level='warn')
    except ImportError:
        # 策略模块缺失属于授权类检查失效：fail-closed 拒绝出域
        return {'decision': 'block', 'level': 'policy', 'hits': [],
                'reason': '能力策略模块缺失，fail-closed 拒绝出域'}

    # 2. 敏感扫描
    # 【fail-closed】扫描器自身异常时不得按"干净"放行（原实现 except 后置 clean 即属 fail-open）。
    try:
        level, hits = scan_sensitive(text)
    except (OSError, ValueError, RuntimeError) as e:
        reason = '出域敏感扫描异常，fail-closed 拒绝: %s' % e
        audit_chain.record('egress', channel + '_blocked',
                           {'target': str(target)[:100], 'reason': reason},
                           actor=actor, level='block')
        return {'decision': 'block', 'level': 'block', 'hits': [],
                'reason': reason}

    if level == 'block':
        blocked_names = [h[0] for h in hits if h[1] == 'block']
        reason = '出域内容命中高敏感模式: ' + ','.join(blocked_names)
        for n in blocked_names:
            if n in _BLOCK_HINTS:
                reason += _BLOCK_HINTS[n]
        audit_chain.record('egress', channel + '_blocked',
                           {'target': str(target)[:100], 'reason': reason},
                           actor=actor, level='block')
        return {'decision': 'block', 'level': 'block', 'hits': hits,
                'reason': reason}

    # 3. 放行（warn 也放行但留痕）
    if level == 'warn':
        reason = 'warn: ' + ','.join(h[0] for h in hits)
    else:
        reason = 'clean'
    audit_chain.record('egress', channel + '_allow',
                       {'target': str(target)[:100],
                        'bytes': len(str(text or ''))},
                       actor=actor, level=level)
    return {'decision': 'allow', 'level': level, 'hits': hits,
            'reason': reason}
