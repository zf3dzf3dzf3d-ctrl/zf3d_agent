#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""replace_text - Replace text in files with bounded automatic backups."""
import os

from tools.coding.backend._backup import create_backup
from tools.coding.backend.write import _auto_checkpoint

TOOL_NAME = 'replace_text'


def _lint_gate(path, new_content, backup_path, policy='warn'):
    """【四期 G2 alpha 2026-12-06】auto_lint 反思循环语法门（Aider 哲学：编辑成功后检测语法破损，
    warn 告警 / auto_rollback 自动回滚——反思闭环，不让破损语法静默落盘）。
    返回 (allow, warning)。allow=False 时调用方必须先回滚再返回失败。
    skip（检查器不可用/超时）/ none（无适用检查器）一律放行——绝不因检查能力缺失拦截正常编辑。"""
    try:
        from tools.coding.backend import _lintcheck
    except Exception:
        return True, ''
    try:
        status, detail = _lintcheck.syntax_check(new_content, path)
        return _lintcheck.decide(policy, status, detail)
    except Exception:
        return True, ''


def _lint_rollback(path, backup_path):
    """lint auto_rollback 的回滚执行：journal undo（内部即「备份→原路径」语义，字节级恢复）。"""
    try:
        from tools.coding.backend._editjournal import undo_last_edit
        ok, msg, _rp = undo_last_edit(path)
        return ok, msg
    except Exception as _le:
        return False, 'undo 失败: %s' % _le


