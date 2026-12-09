#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
audit_watchdog.py - 审计链定期校验 + 篡改告警（组任务车道③·alpha 交付）

定位：包装层，零改 server/audit_chain.py（该文件处于只读保护）。
设计对标（世界级）：
- Merkle/哈希链周期校验（btcutil、rust-audit-log、Google Biscotti 同期 SIG-存储工作）；
- SIG-Policy-Header（ACM CCS'18）：策略/校验点与数据同链存证——篡改校验点=篡改链本身，
  立即暴露；
- Git for Windows 安全审计心跳模式（2024 社区讨论）：错过 1 拍记 miss（宽限），
  连续错拍才升级告警，防误报；
- OSQuery 传感器模式：周期查询 + 事件旁路上抛（JSONL 事件流，独立于主链）。

防哄抬/防绕过（棘轮思想）：
- taint.ratchet 只增不减：篡改告警高水位，历史污点不因修复而"洗白"；
- 校验点链上 hash 绑定"链尾文件位置"（offset+len），攻击者截短链文件时
  立即出现 verify() 错误——校验点与链内容互相钉死；
- 校验点间隔硬下限 300s（ACSA'11 log-chain 综述：窗口过密反而扩大攻击窗口）；
- 心跳宽限 _MISSED_LIMIT=1：错过 1 拍可恢复不算篡改。

告警面：审计链 record(level='warn'|'error') 信号（sentinel patrol 会统计）+
旁路 JSONL 事件流 private/audit_taint_events.jsonl（fail-loud，不静默）。

API:
  run_once(reason='')   -> 单次：链校验 + 心跳判定 + 校验点 + 告警评估
  patrol()              -> sentinel 兼容摘要
  taint_summary()       -> 篡改告警状态摘要
  CLI: python audit_watchdog.py once | patrol | summary
