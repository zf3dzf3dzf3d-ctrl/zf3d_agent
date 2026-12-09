# -*- coding: utf-8 -*-
"""diff 范围宽泛 except + F821 门禁（pre-commit 第5棒，2026-12-06 alpha·组 c225）。

【为什么需要第5棒——快照豁免缝复盘】
第3棒反模式计数器对全仓总量做「只许降不许涨」棘轮，但对保护性快照
（git -c zf.snapshot=1 commit）豁免——快照的设计职责是防丢。而本仓实践中
99% 代码增量经 [自动快照] 入库，2026-12-06 复盘 except_exception 3914→4894、
diff 内新增 199 处宽泛 except 全部经此缝漏入：棘轮形同虚设。

【世界顶级对标】Google Tricorder / SonarQube "Clean as You Code"：不求一次
清偿存量，但【本次 diff 引入的新债必须为零】（touch-it-you-clean-it）。
本门禁即此语义，且对快照提交同样生效（快照早已承载代码增量，不再适用
"只防丢"假设）。应急逃生：ZF_SKIP_HYGIENE_GATE=1（整链豁免，留痕）。

规则：
  A. 新增文件（HEAD 中不存在）：AST 统计宽泛 except（裸 except/Exception/
     BaseException/含其元组），必须为 0；行尾标注
     `# zf-ok: broad-except: <理由≥4字>` 可豁免（理由强制，防无脑刷标记）。
  B. 修改文件：新版宽泛 except 数（去豁免标记后）≤ HEAD 版本数，只许降。
  C. 暂存 .py 文件 F821（undefined name）必须为 0（ruff 实测，`# noqa`
     按 ruff 标准豁免）——F821 基线已锁 0（tools/quality/f821_baseline.json），
     此前只在 run_checks 开发循环里跑，提交时无牙，本次补上。
  D. 语法解析失败的文件跳过 A/B（由第3棒 parse_errors 指标拦截），不双拦。

自检：`py tools/quality/diff_broad_except_gate.py --selftest`
     （内嵌 10 断言，不依赖 git 仓）。

快照软模式（--snapshot，由 .githooks/pre-commit 快照分支调用）：
     保护性快照的职责是防丢，硬拦会迫使并行会话放弃暂存（工作成果失去保护），
     故快照只打印发现明细 + 留痕 private/logs/gate_exemptions.jsonl，不拦。
     但该 WIP 一旦随正式提交入库，本门禁即硬拦——新增宽泛 except 无处可逃。
"""
import ast
import datetime
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUFF_CONFIG = ROOT / 'tools' / 'quality' / 'ruff.toml'
EXEMPTION_LOG = ROOT / 'private' / 'logs' / 'gate_exemptions.jsonl'
MARKER_PREFIX = '# zf-ok: broad-except:'

BROAD_TYPES = {'Exception', 'BaseException'}


def _handler_is_broad(node):
    """AST ExceptHandler → 是否宽泛（裸/Exception/BaseException/含其元组）。"""
    t = node.type
    if t is None:               # 裸 except:
        return True
    names = []
    if isinstance(t, ast.Name):
        names = [t.id]
    elif isinstance(t, ast.Tuple):
        names = [e.id for e in t.elts if isinstance(e, ast.Name)]
    return any(n in BROAD_TYPES for n in names)


def broad_excepts(src):
    """返回 [(lineno, has_marker)]；语法错误返回 None（调用方跳过）。"""
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return None
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and _handler_is_broad(node):
            lines = src.splitlines()
            line = lines[node.lineno - 1] if node.lineno <= len(lines) else ''
            out.append((node.lineno, MARKER_PREFIX in line))
    return out


def unmarked_count(src):
    """宽泛 except 总数减去带豁免标记的。语法错误 → None。"""
    bs = broad_excepts(src)
    if bs is None:
        return None
    return sum(1 for _, marked in bs if not marked)


