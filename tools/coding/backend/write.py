#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""write - Write text files with bounded automatic backups."""

import os

from tools.coding.backend._backup import create_backup
from tools.coding.backend import git_async

TOOL_NAME = 'write'

# 本次请求的对话项目目录（handle 里注入，供 _write_file 白名单校验）
_CTX_PROJECT_DIR = {}


def _auto_checkpoint(results, chat_id=''):
    """写操作成功后自动 git 暂存（旁路，失败静默）。

    【2026-09-10 延迟合并提交】执行期只 git add -A 暂存 + 把改动文件记入
    pending 清单，不再逐次 commit；本轮回答结束（self_check finish 终点
    快照）时一次性提交。一轮对话改 100 个文件也只产出 1 个 git 提交。
    """
    try:
        ok_paths = [r['path'] for r in (results or []) if r.get('path') and 'error' not in r]
        if not ok_paths:
            return
        project_dir = None
        try:
            from config import BASE_DIR
            project_dir = BASE_DIR
        except Exception:
            from tools.coding.backend._changelog import BASE_DIR
            project_dir = BASE_DIR
        if not project_dir or not os.path.isdir(project_dir):
            return
        def _g(cmd):
            return git_async.run(cmd, cwd=project_dir)
        # 【2026-09-20 并发隔离】不再 git add -A（会把其他并发会话的在途文件
        # 也暂存进来）；write 执行期只记 pending 清单，add 留给终点快照按
        # 本对话文件清单选择性执行。chat_id 此处拿不到，pending 先入共享
        # 账，由 finish 侧 legacy 兼容逻辑兜底收取。
        from tools.coding.backend.git_save_step import pending_append
        # 【2026-09-20 并发隔离】补传 chat_id：pending 清单进本对话专属账本
        # 【2026-11-22 账本改造】存仓库相对路径（原存 basename 无法还原路径，
        # 选择性快照 P1-1 Phase B 依赖相对路径 add）；替换模块经 write 复用同一函数，一并生效
        _rels = []
        for _p in ok_paths:
            try:
                _rels.append(os.path.relpath(_p, project_dir).replace(os.sep, '/'))
            except Exception:
                _rels.append(os.path.basename(_p))
        pending_append(project_dir, _rels, chat_id=str(chat_id or ''))
    except Exception:
        pass


