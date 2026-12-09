# -*- coding: utf-8 -*-
"""
fact_share.py - 多会话 FactCard 共享库（P2 接缝约定#2，2026-12-05 alpha，组 collab_1796465452768_a684）
ZF_FACT_SHARE 开关（默认开）。

对标：LangGraph Store（跨 thread 共享命名空间，put/search 语义）。
设计：
- 统一 FactCard 结构（接缝约定#2 定稿）：{ts, session, run_id, kind, text, tags[]}；
- 落 server/logs/fact_cards.jsonl（只增不改 2MB 轮转）——机器可检索的跨会话事实库；
- write(cards, session=…)：批量写卡；search(keyword, limit)：关键词倒排式轻检索（子串匹配）；
- session_distill 收口时自动把收口结论蒸馏成卡写入（bridge 已接）；
- 全程吞异常降级安全。
"""
import os
import json
import time
import threading

_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'logs', 'fact_cards.jsonl')
_LOG_MAX = 2 * 1024 * 1024
_LOCK = threading.Lock()


def _enabled():
    return os.environ.get('ZF_FACT_SHARE', '1').strip().lower() not in ('0', 'false', 'no', 'off')


def _append(line):
    try:
        with _LOCK:
            if os.path.exists(_LOG) and os.path.getsize(_LOG) > _LOG_MAX:
                old = _LOG + '.old'
                if os.path.exists(old):
                    try:
                        os.remove(old)
                    except Exception:
                        pass
                os.replace(_LOG, old)
            with open(_LOG, 'a', encoding='utf-8') as f:
                f.write(line)
    except Exception:
        pass


def write(cards, session='', run_id=''):
    """批量写事实卡。cards=[str|dict]；dict 需含 text。返回写入条数。"""
    if not _enabled() or not cards:
        return 0
    n = 0
    for c in cards:
        if isinstance(c, str):
            c = {'text': c}
        text = str(c.get('text') or '').strip()
        if not text:
            continue
        rec = {'ts': round(time.time(), 3), 'session': str(session or c.get('session') or '')[:60],
               'run_id': str(run_id or c.get('run_id') or '')[:60],
               'kind': str(c.get('kind') or 'fact')[:20],
               'tags': [str(t)[:20] for t in (c.get('tags') or [])][:8],
               'text': text[:400]}
        _append(json.dumps(rec, ensure_ascii=False) + '\n')
        n += 1
    return n


def search(keyword, limit=20):
    """关键词检索（text/tags/session 子串）。返回 [card]。"""
    kw = str(keyword or '').strip().lower()
    if not kw:
        return []
    try:
        with open(_LOG, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        out = []
        for ln in reversed(lines):  # 新的优先
            try:
                rec = json.loads(ln)
            except Exception:
                continue
            hay = (rec.get('text', '') + ' ' + ' '.join(rec.get('tags', [])) + ' ' + rec.get('session', '')).lower()
            if kw in hay:
                out.append(rec)
                if len(out) >= int(limit):
                    break
        return out
    except Exception:
        return []


def recent(limit=30):
    try:
        with open(_LOG, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        out = []
        for ln in lines[-int(limit):]:
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
        return out
    except Exception:
        return []
