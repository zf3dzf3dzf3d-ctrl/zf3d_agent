# -*- coding: utf-8 -*-
"""锐评C4·锁与线程登记造册扫描器（只读 AST 扫描，零写操作除产物文档）
产出：docs/锁与线程登记册-2026-12-02.md
v2（2026-12-02 charlie 值守轮4，依据轮3自审3项改进）：
  ① 补 import threading as th 的 Import-as 别名收集（旧版只收 from-import，th.Lock() 全漏报）
  ② with 锁判定加启发式兜底：精确 lock_vars 未命中时，变量名/属性后缀含 lock/mutex/sem
     的 with 也计入（detail 带[名匹配]标记，跨函数传参锁可检出；明细留人工复核）
  ③ 产物文档头生成器路径修正（tmp/ → scripts/），并注明 v2 口径
口径：
  L=锁原语实例化（threading.Lock/RLock/Condition/Semaphore/Event，含 from-import 别名）
  T=threading.Thread 创建点
  A=.acquire()/.release() 调用点
  W=with <锁变量> 用法
  G=模块级可变容器（list/dict/set 字面量或构造调用赋值给模块级名字）
"""
import ast, os, io, sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "server")
DOC = os.path.join(ROOT, "docs", "锁与线程登记册-2026-12-02.md")

LOCK_FACTORIES = {"Lock", "RLock", "Condition", "Semaphore", "Event", "BoundedSemaphore", "Barrier"}

files = []
for dirpath, dirnames, filenames in os.walk(SERVER):
    dirnames[:] = [d for d in dirnames if d not in {"__pycache__", "data", "logs", "archive", ".quarantine"}]
    for fn in filenames:
        if fn.endswith(".py"):
            files.append(os.path.join(dirpath, fn))

result = []           # (relpath, kind, line, detail)
parse_fail = []
for fp in sorted(files):
    rel = os.path.relpath(fp, ROOT).replace("\\", "/")
    try:
        src = io.open(fp, "r", encoding="utf-8", errors="ignore").read()
        tree = ast.parse(src)
    except Exception as e:
        parse_fail.append((rel, str(e)))
        continue

    # 别名表（模块级+函数级都收）：alias → 真实名
    #   from threading import Lock as LK  → LK→Lock
    #   from threading import Condition as Cond → Cond→Condition（v2.1：修别名≠原名漏报）
    #   import threading as th            → th→threading（v2：修 th.Lock() 漏报）
    th_aliases = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "threading":
            for a in node.names:
                th_aliases[a.asname or a.name] = a.name
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name == "threading" and a.asname:
                    th_aliases[a.asname] = "threading"

    def _attr_name(node):
        # v2.1：L 登记与 W 匹配共用同一前缀规则，修「?._lock vs obj._lock」不一致漏报
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            return _attr_name(node.value) + "." + node.attr
        return "?"

    lock_vars = set()  # 已知锁变量名
    file_hits = []

    def is_threading_attr(call):
        f = call.func
        if isinstance(f, ast.Attribute) and f.attr in LOCK_FACTORIES:
            v = f.value
            if isinstance(v, ast.Name) and (v.id == "threading" or v.id in th_aliases):
                return f.attr
        # 直接调用别名：LK() / Cond()（from-import 别名，含别名≠原名）
        if isinstance(f, ast.Name) and f.id in th_aliases and th_aliases[f.id] in LOCK_FACTORIES:
            return th_aliases[f.id]
        return None

    for node in ast.walk(tree):
        # 锁原语实例化
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            fac = is_threading_attr(node.value)
            if fac:
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        vn = t.id
                    elif isinstance(t, ast.Attribute):
                        vn = _attr_name(t)
                    elif isinstance(t, ast.Subscript):
                        vn = "%s[...]" % _attr_name(t.value)
                    else:
                        continue
                    lock_vars.add(vn)
                    file_hits.append(("L", node.lineno, "%s = threading.%s()" % (vn, fac)))
        # Thread 创建
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and f.attr == "Thread":
                v = f.value
                if isinstance(v, ast.Name) and (v.id == "threading" or v.id in th_aliases):
                    tgt = ""
                    kw = {k.arg: k.value for k in node.keywords}
                    if "target" in kw and isinstance(kw["target"], ast.Name):
                        tgt = kw["target"].id
                    elif "target" in kw and isinstance(kw["target"], ast.Attribute):
                        tgt = kw["target"].attr
                    file_hits.append(("T", node.lineno, f"Thread(target={tgt})"))
            # acquire / release
            if isinstance(f, ast.Attribute) and f.attr in {"acquire", "release"}:
                base = f.value.id if isinstance(f.value, ast.Name) else (
                    f.value.attr if isinstance(f.value, ast.Attribute) else "?")
                file_hits.append(("A", node.lineno, f"{base}.{f.attr}()"))
        # with 锁
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                ce = item.context_expr
                vn = None
                if isinstance(ce, ast.Name):
                    vn = ce.id
                elif isinstance(ce, ast.Attribute):
                    vn = _attr_name(ce)
                if vn and vn in lock_vars:
                    file_hits.append(("W", node.lineno, "with %s:" % vn))
                elif vn:
                    # v2 启发式兜底：精确集合未命中（跨函数传参/工厂返回等），
                    # 名字含锁词根的 with 也计入，detail 带[名匹配]标记供人工复核
                    leaf = vn.rsplit(".", 1)[-1]
                    if any(w in leaf.lower() for w in ("lock", "mutex", "sem")):
                        file_hits.append(("W", node.lineno, "with %s: [名匹配]" % vn))

    # 模块级可变容器
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    v = node.value
                    mutable = None
                    if isinstance(v, (ast.List, ast.Dict, ast.Set)):
                        mutable = type(v).__name__.lower()
                    elif isinstance(v, ast.Call):
                        vf = v.func
                        if isinstance(vf, ast.Name) and vf.id in {"list", "dict", "set", "defaultdict"}:
                            mutable = vf.id
                    if mutable:
                        file_hits.append(("G", node.lineno, f"{t.id} = {mutable}"))

    for kind, line, detail in file_hits:
        result.append((rel, kind, line, detail))

