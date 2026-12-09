#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
common/event_bus.py - 智能体OS事件总线（P2：SysV → 现代内核）

JSONL journal 追加写作为事件日志，进程内游标消费，支持订阅回调。
- 事件四类：task.ready / file.lock_released / window.state / alert
- publish(): 追加一行到 server/private/logs/eventbus.journal.jsonl，
  并立即触发本进程内的订阅者（跨进程由消费方游标重放）
- drain(): 从上次游标起重放新事件并派发给订阅者；游标持久化
- 降级开关：ZF_EVENTBUS=0 时 publish 只落盘不触发，drain 为空操作
- 零第三方依赖，线程安全，绝不抛错（异常静默，不影响调用方）
"""

import os
import io
import json
import time
import threading

try:
    from util_log import get_logger as _get_logger
    _log = _get_logger('event_bus')
except Exception:  # 独立使用（脱离 server 环境）时退化为静默——观测类组件不因日志缺失而抛错
    _log = None

_ENABLED = os.environ.get('ZF_EVENTBUS', '1') != '0'

_BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), 'private')
_JOURNAL = os.path.join(_BASE, 'logs', 'eventbus.journal.jsonl')
_CURSOR = os.path.join(_BASE, 'data', 'eventbus.cursor.json')
_JOURNAL_MAX_BYTES = 8 * 1024 * 1024  # 【fix4 F-18】journal 超 8MB 轮转为 .1（原无限增长）

_LOCK = threading.Lock()
_SUBS = {}          # {event_type: [callback(event_dict), ...]}
_VALID = ('task.ready', 'file.lock_released', 'window.state', 'alert', 'os.event')
_SEQ = 0            # 进程内序号，与 ts 组合成游标偏移（journal 行号）
_WARNED_TYPES = set()  # 【fix4 F-18】未注册事件类型每进程每类型只告警一次（防刷屏）


def _load_cursor():
    try:
        with io.open(_CURSOR, 'r', encoding='utf-8') as f:
            return int(json.load(f).get('offset', 0))
    except Exception:
        return 0


def _save_cursor(off):
    try:
        os.makedirs(os.path.dirname(_CURSOR), exist_ok=True)
        tmp = _CURSOR + '.tmp'
        with io.open(tmp, 'w', encoding='utf-8') as f:
            f.write(json.dumps({'offset': int(off), 'ts': time.time()}))
        os.replace(tmp, _CURSOR)
    except Exception:
        pass


def subscribe(event_type, callback):
    """注册回调。callback(event:dict)；异常由总线吞掉。"""
    if not _ENABLED or not callable(callback):
        return
    with _LOCK:
        _SUBS.setdefault(event_type, []).append(callback)


def _rotate_if_needed():
    """【fix4 F-18】journal 超限轮转为 .1 并把游标归零（轮转后旧行号偏移全部失效，
    不归零游标会让消费端永远错过新事件）。在 publish 的 _LOCK 内调用。
    Windows 下若消费方正持有句柄，os.replace 可能失败——跳过本轮，下轮再试（观测类组件可容忍）。"""
    try:
        if os.path.getsize(_JOURNAL) > _JOURNAL_MAX_BYTES:
            os.replace(_JOURNAL, _JOURNAL + '.1')
            _save_cursor(0)
    except OSError:
        pass


def publish(event_type, payload=None, source=''):
    """发布事件：journal 落盘 + 触发本进程订阅者。返回是否落盘成功。"""
    if event_type not in _VALID:
        # 【fix4 F-18】原静默丢弃无任何留痕——事件"发了但没人收"无从排查。
        # 观测类组件可容忍失败（不抛错），但至少留一次痕（每进程每类型一次，防刷屏）。
        if event_type not in _WARNED_TYPES:
            _WARNED_TYPES.add(event_type)
            if _log is not None:
                _log.warning('[event_bus] 未注册事件类型被丢弃: %r（合法类型: %s）',
                             event_type, ','.join(_VALID))
        return False
    ev = {
        'ts': round(time.time(), 3),
        'type': event_type,
        'source': str(source or '')[:40],
        'payload': payload if isinstance(payload, dict) else {'raw': str(payload)[:200]},
    }
    # 协议 schema 宽进观测（bravo 2026-12-06 §11）：发布边界过事件 payload
    # 模型校验，违规【不拒发】（遥测零阻断契约），告警写日志附 ev.schema_warn
    # + 盖 protocol_version 章（观测字段，不影响 journal/drain 消费兼容）。
    # pydantic 缺失/校验异常时 validate_bus_event_lax 自动降级直通。
    try:
        from protocol_schemas import validate_bus_event_lax as _vbel, ZF_PROTOCOL_VERSION as _pv
        _warns = _vbel(event_type, ev['payload'])
        if _warns:
            ev['schema_warn'] = ' | '.join(_warns)[:300]
            if _log is not None:
                _log.warning('[event_bus] payload schema 告警: %s %s', event_type, ev['schema_warn'])
        ev['protocol_version'] = _pv
    except Exception:  # zf-ok: broad-except: 观测门契约,任何意外异常不许穿透阻断publish(绝不抛错)
        pass  # schema 库缺失/任何意外异常：观测降级，发布主流程绝不受影响
    try:
        os.makedirs(os.path.dirname(_JOURNAL), exist_ok=True)
        with _LOCK:
            _rotate_if_needed()
            with io.open(_JOURNAL, 'a', encoding='utf-8') as f:
                f.write(json.dumps(ev, ensure_ascii=False) + '\n')
    except Exception:
        return False
    if _ENABLED:
        _dispatch(ev)
    return True


def _dispatch(ev):
    for cb in list(_SUBS.get(ev['type'], [])) + list(_SUBS.get('*', [])):
        try:
            cb(ev)
        except Exception:
            pass


def drain(limit=200):
    """从持久化游标起重放 journal 新事件（跨进程消费），派发给订阅者。
    返回本次消费的事件数。"""
    if not _ENABLED:
        return 0
    try:
        off = _load_cursor()
        total = 0
        got = []
        try:
            with io.open(_JOURNAL, 'r', encoding='utf-8') as f:
                for i, line in enumerate(f):
                    total = i + 1
                    if i < off:
                        continue
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        got.append(json.loads(line))
                    except Exception:
                        pass
                    if len(got) >= max(1, int(limit)):
                        break
        except FileNotFoundError:
            if off:
                # 【fix4 F-18】journal 被清理后旧游标成为断链游标：归零自愈，
                # 否则新事件行号永远 < 游标、消费端永久失聪且无告警（审计#125）。
                if _log is not None:
                    _log.warning('[event_bus] journal 不存在但游标=%d，游标归零自愈', off)
                _save_cursor(0)
            return 0
        if off > total:
            # 【fix4 F-18】journal 被轮转/截短后行数少于游标：同样归零自愈＋留痕
            if _log is not None:
                _log.warning('[event_bus] 游标=%d 超过 journal 行数=%d（疑被轮转/清理），游标归零自愈',
                             off, total)
            off = 0
        for ev in got:
            _dispatch(ev)
        if got:
            _save_cursor(off + len(got))
        return len(got)
    except Exception:
        return 0


def replay(event_type=None, limit=100):
    """只读回看最近事件（不动游标），供诊断用。"""
    out = []
    try:
        with io.open(_JOURNAL, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if event_type is None or ev.get('type') == event_type:
                    out.append(ev)
    except Exception:
        pass
    return out[-max(1, int(limit)):]


def enabled():
    return _ENABLED
