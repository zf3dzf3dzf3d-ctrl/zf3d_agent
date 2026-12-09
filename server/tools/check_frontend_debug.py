# -*- coding: utf-8 -*-
"""
check_frontend_debug.py — 前端调试残留护栏（console.log/debug + 裸 debugger）

锐评A3（2026-11-29，alpha席）：前端调试残留 86 处 console.log + 1 处 debugger
（app-monitor 7 处最密）。console.log 属生产画布上的无痕调试噪音，与既有
console.info/warn/error 有痕分级通道混淆；裸 debugger 语句遗留会直接卡死用户浏览器。
本护栏拦**新增**，存量收编基线渐进清（只减不增）。2026-12-02 值守轮2 alpha 实装。

判定口径（违规）：
  1. console.log( / console.debug( / console?.log( —— 调试噪音输出
  2. 裸 debugger 语句（非 obj.debugger 属性访问）
豁免（不违规）：
  console.info/warn/error —— 有痕分级输出，保留（排障靠它们，不拦）
  整行注释（// /* * 开头）不扫；行尾 // 注释内命中剔除
  基线内存量（frontend_debug_whitelist.json，只减不增）

用法（server/tools 下）：
  python tools/check_frontend_debug.py                # 新增违规退出码 1
  python tools/check_frontend_debug.py --update       # 当前命中写入基线
      # 仅首次建档 / 确认属存量误报时用（同 check_bare_except 教训：勿把真新增混收）
  python tools/check_frontend_debug.py --update --defend
      # 防呆：仅收编「HEAD 与工作区都命中」的行；工作区新出现的命中视为疑似
      # 真新增，警告并跳过不写基线
  python tools/check_frontend_debug.py --root <dir> --baseline <file>
      # 夹具模式（自检用）：扫描根与基线文件都可指到临时目录

基线键（同 check_bare_except v2 指纹式，防行号漂移）：
  "相对路径::sha1(命中行去首尾空白)前10位#同文件同内容序号"
  文件别处增删行不影响键；改动命中行本身 → 键变 → 按新违规拦（符合「拦新增」本意）。

扫描范围：PROJECT_ROOT/public/**/*.js + PROJECT_ROOT/plugins/**/*.js
（排除 node_modules/.git/__pycache__/.quarantine，最小化 bundle 类 *.min.js 单行巨行照扫，
 vendored 静态库由基线豁免。）
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from contextlib import suppress

# 同 check_bare_except / check_no_exec：tools/ 直跑时 server 根不可见，补 path 防 util_log 导入失败静默瘫痪
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from util_log import get_logger

log = get_logger('check_frontend_debug')
SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(SERVER_DIR)
BASELINE_PATH = os.path.join(SERVER_DIR, "tools", "frontend_debug_whitelist.json")
EXCLUDE_DIRS = {"node_modules", ".git", "__pycache__", ".quarantine", "data", "logs"}

# console.log / console.debug / console?.log（含可选链与多空格），console 后必须紧跟成员访问
RE_CONSOLE = re.compile(r"\bconsole\s*\??\.\s*(log|debug)\s*\(")
# 裸 debugger 语句：前面不能是标识符字符/点（排除 obj.debugger 属性访问）
RE_DEBUGGER = re.compile(r"(?<![\w.$])debugger\b")
# 行尾 // 注释起始位置（粗粒度：引号内 // 会被误判剔除命中，属保守方向，宁可少报不误报）
RE_LINE_COMMENT = re.compile(r"(?<![:])//")


def iter_js_files(roots):
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in EXCLUDE_DIRS]
            for f in filenames:
                if f.endswith(".js"):
                    yield os.path.join(dirpath, f)


def _clean_line(line):
    """剔除行尾 // 注释后去首尾空白；返回 (cleaned, skipped_by_comment)"""
    st = line.strip()
    if st.startswith("//") or st.startswith("/*") or st.startswith("*"):
        return "", True
    m = RE_LINE_COMMENT.search(line)
    if m:
        # 排除字符串协议 "://"(如 https://)；RE_LINE_COMMENT 已用 (?<![:]) 排除紧邻冒号的 //
        return line[:m.start()].strip(), False
    return st, False


def scan_file(path):
    """返回违规行列表 [(lineno, stripped_line)]"""
    hits = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for i, raw in enumerate(fh, 1):
                cleaned, skipped = _clean_line(raw)
                if skipped or not cleaned:
                    continue
                if RE_CONSOLE.search(cleaned) or RE_DEBUGGER.search(cleaned):
                    hits.append((i, cleaned))
    except OSError as e:
        log.warning(f"[check_frontend_debug] 读文件失败跳过 {path}: {e}")
    return hits


