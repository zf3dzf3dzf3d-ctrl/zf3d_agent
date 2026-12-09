#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""file_protect - 文件保护清单管理（readonly 只读 / critical 关键）

用法：
  action=list                                     查看清单
  action=add      path=... level=critical|readonly 加入保护
  action=remove   path=...                         移出保护
  action=level    path=...                         查询单文件级别
  action=anchors  path=... names=a,b,c             登记关键定义锚点
  action=init                                       写入默认清单
  action=rollback  path=...                        从快照恢复关键文件

级别语义：
  readonly  坚决不可动，连写都不发生；shell 改写/删除同样硬拦
  critical  可以改，但必须过多重验证（写前内容检查 + 写后回读比对），
           失败即拒绝并自动回滚，不会留下半坏文件
"""
import os
import sys  # 【fix2#4 P0#4 2026-12-04】桌面确认降级路径 print(file=sys.stderr) 需要

from tools.coding.backend import _file_protect as fp


TOOL_META = {
    'capability': ['fs', 'meta'],
    'risk': 'medium',
    'rw': 'w',
    'idempotent': False,
    'scope': '文件保护名单/锚点/回滚配置（protected_files.json）',
}

TOOL_NAME = 'file_protect'


def handle(body, ctx):
    action = str(body.get('action') or 'list').strip().lower()
    try:
        if action == 'list':
            data = fp.list_all()
            data['ok'] = True
            ctx.send_json(data)
            return

        if action == 'init':
            ctx.send_json({'ok': True, 'result': fp.init_default(), 'list': fp.list_all()})
            return

        if action in ('add', 'level', 'remove', 'anchors', 'rollback'):
            path = body.get('path') or body.get('paths')
            if isinstance(path, list):
                path = path[0] if path else ''
            path = str(path or '').strip()
            if not path:
                ctx.send_error('path is required')
                return
            # 相对路径按项目根解析
            if not os.path.isabs(path):
                path = os.path.join(fp.PROJECT_ROOT, path)
            path = os.path.normpath(path)

            if action == 'add':
                level = str(body.get('level') or 'critical').strip().lower()
                ctx.send_json({'ok': True, 'result': fp.add(path, level)})
                return

            if action == 'level':
                lvl = fp.level_of(path)
                ctx.send_json({'ok': True, 'path': path, 'level': lvl,
                               'protected': lvl is not None})
                return

            if action == 'remove':
                # 兼容绝对/相对两种写法：两种形态都试删
                rel = os.path.relpath(path, fp.PROJECT_ROOT).replace('\\', '/')
                # 【fix2#4 P0#4 修复 2026-12-04】删除 __human_force 伪装通道（审计复验：
                # 工具参数通道无下划线键剥离实现，模型可在 tool_calls.arguments 里直传
                # __human_force 一键自解保护=假修复）。新语义：AI 传 force 一律需过
                # require_desktop_confirm 桌面真人确认（tkinter 弹窗，异常/超时 fail-closed），
                # 确认通过才允许 force 移除执法保护条目；确认组件不可用时维持拒绝。
                force = False
                _req = str(body.get('force') or '').strip().lower()
                if _req in ('1', 'true', 'yes', 'on'):
                    _ok = False
                    try:
                        try:
                            from util_desktop_confirm import require_desktop_confirm
                        except ImportError:
                            # server/ 不是包：照 _egress 桥范式，项目根 sys.path 尾插后按
                            # 模块名导入（append 不 insert(0)，防同名单劫持面，同 #106 口径）
                            _root = os.path.dirname(os.path.dirname(
                                os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
                            if _root not in sys.path:
                                sys.path.append(_root)
                            from util_desktop_confirm import require_desktop_confirm
                        _ok = require_desktop_confirm(
                            '请求解除文件执法保护：%s\n（AI 声称已征得用户同意，请人工确认）' % path,
                            endpoint='file_protect.remove')
                    except Exception as _e:
                        _ok = False
                        print('[file_protect] 桌面确认组件异常(%s)，按拒绝处理(fail-closed)' % _e,
                              file=sys.stderr)
                    if not _ok:
                        ctx.send_json({
                            'ok': False,
                            'error': ('解除执法保护条目需要人工确认：AI 不可自解保护（审计 P0#4）。'
                                      '桌面真人确认未通过或不可用——请在管理 UI 的文件保护面板人工操作，'
                                      '或在用户确认后重新触发桌面弹窗。'),
                            'need_human': True, 'path': path, 'rel': rel})
                        return
                    force = True
                removed = fp.remove(path, force=force)
                if not removed.get('removed') and not force:
                    removed = fp.remove(rel)
                ctx.send_json({'ok': True, 'result': removed, 'forced': force})
                return

            if action == 'anchors':
                names = body.get('names') or body.get('anchors')
                ctx.send_json({'ok': True, 'result': fp.set_anchors(path, names)})
                return

            if action == 'rollback':
                res = fp.rollback(path)
                ctx.send_json({'ok': bool(res.get('ok')), 'result': res})
                return

        ctx.send_error('unknown action: %s' % action)
    except Exception as exc:
        ctx.send_error(str(exc))
