# -*- coding: utf-8 -*-
"""
check_bare_except.py — 裸 except:pass 黑洞护栏（AST 静态分析）

锐评C1（2026-11-29，charlie席）：AST 实测 3,773 个 except 中 966 处「静默吞」，
故障无痕、排障断链。本护栏拦**新增**裸吞，存量收编白名单渐进清（只减不增）。

判定口径（裸吞 = 故障静默无痕）：
  except 处理器 body 全部语句仅为 pass 或 Ellipsis(...) 即判裸吞；
  不区分捕获类型（`except:` 与 `except Exception: pass` 同罪）。
  body 含日志/raise/return/continue 等任何实质语句则不算（有痕迹）。

用法：
  python tools/check_bare_except.py            # 非白名单违规退出码 1
  python tools/check_bare_except.py --update   # 存量写入白名单
  python tools/check_bare_except.py --update --defend
      # 防呆模式：仅收编「HEAD 与工作区都在白名单目标行集合里」的行；
      # 工作区新出现的裸吞行（HEAD 没有）视为疑似真新增，警告并跳过不写白名单。
      # （2026-12-01 bravo 值守教训：--update 误跑会把真新增一把混收）

白名单（tools/bare_except_whitelist.json）键格式（2026-12-01 bravo 值守 v2）：
  新键（指纹式，防漂移）：  "文件::sha1(handler_ast_dump)前10位#同文件同内容序号"
  旧键（行号式，兼容读）：  "文件:行号"
  行号键的漂移问题：文件上部增删行 → 行号整体漂移 → 存量被误报成「新增」
  （2026-12-01 值守实录：5 文件改动即产生 37 条漂移误报）。AST dump 不含行号，
  指纹键对「别处增删行」免疫；同文件相同内容的裸吞（如连续两个 try/except:pass）
  以序号 n 区分，按 handler 出现顺序编号。校验时新旧两种键同时匹配（渐进淘汰旧键）。
"""
import ast
import hashlib
import json
import os
import subprocess
import sys

# 同 check_no_exec 的 P0 修复：tools/ 直跑时 server 根不可见，补 path 防 util_log 导入失败静默瘫痪
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from util_log import get_logger

log = get_logger('check_bare_except')
SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WHITELIST_PATH = os.path.join(SERVER_DIR, "tools", "bare_except_whitelist.json")


def iter_project_files():
    for root, dirs, files in os.walk(SERVER_DIR):
        dirs[:] = [d for d in dirs if d not in (
            "__pycache__", ".git", "node_modules", "data", "logs",
            "private", "static", "browser_plugin")]
        for f in files:
            if f.endswith(".py") and f != os.path.basename(__file__):
                yield os.path.join(root, f)


def _is_silencer(stmt):
    """pass 或 省略号表达式(...) 视为静默语句"""
    if isinstance(stmt, ast.Pass):
        return True
    if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant) \
            and stmt.value.value is ...:
        return True
    return False


def find_swallows(path: str):
    """返回该文件中裸吞 except 的 (行号, ast.dump) 列表（handler 所在行）"""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            tree = ast.parse(fh.read(), filename=path)
    except SyntaxError:
        return []
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) \
                and all(_is_silencer(s) for s in node.body):
            out.append((node.lineno, ast.dump(node)))
    return out


def _fp_key(rel: str, dumps: list) -> list:
    """指纹键列表：rel::sha1(dump)[:10]#n（同文件同内容按出现顺序编号）"""
    seq = {}
    keys = []
    for _, dump in dumps:
        h = hashlib.sha1(dump.encode("utf-8")).hexdigest()[:10]
        n = seq.get(h, 0)
        seq[h] = n + 1
        keys.append(f"{rel}::{h}#{n}")
    return keys


def _head_lines(rel: str):
    """HEAD 版本中该文件裸吞 except 的行号集合（供 --defend 区分存量/真新增）"""
    try:
        blob = subprocess.run(
            ["git", "show", f"HEAD:server/{rel}"], capture_output=True,
            timeout=10, cwd=os.path.dirname(SERVER_DIR))
        if blob.returncode != 0:
            return None  # 文件是 HEAD 中不存在的新文件
        tree = ast.parse(blob.stdout.decode("utf-8", errors="replace"),
                         filename=rel)
    except Exception:
        return None
    lines = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler) \
                and all(_is_silencer(s) for s in node.body):
            lines.add(node.lineno)
    return lines


