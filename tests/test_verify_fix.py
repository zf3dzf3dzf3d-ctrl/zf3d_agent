# -*- coding: utf-8 -*-
# [类20 假测试治理 2026-12-07 delta] 本文件原为纯 print 假测试（26类评审报告类20 点名：
# "脚本测试步 stdout 全部 DEVNULL——打印 'FAIL x5' 但忘写 exit 1 的文件照样 PASS"），
# 现改造为真断言棘轮测试：断言失败必 sys.exit(1)，并内置 FAIL 路径自证通道。
# 语义（与仓库现状对齐的口径）：
#   A1 棘轮：server/routes 的 except:pass 残留 ≤ 基线（只降不升；清理后请人工下调基线收紧）。
#   A2 拷贝纪律：def _dbg( 受控调试钩子（【吞异常治理 2026-12-02 bravo】制度，72 个路由文件
#      均为真源 server/routes/_shared.py 的平移拷贝）——所有副本剥 docstring 后函数体
#      AST 必须与真源同构，禁止任何一份各自演化（漂移即 FAIL；真源 _shared.py 演进后
#      需同步 71 份拷贝再过本闸）。
# 单跑：python\python.exe -X utf8 tests/test_verify_fix.py   （工作目录必须是项目根）
# 自证：set ZF_VERIFY_FIX_SELFTEST=1 后同命令 → 临时夹具注入超标残留+漂移 _dbg，
#       断言测试逻辑能检出双 FAIL（证明 FAIL 路径真实有效，非形式化绿灯）。
import os
import re
import sys
import ast
import shutil
import pathlib
import tempfile

sys.stdout.reconfigure(encoding='utf-8')

# —— 棘轮基线（只降不升；清理 except:pass 后请人工下调此值）——
BASELINE_EXCEPT_PASS = 28   # 2026-12-07 delta：_dbg 拷贝同步消灭 71 份旧版钩子的 try/except pass
                            # （99→28 实测口径），按棘轮纪律收紧到当前真值。
_DBG_OWNER = 'server/routes/_shared.py'  # _dbg 受控钩子唯一真源
EXCEPT_PASS_RE = re.compile(r'except[^:]*:\s*\n\s*pass')  # 沿用原版口径，防语义漂移


def _dbg_ast_dump(src):
    """取 src 中 def _dbg 的函数体规范化 AST dump（剥 docstring，只比逻辑形态）"""
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == '_dbg':
            body = list(node.body)
            if body and isinstance(body[0], ast.Expr) and \
               isinstance(getattr(body[0], 'value', None), ast.Constant) and \
               isinstance(body[0].value.value, str):
                body = body[1:]  # 剥 docstring
            return ast.dump(ast.Module(body=body, type_ignores=[]))
    return None


def scan(root='.'):
    """扫描 <root>/server/routes：返回 (except_pass_count, {file: _dbg_ast_dump 或 None})"""
    routes = pathlib.Path(root) / 'server' / 'routes'
    count, dbg_map = 0, {}
    for f in sorted(routes.rglob('*.py')):
        try:
            t = f.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            continue
        n = len(EXCEPT_PASS_RE.findall(t))
        if n:
            count += n
        if re.search(r'\bdef _dbg\s*\(', t):
            try:
                dbg_map[str(f).replace('\\', '/')] = _dbg_ast_dump(t)
            except SyntaxError:
                dbg_map[str(f).replace('\\', '/')] = None
    return count, dbg_map


def check(root='.'):
    """真断言核心：返回 (ok, lines)。任何断言不成立即 ok=False。"""
    lines, ok = [], True
    count, dbg_map = scan(root)
    # A1 棘轮：except:pass 残留 ≤ 基线（只降不升）
    if count > BASELINE_EXCEPT_PASS:
        lines.append(
            f'FAIL A1 except:pass 残留 {count} > 棘轮基线 {BASELINE_EXCEPT_PASS}'
            f'（禁止净新增；清理后请同步下调基线收紧棘轮）')
        ok = False
    else:
        tip = '（已低于基线，建议下调基线收紧棘轮）' if count < BASELINE_EXCEPT_PASS else ''
        lines.append(f'PASS A1 except:pass 残留 {count} ≤ 棘轮基线 {BASELINE_EXCEPT_PASS}{tip}')
    # A2 拷贝纪律：全部 _dbg 副本与真源同构（剥 docstring 后 AST 一致）
    golden = dbg_map.get(_DBG_OWNER)
    if golden is None:
        lines.append(f'FAIL A2 真源缺失：{_DBG_OWNER} 未定义 _dbg（受控钩子真源被删/损坏）')
        ok = False
    else:
        drifted = sorted(p for p, d in dbg_map.items() if p != _DBG_OWNER and d != golden)
        if drifted:
            lines.append(
                f'FAIL A2 _dbg 副本漂移 {len(drifted)} 份（与真源 {_DBG_OWNER} AST 不同构）'
                f' → {drifted[:5]}（受控钩子 72 份拷贝必须同构，演进请先改真源再同步全部拷贝）')
            ok = False
        else:
            lines.append(
                f'PASS A2 _dbg 受控钩子 {len(dbg_map)} 份全同构（真源 {_DBG_OWNER}，零漂移）')
    return ok, lines


def selftest():
    """FAIL 路径自证：构造夹具目录注入超标残留+漂移 _dbg，断言 check() 必报双 FAIL。"""
    tmp = tempfile.mkdtemp(prefix='zf_verify_fix_selftest_')
    try:
        routes = pathlib.Path(tmp) / 'server' / 'routes'
        routes.mkdir(parents=True)
        # 夹具1：101 处 except:pass（> 基线 99）
        body = '\n'.join(
            'def f%d():\n    try:\n        pass\n    except Exception:\n        pass' % i
            for i in range(101))
        (routes / 'a_legacy.py').write_text(body, encoding='utf-8')
        # 夹具2：真源 + 漂移副本（函数体不同：多一行 print）
        (routes / '_shared.py').write_text(
            'def _dbg(w, e):\n    import os\n    if os.environ.get("ZF_DEBUG"):\n'
            '        print("[zf-dbg]", w)\n', encoding='utf-8')
        (routes / 'b_drift.py').write_text(
            'def _dbg(w, e):\n    import os\n    if os.environ.get("ZF_DEBUG"):\n'
            '        print("[zf-dbg]", w)\n        print("extra drift")\n', encoding='utf-8')
        ok, lines = check(tmp)
        got_a1 = any(l.startswith('FAIL A1') for l in lines)
        got_a2 = any(l.startswith('FAIL A2') for l in lines)
        good = (not ok) and got_a1 and got_a2
        print(f'PASS S1 自证夹具双 FAIL 检出（A1={got_a1} A2={got_a2}）' if good
              else f'FAIL S1 自证失败：ok={ok} A1={got_a1} A2={got_a2}')
        for l in lines:
            print('    ' + l)
        if not good:
            print('== test_verify_fix selftest: FAIL（FAIL 路径未生效，测试逻辑失灵）==')
            sys.exit(1)
        print('PASS S2 FAIL 路径真实有效（exit 1 通道已证，非形式化绿灯）')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    if os.environ.get('ZF_VERIFY_FIX_SELFTEST'):
        selftest()
        return
    ok, lines = check()
    for l in lines:
        print(l)
    if not ok:
        print('== test_verify_fix: FAIL（exit 1）==')
        sys.exit(1)
    print('== test_verify_fix: ALL PASS ==')


if __name__ == '__main__':
    main()
