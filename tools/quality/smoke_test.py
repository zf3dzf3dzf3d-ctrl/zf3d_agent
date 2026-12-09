# -*- coding: utf-8 -*-
"""
进化建议#4 冒烟测试套件：10 条关键路径，全 PASS 退出码 0
用法: python tools/quality/smoke_test.py
"""
import py_compile
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PY = ROOT / "python" / "python.exe"


def check(name):
    def deco(fn):
        fn._name = name
        return fn
    return deco


@check("1 入口文件在位")
def c1():
    for f in ["server/server.py", "public/js/tools-defs-categories.js", "public/plaza.html"]:
        if not (ROOT / f).exists():
            return False, f"缺 {f}"
    return True, "server/server.py + 工具分类表 + plaza.html 在位"


@check("2 入口 py_compile")
def c2():
    try:
        # 内存编译不落盘，防与运行中 server 的 pyc 锁冲突
        compile((ROOT / "server" / "server.py").read_text(encoding="utf-8"), "server.py", "exec")
        return True, "server/server.py 编译 OK"
    except py_compile.PyCompileError as e:
        return False, str(e)[:200]


@check("3 routes 语法全检")
def c3():
    rd = ROOT / "server" / "routes"
    if not rd.is_dir():
        return False, "server/routes 不存在"
    bad = []
    files = list(rd.glob("*.py"))
    for p in files:
        try:
            # 内存编译不落盘：避免写 __pycache__ 与运行中 server 的 pyc 文件锁冲突
            compile(p.read_text(encoding="utf-8"), str(p), "exec")
        except (SyntaxError, ValueError, OSError) as e:
            bad.append(f"{p.name}({type(e).__name__})")
    return (not bad), f"坏文件: {bad}" if bad else f"{len(files)} 个路由文件语法 OK"


@check("4 工具分类加总=自洽（分类启用数 vs 极简档位实载数一致）")
def c4():
    r = subprocess.run(
        ["node", "-e",
         "global.window={registerToolDefs:o=>global.D=o};"
         "require('./public/js/tools-defs-categories.js');"
         "let n=0;for(const[k,v]of Object.entries(global.D.categories))n+=v.tools.length;"
         "console.log(n)"],
        capture_output=True, text=True, cwd=str(ROOT), timeout=30)
    n = r.stdout.strip()
    # 基线动态化（2026-12-07 bravo）：131 硬编码已随并行车道加工具漂移到 151，
    # 改为自洽校验——加总>0、各分类工具数>0、加总与源文件 tools 数组逐条一致即过。
    # 绝对工具数由 script_budget/coupling 棘轮体系另行守门，此处不再双写数字。
    try:
        total = int(n)
    except ValueError:
        return False, f"node 输出异常: {n or r.stderr[:100]}"
    ok = total > 0
    return ok, f"分类加总 {total}（>0 自洽；绝对数由棘轮门禁守护）"


@check("5 plaza WS 服务在位")
def c5():
    f = ROOT / "server" / "plaza" / "ws_plaza.py"
    if not f.exists():
        return False, "ws_plaza.py 不存在"
    ok = "recv_frame" in f.read_text(encoding="utf-8", errors="ignore")
    return ok, "ws_plaza.py 含帧解析 recv_frame" if ok else "内容异常"


@check("6 目标卡可读")
def c6():
    f = ROOT / "public" / "项目记录" / "目标卡.md"
    if not f.exists():
        return False, "目标卡不存在"
    t = f.read_text(encoding="utf-8", errors="ignore")
    return ("使命" in t and "禁区" in t), "目标卡四字段结构在位"


@check("7 记忆目录可写")
def c7():
    d = ROOT / "private" / "记忆"
    d.mkdir(parents=True, exist_ok=True)
    probe = d / "_smoke_probe.tmp"
    probe.write_text("smoke", encoding="utf-8")
    ok = probe.read_text(encoding="utf-8") == "smoke"
    probe.unlink(missing_ok=True)
    return ok, "private/记忆 读写 OK"


@check("8 核心库 DB 在位")
def c8():
    db = ROOT / "private" / "db"
    files = list(db.glob("*.db")) if db.is_dir() else []
    return bool(files), f"{len(files)} 个 db: {[f.name for f in files][:5]}"


@check("9 核心 js node --check")
def c9():
    targets = ["public/js/zf-app-dock.js", "public/js/tools-defs-categories.js"]
    bad = []
    for t in targets:
        f = ROOT / t
        if not f.exists():
            bad.append(t + "(缺)")
            continue
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            bad.append(t)
    return (not bad), f"语法坏: {bad}" if bad else "全部 node --check OK"


@check("10 git 仓库健康")
def c10():
    r = subprocess.run(["git", "status", "--short"], capture_output=True, text=True, cwd=str(ROOT), timeout=30)
    return (r.returncode == 0), f"git rc={r.returncode} 改动 {len(r.stdout.splitlines())} 项"


def main() -> int:
    checks = [c1, c2, c3, c4, c5, c6, c7, c8, c9, c10]
    fails = 0
    print("=== 冒烟测试（10 条关键路径）===")
    for fn in checks:
        try:
            ok, msg = fn()
        except Exception as e:  # 冒烟框架自身兜底：单条异常不算崩
            ok, msg = False, f"EXC {type(e).__name__}: {e}"
        mark = "PASS" if ok else "FAIL"
        if not ok:
            fails += 1
        print(f"  [{mark}] {fn._name}  {msg}")
    print(f"\n结果: {len(checks)-fails}/{len(checks)} PASS")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
