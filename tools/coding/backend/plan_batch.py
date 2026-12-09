#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
plan_batch - 超长计划分批执行
从 long_plan 的 MD 计划中认领一批步骤（默认 5 步），只返回本批上下文，
避免 100 步计划撑爆单对话上下文。本批完成后 report 勾选并写日志。
"""
import json
import os
import re
import time


TOOL_META = {
    'capability': ['fs'],
    'risk': 'medium',
    'rw': 'w',
    'idempotent': True,
    'scope': 'plan_batch handler',
}

TOOL_NAME = 'plan_batch'

DEFAULT_BATCH = 5


# ============ C3 原子认领台账（2026-12-05 上下文/长任务攻坚，charlie 席） ============
# 认领记录存 <计划文件>.claims.json；TTL（秒）过期自动释放；ZF_PLAN_CLAIM_TTL=0 整体退化为旧行为。
# 并发语义：读-改-写 + os.replace 原子落盘，单机多对话场景足够；跨进程强锁不在本层目标内。

def _claims_path(fp):
    return fp + '.claims.json'


def _claim_ttl():
    try:
        return max(0, int(os.environ.get('ZF_PLAN_CLAIM_TTL', '1800')))
    except Exception:
        return 1800


def _load_claims(fp, ttl):
    """读认领台账；ttl>0 时丢弃过期记录；任何异常返回 []（不抛，降级为无认领）。"""
    try:
        with open(_claims_path(fp), 'r', encoding='utf-8') as f:
            data = json.load(f)
        claims = data.get('claims') or []
        if ttl > 0:
            now = time.time()
            claims = [c for c in claims if isinstance(c, dict)
                      and isinstance(c.get('ts'), (int, float))
                      and now - c['ts'] < ttl]
        return claims
    except Exception:
        return []


def _save_claims(fp, claims):
    """原子写台账：临时文件 + os.replace，避免半截文件。"""
    try:
        path = _claims_path(fp)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'claims': claims}, f, ensure_ascii=False)
        os.replace(tmp, path)
    except Exception:
        pass


def _add_claim(fp, ttl, step_nos, owner):
    claims = _load_claims(fp, ttl)
    claims.append({'steps': list(step_nos or []), 'owner': owner or '?', 'ts': time.time()})
    _save_claims(fp, claims)


def _release_claims(fp, step_nos, owner):
    """从台账中把 owner 名下已 report 的步骤出账；清空的认领整条移除。"""
    try:
        with open(_claims_path(fp), 'r', encoding='utf-8') as f:
            claims = (json.load(f) or {}).get('claims') or []
    except Exception:
        return
    nos = set(step_nos or [])
    out = []
    for c in claims:
        if not isinstance(c, dict):
            continue
        if (c.get('owner') or '?') == (owner or '?'):
            keep = [n for n in (c.get('steps') or []) if n not in nos]
        else:
            keep = c.get('steps') or []
        if keep:
            c['steps'] = keep
            out.append(c)
    _save_claims(fp, out)


def _plan_path(ctx, plan_id):
    pid = re.sub(r'[^\w\-]', '', plan_id or '')
    return os.path.join(ctx.base_dir, 'private', '记忆', '超长计划', pid + '.md')


_DONE_MARKS = ('x', 'X', '✓', '√')
_SKIP_MARKS = ('~', '-')
# 归一化：long_plan 可写入 ✓/√/X/- 等手写变体，这里统一映射，避免状态误判
def _norm(mark):
    if mark in _DONE_MARKS:
        return 'x'
    if mark in _SKIP_MARKS:
        return '~'
    return mark  # ' ' / '!' / 其他按原样


def _step_regex():
    return re.compile(r'^###\s*\[([xX✓√ x~\-!])\]\s*步骤\s*(\d+)\s*[:：]\s*(.*)$', re.M)


BLOCK_MARK = '!'  # blocked：因外部条件挂起，区别于 skipped


def _read_log_tail(content, n=5):
    """提取执行日志末尾 n 行，供断点恢复。"""
    m = re.search(r'##\s*执行日志\s*\n(.*?)(?=\n##|\Z)', content, re.S)
    if not m:
        return []
    lines = [l.rstrip() for l in m.group(1).splitlines() if l.strip()]
    return lines[-n:]


def handle(body, ctx):
    action = body.get('action', '')
    plan_id = body.get('plan_id', '')

    if action == 'claim':
        if not plan_id:
            ctx.send_json({'ok': False, 'error': 'claim 需要 plan_id'})
            return
        fp = _plan_path(ctx, plan_id)
        if not os.path.isfile(fp):
            ctx.send_json({'ok': False, 'error': '计划不存在: ' + plan_id + '（可先 long_plan.list 查看全部计划）'})
            return
        with open(fp, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        batch_size = int(body.get('batch_size') or DEFAULT_BATCH)
        batch_size = max(1, min(batch_size, 20))

        # 提取目标
        m = re.search(r'^-\s*目标\s*[:：]\s*(.*)$', content, re.M)
        goal = m.group(1).strip() if m else ''

        steps = _step_regex().finditer(content)
        all_steps = [{'no': int(m.group(2)), 'status': m.group(1), 'title': m.group(3).strip(),
                      'start': m.start(), 'end': content.find('\n###', m.end()) if content.find('\n###', m.end()) > 0 else len(content)}
                     for m in steps]
        # from_step：从指定步骤开始的 pending（并行分段执行用）
        from_step = body.get('from_step')
        pool = all_steps
        if from_step:
            try:
                from_step = int(from_step)
                pool = [s for s in all_steps if s['no'] >= from_step]
            except (TypeError, ValueError):
                pass
        done_recent = [s for s in all_steps if _norm(s['status']) == 'x'][-5:]
        blocked = [s for s in all_steps if _norm(s['status']) == BLOCK_MARK]
        # pending 池排除 blocked（挂起的步骤不认领）
        pool = [s for s in pool if _norm(s['status']) != BLOCK_MARK]
        pending = [s for s in pool if _norm(s['status']) == ' '][:batch_size]
        # C3 原子认领：台账过滤已被其他对话认领的步骤（TTL=0 时跳过，行为同旧版）
        claim_skipped = []
        ttl = _claim_ttl()

        # 【L9 依赖建模 alpha 2026-12-06】解析每步「- 依赖: 1,3」行 → 依赖未完成（含
        # blocked/skipped 之外仍 pending、in-progress 认领中）的步骤不进认领池，
        # 并做拓扑序环检测（deps 成环时报错指出环节点，防 死等）。
        def _parse_deps(content_text, step_nos):
            deps = {}
            for n in step_nos:
                mm = re.search(r'^###\s*\[[xX✓√ x~\-!]\]\s*步骤\s*%d\s*[:：].*?(?=\n###|\n## |\Z)'
                               % n, content_text, re.S | re.M)
                if not mm:
                    continue
                dm = re.search(r'-\s*依赖[:：]\s*([\d,\s，、]+)', mm.group(0))
                if dm:
                    ds = set()
                    for part in re.split(r'[,\s，、]+', dm.group(1).strip()):
                        if part.isdigit():
                            ds.add(int(part))
                    if ds:
                        deps[n] = ds
            return deps

        all_nos = [s['no'] for s in all_steps]
        deps_map = _parse_deps(content, all_nos)

        def _done_or_skipped(no):
            st = next((s for s in all_steps if s['no'] == no), None)
            return st is None or _norm(st['status']) in ('x', '~')

        # 环检测：deps 内引用不存在的步骤号 → 视为坏依赖报错；DFS 找环
        bad_refs = sorted({d for ds in deps_map.values() for d in ds if d not in all_nos})
        if bad_refs:
            ctx.send_json({'ok': False, 'error': '依赖建模错误：步骤依赖了不存在的步骤号 %s，请用 long_plan.update 修正。'
                                                % ','.join(map(str, bad_refs))})
            return
        WHITE, GRAY, BLACK = 0, 1, 2
        color = {n: WHITE for n in all_nos}
        cycle = []

        def _dfs(u, path):
            color[u] = GRAY
            path.append(u)
            for v in sorted(deps_map.get(u, ())):
                if color.get(v, BLACK) == GRAY:
                    cycle.append(path[path.index(v):] + [v])
                elif color.get(v, BLACK) == WHITE:
                    _dfs(v, path)
            path.pop()
            color[u] = BLACK

        for n0 in all_nos:
            if color[n0] == WHITE:
                _dfs(n0, [])
        if cycle:
            ctx.send_json({'ok': False, 'error': '依赖建模错误：步骤依赖成环 %s，无法执行。请用 long_plan.update 拆环。'
                                                % ' → '.join(map(str, cycle[0]))})
            return

        if ttl > 0 and pending:
            claims = _load_claims(fp, ttl)
            busy = {}
            for c in claims:
                for n in (c.get('steps') or []):
                    try:
                        busy[int(n)] = c.get('owner') or '?'
                    except Exception:
                        pass
            free = [s for s in pending if s['no'] not in busy]
            claim_skipped = [{'no': s['no'], 'owner': busy.get(s['no'], '?')}
                             for s in pending if s['no'] in busy]
            if not free:
                owners = '、'.join(sorted(set(c['owner'] for c in claim_skipped))) or '?'
                ctx.send_json({'ok': True, 'plan_id': plan_id, 'batch': [], 'done': False,
                               'claim_skipped': claim_skipped,
                               'message': ('待做步骤 %s 均已被其他对话认领（owner: %s；认领 %d 秒后自动过期释放）。'
                                           '可稍后重试 claim，或先用 long_plan 把卡住的步骤标记完成/挂起。'
                                           % ('、'.join(str(c['no']) for c in claim_skipped), owners, ttl))})
                return
            pending = free
        # 依赖过滤：deps 中任一依赖未完成 → 移出本批（返回 dep_blocked 说明，供断点恢复判断）
        dep_blocked = []
        if deps_map:
            ready = [s for s in pending if all(_done_or_skipped(d) for d in deps_map.get(s['no'], ()))]
            dep_blocked = [{'no': s['no'],
                            'waiting': sorted(d for d in deps_map.get(s['no'], ()) if not _done_or_skipped(d))}
                           for s in pending if s not in ready]
            pending = ready
        if not pending:
            all_done = all_steps and all(_norm(s['status']) in ('x', '~', BLOCK_MARK) for s in all_steps)
            msg = '计划已全部完成，无需认领。' if all_done else (
                '计划内没有解析到步骤。' if not all_steps else
                ('没有待做步骤。' + (' 挂起步骤: %s' % ','.join(str(s['no']) for s in blocked) if blocked else '')))
            ctx.send_json({'ok': True, 'plan_id': plan_id, 'batch': [], 'done': bool(all_done),
                           'blocked_steps': [{'no': s['no'], 'title': s['title']} for s in blocked],
                           'dep_blocked': dep_blocked,
                           'message': msg})
            return

        # 断点恢复上下文：执行日志末尾 + 最近完成
        log_tail = _read_log_tail(content)

        # 摘录每个待做步骤的完整小节（说明/产出/验收）
        batch = []
        for s in pending:
            seg = content[s['start']:s['end']].strip()
            batch.append({'no': s['no'], 'title': s['title'], 'detail_md': seg})

        # C3：登记本对话认领（原子写台账）
        if ttl > 0:
            _add_claim(fp, ttl, [s['no'] for s in batch], body.get('chat_id') or '')

        ctx.send_json({
            'ok': True, 'plan_id': plan_id,
            'claim_skipped': claim_skipped,
            'goal': goal,
            'progress': '%d/%d' % (sum(1 for s in all_steps if _norm(s['status']) == 'x'), len(all_steps)),
            'previous_recent_done': [{'no': s['no'], 'title': s['title']} for s in done_recent],
            'blocked_steps': [{'no': s['no'], 'title': s['title']} for s in blocked],
            'dep_blocked': dep_blocked,
            'resume_log_tail': log_tail,
            'batch': batch,
            'from_step': from_step or None,
            'message': ('已认领步骤 ' + ','.join(str(s['no']) for s in batch) +
                        '。请逐项执行，每完成一步立即用 plan_batch.report 逐条勾选（或全部完成后一次性 report），'
                        'note 中写清产出物文件路径和关键结论；被外部条件卡住的步骤用 status:"blocked" 挂起并注明卡点，不要硬标 skipped。'
                        '本对话结束前必须确保已认领步骤全部 report。')
        })
        return

    if action == 'report':
        if not plan_id:
            ctx.send_json({'ok': False, 'error': 'report 需要 plan_id'})
            return
        fp = _plan_path(ctx, plan_id)
        if not os.path.isfile(fp):
            ctx.send_json({'ok': False, 'error': '计划不存在: ' + plan_id})
            return
        items = body.get('items') or []  # [{no, status?, note?}]
        if not items:
            ctx.send_json({'ok': False, 'error': 'report 需要 items 数组，如 [{no:1, note:"..."}]'})
            return
        with open(fp, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()

        log_notes = []
        updated = []
        for it in items:
            try:
                no = int(it.get('no'))
            except (TypeError, ValueError):
                continue
            status = it.get('status', 'completed')
            if status == 'blocked':
                status = BLOCK_MARK  # 挂起：区别于 skipped
            mark = {'completed': 'x', 'skipped': '~', 'pending': ' ', BLOCK_MARK: BLOCK_MARK}.get(status)
            if not mark:
                continue
            # report 使用相同正则（含变体标记）——2026-12-05 charlie 修：原缩进在 for 循环外，
            # 多 items report 只勾最后一个（E2E T6 实证），移入循环内逐项替换。
            mm = re.search(r'^###\s*\[([xX✓√ x~\-!])\]\s*步骤\s*%d\s*[:：]' % no, content, re.M)
            if mm:
                old_txt = '### [' + mm.group(1) + '] 步骤 %d:' % no
                new_txt = '### [' + mark + '] 步骤 %d:' % no
                if old_txt in content:
                    content = content.replace(old_txt, new_txt, 1)
                    updated.append({'no': no, 'status': 'blocked' if status == BLOCK_MARK else status})
                    note = (it.get('note') or '').strip()
                    if note:
                        log_notes.append('步骤%d(%s): %s' % (no, 'blocked' if status == BLOCK_MARK else status, note))
                        # 产出物/卡点写入步骤小节，供断点恢复时直接读取
                        idx = content.find(new_txt)
                        if idx >= 0:
                            n2 = content.find('\n###', idx + 1)
                            seg_end = n2 if n2 >= 0 else content.find('\n## ', idx + 1)
                            if seg_end < 0:
                                seg_end = len(content)
                            seg = content[idx:seg_end]
                            if '- 产出与卡点:' in seg:
                                seg = re.sub(r'- 产出与卡点:.*', '- 产出与卡点: ' + note, seg, count=1)
                            else:
                                seg = seg.rstrip('\n') + '\n- 产出与卡点: ' + note + '\n'
                            content = content[:idx] + seg + content[seg_end:]
        if log_notes:
            log_line = '- [' + time.strftime('%Y-%m-%d %H:%M') + ' ' + (body.get('chat_id') or '对话') + '] ' + '；'.join(log_notes)
            content = re.sub(r'(## 执行日志\n)', r'\1' + log_line + '\n', content, count=1)
        with open(fp, 'w', encoding='utf-8') as f:
            f.write(content)

        # C3：本对话已 report 步骤的认领出账（仅释放 owner 匹配的记录）
        try:
            _release_claims(fp, [u.get('no') for u in updated], body.get('chat_id') or '')
        except Exception:
            pass

        # 返回剩余待做
        remaining = [int(m.group(2)) for m in _step_regex().finditer(content) if _norm(m.group(1)) == ' ']

        # 【L12 验收字段执行闭环 alpha 2026-12-06】completed 状态时校验步骤小节的
        # 「验收:」要求——note 必须提供验收证据（含文件路径/命令输出关键词），否则打回。
        # 目的：把「验收字段」从装饰性文本变成 report 时真实校验的门禁，对标 Claude Code
        # 的验证闭环。证据判定从宽：note 非空且含证据特征（exit_code/pass/通过/ok/行号/
        # 路径/数字/命令输出引号）即放行；无验收字段的步骤不受影响（向后兼容）。
        def _has_acceptance(seg):
            m = re.search(r'-\s*验收[:：]\s*(.*)', seg)
            return m.group(1).strip() if m else ''

        def _evidence_ok(note_text):
            if not note_text or len(note_text) < 4:
                return False
            if re.search(r'exit[_\s-]?code\s*[:=]?\s*0', note_text, re.I):
                return True
            if re.search(r'(通过|PASS|OK|成功|绿|✅)', note_text, re.I):
                return True
            if re.search(r'[A-Za-z]:[\\/][^\s]+\.?[A-Za-z0-9]*', note_text):  # 文件路径
                return True
            if re.search(r'\d+\.\d+|\d+%', note_text):  # 数字指标
                return True
            if '「' in note_text or '"' in note_text or '行' in note_text:
                return True
            return False

        acceptance_rejects = []
        for u in updated:
            if u.get('status') != 'completed':
                continue
            mm = re.search(r'^###\s*\[x\]\s*步骤\s*%d\s*[:：].*?(?=\n###|\n## |\Z)' % u['no'],
                           content, re.S | re.M)
            if not mm:
                continue
            acc = _has_acceptance(mm.group(0))
            if not acc:
                continue
            # 该步骤的 note：从 log_notes 里找对应项
            note_for_step = ''
            for ln in log_notes:
                if ln.startswith('步骤%d(' % u['no']):
                    note_for_step = ln.split(':', 1)[-1].strip() if ':' in ln else ''
                    break
            if not _evidence_ok(note_for_step):
                acceptance_rejects.append({'no': u['no'], 'accept': acc,
                                           'note_got': note_for_step[:80]})

        if acceptance_rejects:
            # 打回：把刚勾的验收不合格步骤还原为 pending，并要求补证据
            for rj in acceptance_rejects:
                old_txt = '### [x] 步骤 %d:' % rj['no']
                if old_txt in content:
                    content = content.replace(old_txt, '### [ ] 步骤 %d:' % rj['no'], 1)
            with open(fp, 'w', encoding='utf-8') as f:
                f.write(content)
            bad = '、'.join('步骤%d' % r['no'] for r in acceptance_rejects)
            ctx.send_json({
                'ok': False, 'tool': 'plan_batch', 'action': 'report',
                'error': ('验收闭环打回：%s 的小节含「验收:」要求但 note 缺验收证据'
                          '（需写明验证方式：命令退出码/测试结果/文件路径+行号/数字指标）。「验收:」要求：%s。'
                          '补齐证据后重新 report 同一步骤即可。')
                         % (bad, '; '.join('步骤%d→%s' % (r['no'], r['accept'][:40]) for r in acceptance_rejects)),
                'acceptance_rejects': acceptance_rejects,
            })
            return
        # —— L12 校验通过（或无验收字段），继续正常落盘 ——

        ctx.send_json({
            'ok': True, 'plan_id': plan_id, 'updated': updated,
            'remaining_count': len(remaining), 'next_pending': remaining[:batch_default(remaining)],
            'message': ('本批已记录。计划全部完成 ✅' if not remaining
                        else '本批已记录，剩余 %d 步（接下来: %s）。可继续 claim 或在对话结束前生成 handoff。'
                             % (len(remaining), ','.join(map(str, remaining[:5]))))
        })
        return

    if action == 'handoff':
        """生成交接摘要：新对话框只需说"继续计划 <plan_id>"即可续做。"""
        if not plan_id:
            ctx.send_json({'ok': False, 'error': 'handoff 需要 plan_id'})
            return
        fp = _plan_path(ctx, plan_id)
        if not os.path.isfile(fp):
            ctx.send_json({'ok': False, 'error': '计划不存在: ' + plan_id})
            return
        with open(fp, 'r', encoding='utf-8', errors='replace') as f:
            content = f.read()
        m = re.search(r'^-\s*目标\s*[:：]\s*(.*)$', content, re.M)
        goal = m.group(1).strip() if m else ''
        steps = [{'no': int(mm.group(2)), 'status': mm.group(1), 'title': mm.group(3).strip()}
                 for mm in _step_regex().finditer(content)]
        done = [s for s in steps if _norm(s['status']) == 'x']
        pending = [s for s in steps if _norm(s['status']) == ' ']
        blocked = [s for s in steps if _norm(s['status']) == BLOCK_MARK]
        log_tail = _read_log_tail(content, 3)
        # 抽取挂起/待做步骤的产出与卡点行
        def _notes(nos):
            out = {}
            for n in nos:
                mm2 = re.search(r'^###\s*\[[xX✓√ x~\-!]\]\s*步骤\s*%d\s*[:：].*?\n(.*?)(?=\n###|\n## |\Z)' % n, content, re.S | re.M)
                if mm2:
                    nm = re.search(r'- 产出与卡点:\s*(.*)', mm2.group(1))
                    if nm:
                        out[n] = nm.group(1).strip()
            return out
        text = ('【计划交接】%s\n目标: %s\n进度: %d/%d 完成\n最近完成: %s\n挂起(blocked): %s\n执行日志摘要: %s\n下一步待做: %s\n'
                '续做提示: 新对话中说「继续计划 %s」或用 plan_batch.claim 认领。') % (
                   plan_id, goal, len(done), len(steps),
                   ','.join(map(str, [s['no'] for s in done[-3:]])) or '无',
                   (','.join('%d:%s' % (s['no'], _notes([s['no']]).get(s['no'], '未注明卡点')) for s in blocked)) or '无',
                   ' | '.join(log_tail[-3:]) or '无',
                   ','.join(map(str, [s['no'] for s in pending[:5]])) or '无',
                   plan_id)
        text = ('【计划交接】\n计划: %s\n目标: %s\n进度: %d/%d 完成\n'
                '最近完成: %s\n挂起(blocked): %s\n执行日志摘要: %s\n下一批待做: 步骤 %s\n'
                '继续方式: 新对话直接说「继续计划 %s」，智能体会调用 plan_batch.claim 自动续做；'
                '被挂起的步骤需先解决卡点再用 report status:"completed" 恢复。'
                % (plan_id, goal, len(done), len(steps),
                   '、'.join('%d.%s' % (s['no'], s['title']) for s in done[-3:]) or '无',
                   (','.join('%d.%s[%s]' % (s['no'], s['title'], _notes([s['no']]).get(s['no'], '未注明卡点')) for s in blocked)) or '无',
                   ' | '.join(log_tail[-3:]) or '无',
                   ','.join(map(str, [s['no'] for s in pending[:5]])) or '无',
                   plan_id))
        ctx.send_json({'ok': True, 'plan_id': plan_id, 'handoff_text': text})
        return

    ctx.send_json({'ok': False, 'error': 'Unknown action: ' + action})


def batch_default(remaining):
    return DEFAULT_BATCH if len(remaining) > DEFAULT_BATCH else len(remaining)
