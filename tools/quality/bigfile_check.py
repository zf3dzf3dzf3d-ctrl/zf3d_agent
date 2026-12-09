# -*- coding: utf-8 -*-
"""
进化建议#5 大文件红线检测：py>800 行 / js>2000 行红线 + 超长函数榜
用法: python tools/quality/bigfile_check.py
"""
import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY_LIMIT = 800
JS_LIMIT = 2000
FUNC_LIMIT = 100

SKIP_DIR_NAMES = {"node_modules", ".git", "__pycache__", "python", "backup", "bak", "回收站", "certs"}


def py_funcs_over(fn_root: Path):
    """ast 解析 py 文件，返回 (函数名, 行数, 起始行) 列表。"""
    out = []
    try:
        tree = ast.parse(fn_root.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        return out
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(node, "end_lineno", node.lineno) or node.lineno
            lines = end - node.lineno + 1
            if lines > FUNC_LIMIT:
                out.append((node.name, lines, node.lineno))
    return out


def main() -> int:
    py_big, js_big, big_funcs = [], [], []
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        parts = set(p.relative_to(ROOT).parts)
        if parts & SKIP_DIR_NAMES:
            continue
        rel = p.relative_to(ROOT)
        try:
            if p.suffix == ".py":
                n = sum(1 for _ in open(p, "rb"))
                if n > PY_LIMIT:
                    py_big.append((rel, n))
                for name, lines, start in py_funcs_over(p):
                    big_funcs.append((rel, name, lines, start))
            elif p.suffix == ".js" and not p.name.endswith(".min.js"):
                n = sum(1 for _ in open(p, "rb"))
                if n > JS_LIMIT:
                    js_big.append((rel, n))
        except OSError:
            continue

    print(f"=== 大文件红线（py>{PY_LIMIT} 行 / js>{JS_LIMIT} 行 / 函数>{FUNC_LIMIT} 行）===")
    py_big.sort(key=lambda x: -x[1])
    js_big.sort(key=lambda x: -x[1])
    print(f"\n-- 超 LINE py ({len(py_big)}) --")
    for rel, n in py_big[:20]:
        print(f"  {n:>6} 行  {rel}")
    print(f"-- 超线 js ({len(js_big)}) --")
    for rel, n in js_big[:20]:
        print(f"  {n:>6} 行  {rel}")
    big_funcs.sort(key=lambda x: -x[2])
    print(f"-- 超长函数 ({len(big_funcs)}, Top20) --")
    for rel, name, lines, start in big_funcs[:20]:
        print(f"  {lines:>5} 行  {rel}:{start}  {name}()")

    total = len(py_big) + len(js_big)
    print(f"\n[{'红灯' if total else '绿灯'}] 超线文件 {total} 个（py {len(py_big)} + js {len(js_big)}），超长函数 {len(big_funcs)} 个")
    print("[TIP] 这些是历史存量：新代码不得新增超线文件；存量按 Top 榜逐步拆分。")
    return 0  # 存量盘点不挡门禁，只报告


if __name__ == "__main__":
    sys.exit(main())