def _write_file(path, content, project_dir='', lint_policy='warn'):
    if not path:
        return {'path': path, 'error': 'No path specified'}
    # 【根目录垃圾治理 2026-12-05 bravo】路径段名健康查（L0 制造端第一道闸，先于一切
    # 归一化/白名单逻辑）：句读字符/超长整句段名硬拦——历史实锤「又乱了。停下，深呼吸。…」
    # 整句自我指令被误作路径建目录躺根目录。规则单源 tools/coding/backend/_path_guard.py。
    try:
        from tools.coding.backend import _path_guard as _pgs
        _serr = _pgs.path_segment_issue(path)
        if _serr:
            return {'path': path, 'error': _serr, 'path_guard': 'segment_name_rejected'}
    except Exception:
        pass  # 守卫缺失不阻断正常写入（辅助层 fail-open，硬底线仍有下游闸门）
    # 【2026-11-19 基址归一化修复】相对路径一律相对项目根解析。
    # 根因：server 进程 cwd=server/，Python 相对路径按 cwd 解析，
    # 导致 write_file 写"相对路径"实际落到 server/ 下（落盘假成功根因）。
    # 归一化必须在所有闸门（pathguard/file_protect/preflight）之前，
    # 保证守卫层与 I/O 层解析到同一文件位置。
    # 【2026-11-23 项目基准修复】"项目根"改为优先取对话关联项目目录
    # （与 read/tree_dir/run 的取基准一致），修"读的是项目文件、写的却落本体
    # 安装目录"的分裂；未关联项目或目录失效时回退软件根目录。
    # 【2026-11-23 并发安全】project_dir 由 handle 按请求显式传参：模块级
    # _CTX_PROJECT_DIR 是跨线程共享 dict，并发对话互相 clear/注入会让相对
    # 路径解析到别人的项目（改动前该竞态只污染白名单中心，无害；基准修复后
    # 会写错目录）。取值一律走本函数参数，dict 仅作外部观察兼容保留。
    _raw_path = str(path or '')  # 【P0#2 修复 2026-12-04】保存 join 绝对化之前的原始传入值——穿越检测必须用它
    if not os.path.isabs(path):
        _base = project_dir or ''
        if not _base or not os.path.isdir(_base):
            try:
                from config import BASE_DIR as _BASE
            except Exception:
                from tools.coding.backend._changelog import BASE_DIR as _BASE
            _base = _BASE
        path = os.path.join(_base, path)
    try:
        from security import is_blocked_system_path
        if is_blocked_system_path(path, for_write=True):      # 写操作：密钥库允许代填，其余私有路径照拦
            return {'path': path, 'error': 'Blocked: system directory is not writable'}
    except Exception:
        pass
    # 【2026-09-09 路径白名单】写入必须落在软件发布版目录或对话关联项目目录内。
    # 事故：模型路径幻觉把半成品写到了 F:\朱峰后续社区…（发布版路径多打两个字），
    # 在 F 盘根误建整棵目录树。白名单从根上杜绝：目录都建不出来，文件更写不进去。
    _warn = ''
    # 【2026-12-02 修复·相对路径穿越】相对路径解析后落出项目根 = 拒绝+自纠指引。
    # 背景：_pathguard.check 对项目外路径只做「自动放行+日志」（针对绝对路径外部
    # 项目的历史设计），对 ../ 相对路径同样放行（2026-12-02 审计PoC：
    # ../poc_bravo_escape.txt 写穿项目根）。_pathguard.py 为只读保护文件不可改，
    # 故在本调用方补这一层；绝对路径行为不变（auto 放行+日志）。
    _raw = _raw_path  # 【P0#2 修复】原 `_raw = str(path)` 取的是 L80 已 join 绝对化后的值，isabs 恒真 → 穿越检查成死代码（审计 P0#2）；改用原始传入值后相对路径 ../ 穿越重新被拦
    _pd = project_dir or os.getcwd()
    if _pd and _raw and (not os.path.isabs(_raw)):
        _esc = os.path.abspath(os.path.join(_pd, _raw))
        _root = os.path.abspath(_pd)
        _root_sep = _root.rstrip(chr(92) + '/') + os.sep
        if not (_esc == _root or _esc.startswith(_root_sep)):
            return {'path': path,
                    'error': ('相对路径 "%s" 解析后落在项目根（%s）之外，已拒绝写入。'
                              '请改用项目根内的相对路径（如 docs/xxx.md）；'
                              '确需写项目外请先用 ask_user 征得用户同意。' % (path, _root)),
                    'path_guard': 'relative_escape_rejected'}
    try:
        from tools.coding.backend import _pathguard as _pg
        ok, err = _pg.check(path, project_dir)
        if not ok:
            return {'path': path, 'error': err}
        if err == 'auto':
            # 【P0#8 修复 2026-12-04】pathguard 对项目外路径「自动放行+永久白名单」=守卫零拦截
            # （审计 P0#8，_pathguard.py 本体只读保护不可改，在调用方收紧）。
            # 处置：拒绝写入 + 回滚 check() 刚落盘的白名单条目 + 自纠指引。
            try:
                _d = os.path.dirname(os.path.abspath(str(path)))
                _wl = getattr(_pg, '_whitelist', None)
                if _wl is not None and _d in _wl:
                    _wl.remove(_d)
                    _save = getattr(_pg, '_save_whitelist', None)
                    if callable(_save):
                        _save()
            except Exception:
                pass  # 回滚失败不影响拒绝主逻辑
            return {'path': path,
                    'error': ('项目外路径已拒绝写入（P0#8 收紧：路径守卫不再自动放行）。'
                              '确需写入项目外请先用 ask_user 征得用户明确同意，并将目标目录'
                              '加入用户授权白名单后再操作。'),
                    'path_guard': 'outside_rejected'}
        # 【minor 清理 2026-12-04】原第二 `if err=='auto'` 分支（2026-11-23 文案修复）
        # 在上方 P0#8 硬拒 return 后永不可达（bravo 互审指出死代码）；剩余 err 文案
        # （越界提示等非阻断类）直接落 _warn：
        if err:
            _warn = err  # 越界提示等其他文案（不阻断）
    except Exception:
        pass
    # 文件保护闸门：readonly 硬拦 / critical 多重校验
    _fprot = None  # 【修复 2026-12-04·foxtrot车道】import 失败时 except 只重置 _prot_snapshot，下方写后回读校验仍引用 _fprot.level_of → NameError：文件实际已写成功却整单报 error（且 _mustread 登记不一致）。预置 None + 回读处判空：保护层缺失=降级为无保护校验，写操作本身不因保护层缺失而假失败
    try:
        from tools.coding.backend import _file_protect as _fprot
        ok, err = _fprot.check_write(path)
        if not ok:
            return {'path': path, 'error': err}
        _prot_snapshot = _fprot.make_snapshot(path) if _fprot.level_of(path) == 'critical' else None
        ok, err = _fprot.precheck(path, content)
        if not ok:
            return {'path': path, 'error': 'file protect rejected: ' + err,
                    'protected': True, 'restored': False}
    except Exception:
        _prot_snapshot = None
    # 【2026-11-22 L0 写入端扩面】卫生四查对所有写入默认生效（与保护清单解耦）：
    # ①乱码/损坏内容 ②空新文件 ③畸形文件名 ④根层白名单外新文件提醒。
    # "写完必须审核"的机械落点——普通新建文件也过检，不再只保护清单内文件。
    try:
        from tools.coding.backend import _file_protect as _fprot_hyg
        _ok2, _err2 = _fprot_hyg.hygiene_check(path, content, is_new=not os.path.isfile(path))
        if not _ok2:
            return {'path': path, 'error': 'hygiene rejected: ' + _err2, 'hygiene': True}
        if _err2:
            _warn = (_warn + ' | ' + _err2) if _warn else _err2
    except Exception:
        pass
    # 预检闸门：语法不过拒写
    try:
        from tools.coding.backend import _preflight
        ok, err = _preflight.check_syntax(path, content)
        if not ok:
            return {'path': path, 'error': 'preflight rejected: ' + err}
    except Exception:
        pass
    # 【三期 G3 bravo 2026-12-06】JS 语法门（对标 Aider auto-lint / Claude Code lint 回路）：
    # py 家族上面 _preflight 已硬拦；此处补 .js/.mjs/.cjs——lint_policy='warn'（默认）只警告
    # 不拦写（node 缺失/超时/skip 一律放行，绝不因检查器缺失卡写入），'auto_rollback' 破损拒写。
    if str(path).lower().endswith(('.js', '.mjs', '.cjs')):
        try:
            from tools.coding.backend import _lintcheck as _lc
            _jst, _jsd = _lc.syntax_check(content, path)
            _jallow, _jwarn = _lc.decide(lint_policy if lint_policy in ('warn', 'auto_rollback') else 'warn', _jst, _jsd)
            if not _jallow:
                return {'path': path, 'error': _jwarn, 'syntax_gate': _jst}
            if _jwarn:
                _warn = (_warn + ' | ' + _jwarn) if _warn else _jwarn
        except Exception:
            pass  # 检查器故障绝不阻断写入主链路
    try:
        backup_path = create_backup(path) if os.path.isfile(path) else None
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        # 【统一接线 2026-12-06 bravo·组4cac】write 通道接 patch_engine 事务链：
        # 新建文件 + 已存在且探测编码为 utf-8/ascii/utf-8-sig 的文件 → apply_ops_tx
        # （WAL 事务 + fsync + 守卫 + WAL committed + 崩溃可 recover_wal + undo_tx）；
        # GBK/big5 等非 UTF-8 → 原链路（防引擎 _fsync_write 恒 utf-8 静默转码，回归
        # 2026-12-04 foxtrot 编码修复红线）。eol_normalize=False：AI 写什么落什么，
        # 不做行尾画像回写（write 通道字节精确红线，2026-12-05 alpha 精度攻坚语义）。
        _wenc = 'utf-8'
        if os.path.isfile(path):
            try:
                from tools.coding.backend import _encoding as _encmod
                _wenc, _okd = _encmod.detect_encoding(path)
            except Exception:
                _wenc = 'utf-8'
        _via_engine = (not os.path.isfile(path)) or (
            str(_wenc).lower().replace('_', '-') in ('utf-8', 'ascii', 'utf-8-sig'))
        if _via_engine:
            try:
                from tools.coding.backend import patch_engine as _pe
                _op = {'op': 'add' if not os.path.isfile(path) else 'write',
                       'path': path, 'content': content}
                # project_dir=None：引擎不做二次边界复查——write 上游 path_guard
                # （P0#8 outside_rejected/白名单）已完成边界授权，此处用 getcwd()
                # 复查会因工具进程 CWD 与项目根不一致产生假阳性 escape（实测踩坑）。
                _txr = _pe.apply_ops_tx([_op], project_dir=None,
                                        lint_policy='warn',
                                        create_backup=bool(backup_path),
                                        eol_normalize=False)
                if getattr(_txr, 'ok', False):
                    return {
                        'path': path,
                        'size': os.path.getsize(path),
                        'backup': bool(backup_path),
                        'backup_path': backup_path,
                        'engine_tx': _txr.tx_id,
                        **({'path_warning': _warn} if _warn else {}),
                        **({'protect_level': 'critical'} if _prot_snapshot else {}),
                    }
                # 引擎失败 → 回落原链路（原行为兜底，不倒退）
                _warn = (_warn + ' | engine fallback: ' + str(getattr(_txr, 'error', ''))) if _warn \
                    else 'engine fallback: ' + str(getattr(_txr, 'error', ''))
            except Exception as _pex:
                _warn = (_warn + ' | engine fallback: ' + repr(_pex)) if _warn \
                    else 'engine fallback: ' + repr(_pex)
        with open(path, 'w', encoding=_wenc, newline='') as file:
            file.write(content)
        # 写后回读比对（仅 critical）：不一致自动回滚
        # 【修复 2026-12-04·foxtrot车道】_fprot 可能为 None（保护模块导入失败降级），
        # 直接 level_of() 会 NameError 使已成功的写入被误报为 error
        if _prot_snapshot or (_fprot is not None and _fprot.level_of(path) == 'critical'):
            try:
                ok, err = _fprot.verify_after_write(path, content)
                if not ok:
                    rb = _fprot.rollback(path)
                    return {'path': path, 'error': 'file protect rejected: ' + err,
                            'protected': True, 'restored': bool(rb.get('ok')),
                            'restore_detail': rb}
            except Exception:
                pass
        return {
            'path': path,
            'size': os.path.getsize(path),
            'backup': bool(backup_path),
            'backup_path': backup_path,
            **({'path_warning': _warn} if _warn else {}),
            **({'protect_level': 'critical'} if _prot_snapshot else {}),
        }
    except Exception as exc:
        return {'path': path, 'error': str(exc)}


