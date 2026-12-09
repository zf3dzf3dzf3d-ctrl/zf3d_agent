# -*- coding: utf-8 -*-
"""
进化建议#3 密钥泄漏扫描：8 类模式，豁免测试假 key，命中即红灯
用法: python tools/quality/secret_scan.py    退出码 0=干净 1=有真命中
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SCAN_EXTS = {".py", ".js", ".ts", ".json", ".md", ".txt", ".bat", ".ps1", ".iss", ".yml", ".yaml", ".ini", ".cfg", ".html"}
SKIP_DIRS = {"node_modules", ".git", "__pycache__", "python", "server\\logs", "logs", ".bak"}
SKIP_DIR_NAMES = {"node_modules", ".git", "__pycache__", "python", "logs", "backup", "bak", "_gc_archive", "browser_profile"}
SKIP_SUFFIXES = (".bak", ".pyc", ".log", ".min.js")

# (名称, 正则, 假值豁免)
PATTERNS = [
    ("OpenAI-like key", re.compile(r"sk-[A-Za-z0-9_\-]{20,}"), re.compile(r"sk-(test|xxx|demo|fake|placeholder|sample)", re.I)),
    ("AWS AKIA", re.compile(r"\bAKIA[0-9A-Z]{16}\b"), None),
    ("Google API", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), None),
    ("Slack token", re.compile(r"\bxox[baprs]-[0-9A-Za-z\-]{10,}"), None),
    ("api_key literal", re.compile(r"""api[_-]?key\s*[:=]\s*['"][^'"]{8,}['"]""", re.I), re.compile(r"""['"](test|xxx|demo|fake|your[_-]?|<[^>]*>|\$\{)[^'"]*""", re.I)),
    ("secret literal", re.compile(r"""secret\s*[:=]\s*['"][^'"]{8,}['"]""", re.I), re.compile(r"""['"](test|xxx|demo|fake|your[_-]?|<[^>]*>|\$\{)[^'"]*""", re.I)),
    ("password literal", re.compile(r"""password\s*[:=]\s*['"][^'"]{6,}['"]""", re.I), re.compile(r"""['"](test|xxx|demo|fake|your[_-]?|<[^>]*>|\$\{|123456|\*{3,})[^'"]*""", re.I)),
    ("Bearer token", re.compile(r"""Bearer\s+[A-Za-z0-9_\-\.]{25,}"""), None),
]


def iter_files():
    for p in ROOT.rglob("*"):
        if not p.is_file():
            continue
        rel = p.relative_to(ROOT)
        parts = set(rel.parts)
        if parts & SKIP_DIR_NAMES:
            continue
        if p.suffix.lower() not in SCAN_EXTS or p.name.endswith(SKIP_SUFFIXES):
            continue
        if "node_modules" in str(rel) or ".git" in parts:
            continue
        yield p


def main() -> int:
    hits = []
    scanned = 0
    for p in iter_files():
        scanned += 1
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for name, pat, fake in PATTERNS:
                m = pat.search(line)
                if not m:
                    continue
                val = m.group(0)
                if fake and fake.search(val):
                    continue
                hits.append((p.relative_to(ROOT), lineno, name, val[:8] + "***"))
                break  # 每行只报一个命中，防刷屏

    print(f"=== 密钥扫描报告 ===")
    print(f"扫描文件: {scanned}  真命中: {len(hits)}")
    for rel, lineno, name, val in hits[:80]:
        print(f"  [{name}] {rel}:{lineno}  {val}")
    if len(hits) > 80:
        print(f"  ... 其余 {len(hits)-80} 条省略")
    if hits:
        print("\n[红灯] 存在疑似真密钥字面量，请收敛到密钥库/环境变量并从代码删除。")
        return 1
    print("\n[绿灯] 未检出真密钥字面量。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