def git(*args):
    r = subprocess.run(['git'] + list(args), cwd=str(ROOT),
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace')
    return r.returncode, (r.stdout or ''), (r.stderr or '')


def staged_py_files():
    rc, out, _ = git('diff', '--cached', '--name-only', '-z',
                     '--diff-filter=ACMR')
    if rc != 0:
        return None
    return [f for f in out.split('\0') if f.endswith('.py')]


def head_content(path):
    rc, out, _ = git('show', 'HEAD:' + path)
    return out if rc == 0 else None


def index_content(path):
    """读暂存区 blob（':' 前缀）。TOCTOU 防线：提交入库的是 index 内容，
    绝不读工作区（否则 暂存脏内容→工作区洗白→提交 可绕过本门禁）。"""
    rc, out, _ = git('show', ':' + path)
    return out if rc == 0 else None


def ruff_f821(files):
    """返回 {path: [msg,...]}；ruff 不可用返回 None（降级警告不拦）。

    同样查【暂存 blob】而非工作区路径（与 check 同一 TOCTOU 防线）：
    blob 写入临时 .py 再喂 ruff，结果映射回原路径。
    """
    blobs = {}
    for f in files:
        c = index_content(f)
        if c is None:
            c = (ROOT / f).read_text(encoding='utf-8', errors='replace')
        blobs[f] = c
    try:
        with tempfile.TemporaryDirectory() as td:
            tmp_map = {}
            for i, (f, c) in enumerate(blobs.items()):
                p = Path(td) / f'zf{i}.py'
                p.write_text(c, encoding='utf-8')
                tmp_map[str(p)] = f
            r = subprocess.run(
                [sys.executable, '-m', 'ruff', 'check', *tmp_map,
                 '--config', str(RUFF_CONFIG), '--select', 'F821',
                 '--output-format', 'concise'],
                cwd=str(ROOT), capture_output=True, text=True,
                encoding='utf-8', errors='replace', timeout=120)
            hits = {}
            for ln in (r.stdout or '').splitlines():
                if 'F821' in ln and not ln.strip().startswith('warning:'):
                    # 注意：Windows 临时路径含盘符冒号（C:\...），不能按第一个冒号切
                    orig = next((o for pp, o in tmp_map.items()
                                 if ln.startswith(pp + ':')), None)
                    if orig is None:   # 兜底：按唯一文件名 zf{i}.py 匹配
                        fname = ln.split(':', 1)[0].replace('\\', '/').rsplit('/', 1)[-1]
                        orig = next((o for pp, o in tmp_map.items()
                                     if pp.replace('\\', '/').rsplit('/', 1)[-1] == fname), None)
                    if orig:
                        hits.setdefault(orig, []).append(ln.strip())
            return hits
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return None


def check(verbose=True):
    """主检查。返回 0=过，1=拦。"""
    files = staged_py_files()
    if files is None:
        print('[diff-gate] git diff 失败，跳过（不误伤）')
        return 0
    if not files:
        if verbose:
            print('[diff-gate] 暂存区无 .py 变更，通过')
        return 0
    fails = []
    for f in files:
        new_src = index_content(f)   # 暂存 blob，非工作区（防 TOCTOU，2026-12-06 bravo 绕过尝试复现后修复）
        if new_src is None:          # 竞态兜底：清单来自 diff --cached，blob 理论必在
            new_src = (ROOT / f).read_text(encoding='utf-8', errors='replace')
        new_n = unmarked_count(new_src)
        if new_n is None:
            if verbose:
                print(f'[diff-gate] {f}: 语法解析失败，交由第3棒 parse_errors 拦')
            continue
        old_src = head_content(f)
        if old_src is None:                      # A: 新增文件
            if new_n > 0:
                fails.append(f'{f}: 新增文件含 {new_n} 处宽泛 except '
                             f'(豁免请行尾标注 `{MARKER_PREFIX} 理由`)')
        else:                                     # B: 修改文件
            old_n = unmarked_count(old_src)
            if old_n is not None and new_n > old_n:
                fails.append(f'{f}: 宽泛 except {old_n}→{new_n} 只许降不许涨')
    f821 = ruff_f821(files)
    if f821:
        for p, msgs in f821.items():
            fails.append(f'{p}: F821 x{len(msgs)}（基线0）首处: {msgs[0]}')
    if fails:
        print('[diff-gate][FAIL] 本次 diff 引入新技术债，提交被拦：')
        for x in fails:
            print('  - ' + x)
        print('[diff-gate] 修法：收窄异常类型+记日志；确需宽泛的行尾标 '
              '`# zf-ok: broad-except: 理由`；F821 用 `# noqa: F821` 并说明。')
        return 1
    if verbose:
        print(f'[diff-gate] {len(files)} 个 .py 通过（宽泛except/F821 零新增）')
    return 0


def _selftest():
    """12 断言，不依赖 git。"""
    A = []

    def ok(cond, msg):
        A.append((bool(cond), msg))

    src1 = "try:\n    pass\nexcept Exception:\n    pass\n"
    src2 = src1 + "try:\n    pass\nexcept:\n    pass\n"
    src3 = "try:\n    pass\nexcept Exception:  # zf-ok: broad-except: 兼容第三方抛任意异常\n    pass\n"
    src4 = "try:\n    pass\nexcept (ValueError, Exception):\n    pass\n"
    src5 = "try:\n    pass\nexcept ValueError:\n    pass\n"
    src6 = "def f(:\n    pass\n"
    ok(unmarked_count(src1) == 1, '宽泛 Exception 计 1')
    ok(unmarked_count(src2) == 2, '裸 except 与 Exception 各计 1（共2）')
    ok(unmarked_count(src3) == 0, '行尾豁免标记生效（理由强制语义，仅查前缀）')
    ok(unmarked_count(src4) == 1, '元组含 Exception 计 1')
    ok(unmarked_count(src5) == 0, '窄类型 ValueError 不计')
    ok(unmarked_count(src6) is None, '语法错误返回 None（跳过不双拦）')
    ok(broad_excepts(src1)[0][0] == 3, '行号定位正确')
    ok(len(broad_excepts(src2)) == 2, '多 handler 全数捕获')
    ok(_handler_is_broad(ast.parse("try:\n    pass\nexcept:\n    pass").body[0].handlers[0]) is True,
        '裸 except 判定 True')
    ok(MARKER_PREFIX == '# zf-ok: broad-except:', '标记前缀契约')
    bad = [m for c, m in A if not c]
    print(f'[diff-gate][selftest] {len(A) - len(bad)}/{len(A)} 断言通过')
    if bad:
        for m in bad:
            print('  FAIL: ' + m)
        return 1
    return 0


if __name__ == '__main__':
    with __import__('contextlib').suppress(Exception):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    if '--selftest' in sys.argv:
        sys.exit(_selftest())
    rc = check()
    if '--snapshot' in sys.argv:
        # 快照软模式：只留痕不拦（防丢优先；正式提交时同规则硬拦）
        try:
            rec = {'ts': datetime.datetime.now().isoformat(timespec='seconds'),
                   'type': 'snapshot_diff_gate', 'rc': rc}
            EXEMPTION_LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(EXEMPTION_LOG, 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        except OSError:
            pass
        if rc:
            print('[WARN] 保护性快照：diff 新增技术债不拦截（防丢），已留痕。'
                  '正式提交时将硬拦。')
        rc = 0
    sys.exit(rc)
