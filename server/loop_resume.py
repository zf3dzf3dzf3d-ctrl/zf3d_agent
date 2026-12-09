# -*- coding: utf-8 -*-
"""
loop_resume.py - 崩溃续命快照的生产化续跑消费端（C6，bravo 2026-12-05）
组 collab_1796475853784_f0c0 · 计划 lp-20261205-205952 步骤3
本版本：L2 写读路径断层根治 + L4 判活语义（alpha 2026-12-06，组 collab_1796559674967_0c6e）

【L2 断层复盘】旧版 SNAPSHOT_DIR 硬编码 server/engines/common/_budget_snapshots，
而生产写侧落 private/agent_steps/snapshots（persist 默认）与 server/data/_budget_snapshots
（persist=0 旧路）——三集合零交集，看门狗永远扫不到生产快照，崩溃续命断头。
【修复】路径单一真源迁至 snapshot_paths.py（写读同源）；本模块 SNAPSHOT_DIR 保留别名兼容；
枚举扩全 kind（budget_/stop_/extension_/checkpoint_）× 全目录（canonical+legacy）；
启动一次性迁移合并历史双目录；checkpoint 类未 stale 不入选自动续跑（防与活循环双跑）。

特性（沿承 v1）：
- 快照文件 = budget_/stop_/extension_/checkpoint_<engine>_<ts>.json，内含 resume_messages
  （原样 messages 数组）+ resume_hint 中文接力说明。
- 原子消费：续跑前把快照改名为 .claimed（同目录原子 os.replace），防双跑；
  续跑成功→.done 存档；续跑失败→回滚 .claimed→.json 允许人工/下次再试。
- 结果落库：server/logs/loop_resume.jsonl 台账（2MB 轮转，与 session_distill 同模式）。
"""
import glob
import json
import os
import threading
import time

# ===== 路径与开关 =====
_ROOT = os.path.dirname(os.path.abspath(__file__))   # = server/ 目录
# 【L2 收敛 2026-12-06 alpha】路径真源=snapshot_paths.py（写读同源，历史目录只读合并）。
# 本模块 SNAPSHOT_DIR 保留为别名，旧 import 方（domain_loop_resume 等）不破。
from snapshot_paths import (SNAPSHOT_DIR, LEGACY_DIRS, SNAPSHOT_DIRS_ALL,  # noqa: E402,F401
                            migrate_legacy_snapshots)
_LEDGER = os.path.join(_ROOT, 'logs', 'loop_resume.jsonl')
_LEDGER_MAX = 2 * 1024 * 1024   # 2MB 轮转
_LOCK = threading.Lock()

WATCH_INTERVAL = 30             # 看门狗扫描间隔（秒）
WATCH_MAX_PER_PASS = 2          # 每轮最多自动续跑几个（防风暴）
# 【L4 判活】checkpoint 类快照 mtime 距今小于该秒数 = 活循环可能正在写它，
# 看门狗不得自动续跑（防双跑）；超过视为孤儿可救。env 可调。
try:
    CHECKPOINT_STALE_S = int(os.environ.get('ZF_CHECKPOINT_STALE_S', '600').strip() or '600')
except ValueError:
    CHECKPOINT_STALE_S = 600


def _enabled():
    v = os.environ.get('ZF_LOOP_RESUME', '1').strip().lower()
    return v not in ('0', 'false', 'no', 'off')


def _auto_enabled():
    v = os.environ.get('ZF_LOOP_RESUME_AUTO', '0').strip().lower()
    return v in ('1', 'true', 'yes', 'on')


def _log(msg):
    try:
        from util_log import get_logger
        get_logger('loop_resume').info('[loop_resume] %s' % msg)
    except Exception:
        try:
            print('[loop_resume] %s' % msg)
        except Exception:
            pass


def _ledger_append(entry):
    """有界追加台账（与 session_distill/restart_ledger 同模式）。"""
    try:
        os.makedirs(os.path.dirname(_LEDGER), exist_ok=True)
        if os.path.exists(_LEDGER) and os.path.getsize(_LEDGER) > _LEDGER_MAX:
            old = _LEDGER + '.old'
            if os.path.exists(old):
                try:
                    os.remove(old)
                except Exception:
                    pass
            os.replace(_LEDGER, old)
        with open(_LEDGER, 'a', encoding='utf-8') as f:
            f.write(json.dumps(entry, ensure_ascii=False) + '\n')
    except Exception:
        pass


