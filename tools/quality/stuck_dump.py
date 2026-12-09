# -*- coding: utf-8 -*-
"""
进化建议#2 卡死抓栈助手：py-spy 一键抓栈落盘（排查铁律#1 的机守化）
用法:
  python tools/quality/stuck_dump.py              # 列出全部 python 进程候选
  python tools/quality/stuck_dump.py --pid 1234   # 抓指定进程栈 → server/logs/stuck_dump_*.txt
  python tools/quality/stuck_dump.py --all        # 抓全部 python 进程
铁律: 「转圈无响应/不报错也不完成/卡死」类问题，拿栈帧之前禁止改代码、禁止凭日志猜测。
"""
import argparse
import datetime
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYSPY = ROOT / "python" / "Scripts" / "py-spy.exe"
LOG_DIR = ROOT / "server" / "logs"


def list_python_processes() -> list:
    """tasklist 列出 python 进程 (pid, 内存)。"""
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq python.exe", "/FO", "CSV", "/NH"],
                       capture_output=True, text=True)
    out = []
    for line in r.stdout.splitlines():
        parts = [x.strip('"') for x in line.split('","')]
        if len(parts) >= 5 and parts[0].lower().startswith("python"):
            out.append((int(parts[1]), parts[4]))
    return out


def dump_pid(pid: int) -> bool:
    if not PYSPY.exists():
        print(f"[FAIL] py-spy 不存在: {PYSPY}")
        return False
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_file = LOG_DIR / f"stuck_dump_{ts}_pid{pid}.txt"
    r = subprocess.run([str(PYSPY), "dump", "--pid", str(pid)],
                       capture_output=True, text=True, timeout=60)
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    out_file.write_text(
        f"# py-spy dump pid={pid} ts={ts}\n# rc={r.returncode}\n\n{r.stdout}\n{r.stderr}",
        encoding="utf-8")
    body = (r.stdout or r.stderr).strip()
    print(f"[pid {pid}] rc={r.returncode} → {out_file.name}")
    print(body[:1500])
    return r.returncode == 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pid", type=int, help="要抓栈的进程号")
    ap.add_argument("--all", action="store_true", help="抓全部 python 进程")
    args = ap.parse_args()

    if args.pid:
        ok = dump_pid(args.pid)
        return 0 if ok else 1

    procs = list_python_processes()
    if not procs:
        print("[OK] 当前无 python.exe 进程。")
        return 0
    print("python 进程候选（--pid 抓栈 / --all 全抓）:")
    for pid, mem in procs:
        print(f"  pid={pid}  mem={mem}")

    if args.all:
        rc = 0
        for pid, _ in procs:
            if not dump_pid(pid):
                rc = 1
        return rc
    print("\n[TIP] 看到目标 pid 后: python\\python.exe tools\\quality\\stuck_dump.py --pid <pid>")
    return 0


if __name__ == "__main__":
    sys.exit(main())
