#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""agent_scheduler - AI 原生调度层（二期攻坚 2026-12-06 bravo，组 collab_1796506375482_1f9f）

把「人话」变「定时任务」：自然语言意图解析（规则式、确定性、零 LLM 依赖）
+ 条件触发判定（file 族，纯 os.stat，零网络零 eval）。

对标真源（alpha 调研道 D 清单）：
- Temporal Schedule：schedule→workflow 桥接（我们 nl→timer 同构）
- Airflow Dataset 条件触发（file_changed 对齐其数据感知触发）
- Inngest event trigger（condition 判定对齐事件门控）

设计约束（alpha 方案审通过 2026-12-06）：
- 纯标准库；条件只读 stat 元数据，安全面干净
- 歧义 fail-closed：解析不出唯一意图 → needs_clarification，绝不瞎猜建任务
- 依赖单向：本库不 import employee_scheduler / schedule（调用方 import 本库）
- 放置 server/ 下：server 进程 sys.path 命中；A 轨 schedule.py 经既有 _SRV_DIR
  尾插路径同样可 import（复用其桥接，不加新路径魔法）。

暴露三件套：
- parse_schedule_text(text) -> {'ok':True,'schedule':{...},'explain':str}
                                | {'ok':False,'needs_clarification':True,'reason':str,'candidates':[...]}
