#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
员工定时器调度器（employee_scheduler）
策划案《员工体系-定时器自动干活》P1+P2 实现：
- P1 数据层：private/记忆/员工定时器.json（绑定表：员工name + box_id + task_prompt + schedule + enabled + last_run）
- P2 调度器：daemon 线程，到点把 task_prompt 以 monitor_queue 消息投进员工专属窗（chat_id=box_id）
  —— 复用 /api/monitor/poll 既有消费链路（mixin_static.py:476 按 $.chat_id 过滤），无需 ctx。

锁审计（2026-10-30，遵守排查纪律第4条）：
- _json_lock：模块内私有文件锁，仅本模块读写 timers json 时短暂持有（毫秒级），无重入路径。
- _db_lock（来自 config，全局共享）：仅在 _inject_to_queue 内 with 持有做单条 INSERT+commit，
  不嵌套获取其他锁、不在持锁期间做文件 IO（json 回写在锁外进行）→ 无持锁重入死锁风险。
  调用方（_tick_loop 线程）本身不持有 _db_lock。
"""
import os
import json
import time
import threading
import traceback
from datetime import datetime, timedelta

import sqlite3
import sys
import calendar

from util_log import get_logger

zf_log = get_logger('employee_scheduler')
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TIMERS_PATH = os.path.join(BASE, 'private', '记忆', '员工定时器.json')

_json_lock = threading.RLock()  # fix3#207-续: set_enabled 持锁后调 save_timers(其内再持同锁)，Lock 不可重入会自死锁，换可重入 RLock
_started = False
_stop_event = threading.Event()  # T5a 摘壳：可中断停止（插件 teardown 用）
_thread = None  # T5a 摘壳：线程引用（stop 时 join）

# 最小触发间隔（秒），防雪崩：全部任务最短 interval 下限
MIN_INTERVAL_SECONDS = 60
# 【二期攻坚 2026-12-06 bravo·D6 派发限流】每轮扫描派发上限：整点扎堆时防
# monitor_queue/看板瞬时洪水（对齐 Celery worker_concurrency 语义，env 可覆盖）。
MAX_DISPATCH_PER_TICK = 8
# 【二期攻坚 2026-12-06 bravo·失败钩子链】A 失败→拉起 B 的重试排期延迟（DAG 最小种子）
HOOK_RETRY_DELAY_MS = 30 * 1000
# 最近一轮扫描统计（条件跳过数等，供测试断言；每轮扫描开始时重置）
_last_scan_stats = {'dispatched': 0, 'deferred': 0, 'cond_skipped': 0}


def _now_ms():
    return int(time.time() * 1000)


def _log_injection(timer, inject_len):
    """注入日志（策划案 v3 验收：零操作注入可查）。append-only jsonl。"""
    try:
        log_path = os.path.join(BASE, 'private', '记忆', '员工知识注入日志.jsonl')
        rec = json.dumps({
            'ts': _now_ms(),
            'employee': timer.get('name', ''),
            'inject_len': inject_len,
            'task': str(timer.get('task_prompt') or '')[:100]
        }, ensure_ascii=False)
        with _json_lock:
            with open(log_path, 'a', encoding='utf-8') as f:
                f.write(rec + '\n')
    except Exception:
        traceback.print_exc()


def load_timers():
    """读绑定表（不带锁的裸读，供外部只读查看）"""
    try:
        with open(TIMERS_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data.get('timers', []) if isinstance(data, dict) else data
    except FileNotFoundError:
        return []
    except Exception:
        traceback.print_exc()
        return []


def save_timers(timers):
    """写绑定表（持 _json_lock，原子替换写）"""
    os.makedirs(os.path.dirname(TIMERS_PATH), exist_ok=True)
    with _json_lock:
        tmp = TIMERS_PATH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'timers': timers}, f, ensure_ascii=False, indent=2)
        os.replace(tmp, TIMERS_PATH)


def add_timer(name, box_id, task_prompt, schedule, enabled=True, target=None):
    """新增定时任务。schedule: {'type':'daily','time':'HH:MM'} 或 {'type':'interval','seconds':N}
    【攻坚实施 2026-12-05 bravo】type 全集：once(at)/daily(time)/weekly(weekday,time)/monthly(day,time)/interval(seconds)；
    通用可选：jitter_seconds（错峰，确定性偏移）、miss_policy(auto/skip/always)、grace_seconds（auto 宽限，daily默认3600/monthly默认86400）、
    retry_delay_seconds+max_retries+backoff(exponential/fixed)（失败重试与指数退避）。
    【v45 组化 2026-12-01】target=None=投单窗（旧行为，box_id 生效，既有调用方零破坏）；
    target={'type':'team','team_id':组id}=到点直派协作组任务看板（组化投递，box_id 仅冗余存档）
    ——「全面转向分组智能体」的定时器接驳：无头定时器从『给单窗注入 prompt』升级为『给组派任务』。"""
    # 【fix3#207x 2026-12-05 charlie】load->gai->save closed in _json_lock (save_timers re-entry via RLock)
    with _json_lock:
        timers = load_timers()
        tid = 'et_%d' % _now_ms()
        rec = {
            'id': tid,
            'name': name,           # 员工名（team.json 事实主键）
            'box_id': box_id,       # 投递目标窗 chat_id（target 为组时仅作冗余存档）
            'task_prompt': task_prompt,
            'schedule': schedule,
            'enabled': bool(enabled),
            'last_run': None,
            'last_status': None,
            'fail_count': 0,        # B2 连败计数（成功清零）
            'next_retry_at': 0,     # B2 失败重试时刻 ms
            'created_at': _now_ms(),
        }
        if target is not None:      # 【v45】仅组化投递时才落 target 键，老定时器结构字节级不变
            rec['target'] = target
        timers.append(rec)
        save_timers(timers)
        return tid


def remove_timer(timer_id):
    # 【fix3#207x 2026-12-05 charlie】load->gai->save closed in _json_lock (save_timers re-entry via RLock)
    with _json_lock:
        timers = [t for t in load_timers() if t.get('id') != timer_id]
        save_timers(timers)
        return True


def set_enabled(timer_id, enabled):
    # 【fix2#207 2026-12-04 charlie】读-改-写闭环进锁（原三步独立持锁，中间态可被并发写覆盖）。
    # 【fix3#207-续 2026-12-04】save_timers 内部自己持 _json_lock(L78)，外层此处已持锁 → 必须可重入，故全局锁已改 RLock。
    with _json_lock:
        timers = load_timers()
        hit = False
        for t in timers:
            if t.get('id') == timer_id:
                t['enabled'] = bool(enabled)
                hit = True
        if hit:
            save_timers(timers)
    return hit


# ---------- cron（最小实现：daily HH:MM / interval 秒 / once 一次性 / weekly 周几 + jitter 错峰） ----------

def _apply_jitter(timer, due):
    """jitter 错峰：schedule.jitter_seconds>0 时按 timer id 确定性偏移（同任务同窗偏移稳定，
    不同任务偏移不同 → 整点扎堆错开）。无状态、可重算，不引入随机数持久化。"""
    try:
        js = int(float((timer.get('schedule') or {}).get('jitter_seconds', 0)))
    except (TypeError, ValueError):
        js = 0
    if js <= 0:
        return due
    h = 0
    for ch in str(timer.get('id') or timer.get('name') or '?'):
        h = (h * 131 + ord(ch)) & 0xFFFFFFFF
    return due + (h % js)


def _parse_hhmm(val, default=(9, 0)):
    """解析 'HH:MM' → (hh, mm)；非法回落 default。【攻坚实施 2026-12-05 bravo】"""
    try:
        parts = str(val or '').split(':')
        hh = int(parts[0])
        mm = int(parts[1]) if len(parts) > 1 else 0
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return hh, mm
    except (TypeError, ValueError, IndexError):
        pass
    return default


def _miss_grace_seconds(sch, default_grace=3600):
    """miss_policy 宽限窗（对齐 Quartz misfire / APScheduler misfire_grace_time 语义）：
    - always: 不设上限（错过只要今天没跑就补）→ 返回 None
    - skip:   只认准点附近 120s 窗（错过即跳过，下周期再跑）
    - auto(默认): schedule.grace_seconds，缺省用 default_grace（daily=3600s；monthly 分支传 86400s）"""
    policy = str(sch.get('miss_policy', 'auto') or 'auto').lower()
    if policy == 'always':
        return None
    if policy == 'skip':
        return 120
    try:
        return max(0, int(float(sch.get('grace_seconds', default_grace))))
    except (TypeError, ValueError):
        return default_grace


def _time_window_due(timer, now, default_grace=3600):
    """daily/weekly 共用的当日 HH:MM 窗判定（P0-1/P0-2 修复核心；monthly 传 default_grace=86400 复用）：
    触发条件 = 今天(jitter 偏移后)目标时刻已过 && 今天尚未跑过 && 未超宽限窗。
    jitter 经 _apply_jitter 确定性偏移生效（修复原实现 _is_due 不走 _next_due 致 jitter 失效）。"""
    sch = timer.get('schedule') or {}
    hh, mm = _parse_hhmm(sch.get('time', '09:00'))
    now_dt = datetime.now()
    target = now_dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
    due = _apply_jitter(timer, target.timestamp())
    last = timer.get('last_run')
    today = now_dt.strftime('%Y-%m-%d')
    if last:
        try:
            if datetime.fromtimestamp(last / 1000.0).strftime('%Y-%m-%d') == today:
                return False  # 今天已跑过
        except (TypeError, ValueError, OSError):
            pass
    if now < due:
        return False  # 还没到点
    grace = _miss_grace_seconds(sch, default_grace)
    if grace is not None and (now - due) > grace:
        return False  # 错过太晚 → 放弃本周期（等下周期）
    return True


def _next_due(timer, now):
    """返回该任务下次应触发的 epoch 秒；不合法返回 None"""
    sch = timer.get('schedule') or {}
    stype = sch.get('type')
    if stype == 'daily':
        hh, mm = str(sch.get('time', '09:00')).split(':')[:2]
        d = datetime.now().replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
        due = d.timestamp()
        if due <= now:
            due += 86400
        return _apply_jitter(timer, due)
    if stype == 'interval':
        sec = int(sch.get('seconds', 0))
        if sec < MIN_INTERVAL_SECONDS:
            sec = MIN_INTERVAL_SECONDS
        last = timer.get('last_run')
        base = (last / 1000.0) if last else now
        return base + sec
    if stype == 'once':
        # 一次性：绝对时刻 'at'（YYYY-MM-DD HH:MM）或相对延时 delay_minutes；触发过(last_run)则不再排期
        if timer.get('last_run'):
            return None
        at = str(sch.get('at') or '').strip()
        if at:
            try:
                due = datetime.strptime(at, '%Y-%m-%d %H:%M').timestamp()
            except ValueError:
                return None
        else:
            try:
                due = now + int(float(sch.get('delay_minutes', 0))) * 60
            except (TypeError, ValueError):
                return None
        return _apply_jitter(timer, due)
    if stype == 'weekly':
        # 周几：weekday 0=周一..6=周日（Python weekday 口径），time HH:MM
        try:
            wd = int(sch.get('weekday', 0))
            if not (0 <= wd <= 6):
                return None
        except (TypeError, ValueError):
            return None
        hh, mm = str(sch.get('time', '09:00')).split(':')[:2]
        d = datetime.now().replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
        shift = (wd - d.weekday()) % 7
        due = d.timestamp() + shift * 86400
        if due <= now:
            due += 7 * 86400
        return _apply_jitter(timer, due)
    return None


def _next_possible_due(timer, now):
    """【攻坚实施 2026-12-05 bravo·增量A 混合唤醒】返回「_is_due 下次可能翻 True 的最早时刻」。
    与 _next_due（下次触发预告，永远指向未来）语义不同：
    daily/weekly/monthly = 今天目标时刻（已过但在宽限内时窗判定仍会翻 True 补跑）；
    interval = last_run+seconds；once = 解析时刻。供主循环动态等待，误差从 ≤20s 降到亚秒级。
    无法估算（类型未知/数据非法）→ None（主循环回落 20s 巡检）。"""
    sch = timer.get('schedule') or {}
    stype = sch.get('type')
    try:
        if stype in ('daily', 'weekly', 'monthly'):
            hh, mm = _parse_hhmm(sch.get('time', '09:00'))
            ndt = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
            return ndt.timestamp()
        if stype == 'interval':
            try:
                secs = int(sch.get('seconds', 3600))
            except (TypeError, ValueError):
                return None
            last = timer.get('last_run')
            if last:
                try:
                    return last / 1000.0 + max(1, secs)
                except (TypeError, ValueError):
                    return None
            return now + max(1, secs)
        if stype == 'once':
            at = sch.get('at')
            if at:
                try:
                    return datetime.strptime(str(at), '%Y-%m-%d %H:%M').timestamp()
                except (TypeError, ValueError):
                    return None
    except Exception:
        return None
    return None


def _is_due(timer, now):
    """判断是否到点。用 schedule+last_run 推算，错过窗口（重启）则立即补跑一次。
    once/weekly/jitter（B1 新增）：once 到点且未跑过即触发；
    weekly 同 daily 逻辑再加周几匹配；jitter 用 _next_due 的确定性偏移比对。
    （2026-12-03 charlie 工程卫生修复：删除未使用的可变默认参数 _next_cache={}——
    函数体从未读写该参数，全库仅 2 个调用点均只传 2 参，属死参数+可变默认值隐患）"""

    sch = timer.get('schedule') or {}
    stype = sch.get('type')
    last = timer.get('last_run')
    if stype == 'once':
        return (not last) and _next_due(timer, now) is not None and now >= _next_due(timer, now)
    if stype == 'weekly':
        wd = sch.get('weekday')
        try:
            wd = int(wd)
            if not (0 <= wd <= 6):
                return False
        except (TypeError, ValueError):
            return False
        # 【攻坚实施 2026-12-05 bravo·探针实证修复】周几匹配必须保留（第4刀替换时曾丢失）：
        # 非目标周几永不触发（含补跑——按周粒度补，错过本周等下周）
        if datetime.now().weekday() != wd:
            return False
        # 【攻坚实施 2026-12-05 bravo】字符串相等（宕机跨分钟即全天漏跑）→ 时间窗判定：
        # 今日目标时刻已过 && 今天未跑 && 未超 miss_policy 宽限窗；jitter 由此生效（P0-2）
        return _time_window_due(timer, now)
    if stype == 'daily':
        # 【攻坚实施 2026-12-05 bravo】同上：窗判定替代 cur==want（P0-1 核心修复）
        return _time_window_due(timer, now)
    if stype == 'monthly':
        # 【攻坚实施 2026-12-05 bravo·P0-4】新增 monthly：day=1~31；
        # 目标日超出当月天数时收敛到月末（2月30→2月28/29），避免静默漏跑整月。
        # 月频错过代价大 → default_grace 传 86400（24h 宽限，探针实证 daily 1h 默认会拒掉月频补跑）
        try:
            mday = int(sch.get('day', 1))
        except (TypeError, ValueError):
            return False
        if not (1 <= mday <= 31):
            return False
        now_dt = datetime.now()
        last_day = calendar.monthrange(now_dt.year, now_dt.month)[1]
        if now_dt.day != min(mday, last_day):
            return False  # 非目标日（含月末收敛日）不触发
        return _time_window_due(timer, now, default_grace=86400)
    if stype == 'interval':
        sec = max(int(sch.get('seconds', 0)), MIN_INTERVAL_SECONDS)
        return (not last) or (now - last / 1000.0 >= sec)
    return False


# ---------- 投窗（复用 monitor_queue，锁内短临界区） ----------

def _inject_to_queue(timer):
    """到点触发：向 monitor_queue 插一条消息，员工窗轮询后自动执行。
    锁审计：仅持有 config._db_lock 做单条 INSERT，锁内无 IO/无嵌套锁。
    （2026-10-31 v3 追加：知识检索/注入日志均在持 _db_lock 之前完成；
    _log_injection 内部短持 _json_lock 时调用方未持 _db_lock → 无持锁重入。）"""
    from db import get_db
    from config import _db_lock
    now = _now_ms()
    # 策划案 v3 P1：知识自动检索注入（auto_cap=false 或空命中 → 旧行为）
    inject_len = 0
    try:
        from butler_knowledge import build_inject_message
        from butler_store import get_auto_cap
        timer2 = dict(timer)
        timer2['auto_cap'] = bool(timer2.get('auto_cap', True)) and get_auto_cap(timer2.get('name', ''))
        final_prompt, inject_len = build_inject_message(timer2)
        if inject_len > 0:
            _log_injection(timer2, inject_len)
    except Exception:
        traceback.print_exc()
        final_prompt = str(timer.get('task_prompt') or '')
        inject_len = 0
    msg = '【定时任务·员工%s】%s' % (timer.get('name', ''), final_prompt)
    data = json.dumps({
        'chat_id': timer.get('box_id', ''),
        'message': msg,
        'timestamp': now,
        'status': 'pending'
    }, ensure_ascii=False)
    # 锁审计实测（2026-10-30）：服务器繁忙时 SQLite 文件锁可能被长事务占用，
    # 单次 busy_timeout 不够 → 加重试（3 次 × 3s），失败不抛出到调度线程
    # 【分库修复 2026-11-23】app_data 归 apps 库（SPLIT_DBS.md）。旧写法自建连接连
    # config.DB_PATH（=chat 库）→ no such table，3 次重试全败并熔断停用定时器。
    # 改走 db.get_db()：ATTACH 全分库后裸表名 app_data 自动落 apps 库；连接为线程本地
    # 池化连接，不再自建/自关；失败路径补 rollback，防残留写事务占死池化连接。
    conn = None
    for attempt in range(3):
        try:
            conn = get_db()
            with _db_lock:
                conn.execute(
                    'INSERT INTO app_data (category, key, value, created_at, updated_at) '
                    'VALUES (?, ?, ?, ?, ?)',
                    ('monitor_queue', 'emp_timer_%s_%d' % (timer.get('id'), now), data, now, now))
                conn.commit()
            return True
        except sqlite3.OperationalError:
            if conn is not None:
                try:
                    conn.rollback()
                except Exception:
                    pass
                conn = None
            if attempt == 2:
                raise
            time.sleep(3)


def ensure_employee_window(timer):
    """P3：确保员工专属窗存在。box_id 为空或 sessions 表无此会话时，自动创建【员工】<name> 窗并回写 box_id。
    返回可用 box_id（失败返回原值）。"""
    from config import DB_PATH, _db_lock
    name = str(timer.get('name') or '员工')
    box_id = str(timer.get('box_id') or '').strip()
    exists = False
    conn = None
    try:
        # 【削峰 2026-12-02】busy_timeout 10000→3000：本连接的写虽在 _db_lock 内，
        # 但 busy_timeout 决定"全局锁内 SQLite 层死等"的最坏持锁时长（同 db.py get_db
        # B1 修复同一逻辑），等不到就快速失败走下方 traceback 兜底，不拖死全站写接口。
        conn = sqlite3.connect(DB_PATH, timeout=5)
        conn.execute('PRAGMA busy_timeout=3000')
        if box_id:
            cur = conn.execute('SELECT 1 FROM sessions WHERE id = ?', (box_id,))
            exists = cur.fetchone() is not None
        if not exists:
            # 创建员工专属窗：名称【员工】<name>，幂等（同名窗已存在则直接复用）
            with _db_lock:
                cur = conn.execute("SELECT id FROM sessions WHERE name = ?", ('【员工】' + name,))
                row = cur.fetchone()
                if row:
                    box_id = row[0]
                else:
                    box_id = 'emp_%s_%d' % (name, _now_ms())
                    now_ms = _now_ms()
                    conn.execute('INSERT INTO sessions (id, name, created_at, updated_at) VALUES (?, ?, ?, ?)',
                                 (box_id, '【员工】' + name, now_ms, now_ms))
                    conn.commit()
    except Exception:
        traceback.print_exc()
    finally:
        if conn:
            try:
                conn.close()
            except Exception:
                pass
    if box_id and box_id != timer.get('box_id'):
        timer['box_id'] = box_id  # 同步内存对象（调度循环里 _inject 直接用 dict）
        timers = load_timers()
        for t in timers:
            if t.get('id') == timer.get('id'):
                t['box_id'] = box_id
        save_timers(timers)
    return box_id


def _employee_auto_bind(timer):
    """【v44.3 全员协作师·用户令 2026-12-01 bravo】员工窗自动入组：旧单窗派活路径上，
    把【员工】窗 box_id 绑进协作组（优先 timer.target.team_id，否则取最近活跃组），
    领空余北约音标席 → 窗即获协作师身份（hear 注入+协议头+组内互聊互审）。
    幂等：box_id 已绑在本组某席位（chat_id 相同）则直接复用不重绑。
    无组/满员/任何异常 → 记日志跳过，绝不阻断旧单窗派活主流程。"""
    try:
        try:
            import collab_channel as cc  # 插件已载入时命中同一实例（teams 全局同源）
        except ImportError:
            cc = _load_cc_by_file('collab_channel.py', 'collab_channel')
        tgt = timer.get('target') or {}
        team_id = str(tgt.get('team_id') or '').strip()
        box_id = str(timer.get('box_id') or '').strip()
        if not box_id:
            return
        teams = getattr(cc, 'teams', {}) or {}
        if team_id and team_id not in teams:
            team_id = ''  # 指定组不存在 → 回退最近活跃组
        if not team_id:
            best, best_ts = '', 0.0
            for tid, tt in teams.items():
                ts = 0.0
                for k in ('say_log', 'inject_log', 'note_log', 'user_log', 'l1_log'):
                    for e in (tt.get(k) or []):
                        try:
                            ts = max(ts, float(e.get('ts', 0) or 0))
                        except Exception:
                            pass
                if ts > best_ts:
                    best, best_ts = tid, ts
            team_id = best
        if not team_id or team_id not in teams:
            zf_log.info('[employee_scheduler] 员工窗自动入组跳过（无可用协作组）: %s' % box_id)
            return
        snap = cc.team_snapshot(team_id) or {}
        members = snap.get('members') or {}
        for cn0, mm0 in members.items():
            if str((mm0 or {}).get('chat_id') or '') == box_id:
                return  # 幂等：已在本组
        # 【战役B 修复 2026-12-05 bravo】旧实现 bind_chat_id(空席代号) 必被拒绝
        # （bind 要求成员已存在，collab_channel L2948-2950），此路径从未真正生效。
        # 改走 autobind_chat：幂等查绑 + 领空席 + join_team 建席绑窗，一体正门。
        r = cc.autobind_chat(chat_id=box_id, team_id=team_id)
        if (r or {}).get('ok') and (r or {}).get('bound'):
            zf_log.info('[employee_scheduler] 员工窗自动入组: %s → %s@%s（全员协作师%s）'
                        % (box_id, r.get('codename'), r.get('team_id'),
                           '，已在组' if r.get('already') else ''))
        else:
            zf_log.info('[employee_scheduler] 员工窗自动入组未成: %s → %s（reason=%s）'
                        % (box_id, team_id, (r or {}).get('reason')))
    except Exception:
        traceback.print_exc()


# ---------- v45 组化投递（2026-12-01 alpha）：定时器 → 协作组看板 ----------

def _load_cc_by_file(fname='collab_channel.py', modname='collab_channel'):
    """按文件路径手动加载 route.collab 模块并以普通名注册进 sys.modules
    （目录名带点 route.collab 无法正规 import，只能 spec_from_file_location；
    注册后下次 import 命中同一实例，不重复加载）。"""
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 项目根
    p = os.path.join(root, 'plugins', 'route.collab', fname)
    spec = importlib.util.spec_from_file_location(modname, p)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[modname] = mod
    spec.loader.exec_module(mod)
    return mod


def _cc_board():
    """取 collab_board（内部 import collab_channel 同链）。
    优先命中插件路由已注册的同一模块实例（teams/flag 全局同源——生产中 collab 插件
    先载入 sys.modules，server 主进程与插件共享同一 teams 内存注册表）；
    插件未载入时按文件手动加载（flag 默认关 → 后续 board 派活被 _require_on 拒绝，
    如实失败不产生副作用）。"""
    try:
        import collab_channel  # noqa: F401  命中=插件已载入，保持其注册态
    except ImportError:
        _load_cc_by_file('collab_channel.py', 'collab_channel')
    try:
        import collab_board
        return collab_board
    except ImportError:
        return _load_cc_by_file('collab_board.py', 'collab_board')


def _inject_to_team(timer):
    """【v45 组化】把 task_prompt 直派进协作组任务看板——走 board_add_tasks 的
    created_by_override 免成员校验正门（v42 为协作流输入框开的口，复用同款），
    署名「定时器·<name>」独立前缀，与「用户」署名明确区分（看板 created_by
    可溯源到定时器配置，防伪造审计）。任务进看板即享受全套组纪律：
    claim 领活 → report 交活 → 全员互审全票才打✓ → 落盘不丢。
    组不存在/flag 关/参数非法 → 抛异常（由 _tick_loop 记失败走重试+熔断），绝不静默假成功。"""
    board = _cc_board()
    tgt = timer.get('target') or {}
    team_id = str(tgt.get('team_id') or '').strip()
    if not team_id:
        raise ValueError("timer target.type='team' 但 team_id 为空: %s" % timer.get('id'))
    prompt = str(timer.get('task_prompt') or '').strip()
    title = ('⏰%s' % prompt)[:120] if prompt else '⏰（空任务）'
    board.board_add_tasks(
        team_id, '',
        [{'title': title, 'detail': prompt[:2000]}],
        auto_assign=True,
        created_by_override='定时器·%s' % str(timer.get('name') or '未命名'))


def _dispatch_timer(t):
    """v45 分型投递单一出口：target={'type':'team',...} → 组看板派活；
    其余（None/无 target 键/type 不符）→ 旧单窗路径（ensure_employee_window+monitor_queue）。
    老定时器 JSON 无 target 键 → t.get('target')=None → 旧行为零破坏。"""
    tgt = t.get('target')
    if isinstance(tgt, dict) and str(tgt.get('type') or '') == 'team' \
            and str(tgt.get('team_id') or '').strip():
        _inject_to_team(t)
        return 'team:%s' % str(tgt.get('team_id')).strip()
    t['box_id'] = ensure_employee_window(t)
    _employee_auto_bind(t)  # 【v44.3 全员协作师】员工窗自动入组领协作师身份（失败不阻断派活）
    _inject_to_queue(t)
    return 'win:%s' % t.get('box_id')


def _mark_run(timer_id, ok, note=''):
    """回写 last_run（持 _json_lock 闭环）。
    B2：fail_count 连败数；失败按 retry_delay_seconds 排 next_retry_at；达 max_retries 熔断停用。
    【攻坚实施 2026-12-05 bravo·P1】新增：
    a) 指数退避：第 fc 连败延迟 = delay * 2^(fc-1)，上限 24h（schedule.backoff='fixed' 回退固定间隔旧行为）
    b) 执行历史流水：每次触发结果 append 到 private/记忆/员工定时器执行日志.jsonl
       （append-only，修复原「last_run 单条覆盖无历史」短板 P1-5；5MB 自动轮转防膨胀）"""
    # 【fix3#207x 2026-12-05 charlie】load->gai->save closed in _json_lock (save_timers re-entry via RLock)
    exec_recs = []  # 锁外落流水，收集在锁内、IO 在锁外（锁审计纪律：锁内不做文件 IO）
    hook_fires = []  # 【二期 bravo】锁内收集、锁外执行（防外层 save 覆盖钩子排期——丢失更新实证 T7）
    with _json_lock:
        timers = load_timers()
        for t in timers:
            if t.get('id') == timer_id:
                t['last_run'] = _now_ms()
                t['last_status'] = 'ok' if ok else ('fail: ' + str(note)[:200])
                if ok:
                    t['fail_count'] = 0
                    t['next_retry_at'] = 0
                else:
                    try:
                        fc = int(t.get('fail_count') or 0) + 1
                    except (TypeError, ValueError):
                        fc = 1
                    t['fail_count'] = fc
                    sch = t.get('schedule') or {}
                    try:
                        max_r = max(1, int(sch.get('max_retries', 3)))
                    except (TypeError, ValueError):
                        max_r = 3
                    try:
                        delay = int(float(sch.get('retry_delay_seconds', 300)))
                    except (TypeError, ValueError):
                        delay = 300
                    # 【攻坚实施 2026-12-05 bravo·P1-a】指数退避（对齐 Celery retry_backoff 语义）
                    if str(sch.get('backoff', 'exponential')).lower() != 'fixed':
                        delay = min(delay * (2 ** max(0, fc - 1)), 86400)
                    delay = max(delay, MIN_INTERVAL_SECONDS)
                    if fc >= max_r:
                        t['enabled'] = False  # 熔断停用，防持续失败雪崩
                        t['next_retry_at'] = 0  # 熔断即撤销重试排期，数据不留脏账
                        t['last_status'] = 'fail熔断(连败%d次已停用): %s' % (fc, str(note)[:150])
                    else:
                        t['next_retry_at'] = _now_ms() + delay * 1000
                    # 【二期攻坚 2026-12-06 bravo·失败钩子链】A 失败→拉起钩子目标 B
                    # （DAG 最小种子：置 B 的 next_retry_at=+30s，复用既有重试通道；
                    # 钩子在重试耗尽熔断时也触发——自愈最后一搏）。钩子触发不递归
                    # _mark_run，只排期，B 自己跑完成败走正常闭环。
                    # 【T7 丢失更新修复】此处只收集 hook_fires，锁外统一执行——
                    # 若在锁内直接 _persist_timer_field，其 save 会立即被本函数
                    # L657 外层 save_timers(旧快照) 覆盖回 0（实测复现）。
                    _hooks = (t.get('hooks') or {})
                    _fid = _hooks.get('on_failure', {}).get('retry_timer_id') if isinstance(_hooks, dict) else None
                    if _fid is not None:
                        try:
                            hook_fires.append((int(_fid), 'hook:%s' % t.get('name')))
                        except (TypeError, ValueError):
                            pass
                exec_recs.append({
                    'ts': _now_ms(), 'timer_id': t.get('id'), 'name': t.get('name'),
                    'ok': bool(ok), 'note': str(note)[:200],
                    'fail_count': t.get('fail_count', 0), 'enabled': t.get('enabled', True),
                    'last_status': t.get('last_status', '')
                })
        save_timers(timers)
    # 【二期 bravo·钩子锁外执行】外层 save 之后（快照已落盘），钩子排期不再被覆盖
    for _fid, _hname in hook_fires:
        _persist_timer_field(_fid, next_retry_at=_now_ms() + HOOK_RETRY_DELAY_MS)
        exec_recs.append({
            'ts': _now_ms(), 'timer_id': _fid, 'name': _hname,
            'ok': True, 'note': 'on_failure 钩子已排期 +30s',
            'fail_count': 0, 'enabled': True, 'last_status': 'hook_scheduled'
        })
        zf_log.info('[员工定时器][钩子] %s 失败→拉起 timer %s (+30s)' % (_hname, _fid))
    if exec_recs:
        _append_exec_log(exec_recs)


def _append_exec_log(recs):
    """【攻坚实施 2026-12-05 bravo·P1-b】执行历史流水落盘（append-only jsonl + 5MB 轮转）。
    失败仅告警不抛出——流水属观测数据，不得反向阻断调度主流程。"""
    try:
        path = os.path.join(BASE, 'private', '记忆', '员工定时器执行日志.jsonl')
        try:
            if os.path.getsize(path) > 5 * 1024 * 1024:
                with open(path, 'r', encoding='utf-8') as f:
                    lines = f.readlines()
                keep = lines[-max(1, len(lines) // 2):]  # 轮转保留后半
                with open(path, 'w', encoding='utf-8') as f:
                    f.writelines(keep)
        except OSError:
            pass  # 首次不存在/读失败均放行，直接 append
        with open(path, 'a', encoding='utf-8') as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False) + '\n')
    except Exception:
        zf_log.warning('[员工定时器] 执行流水落盘失败（不影响调度主流程）')


# ---------- 主循环 ----------

def _persist_timer_field(timer_id, **fields):
    """【攻坚实施 2026-12-05 bravo】按 id 精确回写若干字段并落盘（主循环重试清零等用）。
    持 _json_lock 闭环 load->gai->save（RLock 可重入，同 _mark_run 先例）。"""
    with _json_lock:
        timers = load_timers()
        hit = False
        for t in timers:
            if t.get('id') == timer_id:
                t.update(fields)
                hit = True
                break
        if hit:
            save_timers(timers)
    return hit



def _dispatch_cap():
    """【二期攻坚 2026-12-06 bravo·D6】每轮派发上限（env ZF_EMP_MAX_DISPATCH 可覆盖，下限 1）。"""
    try:
        return max(1, int(os.environ.get('ZF_EMP_MAX_DISPATCH', MAX_DISPATCH_PER_TICK)))
    except (TypeError, ValueError):
        return MAX_DISPATCH_PER_TICK


def _scan_once(now, cap=None):
    """【二期攻坚 2026-12-06 bravo·D6】单轮扫描：到期派发 + 失败重试，带每轮派发上限。

    原实现同一轮内所有到期任务无上限逐个派发（20s 一轮，整点扎堆时 monitor_queue/
    看板瞬时洪水）。现每轮最多派发 _dispatch_cap() 个；超限任务跳过派发且不动
    last_run/next_retry_at（保持 due 语义），下一轮自然续派，绝不丢任务
    （once 型顺延安全：不标 last_run 就持续 due）。
    计数口径：尝试派发即计数（成败均占额度，防失败重派风暴）。
    返回 (dispatched, deferred) 供测试断言与限流日志。
    （原 _tick_loop 内联逻辑原样迁入，行为零破坏，仅加 cap 闸。）
    """
    if cap is None:
        cap = _dispatch_cap()
    dispatched = 0
    deferred = 0
    _last_scan_stats.update(dispatched=0, deferred=0, cond_skipped=0)
    for t in load_timers():
        if _stop_event.is_set():
            break
        if not t.get('enabled'):
            continue
        # B2：失败重试——到 next_retry_at 时刻重试触发（不等下个正常周期）
        nretry = t.get('next_retry_at') or 0
        if nretry and now >= nretry / 1000.0:
            if dispatched >= cap:
                deferred += 1
                continue  # 限流顺延：不清零 next_retry_at，重试排期原样保留
            t['next_retry_at'] = 0  # 只重试一次，成败均由 _mark_run 重新裁决
            # 【攻坚实施 2026-12-05 bravo】清零必须落盘：原实现只改内存快照，若
            # _dispatch/_mark_run 中途抛异常（如 board_add_tasks 网络错），下轮扫描
            # 磁盘上 next_retry_at 仍到期 → 同一任务每 20s 无限重派（重试风暴）。
            _persist_timer_field(t['id'], next_retry_at=0)
            if not _is_due(t, now):
                dispatched += 1  # 尝试即计数
                try:
                    _dst = _dispatch_timer(t)  # v45 分型投递：组→看板 / 单窗→monitor_queue
                    _mark_run(t['id'], True)
                    zf_log.info('[员工定时器][重试] 已触发 %s -> %s' % (t.get('name'), _dst))
                except Exception as e:
                    _mark_run(t['id'], False, e)
            continue
        if _is_due(t, now):
            # 【二期攻坚 2026-12-06 bravo·条件触发】时间到期后追加条件门禁（file 族，
            # agent_scheduler.check_condition 纯 os.stat 判定；条件不满足=本轮跳过，
            # 不消耗宽限、不标 last_run，下轮时间仍到期自然重判——对齐 Airflow
            # Dataset 数据感知触发语义）。条件持久化状态存 timer['condition_state']
            # （file_changed 需要 mtime 基线跨轮记忆）。
            _cond = (t.get('schedule') or {}).get('condition')
            if _cond:
                try:
                    import agent_scheduler as _ags
                except Exception:
                    _ags = None
                if _ags is None:
                    _last_scan_stats['cond_skipped'] += 1
                    deferred += 1
                    continue  # 判定库缺失 fail-closed：本轮不派发（保持 due，下轮重试）
                try:
                    _cpass, _cnote, _cstate = _ags.check_condition(_cond, t.get('condition_state'))
                except Exception as _ce:
                    _cpass, _cnote, _cstate = False, 'condition 异常: %r' % (_ce,), t.get('condition_state')
                # 回写条件基线（无论过否，file_changed 基线必须滚动）
                _persist_timer_field(t['id'], condition_state=_cstate)
                if not _cpass:
                    _last_scan_stats['cond_skipped'] += 1
                    deferred += 1
                    zf_log.info('[员工定时器][条件] %s 未满足本轮跳过: %s' % (t.get('name'), _cnote))
                    continue
            if dispatched >= cap:
                deferred += 1
                continue  # 限流顺延：不标 last_run，保持 due，下轮续派
            dispatched += 1  # 尝试即计数
            try:
                _dst = _dispatch_timer(t)
                _mark_run(t['id'], True)
                zf_log.info('[员工定时器] 已触发 %s -> %s' % (t.get('name'), _dst))
            except Exception as e:
                _mark_run(t['id'], False, e)
                traceback.print_exc()
            time.sleep(0.2)  # 任务间微小间隔，防同刻批量插入
    return dispatched, deferred


def _tick_loop():
    while not _stop_event.is_set():  # T5a 摘壳：可中断（stop 后本轮尾 sleep 可打断）
        try:
            # 【kernel 接线·alpha 2026-12-06】调度线程心跳：内核等待图卡死探查数据源，
            # 线程假死超 ZF_KERNEL_STUCK_S（默认1800s）即被 deadlock_scan.stuck 捕获。
            # best-effort：内核关闭/异常零行为变化。
            try:
                import task_kernel as _tk
                if _tk.kernel_enabled():
                    _tk.wf_heartbeat('employee_scheduler:tick')
            except Exception:
                pass
            _disp, _def = _scan_once(time.time())
            if _def:
                zf_log.info('[员工定时器][限流] 本轮派发 %d 个、顺延 %d 个（每轮上限 %d，下轮续派）'
                            % (_disp, _def, _dispatch_cap()))
        except Exception:
            traceback.print_exc()
        # T5a 摘壳：扫描周期 20s 改可中断 wait（stop 后 0~20s 内退出，不必睡满）
        # 【攻坚实施 2026-12-05 bravo·增量A 混合唤醒】固定 20s 扫描 → 动态等待：
        # 计算所有启用任务最近到期时刻，min(20, 距最近到期) 内可被 stop/set_enabled 打断，
        # 到点误差从 ≤20s 降到亚秒级（对齐 alpha 方案增量A：Event.wait 动态超时）。
        # 无任务或很空闲时仍按 20s 巡检（防时钟跳变/外部改文件后状态陈旧）。
        try:
            now2 = time.time()
            _min_wait = 20.0
            for t2 in load_timers():
                if not t2.get('enabled'):
                    continue
                _nd = _next_possible_due(t2, now2)
                if _nd is None:
                    continue
                _w = max(0.0, _nd - now2)
                if _w < _min_wait:
                    _min_wait = _w
            _min_wait = max(0.05, min(20.0, _min_wait))
        except Exception:
            _min_wait = 20.0
        if _stop_event.wait(_min_wait):
            break


def start():
    """启动调度线程（幂等）。由 db.init_db() 末尾或 schedule.employee 插件调用。"""
    global _started, _thread
    if _started:
        return
    _started = True
    _stop_event.clear()
    _thread = threading.Thread(target=_tick_loop, daemon=True, name='employee_scheduler')
    _thread.start()
    n = len([t for t in load_timers() if t.get('enabled')])
    zf_log.info('[员工定时器] 调度器已启动，启用任务数: %d' % n)


def stop(timeout=5):
    """T5a 摘壳新增：可中断停止（插件 teardown 用）。置位 Event + join。
    返回 True=线程已确认退出；False=超时（daemon 兜底，进程存活期内不再派发）。
    start() 幂等锁同步复位，stop 后允许再次 start（插件 disable→enable 往返）。"""
    global _started, _thread
    if not _started:
        return True
    _stop_event.set()
    th = _thread
    ok = True
    if th is not None and th.is_alive():
        th.join(timeout)  # join 无返回值，用 is_alive 判定
        if th.is_alive():
            ok = False
            zf_log.warning('[员工定时器] stop 超时(%.0fs)，daemon 线程留待进程退出' % timeout)
        else:
            zf_log.info('[员工定时器] 调度线程已停止')
    else:
        zf_log.info('[员工定时器] 调度线程已停止（无存活线程）')
    _started = False
    _thread = None
    _stop_event.clear()
    return ok


if __name__ == '__main__':
    # 手动测试：python employee_scheduler.py --test
    start()
    time.sleep(60)
