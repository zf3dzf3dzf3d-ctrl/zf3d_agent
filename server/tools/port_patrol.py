# -*- coding: utf-8 -*-
"""全端口巡检：告警任何非回环绑定的 python 监听进程（防 8801 裸 http.server 类旁路复发）。
安全排查收口（2026-11）固化项，由 schedule 定期任务调用。只告警不杀进程。"""
import os
import subprocess
import sys

# 2026-12-01 bravo 修复（课题bravo#1 Python路径四真源）：原文件未铺 sys.path 且
# 告警落盘用相对路径（cwd 依赖，计划任务 cwd=System32 时 FileNotFoundError）。
# 统一 _BASE 锚定 + 调度 bat 相对化，目录迁移不再漂移。
_BASE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(_BASE, 'server', 'tools'))
sys.path.insert(0, os.path.join(_BASE, 'server'))

from util_log import get_logger

log = get_logger('port_patrol')
sys.stdout.reconfigure(encoding="utf-8")

def main():
    out = subprocess.run(
        ["netstat", "-ano", "-p", "tcp"],
        capture_output=True, timeout=30
    ).stdout.decode("gbk", errors="replace")
    suspicious = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3].upper() == "LISTENING":
            addr = parts[1]
            ip = addr.rsplit(":", 1)[0]
            if ip in ("127.0.0.1", "[::1]"):
                continue
            suspicious.append((addr, parts[4]))
    alerts = []
    for addr, pid in suspicious:
        try:
            p = subprocess.run(
                ["wmic", "process", "where", f"ProcessId={pid}", "get", "Name,CommandLine", "/format:list"],
                capture_output=True, timeout=15
            ).stdout.decode("gbk", errors="replace")
        except Exception:
            p = ""
        low = p.lower()
        if "python" in low:
            alerts.append(f"[告警] python 进程对外监听 {addr} pid={pid}")

    if alerts:
        msg = "\n".join(alerts)
        log.info(msg)
        with open(os.path.join(_BASE, 'server', 'logs', 'port_patrol_alert.log'), 'a', encoding='utf-8') as f:
            f.write(msg + "\n")
    else:
        log.info("巡检通过：无 python 类进程对外(非回环)监听。")

if __name__ == "__main__":
    main()
