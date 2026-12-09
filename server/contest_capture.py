# -*- coding: utf-8 -*-
"""i大赛分支作答捕获（零新表，2026-11-12）。

chat_pool._emit_with_selfeval 在拦截 result 事件时调用 record()，
按 turn_id 暂存分支作答文本；domain_contest 轮询时用 take() 领取落库。
进程内内存暂存即可（场次轮询秒级进行，无需持久化暂存区）。
"""
import threading
import time

_LOCK = threading.Lock()
_BUF = {}  # turn_id -> {'box':, 'model':, 'text':, 'at':}
_TTL = 600      # 【fix2#141 2026-12-04】未被领取的分支作答 10 分钟过期（正常轮询秒级领取，TTL 足够宽）
_MAX = 50       # 条数上限：未领取条目再多也只留最近 50 条（防对话全文永驻内存）


def record(turn_id, box_id, model, text):
    if not turn_id or not text:
        return
    now = time.time()
    with _LOCK:
        # 【fix2#141】先清扫：TTL 过期 + 超限丢最旧（写入侧自洁，无需后台线程）
        for k in [k for k, v in _BUF.items() if now - v.get('at', 0) > _TTL]:
            del _BUF[k]
        if len(_BUF) >= _MAX:
            for k in sorted(_BUF, key=lambda k: _BUF[k].get('at', 0))[:len(_BUF) - _MAX + 1]:
                del _BUF[k]
        _BUF[str(turn_id)] = {'box': str(box_id or ''), 'model': str(model or ''),
                              'text': str(text), 'at': now}


def take(turn_id):
    """领取并移除（幂等：每 turn 只领一次）。"""
    with _LOCK:
        return _BUF.pop(turn_id, None)
