#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
task_ledger - 跨会话统一任务账本（上下文攻坚二轮 D1，charlie 席 2026-12-05）
对标：OpenAI previous_response_id / LangGraph checkpointer——任何新会话
一句话即可看到全系统「还有哪些活没干完」，不必逐个工具翻查。

扫描四源（只读，绝不写业务数据）：
  1. 超长计划   private/记忆/超长计划/*.md      （long_plan 解析 ### [x] 步骤）
  2. 任务清单   app_data category='task_list'   （JSON：tasks[].status）
  3. 工单       app_data category='work_order'  （JSON：items[].status）
  4. 蜂群批次   server/data/swarm_state/batch-sw-*.json（status 字段容错探测）

输出统一条目：{source, kind, id, title, total, done, pending, blocked,
status, updated_at, detail}
台账快照落 server/data/task_ledger.json，供外部（前端/值守）直接读。
"""
import glob
import json
import os
import re
import time

TOOL_NAME = 'task_ledger'

# long_plan 的步骤行（与 tools/coding/backend/long_plan.py 的 _step_regex 同源）
_STEP_RE = re.compile(r'^###\s*\[([ xX✓√~\-!])\]\s*步骤\s*(\d+)\s*[:：]\s*(.*)$', re.M)
_DONE_SET = set('xX✓√')
_SKIP_SET = set('~-')
_BLOCK_SET = set('!')
# swarm JSON 的候选状态字段名（容错：不同版本字段名不一致）
_SWARM_STATUS_KEYS = ('status', 'state', 'phase', 'task_status')


def _now():
    return int(time.time())


def _parse_plan(path):
    """解析一个超长计划 MD → 统一条目。解析失败返回 None（容错）。"""
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
    except OSError:
        return None
    total = done = skip = block = 0
    title = ''
    m_title = re.search(r'^#\s*超长计划\s*[:：]\s*(.+)$', content, re.M)
    if m_title:
        title = m_title.group(1).strip()
    m_id = re.search(r'^-\s*plan_id\s*[:：]\s*(\S+)', content, re.M)
    plan_id = m_id.group(1) if m_id else os.path.splitext(os.path.basename(path))[0]
    for m in _STEP_RE.finditer(content):
        total += 1
        ch = m.group(1)
        if ch in _DONE_SET:
            done += 1
        elif ch in _SKIP_SET:
            skip += 1
        elif ch in _BLOCK_SET:
            block += 1
    if total == 0:
        return None  # 空计划/非计划文件不计
    pending = total - done - skip - block
    if pending == 0 and block == 0:
        status = 'completed'
    elif block > 0:
        status = 'blocked'
    else:
        status = 'in_progress'
    return {
        'source': 'long_plan',
        'kind': 'plan',
        'id': plan_id,
        'title': title or plan_id,
        'total': total, 'done': done, 'pending': pending,
        'blocked': block, 'skipped': skip,
        'status': status,
        'updated_at': int(os.path.getmtime(path)) if os.path.isfile(path) else 0,
        'detail': '',
    }


def _parse_app_rows(rows, category, kind):
    """解析 app_data 行（key,value）→ 统一条目列表。"""
    out = []
    for key, value in rows:
        try:
            data = json.loads(value)
        except (ValueError, TypeError):
            continue
        if not isinstance(data, dict):
            continue
        items = data.get('tasks') or data.get('items') or data.get('steps') or []
        if not isinstance(items, list):
            continue
        total = len(items)
        done = pending = 0
        for it in items:
            st = ''
            if isinstance(it, dict):
                st = str(it.get('status', '')).lower()
            if st in ('completed', 'done', 'x', '✓'):
                done += 1
            else:
                pending += 1
        if total == 0:
            continue
        out.append({
            'source': category,
            'kind': kind,
            'id': key,
            'title': data.get('title', '') or key,
            'total': total, 'done': done, 'pending': pending,
            'blocked': 0, 'skipped': 0,
            'status': 'completed' if pending == 0 else 'in_progress',
            'updated_at': _now(),
            'detail': '',
        })
    return out


def _parse_swarm(path):
    """解析一个蜂群批次 JSON → 统一条目（字段容错）。"""
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    st = ''
    for k in _SWARM_STATUS_KEYS:
        v = data.get(k)
        if v:
            st = str(v).lower()
            break
    bid = data.get('id') or data.get('batch_id') or \
        os.path.splitext(os.path.basename(path))[0].replace('batch-sw-', '')
    title = data.get('task') or data.get('title') or data.get('goal') or bid
    # 终态判定：done/finished/completed/cancelled/error 视为已结
    finished = ('done' in st) or ('finish' in st) or ('complete' in st) or \
               ('cancel' in st) or ('error' in st) or ('fail' in st)
    return {
        'source': 'swarm',
        'kind': 'swarm_batch',
        'id': str(bid),
        'title': str(title)[:80],
        'total': 1, 'done': 1 if finished else 0, 'pending': 0 if finished else 1,
        'blocked': 0, 'skipped': 0,
        'status': 'completed' if finished else ('in_progress' if st else 'unknown'),
        'updated_at': int(os.path.getmtime(path)) if os.path.isfile(path) else 0,
        'detail': st,
    }


def collect(ctx):
    """扫描全部四源，返回统一条目列表。任何单源失败不影响整体。"""
    entries = []
    base = getattr(ctx, 'base_dir', os.getcwd())

    # 1. 超长计划 MD
    plans_dir = os.path.join(base, 'private', '记忆', '超长计划')
    for path in glob.glob(os.path.join(plans_dir, '*.md')):
        e = _parse_plan(path)
        if e:
            entries.append(e)

    # 2+3. app_data 的 task_list / work_order
    try:
        conn = ctx.get_db()
        cur = conn.cursor()
        for category, kind in (('task_list', 'task_list'), ('work_order', 'work_order')):
            cur.execute('SELECT key, value FROM app_data WHERE category=?', (category,))
            entries.extend(_parse_app_rows(cur.fetchall(), category, kind))
        conn.close()
    except Exception:
        pass  # DB 不可用时跳过该源

    # 4. 蜂群批次
    swarm_dir = os.path.join(base, 'server', 'data', 'swarm_state')
    for path in glob.glob(os.path.join(swarm_dir, 'batch-sw-*.json')):
        e = _parse_swarm(path)
        if e:
            entries.append(e)

    entries.sort(key=lambda x: (-x['updated_at'], x['source']))
    return entries


def _summary(entries):
    total_open = sum(1 for e in entries if e['pending'] > 0)
    total_done = sum(1 for e in entries if e['pending'] == 0 and e['total'] > 0)
    blocked = sum(e['blocked'] for e in entries)
    return {'open_items': total_open, 'finished_items': total_done, 'blocked_steps': blocked}


def _save_snapshot(base, entries, summary):
    try:
        snap_dir = os.path.join(base, 'server', 'data')
        os.makedirs(snap_dir, exist_ok=True)
        snap = {'generated_at': _now(), 'summary': summary, 'entries': entries}
        with open(os.path.join(snap_dir, 'task_ledger.json'), 'w',
                  encoding='utf-8') as f:
            json.dump(snap, f, ensure_ascii=False)
        return True
    except OSError:
        return False


def handle(body, ctx):
    action = body.get('action', 'scan')
    base = getattr(ctx, 'base_dir', os.getcwd())

    if action == 'scan':
        entries = collect(ctx)
        summary = _summary(entries)
        _save_snapshot(base, entries, summary)
        open_e = [e for e in entries if e['pending'] > 0]
        return {
            'ok': True,
            'summary': summary,
            'open': open_e[:50],
            'total_entries': len(entries),
        }

    if action == 'show':
        # 纯读快照，不重新扫描（给值守/前端低成本查看）
        snap_path = os.path.join(base, 'server', 'data', 'task_ledger.json')
        try:
            with open(snap_path, 'r', encoding='utf-8') as f:
                snap = json.load(f)
            return {'ok': True, 'generated_at': snap.get('generated_at'),
                    'summary': snap.get('summary'),
                    'open': [e for e in snap.get('entries', []) if e['pending'] > 0][:50]}
        except (OSError, ValueError):
            return {'ok': False, 'error': '无快照，请先 scan'}

    if action == 'report_tmp':
        # 只报告 swarm .tmp 残留（崩溃写无清理实证），不删除——删除需用户拍板
        swarm_dir = os.path.join(base, 'server', 'data', 'swarm_state')
        tmps = glob.glob(os.path.join(swarm_dir, '*.tmp'))
        return {'ok': True, 'tmp_count': len(tmps),
                'samples': [os.path.basename(p) for p in tmps[:10]],
                'note': '残留属崩溃写产物，清理需用户确认'}

    return {'ok': False, 'error': '未知 action: %s' % action}
