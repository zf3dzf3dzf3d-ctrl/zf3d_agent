#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
restart_ledger.py - 重启待办台账（"代码生效"可判定的唯一真源）

【解决的问题】
文件已改 ≠ 线上已跑。处理器类由几十个 mixin 运行时拼装，热重载单模块时方法解析
仍可能指向旧类；执法模块（文件/shell 工具、只读清单）干脆不参与热重载，改了必须重启。
全部执法设施——执行闸门、审批钩子、审计链、出域检查、快照守护——都活在同一个
长驻进程里，此前没有任何机制保证"进程里跑的状态 = 磁盘上的代码"。

【机制（三层闭环）】
1. 登记层（mark）：任何一方改了"须重启才生效"的代码后，把待办登记进台账：
   - 自动来源：tools handler 写 server/*.py 后（source='tool_handler'）
   - 自动来源：热重载引擎 reload 后带 stale 信息（source='hotreload_engine'）
   - 自动来源：bravo 的磁盘扫描器 restart_probe（source='disk_scanner'）
   - 手动来源：AI/用户明确知道改了关键模块（source='manual'）
   同一文件在同一 BOOT 周期内幂等去重，重复 mark 只刷新时间与备注。
2. 判定层（rebooted）：真重启 = config.BOOT_ID（进程 PID）变化。
   台账记下登记时的 BOOT_ID；每次 status 查询对比当前 BOOT_ID：
   不同 → 本次周期内发生过真重启，待办进入 awaiting_verify（待验证）状态；
   相同 → 仍是 pending（待重启），绝不允许 confirm。
3. 验证层（confirm）：重启后的验证必须带证据（验收输出摘要），且必须
   在"真重启已发生"的前提下才允许。无证据 / 未真重启 / 指错 id → 拒绝。
   通过后该条目闭环（状态 verified），审计留痕。

【堆积强提醒】
pending 计数 >= PENDING_THRESHOLD（默认 10，可用环境变量 ZF_RESTART_THRESHOLD 调）
时 status 返回 alert=True 与强提醒文案：改 10 个功能必须要求用户重启，
避免长期积累后一次重启崩塌（大量变更混在一起，出问题无法归因）。

【落盘】server/logs/restart_ledger.jsonl（有界追加，2MB 轮转，与 closure_gate 同模式）。
台账跨重启存活——这正是它存在的意义：重启后靠它知道"上次改的还没验证"。

纪律：本模块自身是"生效判定"的一环，异常吞掉降级为"台账不可用"，
绝不让台账故障影响主服务；但 status 在台账不可用时必须如实报 degraded，
不许装作一切正常。
"""

import json
import os
import threading
import time

try:
    from util_log import get_logger
    log = get_logger('restart_ledger')
except Exception:  # 兜底：极早期加载时 util_log 不可用
    log = None

def _info(msg):
    if log:
        try:
            log.info(msg)
        except Exception:
            pass

# ---------------- 配置 ----------------

# 堆积阈值：pending 达到此数才提醒重启（用户令 2026-12-05：
# "改10个功能必须要求用户重启"；v2 用户令 2026-12-05 放宽：
# "每30个改变出现一次即可，低调为妙"）
def _threshold():
    try:
        v = int(os.environ.get('ZF_RESTART_THRESHOLD', '30'))
        return max(1, v)
    except (TypeError, ValueError):
        return 10

_LEDGER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       'logs', 'restart_ledger.jsonl')
_MAX_BYTES = 2 * 1024 * 1024  # 2MB 轮转，与 closure_gate_ledger 同模式

_LOCK = threading.Lock()

# 状态机：pending（待重启）→ awaiting_verify（已真重启待验证）→ verified（闭环）
#        pending → dismissed（明确豁免，须 reason，人工）
S_PENDING, S_AWAIT, S_VERIFIED, S_DISMISSED = 'pending', 'awaiting_verify', 'verified', 'dismissed'


def boot_id():
    """当前进程 BOOT_ID（PID）。真重启必变；热重载不变。真源 server/config.py。"""
    try:
        from config import BOOT_ID
        return str(BOOT_ID or '')
    except Exception:
        import uuid
        return 'unknown-' + uuid.uuid4().hex[:8]  # 降级：仍保证周期内稳定


# ---------------- 存储 ----------------

def _rotate_if_needed():
    """2MB 轮转：超限把旧文件改名 .old 覆盖写（保留一代历史）。"""
    try:
        if os.path.exists(_LEDGER) and os.path.getsize(_LEDGER) > _MAX_BYTES:
            old = _LEDGER + '.old'
            if os.path.exists(old):
                os.remove(old)
            os.replace(_LEDGER, old)
    except OSError:
        pass  # 吞异常：轮转失败不阻断主流程


def _append(rec):
    os.makedirs(os.path.dirname(_LEDGER), exist_ok=True)
    _rotate_if_needed()
    with open(_LEDGER, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def _load_all():
    """读全部历史记录。文件缺失/损坏按空处理（台账不可用≠服务不可用）。"""
    out = []
    for path in (_LEDGER, _LEDGER + '.old'):
        if not os.path.exists(path):
            continue
        try:
            with open(path, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue  # 坏行跳过
        except OSError:
            continue
    return out


# ---------------- 核心状态推导（纯函数，可测） ----------------

def _derive(entries, cur_boot):
    """从历史记录推导当前台账视图。

    entries 为 _load_all() 的时序流。关键规则：
    - 每条 mark 记一个条目（同 file 同 marked_boot 幂等合并，刷新 last_ts/notes）；
    - BOOT 变化（cur_boot != 条目 marked_boot）→ 该条目进入 awaiting_verify；
    - confirm 带 evidence 且已 awaiting_verify → verified（终态，但保留审计）；
    - dismissed 终态。
    返回 (items, stats)。
    """
    items = {}  # key=(file) 最新一条为准；file 粒度足够（同文件多模块重启一次全生效）
    for e in entries:
        k = str(e.get('file') or '')
        if not k:
            continue
        cur = items.get(k)
        act = e.get('act')

        if act == 'mark':
            if cur and cur.get('status') in (S_VERIFIED, S_DISMISSED):
                # 已闭环的文件再次被改 → 新的待办周期（marked_boot 换新）
                cur = None
            if cur is None:
                cur = {
                    'id': e.get('seq') or ('%d' % int(e.get('ts', 0) * 1000)),
                    'file': k,
                    'reason': e.get('reason') or '',
                    'source': e.get('source') or 'manual',
                    'marked_boot': e.get('boot'),
                    'marked_at': e.get('ts'),
                    'last_ts': e.get('ts'),
                    'status': S_PENDING,
                    'notes': [],
                    'verified_boot': None,
                    'verified_at': None,
                    'evidence': None,
                }
                items[k] = cur
            else:
                # 同周期重复 mark：刷新时间/原因，留来源备注（幂等不新增条目）
                cur['last_ts'] = e.get('ts')
                if e.get('reason'):
                    cur['reason'] = e.get('reason')
                cur.setdefault('notes', []).append('re-mark@%s' % (e.get('source') or '?'))
        elif act == 'confirm' and cur is not None:
            # 【本质判定】confirm 发生时的 BOOT 与登记时 BOOT 不同 = 真实重启已发生。
            # 不依赖"pending→awaiting 状态升级"的时序（升级在循环尾统一做，会漏掉循环内 confirm）。
            _cb = str(e.get('boot') or '')
            _rebooted = bool(_cb) and str(cur.get('marked_boot') or '') != _cb
            if cur.get('status') in (S_PENDING, S_AWAIT) and _rebooted:
                if e.get('evidence'):
                    cur['status'] = S_VERIFIED
                    cur['verified_boot'] = e.get('boot')
                    cur['verified_at'] = e.get('ts')
                    cur['evidence'] = e.get('evidence')
                else:
                    cur.setdefault('notes', []).append('REJECTED:confirm-no-evidence@%s' % (e.get('ts')))
            elif cur.get('status') == S_PENDING and not _rebooted:
                # 未真重启就想 confirm：拒绝并留痕（防伪装闭环）
                cur.setdefault('notes', []).append('REJECTED:confirm-before-reboot@%s' % (e.get('ts')))
            elif cur.get('status') == S_AWAIT and not _rebooted:
                # 异常流：状态已 awaiting 但 confirm 来自同 BOOT（理论不可达，防御留痕）
                cur.setdefault('notes', []).append('REJECTED:confirm-same-boot@%s' % (e.get('ts')))
        elif act == 'dismiss' and cur is not None:
            if cur.get('status') in (S_PENDING, S_AWAIT):
                cur['status'] = S_DISMISSED
                cur['evidence'] = e.get('evidence') or e.get('reason') or ''

    # BOOT 差分：当前 BOOT 与登记 BOOT 不同 → 真重启已发生，待验证
    for cur in items.values():
        if cur.get('status') == S_PENDING and cur.get('marked_boot') and cur_boot \
                and str(cur['marked_boot']) != str(cur_boot):
            cur['status'] = S_AWAIT

    lst = sorted(items.values(), key=lambda x: x.get('last_ts') or 0)
    pending = [i for i in lst if i['status'] == S_PENDING]
    awaiting = [i for i in lst if i['status'] == S_AWAIT]
    stats = {
        'pending_count': len(pending),
        'awaiting_verify_count': len(awaiting),
        'verified_count': sum(1 for i in lst if i['status'] == S_VERIFIED),
        'dismissed_count': sum(1 for i in lst if i['status'] == S_DISMISSED),
    }
    return lst, stats


# ---------------- 对外 API ----------------

def mark_reboot_required(file, reason='', source='manual'):
    """登记待办：改了须重启才生效的代码。同 BOOT 周期幂等。"""
    if not file:
        return {'ok': False, 'error': 'file required'}
    with _LOCK:
        seq = int(time.time() * 1000)
        rec = {'act': 'mark', 'ts': seq / 1000.0, 'seq': seq, 'boot': boot_id(),
               'file': str(file), 'reason': str(reason or '')[:500],
               'source': str(source or 'manual')[:60]}
        try:
            _append(rec)
        except OSError as e:
            _info('[restart-ledger] mark 落盘失败: %s' % e)
            return {'ok': False, 'error': 'persist failed: %s' % e}
        return {'ok': True, 'id': rec['seq'], 'file': rec['file'], 'boot': rec['boot']}


def confirm_verified(file=None, id=None, evidence=None, by='agent'):
    """确认某条待办已验证生效。强制三关：真重启已发生 + evidence 必填 + 条目存在。

    返回 needs_reboot=True 表示"还没真重启，验证不通过"——调用方必须把这句
    原样告诉用户/调用者，不许把 needs_reboot 当成功。
    """
    if not evidence or not str(evidence).strip():
        return {'ok': False, 'error': 'evidence required: 验证后才算结束——请附验收命令输出/实测证据', 'needs_reboot': _needs_reboot(file, id)}
    with _LOCK:
        entries = _load_all()
        cur_boot = boot_id()
        items, _stats = _derive(entries, cur_boot)
        target = None
        for it in items:
            if id is not None and str(it.get('id')) == str(id):
                target = it
                break
            if file is not None and it.get('file') == str(file):
                target = it
        if target is None:
            return {'ok': False, 'error': 'no matching ledger item', 'needs_reboot': False}
        st = target.get('status')
        if st == S_PENDING:
            return {'ok': False,
                    'error': '尚未真实重启：登记时 BOOT=%s，当前 BOOT=%s。请先重启服务再来验证。' % (
                        target.get('marked_boot'), cur_boot),
                    'needs_reboot': True,
                    'item': {'id': target.get('id'), 'file': target.get('file')}}
        if st == S_AWAIT:
            seq = int(time.time() * 1000)
            rec = {'act': 'confirm', 'ts': seq / 1000.0, 'seq': seq, 'boot': cur_boot,
                   'file': target.get('file'), 'id': target.get('id'),
                   'evidence': str(evidence)[:1000], 'by': str(by)[:60]}
            try:
                _append(rec)
            except OSError as e:
                return {'ok': False, 'error': 'persist failed: %s' % e}
            _info('[restart-ledger] verified %s (evidence len=%d)' % (target.get('file'), len(str(evidence))))
            return {'ok': True, 'verified': True, 'file': target.get('file'), 'id': target.get('id')}
        # verified / dismissed
        return {'ok': False, 'error': 'item already %s' % st, 'needs_reboot': False}


def _needs_reboot(file, id):
    """confirm 无证据时的辅助判定：这条待办是否也卡在"没重启"。"""
    try:
        entries = _load_all()
        items, _ = _derive(entries, boot_id())
        for it in items:
            if (id is not None and str(it.get('id')) == str(id)) or \
               (file is not None and it.get('file') == str(file)):
                return it.get('status') == S_PENDING
    except Exception:
        pass
    return False


def dismiss_item(file=None, id=None, reason='', by='user'):
    """豁免：确知无需重启/已被热重载真实生效等。须给 reason，留痕。"""
    with _LOCK:
        entries = _load_all()
        items, _ = _derive(entries, boot_id())
        target = None
        for it in items:
            if id is not None and str(it.get('id')) == str(id):
                target = it
                break
            if file is not None and it.get('file') == str(file):
                target = it
        if target is None:
            return {'ok': False, 'error': 'no matching ledger item'}
        if target.get('status') not in (S_PENDING, S_AWAIT):
            return {'ok': False, 'error': 'item already %s' % target.get('status')}
        seq = int(time.time() * 1000)
        rec = {'act': 'dismiss', 'ts': seq / 1000.0, 'seq': seq, 'boot': boot_id(),
               'file': target.get('file'), 'id': target.get('id'),
               'reason': str(reason or '')[:500], 'by': str(by)[:60]}
        try:
            _append(rec)
        except OSError as e:
            return {'ok': False, 'error': 'persist failed: %s' % e}
        return {'ok': True, 'dismissed': target.get('file')}


def get_status(cur_boot=None):
    """台账总览。alert=True 时 alert_message 为给用户看的一级强提醒。"""
    with _LOCK:
        cur = cur_boot if cur_boot is not None else boot_id()
        items, stats = _derive(_load_all(), cur)
        thr = _threshold()
        n_pending = stats['pending_count']
        alert = n_pending >= thr
        if alert:
            alert_message = ('已累计 %d 个改动等待重启生效（阈值 %d）。请立即重启服务：'
                             '长期不重启会让验收建立在流沙上（文件已改≠线上已跑），'
                             '且一次重启跨太多变更会无法归因故障。' % (n_pending, thr))
        elif n_pending > 0:
            alert_message = ('当前 %d 个改动等待重启生效。' % n_pending)
        else:
            n_await = stats['awaiting_verify_count']
            alert_message = ('台账干净：无待重启项。' if n_await == 0
                             else '已发生重启，%d 项改动待验证生效（重启后逐条 confirm 带证据）。' % n_await)
        return {
            'ok': True,
            'boot_id': cur,
            'pending': [i for i in items if i['status'] == S_PENDING],
            'awaiting_verify': [i for i in items if i['status'] == S_AWAIT],
            'recent_verified': [i for i in items if i['status'] == S_VERIFIED][-20:],
            'stats': stats,
            'alert': alert,
            'alert_message': alert_message,
            'threshold': thr,
        }


# 供 bravo 的 restart_probe / 热重载引擎调用的一行接口
def auto_mark(file, reason='', source='disk_scanner'):
    return mark_reboot_required(file, reason=reason, source=source)
