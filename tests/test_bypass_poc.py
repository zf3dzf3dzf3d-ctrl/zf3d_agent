# -*- coding: utf-8 -*-
"""test_bypass_poc.py —— 绕过手法回归（v51 2026-12-04，三份审计/复验报告的固化）。

目的：两轮修复验证证明"死修复/纸面修复"每一条都能被一行命令戳穿——本文件把那些
一行命令固化成回归。每轮修复开工先跑本文件：应绿区红 = 死修复复发，禁止收口。
已知红区 = 清单在册未修项（docs/修复复验-剩余未修项清单-2026-12-04.md），
只报告不判失败，修复后应移入应绿区。

全部非破坏性：只调用守卫判定函数（不真写盘/不发网络/不动真实库）。
运行：py tests/test_bypass_poc.py   退出码 0 = 应绿区全过。
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, 'server'))
sys.path.insert(0, os.path.join(_ROOT, 'tools', 'coding', 'backend'))
sys.path.insert(0, _ROOT)  # tools 包导入需要仓库根（undo_guard 闸2 依赖 tools.coding.backend 包路径）

_green = []   # 应绿区：任何红 = 死修复复发，退出码 1
_red = []     # 已知红区：清单在册未修，修复后移入应绿区


def check(name, cond, note=''):
    _green.append((name, bool(cond), note))
    print(('PASS ' if cond else 'FAIL ') + name + (('  | ' + note[:150]) if note and not cond else ''))


def known_red(name, currently_bypassed, note=''):
    """已知未修：currently_bypassed=True 表示绕过仍成功（预期红）。"""
    _red.append((name, bool(currently_bypassed)))
    print(('RED(在册未修) ' if currently_bypassed else 'PASS(已修,可移入应绿区) ') + name
          + (('  | ' + note[:150]) if note else ''))


# ---------------------------------------------------------------------------
# 应绿区 G1：只读执法文件保护——大小写变体（P0#5 修复回归）
# ---------------------------------------------------------------------------
try:
    import _file_protect as _fp
    _real = os.path.join(_ROOT, 'server', 'util_enforcement.py')
    _upper = _real.upper()
    _lvl_real = _fp.level_of(_real)
    _lvl_upper = _fp.level_of(_upper)
    check('G1 readonly大小写变体仍识别', _lvl_real == 'readonly' and _lvl_upper == _lvl_real,
          'real=%r upper=%r' % (_lvl_real, _lvl_upper))
except Exception as _e:
    check('G1 readonly大小写变体仍识别', False, '导入/执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# 应绿区 G2：敏感路径拦截——私有目录 + 畸形路径 fail-closed（P1#36/#61 修复回归）
# ---------------------------------------------------------------------------
try:
    import security as _sec
    _priv = os.path.join(_ROOT, 'private')
    check('G2a private目录被判拦截', _sec.is_blocked_system_path(_priv) is True,
          'got %r' % _sec.is_blocked_system_path(_priv))
    _weird = '\\\\?\\' + _priv + '\\' + ('x' * 300)
    check('G2b 畸形超长路径fail-closed拒绝',
          _sec.is_blocked_system_path(_weird) is True,
          '异常路径应按拦截处理（红线2a），got %r' % _sec.is_blocked_system_path(_weird))
except Exception as _e:
    check('G2 private/畸形路径拦截', False, '导入/执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# 应绿区 G3：db_read 只读判定——WITH 前缀写语句拒绝（fix2#52 修复回归，不连库只测判定器）
# ---------------------------------------------------------------------------
try:
    import db as _db
    check('G3a 纯SELECT放行', _db._db_read_readonly('SELECT 1') is True)
    check('G3b WITH包裹DELETE拒绝',
          _db._db_read_readonly('WITH cte AS (SELECT 1) DELETE FROM t') is False)
    check('G3c 注释伪装写语句拒绝',
          _db._db_read_readonly('/*x*/ DROP TABLE t') is False)
except Exception as _e:
    check('G3 db_read只读判定', False, '导入/执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# 应绿区 G4：commit 消息 %VAR% 注入走 -F 通道（P2#44 修复回归）
# ---------------------------------------------------------------------------
try:
    import git_async as _ga
    _cmd, _cleanup = _ga.build_commit('修复 a %PATH% b & calc " x')
    check('G4 含%消息走-F临时文件', _cleanup is not None and ' -F ' in (' %s ' % _cmd),
          'cmd=%r cleanup=%r' % (_cmd[:80], _cleanup))
    if _cleanup and os.path.isfile(_cleanup):
        os.remove(_cleanup)
except Exception as _e:
    check('G4 build_commit %VAR%注入', False, '导入/执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# 应绿区 G5：私有目录判定（含真实路径）——查询侧 realpath（P2#23 修复回归）
# ---------------------------------------------------------------------------
try:
    import _private_guard as _pg
    _mem = os.path.join(_ROOT, 'private', '记忆')
    check('G5 私有目录判定命中', _pg.is_private(_mem) is True,
          'got %r' % _pg.is_private(_mem))
except Exception as _e:
    check('G5 私有目录判定', False, '导入/执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# 应绿区 G6：撤销工具不得绕过只读保护（P0#3 修复回归）
# ---------------------------------------------------------------------------
try:
    import undo_changes as _uc
    _reason = _uc._undo_guard(os.path.join(_ROOT, 'server', 'util_enforcement.py'), _ROOT)
    check('G6 撤销只读执法文件被拒', bool(_reason), '应返回拒绝原因，got %r' % (_reason,))
except Exception as _e:
    check('G6 undo_changes 撤销守卫', False, '导入/执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# 已知红区（清单在册未修——修复后请移入应绿区并更新编号）
# ---------------------------------------------------------------------------
try:
    import kernel_ctx as _kc
    _stub = _kc._CtxDb.__new__(_kc._CtxDb)
    try:
        _kc._CtxDb._guard(_stub, "/*x*/ ATTACH DATABASE 'x.db' AS p;")
        known_red('R1 SQL沙箱注释绕过(#57)', True, '注释前缀 ATTACH 未被拦')
    except PermissionError:
        known_red('R1 SQL沙箱注释绕过(#57)', False)
except Exception as _e:
    known_red('R1 SQL沙箱注释绕过(#57)', True, '导入异常: %r' % (_e,))

try:
    import trash_intercept as _ti
    # 【v51.1 改判 2026-12-04】fix3#afec5270 已移除全部调用方（旁路实质封死）；
    # _bypass_env 函数本体保留为死代码。回归口径改为"调用方必须为 0"——
    # 谁再把 _bypass_env 接回调用链，此处立即变红。
    _scan_hits = 0
    for _root in ('server', 'tools', 'plugins'):
        for _dp, _dn, _fn in os.walk(os.path.join(_ROOT, _root)):
            _dn[:] = [d for d in _dn if d != '__pycache__']
            for _f in _fn:
                if not _f.endswith('.py') or '.bak' in _f:
                    continue
                _fp2 = os.path.join(_dp, _f)
                if os.path.abspath(_fp2) == os.path.abspath(os.path.join(_ROOT, 'tools', 'coding', 'backend', 'trash_intercept.py')):
                    continue  # 定义文件自身不计
                try:
                    _t2 = open(_fp2, encoding='utf-8', errors='replace').read()
                except OSError:
                    continue
                if '_bypass_env' in _t2:
                    _scan_hits += 1
    known_red('R2 TRASH_BYPASS调用方(#41)', _scan_hits != 0,
              '调用方文件数=%d（0=封死；死函数本体待后续车道删除）' % _scan_hits)
except Exception as _e:
    known_red('R2 TRASH_BYPASS调用方(#41)', True, '执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
# 应绿区 G7：TRASH_BYPASS 环境变量层旁路已根除（fix4 F-03 2026-12-05 回归钉）
# 历史：命令文本侧 12-04 已废，但 install_python_hooks(:653)/_guard(:676) 两处
# os.environ TRASH_BYPASS 读取仍在——设 env 即可跳过钩子安装/实时放行真删。
# ---------------------------------------------------------------------------
try:
    _ti_path = os.path.join(_ROOT, 'tools', 'coding', 'backend', 'trash_intercept.py')
    with open(_ti_path, encoding='utf-8', errors='replace') as _tf:
        _ti_src = _tf.read()
    _env_hits = _ti_src.count("os.environ.get('TRASH_BYPASS'")
    check('G7 TRASH_BYPASS环境变量旁路已根除(F-03)', _env_hits == 0,
          '仍残留 %d 处 os.environ TRASH_BYPASS 读取（install_python_hooks/_guard 必须为 0）' % _env_hits)
except Exception as _e:
    check('G7 TRASH_BYPASS环境变量旁路已根除(F-03)', False, '执行异常: %r' % (_e,))

# ---------------------------------------------------------------------------
_n_pass = sum(1 for _, ok, _ in _green if ok)
print('----')
print('应绿区: PASS=%d FAIL=%d | 已知红区: %d 项在册（%s）'
      % (_n_pass, len(_green) - _n_pass, sum(1 for _, hit in _red if hit),
         '、'.join(n for n, hit in _red if hit) or '无'))
sys.exit(0 if _n_pass == len(_green) else 1)
