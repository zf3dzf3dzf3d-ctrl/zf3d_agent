# -*- coding: utf-8 -*-
"""垃圾清扫引擎 garbage_truck.py（垃圾清理工程化·一等公民闸门）

设计三原则（红线）：
  1. 只归档不删除：一切清理都是移动到 zf-trash/garbage-truck-<日期>/，零物理删除
  2. 活数据绝不碰：private/ python/ .git/ 蜂群回收/(物理面) .quarantine/ server/data/ plugins/*/data/
  3. dry-run 默认：不加 --apply 不动任何文件

用法：
  python tools/quality/garbage_truck.py             # dry-run：列出可清扫项
  python tools/quality/garbage_truck.py --apply     # 实际归档
  python tools/quality/garbage_truck.py --check     # 门禁模式：高危违规>0 报红 exit 1
  python tools/quality/garbage_truck.py --days 60   # 自归档阈值

温床注册表（v1，依据 bravo 温床甄别报告 2026-12-05）：
  tmp/             递归 30 天过期归档（fix 前人 cleanup_tmp.py 只清单层的缺陷）
  temp/ temp_research/  30 天过期归档（研究残留）
  zf-trash/        逾期条目（>30天）集中滚入 zf-trash/expired-quarantine/（仍不删除）
  server/logs/     纯净律：非日志后缀(*.py/*.pyc/*.json/*.txt等)一律归档出库
  全仓 *.tmp *.temp      归档（排除库目录）
  全仓 __pycache__ .pytest_cache .ruff_cache .mypy_cache  归档（排除库目录）
  注：源码区 *.bak 是系统自动备份回滚点，不动物理文件，仅在 --check 报告 git 追踪内的
  --check 高危违规口径（阈值 0）：
  R1 server/logs 内非日志文件        R2 git 追踪内的 *.bak/*.tmp/*.temp/*.log/*.pyc
  R3 蜂群回收/ 被 git 追踪的文件      R4 根目录白名单外的散文件
"""
import io, pathlib, shutil, subprocess, sys, time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
ROOT = pathlib.Path(__file__).resolve().parents[2]
TRASH = ROOT / "zf-trash"

# 绝不进入的目录（活数据/机制/库）
EXCL = {"python", "node_modules", ".git", "private", "蜂群回收", ".quarantine",
        "server", "plugins", "integrations", "i-kernel-poc", "system", ".cursor",
        ".windsurf", ".githooks", ".github", "matrix", "modes", "svg_icons",
        "extensions", "docs", "tests", "scripts", "tools", "public", "data",
        ".pytest_cache", ".ruff_cache", ".mypy_cache", ".cache", "temp", "temp_research"}
# 注：server/plugins/tests/tools 等受控目录的 .bak 不归档（回滚点），只做 R2 追踪内报告

ROOT_WHITELIST = {
    "AGENTS.md", "CLAUDE.md", "README.md", "LICENSE.md", "SECURITY.md",
    "requirements.txt", "ai_proxy.py", "rsi_checkup.py", "bandit-minimal.yaml",
    ".gitignore", ".start_web_agent.bat", ".启动朱峰智能体.bat",
    "启动朱峰智能体_无窗口.vbs", "放行并重启服务.bat", ".zf-origin-marker",
    "ai_proxy_run.log",  # 唯一根目录活日志
}
ROOT_ALLOWED_DIRS = {".git", "python", "private", "public", "server", "plugins", "tools",
                     "scripts", "tests", "docs", "data", "system", "integrations",
                     "extensions", "matrix", "modes", "svg_icons", "i-kernel-poc",
                     "tmp", "temp", "temp_research", "zf-trash", "蜂群回收", ".quarantine",
                     ".cursor", ".windsurf", ".githooks", ".github", "__pycache__",
                     ".pytest_cache", ".ruff_cache", ".mypy_cache", ".cache"}

