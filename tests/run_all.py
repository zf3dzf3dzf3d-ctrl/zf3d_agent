# -*- coding: utf-8 -*-
"""tests/run_all.py —— 统一测试门面（delta 2026-12-06 测试基建攻坚）。

【背景】仓库测试基建脚本式与 pytest 混杂：根 tests/ 下 110+ 测试文件，
三种 runner 并存（run_tests.py 函数收集式只盯编辑精度套件 / run_regression_all.py
子进程清单式 / run_collab_all.py 协作专项），且捆绑 Python **无 pytest**
（python\\python.exe -m pytest → No module named pytest 实证 2026-12-06）。
本文件是零依赖统一门面：一个入口覆盖三类测试，对标 pytest 收集语义但零依赖。

【三类测试】
  A 函数级：模块内定义 def test_*() —— importlib 加载后逐函数调用，
    任意异常=失败（沿用 run_tests.py 的正式范式）。
  B 脚本式：模块级无 test_* 入口、靠 exit code 表达结果的一次性实测脚本
    （如 test_fullchain_boot.py）—— 子进程隔离运行，exit 0=过。
    安全性：沿用 tests/conftest.py 的 AST 两级收集规则（A4 20261123），
    只把「无 test_* 入口且含模块级 exit 调用」的文件判为脚本式，
    import 前先 py_compile 语法体检，防污染收集进程。
  C smoke：server/tests/smoke_test.py —— 生产护栏脚本，--smoke 显式才跑。

【用法】（工作目录=项目根）
  python\\python.exe -X utf8 tests/run_all.py               # 全量（函数级+脚本式）
  python\\python.exe -X utf8 tests/run_all.py --quick       # 只跑函数级（秒级）
  python\\python.exe -X utf8 tests/run_all.py --smoke       # 追加生产 smoke
  python\\python.exe -X utf8 tests/run_all.py tests/test_cron_expr.py  # 指定文件
  python\\python.exe -X utf8 tests/run_all.py --json out.json          # 报告落盘

【退出码】全绿=0，有红=1（可挂 pre-commit / CI 门禁）。
【报告】--json <path> 或默认落盘 server/data/eval/test_report-<ts>.json
（.gitignore 覆盖 data/，报告不进版本库）。
"""
import glob
import importlib.util
import json
import os
import py_compile
import subprocess
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'server'))  # util_policy 等服务端模块（生产运行时同款）

TESTS_DIR = os.path.join(ROOT, 'tests')
PY = sys.executable
SMOKE_PATH = os.path.join(ROOT, 'server', 'tests', 'smoke_test.py')
DEFAULT_REPORT_DIR = os.path.join(ROOT, 'server', 'data', 'eval')


# ────────────────────────── 收集（AST 两级规则，沿用 conftest.py A4 范式）──────────────────────────
def _ast_tree(path):
    try:
        import ast
        with open(path, 'r', encoding='utf-8-sig', errors='replace') as f:
            return ast.parse(f.read())
    except SyntaxError:
        return None


def _has_pytest_entry(path):
    """文件内定义了 def test_* 入口函数 = 作者显式声明 pytest 安全 → 函数级收集。"""
    tree = _ast_tree(path)
    if tree is None:
        return False
    import ast
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith('test_')
               for n in tree.body)


def _has_toplevel_exit(path):
    """模块顶层（含顶层 if __main__ 守卫块）有 exit/sys.exit 调用 → 脚本式特征。"""
    tree = _ast_tree(path)
    if tree is None:
        return True  # 解析失败按脚本式走子进程+py_compile 预检，绝不 import 进本进程
    import ast
    for node in tree.body:
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                fn = sub.func
                if isinstance(fn, ast.Name) and fn.id == 'exit':
                    return True
                if isinstance(fn, ast.Attribute) and fn.attr == 'exit':
                    return True
    return False


def collect():
    """返回 (func_files, script_files)。函数级优先：定义了 test_* 入口就算函数级。"""
    func_files, script_files = [], []
    for p in sorted(glob.glob(os.path.join(TESTS_DIR, 'test_*.py'))):
        if _has_pytest_entry(p):
            func_files.append(p)
        elif _has_toplevel_exit(p):
            script_files.append(p)
        else:
            # 无入口、无 exit：也按函数级试跑（无 test_* 函数时计 0 断言，不算红）
            func_files.append(p)
    return func_files, script_files


