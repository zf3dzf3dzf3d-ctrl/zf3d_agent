#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""edit_symbol - Python def/class 结构化编辑（编辑精度攻坚二期 F4，2026-12-05 bravo；
三期收编 2026-12-06：抽 edit_symbol_core 纯函数，成为全部符号级编辑的唯一实现，
_astsym.replace_symbol 转发至此（守卫链统一）。

能力：
  replace: 用 new_code 整体替换目标 def/class（含 decorator 整块）
  delete:  删除目标 def/class（含 decorator 整块及紧随空行）
  append:  在目标 class 末尾追加成员方法（自动继承类内缩进）

守卫链（三期统一后）：
  - 定位失败/多义（同名多块）→ fail + 现有符号清单，绝不猜测
  - new_code + 改后整文件双重 ast 语法预校验，失败拒绝落盘
  - 写闸 _file_protect.check_write（readonly 硬拦）——三期修复：原 import
    util_policy.check_write 模块级不存在，恒 ImportError 静默旁路，闸为虚设
  - freshness 预检（F2）：读取后外部改动 → 成功响应附新鲜度警告（软提醒不阻断）
  - 备份 → newline='' 忠实写盘 → _editjournal.record_edit 登记（undo 链闭环）
    → _readguard.forget_path 清读指纹