# ===== 快照枚举 =====
def enumerate_snapshots(limit=50, stale_checkpoint_as_pending=False):
    """枚举快照目录（新→旧）。每条：{file, engine_id, saved_at, spent_tokens,
    budget, turns, first_user, resume_ready, state, kind, age_s}
    state: pending(可续跑) / claimed(被占用) / done(已续跑完) / unreadable(损坏) /
           checkpoint(周期checkpoint且未stale——活循环可能正在用，自动续跑跳过，人工仍可救)
    【L2 2026-12-06 alpha】扫描根=snapshot_paths.SNAPSHOT_DIRS_ALL 三目录同源，
    kind 前缀四类全覆盖（旧版只扫 budget_* 且只扫一个错误目录）。
    【B5 2026-12-06 bravo 接口】stale_checkpoint_as_pending=True：已 stale 的 checkpoint
    归一化为 pending（心跳自愈自动恢复直接消费）；默认 False 保守。
    """
    from snapshot_paths import iter_snapshot_files as _iter
    out = []
    files = _iter(cap=max(200, int(limit) * 4))
    for p in files[:max(1, int(limit))]:
        entry = {
            'file': os.path.basename(p), 'file_path': p,
            'state': 'unreadable', 'engine_id': '', 'saved_at': '',
            'spent_tokens': None, 'budget': None, 'turns': 0,
            'first_user': '', 'resume_ready': False, 'kind': 'budget', 'age_s': None,
        }
        try:
            _age = int(time.time() - os.path.getmtime(p))
            entry['age_s'] = _age
            with open(p, 'r', encoding='utf-8') as f:
                d = json.load(f)
            msgs = d.get('resume_messages')
            entry['engine_id'] = str(d.get('engine_id') or '')
            entry['saved_at'] = str(d.get('saved_at') or '')
            entry['kind'] = str(d.get('kind') or 'budget')
            try:
                entry['spent_tokens'] = int(d.get('spent_tokens') or 0)
                entry['budget'] = int(d.get('budget') or 0)
            except (TypeError, ValueError):
                pass
            if isinstance(msgs, list):
                entry['turns'] = len(msgs)
                fu = next((m.get('content') for m in msgs
                           if isinstance(m, dict) and m.get('role') == 'user'), None)
                entry['first_user'] = str(fu or '')[:80]
                entry['resume_ready'] = len(msgs) > 0
                if (entry['kind'] == 'checkpoint' and _age < CHECKPOINT_STALE_S
                        and not stale_checkpoint_as_pending):
                    entry['state'] = 'checkpoint'   # 未 stale：可能正被活循环使用
                else:
                    entry['state'] = 'pending'
        except Exception:
            entry['state'] = 'unreadable'
        out.append(entry)
    # claimed / done 状态从改名文件推（【L2】三目录×四 kind 全覆盖）
    for d in SNAPSHOT_DIRS_ALL:
        if not os.path.isdir(d):
            continue
        for p in glob.glob(os.path.join(d, '*_*.json.claimed')):
            b = os.path.basename(p)[:-len('.claimed')]
            out.append({'file': b, 'file_path': p, 'state': 'claimed', 'engine_id': '',
                        'saved_at': '', 'spent_tokens': None, 'budget': None, 'turns': 0,
                        'first_user': '', 'resume_ready': False, 'kind': 'budget', 'age_s': None})
        for p in glob.glob(os.path.join(d, '*_*.json.done')):
            b = os.path.basename(p)[:-len('.done')]
            out.append({'file': b, 'file_path': p, 'state': 'done', 'engine_id': '',
                        'saved_at': '', 'spent_tokens': None, 'budget': None, 'turns': 0,
                        'first_user': '', 'resume_ready': False, 'kind': 'budget', 'age_s': None})
    return out


def find_snapshot(name_or_prefix):
    """按文件名或前缀找快照绝对路径。返回绝对路径或 None。
    兼容三种传参：全名 budget_x.json / 去扩展名 budget_x / 纯前缀 x。
    【L2】三目录同源搜索（canonical 优先，命中取最新）。"""
    from snapshot_paths import find_snapshot_file
    return find_snapshot_file(name_or_prefix)