# ────────────────────────── A 函数级执行（importlib 范式）──────────────────────────
def run_func_file(path):
    """返回 dict：{path, kind:'func', total, passed, failed:[(name, err)]}。

    【运行时兜底 2026-12-06】若 exec_module 期间抛 SystemExit（模块级 sys.exit 的
    脚本式文件被 AST 漏判为函数级），返回 kind='exit_at_import' 交调用方转子进程
    重跑——SystemExit 继承 BaseException，except Exception 接不住，绝不能放行
    （否则脚本退出码冒充门面退出码 = 假阳性，test_cron_expr.py 实测踩坑）。
    """
    name = os.path.splitext(os.path.basename(path))[0]
    rec = {'path': os.path.relpath(path, ROOT).replace('\\', '/'), 'kind': 'func',
           'total': 0, 'passed': 0, 'failed': []}
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except SystemExit as e:
        return {'path': rec['path'], 'kind': 'exit_at_import',
                'exit_code': e.code if isinstance(e.code, int) else 1}
    except Exception as e:
        rec['failed'].append(('(import)', '%s: %s' % (type(e).__name__, e)))
        return rec
    tests = sorted((n, f) for n, f in vars(mod).items()
                   if n.startswith('test_') and callable(f))
    rec['total'] = len(tests)
    for tname, fn in tests:
        try:
            fn()
            rec['passed'] += 1
        except Exception as e:
            rec['failed'].append((tname, '%s: %s' % (type(e).__name__, e)))
    return rec


# ────────────────────────── B 脚本式执行（子进程隔离）──────────────────────────
SCRIPT_TIMEOUT = int(os.environ.get('ZF_TEST_SCRIPT_TIMEOUT', '120'))


def run_script_file(path):
    """返回 dict：{path, kind:'script', exit, ms, tail:[...] }。exit 0=过。"""
    rel = os.path.relpath(path, ROOT)
    t0 = time.time()
    try:
        p = subprocess.run([PY, '-X', 'utf8', path], capture_output=True, text=True,
                           encoding='utf-8', errors='replace', cwd=ROOT,
                           timeout=SCRIPT_TIMEOUT)
        exit_code, tail_src = p.returncode, ((p.stdout or '') + (p.stderr or ''))
    except subprocess.TimeoutExpired:
        exit_code, tail_src = -9, 'TIMEOUT %ss' % SCRIPT_TIMEOUT
    ms = round((time.time() - t0) * 1000, 1)
    tail = [l for l in tail_src.strip().splitlines() if l.strip()][-5:]
    return {'path': rel.replace('\\', '/'), 'kind': 'script', 'exit': exit_code,
            'ms': ms, 'tail': tail}


def _py_compile_ok(path):
    """语法体检：炸脚本不进收集进程。字节码写临时文件——Windows os.devnull('nul')
    是非 regular file，py_compile 会 FileExistsError 拒写（2026-12-06 实测踩坑）。"""
    import tempfile
    try:
        fd, tmp = tempfile.mkstemp(suffix='.pyc')
        os.close(fd)
        try:
            py_compile.compile(path, cfile=tmp, doraise=True)
            return True, ''
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    except py_compile.PyCompileError as e:
        return False, str(e)[:300]


