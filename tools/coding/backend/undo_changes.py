#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""undo_changes - 撤销本步任务的所有文件改动（依据前端账本记录）。

账本每条记录格式：
  {path, backup_path, op}
  op: 'write'（覆盖写/替换，backup_path 指向 .bak；新建文件 backup_path 为空 → 删除）
      'move'（src/dst 对调还原）
接收 body:
  { changes: [ {path, backup_path?, op, src?, dst?} ] }
返回每个文件的撤销结果清单。
"""
import os
import shutil


TOOL_NAME = 'undo_changes'


def _ctx_project_dir(ctx):
    """尽力从 ctx 提取对话关联项目目录（供撤销边界校验），拿不到返回 ''。"""
    if ctx is None:
        return ''
    for attr in ('project_dir', 'project'):
        try:
            v = getattr(ctx, attr, None)
            if isinstance(v, str) and v:
                return v
            if isinstance(v, dict):
                v = v.get('dir') or v.get('path')
                if isinstance(v, str) and v:
                    return v
        except Exception:
            pass
    try:
        v = ctx.get('project_dir')
        if isinstance(v, str) and v:
            return v
    except Exception:
        pass
    return ''


def _undo_guard(target, project_dir=''):
    """【P0#3 修复 2026-12-04】撤销操作与写操作同级守卫（任一不过即拒绝）。
    原实现只查 is_blocked_system_path 且异常吞掉放行——可覆写 util_enforcement.py
    等只读执法文件、任意删文件（审计 P0#3）。现补三道闸：
      1) 系统路径拦截（异常 = fail-closed 拒绝，不再吞异常放行）
      2) 文件保护 readonly/critical（撤销不得绕过执法文件保护）
      3) 项目边界：目标必须落在软件根或对话项目目录内（合法撤销目标天然在此范围）
    返回 '' = 通过；非空 = 拒绝原因。
    """
    try:
        from security import is_blocked_system_path
        if is_blocked_system_path(target, for_write=True):
            return 'Blocked: system directory'
    except Exception as exc:
        return 'system path check failed (fail-closed): ' + str(exc)
    try:
        from tools.coding.backend import _file_protect as _fprot
        ok, err = _fprot.check_write(target)
        if not ok:
            return 'file protect: ' + str(err or 'protected')
    except Exception as exc:
        # 【v51 PoC 战果 2026-12-04】tests/test_bypass_poc.py G6 实测：本闸原 except-pass，
        # tools 包不可导入时静默跳过=只读执法文件可被 undo 覆写（P0#3 原洞形复活）。
        # 授权类检查按红线 2a 改 fail-closed：守卫不可用=拒绝，而不是绕过。
        return 'file protect check failed (fail-closed): ' + str(exc)
    try:
        _t = os.path.abspath(target)
        roots = []
        if project_dir and os.path.isdir(project_dir):
            roots.append(os.path.abspath(project_dir))
        try:
            from config import BASE_DIR as _BASE
        except Exception:
            from tools.coding.backend._changelog import BASE_DIR as _BASE
        roots.append(os.path.abspath(str(_BASE)))
        for r in roots:
            if _t == r or _t.startswith(r.rstrip(os.sep) + os.sep):
                return ''
        return 'undo target outside allowed roots (project dir / software root)'
    except Exception as exc:
        return 'root check failed: ' + str(exc)


def _undo_write(path, backup_path, project_dir=''):
    """还原写入/替换：有备份→用备份覆盖回去；无备份→删除该新建文件。"""
    try:
        _err = _undo_guard(path, project_dir)
        if _err:
            return {'path': path, 'ok': False, 'error': _err}
        if backup_path and os.path.isfile(backup_path):
            shutil.copy2(backup_path, path)
            return {'path': path, 'ok': True, 'action': 'restored', 'from': backup_path}
        if os.path.isfile(path):
            os.remove(path)
            return {'path': path, 'ok': True, 'action': 'deleted_new_file'}
        return {'path': path, 'ok': True, 'action': 'already_absent'}
    except Exception as exc:
        return {'path': path, 'ok': False, 'error': str(exc)}


def _undo_move(src, dst, project_dir=''):
    """还原移动：把 dst 移回 src。"""
    try:
        _err = _undo_guard(src, project_dir)
        if _err:
            return {'src': src, 'dst': dst, 'ok': False, 'error': 'src: ' + _err}
        _err = _undo_guard(dst, project_dir)
        if _err:
            return {'src': src, 'dst': dst, 'ok': False, 'error': 'dst: ' + _err}
        if not os.path.exists(dst):
            if os.path.exists(src):
                return {'src': src, 'dst': dst, 'ok': True, 'action': 'already_restored'}
            return {'src': src, 'dst': dst, 'ok': False, 'error': 'Moved file missing: ' + dst}
        src_dir = os.path.dirname(src)
        if src_dir and not os.path.isdir(src_dir):
            os.makedirs(src_dir, exist_ok=True)
        if os.path.exists(src):
            return {'src': src, 'dst': dst, 'ok': False, 'error': 'Original path already exists, cannot restore'}
        shutil.move(dst, src)
        return {'src': src, 'dst': dst, 'ok': True, 'action': 'moved_back'}
    except Exception as exc:
        return {'src': src, 'dst': dst, 'ok': False, 'error': str(exc)}


def handle(body, ctx):
    try:
        changes = body.get('changes') or []
        if not changes:
            ctx.send_json({'ok': False, 'error': 'No changes to undo'})
            return

        results = []
        ok_count = 0
        _pdir = _ctx_project_dir(ctx)  # 【P0#3 修复】撤销边界校验的项目根
        # 逆序撤销（后改的先撤），避免互相覆盖
        for item in reversed(changes):
            op = item.get('op', 'write')
            if op == 'move':
                r = _undo_move(item.get('src', ''), item.get('dst', ''), _pdir)
            else:
                r = _undo_write(item.get('path', ''), item.get('backup_path', ''), _pdir)
            if r.get('ok'):
                ok_count += 1
            results.append(r)

        ctx.send_json({
            'ok': True,
            'undone': ok_count,
            'total': len(results),
            'results': results,
            'formatted': '↩️ 撤销完成：{}/{} 成功\n'.format(ok_count, len(results)) + '\n'.join(
                ('  ✅ ' + (r.get('path') or (r.get('src', '') + ' ← ' + r.get('dst', ''))) + ('（' + r['action'] + '）' if r.get('action') else ''))
                if r.get('ok') else
                ('  ❌ ' + (r.get('path') or r.get('src', '')) + '：' + r.get('error', ''))
                for r in results
            )
        })
    except Exception as exc:
        ctx.send_error(str(exc))
