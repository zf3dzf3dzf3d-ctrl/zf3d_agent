# -*- coding: utf-8 -*-
# ZF RSI daily checkup runner (called by schtasks; ASCII-safe path via python.exe only)
# 2026-12-01 bravo: repo-relative root, migrated from 6.0.0 (old root hardcoded)
import subprocess, sys, os
# 【D8 盘符债】根目录由脚本自身位置推导（tools/ 的父目录），跨盘符/跨版本目录迁移不再断链
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
r = subprocess.run([os.path.join(root, "python", "python.exe"),
                    os.path.join(root, "rsi_checkup.py")],
                   capture_output=True, cwd=root, timeout=600)
log = os.path.join(root, "private", "rsi_checkup_schtasks.log")
with open(log, "wb") as f:
    f.write(b"rc=%d\r\n" % r.returncode + r.stdout[-2000:] + r.stderr[-2000:])
sys.exit(r.returncode)