"""
import ast
import os

TOOL_NAME = 'edit_symbol'


def _find_block(source, name, kind=None):
    """定位顶层 def/class 块（含 decorator）。返回 (start, end, node_kind) 1-based 含头尾。

    嵌套/顶层同名多块 → raise ValueError（多义拒绝）。
    """
    tree = ast.parse(source)
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            nk = 'class' if isinstance(node, ast.ClassDef) else 'function'
            if kind and nk != kind:
                continue
            if node.name == name:
                start = min([node.lineno] + [d.lineno for d in node.decorator_list])
                hits.append((start, node.end_lineno, nk, node))
    if not hits:
        return None
    if len(hits) > 1:
        locs = ', '.join('L%d-%d(%s)' % h[:3] for h in hits)
        raise ValueError('多义: 发现 %d 个同名符号 %s（%s）——建议传 symbol 为唯一顶层名，'
                         '或用 replace_text 按行精确编辑' % (len(hits), name, locs))
    return hits[0][:3]


def _indent_of(line):
    return line[:len(line) - len(line.lstrip())]


def _syntax_ok(text):
    try:
        ast.parse(text)
        return True, ''
    except SyntaxError as e:
        return False, 'L%s: %s' % (e.lineno, e.msg)


def edit_symbol_core(path, op, name, new_code='', kind=None, lint_policy='warn'):
    """【三期收编】无 ctx 依赖的核心实现。返回 dict；成功含
    symbol/kind/operation/span_ln/lines_after/backup/backup_path/freshness，
    失败 {'ok': False, 'error': ...}。供本工具 handle 与 _astsym 转发共用。"""
    new_code = new_code or ''

    if not path or isinstance(path, list):
        return {'ok': False, 'error': 'edit_symbol 单文件操作：传 path 字符串'}
    if op not in ('replace', 'delete', 'append'):
        return {'ok': False, 'error': 'operation 须为 replace/delete/append'}
    if not name:
        return {'ok': False, 'error': '缺少 symbol（def/class 名）'}
    if op in ('replace', 'append') and not str(new_code).strip():
        return {'ok': False, 'error': 'operation=%s 需要 new_code' % op}

    # 写闸（三期修复：原 util_policy.check_write 不存在恒旁路；_file_protect 为真闸）
    try:
        from tools.coding.backend import _file_protect as _fprot
        gw_ok, gw_err = _fprot.check_write(path)
        if not gw_ok:
            return {'ok': False, 'error': '写闸拒绝: %s' % gw_err}
    except Exception:
        pass  # 闸不可用 fail-open（与 replace_text 同口径）

    # freshness 预检（F2）：读取后外部改动 → 软警告附加到成功响应
    freshness = None
    try:
        from tools.coding.backend import _readguard as _rg
        freshness = _rg.freshness_warn(path)
    except Exception:
        pass

    from tools.coding.backend import _encoding
    source, _enc = _encoding.read_text(path, keep_newlines=True)

    try:
        block = _find_block(source, name, kind)
    except ValueError as e:
        return {'ok': False, 'error': str(e)}
    except SyntaxError as e:
        return {'ok': False, 'error': '目标文件语法损坏无法解析: L%s %s' % (e.lineno, e.msg)}
    if block is None:
        try:
            names = []
            for n in ast.walk(ast.parse(source)):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    depth_marker = '  ' if n.col_offset else ''
                    names.append('%s%s %s' % (depth_marker,
                                              'class' if isinstance(n, ast.ClassDef) else 'def', n.name))
            diag = '现有符号: ' + ('; '.join(names[:20]) or '（无）')
        except Exception:
            diag = ''
        return {'ok': False, 'error': '未找到符号 %r%s。%s'
                % (name, '（kind=%s）' % kind if kind else '', diag)}

    start, end, nk = block
    lines = source.split('\n')
    block_indent = _indent_of(lines[start - 1])
    nc = str(new_code).replace('\r\n', '\n').rstrip('\n')
    # 行尾忠实（终局审查修复 2026-12-06）：split('\n') 后 CRLF 行自带 '\r' 后缀。
    # 纯 CRLF 文件 → 整文件先剥 '\r' 后缀、输出统一 join('\r\n')（语义等价零损失，
    # 不制造 \r\r\n 双 CR 也不制造 mixed）；mixed 文件 → 逐行保真 join('\n')。
    _crlf_n = sum(1 for ln in lines[:-1] if ln.endswith('\r'))
    _lf_n = (len(lines) - 1) - _crlf_n
    _pure_crlf = bool(_crlf_n) and not _lf_n
    if _pure_crlf:
        lines = [ln[:-1] if ln.endswith('\r') else ln for ln in lines]
        block_indent = _indent_of(lines[start - 1])  # 剥后重算（原首行含 \r 不影响值，防御性）
    out_eol = '\r\n' if _pure_crlf else '\n'

    if op == 'replace':
        # 整块语义：新块所有非空行统一按原块缩进前缀重排（首行同加，decorator 随旧块被换）
        inner = block_indent
        repl = [(inner + ln) if (i == 0 or ln.strip()) else ''
                for i, ln in enumerate(nc.split('\n'))]
        new_lines = lines[:start - 1] + repl + lines[end:]
    elif op == 'delete':
        # 吸收紧随的连续空行（≤2），避免留双空行疮疤（'' 含 LF 文件空行，'\r' 含 CRLF 文件空行）
        tail = end
        absorbed = 0
        while tail < len(lines) and lines[tail].strip() == '' and absorbed < 2:
            tail += 1
            absorbed += 1
        new_lines = lines[:start - 1] + lines[tail:]
    else:  # append（class 成员）
        if nk != 'class':
            return {'ok': False, 'error': 'append 仅支持 class 目标（当前 %s %s）' % (nk, name)}
        member = [(block_indent + '    ' + ln) if ln.strip() else '' for ln in nc.split('\n')]
        ins = [''] + member  # 类尾空一行再接新成员
        new_lines = lines[:end] + ins + lines[end:]

    new_source = out_eol.join(new_lines)

    # 双重语法校验：new_code 本体 + 改后整文件（消息兼容三期收编断言「语法损坏」）
    if op in ('replace', 'append'):
        ok1, e1 = _syntax_ok(nc)
        if not ok1:
            return {'ok': False, 'error': 'new_code 语法损坏（已拒绝落盘）: %s' % e1}
    ok2, e2 = _syntax_ok(new_source)
    if not ok2:
        return {'ok': False, 'error': '编辑后语法损坏，已拒绝落盘（原文件未动）: %s' % e2}

    # 备份 → 忠实写盘（newline='' 不翻译行尾）→ journal 登记（undo 链）→ 清读指纹
    from tools.coding.backend import _backup
    backup_path = _backup.create_backup(path)
    with open(path, 'w', encoding=_enc, newline='') as f:
        f.write(new_source)
    # 【三期 G4 bravo 2026-12-06】写后语法门（对标 Claude Code lint 反馈回路）：
    # py 在上面 L161 已有写前硬门；本门兜底「写前门被跳过」的残余风险（如极端输入 skip 放行），
    # 并对扩展名适用面做统一。lint_policy='warn'（默认）：只把诊断附到成功响应，不回滚；
    # 'auto_rollback'：破损即恢复备份（copy 保 .bak 供后续 undo），journal 尚未登记故无幻影条目。
    _lint_warning = ''
    try:
        from tools.coding.backend import _lintcheck as _lc
        _gst, _gsd = _lc.syntax_check(new_source, path)
        _gallow, _gw = _lc.decide(lint_policy if lint_policy in ('warn', 'auto_rollback') else 'warn', _gst, _gsd)
        if not _gallow:
            try:
                if backup_path:
                    import shutil
                    shutil.copyfile(backup_path, path)
            except Exception:
                pass  # 回滚失败也要把主响应发出去（文件破损事实已在 error 里）
            return {'ok': False, 'error': _gw, 'syntax_gate': _gst,
                    'rolled_back': True, 'backup_path': backup_path}
        if _gw:
            _lint_warning = _gw
    except Exception:
        pass  # 检查器故障绝不阻断编辑主链路
    try:
        from tools.coding.backend._editjournal import record_edit
        record_edit(path, backup_path)  # 成功编辑登记历史（backup=None 亦记录，undo 会拒）
    except Exception:
        pass  # journal 故障不阻断主链路
    try:
        from tools.coding.backend import _readguard
        _readguard.forget_path(path)  # 写后文件已变，陈旧读记忆必须失效
    except Exception:
        pass

    return {'ok': True, 'symbol': name, 'kind': nk, 'operation': op,
            'span_ln': [start, end],
            'lines_after': len(new_lines),
            'backup': bool(backup_path), 'backup_path': backup_path,
            'freshness': freshness,
            **({'lint_warning': _lint_warning} if _lint_warning else {})}


def handle(body, ctx):
    path = body.get('path', '')
    op = body.get('operation', '')
    name = body.get('symbol', '')
    new_code = body.get('new_code', '') or ''
    kind = body.get('kind')  # function/class 可选过滤

    r = edit_symbol_core(path, op, name, new_code, kind, body.get('lint_policy', 'warn'))
    return ctx.send_json(r)