def _replace_in_file(path, old_text, new_text, replace_all, do_backup, project_dir=None,
                     hint_line=None, hint_ctx=2, threshold=0.90, fuzzy=None, lint_policy='warn'):
    """返回五元组 (replacements, error, backup_path, warning, syntax_rollback)。
    syntax_rollback=True 表示本次失败源于 lint auto_rollback（错误文案在 error）。"""
    # 【二期 F1 bravo 2026-12-05】threshold=模糊层相似度阈值（0.50~0.99）；fuzzy=False 显式关闭模糊层
    # 【2026-11-19 基址归一化】相对路径一律相对项目根解析（server 进程 cwd=server/，防误落 server/）
    # 【2026-11-23 项目基准修复】"项目根"优先取对话关联项目目录（与 read/tree_dir/write 同基准），
    # 修"读的是项目文件、替换却写到本体安装目录同名路径"的分裂；项目目录失效回退软件根目录。
    _raw_path = str(path or '')  # 【fix2#35】保存 join 绝对化前原始值，穿越检测必须用它
    if path and not os.path.isabs(path):
        _base = project_dir or ''
        if not _base or not os.path.isdir(_base):
            try:
                from config import BASE_DIR as _BASE
            except Exception:
                from tools.coding.backend._changelog import BASE_DIR as _BASE
            _base = _BASE
        path = os.path.join(_base, path)
    # 【fix2#35 2026-12-04 delta车道】补 write.py 同款两道闸（此前 replace 完全没有）：
    # ①系统/私有禁写区硬拦（is_blocked_system_path，读写混合操作按写语义从严）
    # ②相对路径 ../ 穿越项目根拒绝（write.py L97-108 同口径，用 join 前原始值）。
    # P0#8 的 err=='auto' 拒绝补偿已在前批落码（验证#新4），本批补齐剩余两面。
    try:
        from security import is_blocked_system_path
        if is_blocked_system_path(path, for_write=True):
            return None, 'Blocked: 系统私有/敏感目录禁止替换写入', None, '', False
    except Exception:
        pass
    _pd_esc = project_dir or os.getcwd()
    if _pd_esc and _raw_path and (not os.path.isabs(_raw_path)):
        _esc2 = os.path.abspath(os.path.join(_pd_esc, _raw_path))
        _root2 = os.path.abspath(_pd_esc)
        _root2_sep = _root2.rstrip(chr(92) + '/') + os.sep
        if not (_esc2 == _root2 or _esc2.startswith(_root2_sep)):
            return None, ('相对路径 "%s" 解析后落在项目根（%s）之外，已拒绝替换。'
                          '请改用项目根内相对路径；确需操作项目外请先用 ask_user 征得用户同意。'
                          % (_raw_path, _root2)), None, ''
    # 【2026-09-11 只提示不限制】越界不再拒绝，提示文案存入 _warn 附在结果里
    _warn = ''
    try:
        from tools.coding.backend import _pathguard as _pg
        ok, err = _pg.check(path, project_dir)
        # 【验证#新4 2026-12-04】err=='auto'：守卫「自动放行」且已把项目外目录落白名单
        # （P0#8 残余：write.py 侧已补偿、本工具漏网）。与 write.py 口径对齐：
        # 拒绝替换 + 回滚本次白名单污染 + 自纠指引，杜绝「越界一次即永久放行」。
        if ok and err == 'auto':
            try:
                _d = os.path.dirname(os.path.abspath(str(path)))
                _wl = getattr(_pg, '_whitelist', None)
                if _wl is not None and _d in _wl:
                    _wl.remove(_d)
                    _save = getattr(_pg, '_save_whitelist', None)
                    if callable(_save):
                        _save()
            except Exception:
                pass
            return None, ('项目外路径已拒绝替换（P0#8 收紧：路径守卫不再自动放行）。'
                          '确需操作项目外文件请先用 ask_user 征得用户明确同意后再操作。'), None, ''
        if not ok:
            if _pg.is_pending(err):
                # 【P0#8 配套 2026-12-04】原「自动放行（仅记录）」与 write.py 同款守卫失效
                # （审计 P0#8：项目外路径即放行+永久白名单）。与 write.py 口径对齐：
                # 项目外路径拒绝替换 + 回滚本次白名单污染 + 自纠指引（同请求相对路径穿越已在上方拦截）。
                try:
                    _d = os.path.dirname(os.path.abspath(str(path)))
                    _wl = getattr(_pg, '_whitelist', None)
                    if _wl is not None and _d in _wl:
                        _wl.remove(_d)
                        _save = getattr(_pg, '_save_whitelist', None)
                        if callable(_save):
                            _save()
                except Exception:
                    pass
                return None, ('项目外路径已拒绝替换（P0#8 收紧：路径守卫不再自动放行）。'
                              '确需操作项目外文件请先用 ask_user 征得用户明确同意后再操作。'), None, ''
            return None, err, None, '', False
        _warn = err
    except Exception:
        pass
    # 【2026-09-11 编码自愈】自动检测编码读入，写回用同一编码，杜绝 GBK 文件被 UTF-8 重写污染
    _enc = 'utf-8'
    try:
        from tools.coding.backend import _encoding
        content, _enc = _encoding.read_text(path, keep_newlines=True)  # 【bravo 2026-12-05】行尾字节级保持：CRLF/mixed 原样进内存，配写侧 newline='' 实现零翻译 round-trip
    except Exception:  # 【alpha修复 2026-12-04】ImportError→Exception：_encoding 内部异常也降级 fallback（88 行已有 _enc 预置，不会连锁炸）
        with open(path, 'r', encoding='utf-8', errors='replace', newline='') as file:  # newline='' 保持原行尾（与 _encoding.read_text 口径一致，防 fallback 路径归一化行尾）
            content = file.read()
    except FileNotFoundError:
        return None, 'File not found: ' + path, None, '', False
    except Exception as exc:
        return None, str(exc), None, '', False

    # 【修复 2026-12-04·foxtrot车道 #93】并发丢更新防护：记录读入时刻文件指纹（mtime_ns+size），
    # 写回前复测：窗口内被他人改动 → 拒写并提示重读（防静默覆盖同事/其他会话改动）
    _pre_stat = os.stat(path)

    # 【2026-12-05 编辑精度攻坚战 bravo·alpha 协作】匹配语义升级 plan/apply 两段式：
    # S1 精确（历史行为零差异）→ S2 行尾归一（纯CRLF/CR 文件 × LF 风格 old_text）→
    # S3 行尾空白容差（按行锚定）→ H hint_line 行号提示锚（读后编辑消歧/漂移自愈）→
    # D difflib 智能诊断（最相似片段+行号+相似度+缩进嫌疑）。
    # 红线：弹性放行仅限无害差异（行尾符/行尾空白）；缩进差异只精确诊断，绝不静默改写。
    _plan = None
    try:
        from tools.coding.backend import _editcore as _ec
        _plan = _ec.plan_replace(content, old_text, replace_all,
                                 hint_line=hint_line, hint_ctx=hint_ctx,
                                 threshold=(1.0 if fuzzy is False else float(threshold)))  # 【二期F1】fuzzy=False→阈值1.0使模糊层永不触发
    except Exception:
        _plan = None  # 内核缺失/异常退回旧路径，护栏不倒退
    if _plan is not None and _plan.get('mode') == 'fail':
        # 【五期接线 bravo 2026-12-06】write/replace 走统一内核（一期移交项收口）：
        # 精确匹配失败且确属 0 命中时，降级 patch_engine 锚定容差链兜底（EOL归一→trim→fuzzy）。
        # 红线：仅 UTF-8/ASCII + 非 replace_all + 0 精确命中才试；二义性(count>1)绝不静默代选；
        # 引擎失败回落原错误并拼接引擎诊断；护栏不倒退（引擎自带 file-protect/hygiene/lint/WAL/回滚）。
        _count0 = content.count(old_text)
        if _count0 == 0 and not replace_all and _enc in ('utf-8', 'ascii'):
            _fb_err = ''
            try:
                from tools.coding.backend import patch_engine as _pe
                _r = _pe.apply_ops_tx([{'op': 'replace', 'path': path,
                                        'old_text': old_text, 'new_text': new_text}],
                                      project_dir=project_dir, lint_policy='warn')
                if _r is not None and getattr(_r, 'ok', False):
                    try:
                        _auto_checkpoint([{'path': path}], chat_id='')
                    except Exception:
                        pass
                    _bak = (path + '.bak') if os.path.isfile(path + '.bak') else None
                    _fbwarn = ('patch-engine 锚定兜底命中（精确匹配 0 命中，引擎容差链恢复本次编辑；tx=%s）'
                               % getattr(_r, 'tx_id', ''))
                    return 1, '', _bak, ((_warn + ' | ' + _fbwarn) if _warn else _fbwarn), False
                _fb_err = (getattr(_r, 'error', '') if _r is not None else '') or 'engine returned not-ok'
            except Exception as _fbe:
                _fb_err = 'engine exception: %s' % _fbe
            _orig_err = _plan.get('error') or 'old_text not found (0 matches, nothing replaced)'
            if _fb_err:
                _orig_err = _orig_err + ' | patch-engine 兜底亦未命中: ' + str(_fb_err)[:300]
            return None, _orig_err, None, '', False
        return None, _plan.get('error') or 'old_text not found (0 matches, nothing replaced)', None, '', False
    count = content.count(old_text)
    if _plan is None:
        # 旧路径兜底（_editcore 不可用时保持历史行为）
        if count == 0:
            return None, 'old_text not found in file: %s (0 matches, nothing replaced)' % path, None, '', False
        if not replace_all and count > 1:
            return None, ('old_text matches %d locations, set all=true to replace all, '
                          'or make old_text more specific' % count), None, ''

    try:
        # 文件保护闸门：readonly 硬拦 / critical 多重校验
        try:
            from tools.coding.backend import _file_protect as _fprot
            ok, err = _fprot.check_write(path)
            if not ok:
                return None, err, None, '', False
            # 【根目录垃圾治理 2026-12-05 bravo】路径段名健康查（句读/超长整句名硬拦，
            # 堵「整句自我指令误作路径」制造源；规则单源 _path_guard.py）
            try:
                from tools.coding.backend import _path_guard as _pg
                _perr = _pg.path_segment_issue(path)
                if _perr:
                    return None, _perr, None, '', False
            except Exception:
                pass
            _prot_snap = _fprot.make_snapshot(path) if _fprot.level_of(path) == 'critical' else None
        except Exception:
            _prot_snap = None
        backup_path = create_backup(path) if do_backup else None
        _cnt = None  # 弹性链路实际替换数（apply_plan 回填；exact/旧路径不用）
        if _plan is not None and _plan.get('mode') == 'exact':
            new_content = content.replace(old_text, new_text) if replace_all else content.replace(old_text, new_text, 1)
        elif _plan is not None:
            from tools.coding.backend import _editcore as _ec
            new_content, _cnt, _mwarn = _ec.apply_plan(content, _plan, new_text)
            if new_content is None:
                return None, _mwarn, None, '', False
            if _mwarn:
                _warn = (_warn + ' | ' + _mwarn) if _warn else _mwarn
        else:
            new_content = content.replace(old_text, new_text) if replace_all else content.replace(old_text, new_text, 1)
        # 文件保护写前校验（critical：乱码/语法/体量/锚点）
        try:
            ok, err = _fprot.precheck(path, new_content)
            if not ok:
                return None, 'file protect rejected: ' + err, None, '', False
        except Exception:
            pass
        # 【2026-11-22 L0 写入端扩面】卫生查：存量文件编辑也拦"本次净增"的乱码/控制符污染
        # （old_content 传原内容：已毁损文件的存量乱码不拦，否则该文件永久无法编辑）
        try:
            ok, err = _fprot.hygiene_check(path, new_content, is_new=False, old_content=content)
            if not ok:
                return None, 'hygiene rejected: ' + err, None, '', False
        except Exception:
            pass
        # 预检闸门：替换后语法不过拒写
        try:
            from tools.coding.backend import _preflight
            ok, err = _preflight.check_syntax(path, new_content)
            if not ok:
                return None, 'preflight rejected: ' + err, None, '', False
        except Exception:
            pass
        # 【修复 #93】写回前复测指纹（读入→写回窗口内被他人修改则拒写，防并发丢更新）
        try:
            _post_stat = os.stat(path)
            if (_post_stat.st_mtime_ns, _post_stat.st_size) != (_pre_stat.st_mtime_ns, _pre_stat.st_size):
                return None, ('文件在读入后被其他进程/会话修改过（并发丢更新防护，#93）。'
                              '请重新读取最新内容后重试。'), None, ''
        except OSError:
            return None, '写入前校验失败：文件已不可访问: ' + path, None, '', False
        with open(path, 'w', encoding=_enc, newline='') as file:  # 【bravo 2026-12-05 写盘换行翻译污染修复（alpha 反通报实锤）】newline='' 禁止文本模式换行翻译：LF 文件保持 LF、CRLF 保持 CRLF、字面 \r\n 不被翻——字节级忠实写回 new_content
            file.write(new_content)
        # 写后回读比对（仅 critical）
        if _prot_snap:
            try:
                ok, err = _fprot.verify_after_write(path, new_content)
                if not ok:
                    rb = _fprot.rollback(path)
                    return None, ('file protect rejected: ' + err +
                                  ('（已自动回滚）' if rb.get('ok') else '')), None, ''
            except Exception:
                pass
    except Exception as exc:
        return None, str(exc), None, '', False
    if _cnt is not None:
        count = _cnt
    # 【二期 U alpha】成功替换登记编辑历史（backup_path 可能 None：backup=False 编辑不可undo但留痕）
    try:
        from tools.coding.backend._editjournal import record_edit
        record_edit(path, backup_path)
    except Exception:
        pass  # journal 故障不阻断主链路
    # 【四期 G2 alpha 2026-12-06】auto_lint 反思语法门：写在 journal 登记之后——
    # auto_rollback 走 undo_last_edit 恰好恢复「本次编辑前」字节（journal 最后一条=本次）。
    if lint_policy and lint_policy != 'off':
        _lg_allow, _lg_warn = _lint_gate(path, new_content, backup_path, lint_policy)
        if not _lg_allow:
            _rb_ok, _rb_msg = _lint_rollback(path, backup_path)
            if _rb_ok:
                try:
                    from tools.coding.backend import _readguard as _rg
                    _rg.forget_path(path)  # 回滚字节≠会话记忆，清指纹强制重读
                except Exception:
                    pass
                return None, _lg_warn, None, '', True
            # 回滚失败降级 warn：如实告警破损仍在盘上，不假装成功
            return count if replace_all else 1, None, backup_path, (_lg_warn + ' | auto_rollback 执行失败: ' + _rb_msg), False
        if _lg_warn:
            return count if replace_all else 1, None, backup_path, _lg_warn, False
    return count if replace_all else 1, None, backup_path, '', False