# 汇总
cnt = defaultdict(int)
for _, k, _, _ in result:
    cnt[k] += 1
by_file = defaultdict(list)
for rel, k, line, detail in result:
    by_file[rel].append((k, line, detail))

lines = []
lines.append("# 锁与线程登记册（锐评 C4·2026-12-02 charlie 值守轮3交付）")
lines.append("")
lines.append("> 目的：纪律五-4「修改任何含 lock/acquire/Condition 的函数前，必须 grep 全部调用点并审计持锁重入风险」的检索底册；")
lines.append("> 源起：2026-10-27 条件死锁史 + 锐评 C4「线程110处+全局可变容器60处需登记造册」。")
lines.append("> 本册由 scripts/scan_locks_c4.py（v2）AST 只读扫描生成，纯静态事实，不含任何改码建议的执行。")
lines.append("")
lines.append("## 总量速览")
lines.append("")
lines.append("| 口径 | 计数 | 说明 |")
lines.append("|---|---|---|")
lines.append(f"| L 锁原语实例化 | {cnt['L']} | threading.Lock/RLock/Condition/Semaphore/Event/Barrier/BoundedSemaphore |")
lines.append(f"| T Thread 创建 | {cnt['T']} | threading.Thread(target=...) |")
lines.append(f"| A acquire/release 显式调用 | {cnt['A']} | 手工加解锁点（重入审计重点） |")
lines.append(f"| W with <锁> 用法 | {cnt['W']} | with 语句托管（自动释放，风险较低） |")
lines.append(f"| G 模块级可变容器 | {cnt['G']} | 模块顶层 list/dict/set 赋值（跨会话共享状态候选） |")
lines.append(f"| 合计 | {sum(cnt.values())} | 覆盖 server/ 下 {len(by_file)} 个 py 文件 |")
lines.append("")
lines.append("> 审计提示：改任何 L/A 涉及的函数前，先在本册按文件名检索该锁变量的全部 A/W 点，逐一核对调用方是否已持同一把锁；")
lines.append("> A（手工 acquire/release）密度高的文件优先审计——异常路径漏 release 即死锁，历史案例：2026-10-27 对话池条件死锁。")
lines.append("")
lines.append("## 按文件明细")
lines.append("")
for rel in sorted(by_file):
    hits = sorted(by_file[rel], key=lambda x: x[1])
    lines.append(f"### {rel}（{len(hits)} 处）")
    lines.append("")
    for k, line, detail in hits:
        lines.append(f"- L{line} `{k}` {detail}")
    lines.append("")

if parse_fail:
    lines.append("## 解析失败（未计入）")
    lines.append("")
    for rel, err in parse_fail:
        lines.append(f"- {rel}: {err}")
    lines.append("")

os.makedirs(os.path.dirname(DOC), exist_ok=True)
io.open(DOC, "w", encoding="utf-8", newline="\n").write("\n".join(lines))

print(f"FILES_SCANNED={len(files)} PARSE_FAIL={len(parse_fail)}")
print(f"L={cnt['L']} T={cnt['T']} A={cnt['A']} W={cnt['W']} G={cnt['G']} TOTAL={sum(cnt.values())}")
print(f"DOC_WRITTEN={DOC} ({os.path.getsize(DOC)}B)")
