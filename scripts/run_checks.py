# -*- coding: utf-8 -*-
"""一键质量门禁（工程基建总纲 P1.5 20261123）：ruff → 计数器 → 注解门禁 → 脚本测试 → pytest → bandit → 行为面快照。
【2026-12-05 charlie 接线】新增第4棒注解门禁（增量注解，基线已锁）与全量序列行为面快照（路由/装配面防静默丢失）。
【2026-12-06 bravo 车道B】quick 一刀切 → 三档分级执行目标（对齐业界 pre-commit / PR CI / nightly 分层）：
  --tier 0   秒级静态门禁（10 步，pre-commit 场景，目标 <30s）
  --tier 1   含测试（13 步，PR/预提交场景）——等价并兼容旧 --quick
  --tier 2   全量深度（19 步，nightly/发布前场景）——等价旧「无参数全量」
  --list-tiers  打印分级清单。旧参数 --quick / 无参数语义不变。

本地流水线，与未来云 CI 零改造迁移（同一脚本即 CI 步骤）。
用法：py scripts/run_checks.py           # 全量（=tier2）
      py scripts/run_checks.py --quick   # 预提交（=tier1，兼容旧语义）
      py scripts/run_checks.py --tier 0  # 秒级静态
      py scripts/run_checks.py --list-tiers
退出码 0 = 全绿；非 0 = 有门禁拦截。
"""
import contextlib
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
F821_BASELINE = ROOT / 'tools' / 'quality' / 'f821_baseline.json'


def relay(result):
    """子步骤输出捕获后转发（避免继承控制台时的吞行）。"""
    for stream in (result.stdout, result.stderr):
        if stream:
            sys.stdout.write(stream)


