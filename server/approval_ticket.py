#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
approval_ticket.py - 审批票据强化（隐私/审批/审计攻坚·bravo车道 2026-12-06）

对标世界顶级票据模型（OAuth2/OIDC 授权码 + FAPI 一次性语义）：
  1) 绑定四元组：票据签发即绑定 {run_id, tool, args_hash, session}，
     决议时逐项复核——绑错对象直接拒绝（防"拿 A 会话票据批 B 会话操作"）。
  2) 一次性消费：决议（approve/reject）即封存 sealed，移入 _SEALED 区
     ——不可二次决议（防重放），args 原文从活票据区摘除（防枚举泄露）。
  3) 到期失效：created 起默认 3600s（ZF_APPROVAL_TICKET_TTL 可配），
     过期票据决议一律拒绝（auto_reject 由状态机硬超时兜底，双保险）。
  4) 凭证哈希：对外暴露 ticket 凭证 = sha256(req_id|nonce) 前 16 位，
     非 req_id 本身——req_id 可预测（apr_序号_毫秒），凭证不可预测；
     决议必须携带凭证，凭 req_id 单独无法操作票据。
  5) 审计落链：签发/决议/绑定不符/过期尝试/凭证不符 全部落 audit_chain
     （kind=approval），篡改类 level=warn——审计链自动获得审批域记录。

设计约束（对齐主干既有范式）：
  - 独立模块，不侵入 loop_s.py 状态机主体；loop_s 侧通过可选适配层接线，
    legacy 调用（无绑定参数）保持兼容=不接线时行为完全不变。
  - 全部异常不静默吞：捕获后 _log.warning 带堆栈有痕化（任务令：清理静默吞异常）。
  - audit_chain 不可用时降级为本地日志告警，绝不影响审批主流程（审计是旁路）。