# ===== 健康画像（B5 心跳自愈 + 运维面板共用，alpha 2026-12-06）=====
def snapshot_health():
    """快照子系统健康画像。返回 {ok, snapshot_dir, dirs, total, pending,
    oldest_pending_age_s, latest, checkpoint_stale_s}——B5 的 worker 心跳自愈按此决策。"""
    from snapshot_paths import iter_snapshot_files as _iter
    snaps = enumerate_snapshots(limit=100)
    pending = [s for s in snaps if s.get('state') == 'pending' and s.get('resume_ready')]
    latest = None
    files = _iter(cap=1)
    if files:
        try:
            latest = {'file': os.path.basename(files[0]),
                      'age_s': int(time.time() - os.path.getmtime(files[0]))}
        except OSError:
            latest = None
    return {
        'ok': True,
        'snapshot_dir': SNAPSHOT_DIR,
        'dirs': list(SNAPSHOT_DIRS_ALL),
        'total': len(snaps),
        'pending': len(pending),
        'oldest_pending_age_s': min([s.get('age_s') or 0 for s in pending], default=None),
        'latest': latest,
        'checkpoint_stale_s': CHECKPOINT_STALE_S,
    }


# ===== 续跑核心 =====
def _load_engine_mod(engine_id):
    """按 engine_id 加载引擎模块（与 cli.py 同姿势）。失败返回 None。"""
    try:
        from engines import get_engine_module
        return get_engine_module(engine_id)
    except Exception:
        pass
    try:
        import engines as _eng
        if hasattr(_eng, 'load_engine'):
            return _eng.load_engine(engine_id)
    except Exception:
        pass
    return None


def resume_snapshot(name_or_prefix, ctx_extra=None, claim=True):
    """同步续跑一个快照。返回 dict：{ok, snapshot, engine_id, reply, turns, error}

    流程：读快照 → （claim）原子改名 .claimed 防双跑 → 加载引擎 →
    run_agent_loop(engine_id, engine_mod, resume_messages, ctx) 原样接力 →
    成功：.claimed→.done + 台账 ok；失败：.claimed→.json 回滚 + 台账 fail。
    ctx_extra 可注入 _session_id/_box_id 等（HTTP 层传 session/box 语义）。
    """
    if not _enabled():
        return {'ok': False, 'error': 'ZF_LOOP_RESUME=0 disabled', 'snapshot': name_or_prefix}
    path = find_snapshot(name_or_prefix)
    if not path:
        return {'ok': False, 'error': 'snapshot not found', 'snapshot': name_or_prefix}

    # ---- claim（防双跑）----
    claimed_path = None
    if claim:
        claimed_path = path + '.claimed'
        try:
            os.replace(path, claimed_path)   # 同目录原子改名
        except OSError as oe:
            return {'ok': False, 'error': 'claim failed: %r' % oe, 'snapshot': os.path.basename(path)}

    read_path = claimed_path or path
    try:
        with open(read_path, 'r', encoding='utf-8') as f:
            d = json.load(f)
    except Exception as ee:
        # 读失败且已 claim → 回滚
        if claimed_path:
            try:
                os.replace(claimed_path, path)
            except Exception:
                pass
        _ledger_append({'ts': time.time(), 'action': 'resume_fail',
                        'snapshot': os.path.basename(path), 'err': str(ee)[:160]})
        return {'ok': False, 'error': 'snapshot unreadable: %r' % ee, 'snapshot': os.path.basename(path)}

    engine_id = str(d.get('engine_id') or '')
    msgs = d.get('resume_messages')
    if not engine_id or not isinstance(msgs, list) or not msgs:
        if claimed_path:
            try:
                os.replace(claimed_path, path)
            except Exception:
                pass
        _ledger_append({'ts': time.time(), 'action': 'resume_fail',
                        'snapshot': os.path.basename(path),
                        'err': 'bad snapshot: engine_id=%r msgs=%r' % (engine_id, type(msgs).__name__)})
        return {'ok': False, 'error': 'bad snapshot (engine_id/resume_messages)', 'snapshot': os.path.basename(path)}

    eng_mod = _load_engine_mod(engine_id)
    if eng_mod is None:
        if claimed_path:
            try:
                os.replace(claimed_path, path)
            except Exception:
                pass
        _ledger_append({'ts': time.time(), 'action': 'resume_fail',
                        'snapshot': os.path.basename(path), 'err': 'engine not loadable: %s' % engine_id})
        return {'ok': False, 'error': 'engine module not loadable: %s' % engine_id,
                'snapshot': os.path.basename(path), 'engine_id': engine_id}

    ctx = {}
    if isinstance(ctx_extra, dict):
        ctx.update(ctx_extra)
    ctx.setdefault('payload', {})
    t0 = time.time()
    try:
        from engines.common.agent_loop import run_agent_loop
        resp = run_agent_loop(engine_id, eng_mod, msgs, ctx)
    except Exception as ee:
        # 续跑抛错 → 回滚 claim，允许下次再试
        if claimed_path:
            try:
                os.replace(claimed_path, path)
            except Exception:
                pass
        _ledger_append({'ts': time.time(), 'action': 'resume_fail',
                        'snapshot': os.path.basename(path), 'engine_id': engine_id,
                        'err': str(ee)[:200], 'ms': int((time.time() - t0) * 1000)})
        return {'ok': False, 'error': 'run_agent_loop failed: %r' % ee,
                'snapshot': os.path.basename(path), 'engine_id': engine_id}

    # ---- 成功归档 ----
    reply = ''
    try:
        ch = (resp or {}).get('choices')
        reply = str(((ch or [{}])[0].get('message') or {}).get('content') or '')[:4000]
    except Exception:
        reply = ''
    if claimed_path:
        try:
            os.replace(claimed_path, path + '.done')   # 归档为原名+.done
        except Exception:
            pass
    else:
        try:
            os.replace(path, path + '.done')
        except Exception:
            pass
    cost_ms = int((time.time() - t0) * 1000)
    _ledger_append({'ts': time.time(), 'action': 'resume_ok', 'snapshot': os.path.basename(path),
                    'engine_id': engine_id, 'turns': len(msgs), 'ms': cost_ms,
                    'reply_head': reply[:120]})
    _log('resume ok: %s (%s, %d msgs, %dms)' % (os.path.basename(path), engine_id, len(msgs), cost_ms))
    return {'ok': True, 'snapshot': os.path.basename(path), 'engine_id': engine_id,
            'turns': len(msgs), 'ms': cost_ms, 'reply': reply}