def _git_ignored_files():
    """gitignore 命中的 server/ 文件集合（.gitignore 有意排除的一次性/归档脚本）。

    这些文件永不入库（如 server/archive/ 的 dump 脚本），不应纳入"防新增"护栏：
    扫描时直接跳过，否则 --defend 会把它们永久误判为真新增（HEAD 查无此文件）。
    """
    try:
        paths = [os.path.relpath(p, SERVER_DIR).replace(os.sep, "/")
                 for p in iter_project_files()]
        # -z：NUL 分隔且不做 quotepath 转义（中文/特殊字符文件名原样返回）
        payload = ("\0".join("server/" + p for p in paths) + "\0").encode("utf-8")
        r = subprocess.run(
            ["git", "check-ignore", "-z", "--stdin"],
            input=payload,
            capture_output=True, timeout=60,
            cwd=os.path.dirname(SERVER_DIR))
        ignored = set()
        for tok in r.stdout.decode("utf-8", errors="replace").split("\0"):
            tok = tok.strip().replace("\\", "/")
            if tok.startswith("server/"):
                ignored.add(tok[len("server/"):])
        return ignored
    except Exception:
        return set()


def main():
    whitelist = set()
    GITIGNORED = _git_ignored_files()  # 一次性补齐（工具单次运行即退出）
    if os.path.isfile(WHITELIST_PATH):
        with open(WHITELIST_PATH, "r", encoding="utf-8") as fh:
            whitelist = set(json.load(fh))

    violations = []   # (rel, ln, key)
    by_file = {}      # rel -> [(ln, dump), ...]
    for path in iter_project_files():
        rel = os.path.relpath(path, SERVER_DIR).replace(os.sep, "/")
        if rel in GITIGNORED:
            continue  # gitignore 命中：不入库的一次性/归档脚本，不纳入护栏
        found = find_swallows(path)
        by_file[rel] = found
        for (ln, _dump), key in zip(found, _fp_key(rel, found)):
            violations.append((rel, ln, key))

    if "--update" in sys.argv:
        defend = "--defend" in sys.argv
        skip_files, skip_lines = set(), set()
        if defend:
            # 整文件跳过（HEAD 无此文件/解析失败）与单行跳过分开记录，
            # 防止整文件跳过时单行键匹配不到字符串而漏防（2026-12-01 bravo 自查修正）
            for rel in {v[0] for v in violations}:
                head = _head_lines(rel)
                if head is None:
                    skip_files.add(rel)
                    continue
                for ln, _dump in by_file[rel]:
                    if ln not in head:
                        skip_lines.add((rel, ln))
        keys = sorted({k for rel, ln, k in violations
                       if not defend or (rel not in skip_files
                                         and (rel, ln) not in skip_lines)})
        with open(WHITELIST_PATH, "w", encoding="utf-8") as fh:
            json.dump(keys, fh, ensure_ascii=False, indent=1)
        log.info(f"[check_bare_except] 白名单已更新：{len(keys)} 条 -> {WHITELIST_PATH}")
        if defend and (skip_files or skip_lines):
            log.warning(f"[check_bare_except] --defend 拦下疑似真新增 "
                        f"{len(skip_lines)} 行 + {len(skip_files)} 个整文件，未写入白名单：")
            for rel in sorted(skip_files)[:10]:
                log.warning(f"  跳过整文件: {rel}")
            for rel, ln in sorted(skip_lines)[:20]:
                log.warning(f"  跳过: {rel}:{ln}")
        return 0

    new = [v for v in violations if v[2] not in whitelist
           and f"{v[0]}:{v[1]}" not in whitelist]
    log.info(f"[check_bare_except] 存量(白名单豁免)：{len(violations) - len(new)} 条；新增裸吞：{len(new)} 条")
    for rel, ln, _key in new[:40]:
        log.info(f"  违规: {rel}:{ln} except 体只有 pass/...（静默吞异常）")
    if new:
        log.info("如确属存量误报，运行: python tools/check_bare_except.py --update --defend")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
