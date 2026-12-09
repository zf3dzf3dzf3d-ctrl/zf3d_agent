#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
health_center.py — 守卫统一适配层（底盘治理步骤5·阶段三）
目标：把分散的守卫（path_guard / network_guard / view_guard /
manifest_guard / watchdog / agent_chat_watch）的状态收敛到一个统一查询入口，
新旧并行切换：旧守卫逻辑不动，health_center 只做只读聚合与注册表管理。

用法（服务端内）：
    from health_center import collect, register_probe, status
    collect()      # 聚合所有已注册探针
    status()       # dict 摘要

新增守卫接入手册：
    register_probe(name, callable) -> callable 返回 {ok: bool, detail: str}
"""
import os
import sys
import time
import threading

from util_log import get_logger

log = get_logger('health_center')
_SRV = os.path.dirname(os.path.abspath(__file__))
if _SRV not in sys.path:
    sys.path.insert(0, _SRV)

_LOCK = threading.Lock()
_PROBES = {}          # name -> callable() -> (ok, detail)
_LAST = {}            # name -> {'ok','detail','ts'}


def register_probe(name, fn):
    """注册一个守卫探针。fn() 返回 (ok: bool, detail: str)，异常自动收敛为失败。"""
    with _LOCK:
        _PROBES[name] = fn


def _safe_call(fn):
    try:
        r = fn()
        if isinstance(r, (tuple, list)) and len(r) >= 2:
            return bool(r[0]), str(r[1])
        return bool(r), 'ok' if r else 'not ok'
    except Exception as e:
        return False, 'probe error: %s' % e


def collect():
    """聚合全部已注册探针，返回 {name: {ok, detail, ts}}。"""
    with _LOCK:
        items = list(_PROBES.items())
    out = {}
    for name, fn in items:
        ok, detail = _safe_call(fn)
        rec = {'ok': ok, 'detail': detail, 'ts': time.time()}
        out[name] = rec
        with _LOCK:
            _LAST[name] = rec
    return out


def status():
    d = collect()
    return {
        'healthy': all(v['ok'] for v in d.values()) if d else True,
        'probes': d,
        'count': len(d),
    }


# ---------------- 内置探针：只读检查各守卫的静态状态，不触发旧守卫动作 ----------------

def _probe_files():
    """核心守卫模块文件在位检查（缺失说明部署不完整）。"""
    need = ['path_guard.py', 'network_guard.py',
            'engines/manifest_guard.py']  # fix3#243: view_guard 移出必需探针（可选守卫，缺失曾致健康检查死结）
    missing = [n for n in need if not os.path.exists(os.path.join(_SRV, n))]
    if missing:
        return False, 'missing guards: %s' % ', '.join(missing)
    return True, '%d guard modules present' % len(need)


def _probe_watchdog():
    """watchdog 心跳文件新鲜度（存在且 10 分钟内=健康；不存在=未启用，不判失败）。"""
    hb = os.path.join(_SRV, '.watchdog_heartbeat')
    if not os.path.exists(hb):
        return True, 'watchdog heartbeat not present (not started)'
    age = time.time() - os.path.getmtime(hb)
    if age < 600:
        return True, 'heartbeat %.0fs ago' % age
    return False, 'heartbeat stale %.0fs' % age


def _probe_server_health():
    """本机 /api/health 探活（仅当能读到端口配置时）。"""
    import json
    try:
        pj = os.path.join(os.path.dirname(_SRV), 'private', 'port.json')
        with open(pj, 'r', encoding='utf-8-sig') as f:
            port = int(json.load(f).get('api_port', 8630))
    except Exception:
        return True, 'port.json unreadable, skip'
    import urllib.request
    try:
        with urllib.request.urlopen('http://127.0.0.1:%d/api/health' % port, timeout=3) as r:
            return r.status == 200, 'api/health %d' % r.status
    except Exception as e:
        return False, 'api/health fail: %s' % e


register_probe('guard_files', _probe_files)
register_probe('watchdog', _probe_watchdog)
register_probe('server_health', _probe_server_health)


# ============ 三域探针（任务令 2026-12-06 alpha：守护/重启台账/热重载生效统一上墙）============
# 原则：探针只读、子域故障不炸整体（degraded 语义）、未启用 ≠ 不健康。

def _probe_restart_ledger():
    """重启台账健康度：pending 堆积触发告警阈值=不健康（改动未生效堆积，须重启）。"""
    try:
        from restart_ledger import get_status
        st = get_status()
        n_pending = len(st.get('pending') or [])
        n_await = len(st.get('awaiting_verify') or [])
        if st.get('alert'):
            return False, 'ledger alert (%d pending): %s' % (
                n_pending, str(st.get('alert_message') or '')[:120])
        if n_pending or n_await:
            return True, '%d pending / %d awaiting-verify (threshold %s)' % (
                n_pending, n_await, st.get('threshold'))
        return True, 'ledger clean'
    except Exception as e:
        # 台账缺席/损坏：降级跳过不误报（同 _probe_watchdog not-started 风格）
        return True, 'restart_ledger degraded (probe skip): %s' % str(e)[:120]


def _probe_hot_reload_effect():
    """热重载行为生效性：最近一次实质性重载 verdict 是否 applied（单向引用 bravo hot_reload_effect）。"""
    try:
        from hot_reload_effect import get_effect_status
        st = get_effect_status()
        if st.get('degraded'):
            return True, 'effect ledger degraded (skip): %s' % str(st.get('error') or '')[:120]
        if st.get('ok'):
            return True, 'last effect=%s counts=%s' % (
                st.get('last_effective_verdict'), st.get('verdict_counts'))
        return False, 'last effect=%s (fake_effect/failed) counts=%s' % (
            st.get('last_effective_verdict'), st.get('verdict_counts'))
    except ImportError:
        return True, 'hot_reload_effect module absent (legacy mode, skip)'
    except Exception as e:
        return True, 'effect probe degraded (skip): %s' % str(e)[:120]


def _probe_liveness():
    """独立存活探针服务：运行中=报端口；未启动=可选未启用不判失败。"""
    try:
        import health_liveness
        if health_liveness.is_running():
            return True, 'liveness on port %s' % health_liveness.liveness_port()
        return True, 'liveness not started (optional)'
    except Exception as e:
        return True, 'liveness probe degraded (skip): %s' % str(e)[:120]


register_probe('restart_ledger', _probe_restart_ledger)
register_probe('hot_reload_effect', _probe_hot_reload_effect)
register_probe('liveness', _probe_liveness)


# ============ 统一健康报告 report()（任务令：给守护、重启、热重载加统一健康报告）============

def report():
    """三域统一健康报告。

    三态语义对齐 K8s probe / Google SRE 实践：
      healthy   全绿（核心探针过 + 无告警域）
      degraded  有域异常但服务活着（fake_effect/心跳停滞/台账告警前兆）
      unhealthy 核心探针失败（guard_files 缺失 / api-health 不通）
    任何子域异常不炸整体报告——降级为 degraded 域并带 error 明细
    （fail-loud 于明细，不 fail-dead 于整体）。
    """
    probes = collect()
    domains = {}

    # 域1：重启台账（文件已改 ≠ 已生效 的唯一真源）
    try:
        from restart_ledger import get_status as _gs
        ls = _gs()
        domains['restart_ledger'] = {
            'verdict': 'alert' if ls.get('alert') else ('dirty' if ls.get('pending') else 'clean'),
            'pending': len(ls.get('pending') or []),
            'awaiting_verify': len(ls.get('awaiting_verify') or []),
            'alert_message': str(ls.get('alert_message') or '')[:200],
            'boot_id': ls.get('boot_id'),
        }
    except Exception as e:
        domains['restart_ledger'] = {'verdict': 'degraded', 'error': str(e)[:200]}

    # 域2：热重载行为生效（行为已生效 ≠ 文件已改，bravo hot_reload_effect 聚合视图）
    try:
        from hot_reload_effect import get_effect_status as _ge
        es = _ge()
        counts = es.get('verdict_counts') or {}
        if not counts and es.get('last_effective') is None:
            # bravo 互审意见1（2026-12-06）：从未发生实质性重载 ≠ 已生效，语义诚实
            verdict = 'no_data'
        else:
            verdict = ('applied' if es.get('ok') else 'fake_effect')
        domains['hot_reload_effect'] = {
            'verdict': verdict,
            'last_effective': es.get('last_effective'),
            'verdict_counts': counts,
            'last_ts': es.get('last_ts'),
        }
    except Exception as e:
        domains['hot_reload_effect'] = {'verdict': 'degraded', 'error': str(e)[:200]}

    # 域3：守护双探针（watchdog 心跳 + 独立存活服务）
    hb = os.path.join(_SRV, '.watchdog_heartbeat')
    if os.path.exists(hb):
        age = time.time() - os.path.getmtime(hb)
        domains['watchdog'] = {'verdict': ('alive' if age < 600 else 'stale'),
                               'heartbeat_age_s': round(age)}
    else:
        domains['watchdog'] = {'verdict': 'not_started'}
    try:
        import health_liveness
        domains['watchdog_liveness'] = {
            'verdict': 'running' if health_liveness.is_running() else 'not_started',
            'port': (health_liveness.liveness_port() if health_liveness.is_running() else None),
        }
    except Exception as e:
        domains['watchdog_liveness'] = {'verdict': 'degraded', 'error': str(e)[:200]}

    # 总评：核心探针失败=unhealthy；其余域异常=degraded；全绿=healthy
    core_fail = [k for k, v in probes.items()
                 if not v['ok'] and k in ('guard_files', 'server_health')]
    degraded = [k for k, v in probes.items() if not v['ok'] and k not in core_fail] + [
        d for d, v in domains.items()
        if v.get('verdict') in ('fake_effect', 'stale', 'alert', 'degraded')]
    verdict = 'unhealthy' if core_fail else ('degraded' if degraded else 'healthy')
    return {
        'verdict': verdict,
        'ts': time.time(),
        'time_str': time.strftime('%Y-%m-%d %H:%M:%S'),
        'probes': probes,
        'domains': domains,
        'unhealthy_reasons': core_fail,
        'degraded_domains': degraded,
    }


if __name__ == '__main__':
    import json as _json
    log.info(_json.dumps(status(), ensure_ascii=False, indent=2))
    log.info(_json.dumps(report(), ensure_ascii=False, indent=2))