# ===== 看门狗（可选自动续跑）=====
_wd_thread = None
_wd_stop = threading.Event()
_MIGRATE_DONE = threading.Event()


def run_migrate_once():
    """历史双目录一次性合并入 canonical（幂等：进程内只跑一次；线程安全）。"""
    if _MIGRATE_DONE.is_set():
        return {'moved': 0, 'skipped': 0, 'errors': [], 'skipped_reason': 'already-run'}
    with _LOCK:
        if _MIGRATE_DONE.is_set():
            return {'moved': 0, 'skipped': 0, 'errors': [], 'skipped_reason': 'already-run'}
        r = migrate_legacy_snapshots()
        _MIGRATE_DONE.set()
        if r.get('moved') or r.get('skipped') or r.get('errors'):
            _ledger_append({'ts': time.time(), 'action': 'migrate_legacy',
                            'moved': r.get('moved', 0), 'skipped': r.get('skipped', 0),
                            'errors': (r.get('errors') or [])[:5]})
        return r


def _orphan_candidates():
    """孤儿快照 = pending 且 resume_ready。旧→新排序（先救最老的）。
    【L4 判活】checkpoint 类未 stale 时 state='checkpoint'，天然不在候选内（防双跑）。"""
    cands = [s for s in enumerate_snapshots(limit=100)
             if s.get('state') == 'pending' and s.get('resume_ready')]
    cands.sort(key=lambda s: s.get('saved_at') or '')
    return cands


def start_watchdog():
    """启动后台看门狗线程（幂等）。ZF_LOOP_RESUME_AUTO=1 时自动续跑孤儿快照。
    【L2】启动即跑历史双目录迁移合并（幂等）；扫描面已随枚举同源扩容。"""
    global _wd_thread
    if not _enabled():
        return None
    if _wd_thread is not None and _wd_thread.is_alive():
        return _wd_thread
    try:
        r = run_migrate_once()
        if r.get('moved') or r.get('skipped'):
            _log('startup migrate: moved=%s skipped=%s' % (r.get('moved'), r.get('skipped')))
    except Exception as me:
        _log('startup migrate failed: %r' % me)
    _wd_stop.clear()

    def _loop():
        _log('watchdog started (auto=%s, interval=%ds, stale_s=%d)'
             % (_auto_enabled(), WATCH_INTERVAL, CHECKPOINT_STALE_S))
        while not _wd_stop.wait(WATCH_INTERVAL):
            try:
                if not _auto_enabled():
                    continue
                cands = _orphan_candidates()
                if not cands:
                    continue
                for s in cands[:WATCH_MAX_PER_PASS]:
                    r = resume_snapshot(s['file'], ctx_extra={'_loop_resume_auto': True})
                    _log('watchdog: %s -> %s' % (s['file'], 'ok' if r.get('ok') else r.get('error')))
            except Exception as we:
                _log('watchdog pass error: %r' % we)

    _wd_thread = threading.Thread(target=_loop, name='loop-resume-watchdog', daemon=True)
    _wd_thread.start()
    return _wd_thread


def stop_watchdog():
    _wd_stop.set()
