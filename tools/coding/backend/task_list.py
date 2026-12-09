#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
task_list - 任务清单工具
迁移自 handler_tools_tasks.py（TaskListMixin），改为 handle(body, ctx) 接口。
"""

import json
import time


TOOL_NAME = 'task_list'

# 【统一工具元数据】范式首例（alpha 2026-12-06）：schema 见 server/tool_registry_meta.py
TOOL_META = {
    'capability': ['meta', 'db'],           # 触达：任务系统+SQLite
    'risk': 'low',                          # 项目内写，自动快照可回滚
    'rw': 'rw',                             # create/update 写、show 读
    'idempotent': False,                    # create 重复调用会产生多条清单
    'scope': 'private/db 任务清单表',        # 读写范围（人读）
}


def _normalize_task_list(task_list):
    if not isinstance(task_list, dict):
        return None
    tasks = task_list.get('tasks')
    if not isinstance(tasks, list):
        return None
    normalized_tasks = []
    for index, task in enumerate(tasks, 1):
        if not isinstance(task, dict):
            continue
        item = dict(task)
        item.setdefault('id', index)
        item.setdefault('title', '')
        item.setdefault('status', 'pending')
        if item.get('status') not in ('pending', 'in_progress', 'completed', 'skipped'):
            item['status'] = 'pending'
        normalized_tasks.append(item)
    normalized = dict(task_list)
    normalized['tasks'] = normalized_tasks
    normalized.setdefault('id', '')
    normalized.setdefault('title', '未命名任务清单')
    normalized.setdefault('rev', 0)  # 【L8 乐观锁版本戳 alpha 2026-12-06】旧格式清单补 0
    return normalized


def handle(body, ctx):
    action = body.get('action', 'show')
    tl_id = body.get('id', '')
    # chat_id 缺失时降级到 'default' 命名空间，避免 400 打断 Agent 循环
    chat_id = str(body.get('chat_id') or body.get('_chat_id') or '').strip() or 'default'

    def _belongs_to_chat(task_list):
        return str(task_list.get('chat_id')) == chat_id

    # update/add 未传 id 时：自动定位当前对话最新的清单
    if not tl_id and action in ('update', 'add'):
        try:
            conn = ctx.get_db()
            cur = conn.cursor()
            cur.execute('SELECT key, value FROM app_data WHERE category=? ORDER BY updated_at DESC',
                        ('task_list',))
            row = None
            for candidate in cur.fetchall():
                try:
                    candidate_list = _normalize_task_list(json.loads(candidate['value']))
                    if candidate_list and _belongs_to_chat(candidate_list):
                        row = candidate
                        break
                except Exception:
                    continue
            conn.close()
            if row:
                tl_id = row['key']
        except Exception:
            tl_id = ''

    # ===== create =====
    if action == 'create':
        title = body.get('title', '')
        tasks = body.get('tasks', [])
        if not title:
            ctx.send_error('缺少 title 参数')
            return
        if not isinstance(tasks, list):
            ctx.send_error('tasks 必须是数组')
            return
        normalized_tasks = []
        for i, task in enumerate(tasks, 1):
            if isinstance(task, str):
                task = {'title': task}
            if not isinstance(task, dict):
                continue
            normalized_tasks.append({
                'id': task.get('id', i),
                'title': str(task.get('title', '')),
                'status': task.get('status', 'pending'),
                'detail': str(task.get('detail', '')),
            })
        tl_id = 'tl_' + str(int(time.time() * 1000))
        task_list = {'id': tl_id, 'title': title, 'tasks': normalized_tasks, 'chat_id': chat_id,
                     'rev': 1}  # 【L8 乐观锁版本戳 alpha 2026-12-06】每次写回 rev+1，写前校验
        # 任务开始前自动快照（旁路，失败静默）
        # 【2026-11-22 修复】原 `from tools.coding.backend import _snapshot` 指向不存在的
        # 模块，ImportError 被 except 吞掉，开工快照从未执行过。
        # 【2026-11-22 复审收紧】与 _start_impl 同口径：优先只收编本对话 pending 清单内
        # 文件（混合提交+回退=历轮"改完被回滚"土壤），失败回退全量。⚠ 只提交、不调
        # self_check._start_impl——后者按 chatId 覆盖注册表起点，会截断当前对话
        # 进行中的 start..end 验收窗口。
        snapshot_info = ''
        try:
            from tools.coding.backend import self_check as _sc
            _proj = getattr(ctx, 'project_dir', None) or _sc._BASE
            _msg = _sc._start_message('task_list create: ' + title)
            _h = None
            if _sc._SNAPSHOT_SELECTIVE:
                _own = _sc._pending_peek(_proj, chat_id)
                if _own:
                    _head0 = _sc._head_short(_proj)
                    _h = _sc._commit_selective(_proj, _msg, _own)
                    if _h and _head0 and _h == _head0:
                        pass   # nothing-to-commit：HEAD 未动，无需也不可 amend
                    elif _h:
                        _h = _sc._amend_msg_to_actual(_proj, _h, _msg)  # 【2026-11-24 收口修复】传 orig_msg 保留归因头，审核员实测 b5cbdf00 被抹实锤
            if not _h:
                _h = _sc._commit_with_heal(_proj, _msg)
                if _h:
                    _h = _sc._amend_msg_to_actual(_proj, _h, _msg)  # 【2026-11-24 收口修复】同上，保留归因头
            if _h:
                snapshot_info = '；开工快照 ' + _h
        except Exception:
            pass
        with ctx.db_lock:
            conn = ctx.get_db()
            conn.execute('INSERT OR REPLACE INTO app_data (category, key, value) VALUES (?, ?, ?)',
                         ('task_list', tl_id, json.dumps(task_list, ensure_ascii=False)))
            conn.commit()
            conn.close()
        ctx.send_json({
            'ok': True, 'tool': 'task_list', 'action': 'create',
            'id': tl_id, 'list': task_list,
            'message': '已创建任务清单：' + title + snapshot_info
        })
        return

    # ===== show =====
    if action == 'show':
        with ctx.db_lock:
            conn = ctx.get_db()
            cur = conn.cursor()
            if tl_id:
                cur.execute('SELECT value FROM app_data WHERE category=? AND key=?',
                            ('task_list', tl_id))
                row = cur.fetchone()
                if row:
                    tl_data = _normalize_task_list(json.loads(row['value']))
                    if tl_data and _belongs_to_chat(tl_data):
                        lists = [tl_data]
                    else:
                        lists = []
                else:
                    lists = []
            else:
                cur.execute('SELECT value FROM app_data WHERE category=? ORDER BY updated_at DESC',
                            ('task_list',))
                rows = cur.fetchall()
                lists = []
                for row in rows:
                    try:
                        task_list = _normalize_task_list(json.loads(row['value']))
                    except Exception:
                        continue
                    # 任务清单以自身 chat_id 作为归属依据。画布节点可能尚未
                    # 持久化或使用不同的存储生命周期，不应阻断任务面板读取。
                    if not task_list or not _belongs_to_chat(task_list):
                        continue
                    lists.append(task_list)
            conn.close()

        status_icons = {'pending': '☐', 'in_progress': '⟳️', 'completed': '✅', 'skipped': '⏭️'}
        if not lists:
            msg = '📋 暂无任务清单'
        elif tl_id:
            tl = lists[0]
            total = len(tl['tasks'])
            completed = sum(1 for t in tl['tasks'] if t['status'] == 'completed')
            skipped = sum(1 for t in tl['tasks'] if t['status'] == 'skipped')
            in_progress = sum(1 for t in tl['tasks'] if t['status'] == 'in_progress')
            pending = total - completed - skipped - in_progress
            task_lines = []
            for t in tl['tasks']:
                icon = status_icons.get(t['status'], '☐')
                line = '  ' + str(t['id']) + '. ' + icon + ' ' + t['title']
                if t.get('detail'):
                    line += ' -> ' + t['detail']
                task_lines.append(line)
            progress_pct = int(completed / total * 100) if total > 0 else 0
            msg = '📋 任务清单「' + tl['title'] + '」\n'
            msg += ('进度: ' + str(completed) + '/' + str(total) + ' 完成 (' + str(progress_pct)
                    + '%) | ⏭️' + str(skipped) + ' 跳过 | ⟳️' + str(in_progress)
                    + ' 进行中 | ☐' + str(pending) + ' 待处理\n')
            msg += '\n'.join(task_lines)
        else:
            lines = []
            for tl in lists:
                total = len(tl['tasks'])
                completed = sum(1 for t in tl['tasks'] if t['status'] == 'completed')
                pct = int(completed / total * 100) if total > 0 else 0
                lines.append('  - [' + tl['id'] + '] ' + tl['title'] + ' ('
                             + str(completed) + '/' + str(total) + ' ' + str(pct) + '%)')
            msg = '📋 共 ' + str(len(lists)) + ' 个任务清单:\n' + '\n'.join(lines)
        ctx.send_json({'ok': True, 'tool': 'task_list', 'action': 'show',
                        'lists': lists, 'message': msg})
        return

    # ===== update =====
    # 【2026-12-05 降步数改造】支持 task_ids 数组批量更新：一次调用标多个任务状态，
    # 消除「5步任务=10次纯状态维护调用」的步数膨胀（用户反馈35→50-60步的主因之一）。
    # 兼容旧 task_id 单个传法；task_ids 优先。
    if action == 'update':
        task_id = body.get('task_id')
        task_ids = body.get('task_ids')
        status = body.get('status', '')
        detail = body.get('detail', '')
        if not tl_id:
            ctx.send_error('缺少 id 参数')
            return
        if task_ids is None and task_id is None:
            ctx.send_error('缺少 task_id 或 task_ids 参数')
            return
        if not isinstance(task_ids, list):
            task_ids = [task_id] if task_id is not None else []
        id_set = set()
        for tid in task_ids:
            try:
                id_set.add(int(tid))
            except (TypeError, ValueError):
                continue
        if not id_set:
            ctx.send_error('task_ids/task_id 无有效任务序号')
            return
        if status not in ('pending', 'in_progress', 'completed', 'skipped'):
            ctx.send_error('无效 status')
            return
        # 【L8 乐观并发保护 alpha 2026-12-06】调用方可传 rev（来自上次 show/update 返回的
        # list.rev）做乐观校验：不匹配说明清单已被其他端（另一对话/UI 面板）修改过，
        # 本地视图过期，拒绝写入并回传最新数据，让调用方重读后重试（防语义级丢失更新）。
        expected_rev = body.get('rev')
        if expected_rev is not None:
            try:
                expected_rev = int(expected_rev)
            except (TypeError, ValueError):
                expected_rev = None
        with ctx.db_lock:
            conn = ctx.get_db()
            cur = conn.cursor()
            cur.execute('SELECT value FROM app_data WHERE category=? AND key=?',
                        ('task_list', tl_id))
            row = cur.fetchone()
            if not row:
                conn.close()
                ctx.send_error('任务清单 ' + tl_id + ' 不存在')
                return
            tl_data = _normalize_task_list(json.loads(row['value']))
            if not tl_data or not _belongs_to_chat(tl_data):
                conn.close()
                ctx.send_error('任务清单不属于当前对话')
                return
            if expected_rev is not None and int(tl_data.get('rev', 0)) != expected_rev:
                cur_rev = int(tl_data.get('rev', 0))
                conn.close()
                ctx.send_json({'ok': False, 'tool': 'task_list', 'action': 'update',
                               'error': '清单已被其他端修改（本地 rev=%d，服务端 rev=%d），请先 show 重读最新数据再重试'
                                        % (expected_rev, cur_rev),
                               'conflict': True, 'id': tl_id, 'server_rev': cur_rev})
                return
            updated_titles = []
            for t in tl_data['tasks']:
                if t['id'] in id_set:
                    t['status'] = status
                    if detail:
                        t['detail'] = detail
                    updated_titles.append(t['title'])
            if not updated_titles:
                conn.close()
                ctx.send_error('任务 ' + str(sorted(id_set)) + ' 均不存在')
                return
            tl_data['rev'] = int(tl_data.get('rev', 0)) + 1  # 版本戳自增
            conn.execute('UPDATE app_data SET value=?, updated_at=CURRENT_TIMESTAMP '
                         'WHERE category=? AND key=?',
                         (json.dumps(tl_data, ensure_ascii=False), 'task_list', tl_id))
            conn.commit()
            conn.close()
        brief = '、'.join(updated_titles[:5]) + ('...' if len(updated_titles) > 5 else '')
        ctx.send_json({'ok': True, 'tool': 'task_list', 'action': 'update', 'id': tl_id,
                         'task_ids': sorted(id_set), 'status': status, 'rev': tl_data['rev'],
                         'updated': len(updated_titles),
                         'message': '已更新 ' + str(len(updated_titles)) + ' 项为 ' + status + '：' + brief})
        return

    # ===== add =====
    if action == 'add':
        title = body.get('title', '')
        detail = body.get('detail', '')
        status = body.get('status', 'pending')
        if not tl_id:
            ctx.send_error('缺少 id 参数')
            return
        if not title:
            ctx.send_error('缺少 title 参数')
            return
        if status not in ('pending', 'in_progress', 'completed', 'skipped'):
            ctx.send_error('无效 status')
            return
        # 【L8 乐观锁】add 同样支持 rev 校验 + 写后自增（见 update 段注释）
        expected_rev = body.get('rev')
        if expected_rev is not None:
            try:
                expected_rev = int(expected_rev)
            except (TypeError, ValueError):
                expected_rev = None
        with ctx.db_lock:
            conn = ctx.get_db()
            cur = conn.cursor()
            cur.execute('SELECT value FROM app_data WHERE category=? AND key=?',
                        ('task_list', tl_id))
            row = cur.fetchone()
            if not row:
                conn.close()
                ctx.send_error('任务清单 ' + tl_id + ' 不存在')
                return
            tl_data = _normalize_task_list(json.loads(row['value']))
            if not tl_data or not _belongs_to_chat(tl_data):
                conn.close()
                ctx.send_error('任务清单不属于当前对话')
                return
            if expected_rev is not None and int(tl_data.get('rev', 0)) != expected_rev:
                cur_rev = int(tl_data.get('rev', 0))
                conn.close()
                ctx.send_json({'ok': False, 'tool': 'task_list', 'action': 'add',
                               'error': '清单已被其他端修改（本地 rev=%d，服务端 rev=%d），请先 show 重读最新数据再重试'
                                        % (expected_rev, cur_rev),
                               'conflict': True, 'id': tl_id, 'server_rev': cur_rev})
                return
            new_id = max([t['id'] for t in tl_data['tasks']] or [0]) + 1
            tl_data['tasks'].append({'id': new_id, 'title': title, 'status': status, 'detail': detail})
            tl_data['rev'] = int(tl_data.get('rev', 0)) + 1  # 版本戳自增
            conn.execute('UPDATE app_data SET value=?, updated_at=CURRENT_TIMESTAMP '
                         'WHERE category=? AND key=?',
                         (json.dumps(tl_data, ensure_ascii=False), 'task_list', tl_id))
            conn.commit()
            conn.close()
        ctx.send_json({'ok': True, 'tool': 'task_list', 'action': 'add', 'id': tl_id,
                         'task_id': new_id, 'rev': tl_data['rev'], 'message': '已添加任务：' + title})
        return

    # ===== delete =====
    if action == 'delete':
        with ctx.db_lock:
            conn = ctx.get_db()
            cur = conn.cursor()
            if tl_id:
                cur.execute('SELECT value FROM app_data WHERE category=? AND key=?',
                            ('task_list', tl_id))
                row = cur.fetchone()
                if not row:
                    conn.close()
                    ctx.send_error('任务清单 ' + str(tl_id) + ' 不存在')
                    return
                try:
                    task_list = _normalize_task_list(json.loads(row['value']))
                except Exception:
                    task_list = None
                if not task_list or not _belongs_to_chat(task_list):
                    conn.close()
                    ctx.send_error('任务清单不属于当前对话')
                    return
                cur.execute('DELETE FROM app_data WHERE category=? AND key=?',
                            ('task_list', tl_id))
                deleted = cur.rowcount
            else:
                cur.execute('SELECT key, value FROM app_data WHERE category=?',
                            ('task_list',))
                keys = []
                for row in cur.fetchall():
                    try:
                        task_list = _normalize_task_list(json.loads(row['value']))
                    except Exception:
                        task_list = None
                    if task_list and _belongs_to_chat(task_list):
                        keys.append(row['key'])
                for key in keys:
                    cur.execute('DELETE FROM app_data WHERE category=? AND key=?',
                                ('task_list', key))
                deleted = len(keys)
            conn.commit()
            conn.close()
        response = {'ok': True, 'tool': 'task_list', 'action': 'delete',
                    'deleted': deleted,
                    'message': '已删除 ' + str(deleted) + ' 个任务清单'}
        if tl_id:
            response['id'] = tl_id
        ctx.send_json(response)
        return

    ctx.send_error('未知 action: ' + str(action))
