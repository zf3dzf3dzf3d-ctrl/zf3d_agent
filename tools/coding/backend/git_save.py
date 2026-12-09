#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""git_save - git add -A + commit + 可选push

【2026-09-22 改造】git 子进程调用全部改走 git_async：
- 强制超时（本地 30s / push 等网络操作 120s），不再无限阻塞；
- 整个流程包在子线程里执行（run_in_thread），push 卡网络时也不拖死 HTTP 线程；
- 写命令经进程级锁串行化，避免并发 index.lock 冲突。
"""
import os, time, subprocess
from tools.coding.backend import git_async

TOOL_NAME = 'git_save'


def _repo_guard_error(path, project_dir):
    """项目根防线：以用户选择的项目根目录(project_dir)为边界。
    - 提交路径必须位于项目根之内；
    - 实际仓库根(toplevel)也必须位于项目根之内（等于项目根或其子目录），
      防止把外层/其他项目的仓库一起提交。
    异常时 fail-closed：拒绝提交。"""
    try:
        p = os.path.abspath(path).lower().rstrip('\\/')
        pd = os.path.abspath(project_dir or '').lower().rstrip('\\/')
        if not pd or not (p == pd or p.startswith(pd + '\\') or p.startswith(pd + '/')):
            return '拒绝提交：提交路径 %s 不在用户项目根目录 %s 之内。' % (path, project_dir)
        if not os.path.isdir(os.path.join(path, '.git')):
            r = git_async.run('git rev-parse --show-toplevel', cwd=path)
            top = (r.stdout or '').strip()
            if not top:
                return '目标目录不是 git 仓库，且找不到所属仓库根：%s' % path
        else:
            top = os.path.abspath(path)
        top_l = os.path.abspath(top).lower().rstrip('\\/')
        if not (top_l == pd or top_l.startswith(pd + '\\') or top_l.startswith(pd + '/')):
            return ('拒绝提交：实际仓库根 %s 在用户项目根目录 %s 之外'
                    '（可能是其他项目的仓库），为避免混提交已中止。' % (top, project_dir))
        return None
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return '仓库防线校验异常，已拒绝提交（fail-closed）：%s' % e


def _do_save(path, message, push, files=None, dry_run=False, skip_secret_check=False, sign=False, moji=False):
    """实际执行 add/commit/push/log/status，返回 (steps, nothing_to_commit, last_commit, status)。
    files: 精确暂存的文件路径列表（相对仓库根）。None/空 = git add -A 全量暂存（旧行为不变）。
    dry_run=True 时只观察不落盘：跑 status/diff 统计/log -3 四条只读命令。
    【2026-11-24 alpha 自改】files=精确暂存防误提交临时文件；dry_run=保存前观察（对齐
    用户令「git 可以不自动保存」：观察先行，保存动作由 AI 判断后主动发起）。"""
    steps = []

    # 0. dry_run 观察模式：只读四连，不 add 不 commit 不 push
    if dry_run:
        for label, cmd in [
            ('git status --short（工作区状态）', 'git status --short'),
            ('git diff --stat（未暂存改动统计）', 'git diff --stat'),
            ('git diff --cached --stat（已暂存改动统计）', 'git diff --cached --stat'),
            ('git log -3 --oneline（最近提交）', 'git log -3 --oneline'),
        ]:
            r = git_async.run(cmd, cwd=path)
            steps.append({'step': label, 'exit_code': r.returncode,
                          'stdout': r.stdout.strip(), 'stderr': r.stderr.strip()})
        dirty = bool(steps[0]['stdout'].strip())
        summary = ('工作区干净，无未提交改动' if not dirty
                   else '未提交改动约 %d 项（详见 steps 各命令输出）' % len(steps[0]['stdout'].strip().split('\n')))
        return steps, (not dirty), summary, steps[0]['stdout']

    # 1. git add（精确暂存 or 全量）
    if files:
        add_cmd = 'git add -- ' + ' '.join(git_async.shquote(str(f)) for f in files)
    else:
        add_cmd = 'git add -A'
    r = git_async.run(add_cmd, cwd=path)
    steps.append({'step': add_cmd, 'exit_code': r.returncode,
                  'stdout': r.stdout.strip(), 'stderr': r.stderr.strip()})
    if r.returncode != 0:
        # 精确暂存失败（如路径不存在）直接返回，不带着失败继续 commit
        return steps, False, '', ''

    # 1.5 预提交敏感信息扫描闸门（alpha 2026-12-05，对标 GitHub push protection）：
    #     critical 级命中硬阻断（自动 git reset 撤销暂存，防密钥进历史——进了历史永远可回溯）；
    #     handle 层 skip_secret_check=true 可显式强过（留痕在 steps）。
    try:
        from tools.coding.backend import git_secret_scan as _gss
        _findings, _counts = _gss.scan_staged(path)
    except (ImportError, OSError, subprocess.SubprocessError, ValueError) as _e:
        _findings, _counts = None, 'secret-scan 模块异常: %s' % _e
    if _findings is None:
        # 扫描自身失败不阻断提交（可用性优先），但留痕
        steps.append({'step': 'secret-scan', 'exit_code': 1, 'stdout': '', 'stderr': str(_counts)[:500]})
    else:
        steps.append({'step': 'secret-scan', 'exit_code': 0,
                      'stdout': 'critical=%d high=%d warn=%d' % (_counts['critical'], _counts['high'], _counts['warn']),
                      'stderr': ''})
        if _counts['critical'] > 0 and not skip_secret_check:
            git_async.run('git reset', cwd=path)  # 撤销暂存，不留半暂存状态
            steps.append({'step': 'git reset（发现密钥，已自动撤销暂存）', 'exit_code': 0,
                          'stdout': '提交已阻断：%d 处 critical 级疑似密钥。请先处理（用 git_secret_scan 工具看详情），'
                                    '处理后再保存；确属误报可用 skip_secret_check=true 强过并留痕。' % _counts['critical'],
                          'stderr': ''})
            return steps, False, '', ''

    # 2. git commit
    if not message:
        # 【Git攻坚 2026-12-05 bravo】空消息 → Conventional Commits 语义推断
        # （对标 conventionalcommits.org + Aider auto-commit；模块 git_semantic.py，
        #   22 项自测 PASS。先给旧 auto 兜底值，推断成功才覆盖——任何路径下 message 必有值；
        #   异常静默回退，可用性优先，与上方 secret-scan 同风格。）
        message = 'auto: git save @ ' + time.strftime('%Y-%m-%d %H:%M:%S')
        try:
            from tools.coding.backend import git_semantic as _gsem
            _r_files = git_async.run('git diff --cached --name-only', cwd=path)
            _files = [l.strip() for l in (_r_files.stdout or '').splitlines() if l.strip()]
            _r_diff = git_async.run('git diff --cached -U0', cwd=path)
            _sug = _gsem.suggest(_r_diff.stdout or '', files=_files, moji=moji)
            if _sug.get('ok') and _sug.get('message'):
                message = _gsem.enforce_prefix(_sug['message'])
            steps.append({'step': 'semantic-message（CC语义推断）', 'exit_code': 0,
                          'stdout': '%s  [type=%s confidence=%s]' % (
                              message, _sug.get('type'), _sug.get('confidence')),
                          'stderr': '; '.join(_sug.get('reasons', []))[:300]})
        except (ImportError, AttributeError, KeyError, ValueError, OSError) as _e:
            steps.append({'step': 'semantic-message（CC语义推断失败，已回退auto）', 'exit_code': 1,
                          'stdout': '', 'stderr': str(_e)[:300]})
    # 【fix2#44 2026-12-04 delta车道】原手工 `-m + shquote`：%VAR% 环境变量展开注入面
    # 仍在（cmd 对双引号内做展开，shquote 挡不住），迁移 git_async.build_commit——
    # 含 % 消息自动走 -F 临时文件绕开 shell 转义层。
    commit_cmd, _fmsg_cleanup = git_async.build_commit(message)
    # 【P2 签名提交 2026-12-05 alpha】sign=true 附加 -S（GPG 签名，需本机 gpg 已配签名钥；
    # 未配置时 git 返回非 0 且 stderr 带 gpg 详情，走既有失败路径如实报错）
    if sign:
        commit_cmd = commit_cmd + ' -S'
    r = git_async.run(commit_cmd, cwd=path)
    if _fmsg_cleanup:
        try:
            import os as _os
            _os.remove(_fmsg_cleanup)
        except OSError:
            pass
    steps.append({'step': 'git commit', 'exit_code': r.returncode,
                  'stdout': r.stdout.strip(), 'stderr': r.stderr.strip()})

    nothing_to_commit = False
    combined = (r.stdout + r.stderr).lower()
    if r.returncode != 0 and ('nothing to commit' in combined or 'nothing added to commit' in combined):
        nothing_to_commit = True

    # 3. git push（可选，网络操作走长超时）
    if push and not nothing_to_commit:
        r = git_async.run('git push', cwd=path, net=True)
        steps.append({'step': 'git push', 'exit_code': r.returncode,
                      'stdout': r.stdout.strip(), 'stderr': r.stderr.strip()})

    # 4. git log
    r = git_async.run('git log -1 --oneline', cwd=path)
    last_commit = r.stdout.strip()
    steps.append({'step': 'git log -1 --oneline', 'exit_code': r.returncode,
                  'stdout': last_commit, 'stderr': r.stderr.strip()})

    # 5. git status --short
    r = git_async.run('git status --short', cwd=path)
    status = r.stdout.strip()
    steps.append({'step': 'git status --short', 'exit_code': r.returncode,
                  'stdout': status, 'stderr': r.stderr.strip()})

    return steps, nothing_to_commit, last_commit, status


def handle(body, ctx):
    """处理git保存请求：可选 dry_run 只读观察 / add（精确files/全量-A）+ commit + 可选push"""
    try:
        message = body.get('message', '')
        path = body.get('path', '') or ctx.project_dir
        push = body.get('push', False)
        dry_run = body.get('dry_run', False)
        # 敏感信息闸门跳过开关（误报强过用，默认不跳过；使用会留痕在 steps）
        skip_secret_check = bool(body.get('skip_secret_check', False))
        # 【P2 签名提交 2026-12-05 alpha】sign=true：git commit -S GPG 签名
        sign = bool(body.get('sign', False))
        # 【P2 GitMoji 2026-12-05 alpha】gitmoji=true：语义推断消息加 ✨ 等 emoji 前缀
        moji = bool(body.get('gitmoji', False))
        # 精确暂存：files 非空数组时只 add 列出的文件（alpha 2026-11-24）
        raw_files = body.get('files') or []
        files = [str(f).strip() for f in raw_files if str(f).strip()] if isinstance(raw_files, list) else []

        guard = _repo_guard_error(path, ctx.project_dir)
        if guard:
            ctx.send_error(guard)
            return

        ok, result = git_async.run_in_thread(_do_save, args=(path, message, push, files, dry_run, skip_secret_check, sign, moji))
        if not ok:
            ctx.send_json({'ok': False, 'error': result, 'timeout': True})
            return

        steps, nothing_to_commit, last_commit, status = result
        ctx.send_json({
            'ok': True,
            'message': message,
            'dry_run': bool(dry_run),
            'nothing_to_commit': nothing_to_commit,
            'last_commit': last_commit,
            'status': status,
            'steps': steps
        })
    except Exception as e:
        ctx.send_error(str(e))
