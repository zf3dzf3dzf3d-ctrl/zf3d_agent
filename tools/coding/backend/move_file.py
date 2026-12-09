#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""move_file - 移动/重命名文件"""
import os
import shutil


TOOL_META = {
    'capability': ['fs'],
    'risk': 'medium',
    'rw': 'w',
    'idempotent': False,
    'scope': '文件/目录移动重命名（shutil.move，项目内）',
}

TOOL_NAME = 'move_file'


def handle(body, ctx):
    try:
        moves = body.get('moves')
        if not moves:
            src = body.get('src', '')
            dst = body.get('dst', '')
            if not src or not dst:
                ctx.send_error('src and dst are required')
                return
            moves = [{'src': src, 'dst': dst}]

        overwrite = body.get('overwrite', False)
        results = []
        ok_count = 0

        for m in moves:
            src = m.get('src', '')
            dst = m.get('dst', '')
            try:
                # 【P0-5 安全接线 2026-12-04】系统目录守卫改为 fail-closed（原 except: pass
                # 是 fail-open：守卫抛错=本次移动完全裸奔，违反 AGENTS.md 2a 授权类 fail-closed）
                try:
                    from security import is_blocked_system_path
                    if is_blocked_system_path(src, for_write=True) or is_blocked_system_path(dst, for_write=True):
                        results.append({'src': src, 'dst': dst, 'ok': False, 'error': 'Blocked: system directory'})
                        continue
                except Exception as _e:
                    results.append({'src': src, 'dst': dst, 'ok': False,
                                    'error': 'Blocked: 路径守卫不可用，fail-closed 拒绝移动: %r' % _e})
                    continue
                # 【P0-5 安全接线 2026-12-04】私有目录两端禁移：move 可把 private/api_keys.json
                # 搬出私目录，搬出后 egress 只认 private/ 字样的拦截随之失效（egress_gate._PRIVATE_FILE_REF）。
                # is_private 无白名单例外（_private_guard.py 明示），move 亦不设例外——
                # 记忆/日志类落私有目录走各自专用通道，不走 move_file。
                try:
                    from tools.coding.backend import _private_guard as _pv
                    if _pv.is_private(src) or _pv.is_private(dst):
                        results.append({'src': src, 'dst': dst, 'ok': False,
                                        'error': 'Blocked: 私有目录禁止移动（两端均不可涉及 private/ 与 server/private/）'})
                        continue
                except Exception as _e:
                    results.append({'src': src, 'dst': dst, 'ok': False,
                                    'error': 'Blocked: 私有目录守卫不可用，fail-closed 拒绝移动: %r' % _e})
                    continue
                # 【P0-5 安全接线 2026-12-04】目标过 pathguard：项目外拒绝（含 'auto'——
                # 与 write.py P0#8 同口径，不再「自动放行+永久白名单」），堵住把文件移出
                # 项目的出口。源端不设 pathguard：外部文件移入项目不构成出域，写入侧闸已兜。
                try:
                    from tools.coding.backend import _pathguard as _pg_mv
                    _okp, _whyp = _pg_mv.check(dst)
                    if not _okp or _whyp == 'auto':
                        if _whyp == 'auto':
                            try:
                                _d = os.path.dirname(os.path.abspath(str(dst)))
                                _wl = getattr(_pg_mv, '_whitelist', None)
                                if _wl is not None and _d in _wl:
                                    _wl.remove(_d)
                                    _save = getattr(_pg_mv, '_save_whitelist', None)
                                    if callable(_save):
                                        _save()
                            except Exception:
                                pass  # 白名单回滚失败不影响拒绝主逻辑
                            _whyp = ('项目外路径已拒绝移动（P0#8 收紧：路径守卫不再自动放行）。'
                                     '确需移动到项目外请先用 ask_user 征得用户明确同意。')
                        results.append({'src': src, 'dst': dst, 'ok': False,
                                        'error': 'Blocked: %s' % _whyp})
                        continue
                except Exception as _e:
                    results.append({'src': src, 'dst': dst, 'ok': False,
                                    'error': 'Blocked: pathguard 不可用，fail-closed 拒绝移动: %r' % _e})
                    continue
                # 文件保护闸门：移动 = 源被删 + 目标被写，两侧都查（守卫不可用同改 fail-closed）
                try:
                    from tools.coding.backend import _file_protect as _fprot
                    _blocked = None
                    for _p in (src, dst):
                        ok, err = _fprot.check_write(_p)
                        if not ok:
                            _blocked = err
                            break
                    if _blocked:
                        results.append({'src': src, 'dst': dst, 'ok': False, 'error': _blocked})
                        continue
                    # 【根目录垃圾治理 2026-12-05 bravo】目标路径段名健康查（句读/超长
                    # 整句名硬拦——dst makedirs 建目录是整句垃圾目录的制造源之一；
                    # 规则单源 _path_guard.py）
                    try:
                        from tools.coding.backend import _path_guard as _pgm
                        _perr = _pgm.path_segment_issue(dst)
                        if _perr:
                            results.append({'src': src, 'dst': dst, 'ok': False, 'error': _perr})
                            continue
                    except Exception:
                        pass
                    # 【2026-11-22 L0 写入端扩面】目标名卫生查（畸形文件名/根层提醒）
                    _ok3, _err3 = _fprot.hygiene_check(dst, None, is_new=not os.path.exists(dst))
                    if not _ok3:
                        results.append({'src': src, 'dst': dst, 'ok': False, 'error': _err3})
                        continue
                except Exception as _e:
                    results.append({'src': src, 'dst': dst, 'ok': False,
                                    'error': 'Blocked: 文件保护闸不可用，fail-closed 拒绝移动: %r' % _e})
                    continue
                if not os.path.exists(src):
                    results.append({'src': src, 'dst': dst, 'ok': False, 'error': 'Source not found'})
                    continue
                if os.path.exists(dst) and not overwrite:
                    results.append({'src': src, 'dst': dst, 'ok': False, 'error': 'Destination exists (overwrite=False)'})
                    continue
                dst_dir = os.path.dirname(dst)
                if dst_dir and not os.path.isdir(dst_dir):
                    os.makedirs(dst_dir, exist_ok=True)
                shutil.move(src, dst)
                results.append({'src': src, 'dst': dst, 'ok': True})
                ok_count += 1
            except Exception as e:
                results.append({'src': src, 'dst': dst, 'ok': False, 'error': str(e)})

        # 【2026-11-22 账本补记】移动 = git 视角的 D(源)+新(目标)，两端都入 pending 账本，
        # 否则选择性快照（P1-1 Phase B）会漏掉移动产生的改动。旁路，失败静默。
        try:
            _ok_moves = [r for r in results if r.get('ok')]
            if _ok_moves:
                try:
                    from config import BASE_DIR as _BASE
                except Exception:
                    from tools.coding.backend._changelog import BASE_DIR as _BASE
                from tools.coding.backend.git_save_step import pending_append
                _rels = []
                for _r in _ok_moves:
                    for _p in (_r.get('src'), _r.get('dst')):
                        try:
                            _rels.append(os.path.relpath(_p, _BASE).replace(os.sep, '/'))
                        except ValueError:
                            _rels.append(os.path.basename(_p))
                pending_append(_BASE, _rels, chat_id=str(body.get('_chat_id', '') or ''))
        except Exception:
            pass

        ctx.send_json({'ok': True, 'results': results, 'ok_count': ok_count, 'total': len(results)})
    except Exception as e:
        ctx.send_error(str(e))
