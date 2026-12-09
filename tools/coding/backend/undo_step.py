#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""undo_step - 撤销本步：根据 private/agent_steps/steps.jsonl 找到最后一个未撤销的步骤并安全回退。
安全策略（2026-11-22 收紧）：工作区脏 → 拒绝撤销（防误伤并发会话在途改动）；
一律 git revert 反向提交（绝不 reset --hard——快照提交是混合提交，硬重置必误伤）。

接收 body:
  { path?: 项目路径（默认 ctx.project_dir）, step?: 要撤销的步骤号（默认最近一个） }
"""
import os
import json
from tools.coding.backend import git_async
import time


TOOL_META = {
    'capability': ['fs', 'process'],
    'risk': 'medium',
    'rw': 'w',
    'idempotent': False,
    'scope': 'undo_step handler',
}


TOOL_NAME = 'undo_step'

STEPS_FILE = os.path.join('private', 'agent_steps', 'steps.jsonl')


def _steps_path(project_dir):
    return os.path.join(project_dir, STEPS_FILE)


def _git(path, cmd):
    r = git_async.run(cmd, cwd=path)
    return {
        'cmd': cmd,
        'exit_code': r.returncode,
        'stdout': r.stdout.strip(),
        'stderr': r.stderr.strip()
    }


def _load_records(project_dir):
    p = _steps_path(project_dir)
    records = []
    if os.path.isfile(p):
        try:
            with open(p, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                        if isinstance(rec, dict):
                            records.append(rec)
                    except Exception:
                        continue
        except Exception:
            pass
    return records


def _save_records(project_dir, records):
    p = _steps_path(project_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')


def handle(body, ctx):
    """撤销本步：回退到最后一个未撤销步骤的提交。

    【2026-09-20 并发隔离】body 可传 chatId：传了则只在属于该对话的步骤里找
    目标（多对话并发开工时，A 对话点撤销不会误撤 B 对话刚保存的步骤）；
    未传 chatId 保持旧行为（全局最近一个），兼容旧记录/手动调用。
    """
    try:
        path = body.get('path', '') or ctx.project_dir
        if not path or not os.path.isdir(path):
            ctx.send_error('项目路径不存在: ' + str(path))
            return

        records = _load_records(path)
        if not records:
            ctx.send_error('没有步骤日志可撤销（private/agent_steps/steps.jsonl 不存在或为空）')
            return

        # 找目标步骤：指定 step 号，或最后一个未撤销且非空提交的记录
        step_no = body.get('step')
        chat_id = str(body.get('chatId') or '')
        target = None
        target_idx = -1
        if isinstance(step_no, int):
            for i, rec in enumerate(records):
                if rec.get('step') == step_no:
                    target, target_idx = rec, i
                    break
            if target is None:
                ctx.send_error('找不到步骤号 %s' % step_no)
                return
            # 指定步骤号时也校验归属（chatId 都存在且不匹配 → 拒绝，防跨对话误撤）
            if chat_id and target.get('chatId') and target.get('chatId') != chat_id:
                ctx.send_error('步骤 %s 不属于当前对话（属于对话 %s），拒绝跨对话撤销' % (step_no, target.get('chatId')))
                return
        else:
            scope_ai = str(body.get('scope') or '').strip().lower() == 'ai'
            for i in range(len(records) - 1, -1, -1):
                rec = records[i]
                if rec.get('undone'):
                    continue
                if rec.get('nothing_to_commit'):
                    continue
                if not rec.get('commit'):
                    continue
                # 【P2 AI身份过滤 2026-12-05 alpha】scope=ai：Aider 式 /undo，
                # 只回滚 [自动快照]/[AI] 前缀机器提交，跳过人类手工提交
                # 【P2 origin 字段优先 2026-12-05 bravo】优先按台账 origin 字段过滤
                # （git_save_step 打标，三分类 auto_snapshot/ai/human）；旧台账无
                # origin 时降级用 message 前缀猜（alpha 原逻辑），两层兼容。
                if scope_ai:
                    _origin = str(rec.get('origin') or '')
                    if _origin:
                        if _origin not in ('auto_snapshot', 'ai'):
                            continue
                if scope_ai:
                    _msg = (rec.get('message') or '')
                    if _msg and not (_msg.startswith('[自动快照]') or _msg.startswith('[AI]')):
                        continue
                    if not _msg:
                        # 账本缺 message 字段：git log 实证提交身份，防误撤人工提交
                        _lr = git_async.run('git log -1 --format=%s ' + git_async.shquote(str(rec.get('commit'))),
                                            cwd=path)
                        _subj = (_lr.stdout or '').strip()
                        if not (_subj.startswith('[自动快照]') or _subj.startswith('[AI]')):
                            continue
                # 【并发隔离】传了 chatId 就只撤本对话的步骤
                if chat_id and rec.get('chatId') and rec.get('chatId') != chat_id:
                    continue
                target, target_idx = rec, i
                break

        if target is None:
            if chat_id:
                ctx.send_error('当前对话没有可撤销的步骤（所有步骤已撤销，或没有本对话的有效提交）')
            else:
                ctx.send_error('没有可撤销的步骤（所有步骤已撤销或没有有效提交）')
            return

        commit = target['commit']
        # 确认该 commit 仍在当前分支历史里（中间可能被手动 reset 过）
        chk = _git(path, 'git merge-base --is-ancestor %s HEAD' % commit)
        if chk['exit_code'] != 0:
            target['undone'] = True
            target['undone_time'] = time.strftime('%Y-%m-%d %H:%M:%S')
            target['undone_note'] = 'commit 已不在当前分支历史，仅标记撤销'
            _save_records(path, records)
            ctx.send_error('该步骤的提交 %s 已不在当前分支历史中（可能被手动回退过），已标记为已撤销' % commit)
            return

        # 安全回退策略（不再无条件 reset --hard）：
        # 1) 工作区有未提交改动 → 先 stash 保护现场（含未跟踪文件）
        # 2) 目标提交是 HEAD → reset --hard 仅丢弃该步，不伤历史
        # 3) 目标提交不是 HEAD（后面已有新提交）→ git revert 生成反向提交，
        #    绝不硬重置抹掉后续提交
        results = []
        dirty = _git(path, 'git status --porcelain')
        # 【2026-11-22 收紧】只拦"已跟踪文件的未提交改动"（M/D/R/A 与已暂存项）：
        # 快照提交是全量 add -A 混合提交，这些改动可能属于其他并发会话，revert 会
        # 碰撞/误伤；原实现 stash push --include-untracked 卷走全仓库且从不恢复
        # （遗留 2 个无人认领 carryover stash 即此来源）。
        # ?? 未跟踪文件不拦：revert 不会触碰它们，且本项目运行时再生文件多，
        # 见 ?? 即拒会让工具永远不可用。
        _blocking = [ln.strip() for ln in (dirty['stdout'] or '').splitlines()
                     if ln.strip() and not ln.startswith('??')]
        if _blocking:
            ctx.send_error('工作区有未提交的已跟踪文件改动（%s 等，可能含其他并发会话的在途文件），'
                           '已拒绝撤销。请先让对应会话收尾或人工处理后再试。'
                           % '; '.join(_blocking[:3]))
            return

        # 【2026-11-22 一律 revert（原 P1-2 提前实施）】快照提交是全量 add -A 混合提交，
        # reset --hard 会把其中卷入的其他会话工作一起抹掉；revert 生成反向提交，
        # 绝不移动分支指针。revert 冲突（如后续提交改了同一位置）：中止本次 revert，
        # 保留冲突现场原状（--abort 恢复到 revert 前），如实报错，
        # 绝不留下冲突标记文件假装成功
        rv = _git(path, 'git revert --no-edit %s' % commit)
        if rv['exit_code'] != 0:
            _git(path, 'git revert --abort')
            rv['stderr'] = (rv['stderr'] + '\n[undo_step] revert 发生冲突（后续提交与被撤销提交改动了同一文件），'
                            '已自动 abort，工作区恢复原状。请改用交互方式处理或先撤销后续步骤。').strip()
        results.append(rv)

        ok = results[-1]['exit_code'] == 0
        # 标记记录为已撤销（仅真正成功时标记；失败保留可重试）
        if ok:
            target['undone'] = True
            target['undone_time'] = time.strftime('%Y-%m-%d %H:%M:%S')
            target['undone_mode'] = 'revert'
        else:
            target['undone_failed_time'] = time.strftime('%Y-%m-%d %H:%M:%S')
        _save_records(path, records)

        # 【P2-1 回滚事件留痕 2026-11-22】回滚必须有据可查（任务成功率排查结论：
        # "改完却消失"无法分辨是虚报还是被回滚，本日志给出裁决依据）。旁路，失败静默。
        try:
            _ev = os.path.join(path, 'private', 'agent_steps', 'rollback_events.log')
            os.makedirs(os.path.dirname(_ev), exist_ok=True)
            with open(_ev, 'a', encoding='utf-8') as _f:
                _f.write('%s | undo_step | chat=%s | step=%s commit=%s msg=%s | 结果=%s\n'
                         % (time.strftime('%Y-%m-%d %H:%M:%S'), chat_id or '-',
                            target.get('step'), commit, (target.get('message') or '')[:60],
                            '成功' if ok else '失败(已abort保留现场)'))
        except Exception:
            pass

        # 取回退后的 HEAD
        r = git_async.run('git log -1 --pretty=format:%h', cwd=path)
        head = r.stdout.strip() if r.returncode == 0 else ''

        ctx.send_json({
            'ok': ok,
            'undone_step': target.get('step'),
            'undone_commit': commit,
            'undone_message': target.get('message', ''),
            'head_now': head,
            'steps': results,
            'output': (results[-1]['stdout'] + '\n' + results[-1]['stderr']).strip()
        })
    except Exception as e:
        ctx.send_error(str(e))
