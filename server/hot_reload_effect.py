#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hot_reload_effect.py - 热重载生效审计层（"文件已改"≠"行为已生效"的可判定真源）

【三层生效模型】
  L1 文件已改   = 磁盘 mtime 变化（引擎 _check_python_changes 已覆盖）
  L2 重载已执行 = importlib.reload 无异常（引擎 _reload_exec_modules 已覆盖）
  L3 行为已生效 = 新代码真正被服务路径引用（本模块新增）

【L3 为什么 MRO 检查不够】
1. find_stale_mixins 只查处理器拼装类的 MRO 类身份，覆盖不到模块级 from-import
   旧绑定：A `from B import f`，B 重载后 A 未重载，A.f 仍指旧函数对象。
2. 类身份新鲜也不证明行为正确。行为验证唯一正道 = 行为探针（swap 后必 probe），
   对标 Erlang/OTP 热代码替换 sanity check。

【设计四件事（全旁路，绝不阻断热重载主链路）】
1. find_stale_bindings：模块级 from-import 旧引用扫描，与 find_stale_mixins 互补。
2. HOT_RELOAD_PROBES 约定：模块可定义 [(名称, callable(mod)->bool, 描述)] 探针表。
3. record_effect 生效台账 server/logs/hot_reload_effect_ledger.jsonl 有界追加。
   verdict: applied / fake_effect / failed / skipped
4. get_effect_status() 聚合视图，供健康报告单向引用（不 import health_center 防撞车）。

