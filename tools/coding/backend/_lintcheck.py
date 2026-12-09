# -*- coding: utf-8 -*-
"""
_lintcheck - 编辑后语法预检内核（编辑精度三期 G2，bravo 2026-12-06）

定位：replace_text / edit_symbol 成功落盘后的「写后即检」防线。对标：
- Claude Code Edit 工具的 lint 反馈回路（编辑后立即跑 linter，把诊断回给模型自纠）
- Aider 的 auto-lint 思想（suggestion 循环：检出问题-报告-模型决定是否撤销）

纯函数内核（无 IO / 无状态，可独立单测）：
  syntax_check(text, filename) -> (ok, err)
      .py  -> ast.parse 语法门（复用 edit_symbol._syntax_ok 语义，行号+消息）
      .js/.mjs/.cjs -> node --check 轻量门（可用性探测失败时降级跳过，不阻断）
      其它扩展名 -> ('none', '') 视为不适用（JSON/YAML 等交给 fprot 现有闸）

决策红线（宁告警不静默、宁明确失败不错误自动）：
  - lint_policy='warn'（默认）：只告警不回滚——检查不可用/超时/语言不支持一律放行，
    绝不因「检不了」而拦截正常编辑
  - lint_policy='auto_rollback'：语法破损时由调用方执行回滚（本模块只判定，不执行 IO）；
    回滚动作在 replace_text 接线层完成（成功路径已有 journal+backup 链）
  - 本模块永远不抛异常给调用方（内部吞错返回 ('skip', 原因)），检查失败≠编辑失败
"""
import ast

# 支持 ast 门控的扩展名（Python 全家族）
_PY_EXTS = ('.py', '.pyw')
# node --check 门控的扩展名
_JS_EXTS = ('.js', '.mjs', '.cjs')
_JS_CHECK_TIMEOUT = 10  # 秒；node 超过即视为不可用（防卡编辑主链路）

# node 可用性缓存（进程级一次探测；None=未探测，False=不可用，str=解释器路径）
_node_cache = {'path': None, 'probed': False}


def syntax_check(text, filename=''):
    """写后语法门。返回 (status, detail)：
    ok    - 语法通过
    broken- 语法破损，detail=L<行>: <消息>
    none  - 该扩展名无适用检查器（调用方按 warn 放行）
    skip  - 检查器不可用/超时/内部错误（绝不因此拦截编辑），detail 含原因
    """
    low = (filename or '').lower()
    if low.endswith(_PY_EXTS):
        return _py_check(text)
    if low.endswith(_JS_EXTS):
        return _js_check(text, filename)
    return 'none', ''


def _py_check(text):
    try:
        ast.parse(text)
        return 'ok', ''
    except SyntaxError as e:
        return 'broken', 'L%s: %s' % (e.lineno, e.msg)
    except (ValueError, RecursionError, TypeError) as e:
        # 极端输入（None/超深嵌套等）：按「检不了」处理，放行不拦截
        return 'skip', 'py-check unavailable: %s' % e


def _js_check(text, filename):
    node = _probe_node()
    if not node:
        return 'skip', 'node not available'
    import subprocess
    import os
    import tempfile
    try:
        fd, tmp = tempfile.mkstemp(suffix=os.path.splitext(filename)[1] or '.js')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8', newline='') as f:
                f.write(text)
            p = subprocess.run(
                [node, '--check', os.path.abspath(tmp)],
                capture_output=True, text=True, timeout=_JS_CHECK_TIMEOUT)
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
        if p.returncode == 0:
            return 'ok', ''
        return 'broken', (p.stderr or p.stdout or 'syntax error').strip()[:300]
    except subprocess.TimeoutExpired:
        return 'skip', 'node --check timeout'
    except Exception as e:
        return 'skip', 'js-check error: %s' % e


def _probe_node():
    """node 可用性探测（一次进程缓存）。找不到/执行失败返回 None。"""
    if _node_cache['probed']:
        return _node_cache['path']
    _node_cache['probed'] = True
    import shutil
    import subprocess
    cand = shutil.which('node')
    if not cand:
        return None
    try:
        p = subprocess.run([cand, '--version'], capture_output=True,
                           text=True, timeout=5)
        if p.returncode == 0:
            _node_cache['path'] = cand
    except Exception:
        pass
    return _node_cache['path']


def decide(policy, status, detail=''):
    """按 lint_policy 对 syntax_check 结果做终审。返回 (allow, warn_msg)。
    policy: 'warn'（默认，永不拦截）| 'auto_rollback'（broken 时允许回滚）
    """
    if status == 'broken':
        if policy == 'auto_rollback':
            return False, '语法破损，已按 auto_rollback 策略回滚：%s' % detail
        return True, '【语法预检告警】文件已写入但检测到语法问题（请尽快修复或 undo_last 撤销）：%s' % detail
    # ok / none / skip 一律放行；skip/none 附原因供模型知情
    if status == 'skip':
        return True, ''
    return True, ''