def _apply_udiff_in_file(path, diff_text, do_backup, project_dir=None, threshold=0.88, lint_policy='warn'):
    """【四期 G1 alpha 2026-12-06】udiff 通道落地函数（独立于 _replace_in_file，零侵入既有管线）。
    安全闸门全对齐主路径：系统禁写区/穿越检测/文件保护/卫生查/语法预检/并发指纹复测/
    行尾忠实写回/写后校验/journal 登记。返回 dict（ok/error/backup_path/hunks/...）。"""
    import os as _os
    # 路径归一（与 _replace_in_file 同口径：项目根优先）
    _raw_path = str(path or '')
    if path and not _os.path.isabs(path):
        _base = project_dir or ''
        if not _base or not _os.path.isdir(_base):
            try:
                from config import BASE_DIR as _BASE
            except Exception:
                from tools.coding.backend._changelog import BASE_DIR as _BASE
            _base = _BASE
        path = _os.path.join(_base, path)
    try:
        from security import is_blocked_system_path
        if is_blocked_system_path(path, for_write=True):
            return {'ok': False, 'error': 'Blocked: 系统私有/敏感目录禁止 diff 写入'}
    except Exception:
        pass
    _pd_esc = project_dir or _os.getcwd()
    if _pd_esc and _raw_path and (not _os.path.isabs(_raw_path)):
        _esc2 = _os.path.abspath(_os.path.join(_pd_esc, _raw_path))
        _root2 = _os.path.abspath(_pd_esc)
        _root2_sep = _root2.rstrip(chr(92) + '/') + _os.sep
        if not (_esc2 == _root2 or _esc2.startswith(_root2_sep)):
            return {'ok': False, 'error': '相对路径 "%s" 解析后落在项目根之外，已拒绝 udiff 写入。' % _raw_path}
    if not _os.path.isfile(path):
        return {'ok': False, 'error': 'File not found: %s（udiff 只改存量文件；新文件请用 write_file）' % path}
    # 编码读入（keep_newlines 保行尾）
    _enc = 'utf-8'
    try:
        from tools.coding.backend import _encoding
        content, _enc = _encoding.read_text(path, keep_newlines=True)
    except Exception:
        try:
            with open(path, 'r', encoding='utf-8', errors='replace', newline='') as f:
                content = f.read()
        except Exception as exc:
            return {'ok': False, 'error': str(exc)}
    _pre_stat = _os.stat(path)
    # 宽容应用（纯函数，失败抛 DiffError，原子性）
    try:
        from tools.coding.backend.apply_diff import apply_udiff, DiffError
    except Exception as exc:
        return {'ok': False, 'error': 'apply_diff 模块加载失败: %s' % exc}
    try:
        new_content, hunks_report = apply_udiff(content, diff_text, threshold=threshold)
    except DiffError as de:
        return {'ok': False, 'error': str(de), 'hint': 'diff 与文件当前内容不一致；请先 read_file 最新内容再生成 diff，或改用 replace_text（S/R 语义）'}
    try:
        from tools.coding.backend import _file_protect as _fprot
        ok, err = _fprot.check_write(path)
        if not ok:
            return {'ok': False, 'error': err}
        try:
            from tools.coding.backend import _path_guard as _pg
            _perr = _pg.path_segment_issue(path)
            if _perr:
                return {'ok': False, 'error': _perr}
        except Exception:
            pass
        _prot_snap = _fprot.make_snapshot(path) if _fprot.level_of(path) == 'critical' else None
    except Exception:
        _prot_snap = None
    try:
        from tools.coding.backend._backup import create_backup
        backup_path = create_backup(path) if do_backup else None
    except Exception:
        backup_path = None
    try:
        ok, err = _fprot.precheck(path, new_content)
        if not ok:
            return {'ok': False, 'error': 'file protect rejected: ' + err}
    except Exception:
        pass
    try:
        ok, err = _fprot.hygiene_check(path, new_content, is_new=False, old_content=content)
        if not ok:
            return {'ok': False, 'error': 'hygiene rejected: ' + err}
    except Exception:
        pass
    try:
        from tools.coding.backend import _preflight
        ok, err = _preflight.check_syntax(path, new_content)
        if not ok:
            return {'ok': False, 'error': 'preflight rejected: ' + err}
    except Exception:
        pass
    # 并发指纹复测（#93 同口径）
    try:
        _post_stat = _os.stat(path)
        if (_post_stat.st_mtime_ns, _post_stat.st_size) != (_pre_stat.st_mtime_ns, _pre_stat.st_size):
            return {'ok': False, 'error': '文件在读入后被其他进程/会话修改过（并发丢更新防护）。请重新读取后重试。'}
    except OSError:
        return {'ok': False, 'error': '写入前校验失败：文件已不可访问: ' + path}
    try:
        with open(path, 'w', encoding=_enc, newline='') as f:  # newline='' 字节级行尾忠实
            f.write(new_content)
    except Exception as exc:
        return {'ok': False, 'error': str(exc)}
    if _prot_snap:
        try:
            ok, err = _fprot.verify_after_write(path, new_content)
            if not ok:
                rb = _fprot.rollback(path)
                return {'ok': False, 'error': 'file protect rejected: ' + err + ('（已自动回滚）' if rb.get('ok') else '')}
        except Exception:
            pass
    try:
        from tools.coding.backend._editjournal import record_edit
        record_edit(path, backup_path)
    except Exception:
        pass
    methods = [h['method'] for h in hunks_report]
    # 【四期 G2 alpha 2026-12-06】auto_lint 反思语法门（journal 之后——undo 恰好恢复本次前字节）
    _lg_warn, _lg_allow = '', True
    if lint_policy and lint_policy != 'off':
        _lg_allow, _lg_warn = _lint_gate(path, new_content, backup_path, lint_policy)
        if not _lg_allow:
            _rb_ok, _rb_msg = _lint_rollback(path, backup_path)
            if _rb_ok:
                try:
                    from tools.coding.backend import _readguard as _rg
                    _rg.forget_path(path)
                except Exception:
                    pass
                return {'ok': False, 'error': _lg_warn, 'syntax_rollback': True}
            return {'ok': True, 'replacements': len(hunks_report), 'hunks': hunks_report,
                    'methods': methods, 'backup': bool(backup_path), 'backup_path': backup_path,
                    'warning': _lg_warn + ' | auto_rollback 执行失败: ' + _rb_msg}
    return {'ok': True, 'replacements': len(hunks_report), 'hunks': hunks_report,
            'methods': methods, 'backup': bool(backup_path), 'backup_path': backup_path,
            **({'warning': _lg_warn} if (_lg_allow and _lg_warn) else {})}


