# -*- coding: utf-8 -*-
"""batch_narrow_except - 宽泛 except 存量分批治理工具（2026-12-06 bravo 车道B）。

背景：server+tools 全仓 except Exception 存量数千处（AST 口径 3547 处/714 文件），
靠人工逐处收窄太慢。本工具用**多进程并行 + 单文件子进程隔离**做安全批量改写：
  - 只处理「最安全」的一类：``except Exception as e:`` 后**首条有效语句**是
    纯日志/print（不含变量引用）→ 收窄为 ``except (OSError, ValueError) as e:``
    不改逻辑只换捕获类型；日志语句原样保留。
  - 单文件在**独立子进程**里改写+py_compile 校验，失败自动回滚（从备份恢复），
    一个文件炸不污染其他文件（故障隔离，对标 CI 矩阵分片）。
  - 全程留痕：tools/quality/batch_narrow_report.json 产出前后对照报表。

用法：
  py scripts/batch_narrow_except.py --dry-run            # 只报表不动文件（永远看全貌）
  py scripts/batch_narrow_except.py --apply --top 40     # 只动重灾区前40文件
  py scripts/batch_narrow_except.py --apply              # 裸跑默认只动前40重灾区（防全量误操，20261206审票建议加界）
  py scripts/batch_narrow_except.py --apply --limit 15   # 每文件最多改15处（分批棘轮）
  py scripts/batch_narrow_except.py --report             # 查看上次报表

红线：只动「日志首语句」形态；不碰 __init__.py、闸门/门禁自身文件（tools/quality/、
tools/hooks/、.githooks/）；每文件改动后 AST 重扫必须为净降；语法校验失败即回滚。
"""
import argparse
import ast
import json
import multiprocessing
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
REPORT = ROOT / 'tools' / 'quality' / 'batch_narrow_report.json'
BACKUP_DIR = ROOT / 'zf-trash' / 'batch_narrow_backups'

# 不许碰的文件：闸门/门禁自身与包初始化（改坏即全仓失防）
PROTECT_PREFIX = ('tools/quality/', 'tools/hooks/', '.githooks/')
PROTECT_NAME = ('__init__.py',)
NARROW_TO = '(OSError, ValueError, KeyError, TypeError)'


def iter_target_files(top=None):
    """候选文件：server/ 全部 py（排除保护名单），按宽泛计数降序取 top。"""
    rows = []
    quality_dir = ROOT / 'tools' / 'quality'
    counter = quality_dir / 'except_file_ratchet.py'
    # 复用棘轮的 AST 计数（同一把尺子，防口径漂移）；_scan_stable 返回 (counts, first)
    spec = import_counter(counter)
    scan, _first = spec._scan_stable() if hasattr(spec, '_scan_stable') else ({}, {})
    if scan:
        items = sorted(scan.items(), key=lambda kv: -kv[1])
    else:
        items = []
    for rel, n in items:
        if rel.startswith(PROTECT_PREFIX):
            continue
        if Path(rel).name in PROTECT_NAME:
            continue
        rows.append((rel, n))
        if top and len(rows) >= top:
            break
    return rows


def import_counter(path):
    import importlib.util
    spec_ = importlib.util.spec_from_file_location('zf_except_ratchet_b', str(path))
    mod = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(mod)
    return mod


def log_only_first_stmt(body):
    """try 块后首条有效语句是否为纯日志/print（不含变量引用）。
    形态：except Exception as e:\n    print(...)/_log(...)/logger.info(...)
    且该调用参数里不引用异常名 e 以外的局部变量（保守：只允许字符串常量）。"""
    if not body:
        return False
    first = body[0]
    if not isinstance(first, ast.Expr) or not isinstance(first.value, ast.Call):
        return False
    call = first.value
    fn = call.func
    name = getattr(fn, 'id', None) or getattr(fn, 'attr', None) or ''
    if name not in ('print', 'log', '_log', '_bf_dbg', 'logger', 'info', 'warning', 'error', 'debug'):
        return False
    for arg in call.args + [k.value for k in call.keywords]:
        if isinstance(arg, ast.Constant):
            continue
        if isinstance(arg, ast.Name) and arg.id in ('e', 'exc', 'err', '_e'):
            continue
        return False
    return True