"""

import os
import json
import time
import hashlib
import hmac
import secrets
import threading
import logging

_log = logging.getLogger('approval_ticket')

try:
    import audit_chain as _audit
except Exception:  # 导入失败降级：只留本地日志，审批主流程不受影响
    _audit = None
    _log.warning('audit_chain 不可用，审批审计降级为本地日志', exc_info=True)

try:
    TICKET_TTL = max(30, int(os.environ.get('ZF_APPROVAL_TICKET_TTL', '') or 3600))
except ValueError:
    TICKET_TTL = 3600

# 活票据：req_id -> 票据 dict（含敏感 args_hash；决议后移走）
_TICKETS = {}
# 封存区：req_id -> 只留决议元数据（无 args_hash/nonce，防枚举泄露）
_SEALED = {}
_LOCK = threading.Lock()

# 强模式：ZF_APPROVAL_TICKET_REQUIRED=1 时无凭证决议一律拒绝（世界级部署姿势；
# 默认 off 兼容 legacy——无凭证放行但落审计 warn，票据机制在位随时可切强模式）
_strict_env = str(os.environ.get('ZF_APPROVAL_TICKET_REQUIRED', '') or '').strip().lower()
TICKET_REQUIRED = _strict_env in ('1', 'true', 'yes', 'on')

# 【v2 2026-12-06】凭证防爆破：同一票据凭证连错达阈值即锁定封存（纵深防御——
# 16hex≈64bit 熵本已不可枚举，锁定让在线猜测在数学可行之前就被物理封停）。
try:
    MAX_CRED_FAILURES = max(1, int(os.environ.get('ZF_APPROVAL_MAX_CRED_FAILURES', '') or 5))
except ValueError:
    MAX_CRED_FAILURES = 5

# req_id -> 凭证连错计数（凭证正确即清零；锁定时一并移除）
_CRED_FAILS = {}

# 攻击面/账本计数器（audit_watchdog 巡检契约数据源；内存口径，重启清零属正常生命周期）
_COUNTERS = {'issued': 0, 'consumed': 0, 'expired': 0, 'locked': 0,
             'bad_credential': 0, 'replay_block': 0,
             'bind_mismatch': 0, 'bind_missing': 0}


def _session_of(run_id):
    """从 run_id 提取会话标识：loop_s_<seq>_<ms> 形态取 loop_s_<seq> 前缀。
    注意前缀自身含下划线——先剥前缀再取首段，不能直接 split('_')。
    无会话语义时回退 run_id 全串（run 内唯一即会话边界）。"""
    rid = str(run_id or '')
    if rid.startswith('loop_s_'):
        rest = rid[len('loop_s_'):]
        seq = rest.split('_', 1)[0]
        if seq:
            return 'loop_s_' + seq
    return rid


# 强模式审计告警辅助（mixin 入口拒绝时调用；票据模块不可用时静默跳过）
def audit_public(action, detail, level='info'):
    """给入口层（routes）暴露的审计薄封装：kind=approval 域落链。
    名字带 public：只收已脱敏字段，严禁传 args 原文/token。"""
    if _audit is not None:
        try:
            _audit.record('approval', action, detail=detail, level=level)
            return
        except Exception as e:
            _log.warning('审批审计落链失败（降级本地日志）: %s', e, exc_info=True)
    _log.warning('[approval_audit-degraded] %s %s %s', action, level,
                 json.dumps(detail, ensure_ascii=False, default=str)[:300])


def _audit_log(kind, action, detail, level='info', actor='approval_ticket'):
    """审计旁路：audit_chain 可用则落链（kind=approval 域），不可用降级本地日志。
    任何异常有痕捕获，绝不静默吞、绝不影响审批主流程。"""
    try:
        if _audit is not None:
            _audit.record('approval', action, detail=detail, level=level, actor=actor)
        else:
            _log.warning('[approval_audit-degraded] %s %s %s', action, level,
                         json.dumps(detail, ensure_ascii=False, default=str)[:300])
    except Exception as e:
        _log.warning('审批审计落链失败（降级本地日志）: %s', e, exc_info=True)


def issue(req_id, run_id, tool, args='', scope=''):
    """票据签发：状态机创建审批时调用。返回 (ticket, expires_at)。
    ticket 是对外决议凭证（sha256(req_id|nonce) 前16位），nonce 不外泄。
    【v2 2026-12-06】scope 为签发时判定的授权作用域（如 fs_write/net_out/
    shell/device），由调用方（loop_s 接线）按 TOOL_META 真源推导后传入；
    票据只做存证，判定真源在 approval_scope（职责单一）。
    幂等防覆盖：同一 req_id 重复签发保留原票据（active 票据在位时拒绝重签，
    防止新旧凭证并存导致决议方持旧凭证被误拒/持新凭证绕过旧票据生命周期）。"""
    rid = str(req_id or '')
    with _LOCK:
        _exist = _TICKETS.get(rid)
        if _exist is not None and _exist.get('status') == 'active':
            # 幂等：活票据在位不重签（重复签发=生命周期混乱源）
            _audit_log('approval', 'ticket_issue_dupe_reject',
                       {'req_id': rid[:60], 'tool': str(tool or '')[:40]},
                       level='warn')
            return _exist['ticket'], _exist['expires_at']
    nonce = secrets.token_hex(16)
    ticket = hashlib.sha256(
        ('%s|%s' % (str(req_id), nonce)).encode('utf-8')).hexdigest()[:16]
    now = time.time()
    rec = {
        'req_id': rid,
        'ticket': ticket,
        'nonce': nonce,                      # 仅内存保存，永不进日志/审计明文
        'run_id': str(run_id or ''),
        'session': _session_of(run_id),
        'tool': str(tool or ''),
        'args_hash': hashlib.sha256(str(args or '').encode('utf-8')).hexdigest()[:16],
        'scope': str(scope or ''),           # 签发时判定的作用域存证（v2）
        'created': now,
        'expires_at': now + TICKET_TTL,
        'status': 'active',
    }
    with _LOCK:
        _TICKETS[rid] = rec
        _COUNTERS['issued'] += 1
        _CRED_FAILS.pop(rid, None)  # 新票据清空旧计数（防跨票据误锁）
    _audit_log('approval', 'ticket_issue',
               {'req_id': rid[:60], 'ticket': ticket,
                'run_id': str(run_id or '')[:60], 'tool': str(tool or '')[:40],
                'scope': str(scope or '')[:40],
                'session': rec['session'][:60], 'ttl': TICKET_TTL})
    return ticket, rec['expires_at']


def check_and_consume(req_id, ticket, action, bind=None):
    """决议闸门：一次性消费校验。返回 (ok, reason, snap)。
    snap 为票据决议快照（供状态机写回 reason/审计），拒绝时 snap=None。

    校验序（全部失败路径都落审计）：
      0 存在性 -> 1 到期 -> 2 凭证匹配 -> 3 绑定复核 -> 4 消费（移 _SEALED）
    bind: {'run_id':..., 'tool':..., 'args_hash':..., 'scope':...} 决议方声明
    的目标；None=legacy 兼容跳过绑定复核（弱模式）。

    【v2 2026-12-06 世界级强化】：
      a) 时序安全：凭证比较用 hmac.compare_digest（TLS/FAPI 范式，消除
         逐字符短路比较的时序侧信道）。
      b) deny-by-default：TICKET_REQUIRED=1 强模式下 bind 缺失/非字典一律
         拒绝（FAPI 2.0 sender-constrained：绑定声明是决议必要条件）；
         弱模式仍兼容 legacy。
      c) 防爆破：凭证连错达 MAX_CRED_FAILURES 即锁定封存（在线猜测在
         数学可行前被物理封停；正确凭证清零计数）。
      d) TOCTOU 防换包：决议可复核 args_hash——审批所见与决议后实际
         执行的 args 必须同源（批的是 A 执行的就是 A）。
      e) scope 复核：决议声明 scope 与签发存证不一致即拒（防降级重批）。
    """
    rid = str(req_id or '')
    now = time.time()
    with _LOCK:
        t = _TICKETS.get(rid)
        if t is None:
            # 已封存（重复决议=重放）或从未签发
            sealed = _SEALED.get(rid)
            if sealed is not None:
                _COUNTERS['replay_block'] += 1
                _audit_log('approval', 'ticket_replay_block',
                           {'req_id': rid[:60], 'first_action': sealed.get('action'),
                            'attempt_action': str(action)[:12]},
                           level='warn')
                return False, 'already consumed (one-time)', None
            return False, 'unknown req_id', None
        # 1 到期
        if now >= t['expires_at']:
            _COUNTERS['expired'] += 1
            _move_sealed_locked(t, 'expired', action)
            _audit_log('approval', 'ticket_expired_reject',
                       {'req_id': rid[:60], 'ticket': t['ticket'],
                        'age_s': round(now - t['created'], 1)}, level='warn')
            return False, 'ticket expired', None
        # 2 凭证匹配（v2 时序安全比较，防时序侧信道）
        offered = str(ticket or '').strip().lower()
        if not hmac.compare_digest(offered, t['ticket']):
            # 防爆破 v2：连错计数，达阈值锁定封存（纵深防御）
            fails = _CRED_FAILS.get(rid, 0) + 1
            _CRED_FAILS[rid] = fails
            _COUNTERS['bad_credential'] += 1
            if fails >= MAX_CRED_FAILURES:
                _COUNTERS['locked'] += 1
                _move_sealed_locked(t, 'locked', action)
                _CRED_FAILS.pop(rid, None)
                _audit_log('approval', 'ticket_locked_bruteforce',
                           {'req_id': rid[:60], 'fails': fails,
                            'offered': offered[:20], 'tool': t['tool'][:40]},
                           level='warn')
                return False, 'ticket locked (too many bad credentials)', None
            _audit_log('approval', 'ticket_bad_credential',
                       {'req_id': rid[:60], 'offered': offered[:20],
                        'fails': fails, 'max': MAX_CRED_FAILURES,
                        'tool': t['tool'][:40]}, level='warn')
            return False, 'bad ticket credential', None
        # 凭证正确：清零计数（正常决议不背历史包袱）
        _CRED_FAILS.pop(rid, None)
        # 3 绑定复核（v2 deny-by-default：强模式 bind 缺失=拒绝）
        _b = bind if isinstance(bind, dict) else {}
        b_run = str(_b.get('run_id') or '')
        b_tool = str(_b.get('tool') or '')
        b_args_hash = str(_b.get('args_hash') or '')
        b_scope = str(_b.get('scope') or '')
        if TICKET_REQUIRED and not isinstance(bind, dict):
            _COUNTERS['bind_missing'] += 1
            _audit_log('approval', 'ticket_bind_missing',
                       {'req_id': rid[:60], 'tool': t['tool'][:40],
                        'mode': 'strict'}, level='warn')
            return False, 'bind declaration required (strict mode)', None
        # 【v2.1 修复 alpha 互审 fail 实锤】strict 下空字典/部分字段字典也是
        # 「零声明」——必须 run_id/tool/args_hash 三字段全部非空才算完整声明，
        # 缺哪个报哪个（deny-by-default 的完整语义：声明不全=未声明）。
        if TICKET_REQUIRED:
            _missing = [f for f in ('run_id', 'tool', 'args_hash')
                        if not str(_b.get(f) or '').strip()]
            if _missing:
                _COUNTERS['bind_missing'] += 1
                _audit_log('approval', 'ticket_bind_missing',
                           {'req_id': rid[:60], 'tool': t['tool'][:40],
                            'mode': 'strict', 'missing': ','.join(_missing)},
                           level='warn')
                return False, 'bind incomplete (strict): missing %s' % ','.join(_missing), None
        if b_run and b_run != t['run_id']:
            _COUNTERS['bind_mismatch'] += 1
            _audit_log('approval', 'ticket_bind_mismatch',
                       {'req_id': rid[:60], 'field': 'run_id',
                        'bound': t['run_id'][:60], 'offered': b_run[:60]},
                       level='warn')
            return False, 'bind mismatch: run_id', None
        if b_tool and b_tool != t['tool']:
            _COUNTERS['bind_mismatch'] += 1
            _audit_log('approval', 'ticket_bind_mismatch',
                       {'req_id': rid[:60], 'field': 'tool',
                        'bound': t['tool'][:40], 'offered': b_tool[:40]},
                       level='warn')
            return False, 'bind mismatch: tool', None
        # 3c args_hash 复核（v2 TOCTOU 防换包）：不一致=批A执行B，拒绝
        if b_args_hash and b_args_hash != t['args_hash']:
            _COUNTERS['bind_mismatch'] += 1
            _audit_log('approval', 'ticket_bind_mismatch',
                       {'req_id': rid[:60], 'field': 'args_hash',
                        'bound': t['args_hash'], 'offered': b_args_hash[:20]},
                       level='warn')
            return False, 'bind mismatch: args_hash (content swap?)', None
        # 3d scope 复核（v2 防降级重批）：决议声明必须与签发存证一致
        # 3d scope 复核（v2 防降级重批）：决议声明必须与签发存证一致。
        # v2.1：票据无 scope 存证时，声明非空 scope=伪造声明，拒绝
        # （不存在的东西不能被伪造声明——alpha 互审实锤的 S5 绕过面）。
        if b_scope and not t['scope']:
            _COUNTERS['bind_mismatch'] += 1
            _audit_log('approval', 'ticket_bind_mismatch',
                       {'req_id': rid[:60], 'field': 'scope',
                        'bound': '(none)', 'offered': b_scope[:40]},
                       level='warn')
            return False, 'bind mismatch: scope (ticket has no scope)', None
        if b_scope and t['scope'] and b_scope != t['scope']:
            _COUNTERS['bind_mismatch'] += 1
            _audit_log('approval', 'ticket_bind_mismatch',
                       {'req_id': rid[:60], 'field': 'scope',
                        'bound': t['scope'][:40], 'offered': b_scope[:40]},
                       level='warn')
            return False, 'bind mismatch: scope', None
        # 4 一次性消费：移入封存区。snap 带 args_hash/scope 回传执行侧复核
        # （内部传递，非对外接口；对外 peek/list 仍只吐脱敏字段）
        snap = {'req_id': t['req_id'], 'ticket': t['ticket'],
                'run_id': t['run_id'], 'session': t['session'],
                'tool': t['tool'], 'args_hash': t['args_hash'],
                'scope': t['scope'], 'created': t['created']}
        _move_sealed_locked(t, str(action)[:12], action)
        _COUNTERS['consumed'] += 1
    _audit_log('approval', 'ticket_consume',
               {'req_id': rid[:60], 'ticket': snap['ticket'],
                'action': str(action)[:12], 'tool': snap['tool'][:40],
                'scope': str(snap.get('scope') or '')[:40],
                'session': snap['session'][:60]})
    return True, '', snap

def peek(req_id):
    """只读探视（list_approvals 等管理查询用）：返回脱敏视图。
    v2：补 scope 作用域存证可见性；args_hash 是决议方复核原语（决议方拿它与
    审批所见内容算哈希比对，TOCTOU 防换包链路的公开原语）；nonce 永不外泄。"""
    with _LOCK:
        t = _TICKETS.get(str(req_id or ''))
        if t is None:
            s = _SEALED.get(str(req_id or ''))
            if s is None:
                return None
            return {'req_id': s['req_id'], 'ticket': s['ticket'],
                    'status': s['status'], 'sealed_at': s['sealed_at'],
                    'action': s['action']}
        return {'req_id': t['req_id'], 'ticket': t['ticket'],
                'status': t['status'], 'created': t['created'],
                'expires_at': t['expires_at'],
                'run_id': t['run_id'], 'session': t['session'],
                'tool': t['tool'], 'args_hash': t['args_hash'],
                'scope': t['scope']}


def _move_sealed_locked(t, status, action):
    """锁内调用：票据从活区移入封存区（一次性语义的落点）。
    状态优先级：显式安全状态（locked/expired）直接采用——它们描述票据自身的
    终态，与试图决议的 action 无关；普通消费才按 action 规范化
    （approve→approved / reject→rejected），异常动作名原样留痕。"""
    _norm = {'approve': 'approved', 'reject': 'rejected'}
    _st = str(status)
    if _st in ('locked', 'expired'):
        t['status'] = _st
    else:
        t['status'] = _norm.get(str(action), _st)
    _SEALED[t['req_id']] = {
        'req_id': t['req_id'], 'ticket': t['ticket'],
        'run_id': t['run_id'], 'session': t['session'], 'tool': t['tool'],
        'status': t['status'], 'action': str(action)[:12],
        'created': t['created'], 'sealed_at': time.time(),
    }
    _TICKETS.pop(t['req_id'], None)


# 封存区上限（防长跑进程膨胀；与主干 _APPROVAL_KEEP_MAX 同范式）
_SEALED_KEEP_MAX = 400


def prune_sealed():
    with _LOCK:
        if len(_SEALED) <= _SEALED_KEEP_MAX:
            return
        items = sorted(_SEALED.items(),
                       key=lambda kv: kv[1].get('sealed_at') or 0)
        excess = len(items) - _SEALED_KEEP_MAX
        for k, _ in items[:excess]:
            _SEALED.pop(k, None)


def stats():
    """观测面：活票据/封存票据计数（健康中心可挂）。管理面板用。"""
    with _LOCK:
        return {'active': len(_TICKETS), 'sealed': len(_SEALED),
                'ttl': TICKET_TTL}


def stats_snapshot():
    """audit_watchdog 巡检契约接口（alpha 车道 T3~T6 分支数据源）。
    键名双轨：watchdog 契约名（issued_total/active_tickets/sealed_total/
    bad_credential_count/replay_block_count/bind_mismatch_count）+
    内部短名（issued/active/...）——两套键同值，任何一侧读法都正确。
    账本恒等式数据供 issued == active + sealed 全历史对账；攻击面键供
    巡检做棘轮升级判据。内存口径，进程重启清零属正常生命周期。"""
    with _LOCK:
        _c = {k: int(_COUNTERS.get(k, 0)) for k in _COUNTERS}
    return {
        # watchdog 契约键名
        'issued_total': _c.get('issued', 0),
        'active_tickets': len(_TICKETS),
        'sealed_total': len(_SEALED),
        'bad_credential_count': _c.get('bad_credential', 0),
        'replay_block_count': _c.get('replay_block', 0),
        'bind_mismatch_count': _c.get('bind_mismatch', 0),
        # 内部短名（同值冗余，模块内观测用）
        'active': len(_TICKETS),
        'sealed': len(_SEALED),
        'issued': _c.get('issued', 0),
        'consumed': _c.get('consumed', 0),
        'expired': _c.get('expired', 0),
        'locked': _c.get('locked', 0),
        'bad_credential': _c.get('bad_credential', 0),
        'replay_block': _c.get('replay_block', 0),
        'bind_mismatch': _c.get('bind_mismatch', 0),
        'bind_missing': _c.get('bind_missing', 0),
    }