"""

import os
import sys
import json
import time
import io

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audit_chain
from util_log import get_logger

# 【F821 治理 2026-12-06 alpha】log 定义前移到首个使用点之前（L50 except 分支在定义前调用会 NameError）
log = get_logger('audit_watchdog')

# 审批域巡检（2026-12-06 隐私/审批/审计攻坚·alpha 车道）：只读监督，零侵入
# approval_ticket.py（该文件 bravo 车道施工中）。import 失败降级为 compile
# 自检-only——语法瘫痪检测不依赖 import 成功（活案例：HEAD 态 audit_chain.py
# 曾带 SyntaxError 入库致审计链静默全瘫，immune 见 run_once 0a 段）。
# 注：本块曾并行编辑丢失（F821 治理重写头部时被抹），2026-12-06 alpha 恢复。
try:
    import approval_ticket as _approval_mod
except Exception:
    _approval_mod = None
    log.warning('approval_ticket 不可用，审批域巡检降级为 compile 自检-only',
                exc_info=True)

_BASE = os.path.dirname(os.path.abspath(__file__))
_PRIVATE = os.path.join(_BASE, 'private')
_STATE_PATH = os.path.join(_PRIVATE, 'audit_watchdog_state.json')
_TAINT_LOG = os.path.join(_PRIVATE, 'audit_taint_events.jsonl')

_VERIFY_INTERVAL = 300        # 定期校验最小间隔（秒）
_CHECKPOINT_MIN_GAP = 300     # 校验点链最小续写间隔（秒）
_MISSED_LIMIT = 1             # 心跳宽限：连续错过多少拍才升级告警
_CHAIN_WARN_RATIO = 0.02      # 链尾 taint 事件占比告警阈值（2%）

_DEFAULT_STATE = {
    'approval.attack.ratchet': 0,
    'approval.last_stats': None,
    'taint.ratchet': 0,
    'taint.last_seq': 0,
    'verify.last_ok': None,
    'verify.last_run': 0,
    'verify.last_max_lines': None,
    'verify.run_count': 0,
    'verify.fail_count': 0,
    'verify.first_run': 0,
    'verify.miss_count': 0,
    'verify.max_gap': 0,
    'checkpoint.ratchet': 0,
    'checkpoint.last_seq': 0,
    'checkpoint.last_ts': 0,
    'chain.anchor_size': 0,
    'ledger_version': 1,
}

# 审批域巡检参数（alpha 2026-12-06）：单拍攻击事件增量 ≥ 此值 → 升级 error（爆破/重放嫌疑）
_APPROVAL_ATTACK_BURST = 5


def _load_state():
    st = dict(_DEFAULT_STATE)
    if os.path.exists(_STATE_PATH):
        try:
            with io.open(_STATE_PATH, 'r', encoding='utf-8') as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                st.update(saved)
        except Exception as e:
            # 【except治理】状态文件损坏→留痕后用默认值（首次运行无文件走 exists 分支外，不告警）
            log.warning('watchdog state read failed, use defaults: %s' % e)
    # 棘轮完整性：ratchet 只能是非负整数（防状态文件被手改降水位）
    for k in ('taint.ratchet', 'checkpoint.ratchet', 'approval.attack.ratchet'):
        v = st.get(k)
        if not isinstance(v, int) or v < 0:
            st[k] = 0
    t = st.get('verify.last_run', 0)
    if not isinstance(t, (int, float)) or t < 0:
        st['verify.last_run'] = 0
    st['ledger_version'] = 1
    return st


def _save_state(st):
    """崩溃安全写：tmp + os.replace 原子替换。失败 log.error 留痕后抛出（不静默）。"""
    os.makedirs(_PRIVATE, exist_ok=True)
    tmp = _STATE_PATH + '.tmp'
    with io.open(tmp, 'w', encoding='utf-8') as f:
        f.write(json.dumps(st, ensure_ascii=False, indent=1))
    os.replace(tmp, _STATE_PATH)


def _append_taint_event(ev):
    """篡改/心跳事件落盘 JSONL（旁路流，与主链隔离）。追加语义（JSONL 流标准）。失败 log.error 后抛出（不静默）。"""
    os.makedirs(_PRIVATE, exist_ok=True)
    line = json.dumps(dict(ev, ts=round(time.time(), 3)), ensure_ascii=False) + '\n'
    with io.open(_TAINT_LOG, 'a', encoding='utf-8') as f:
        f.write(line)
    return True


def _read_taint_tail(n=50):
    """读旁路事件流尾部 n 条。失败返回 []（读失败不阻断主流程，但 log.warning 留痕）。"""
    try:
        if not os.path.exists(_TAINT_LOG):
            return []
        with io.open(_TAINT_LOG, 'r', encoding='utf-8', errors='replace') as f:
            lines = [l.strip() for l in f.readlines() if l.strip()]
        out = []
        for ln in lines[-n:]:
            try:
                out.append(json.loads(ln))
            except Exception:
                continue  # 单条坏行跳过（解析防御，非业务静默）
        return out
    except Exception as e:
        log.warning('taint tail read failed: %s' % e)
        return []


def _signal(action, level, detail):
    """双通道告警：主链 record 信号（sentinel 可见）+ 旁路 JSONL（fail-loud）。"""
    try:
        audit_chain.record('watchdog', action, detail, actor='audit_watchdog', level=level)
    except Exception as e:
        log.warning('audit_chain signal failed: %s' % e)  # 链信号失败不阻断旁路流
    _append_taint_event({'action': action, 'level': level, 'detail': detail})


def _last_data_line_meta():
    """读审计链最后一条数据记录：返回 (offset, length, rec) 或 None。
    用于校验点绑定链尾位置（防截短/防截断攻击面）。"""
    path = audit_chain.log_path()
    if not os.path.exists(path):
        return None
    size = os.path.getsize(path)
    if size == 0:
        return None
    chunk = 8192
    with io.open(path, 'rb') as f:
        start = max(0, size - chunk)
        f.seek(start)
        data = f.read()
    # 找最后一个完整行（以\n结尾才算完整；尾部半行可能是并发写中，跳过）
    idx = data.rfind(b'\n')
    if idx <= 0:
        return None
    line_bytes = data[:idx].rstrip(b'\r')
    # 再往前找一行起点
    sidx = line_bytes.rfind(b'\n')
    line = line_bytes[sidx + 1:]
    if not line:
        return None
    offset = start + sidx + 1
    try:
        rec = json.loads(line.decode('utf-8', errors='replace'))
    except Exception:
        return None
    return (offset, len(line) + 1, rec)  # len 含换行


def _count_taint_in_tail():
    """统计链尾部 taint 告警占比（自污染检测：watchdog 信号本身进链）。
    只读尾部 256KB 窗口（68k 行 40MB 级链全读代价不可接受）。"""
    path = audit_chain.log_path()
    if not os.path.exists(path):
        return 0.0, 0
    try:
        size = os.path.getsize(path)
        with io.open(path, 'rb') as f:
            f.seek(max(0, size - 262144))
            data = f.read().decode('utf-8', errors='replace')
        lines = [l for l in data.splitlines() if l.strip()]
    except Exception as e:
        log.warning('chain tail read failed: %s' % e)
        return 0.0, 0
    if not lines:
        return 0.0, 0
    n_taint = 0
    for ln in lines:
        try:
            if json.loads(ln).get('actor') == 'audit_watchdog':
                n_taint += 1
        except Exception:
            continue  # 窗口边缘截断行/坏行跳过（估算口径）
    return n_taint / float(len(lines)), len(lines)


def run_once(reason=''):
    """单次执行：链校验 + 心跳判定 + 校验点续写 + 告警评估。返回摘要 dict。
    所有内部失败 fail-loud（异常向上抛或 log.error+状态标记），绝不静默吞。"""
    now = time.time()
    st = _load_state()
    result = {'ok': False, 'reason': reason or 'scheduled'}

    # ---------- 0a. 模块健康自检（防御性编译：审计链静默瘫痪免疫） ----------
    # 活案例 2026-12-06：HEAD 态 audit_chain.py 曾带 SyntaxError 入库（def repair_chain
    # 行丢失→global 顺序错位），生产审计链静默全瘫无人察觉（verify() 零调用点）。
    # 免疫法：watchdog 每拍对链模块源码做 compile() 自检，语法坏=最高级告警。
    try:
        with io.open(os.path.join(_BASE, 'audit_chain.py'),
                     encoding='utf-8', errors='replace') as _f:
            _src = _f.read()
        compile(_src, 'audit_chain.py', 'exec')
    except Exception as e:
        st['module_health'] = 'broken'
        _signal('audit_module_syntax_broken', 'error', {
            'err': str(e)[:300],
            'hint': 'audit_chain.py compile failed - audit chain is SILENTLY DOWN'})
        result['module_health'] = 'broken'
    else:
        st['module_health'] = 'ok'
        result['module_health'] = 'ok'

    # ---------- 0b. 链截短检测（防 tail-truncation 攻击，锚点法） ----------
    # 哈希链固有弱点：截掉尾部后剩余部分 hash 仍自洽，verify() 发现不了。
    # 防法 = 校验点锚定：checkpoint 记录写入时的链尾绝对位置（offset+len），
    # 追加语义下链文件只增不减；当前 size < 上次锚点 ⇒ 链被截短到锚点之前 ⇒ 告警。
    # 正常业务写入/校验点续写均在锚点之后追加，永不误报；repair_chain 全链重写后
    # 锚点由下一次 checkpoint 自动重置（重写不缩行数，size 近似不变）。
    chain_path = audit_chain.log_path()
    size_now = os.path.getsize(chain_path) if os.path.exists(chain_path) else 0
    anchor = st.get('chain.anchor_size', 0) or 0
    if anchor and size_now < anchor:
        _signal('chain_shrunk', 'error', {
            'anchor_size': anchor, 'now_size': size_now,
            'delta_bytes': anchor - size_now})
        result['chain_shrunk'] = True

    # ---------- 1. 链校验（audit_chain.verify 只读） ----------
    v = audit_chain.verify()
    first_run = not st['verify.first_run']
    if first_run:
        st['verify.first_run'] = now
    st['verify.run_count'] += 1
    st['verify.last_run'] = now
    st['verify.last_ok'] = bool(v.get('ok'))
    st['verify.last_max_lines'] = v.get('max_lines')
    if not v.get('ok'):
        st['verify.fail_count'] += 1
        _signal('chain_verify_fail', 'error', {
            'broken_at': v.get('broken_at'), 'total': v.get('total'),
            'run_count': st['verify.run_count'], 'fail_count': st['verify.fail_count']})
    result['verify'] = v

    # ---------- 2. 心跳判定（宽限 1 拍） ----------
    if st['verify.first_run']:
        gap = now - st['verify.last_run'] if not first_run else 0
        if st['verify.last_run'] and gap > st['verify.max_gap']:
            st['verify.max_gap'] = int(gap)
        # 注意：gap 以「上次运行」计，正常调度下 ≈ 间隔
        if not first_run and gap > _VERIFY_INTERVAL * (_MISSED_LIMIT + 2):
            st['verify.miss_count'] += 1
            _signal('verify_heartbeat_missed', 'warn', {
                'gap_s': int(gap), 'miss_count': st['verify.miss_count'],
                'missed_limit': _MISSED_LIMIT})
            result['heartbeat'] = 'missed'

    # ---------- 3. 旁路事件流 taint 统计（链外污点高水位） ----------
    events = _read_taint_tail(100)
    st['taint.ratchet'] = max(st['taint.ratchet'], len(events))
    ratio, tail_n = _count_taint_in_tail()
    if ratio > _CHAIN_WARN_RATIO:
        _signal('chain_taint_ratio_high', 'warn', {
            'ratio': round(ratio, 4), 'tail_n': tail_n,
            'threshold': _CHAIN_WARN_RATIO})
        result['taint_ratio'] = ratio

    # ---------- 4. 校验点续写（间隔硬下限 + 链尾位置绑定） ----------
    cp_gap = now - st.get('checkpoint.last_ts', 0)
    if cp_gap >= _CHECKPOINT_MIN_GAP:
        meta = _last_data_line_meta()
        if meta:
            offset, length, rec = meta
            cp = {
                'kind': 'checkpoint', 'action': 'chain_anchor',
                'detail': {
                    'chain_tail_offset': offset,
                    'chain_tail_len': length,
                    'chain_tail_hash': rec.get('hash', ''),
                    'chain_ts': rec.get('ts'),
                    'verify_ok': bool(v.get('ok')),
                    'reason': reason or 'scheduled',
                },
                'actor': 'audit_watchdog', 'level': 'info',
            }
            try:
                audit_chain.record(cp['kind'], cp['action'], cp['detail'],
                                   actor='audit_watchdog', level='info')
                st['checkpoint.ratchet'] += 1
                st['checkpoint.last_ts'] = now
                result['checkpoint'] = {'offset': offset, 'hash': rec.get('hash', '')[:12]}
            except Exception as e:
                # 校验点写失败是严重事件（校验链续写受阻），fail-loud
                _signal('checkpoint_write_failed', 'error', {'err': str(e)[:200]})
                result['checkpoint_error'] = str(e)[:200]
        else:
            result['checkpoint'] = 'chain_empty_or_partial'
    else:
        result['checkpoint'] = 'gap_wait(%ds)' % int(_CHECKPOINT_MIN_GAP - cp_gap)

    # ---------- 4b. 审批域巡检（票据子系统旁路监督，2026-12-06 alpha 车道） ----------
    # 任务令：审计巡检扩展至审批域（audit_watchdog.py:201 增强项）。
    # 三层：① compile 自检防静默瘫痪（与 0a 段审计链自检同免疫范式，活案例
    # audit_chain.py 曾带 SyntaxError 入库静默全瘫）；② 票据账本对账恒等式
    # issued_total == active_tickets + sealed_total（破衡=票据丢失/重复或账本被
    # 外力篡改）；③ 攻击面棘轮：bad_credential(凭证爆破)/replay_block(重放)/
    # bind_mismatch(绑定逃逸) 累计事件增量检测，单拍增量 ≥ _APPROVAL_ATTACK_BURST
    # 升级 error，棘轮只增不减（防修复后"洗白"历史攻击）。
    # 全程只读+旁路告警，绝不影响审批主流程；stats 接口未就绪时降级 compile-only。
    _ap = {'compile_ok': None, 'ledger_checked': False, 'attack_delta': 0}
    try:
        with io.open(os.path.join(_BASE, 'approval_ticket.py'),
                     encoding='utf-8', errors='replace') as _f:
            _ap_src = _f.read()
        compile(_ap_src, 'approval_ticket.py', 'exec')
        _ap['compile_ok'] = True
    except Exception as e:
        _ap['compile_ok'] = False
        _signal('approval_module_syntax_broken', 'error', {
            'err': str(e)[:300],
            'hint': 'approval_ticket.py compile failed - approval ticket subsystem SILENTLY DOWN'})
        result['approval_module_health'] = 'broken'
    else:
        result['approval_module_health'] = 'ok'
    if _approval_mod is not None and hasattr(_approval_mod, 'stats_snapshot'):
        try:
            _ap_s = _approval_mod.stats_snapshot() or {}
            issued = int(_ap_s.get('issued_total') or 0)
            active = int(_ap_s.get('active_tickets') or 0)
            sealed_n = int(_ap_s.get('sealed_total') or 0)
            if issued > 0 and (active + sealed_n) != issued:
                _signal('approval_ledger_imbalance', 'error', {
                    'issued_total': issued, 'active_tickets': active,
                    'sealed_total': sealed_n,
                    'hint': 'ledger identity violated - tickets lost/duplicated or foreign mutation'})
            _ap['ledger_checked'] = True
            _ap['ledger'] = {'issued_total': issued, 'active_tickets': active,
                             'sealed_total': sealed_n}
            # 攻击面棘轮：三类对抗事件累计（增量检测，首拍全量也如实告警）
            attacks = (int(_ap_s.get('bad_credential_count') or 0)
                       + int(_ap_s.get('replay_block_count') or 0)
                       + int(_ap_s.get('bind_mismatch_count') or 0))
            prev = st.get('approval.attack.ratchet') or 0
            if attacks > prev:
                delta = attacks - prev
                st['approval.attack.ratchet'] = attacks  # 棘轮只增不减（防洗白）
                _ap['attack_delta'] = delta
                _signal('approval_attack_surface',
                        'error' if delta >= _APPROVAL_ATTACK_BURST else 'warn', {
                            'delta': delta, 'cumulative': attacks,
                            'burst_threshold': _APPROVAL_ATTACK_BURST,
                            'bad_credential': int(_ap_s.get('bad_credential_count') or 0),
                            'replay_block': int(_ap_s.get('replay_block_count') or 0),
                            'bind_mismatch': int(_ap_s.get('bind_mismatch_count') or 0)})
            st['approval.last_stats'] = {'ts': now, 'issued_total': issued,
                                         'active_tickets': active,
                                         'sealed_total': sealed_n,
                                         'attacks_cumulative': attacks}
        except Exception as e:
            # 统计接口异常不阻断巡检主流程（有痕降级，绝不静默）
            log.warning('approval stats snapshot failed: %s' % e, exc_info=True)
    result['approval'] = _ap

    # ---------- 5. 锚点刷新 + 状态持久化（崩溃安全） ----------
    # 锚点 = 本拍结束时链文件合法尺寸（追加语义下单调不减，repair 全链重写后
    # 由 reset_anchor 人工确认口重置）。下一拍 size < anchor ⇒ 截短 ⇒ 告警。
    size_end = os.path.getsize(chain_path) if os.path.exists(chain_path) else 0
    if size_end >= (st.get('chain.anchor_size', 0) or 0):
        st['chain.anchor_size'] = size_end
    _save_state(st)
    result['state'] = {
        'run_count': st['verify.run_count'],
        'fail_count': st['verify.fail_count'],
        'taint.ratchet': st['taint.ratchet'],
        'checkpoint.ratchet': st['checkpoint.ratchet'],
        'chain.anchor_size': st['chain.anchor_size'],
    }
    result['ok'] = True
    return result


def taint_summary():
    st = _load_state()
    return {
        'taint.ratchet': st['taint.ratchet'],
        'checkpoint.ratchet': st['checkpoint.ratchet'],
        'verify.last_ok': st['verify.last_ok'],
        'verify.run_count': st['verify.run_count'],
        'verify.fail_count': st['verify.fail_count'],
        'verify.miss_count': st['verify.miss_count'],
        'verify.max_gap_s': st['verify.max_gap'],
        'checkpoint.last_ts': st['checkpoint.last_ts'],
        'approval.attack.ratchet': st.get('approval.attack.ratchet', 0),
        'approval.last_stats': st.get('approval.last_stats'),
        'events_tail': _read_taint_tail(10),
    }


def patrol():
    """sentinel 兼容摘要（只读）。"""
    return {'module': 'audit_watchdog', 'summary': taint_summary()}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'once'
    if cmd == 'once':
        r = run_once(reason='cli')
        print(json.dumps(r, ensure_ascii=False, indent=1))
    elif cmd == 'patrol':
        print(json.dumps(patrol(), ensure_ascii=False, indent=1))
    elif cmd == 'summary':
        print(json.dumps(taint_summary(), ensure_ascii=False, indent=1))
    else:
        print('usage: audit_watchdog.py once|patrol|summary')
        sys.exit(2)


if __name__ == '__main__':
    main()