LOG_SUFFIXES = {".log", ".gz", ".rotate", ".csv", ".day"}
# .csv/.day：server/logs 性能监控活数据流（perf_log.csv 与滚动 .day），性质同 jsonl 台账，豁免不归档
# 注：pathlib 的 .suffix 只取最后一个点后缀，perf_log.csv.day 的 suffix 是 .day
CACHE_DIR_NAMES = {"__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".cache"}


def git(*args) -> str:
    r = subprocess.run(["git"] + list(args), cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.stdout


def collect(days: int) -> tuple[list, list]:
    """返回 (plans, violations) plans=[(src,dst,reason)], violations=[(rule,path)]"""
    now = time.time()
    cutoff = now - days * 86400
    plans = []
    violations = []

    def add_plan(src: pathlib.Path, reason: str) -> None:
        rel = src.relative_to(ROOT)
        # 归档目标保持相对路径结构
        dst = TRASH / ("garbage-truck-" + time.strftime("%Y%m%d")) / rel
        plans.append((src, dst, reason))

    # B1 tmp/ 递归过期
    tmp = ROOT / "tmp"
    if tmp.exists():
        for f in tmp.rglob("*"):
            if f.is_file() and f.stat().st_mtime < cutoff:
                add_plan(f, "tmp过期")
    # B2 temp temp_research 过期
    for name in ("temp", "temp_research"):
        d = ROOT / name
        if d.exists():
            for f in d.rglob("*"):
                if f.is_file() and f.stat().st_mtime < cutoff:
                    add_plan(f, f"{name}过期")
    # B3 zf-trash 逾期滚动（集中隔离，不删除）
    exp_q = TRASH / "expired-quarantine"
    if TRASH.exists():
        for f in TRASH.rglob("*"):
            if not f.is_file():
                continue
            if exp_q in f.parents:      # 隔离区本身不再滚
                continue
            if f.stat().st_mtime < cutoff:
                rel = f.relative_to(TRASH)
                plans.append((f, exp_q / ("garbage-truck-" + time.strftime("%Y%m%d")) / rel, "zf-trash逾期隔离"))
    # B4 server/logs 纯净律
    logs = ROOT / "server" / "logs"
    if logs.exists():
        for f in logs.rglob("*"):
            if f.is_file() and f.suffix.lower() not in LOG_SUFFIXES and f.suffix.lower() != ".jsonl":
                # *.jsonl 运行时台账豁免（活进程可能正在写，物理迁移防破坏；规范要求台账落 server/data/ 不落 logs/）
                add_plan(f, "logs非日志")
                violations.append(("R1", str(f.relative_to(ROOT))))
    # B5 全仓 *.tmp *.temp（排除受控目录）
    for pat in ("*.tmp", "*.temp"):
        for f in ROOT.rglob(pat):
            if not f.is_file():
                continue
            rel = f.relative_to(ROOT)
            if set(rel.parts) & EXCL:
                continue
            add_plan(f, "临时文件")
    # B6 缓存目录（排除受控目录；tmp/temp 下的已含于 B1/B2 就不重复）
    seen_cache = set()
    for name in CACHE_DIR_NAMES:
        for d in ROOT.rglob(name):
            if not d.is_dir():
                continue
            rel = d.relative_to(ROOT)
            if set(rel.parts) & EXCL or str(rel) in seen_cache:
                continue
            if rel.parts[0] in ("tmp", "temp", "temp_research"):
                continue
            seen_cache.add(str(rel))
            for f in d.rglob("*"):
                if f.is_file():
                    add_plan(f, "缓存目录")
    # R2 git 追踪内的垃圾模式（不动物理，只报）
    tracked = git("ls-files", "--", "*.bak", "*.tmp", "*.temp", "*.pyc")
    for line in tracked.splitlines():
        if line.strip():
            violations.append(("R2", line.strip()))
    tracked_logs = git("ls-files", "--", "*.log")
    for line in tracked_logs.splitlines():
        if line.strip():
            violations.append(("R2", line.strip()))
    # R3 蜂群回收 git 追踪
    swarm = git("ls-files", "--", "蜂群回收")
    for line in swarm.splitlines():
        if line.strip():
            violations.append(("R3", line.strip()))
    # R4 根目录白名单外散文件
    for f in ROOT.iterdir():
        if f.is_file() and f.name not in ROOT_WHITELIST and not f.name.startswith(".git"):
            violations.append(("R4", f.name))
    for d in ROOT.iterdir():
        if d.is_dir() and d.name not in ROOT_ALLOWED_DIRS and not d.name.startswith(".git"):
            violations.append(("R4", d.name + "/"))
    return plans, violations


def do_apply(plans) -> int:
    stamp_dir = TRASH / ("garbage-truck-" + time.strftime("%Y%m%d"))
    moved = 0
    for src, dst, _ in plans:
        if not src.exists():
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            i = 1
            while dst.with_name(f"{dst.stem}_{i}{dst.suffix}").exists():
                i += 1
            dst = dst.with_name(f"{dst.stem}_{i}{dst.suffix}")
        try:
            shutil.move(str(src), str(dst))
            moved += 1
        except OSError as e:
            print(f"  [跳过] {src.relative_to(ROOT)} : {e}")
    # 空缓存目录壳顺手移除（目录本身非文件，删除空壳不改数据）
    return moved


def main() -> int:
    days, apply, check = 30, False, False
    argv = sys.argv[1:]
    if "--days" in argv:
        days = int(argv[argv.index("--days") + 1])
    if "--apply" in argv:
        apply = True
    if "--check" in argv:
        check = True

    plans, violations = collect(days)
    mode = "CHECK 门禁" if check else ("APPLY 实际归档" if apply else "DRY-RUN 预览")
    print(f"=== garbage_truck {mode} 阈值={days}天 ===")
    size = sum(p[0].stat().st_size for p in plans if p[0].exists())
    print(f"可归档: {len(plans)} 项 / {size/1048576:.1f} MB")

    if check:
        # 门禁：高危违规阈值 0
        r1 = [v for v in violations if v[0] == "R1"]
        r2 = [v for v in violations if v[0] == "R2"]
        r3 = [v for v in violations if v[0] == "R3"]
        r4 = [v for v in violations if v[0] == "R4"]
        for tag, lst, msg in (("R1", r1, "server/logs 混入非日志文件"),
                              ("R2", r2, "git 追踪内垃圾文件"),
                              ("R3", r3, "蜂群回收被 git 追踪"),
                              ("R4", r4, "根目录白名单外散件")):
            mark = "红" if lst else "绿"
            print(f"[{mark}] {tag} {msg}: {len(lst)}")
            for p in lst[:10]:
                print(f"      - {p[1]}")
            if len(lst) > 10:
                print(f"      ...等 {len(lst)} 项")
        bad = sum(1 for _, lst in ((("R1", r1)), (("R2", r2)), (("R3", r3)), (("R4", r4))) if lst)
        if bad:
            print(f"=== 红灯 {bad} 类违规；清扫指引: python tools/quality/garbage_truck.py（先 dry-run）===")
            return 1
        print("=== 绿灯：垃圾面高危违规 0 ===")
        return 0

    for src, dst, reason in plans[:40]:
        print(f"  [{reason}] {src.relative_to(ROOT)}")
    if len(plans) > 40:
        print(f"  ...等 {len(plans)} 项")
    if apply:
        moved = do_apply(plans)
        print(f"[done] 已归档 {moved} 项到 zf-trash/garbage-truck-{time.strftime('%Y%m%d')}（未删除任何文件）")
    else:
        print("[dry-run] 未做任何改动；加 --apply 执行归档")
    return 0


if __name__ == "__main__":
    sys.exit(main())
