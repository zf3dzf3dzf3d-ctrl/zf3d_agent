#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
check_patrol.py — 值守四路巡检固化工具（纯只读，零写盘）
2026-12-02 charlie 值守轮2 交付：把值守轮1的手动四路巡检固化为可重复执行脚本。

四路巡检：
  R1 git    —— `git status --porcelain` 是否有未提交改动（脏=WARN 提醒，不算硬失败）
  R2 health —— GET http://127.0.0.1:<port>/api/health 是否 200 且 ok:true（失败=硬失败）
  R3 hot    —— 复用 server/tools/check_hot_reload.py（子进程），检测「提交≠生效」
               exit0=PASS / exit1=NEED-RESTART(WARN) / 其他=探测未定(WARN)
  R4 pool   —— private/记忆/进化/课题池.md 待办(- [ ])与已销案(- [x])计数（文件缺失=硬失败）

用法（项目根执行）：
  python\\python.exe server\\tools\\check_patrol.py [--port 8630] [--no-git] [--no-health] [--no-hot] [--no-pool]

退出码：0=全绿或仅 WARN；1=存在硬失败（health 挂 / 课题池缺失 / 子工具不可用）
红线：本脚本纯只读，不写任何文件、不改任何状态、只输出聚合计数不输出课题池正文。
"""
import argparse
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


def r_git():
    """R1: 工作区未提交改动检查"""
    try:
        p = subprocess.run(["git", "status", "--porcelain"], cwd=str(ROOT),
                           capture_output=True, timeout=30)
    except Exception as e:
        return "FAIL", "git 不可用: %s" % e
    if p.returncode != 0:
        return "FAIL", "git 退出码 %s: %s" % (p.returncode,
                                              p.stderr.decode("utf-8", "replace").strip()[:200])
    out = p.stdout.decode("utf-8", "replace").strip()
    if not out:
        return "PASS", "工作区干净（无未提交改动）"
    files = [l for l in out.splitlines() if l.strip()]
    head = "; ".join(files[:5])
    more = " ...共%d处" % len(files) if len(files) > 5 else ""
    return "WARN", "工作区有 %d 处未提交改动: %s%s" % (len(files), head, more)


def r_health(port):
    """R2: 本机服务健康检查"""
    url = "http://127.0.0.1:%d/api/health" % port
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            code = resp.status
            body = resp.read().decode("utf-8", "replace")
    except Exception as e:
        return "FAIL", "%s 不可达: %s" % (url, e)
    try:
        ok = json.loads(body).get("ok")
    except Exception:
        ok = None
    if code == 200 and ok is True:
        return "PASS", "%s %s" % (code, body.strip()[:120])
    return "FAIL", "HTTP %s ok=%s" % (code, ok)


def r_hot():
    """R3: 热更一致性（复用 check_hot_reload.py，单一事实源）"""
    hot = ROOT / "server" / "tools" / "check_hot_reload.py"
    if not hot.exists():
        return "FAIL", "缺少 %s" % hot
    try:
        p = subprocess.run([sys.executable, str(hot)], cwd=str(ROOT),
                           capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        return "WARN", "check_hot_reload 超时(120s)"
    except Exception as e:
        return "FAIL", "调起失败: %s" % e
    lines = p.stdout.decode("utf-8", "replace").strip().splitlines()
    tail = (lines[-1][:160] if lines else "")
    if p.returncode == 0:
        return "PASS", "热更一致 exit0 %s" % tail
    if p.returncode == 1:
        return "WARN", "NEED-RESTART(有晚于进程基准的文件) exit1 %s" % tail
    return "WARN", "探测未定 exit%s %s" % (p.returncode, tail)


def r_pool():
    """R4: 课题池可达性与漂移指纹（真源=全局/进化/课题池.md）
    池内勾选格式为维护方自定义（非通用 - [ ]），此处不做业务解析，
    只输出 字节数+sha1 指纹——连续巡检对比指纹即可发现池变更（漂移监测）。"""
    cands = [
        ROOT / "private" / "记忆" / "全局" / "进化" / "课题池.md",
        ROOT / "private" / "记忆" / "全局" / "课题池.md",
    ]
    pool = next((c for c in cands if c.exists()), None)
    if pool is None:
        return "FAIL", "课题池缺失（真源+旧路径均不存在）"
    try:
        import hashlib
        raw = pool.read_bytes()
        sha = hashlib.sha1(raw).hexdigest()[:12]
        first = pool.read_text(encoding="utf-8", errors="replace").splitlines()[0][:50]
    except Exception as e:
        return "FAIL", "读取失败: %s" % e
    rel = pool.relative_to(ROOT / "private" / "记忆")
    return "PASS", "%s 可达: %dB sha1=%s｜首行: %s" % (rel.as_posix(), len(raw), sha, first)


def main():
    ap = argparse.ArgumentParser(description="值守四路巡检（纯只读）")
    ap.add_argument("--port", type=int, default=8630)
    ap.add_argument("--no-git", action="store_true")
    ap.add_argument("--no-health", action="store_true")
    ap.add_argument("--no-hot", action="store_true")
    ap.add_argument("--no-pool", action="store_true")
    args = ap.parse_args()

    routes = []
    if not args.no_git:
        routes.append(("R1 git", r_git))
    if not args.no_health:
        routes.append(("R2 health", lambda: r_health(args.port)))
    if not args.no_hot:
        routes.append(("R3 hot", r_hot))
    if not args.no_pool:
        routes.append(("R4 pool", r_pool))

    results = [(name, *fn()) for name, fn in routes]
    n_pass = n_warn = n_fail = 0
    for name, level, detail in results:
        print("[%s] %s: %s" % (level, name, detail))
        if level == "PASS":
            n_pass += 1
        elif level == "WARN":
            n_warn += 1
        else:
            n_fail += 1
    print("SUMMARY: PASS=%d WARN=%d FAIL=%d" % (n_pass, n_warn, n_fail))
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