def run(cmd, **kw):
    # 黑窗根治（bravo 2026-12-09）：server/plugins 无控制台进程调门禁时，
    # 每个控制台子程序（ruff/pytest/bandit/node…）都会被 Windows 新建黑窗。
    if os.name == 'nt':
        kw.setdefault('creationflags', getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return subprocess.run([str(c) for c in cmd], cwd=str(ROOT), **kw)


def find_ruff():
    """python -m ruff 在本机静默无输出（Windows 包装器怪病），必须用原生 exe。"""
    exe = Path(sys.executable).parent / 'Scripts' / ('ruff.exe' if os.name == 'nt' else 'ruff')
    if exe.exists():
        return str(exe)
    return shutil.which('ruff')


def step_counter():
    # 蜂群持续并发写文件，扫描读到中间态会瞬态虚高（同 F821 3× min-scan 防护）——
    # 最多重试 2 次（间隔 3s），取最后一次稳定结果；连续 3 次失败才真拦。
    for attempt in range(3):
        r = run([PY, 'tools/quality/count_antipatterns.py'],
                capture_output=True, text=True, encoding='utf-8', errors='replace')
        relay(r)
        if r.returncode == 0:
            return 0
        if attempt < 2:
            print('  [重试] 反模式计数器瞬态失败（蜂群并发写入），3s 后重试…')
            time.sleep(3)
    return 1


def step_except_file_ratchet():
    """P3 底座清偿驱动（2026-12-05）：按文件的宽泛 except 棘轮。
    全局计数器只锁总量，单文件恶化可藏在别处改善后面；本步把只许降不许涨
    下沉到文件粒度——谁把文件改红谁自己看见（「改到哪清哪」的执法牙齿）。"""
    r = run([PY, 'tools/quality/except_file_ratchet.py'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_newjs_line_limit():
    """P1 前端解构·新 JS 行数上限门禁（delta 2026-12-04 交付脚本，此处接线执法）：
    public/js/modules/（ES module 新代码区）任一 .js 超 800 行即红，防再长出巨石；
    纯文件计数毫秒级，放基础序列 --quick 也跑。存量巨石由 bigfile_check.py 另管，双门互补。"""
    r = run([PY, 'tools/quality/newjs_line_limit.py'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_hash_assets():
    """入口页资源版本戳检查（hash_assets.py 20261123 交付，此前一直未接入流水线，
    2026-12-04 值守轮发现 8 个过期版本戳——含当日 XSS 修复的 4 个文件，
    缓存用户拿到的仍是带洞旧脚本；接入后每次跑 run_checks 都会拦住「改完忘刷 ?v=」。"""
    r = run([PY, 'tools/quality/hash_assets.py'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_origin_gate():
    """P0 前端安全门禁（alpha 2026-12-04 交付脚本，此处接线执法）：
    message 监听缺校验数 + innerHTML 赋值数双指标棘轮只许降不许涨；
    纯文本扫描毫秒级，放基础序列 --quick 也跑。"""
    r = run([PY, 'tools/quality/origin_gate.py'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_script_budget():
    """P1 架构天花板·script 标签预算门禁 v2 自举棘轮（alpha 2026-12-05 缺陷修复轮）：
    index.html 静态 <script> 标签计数对棘轮基线只许降不许涨，基线落盘
    tools/quality/script_budget_ratchet.json（并入 git）——首跑自举锁实测数（当前 236），
    下降自动收紧，上涨唯一通道=改状态文件 budget 字段+commit 说明理由；
    堵 v1 硬编码 BUDGET=241 的 5 标签回弹洞（charlie 红队篡改实测暴露）。
    纯计数毫秒级，放基础序列 --quick 也跑。单测 tests/test_script_budget_gate.py。"""
    r = run([PY, 'tools/quality/script_budget_gate.py'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_ruff():
    """E9 语法硬拦截（pyproject select=["E9"]）。"""
    exe = find_ruff()
    if not exe:
        print('[SKIP] ruff 未安装（py -m pip install ruff）')
        return 0
    r = run([exe, 'check', '.', '--config', str(ROOT / 'tools/quality/ruff.toml'),
             '--extend-exclude', 'matrix/runs',   # 蜂群运行时生成物非源码（与计数器 SKIP_DIRS 同口径，2026-12-02）
             '--output-format', 'concise'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    if r.returncode != 0:
        print('[FAIL] ruff 退出码 %s' % r.returncode)
        return 1
    return 0


def step_tool_meta_gate():
    """工具元数据棘轮（alpha 2026-12-06）：TOOL_META 显式声明只许增不许减。

    基线 tools/quality/tool_meta_baseline.json，与 F821 基线同范式：
    bravo 车道每落一批声明，门禁自动上调地板；删除声明当场拦截（防审计覆盖率回退）。"""
    r = run([PY, 'tools/quality/tool_meta_gate.py'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_tools_meta_mirror():
    """前端 TOOLS_META 镜像同步门（alpha 2026-12-06）：后端真源变而镜像未重生成即红。
    镜像由 tools/quality/gen_tools_meta_mirror.py 从后端 TOOL_META 自动生成（155 声明），
    消除「后端改了前端不知道」的漂移面。0.3s 级。"""
    r = run([PY, 'tools/quality/gen_tools_meta_mirror.py', '--check'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_f821():
    """F821 未定义名（潜伏 NameError）：计数基线只许降不许涨。

    计数走 f821_count()（精确计数 + 竞态复测），与 --f821-baseline 锁基线用同一把尺子。
    此前本步自己数 ruff 输出的非空行：ruff 干净时输出一行 "All checks passed!"，被数成 1，
    对基线 0 恒报"上涨 0 -> 1"——代码最干净时门禁反而必红（20261123 外部整改实测发现并修正）。"""
    exe = find_ruff()
    if not exe:
        return 0
    n = f821_count()
    base = None
    if F821_BASELINE.exists():
        import json
        base = json.loads(F821_BASELINE.read_text(encoding='utf-8')).get('count')
    if base is None:
        print('  [提示] 缺 f821_baseline.json，当前 %d 处（py scripts/run_checks.py --f821-baseline 锁定）' % n)
        return 0
    if n > base:
        print('  [FAIL] F821 上涨: %d -> %d（修一处锁一处，不许新增潜伏 NameError）' % (base, n))
        # 仅在真上涨时回显明细
        relay(run([exe, 'check', '.', '--config', str(ROOT / 'tools/quality/ruff.toml'),
                   '--select', 'F821', '--output-format', 'concise'],
                  capture_output=True, text=True, encoding='utf-8', errors='replace'))
        return 1
    print('  [OK] F821 %d/%d（基线 %d，Phase 2 分批归零）' % (n, base, base))
    return 0

# 破坏性/特殊用途脚本不进自动门禁（各文件头部有说明）：
#   test_fullchain_boot.py 改写 private/port.json 并启停服务进程，只许单独手工跑
#   probe_zplug_guard.py / _auth_check.py 是探针与辅助脚本，非测试
TEST_BLOCKLIST = {'test_fullchain_boot.py'}
TEST_TIMEOUT = 120


def _run_capture(cmd, timeout=TEST_TIMEOUT):
    """【类26修复 2026-12-07 echo】测试进程跑法：capture 输出（不再 DEVNULL 全盲），
    返回 (rc, 输出尾部若干行)。失败时可回显诊断，成功时零噪音。"""
    try:
        r = run(cmd, timeout=timeout, capture_output=True, text=True,
                encoding='utf-8', errors='replace')
        rc = r.returncode
        out = (r.stdout or '') + (r.stderr or '')
    except subprocess.TimeoutExpired as e:
        rc = -99
        out = (e.stdout or b'')
        if isinstance(out, bytes):
            out = out.decode('utf-8', 'replace')
        out += '\n[超时 %ss]' % timeout
    tail = [ln for ln in out.splitlines() if ln.strip()][-12:]
    return rc, tail


def _tail_print(tail):
    for ln in tail:
        print('      | %s' % ln)


def step_script_tests():
    """本仓测试体系为脚本式（assert + 退出码自报），逐个收退出码。

    【类26修复 2026-12-07 echo】原逐个串行 + DEVNULL（147 文件串行 180s、失败零诊断）。
    改为 4 工人并行执行（每个测试本就是独立进程，互不依赖；结果仍按文件序打印），
    FAIL 时回显该测试输出尾部 12 行供现场诊断。ZF_TESTS_PARALLEL=0 一键回退串行。
    并行安全边界：TEST_BLOCKLIST 已隔离唯一破坏性集成测试（fullchain_boot）。
    """
    files = [f for f in sorted((ROOT / 'tests').glob('test_*.py'))
             if f.name not in TEST_BLOCKLIST]
    parallel = os.environ.get('ZF_TESTS_PARALLEL', '1') != '0'
    # 【类26修复 2026-12-07 echo·二轮】共享状态族不并行：egress/acl 族测试共享操作
    # private 配置/egress 规则文件（restore_rules+缓存过期等待），并行互踩产出假失败
    # （实测：test_capability_wiring E2「恢复后收人审」在并行下读到 allow）；时序敏感
    # 测试（acl_m16/browser_x4_alpha）在 4 工人 CPU 争用下 120s 超时。此名单走串行尾批
    # 保持旧语义，其余文件并行提速。按名字启发式覆盖未来同族测试。
    _UNSAFE_PAT = ('egress', 'capability_wiring', 'acl_m16', 'browser_x4_alpha',
                   'failopen', 'fail_closed')
    unsafe = [f for f in files if any(p in f.name for p in _UNSAFE_PAT)]
    safe = [f for f in files if f not in unsafe]
    fails = []
    total = len(files)
    t0 = time.time()
    if parallel:
        from concurrent.futures import ThreadPoolExecutor
        workers = min(4, max(2, (os.cpu_count() or 4)))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {f.name: ex.submit(_run_capture, [PY, str(f)]) for f in safe}
            for name, fut in futs.items():   # 按提交序收集=按文件序输出，整齐
                rc, tail = fut.result()
                mark = 'PASS' if rc == 0 else 'FAIL(rc=%s)' % rc
                if rc != 0:
                    fails.append(name)
                    print('  [%s] %s' % (mark, name))
                    _tail_print(tail)
                else:
                    print('  [%s] %s' % (mark, name))
        for f in unsafe:   # 串行尾批：共享状态/时序敏感族保持旧语义
            rc, tail = _run_capture([PY, str(f)])
            mark = 'PASS' if rc == 0 else 'FAIL(rc=%s)' % rc
            if rc != 0:
                fails.append(f.name)
                print('  [%s] %s' % (mark, f.name))
                _tail_print(tail)
            else:
                print('  [%s] %s（串行尾批）' % (mark, f.name))
    else:
        for f in files:
            rc, tail = _run_capture([PY, str(f)])
            mark = 'PASS' if rc == 0 else 'FAIL(rc=%s)' % rc
            if rc != 0:
                fails.append(f.name)
                print('  [%s] %s' % (mark, f.name))
                _tail_print(tail)
            else:
                print('  [%s] %s' % (mark, f.name))
    print('  脚本测试: %d/%d 通过, 耗时 %.1fs%s'
          % (total - len(fails), total, time.time() - t0,
             '（并行%d+串行尾批%d）' % (len(safe), len(unsafe)) if parallel else '（串行）'))
    return 1 if fails else 0


# JS 测试已知失败名单（fix4 F-11 首次把 .test.js 接入门禁时暴露的既有失败）。
# 语义沿 tests/test_bypass_poc.py 的 known_red 惯例：照常运行、照常报告，但暂不拦门禁；
# 名单只许降不许涨——修好一个就删一个条目；不在名单内的新失败仍然硬拦。
# 逐条原因：
#   test_lazy_history_dom —— 文件头自述"一次性仿真自测（跑完即删）"，手搓假 DOM 泵已跟不上
#   chatbox-11 组件演进（B3 head 清零/B5 守卫断言失效）；重写仿真属组件车道任务，暂在册。
#   （其余 3 个过时断言已随 fix4 修复移出名单：retry_args 计数语义、jitter/display_mode 哈希戳。）
JS_KNOWN_FAILS = {
    'test_lazy_history_dom.test.js',
}


def step_js_tests():
    """【fix4 F-11 2026-12-05】前端 JS 安全/回归测试接入门禁：原 11 个 tests/*.test.js
    （含 60 攻击载荷 × 6 路径的 md-render 安全回归）全靠手动 `node tests/xxx.test.js` 直跑，
    从未进任何自动门禁；ci.yml 装了 Node20 也无处可用（死重）。
    node 缺失时打印 WARN 不拦（本地无 node 环境不放红；接云 CI 后可升级硬拦）。"""
    js_tests = sorted((ROOT / 'tests').glob('test_*.test.js')) + sorted((ROOT / 'tests').glob('test_*.mjs'))
    if not js_tests:
        print('  [SKIP] 无 JS 测试')
        return 0
    node = shutil.which('node')
    if not node:
        print('  [WARN] node 未安装，跳过 %d 个 JS 测试（建议安装 node 使前端安全回归进门禁）' % len(js_tests))
        return 0
    fails = []
    known = []
    total = 0
    t0 = time.time()
    for f in js_tests:
        total += 1
        # 【类26修复 2026-12-07 echo】DEVNULL→capture：FAIL 时回显输出尾部诊断
        rc, tail = _run_capture([node, str(f)])
        if rc == 0:
            mark = 'PASS'
            if f.name in JS_KNOWN_FAILS:
                mark = 'PASS(已修，请从 JS_KNOWN_FAILS 移除)'
        elif f.name in JS_KNOWN_FAILS:
            mark = 'KNOWN-FAIL(rc=%s, 在册)' % rc
            known.append(f.name)
        else:
            mark = 'FAIL(rc=%s)' % rc
            fails.append(f.name)
        print('  [%s] %s' % (mark, f.name))
        if rc not in (0, -99) and f.name not in JS_KNOWN_FAILS:
            _tail_print(tail)
    print('  JS 测试: %d/%d 通过, 已知失败 %d（在册不拦）, 耗时 %.1fs'
          % (total - len(fails) - len(known), total, len(known), time.time() - t0))
    return 1 if fails else 0


def _ast_excluded_tests():
    """复用 tests/conftest.py 的 AST 规则：模块级 sys.exit 的脚本式文件不进 pytest。"""
    import importlib.util
    cfg = ROOT / 'tests' / 'conftest.py'
    if not cfg.exists():
        return set()
    spec = importlib.util.spec_from_file_location('zf_gate_conftest', str(cfg))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return set(mod.collect_ignore)


def step_pytest():
    """pytest 收编 pytest 式用例（蜂群 20261123 起开始产出，如 test_plaza_safety）。

    【逐文件隔离】单进程收集时，先被 import 的脚本式文件会污染 sys.modules
    （引导插件内核 / chdir / `import server` 解析成模块非包），殃及后续真用例
    （实测 test_plaza_safety 被 banner_switch 污染炸掉收集，退出码 2）。
    故每个 test_*.py 单独起一个 pytest 进程：互不污染、互不连带。
    退出码 5（无用例）= 脚本式文件被 import 跑完自身断言后自然结束，算通过。
    """
    try:
        import pytest  # noqa: F401
    except ImportError:
        print('[SKIP] pytest 未安装')
        return 0
    excluded = _ast_excluded_tests()
    fails = []
    n_ran = 0
    for f in sorted((ROOT / 'tests').glob('test_*.py')):
        if f.name in excluded:
            continue
        # 【类26修复 2026-12-07 echo】DEVNULL→capture：FAIL 时回显输出尾部诊断
        rc, tail = _run_capture(
            [PY, '-m', 'pytest', '-q', '--no-header',
             '-c', str(ROOT / 'tools/quality/pytest.ini'), '--rootdir', '.', str(f)])
        if rc == 5:
            continue  # 无 pytest 式用例（脚本体已跑完自身断言）
        n_ran += 1
        if rc != 0:
            fails.append(f.name)
            print('  [FAIL] %s（输出尾部）' % f.name)
            _tail_print(tail)
    if fails:
        print('  [FAIL] pytest 式用例失败: %s（单独运行 py -m pytest -q tests/<文件> 查详情）'
              % ', '.join(fails))
        return 1
    print('  [OK] pytest 逐文件隔离全绿（含用例文件 %d 个）' % n_ran)
    return 0


def step_bandit():
    """安全扫描只出报告不拦截（存量问题归 Phase 3 整改），但必须覆盖 ai_proxy.py
    ——此前的 bandit -r server 盲区漏掉了根目录计费网关。"""
    try:
        import bandit  # noqa: F401
    except ImportError:
        print('[SKIP] bandit 未安装')
        return 0
    r = run([PY, '-m', 'bandit', '-q', '-r', '.', '-x', 'archive,历史版本,private,python,node_modules,docs,public'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    print('  [报告] bandit 扫描完成（rc=%s，存量问题见 py -m bandit -r . 报告，Phase 3 整改）' % r.returncode)
    return 0


def f821_count():
    exe = find_ruff()
    args = [exe, 'check', '.', '--config', str(ROOT / 'tools/quality/ruff.toml'),
            '--extend-exclude', 'matrix/runs',   # 蜂群运行时生成物非源码（与计数器 SKIP_DIRS 同口径，2026-12-02）
            '--select', 'F821', '--output-format', 'concise']

    def once():
        r = run(args, capture_output=True, text=True, encoding='utf-8', errors='replace')
        # 精确计数：只数含 F821 的发现行（20261123 教训：ruff 干净时输出
        # "All checks passed!" 非空行，朴素行数把它数成 1 造成幻影上涨）
        return len([ln for ln in (r.stdout or '').splitlines()
                    if 'F821' in ln and not ln.strip().startswith('warning:')])

    # 蜂群持续并发写文件，扫描读到中间态的瞬态虚高会持续数秒——
    # 3 次扫描（间隔 3s）取最小值：瞬态被吸收，持续真上涨保留拦截
    # （20261123 三次竞态误报的最终根治；当前活体仓库的固有约束）
    n = once()
    if n:
        for _ in range(2):
            time.sleep(3)
            n = min(n, once())
    return n


def step_ruff_ratchet():
    """M2.2 ruff F 规则棘轮（tools/quality/ruff_baseline.json 基线，只降不升）。"""
    r = run([PY, 'tools/quality/ruff_ratchet.py'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_coverage_gate():
    """M2.3 核心模块覆盖率门槛（tools/quality/coverage_baseline.json，只升不降）。"""
    r = run([PY, 'tools/quality/coverage_gate.py'],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=1800)
    relay(r)
    return r.returncode


def step_type_baseline():
    """M2.1 类型基线（mypy：基线外新增文件零错误；基线内单文件只降不升）。"""
    r = run([PY, 'tools/quality/type_baseline.py'],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=1800)
    relay(r)
    return r.returncode


def step_annotation_gate():
    """P2 增量注解门禁（2026-12-05 接线，charlie）：新增文件必须 100% 带返回值注解，
    存量文件注解数只许涨不许跌。纯 AST 毫秒级，放基础序列。
    当前已知存量红（豁免期，路线图 v1.1 模块A 增量清偿）：util_egress_broker.py
    （bravo 在写）与 tools/_legacy_tmp_20261205/*（历史临时脚本待 --baseline 锁定）。"""
    r = run([PY, 'tools/quality/annotation_gate.py'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_behavior_snapshot():
    """P0-3 行为面防线（2026-12-05 接线，charlie，bravo 建议）：只读快照与基线比对，
    防路由/装配面静默丢失——mixin/路由表迁移每批必跑。基线刷新须显式 --baseline
    （bravo 定的防隐式漂移哲学），日常 check 不许改基线。"""
    r = run([PY, 'tools/quality/behavior_snapshot.py', '--check'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_garbage_gate():
    """垃圾面闸门（2026-12-05 alpha 接线，垃圾清理工程化一等公民）：高危违规阈值 0。
    R1 server/logs 混入非日志 / R2 git 追踪内垃圾 / R3 蜂群回收被追踪 / R4 根目录散件。
    只读检测（--check 模式），不动物理文件；清扫另跑 garbage_truck.py --apply 归档。"""
    r = run([PY, 'tools/quality/garbage_truck.py', '--check'],
            capture_output=True, text=True, encoding='utf-8', errors='replace')
    relay(r)
    return r.returncode


def step_dep_audit():
    """依赖漏洞审计（tools/quality/dep_audit.py，对象是两份带哈希的锁定文件）。只出报告不拦截：
    结果取决于漏洞库与网络，不能让离线机器的门禁因此变红。发布前以
    `py tools/quality/dep_audit.py`（不带 --report）为准，要求已知漏洞为 0。"""
    r = run([PY, 'tools/quality/dep_audit.py', '--report'],
            capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=900)
    relay(r)
    return 0


def _parse_tier(argv):
    """--tier N（0/1/2，支持 --tier=1 形式）；--quick → 1（兼容旧语义）；缺省 → 2 全量；非法值回落 2。"""
    for i, a in enumerate(argv):
        if a == '--tier' and i + 1 < len(argv):
            try:
                return max(0, min(2, int(argv[i + 1])))
            except ValueError:
                pass
        if a.startswith('--tier='):
            try:
                return max(0, min(2, int(a.split('=', 1)[1])))
            except ValueError:
                pass
    if '--quick' in argv:
        return 1
    return 2


def main():
    with contextlib.suppress(Exception):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if '--f821-baseline' in sys.argv:
        import json
        n = f821_count()
        F821_BASELINE.write_text(json.dumps(
            {'count': n, 'locked': time.strftime('%Y-%m-%d'),
             'note': 'exec拼接撤销后首批暴露的潜伏NameError存量，Phase 2 分批归零'},
            ensure_ascii=False, indent=2), encoding='utf-8')
        print('f821 baseline 已锁定: %d 处' % n)
        return 0
    t0 = time.time()
    # ---- 分级执行目标（2026-12-06 bravo 车道B）：三元组第三位=最低所属 tier ----
    # tier0 秒级静态门禁（pre-commit，目标<30s）；tier1 +三测试步（PR 场景，旧 --quick）；
    # tier2 全量深度（nightly/发布前，旧「无参数」）。步骤顺序与原流水线完全一致。
    ALL_CHECKS = [
        ('反模式计数器', step_counter, 0),
        ('文件级 except 棘轮', step_except_file_ratchet, 0),
        ('ruff', step_ruff, 0),
        ('注解门禁', step_annotation_gate, 0),
        ('新JS行数门禁', step_newjs_line_limit, 0),
        ('前端安全门禁', step_origin_gate, 0),
        ('版本戳门禁', step_hash_assets, 0),
        ('script预算门禁', step_script_budget, 0),
        ('F821 基线', step_f821, 0),
        ('ruff F 棘轮', step_ruff_ratchet, 0),
        ('工具元数据棘轮', step_tool_meta_gate, 0),
        ('前端META镜像门', step_tools_meta_mirror, 0),
        ('脚本测试', step_script_tests, 1),
        ('JS 测试', step_js_tests, 1),
        ('pytest', step_pytest, 1),
        ('bandit', step_bandit, 2),
        ('行为面快照', step_behavior_snapshot, 2),
        ('垃圾面闸门', step_garbage_gate, 2),
        ('类型基线', step_type_baseline, 2),
        ('覆盖率门槛', step_coverage_gate, 2),
        ('依赖漏洞审计', step_dep_audit, 2),
    ]
    if '--list-tiers' in sys.argv:
        for t, label in ((0, 'tier0 秒级静态'), (1, 'tier1 含测试'), (2, 'tier2 全量深度')):
            steps = [n for n, _, tt in ALL_CHECKS if tt == t]
            print('%s（%d 步）: %s' % (label, len(steps), ', '.join(steps)))
        return 0
    tier = _parse_tier(sys.argv)
    checks = [(n, fn) for n, fn, t in ALL_CHECKS if t <= tier]
    print('[tier %d] 共 %d 步（0=秒级静态 1=含测试 2=全量深度）' % (tier, len(checks)))
    bad = []
    for name, fn in checks:
        print('== %s ==' % name)
        if fn():
            bad.append(name)
    print('\n总耗时 %.1fs' % (time.time() - t0))
    if bad:
        print('[FAIL] 门禁拦截: ' + ', '.join(bad))
        return 1
    print('[OK] tier%d 全绿（%d 步）' % (tier, len(checks)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
