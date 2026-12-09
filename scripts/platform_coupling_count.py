#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
platform_coupling_count.py - 平台耦合棘轮计数器（bravo 席·跨平台攻坚三期 2026-12-06）

定位（对齐 docs/DEPLOYMENT.md §5 治理原则）：
  server/ 全树的 Windows 专属 API 耦合按「出现次数」计数，与棘轮基线
  （.github/coupling_ratchet.json）比对——存量只许降不许升（增量零容忍）。
  新代码一律走 server/platform_compat/ L0 兼容层；本门禁保证兼容层收编进度不被回吐。

  与 §5 摸底表（468/324/245 处，2026-12-05 旧扫描器口径）的关系：
  §5 是叙事快照；本脚本是活口径（CI 与本地同一实现），基线以本脚本首测校准为准。

计数类别（gate 三类=硬门禁；report 两类=只报不卡）：
  CREATE_NO_WINDOW   Windows 专属 subprocess 旗标
  windll             ctypes.windll.*（含 from ctypes import windll 形态，\\bwindll\\b）
  taskkill_netstat   Windows 命令行依赖（taskkill / netstat）
  winreg             （report-only）裸 winreg 引用
  msvcrt             （report-only）裸 msvcrt 引用

排除目录：data / matrix / logs / archive / __pycache__（与 §5「排除 data 归档区」同思路）。

用法：
  python scripts/platform_coupling_count.py                       # 只打印计数
  python scripts/platform_coupling_count.py --baseline PATH       # 与基线比对（超线 exit 2）
  python scripts/platform_coupling_count.py --baseline PATH --update-baseline
                                                                   # 用当前计数重写基线（收敛时收紧用）
  python scripts/platform_coupling_count.py --baseline PATH --suggest-lower
                                                                   # 实际低于基线时打印收紧建议（exit 恒 0）
退出码：0=通过；2=超基线（棘轮拒绝）；3=参数/IO 错误
"""

import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN_DIR = os.path.join(ROOT, "server")
EXCLUDE_SEGMENTS = {"data", "matrix", "logs", "archive", "__pycache__"}

# gate 类别（棘轮硬门禁）
GATE_PATTERNS = {
    "CREATE_NO_WINDOW": re.compile(r"CREATE_NO_WINDOW"),
    "windll": re.compile(r"\bwindll\b"),
    "taskkill_netstat": re.compile(r"\b(?:taskkill|netstat)\b"),
}
# report-only 类别（盘点不拦）
REPORT_PATTERNS = {
    "winreg": re.compile(r"\bwinreg\b"),
    "msvcrt": re.compile(r"\bmsvcrt\b"),
}


def iter_target_files():
    """server/ 下排除目录后的全部 .py 文件（确定性排序）。"""
    out = []
    for dirpath, dirnames, filenames in os.walk(SCAN_DIR):
        rel = os.path.relpath(dirpath, SCAN_DIR)
        segs = set(rel.replace("/", os.sep).split(os.sep))
        if segs & EXCLUDE_SEGMENTS:
            dirnames[:] = []  # 整枝剪掉，不下钻
            continue
        for fn in sorted(filenames):
            if fn.endswith(".py"):
                out.append(os.path.join(dirpath, fn))
    return sorted(out)


def count_all():
    files = iter_target_files()
    counts = {k: 0 for k in list(GATE_PATTERNS) + list(REPORT_PATTERNS)}
    for path in files:
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
        except OSError:
            continue
        for name, pat in list(GATE_PATTERNS.items()) + list(REPORT_PATTERNS.items()):
            counts[name] += len(pat.findall(text))
    counts["files_scanned"] = len(files)
    return counts


def load_baseline(path):
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data.get("max"), dict):
        raise ValueError("基线文件缺少 max 字段: " + path)
    return data


def write_baseline(path, counts):
    payload = {
        "_comment": (
            "平台耦合棘轮基线（bravo 2026-12-06 scripts/platform_coupling_count.py 首测校准）。"
            "规则：server/ 平台耦合存量只许降不许升；新代码一律走 server/platform_compat L0 兼容层"
            "（治理原则见 docs/DEPLOYMENT.md §5）。收紧方式：计数下降后跑 "
            "python scripts/platform_coupling_count.py --baseline 本文件 --update-baseline。"
        ),
        "generated_by": "scripts/platform_coupling_count.py --update-baseline",
        "max": {k: counts[k] for k in GATE_PATTERNS},
        "report_only": {k: counts[k] for k in REPORT_PATTERNS},
    }
    d = os.path.dirname(path)
    if d and not os.path.isdir(d):
        os.makedirs(d)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.write("\n")


def main():
    ap = argparse.ArgumentParser(description="平台耦合棘轮计数器")
    ap.add_argument("--baseline", help="棘轮基线 JSON 路径")
    ap.add_argument("--update-baseline", action="store_true", help="用当前计数重写基线")
    ap.add_argument("--suggest-lower", action="store_true", help="实际低于基线时打印收紧建议（恒 exit 0）")
    args = ap.parse_args()

    if not os.path.isdir(SCAN_DIR):
        print("RATCHET_ERROR: 扫描目录不存在: " + SCAN_DIR)
        return 3

    counts = count_all()
    print(json.dumps(counts, ensure_ascii=False, sort_keys=True))

    if args.update_baseline:
        if not args.baseline:
            print("RATCHET_ERROR: --update-baseline 需要 --baseline")
            return 3
        write_baseline(args.baseline, counts)
        print("RATCHET_BASELINE_UPDATED: " + args.baseline)
        return 0

    if args.baseline:
        try:
            base = load_baseline(args.baseline)
        except (OSError, ValueError) as e:
            print("RATCHET_ERROR: 基线不可读: %s" % e)
            return 3
        exceeded = []
        lowered = []
        for name, cap in base["max"].items():
            cur = counts.get(name, 0)
            if cur > cap:
                exceeded.append("%s: %d > %d" % (name, cur, cap))
            elif cur < cap:
                lowered.append("%s: %d < %d（可收紧基线）" % (name, cur, cap))
        if exceeded:
            print("RATCHET_REJECTED: 平台耦合增量超基线（新代码必须走 server/platform_compat L0 兼容层）")
            for line in exceeded:
                print("  - " + line)
            return 2
        print("RATCHET_OK: 平台耦合未超基线（存量只许降不许升）")
        if lowered:
            print("RATCHET_SUGGEST: 检测到存量下降，建议收紧基线：")
            for line in lowered:
                print("  - " + line)
        elif args.suggest_lower:
            print("RATCHET_SUGGEST: 无可收紧项")
        return 0

    return 0


if __name__ == "__main__":
    sys.exit(main())