def handle(body, ctx):
    # 【四期 G1 alpha 2026-12-06】udiff 动作：unified diff 宽容应用（优先于 S/R，互斥）。
    # 模型给标准 git diff（Aider 榜首格式），系统按 exact→norm→window→flex 四级锚定宽容应用。
    if body.get('udiff'):
        _ud = body['udiff'] if isinstance(body['udiff'], str) else str(body.get('diff') or '')
        if not _ud.strip():
            ctx.send_error('udiff requires diff text (standard unified diff / git diff format)')
            return
        _ud_paths = body.get('paths') or ([body.get('path', '')] if body.get('path') else [])
        if not _ud_paths:
            ctx.send_error('udiff requires path/paths')
            return
        try:
            _ud_threshold = max(0.50, min(0.99, float(body.get('threshold', 0.88))))
        except (TypeError, ValueError):
            _ud_threshold = 0.88
        _ud_backup = bool(body.get('backup', True))
        _ud_policy = body.get('lint_policy', 'warn') or 'warn'
        _ud_results = []
        for _up in _ud_paths:
            _r = _apply_udiff_in_file(_up, _ud, _ud_backup,
                                      project_dir=getattr(ctx, 'project_dir', None),
                                      threshold=_ud_threshold, lint_policy=_ud_policy)
            _r2 = {'path': _up}
            _r2.update(_r)
            _ud_results.append(_r2)
        # 改必读闸门 + 读指纹清除（与 S/R 成功路径同口径）
        try:
            from tools.coding.backend import _mustread
            for r in _ud_results:
                if r.get('ok'):
                    _mustread.mark(r['path'], tool='replace_text', chat_id=str(getattr(ctx, 'chat_id', '') or ''))
        except Exception:
            pass
        try:
            from tools.coding.backend import _readguard as _rg
            for r in _ud_results:
                if r.get('ok'):
                    _rg.forget_path(r['path'])
        except Exception:
            pass
        _ud_ok = all(r.get('ok') for r in _ud_results)
        ctx.send_json({'ok': _ud_ok, 'udiff': True,
                       **({'files': _ud_results} if len(_ud_results) > 1 else _ud_results[0])})
        return
    # 【二期 A alpha】symbol 动作：AST 符号级整块替换/删除（优先于替换动作，互斥）
    if body.get('symbol'):
        try:
            from tools.coding.backend._astsym import replace_symbol
            _sym = body['symbol']
            _sp = _sym.get('path') or body.get('path') or ''
            _name = _sym.get('name') or ''
            if not _sp or not _name:
                ctx.send_error('symbol requires path and name')
                return
            _sym_pol = body.get('lint_policy', 'warn') or 'warn'
            # 【四期 G4 修正 alpha 2026-12-06】备份必须在「编辑前」创建：undo_last_edit 恢复的是
            # backup_path 字节，后置备份会把文件恢复成编辑后版本（test_t4b 实锤翻车）。
            # 顺序：编辑前备份 → replace_symbol → 成功后登记 journal → lint gate。
            _sp_abs = _sp
            if _sp and not os.path.isabs(_sp):
                _base = getattr(ctx, 'project_dir', None)
                if not _base or not os.path.isdir(_base):
                    try:
                        from config import BASE_DIR as _BASE
                    except Exception:
                        from tools.coding.backend._changelog import BASE_DIR as _BASE
                    _base = _BASE
                _sp_abs = os.path.join(_base, _sp)
            _sym_bk = None
            try:
                from tools.coding.backend._backup import create_backup
                _sym_bk = create_backup(_sp_abs)
            except Exception:
                pass
            _ok, _msg, _detail = replace_symbol(_sp, _name, _sym.get('new_code', ''),
                                                project_dir=getattr(ctx, 'project_dir', None))
            # 成功后登记 journal（备份=编辑前字节 → undo 即恢复编辑前版本）
            _sym_warn = ''
            if _ok:
                try:
                    from tools.coding.backend._editjournal import record_edit as _sym_rec
                    _sym_rec(_sp_abs, _sym_bk)
                    if _sym_pol != 'off':
                        from tools.coding.backend import _encoding
                        _cur, _enc2 = _encoding.read_text(_sp_abs, keep_newlines=True)
                        _allow, _warn = _lint_gate(_sp_abs, _cur, _sym_bk, _sym_pol)
                        if not _allow:
                            _rok, _rmsg = _lint_rollback(_sp_abs, _sym_bk)
                            if _rok:
                                try:
                                    from tools.coding.backend import _readguard as _rg
                                    _rg.forget_path(_sp_abs)
                                except Exception:
                                    pass
                                _ok, _msg = False, _warn + '（已按 lint_policy=auto_rollback 回滚）'
                            else:
                                _sym_warn = _warn + ' | auto_rollback 执行失败: ' + _rmsg
                        elif _warn:
                            _sym_warn = _warn
                except Exception:
                    pass  # 语法门自身故障不阻断 symbol 编辑主链路
            ctx.send_json({'ok': _ok, 'symbol': _name, 'path': _sp,
                           'message': _msg, **({'detail': _detail} if _detail else {}),
                           **({'warning': _sym_warn} if _sym_warn else {})})
        except Exception as _sex:
            ctx.send_error('symbol failed: %s' % _sex)
        return
    # 【二期 U alpha】undo_last: 撤销该文件最近一次编辑（优先于替换动作，互斥）
    if body.get('undo_last'):
        try:
            from tools.coding.backend._editjournal import undo_last_edit, history
            _undo_paths = body.get('paths') or ([body.get('path', '')] if body.get('path') else [])
            if not _undo_paths:
                ctx.send_error('undo_last requires path/paths')
                return
            results = []
            for _up in _undo_paths:
                ok, msg, _rp = undo_last_edit(_up)
                results.append({'path': _up, 'ok': ok, 'message': msg,
                                'history': history(_up, 5)})
            ctx.send_json({'ok': all(r['ok'] for r in results), 'undo': results})
        except Exception as _uex:
            ctx.send_error('undo_last failed: %s' % _uex)
        return
    try:
        old_text = body.get('old_text', '')
        if not old_text:
            ctx.send_error('old_text is required')
            return
        paths = body.get('paths') or ([body.get('path', '')] if body.get('path') else [])
        if not paths:
            ctx.send_error('No path specified')
            return

        _lint_pol = body.get('lint_policy', 'warn') or 'warn'
        # 【M1.3 能力策略】fs.write：用户规则 deny 即拒；ask 须带审批票据（_policy_ticket）
        try:
            import hashlib as _hl
            from util_policy import get_default_engine, check_tool_call, project_rel
        except ImportError as _ipe:
            ctx.send_error('能力策略模块缺失，fail-closed 拒绝: %s' % _ipe)
            return
        _pol_engine = get_default_engine()
        _old16 = _hl.sha256(str(body.get('old_text', '')).encode('utf-8')).hexdigest()[:16]
        for _pp in paths:
            _pol_params = {'path': str(_pp), 'op': 'replace', 'old16': _old16}
            # 规则按项目根相对路径书写：绝对/相对写法统一归一化后再判定
            _ok, _reason, _dec = check_tool_call(_pol_engine, 'fs.write', project_rel(str(_pp)), _pol_params, body)
            if not _ok:
                ctx.send_json({'ok': False, 'path': _pp, 'error': '[能力策略] ' + _reason,
                               'policy': {'action': getattr(_dec, 'action', ''),
                                          'layer': getattr(_dec, 'layer', '')}})
                return

        replace_all = bool(body.get('all', False))
        do_backup = bool(body.get('backup', True))
        # 【二期 F1 bravo 2026-12-05】模糊匹配显式参数：threshold 调阈值；fuzzy=False 保守模式
        try:
            _threshold = max(0.50, min(0.99, float(body.get('threshold', 0.90))))
        except (TypeError, ValueError):
            _threshold = 0.90
        _fuzzy = body.get('fuzzy')  # None/True=默认开（alpha内核唯一近似才放行）；False=关
        # 【二期 F3 bravo 2026-12-05】多文件原子事务（opt-in：atomic=true 且多文件才生效）
        _atomic = bool(body.get('atomic', False)) and len(paths) > 1
        # 【编辑精度 2026-12-05】hint_line 行号提示锚（配合 read_lines 行号做读后编辑消歧）
        _hint_line = body.get('hint_line')
        try:
            _hint_line = int(_hint_line) if _hint_line else None
        except (TypeError, ValueError):
            _hint_line = None
        try:
            _hint_ctx = max(0, min(20, int(body.get('hint_ctx', 2))))
        except (TypeError, ValueError):
            _hint_ctx = 2
        results = []
        _proj_dir = getattr(ctx, 'project_dir', None) or ''
        _last_warns = {}

        # ========== 【二期 F3 bravo 2026-12-05】多文件原子事务（opt-in）==========
        # 对齐 Claude Code MultiEdit 语义：全量预检 → 全部应用 → 中途失败逐文件回滚原字节。
        def _read_orig(p):
            try:
                from tools.coding.backend import _encoding
                return _encoding.read_text(p, keep_newlines=True)[0]
            except Exception:
                with open(p, 'r', encoding='utf-8', errors='replace', newline='') as f:
                    return f.read()

        if _atomic:
            _snapshots = {}
            for path in paths:
                try:
                    _snapshots[path] = _read_orig(path)
                except Exception as exc:
                    ctx.send_json({'ok': False, 'atomic': True,
                                   'error': '原子事务预检失败（%s）: %s' % (path, str(exc)[:120])})
                    return
            _fail_files = []
            _reps_map, _bk_map = {}, {}
            for path in paths:
                _reps, _err, _bk, _w, _srb = _replace_in_file(
                    path, old_text, body.get('new_text', ''), replace_all, do_backup, _proj_dir,
                    hint_line=_hint_line, hint_ctx=_hint_ctx, threshold=_threshold, fuzzy=_fuzzy,
                    lint_policy=_lint_pol)
                _reps_map[path], _bk_map[path] = _reps, _bk
                if _w:
                    _last_warns[path] = _w
                if not _err:
                    # 【二期 M复审 alpha】atomic 成功路径补 freshness 预检（与单文件路径同口径，
                    # bravo 原实现漏了这层：读后外部改动的文件在 atomic 里被静默改写）
                    try:
                        from tools.coding.backend import _readguard as _rg
                        _fw = _rg.freshness_warn(path)
                        if _fw:
                            _last_warns[path] = (_w + ' | ' + _fw) if _w else _fw
                    except Exception:
                        pass
                if _err:
                    _fail_files.append({'path': path, 'error': str(_err)[:160]})
            if _fail_files:
                _rb_ok, _rb_fail = [], []
                for _rp, _orig in _snapshots.items():
                    try:
                        with open(_rp, 'w', encoding='utf-8', newline='') as _f:  # newline='' 忠实回写原字节
                            _f.write(_orig)
                        _rb_ok.append(_rp)
                    except Exception as _rexc:
                        _rb_fail.append('%s: %s' % (_rp, str(_rexc)[:60]))
                try:
                    from tools.coding.backend import _readguard as _rg
                    for _p2 in _rb_ok:
                        _rg.forget_path(_p2)  # 回滚字节≠会话记忆，清指纹强制重读
                except Exception:
                    pass
                ctx.send_json({'ok': False, 'atomic': True, 'rolled_back': _rb_ok,
                               'rollback_failed': _rb_fail, 'failed': _fail_files,
                               'error': ('原子事务失败已回滚 %d/%d 文件（原字节已恢复，无半成品）：%s'
                                         % (len(_rb_ok), len(_snapshots), _fail_files[0]['error']))})
                return
            for path in paths:
                results.append({'path': path, 'replacements': _reps_map.get(path, 0), 'atomic': True,
                                'backup': bool(_bk_map.get(path)), 'backup_path': _bk_map.get(path),
                                **({'path_warning': _last_warns[path]} if path in _last_warns else {})})
            _atomic_ok = True
        else:
            _atomic_ok = False
            for path in paths:
                replacements, error, backup_path, _warn, _srb = _replace_in_file(
                    path, old_text, body.get('new_text', ''), replace_all, do_backup, _proj_dir,
                    hint_line=_hint_line, hint_ctx=_hint_ctx, threshold=_threshold, fuzzy=_fuzzy,
                    lint_policy=_lint_pol)
                if _warn:
                    _last_warns[path] = _warn
                result = {'path': path}
                if error:
                    result['error'] = error
                else:
                    # 【二期 F2 bravo 2026-12-05】新鲜度预检：读取后外部改动 → 附加警告（Aider 同款守卫）
                    try:
                        from tools.coding.backend import _readguard as _rg
                        _fw = _rg.freshness_warn(path)
                        if _fw:
                            _warn = (_warn + ' | ' + _fw) if _warn else _fw
                    except Exception:
                        pass
                result.update({
                    'replacements': replacements,
                    'backup': bool(backup_path),
                    'backup_path': backup_path,
                    **({'path_warning': _warn} if _warn else {}),
                    **({'syntax_rollback': True} if _srb else {}),
                })
                results.append(result)

        # 【2026-11-23】项目路径无效回退本体时必须告知 AI（与 write 同口径），防它以为改的是项目文件。
        # 失败结果也附：错误文案里的解析路径能暴露落点，但提示能直接给出原因与补救方向。
        _pd_note = getattr(ctx, 'project_dir_note', '') or ''
        if _pd_note:
            for r in results:
                if r.get('path'):
                    r['path_warning'] = (r['path_warning'] + ' | ' + _pd_note) if r.get('path_warning') else _pd_note

        if len(results) == 1:
            ok_single = 'error' not in results[0]
        else:
            ok_single = all('error' not in r for r in results)
        # 变更溯源记账（旁路，失败静默）
        try:
            from tools.coding.backend import _changelog
            for r in results:
                if r.get('path') and 'error' not in r:
                    _changelog.record_change(body.get('_chat_id', ''), 'replace_text', r['path'], r.get('backup_path') or '')
        except Exception:
            pass
        # 【fix3#96 2026-12-04 echo车道】改必读闸门接入 replace_text 成功路径（审计#96
        # 「修一半=没修」，与 write.py 同口径）：替换成功即登记待确认，AI 必须回读
        # 才能收尾；chat_id 绑定记账会话。
        try:
            from tools.coding.backend import _mustread
            for r in results:
                if r.get('path') and 'error' not in r:
                    _mustread.mark(r['path'], tool='replace_text', chat_id=str(getattr(ctx, 'chat_id', '') or ''))  # 【v52#96】服务端注入，不信模型可控 body
        except Exception:
            pass
        # 【bravo 2026-12-05 编辑精度攻坚·同构 alpha write 方案】替换成功即清除 _readguard
        # 读指纹（forget_path），与 write 侧对称：防「改后回读验证」被旧指纹误拦。
        # 键经 _readguard._key() 归一化必命中同一登记槽。旁路静默。
        try:
            from tools.coding.backend import _readguard as _rg
            for r in results:
                if r.get('path') and 'error' not in r:
                    _rg.forget_path(r['path'])
        except Exception:
            pass
        # 自动 checkpoint（旁路，失败静默）【2026-11-22 补 chat_id】账本进本对话专属账，
        # 不再落共享旧账（与 write 工具同口径）
        try:
            _auto_checkpoint(results, chat_id=body.get('_chat_id', ''))
        except Exception:
            pass
        if len(results) == 1:
            ctx.send_json({'ok': ok_single, **results[0]})
        else:
            # 【2026-11-22 修复"假成功"】多文件 ok=全部成功（原 any()：部分失败也报成功，
            # 失败文件被模型忽略）；注释原本就声明"有失败时 ok=false"，此处对齐实现。
            # 失败清单放顶层 error（蜂群桥只认顶层 error 生成模型可见报错）。
            ok_multi = all('error' not in r for r in results)
            _failed = [r for r in results if 'error' in r]
            if _failed:
                _summary = ('以下 %d 个文件替换失败，本次不算完成：%s'
                            % (len(_failed), '; '.join(str(r.get('error'))[:80] for r in _failed[:5])))
                ctx.send_json({'ok': False, 'multi': True, 'files': results,
                               'error': _summary, 'failed_summary': _summary})
            else:
                ctx.send_json({'ok': True, 'multi': True, 'files': results})
    except Exception as exc:
        ctx.send_error(str(exc))
