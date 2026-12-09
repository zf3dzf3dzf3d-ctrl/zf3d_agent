#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cron_expr - 轻量 cron 表达式解析与下次触发时间预估（纯标准库，零依赖）。

【bravo 2026-12-05 二轮攻坚】Shell 执行与后台任务攻坚·P2 剩余项：
schedule 原来只支持 interval 间隔触发，本模块补齐类 crontab 能力——
5 字段 cron（分 时 日 月 周），支持 * / 步进 , 列表 - 范围 月份英文缩写 星期英文缩写。

设计原则（对标 croniter 但砍掉冷门语法，保核心语义 + 行为级测试覆盖）：
- 支持字段：minute hour day-of-month month day-of-week（顺序固定，空格分隔）
- 每字段支持：`*` | `*/n` 步进 | `a` 单值 | `a-b` 范围 | `a,b,c` 刷列表 | 组合 `a-b/n`
- 月份 1-12 或 jan-dec，星期 0-7（0 和 7 都=周日）或 sun-sat
- 不支持（明确边界，fail-closed 拒绝而非静默退化）：@reboot 等别名、L W # 特殊字符、秒级字段、时区
- fail-closed：非法表达式解析抛 ValueError，schedule start 时拦截，绝不静默退化成 interval

对外接口：
- validate(expr) -> (ok, error)：校验表达式合法性
- next_run(expr, after=None) -> unix 时间戳：after 之后的下一次触发时间
"""

import calendar
import datetime
import time

# 字段定义：(名称, 最小值, 最大值, 别名映射)
_FIELDS = [
    ('minute', 0, 59, None),
    ('hour', 0, 23, None),
    ('dom', 1, 31, None),
    ('month', 1, 12, {'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
                      'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12}),
    # 星期：0 和 7 都是周日（POSIX cron 语义），内部统一归一到 0-6（0=周日）
    ('dow', 0, 7, {'sun': 0, 'mon': 1, 'tue': 2, 'wed': 3, 'thu': 4, 'fri': 5, 'sat': 6}),
]

_MAX_ITER_DAYS = 366 * 4  # next_run 向前探测上限（约 4 年，防死循环）


def _parse_atom(atom, min_v, max_v, aliases):
    """解析单字段的一个原子项（如 `*`、`*/5`、`10`、`9-17`、`mon-fri`），返回值集合。"""
    atom = atom.strip().lower()
    if not atom:
        raise ValueError('空字段原子')
    # 拆步进
    step = 1
    if '/' in atom:
        atom, step_s = atom.split('/', 1)
        try:
            step = int(step_s)
        except ValueError:
            raise ValueError('步进必须为整数: /%s' % step_s)
        if step < 1:
            raise ValueError('步进必须 >= 1: %d' % step)
    # `*` 通配 = 全范围
    if atom == '*':
        return set(range(min_v, max_v + 1, step))
    # 拆范围
    if '-' in atom:
        lo_s, hi_s = atom.split('-', 1)
        lo = aliases.get(lo_s, lo_s)
        hi = aliases.get(hi_s, hi_s)
    else:
        lo_s = hi_s = atom
        lo = hi = aliases.get(atom, atom)
    try:
        lo, hi = int(lo), int(hi)
    except (ValueError, TypeError):
        raise ValueError('非法值: %r' % atom)
    if not (min_v <= lo <= max_v) or not (min_v <= hi <= max_v):
        raise ValueError('值越界 [%d,%d]: %r' % (min_v, max_v, atom))
    if lo > hi:
        raise ValueError('范围起大于止: %r' % (atom,))
    vals = set(range(lo, hi + 1, step))
    return vals


def _parse_field(field_s, idx):
    """解析一个字段（可含逗号列表），返回该字段的合法值集合。"""
    name, min_v, max_v, aliases = _FIELDS[idx]
    vals = set()
    for atom in field_s.split(','):
        if not atom.strip():
            raise ValueError('空列表项: %r' % field_s)
        vals |= _parse_atom(atom, min_v, max_v, aliases or {})
    return vals


def validate(expr):
    """校验 cron 表达式。返回 (ok, error)。ok=True 时 error=None。"""
    try:
        _parse(expr)
        return True, None
    except ValueError as e:
        return False, str(e)


def _parse(expr):
    """解析表达式，返回 (5值集合tuple, dom是否通配, dow是否通配)。非法抛 ValueError。"""
    if not isinstance(expr, str) or not expr.strip():
        raise ValueError('表达式必须为非空字符串')
    parts = expr.strip().split()
    if len(parts) != 5:
        raise ValueError('cron 表达式必须为 5 字段（分 时 日 月 周），收到 %d 段: %r' % (len(parts), expr))
    dom_wild = parts[2].strip() == '*'
    dow_wild = parts[4].strip() == '*'
    return tuple(_parse_field(parts[i], i) for i in range(5)), dom_wild, dow_wild


def next_run(expr, after=None):
    """计算 after（unix 时间戳，默认当前）之后的下一次触发时间，返回 unix 时间戳。
    找不到（4 年内无匹配，如 2月30日）抛 ValueError。

    【vixie cron 标准语义】DOM 与 DOW 的通配/受限判定：
    - 两者都受限 → OR（日或星期任一命中即触发，man 5 crontab）
    - 仅一个受限 → 只看受限的那个（`*` 不是约束）
    """
    sets, dom_wild, dow_wild = _parse(expr)
    minute_set, hour_set, dom_set, month_set, dow_set = sets

    # 星期归一：0/7 -> 0（周日）
    dow_norm = set(0 if d == 7 else d for d in dow_set)

    if after is None:
        after = time.time()
    start = datetime.datetime.fromtimestamp(after) + datetime.timedelta(minutes=1)
    start = start.replace(second=0, microsecond=0)  # 分钟边界对齐
    day = start.replace(hour=0, minute=0, second=0, microsecond=0)

    # 天级外层迭代（≤4年=1461次，毫秒级），命中日再做日内时分展开
    for _ in range(_MAX_ITER_DAYS):
        if day.month in month_set:
            if dom_wild and dow_wild:
                day_ok = True
            elif dom_wild:
                day_ok = weekday_of(day) in dow_norm
            elif dow_wild:
                day_ok = day.day in dom_set
            else:
                day_ok = day.day in dom_set or weekday_of(day) in dow_norm
            if day_ok:
                for cand in (day.replace(hour=h, minute=m)
                             for h in sorted(hour_set) for m in sorted(minute_set)):
                    if cand >= start:
                        return time.mktime(cand.timetuple())
        day += datetime.timedelta(days=1)
    raise ValueError('4 年内未找到触发点（可能是 2月31日 类不可能日期）: %r' % (expr,))


def weekday_of(dt):
    """datetime 的星期（cron 语义 0=周日..6=周六）。"""
    # Python weekday(): 周一=0..周日=6 → 转换为 cron 语义 周日=0..周六=6
    return (dt.weekday() + 1) % 7
