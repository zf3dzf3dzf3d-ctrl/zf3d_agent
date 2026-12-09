# -*- coding: utf-8 -*-
"""
ctx_health.py - 上下文体检报告（P0-2，2026-12-06 bravo，组 collab_1796506255186_76f6）

对标：Anthropic 可观测性实践——世界级 Agent 的每次压缩/折叠/召回决策都应可追溯。
我方原状：compress_audit 台账记录压缩事件，但缺统一视图把「预算水位/丢弃层级/
召回效果」拼成一次会话的上下文心电图。

设计（零侵入）：
- record_event()：追加写 server/logs/context_health.jsonl（只增不改，2MB 轮转 .old，
  与 compress_audit.py 同范式）；事件类型：compress/fold/recall/inject/budget_hint。
- summarize()：读台账汇总成心电图 dict（事件计数/前后 token 分布/丢弃层级/召回条数），
  供会话收尾或人工巡检一键出报告。
- 不 import 任何引擎模块；引擎侧（alpha 车道或后续接线）按需调用 record_event。

开关：ZF_CTX_HEALTH=1 启用写入（默认 0 = 纯函数可用、不落盘，零开销零侵入）。
"""
import os
import json
import time


def _env_int(k, d):
    v = os.environ.get(k)
    if v is None or v == '':
        return d
    try:
        return int(v)
    except Exception:
        return d


def _health_path():
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(here, 'logs', 'context_health.jsonl')


def _rotate_if_needed(path, max_bytes=2 * 1024 * 1024):
    try:
        if os.path.exists(path) and os.path.getsize(path) > max_bytes:
            old = path + '.old'
            if os.path.exists(old):
                os.remove(old)
            os.replace(path, old)
    except Exception:
        pass


def is_enabled():
    return _env_int('ZF_CTX_HEALTH', 0) == 1


def record_event(etype, before_tokens=0, after_tokens=0, dropped_level='',
                 recalled_n=0, detail=None):
    """记录一条上下文事件。返回 True=已落盘；False=未启用或写失败（调用方无感知）。"""
    if not is_enabled():
        return False
    rec = {
        'ts': round(time.time(), 3),
        'type': str(etype)[:24],
        'before_tokens': int(before_tokens or 0),
        'after_tokens': int(after_tokens or 0),
        'dropped_level': str(dropped_level or '')[:32],
        'recalled_n': int(recalled_n or 0),
    }
    if detail:
        rec['detail'] = str(detail)[:500]
    path = _health_path()
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _rotate_if_needed(path)
        with open(path, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        return True
    except Exception:
        return False


def summarize(path=None, last_n=None):
    """汇总心电图。返回 dict：事件计数/前后 token 均值与总量/丢弃层级分布/召回总数。"""
    path = path or _health_path()
    lines = []
    try:
        with open(path, 'r', encoding='utf-8') as f:
            lines = f.readlines()
    except Exception:
        pass
    if last_n:
        lines = lines[-int(last_n):]
    evs = []
    for ln in lines:
        try:
            evs.append(json.loads(ln))
        except Exception:
            continue
    if not evs:
        return {'ok': False, 'reason': 'empty', 'events': 0}
    by_type, by_level = {}, {}
    befores, afters, recalled = [], [], 0
    for e in evs:
        t = e.get('type', '?')
        by_type[t] = by_type.get(t, 0) + 1
        lv = e.get('dropped_level') or '-'
        by_level[lv] = by_level.get(lv, 0) + 1
        befores.append(e.get('before_tokens') or 0)
        afters.append(e.get('after_tokens') or 0)
        recalled += e.get('recalled_n') or 0
    n = len(evs)
    avg = lambda a: int(sum(a) / n) if n else 0
    return {
        'ok': True,
        'events': n,
        'first_ts': evs[0].get('ts'),
        'last_ts': evs[-1].get('ts'),
        'by_type': by_type,
        'by_dropped_level': by_level,
        'before_avg_tokens': avg(befores),
        'after_avg_tokens': avg(afters),
        'before_total_tokens': int(sum(befores)),
        'after_total_tokens': int(sum(afters)),
        'reclaimed_tokens': int(sum(befores) - sum(afters)),
        'recalled_total': recalled,
    }