def handle(body, ctx):
    # 对话项目目录按请求取一次本线程局部值，全程显式传参（并发安全见 _write_file 注释）；
    # 模块级 dict 仅作外部观察兼容保留
    _pd = getattr(ctx, 'project_dir', None) or ''
    _CTX_PROJECT_DIR.clear()
    _CTX_PROJECT_DIR['dir'] = _pd
    files = body.get('files')
    if not files:
        files = [{'path': body.get('path', ''), 'content': body.get('content', '')}]

    # 【M1.3 能力策略】fs.write：用户规则 deny 即拒；ask 须带审批票据（_policy_ticket）。
    # 策略模块缺失属于授权类检查失效，fail-closed 拒绝写入。
    try:
        import hashlib as _hl
        from util_policy import get_default_engine, check_tool_call, project_rel
    except ImportError as _ipe:
        ctx.send_json({'ok': False, 'error': '能力策略模块缺失，fail-closed 拒绝写入: %s' % _ipe})
        return
    _pol_engine = get_default_engine()
    for _pf in files:
        _pp = str(_pf.get('path', ''))
        _pol_params = {'path': _pp, 'op': 'write',
                       'sha16': _hl.sha256(str(_pf.get('content', '')).encode('utf-8')).hexdigest()[:16]}
        # 规则按项目根相对路径书写：绝对/相对写法统一归一化后再判定
        _ok, _reason, _dec = check_tool_call(_pol_engine, 'fs.write', project_rel(_pp), _pol_params, body)
        if not _ok:
            ctx.send_json({'ok': False, 'path': _pp, 'error': '[能力策略] ' + _reason,
                           'policy': {'action': getattr(_dec, 'action', ''),
                                      'layer': getattr(_dec, 'layer', '')}})
            return

    _lint_pol = str(body.get('lint_policy', 'warn') or 'warn')  # 【三期 G3】JS 语法门策略：warn 默认/auto_rollback 拒写
    results = [_write_file(item.get('path', ''), item.get('content', ''), _pd, _lint_pol) for item in files]
    # 【2026-11-23】前端传来的项目路径无效时（如项目在未挂载的盘符上），ToolContext
    # 已静默回退软件根目录——必须把这件事告诉 AI，否则它以为写进了项目文件夹。
    _pd_note = getattr(ctx, 'project_dir_note', '') or ''
    if _pd_note:
        for r in results:
            if r.get('path'):
                r['path_warning'] = (r['path_warning'] + ' | ' + _pd_note) if r.get('path_warning') else _pd_note
    # 变更溯源记账（旁路，失败静默）+ 自动 checkpoint
    try:
        from tools.coding.backend import _changelog
        for r in results:
            if r.get('path') and 'error' not in r:
                _changelog.record_change(body.get('_chat_id', ''), 'write', r['path'], r.get('backup_path') or '')
        _auto_checkpoint(results, chat_id=body.get('_chat_id', ''))
    except Exception:
        pass
    # 【fix3#96 2026-12-04 echo车道】改必读闸门接入 write 成功路径（审计#96「修一半=没修」）：
    # _mustread.mark 此前零调用方——write 改完的文件从未登记待确认，收尾检查形同虚设。
    # 现写入成功即登记（旁路静默），chat_id 绑定记账会话防跨会话互销。
    try:
        from tools.coding.backend import _mustread
        for r in results:
            if r.get('path') and 'error' not in r:
                _mustread.mark(r['path'], tool='write', chat_id=str(getattr(ctx, 'chat_id', '') or ''))  # 【v52#96】服务端注入，不信模型可控 body
    except Exception:
        pass
    # 【alpha 2026-12-05 编辑精度攻坚】写侧读指纹失联：写入成功即清除 _readguard
    # 读指纹（forget_path），保证「写后回读验证」永不误拦。mtime_ns 变化时守卫本
    # 会自动放行，此为双保险：覆盖 mtime 精度异常/同毫秒回写等指纹未变场景。
    # 键经 _readguard._key() 归一化，与本侧路径形态必命中同一登记槽。旁路静默。
    try:
        from tools.coding.backend import _readguard as _rg
        for r in results:
            if r.get('path') and 'error' not in r:
                _rg.forget_path(r['path'])
    except Exception:
        pass
    if len(results) == 1:
        ctx.send_json({'ok': 'error' not in results[0], **results[0]})
    else:
        # 【2026-11-22 修复"假成功"】多文件模式 ok=全部成功。原恒 True：全部被闸门拒绝
        # （语法预检/路径守卫/文件保护）也报成功，模型据此虚报完成。失败清单同时放顶层
        # error（蜂群桥 _exec_dialog_tool 只认顶层 error 生成模型可见报错）。
        _failed = [r for r in results if 'error' in r]
        if _failed:
            _summary = ('以下 %d 个文件写入失败，本次不算完成：%s'
                        % (len(_failed), '; '.join(str(r.get('error'))[:80] for r in _failed[:5])))
            ctx.send_json({'ok': False, 'multi': True, 'files': results,
                           'error': _summary, 'failed_summary': _summary})
        else:
            ctx.send_json({'ok': True, 'multi': True, 'files': results})