- check_condition(cond, state=None) -> (bool, note, new_state)   # state 由调用方持久化
- build_once_at(day_offset_days, hh, mm) -> 'YYYY-MM-DD HH:MM'   # once 型绝对时刻助手
"""

import os
import re
import sys
import time
from datetime import datetime, timedelta

_WEEKDAY_CN = {'一': 0, '二': 1, '三': 2, '四': 3, '五': 4, '六': 5, '日': 6, '天': 6}
_WEEKDAY_EN = {'mon': 0, 'tue': 1, 'wed': 2, 'thu': 3, 'fri': 4, 'sat': 5, 'sun': 6}

# cron 表达式校验器可选探测（零硬依赖：A 轨 cron_expr.py 在 tools/coding/backend/，
# server 进程 sys.path 通常不含该目录——探测失败置 None，cron 透传分支自动关闭）。
try:
    import cron_expr as _cron_expr_mod
except Exception:
    try:
        _tools_be = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                 'tools', 'coding', 'backend')
        if _tools_be not in sys.path:
            sys.path.append(_tools_be)
        import cron_expr as _cron_expr_mod
    except Exception:
        _cron_expr_mod = None

_TIME_RE = re.compile(r'(\d{1,2}):(\d{2})')
_TIME_CN_RE = re.compile(r'(?:上午|早上|凌晨)?\s*(\d{1,2})\s*点(?:\s*(\d{1,2})\s*分?)?'
                         r'|下午\s*(\d{1,2})\s*点(?:\s*(\d{1,2})\s*分?)?'
                         r'|晚上\s*(\d{1,2})\s*点(?:\s*(\d{1,2})\s*分?)?')

_CANDIDATES = ['每天 HH:MM（如：每天 09:30）', '每周X HH:MM（如：每周一 08:00）',
               '每月N日 HH:MM（如：每月1日 00:00）', '每 N 分钟 / 每 N 小时（如：每 30 分钟）',
               '工作日 HH:MM（如：工作日 09:00）', 'N 分钟后 / N 小时后（如：30 分钟后）',
               '明天/今天 HH:MM（如：明天下午 3 点）', 'cron 表达式（如：*/15 9-17 * * mon-fri）']


def _parse_time(text):
    """从文本提取 (hh, mm)；识别不到返回 None。支持 09:30 / 9点 / 下午3点 / 晚上8点30分。"""
    m = _TIME_RE.search(text)
    if m:
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return hh, mm
    for m in _TIME_CN_RE.finditer(text):
        groups = m.groups()
        # 三支正则：上午支(0,1) / 下午支(2,3) / 晚上支(4,5)
        pairs = [(groups[0], groups[1], 0), (groups[2], groups[3], 12), (groups[4], groups[5], 0)]
        for hh_s, mm_s, plus in pairs:
            if hh_s is None:
                continue
            hh = int(hh_s) % 12 + plus  # 下午3点=15；上午/凌晨9点=9；12点=12
            mm = int(mm_s) if mm_s else 0
            if 0 <= hh <= 23 and 0 <= mm <= 59:
                return hh, mm
    return None


def parse_schedule_text(text):
    """人话 → schedule dict（employee_scheduler._next_due/_is_due 可直接消费的形态）。

    优先级（先具体后模糊）：每月 > 每周 > 每天 > 工作日 > cron > once延时 > once绝对 > interval。
    ok=False 时绝不返回半个 schedule（fail-closed）。
    """
    t = str(text or '').strip()
    if not t:
        return {'ok': False, 'needs_clarification': True,
                'reason': '空文本', 'candidates': _CANDIDATES}
    tm = _parse_time(t)

    m = re.search(r'每月\s*(\d{1,2})\s*[日号]', t)
    if m:
        day = int(m.group(1))
        if 1 <= day <= 31:
            return {'ok': True, 'schedule': {'type': 'monthly', 'day': day,
                                             'time': '%02d:%02d' % (tm or (0, 0))},
                    'explain': '每月 %d 日 %s 触发' % (day, '%02d:%02d' % (tm or (0, 0)))}
        return {'ok': False, 'needs_clarification': True,
                'reason': '每月日期 %d 越界(1~31)' % day, 'candidates': _CANDIDATES}

    m = re.search(r'每周\s*([一二三四五六日天])', t)
    wd_en = None
    if not m:
        men = re.search(r'every\s+(mon|tue|wed|thu|fri|sat|sun)', t, re.IGNORECASE)
        if men:
            wd_en = _WEEKDAY_EN.get(men.group(1).lower())
    if m or wd_en is not None:
        wd = _WEEKDAY_CN.get(m.group(1)) if m else wd_en
        hh, mm = tm or (9, 0)
        return {'ok': True, 'schedule': {'type': 'weekly', 'weekday': wd,
                                         'time': '%02d:%02d' % (hh, mm)},
                'explain': '每周%s %02d:%02d 触发' % ('一二三四五六日'[wd], hh, mm)}

    if re.search(r'每天|每日|every\s*day', t, re.IGNORECASE) and tm:
        hh, mm = tm
        return {'ok': True, 'schedule': {'type': 'daily', 'time': '%02d:%02d' % (hh, mm)},
                'explain': '每天 %02d:%02d 触发' % (hh, mm)}

    if re.search(r'工作日|weekday', t, re.IGNORECASE) and tm:
        hh, mm = tm
        return {'ok': True, 'schedule': {'type': 'cron', 'expr': '%d %d * * mon-fri' % (mm, hh)},
                'explain': '工作日 %02d:%02d 触发（cron）' % (hh, mm)}

    # cron 透传：5 段空白分隔且 validate 通过（复用 A 轨 cron_expr，fail-closed）
    if _cron_expr_mod is not None:
        try:
            v = _cron_expr_mod.validate(t.strip())
            if v and v[0] is True:
                _nxt = _cron_expr_mod.next_run(t.strip())
                return {'ok': True, 'schedule': {'type': 'cron', 'expr': t.strip()},
                        'explain': 'cron 表达式触发（下次 %s）' % time.strftime(
                            '%Y-%m-%d %H:%M', time.localtime(_nxt))}
        except Exception:
            pass

    m = re.search(r'(\d+)\s*分钟(?:之)?后|in\s+(\d+)\s*min', t, re.IGNORECASE)
    if m:
        n = int(m.group(1) or m.group(2))
        if n > 0:
            return {'ok': True, 'schedule': {'type': 'once', 'delay_minutes': n},
                    'explain': '%d 分钟后触发一次' % n}

    m = re.search(r'(\d+)\s*小时(?:之)?后|in\s+(\d+)\s*h(?:our)?', t, re.IGNORECASE)
    if m:
        n = int(m.group(1) or m.group(2))
        if n > 0:
            return {'ok': True, 'schedule': {'type': 'once', 'delay_minutes': n * 60},
                    'explain': '%d 小时后触发一次' % n}

    m = re.search(r'(明天|今天|tomorrow|today)', t, re.IGNORECASE) and tm
    if m:
        hh, mm = tm
        offset = 1 if re.search(r'明天|tomorrow', t, re.IGNORECASE) else 0
        at = build_once_at(offset, hh, mm)
        return {'ok': True, 'schedule': {'type': 'once', 'at': at},
                'explain': '%s %02d:%02d 触发一次' % ('明天' if offset else '今天', hh, mm)}

    m = re.search(r'每\s*(\d+)\s*分钟|every\s+(\d+)\s*min', t, re.IGNORECASE)
    if m:
        n = int(m.group(1) or m.group(2))
        if n >= 1:
            return {'ok': True, 'schedule': {'type': 'interval', 'seconds': n * 60},
                    'explain': '每 %d 分钟触发' % n}

    m = re.search(r'每\s*(\d+)\s*小时|every\s+(\d+)\s*h(?:our)?', t, re.IGNORECASE)
    if m:
        n = int(m.group(1) or m.group(2))
        if n >= 1:
            return {'ok': True, 'schedule': {'type': 'interval', 'seconds': n * 3600},
                    'explain': '每 %d 小时触发' % n}

    return {'ok': False, 'needs_clarification': True,
            'reason': '未识别到明确的时间/频率（解析器规则式 fail-closed，不瞎猜）',
            'candidates': _CANDIDATES}


def build_once_at(day_offset_days, hh, mm):
    """once 型绝对时刻助手：今天/明天 + HH:MM → 'YYYY-MM-DD HH:MM'（本地时区）。"""
    d = datetime.now() + timedelta(days=int(day_offset_days))
    d = d.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
    return d.strftime('%Y-%m-%d %H:%M')


def check_condition(cond, state=None):
    """条件触发判定（file 族 4 型，纯 os.stat，零网络零 eval）。

    cond 形态：{'type': 'file_exists'|'file_not_exists'|'file_changed'|'file_size_gt',
                'path': str, 'threshold': int(字节, 仅 size_gt 用)}
    state：调用方持久化的上一轮条件状态 dict（file_changed 用 last_mtime 基线）。
    返回 (pass_bool, note, new_state)。任何异常/未知类型 → False（fail-closed 不触发）。
    file_changed 语义：首次见到文件（无基线）→ False 且记基线；之后 mtime 变了才 True。
    """
    state = dict(state or {})
    try:
        ctype = str((cond or {}).get('type') or '')
        path = str((cond or {}).get('path') or '')
        if not path:
            return False, 'condition.path 为空', state
        if ctype == 'file_exists':
            return os.path.exists(path), 'file_exists:%s' % path, state
        if ctype == 'file_not_exists':
            return not os.path.exists(path), 'file_not_exists:%s' % path, state
        if ctype == 'file_changed':
            mtime = os.stat(path).st_mtime
            prev = state.get('last_mtime')
            state['last_mtime'] = mtime
            if prev is None:
                return False, '首次记录基线 mtime=%.0f（不触发）' % mtime, state
            changed = abs(mtime - float(prev)) > 1e-6
            return changed, ('mtime 变化 %.0f→%.0f' % (float(prev), mtime) if changed
                             else 'mtime 未变'), state
        if ctype == 'file_size_gt':
            threshold = float((cond or {}).get('threshold') or 0)
            size = os.stat(path).st_size
            return size > threshold, 'size=%d > %s?' % (size, threshold), state
        return False, '未知 condition.type: %s' % ctype, state
    except OSError as e:
        return False, 'stat 失败: %s' % e, state
    except Exception as e:
        return False, 'condition 判定异常: %r' % (e,), state