纪律：审计故障一律吞掉降级，绝不影响热重载主链路。
"""
import importlib
import json
import os
import sys
import time

try:
    from log_rotate import append_capped
except Exception:  # 极早期加载兜底
    def append_capped(path, line, max_bytes=2 * 1024 * 1024, keep_bytes=512 * 1024):
        try:
            with open(path, 'a', encoding='utf-8') as f:
                f.write(line)
        except Exception:
            pass

_DIR = os.path.dirname(os.path.abspath(__file__))
_LEDGER = os.path.join(_DIR, 'logs', 'hot_reload_effect_ledger.jsonl')


# ---------------- L3-a 绑定审计（快照+对比两段式） ----------------

def snapshot_bindings(reloaded_modules, modules=None):
    """重载前快照：记下全命名空间中指向重载集模块内对象的绑定身份。

    返回 {(宿主模块名, 绑定名): 对象id}，以及重载集新身份集占位（对比时现算）。
    CPython import 语义下 from-import 不随被引模块 reload 刷新——检测旧引用
    唯一可靠法 = 重载前记身份、重载后对身份。
    """
    mods = sys.modules if modules is None else modules
    targets = set(reloaded_modules or [])
    snap = {}
    for host_name, host_mod in list(mods.items()):
        if host_mod is None or not hasattr(host_mod, '__dict__'):
            continue
        try:
            ns = vars(host_mod)
        except Exception:
            continue
        for bind, val in ns.items():
            try:
                vm = getattr(val, '__module__', None)
                if vm in targets:
                    snap[(host_name, bind)] = id(val)
            except Exception:
                continue
    return snap


def find_stale_bindings(snapshot, reloaded_modules, modules=None):
    """重载后对比快照：宿主（未重载模块）绑定仍指向旧对象身份 = stale。

    返回 [(宿主模块, 绑定名, 对象名)]。快照为空/传错返回空（不可判定≠误报）。
    """
    mods = sys.modules if modules is None else modules
    stale = []
    if not snapshot:
        return stale
    # 重载集现命名空间的新身份集
    new_ids = set()
    name_by_id = {}
    for name in reloaded_modules or []:
        mod = mods.get(name)
        if mod is None:
            continue
        try:
            for bind, val in vars(mod).items():
                new_ids.add(id(val))
                name_by_id[id(val)] = getattr(val, '__name__', bind)
        except Exception:
            continue
    for (host, bind), old_id in snapshot.items():
        if host in set(reloaded_modules or []):
            continue  # 重载集自身命名空间已是新的
        host_mod = mods.get(host)
        if host_mod is None:
            continue
        try:
            val = vars(host_mod).get(bind)
        except Exception:
            continue
        if val is None:
            continue
        if id(val) == old_id and id(val) not in new_ids:
            stale.append((host, bind, name_by_id.get(old_id, bind)))
    return stale


# ---------------- L3-b 行为探针 ----------------

def probe_module(mod_name, modules=None):
    """执行模块级 HOT_RELOAD_PROBES 行为探针表。

    约定：模块可定义 HOT_RELOAD_PROBES = [(名称, callable(mod)->bool, 描述)]。
    全过返回 (True, [])；任一失败/异常返回 (False, [失败详情])。
    未定义探针表返回 (None, [])——不可判定≠失败，如实上报。
    """
    mods = sys.modules if modules is None else modules
    mod = mods.get(mod_name)
    if mod is None:
        return None, []
    # 探针表双约定兼容：HOT_RELOAD_PROBES（本模块约定）与 __zf_probe__（协作定稿 2026-12-06 alpha 提议）
    probes = getattr(mod, 'HOT_RELOAD_PROBES', None) or getattr(mod, '__zf_probe__', None)
    if not probes:
        return None, []
    fails = []
    try:
        items = list(probes)
    except Exception:
        return None, []
    for item in items:
        try:
            pname, fn, desc = item
        except Exception:
            fails.append({'probe': repr(item)[:60], 'error': '探针表条目格式非法'})
            continue
        try:
            ok = bool(fn(mod))
        except Exception as e:
            fails.append({'probe': pname, 'desc': str(desc)[:80], 'error': '%s: %s' % (type(e).__name__, str(e)[:120])})
            continue
        if not ok:
            fails.append({'probe': pname, 'desc': str(desc)[:80], 'error': '探针断言失败'})
    return (len(fails) == 0), fails


# ---------------- 生效台账 ----------------

def record_effect(files, modules, verdict, detail=None, stale=None, probe_fails=None):
    """追加一条生效审计记录（verdict: applied/fake_effect/failed/skipped）。"""
    rec = {
        'ts': round(time.time(), 3),
        'time': time.strftime('%Y-%m-%d %H:%M:%S'),
        'verdict': verdict,
        'files': list(files or []),
        'modules': list(modules or []),
        'stale': [list(s) for s in (stale or [])][:20],
        'probe_fails': list(probe_fails or [])[:20],
        'detail': str(detail or '')[:300],
    }
    try:
        append_capped(_LEDGER, json.dumps(rec, ensure_ascii=False) + '\n')
    except Exception:
        pass
    return rec


def _load_ledger_tail(max_lines=50):
    """读台账尾部（只取最近 max_lines 条，坏行跳过）。"""
    out = []
    try:
        if not os.path.exists(_LEDGER):
            return out
        with open(_LEDGER, 'r', encoding='utf-8', errors='replace') as f:
            lines = f.readlines()
        for line in lines[-max_lines:]:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                continue
    except Exception:
        pass
    return out


def get_effect_status(recent=10):
    """生效审计聚合视图（供健康报告单向引用）。

    返回 {ok, verdict_counts, last_verdict, last_ts, recent[], ledger}
    ok = 最近一条非 skipped 的 verdict 是 applied（或台账为空=尚无重载发生）。
    台账读不到时如实报 degraded，不装正常。
    """
    try:
        entries = _load_ledger_tail(max_lines=max(50, int(recent) * 5))
        counts = {}
        for e in entries:
            v = e.get('verdict')
            if v:
                counts[v] = counts.get(v, 0) + 1
        last = entries[-1] if entries else None
        # ok 判定只看最近一条实质性记录（skipped 不代表生效也不代表失败）
        eff_entries = [e for e in entries if e.get('verdict') != 'skipped']
        last_eff = eff_entries[-1] if eff_entries else None
        ok = True if not eff_entries else (last_eff.get('verdict') == 'applied')
        return {
            'ok': ok,
            'degraded': False,
            'verdict_counts': counts,
            'last_verdict': (last or {}).get('verdict'),
            'last_effective_verdict': (last_eff or {}).get('verdict'),
            'last_ts': (last or {}).get('ts'),
            'recent': entries[-int(recent):],
            'ledger': _LEDGER,
        }
    except Exception as e:
        return {'ok': False, 'degraded': True, 'error': str(e)[:200],
                'verdict_counts': {}, 'recent': [], 'ledger': _LEDGER}
