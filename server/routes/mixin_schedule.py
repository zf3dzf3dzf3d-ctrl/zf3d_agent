# -*- coding: utf-8 -*-
"""Mixin: 后台任务监控（/api/schedule）—— 无限桌面监控卡数据源。

只读端点，直接读 tools/coding/backend/schedule.py 的进程内 _tasks（同进程，无需 IPC）。
GET /api/schedule?action=list              所有任务摘要（含 last_output）
GET /api/schedule?action=status&name=X     单任务详情

安全红线：本端点只读，不接受新建/停止等写操作（写操作仍走对话内 schedule 工具）。
"""
import re

_CTRL_RE = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f]')


class MixinSchedule:
    # ===== GET /api/schedule?action=list|status =====
    def _handle_schedule_get(self, query):
        from urllib.parse import parse_qs
        qs = parse_qs(query or '')
        action = (qs.get('action') or ['list'])[0]

        try:
            from tools.coding.backend import schedule as sched
        except Exception as e:
            self._send_json({'ok': False, 'error': 'schedule 模块不可用: %s' % e})
            return

        try:
            if action == 'list':
                with sched._tasks_lock:
                    tasks = []
                    for task in sched._tasks.values():
                        item = sched._task_summary(task, include_output=True)
                        # 去控制字符，防 JSON/前端渲染异常
                        if item.get('last_output'):
                            item['last_output'] = _CTRL_RE.sub('', item['last_output'])[:4000]
                        item.pop('process', None)
                        tasks.append(item)
                tasks.sort(key=lambda t: (not t['running'], t['name']))
                self._send_json({'ok': True, 'tasks': tasks,
                                 'max_active_tasks': sched.MAX_ACTIVE_TASKS})
                return

            # ===== 【alpha 2026-12-05 定时调度攻坚 P1-5】轨道 B 员工定时器只读视图 =====
            # GET /api/schedule?action=employee → 员工定时器摘要列表（与 A 轨 list 同源只读红线）
            if action == 'employee':
                try:
                    from employee_scheduler import load_timers, _next_due
                except ImportError as e:
                    self._send_json({'ok': False, 'error': 'employee_scheduler 模块不可用: %s' % e})
                    return
                import time as _t
                _now = _t.time()
                timers = []
                for t in load_timers():
                    sch = t.get('schedule') or {}
                    try:
                        _nd = _next_due(t, _now)
                        next_due = _t.strftime('%Y-%m-%d %H:%M:%S', _t.localtime(_nd)) if _nd else None
                    except (ValueError, KeyError, TypeError, OverflowError):
                        next_due = None
                    timers.append({
                        'id': t.get('id'),
                        'name': t.get('name'),
                        'enabled': bool(t.get('enabled')),
                        'schedule_type': sch.get('type'),
                        'schedule': sch,
                        'last_run': t.get('last_run'),
                        'last_status': (t.get('last_status') or '')[:200],
                        'fail_count': int(t.get('fail_count') or 0),
                        'next_retry_at': t.get('next_retry_at') or None,
                        'next_due': next_due,
                        'has_target_team': bool(isinstance(t.get('target'), dict)
                                                and str((t.get('target') or {}).get('type')) == 'team'),
                    })
                timers.sort(key=lambda x: (not x['enabled'], str(x['name'])))
                self._send_json({'ok': True, 'track': 'B', 'timers': timers,
                                 'count': len(timers)})
                return

            if action == 'status':
                name = (qs.get('name') or [''])[0].strip()
                if not name:
                    self._send_json({'ok': False, 'error': '需要 name 参数'})
                    return
                with sched._tasks_lock:
                    task = sched._tasks.get(name)
                    if task is None:
                        self._send_json({'ok': False, 'error': '任务不存在: %s' % name})
                        return
                    result = sched._task_summary(task, include_output=True)
                    if result.get('last_output'):
                        result['last_output'] = _CTRL_RE.sub('', result['last_output'])[:8000]
                self._send_json({'ok': True, **result})
                return

            self._send_json({'ok': False, 'error': '未知 action: %s' % action})
        except Exception as e:
            self._send_json({'ok': False, 'error': str(e)})