# ────────────────────────── 主流程 ──────────────────────────
def main(argv):
    t0 = time.time()
    quick = '--quick' in argv
    smoke = '--smoke' in argv
    json_path = None
    if '--json' in argv:
        i = argv.index('--json')
        json_path = argv[i + 1] if i + 1 < len(argv) else None
    explicit = [a for a in argv[1:] if a.endswith('.py') and os.path.exists(a)]

    if explicit:
        # 显式传文件同样走 AST 两级分类（与 collect() 同口径），
        # 防脚本式文件被 importlib 直跑劫持门面退出码（test_cron_expr.py 实测踩坑）。
        func_files, script_files = [], []
        for a in explicit:
            ap = os.path.abspath(a)
            if _has_pytest_entry(ap) or not _has_toplevel_exit(ap):
                func_files.append(ap)
            else:
                script_files.append(ap)
    else:
        func_files, script_files = collect()

    report = {'ts': time.strftime('%Y-%m-%d %H:%M:%S'), 'mode': 'explicit' if explicit
              else ('quick' if quick else 'full'), 'func': [], 'scripts': [], 'smoke': None}

    # A 函数级（exit_at_import 兜底：AST 漏判的模块级 sys.exit 脚本转子进程重跑）
    f_total = f_pass = 0
    f_fail_files = []
    s_ok = s_total = 0
    for p in func_files:
        rec = run_func_file(p)
        if rec.get('kind') == 'exit_at_import':
            okc, err = _py_compile_ok(p)
            if okc:
                srec = run_script_file(p)
            else:
                srec = {'path': rec['path'], 'kind': 'script', 'exit': -8, 'ms': 0,
                        'tail': ['py_compile: %s' % err]}
            report['scripts'].append(srec)
            s_total += 1
            if srec['exit'] == 0:
                s_ok += 1
                print('[PASS-SCRIPT] %s  (%.1fs)  [运行时重分类→脚本式]'
                      % (srec['path'], srec['ms'] / 1000))
            else:
                print('[FAIL-SCRIPT] %s  exit=%s  [运行时重分类→脚本式]'
                      % (srec['path'], srec['exit']))
                for l in srec['tail']:
                    print('    |', l)
            continue
        report['func'].append(rec)
        f_total += rec['total']
        f_pass += rec['passed']
        if rec['failed']:
            f_fail_files.append(rec['path'])
            print('[FAIL-FUNC] %s  (%d/%d)' % (rec['path'], rec['passed'], rec['total']))
            for n, err in rec['failed'][:8]:
                print('    - %s: %s' % (n, err))
        else:
            print('[PASS-FUNC] %s  (%d/%d)' % (rec['path'], rec['passed'], rec['total']))

    # B 脚本式（s_ok/s_total 已在 A 段前初始化，exit_at_import 兜底共用计数）
    if not quick:
        for p in script_files:
            okc, err = _py_compile_ok(p)  # 语法预检：炸脚本不进收集进程
            if not okc:
                rec = {'path': os.path.relpath(p, ROOT).replace('\\', '/'), 'kind': 'script',
                       'exit': -8, 'ms': 0, 'tail': ['py_compile: %s' % err]}
            else:
                rec = run_script_file(p)
            report['scripts'].append(rec)
            s_total += 1
            if rec['exit'] == 0:
                s_ok += 1
                print('[PASS-SCRIPT] %s  (%.1fs)' % (rec['path'], rec['ms'] / 1000))
            else:
                print('[FAIL-SCRIPT] %s  exit=%s' % (rec['path'], rec['exit']))
                for l in rec['tail']:
                    print('    |', l)

    # C smoke
    if smoke and os.path.exists(SMOKE_PATH):
        rec = run_script_file(SMOKE_PATH)
        rec['path'] = os.path.relpath(SMOKE_PATH, ROOT).replace('\\', '/')
        report['smoke'] = rec
        s_total += 1
        if rec['exit'] == 0:
            s_ok += 1
            print('[PASS-SMOKE] %s (%.1fs)' % (rec['path'], rec['ms'] / 1000))
        else:
            print('[FAIL-SMOKE] %s exit=%s' % (rec['path'], rec['exit']))
            for l in rec['tail']:
                print('    |', l)

    # 汇总
    elapsed = round(time.time() - t0, 1)
    total = f_total + s_total
    passed = f_pass + s_ok
    bad = total - passed
    print('=' * 60)
    print('RUN_ALL RESULT: total=%d pass=%d fail=%d  elapsed=%ss  mode=%s'
          % (total, passed, bad, elapsed, report['mode']))
    if f_fail_files:
        print('FUNC-FAILED FILES: %s' % ', '.join(f_fail_files))

    # JSON 报告（--json 指定路径；默认落 server/data/eval/，gitignore 覆盖不进库）
    if json_path is None and not explicit:
        os.makedirs(DEFAULT_REPORT_DIR, exist_ok=True)
        json_path = os.path.join(DEFAULT_REPORT_DIR,
                                 'test_report-%s.json' % time.strftime('%Y%m%d-%H%M%S'))
    if json_path:
        report['summary'] = {'total': total, 'passed': passed, 'failed': bad,
                             'elapsed_s': elapsed}
        try:
            parent = os.path.dirname(os.path.abspath(json_path))
            if parent and not os.path.isdir(parent):
                os.makedirs(parent, exist_ok=True)
            with open(json_path, 'w', encoding='utf-8') as f:
                json.dump(report, f, ensure_ascii=False, indent=1)
            print('REPORT: %s' % json_path)
        except Exception as e:
            print('REPORT-WRITE-FAIL: %s' % e)
    sys.exit(0 if bad == 0 else 1)


if __name__ == '__main__':
    main(sys.argv)
