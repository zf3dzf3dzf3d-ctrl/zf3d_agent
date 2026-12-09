# -*- coding: utf-8 -*-
"""
_astsym - replace_text symbol 动作后端（编辑精度二期 A，alpha 2026-12-06；
三期收编 2026-12-06 bravo：实现统一，本模块转发 edit_symbol_core）。

⚠️ 收编终局（原「实现统一备忘」兑现）：
- edit_symbol.py = 唯一实现（全深度 ast.walk 定位 + replace/delete/append +
  写闸/备份/语法门/journal undo 链/readguard 全守卫链）；
- 本模块 = replace_text.handle symbol 动作的兼容入口，replace_symbol() 薄壳
  转发 edit_symbol_core——同一守卫链、同一 undo 闭环，消除双实现漂移。
- 历史行为兼容：空 new_code = 删除语义保留；「符号 %r 已替换」「已整块删除」
  消息文案保留（tests/test_editcore_precision.py 依赖）。

历史红线（继承一期 editcore 契约，语义不变）：
- 同名多定义 → 明确 fail 报歧义，绝不静默挑一个；
- 缩进差异绝不静默改写；
- 仅支持 Python 3 语法文件（ast.parse 失败 → 明确报「不是合法 Python 语法」）。
"""
import ast
import io
import os

from tools.coding.backend._readguard import forget_path  # 兼容保留：历史 import 面


def _read(path):
    with io.open(path, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()


def _write(path, text):
    tmp = path + '.astsym.tmp'
    with io.open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    os.replace(tmp, path)


def locate(content, name):
    """定位顶层（模块级）符号 name。返回 (start_line, end_line, node) 1-based 闭区间，
    含装饰器行；找不到/歧义返回 (None, reason)。"""
    try:
        tree = ast.parse(content)
    except SyntaxError as ex:
        return None, '文件不是合法 Python 语法（ast.parse 失败: %s）' % ex
    hits = []
    for node in tree.body:  # 仅模块级：类内方法同名不算歧义，属不同作用域
        nm = getattr(node, 'name', None)
        if nm == name:
            hits.append(node)
    if not hits:
        # 类内方法查找（ClassName.method 或裸 method 仅当唯一）
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                for sub in node.body:
                    if getattr(sub, 'name', None) == name:
                        hits.append(sub)
        if not hits:
            return None, '符号 %r 未找到（模块级函数/类或类内方法）' % name
        if len(hits) > 1:
            return None, ('符号 %r 在多个类中重复定义（%d处），歧义拒绝——'
                          '请用完整路径指定或改用 replace_text 精确替换' % (name, len(hits)))
        node = hits[0]
    else:
        if len(hits) > 1:
            return None, ('符号 %r 有 %d 处模块级定义（条件分支重复定义？），'
                          '歧义拒绝——绝不静默挑一个' % (name, len(hits)))
        node = hits[0]
    start = min([node.lineno] + [d.lineno for d in getattr(node, 'decorator_list', [])])
    end = node.end_lineno or _fallback_end(content, node.lineno)
    return (start, end, node), None


def _fallback_end(content, start_line):
    """极老 Python 无 end_lineno 时退化：按缩进收拢。"""
    lines = content.split('\n')
    ind = len(lines[start_line - 1]) - len(lines[start_line - 1].lstrip())
    end = start_line
    for i in range(start_line, len(lines)):
        l = lines[i]
        if l.strip() and (len(l) - len(l.lstrip())) <= ind:
            break
        end = i + 1
    return end


def replace_symbol(path, name, new_code, project_dir=None):
    """【三期收编】转发 edit_symbol_core（唯一实现）。

    兼容映射（历史 API → core 语义）：
    - 空 new_code（剥空行后为空）→ operation=delete；
    - 其余 → operation=replace；返回 (ok, message, detail) 三元组不变。

    新守卫链（继承自 edit_symbol_core，此前本模块缺失）：
    写闸 readonly 硬拦 / 双重语法门 / 备份 / journal undo 登记 / readguard 清指纹 /
    freshness 预检警告并入 message。
    """
    from tools.coding.backend.edit_symbol import edit_symbol_core

    # 历史兼容：先按旧语义判空（空 = delete）；core 内部也再校验一次
    nl = str(new_code or '').replace('\r\n', '\n').split('\n')
    if not [l for l in nl if l.strip()]:
        op = 'delete'
    else:
        op = 'replace'

    path = os.path.abspath(str(path or ''))
    if not os.path.exists(path):
        return False, '文件不存在: %s' % path, None

    r = edit_symbol_core(path, op, name, new_code, None)

    if not r.get('ok'):
        # 错误消息兼容：core 的定位失败语义与历史一致（未找到/歧义/语法损坏）
        return False, r.get('error', '未知错误'), None

    op_desc = ('已整块删除（第%d-%d行）' % tuple(r['span_ln'])) if op == 'delete' \
        else ('已替换（原第%d-%d行 → 新%d行）' % (r['span_ln'][0], r['span_ln'][1], r['lines_after']))
    msg = '符号 %r %s' % (name, op_desc)
    if r.get('freshness'):
        msg += ' | ' + r['freshness']  # 三期新增：freshness 警告并入消息（软提醒）
    detail = {'op': op, 'via': 'edit_symbol_core', 'backup_path': r.get('backup_path'),
              'undo': bool(r.get('backup_path'))}
    if op == 'replace':
        detail.update({'old_lines': r['span_ln'], 'new_lines': r['lines_after']})
    return True, msg, detail