def keys_for_file(rel, lines):
    """指纹键：rel::sha1(行内容)前10#序号（同文件同内容按出现顺序编 n）"""
    counter = {}
    keys = []
    for _ln, line in lines:
        h = hashlib.sha1(line.encode("utf-8", "replace")).hexdigest()[:10]
        n = counter.get(h, 0)
        counter[h] = n + 1
        keys.append(f"{rel}::{h}#{n}")
    return keys


def head_keys(rel, base_dir):
    """HEAD 版本的命中键集（--defend 用）；文件不在 HEAD 返回空集"""
    try:
        p = subprocess.run(
            ["git", "show", f"HEAD:{rel}"],
            cwd=base_dir, capture_output=True, timeout=20,
        )
        if p.returncode != 0:
            return set()
        text = p.stdout.decode("utf-8", "replace")
    except Exception:
        return set()
    import tempfile
    fd, tmp = tempfile.mkstemp(suffix=".js")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tf:
            tf.write(text)
        return set(keys_for_file(rel, scan_file(tmp)))
    finally:
        # 临时文件 best-effort 清理：contextlib.suppress 是官方认可写法，非 except:pass 静默吞
        with suppress(OSError):
            os.remove(tmp)


def main():
    ap = argparse.ArgumentParser(description="前端调试残留护栏 console.log/debug+debugger")
    ap.add_argument("--update", action="store_true", help="当前命中写入基线")
    ap.add_argument("--defend", action="store_true", help="防呆：仅收编 HEAD 与工作区都命中的行")
    ap.add_argument("--root", default=None, help="夹具模式：扫描根（默认 PROJECT/public + PROJECT/plugins）")
    ap.add_argument("--baseline", default=None, help="夹具模式：基线文件路径")
    args = ap.parse_args()

    baseline_path = args.baseline or BASELINE_PATH
    if args.root:
        roots = [args.root]
        base_dir = args.root
    else:
        roots = [os.path.join(PROJECT_ROOT, "public"), os.path.join(PROJECT_ROOT, "plugins")]
        base_dir = PROJECT_ROOT
    roots = [r for r in roots if os.path.isdir(r)]
    if not roots:
        log.warning(f"[check_frontend_debug] 扫描根不存在: {roots}")
        return 2

    whitelist = set()
    if os.path.isfile(baseline_path):
        try:
            with open(baseline_path, encoding="utf-8") as fh:
                whitelist = set(json.load(fh))
        except (OSError, ValueError) as e:
            log.warning(f"[check_frontend_debug] 基线读取失败（按空基线处理）: {e}")

    total, exempted, new_hits = 0, 0, []
    for path in iter_js_files(roots):
        rel = os.path.relpath(path, base_dir).replace("\\", "/")
        lines = scan_file(path)
        if not lines:
            continue
        total += len(lines)
        for key in keys_for_file(rel, lines):
            if key in whitelist:
                exempted += 1
            else:
                new_hits.append((rel, key, lines))

    log.info(f"[check_frontend_debug] 扫描 .js 命中 {total} 处｜基线豁免 {exempted}｜新增 {len(new_hits)}")

    if args.update:
        to_write = new_hits
        if args.defend:
            skip = []
            kept = []
            for rel, key, lines in new_hits:
                if key in head_keys(rel, base_dir):
                    kept.append((rel, key, lines))
                else:
                    skip.append((rel, key))
            if skip:
                log.warning(f"[check_frontend_debug] --defend 拦下疑似真新增 {len(skip)} 条，未写入基线：")
                for rel, key in skip[:20]:
                    log.warning(f"  跳过: {rel} :: {key}")
            to_write = kept
        merged = sorted(whitelist | {k for _r, k, _l in to_write})
        with open(baseline_path, "w", encoding="utf-8") as fh:
            json.dump(merged, fh, ensure_ascii=False, indent=1)
        log.info(f"[check_frontend_debug] 基线已写入 {baseline_path}（共 {len(merged)} 条）")
        return 0

    for rel, key, lines in new_hits[:40]:
        ln = next((n for n, l in lines if keys_for_file(rel, [(n, l)]) == [key]), lines[0][0])
        log.info(f"  违规: {rel}:{ln} console.log/debug 或裸 debugger（调试残留）")
    if new_hits:
        log.info("如确属存量误报，运行: python tools/check_frontend_debug.py --update --defend")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
