# -*- coding: utf-8 -*-
"""工程质量标准化探针 debt_probe.py（P0-2 质量基线工具）

四项结构债数值化：类型注解覆盖 / mixin 数量 / 超长文件与分支密度 / 脚本堆积。
用法：
  python tools/quality/debt_probe.py                 # 打印到 stdout
  python tools/quality/debt_probe.py --json <path>   # 同时写 JSON 基线档
只读探测，不改任何项目文件。数值逐次对比即质量趋势。
"""
import ast, io, json, pathlib, re, sys, time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = pathlib.Path(__file__).resolve().parents[2]
SKIP_DIRS = {"python", "node_modules", ".git", "skills", "zf-trash", "__pycache__"}


def walk(base, ext):
    out = []
    if not base.exists():
        return out
    for f in base.rglob(ext):
        parts = {p.lower() for p in f.parts}
        if parts & SKIP_DIRS:
            continue
        out.append(f)
    return out


def probe_types():
    """函数级/参数级类型注解覆盖（server 口径，ast 精确解析）"""
    total_fn = typed_fn = total_args = typed_args = 0
    zero_files = 0
    files = walk(ROOT / "server", "*.py")
    for f in files:
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="ignore"))
        except SyntaxError:
            continue
        fns = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
        if not fns:
            continue
        n_t = 0
        for fn in fns:
            args = [a for a in fn.args.args if a.arg not in ("self", "cls")]
            total_args += len(args)
            typed_args += sum(1 for a in args if a.annotation is not None)
            ok = fn.returns is not None or any(a.annotation is not None for a in args)
            n_t += ok
        total_fn += len(fns)
        typed_fn += n_t
        if n_t == 0:
            zero_files += 1
    return {
        "server_py_files": len(files),
        "functions": total_fn,
        "typed_functions": typed_fn,
        "fn_coverage_pct": round(typed_fn / max(total_fn, 1) * 100, 1),
        "args_coverage_pct": round(typed_args / max(total_args, 1) * 100, 1),
        "zero_annotation_files": zero_files,
    }


def probe_mixin():
    mixins = sorted((ROOT / "server").rglob("mixin_*.py"))
    return {"server_mixins": len(mixins)}


def probe_monsters():
    """超长文件 TOP5 + api_dispatch 分发分支密度"""
    ranked = []
    for f in walk(ROOT / "server", "*.py"):
        try:
            lines = f.read_text(encoding="utf-8", errors="ignore").splitlines()
        except OSError:
            continue
        ranked.append((len(lines), str(f.relative_to(ROOT))))
    ranked.sort(reverse=True)
    dispatch = {}
    for name in ("api_dispatch_get", "api_dispatch_post", "api_dispatch_post_extra", "api_dispatch_delete"):
        p = ROOT / "server" / "routes" / f"{name}.py"
        if p.exists():
            s = p.read_text(encoding="utf-8", errors="ignore")
            dispatch[name] = {
                "lines": len(s.splitlines()),
                "if_count": len(re.findall(r"^\s*if\b", s, re.M)),
                "elif_count": len(re.findall(r"^\s*elif\b", s, re.M)),
            }
    return {"top5_files": [{"file": f, "lines": n} for n, f in ranked[:5]], "dispatch": dispatch}


def probe_scripts():
    tmp = list((ROOT / "tmp").rglob("*.py")) if (ROOT / "tmp").exists() else []
    now = time.time()
    return {
        "tmp_py": len(tmp),
        "tmp_py_over_30d": sum(1 for f in tmp if now - f.stat().st_mtime > 30 * 86400),
        "tools_py": len(walk(ROOT / "tools", "*.py")),
        "scripts_py": len(walk(ROOT / "scripts", "*.py")),
    }


def main():
    report = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "types": probe_types(),
        "mixin": probe_mixin(),
        "monsters": probe_monsters(),
        "scripts": probe_scripts(),
    }
    out = json.dumps(report, ensure_ascii=False, indent=2)
    print(out)
    if "--json" in sys.argv:
        path = pathlib.Path(sys.argv[sys.argv.index("--json") + 1])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(out, encoding="utf-8")
        print(f"[saved] {path}", file=sys.stderr)


if __name__ == "__main__":
    main()