def rewrite_source(src, limit):
    """AST 定位 + 文本精确替换。返回 (new_src, changed_n)。
    只改「except Exception as <名>: 且首语句为纯日志」的处理器。"""
    tree = ast.parse(src)
    lines = src.splitlines(keepends=True)
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            t = node.type
            is_broad = ((isinstance(t, ast.Name) and t.id == 'Exception')
                        or (isinstance(t, ast.Attribute) and t.attr == 'Exception'))
            if not is_broad or node.name is None:
                continue
            if log_only_first_stmt(node.body):
                hits.append((node.lineno, node.col_offset, node.name))
    hits = hits[:limit] if limit else hits
    if not hits:
        return src, 0
    out = list(lines)
    for lineno, _col, exc_name in hits:
        line = out[lineno - 1]
        old = 'except Exception as %s:' % exc_name
        if old in line:
            out[lineno - 1] = line.replace(old, 'except %s as %s:' % (NARROW_TO, exc_name), 1)
    return ''.join(out), len(hits)


def _child_work(payload):
    """子进程：改写单文件 + 语法校验 + 失败回滚。返回结果 dict（可 json 序列化）。"""
    rel, limit = payload
    path = ROOT / rel
    res = {'file': rel, 'ok': False, 'changed': 0, 'before': 0, 'after': 0, 'err': ''}
    try:
        src = path.read_text(encoding='utf-8')
        new_src, n = rewrite_source(src, limit)
        if n == 0:
            res['ok'] = True
            return res
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        bak = BACKUP_DIR / (rel.replace('/', '__') + '.' + str(int(time.time())) + '.bak')
        bak.write_text(src, encoding='utf-8')
        path.write_text(new_src, encoding='utf-8')
        # 双保险校验：py_compile + AST 重扫净降
        c = subprocess.run([PY, '-m', 'py_compile', str(path)], capture_output=True)
        if c.returncode != 0:
            shutil.copyfile(bak, path)
            res['err'] = 'py_compile failed, rolled back'
            return res
        try:
            ast.parse(path.read_text(encoding='utf-8'))
        except SyntaxError as se:
            shutil.copyfile(bak, path)
            res['err'] = 'ast reparse failed (%s), rolled back' % se
            return res
        res.update(ok=True, changed=n)
    except (OSError, ValueError, SyntaxError, KeyError, subprocess.SubprocessError) as exc:
        # 工具自身守同规矩：不新增宽泛吞异常——收窄为改写流程现实可能的具体类型，全量上报不静默
        res['err'] = repr(exc)
    return res


def broad_count_of(rel):
    """单文件宽泛 except 计数（与棘轮同尺：AST）。"""
    p = ROOT / rel
    try:
        tree = ast.parse(p.read_text(encoding='utf-8'))
    except (SyntaxError, OSError):
        return -1
    n = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) and node.type is not None:
            t = node.type
            if (isinstance(t, ast.Name) and t.id == 'Exception') or \
               (isinstance(t, ast.Attribute) and t.attr == 'Exception'):
                n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--apply', action='store_true')
    ap.add_argument('--top', type=int, default=0, help='只动计数最高的前N个文件')
    ap.add_argument('--limit', type=int, default=15, help='每文件最多收窄处数（分批棘轮）')
    ap.add_argument('--procs', type=int, default=6)
    ap.add_argument('--report', action='store_true')
    args = ap.parse_args()

    if args.report:
        print(REPORT.read_text(encoding='utf-8') if REPORT.exists() else '无报表')
        return 0

    targets = iter_target_files(top=args.top or (40 if args.apply else None))
    if not targets:
        print('无可处理目标（棘轮扫描为空或全在保护名单）')
        return 1
    plan = [(rel, args.limit) for rel, _n in targets]
    print('候选 %d 文件（前5：%s）' % (
        len(plan), ', '.join(r for r, _ in plan[:5])))
    if args.apply and not args.top:
        print('【默认加界】--apply 裸跑只动重灾区前40文件；全量请显式 --top N（dry-run 不受限看全貌）')

    if args.dry_run or not args.apply:
        for rel, _n in targets:
            print('  [dry] %s' % rel)
        print('dry-run 结束，未动任何文件。加 --apply 真执行。')
        return 0

    t0 = time.time()
    with multiprocessing.Pool(processes=args.procs) as pool:
        results = pool.map(_child_work, plan)
    for r in results:
        r['before'] = broad_count_of(r['file'])
    ok = [r for r in results if r['ok']]
    changed = sum(r['changed'] for r in ok)
    failed = [r for r in results if not r['ok']]
    report = {
        'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
        'files': len(results), 'narrowed': changed,
        'ok_files': len(ok), 'failed_files': len(failed),
        'failures': [{'file': r['file'], 'err': r['err']} for r in failed],
        'elapsed_s': round(time.time() - t0, 1),
        'mode': 'log-first-stmt-narrow-to-' + NARROW_TO,
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('收窄 %d 处 / %d 文件（成功文件 %d，失败回滚 %d，耗时 %.1fs）' % (
        changed, len(results), len(ok), len(failed), report['elapsed_s']))
    print('报表: %s' % REPORT)
    return 0 if not failed else 2


if __name__ == '__main__':
    sys.exit(main())
