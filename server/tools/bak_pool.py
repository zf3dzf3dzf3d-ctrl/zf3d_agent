# -*- coding: utf-8 -*-
"""
bak_pool.py — 散落 .bak 备份统一收池/到期清理/回滚工具（课题池 bravo#8 销案工具）

要解决的问题（课题池 bravo#8，锐评来源：系统锐评-zcode对照-2026-11-29-bravo#8）：
写文件工具（write_file/replace_text）自动备份产生的 .bak.<时间戳> 文件散落在源码目录
（2026-12-02 单日即散落 20 个，覆盖根目录/plugins/server/docs/public/prompts 等），
仓库卫生差，且没有到期清理机制。

设计（三模式 + 回滚；"自动删"改为 opt-in —— 值守红线：真实移动/删除留用户拍板）：
  --list     （默认）只读清单：全项目散落备份统计+明细，零写操作；exit 1=有散落
  --collect  收池：把散落备份「移动」进 server/data/bak_pool/<原相对路径目录>/<原文件名>
             （父目录即原路径指纹，天然防同名冲突），逐条追加 manifest.jsonl 供回滚；
             不带 --yes 时只打印计划（dry-run）
  --gc       到期清理：清理池内 mtime 早于 --days 天的备份文件（默认 7 天，课题原文），
             同批真空目录自底向上收走（manifest 永不删）；不带 --yes 只打印待清清单
  --rollback 依据 manifest.jsonl 把池内仍存在的备份移回原位（默认 dry-run）

池目录 server/data/bak_pool/：gitignore 已覆盖 server/data，不污染 git 工作区。

用法（server/tools/ 下）：
  python bak_pool.py                          # = --list
  python bak_pool.py --list --json            # 机器可读
  python bak_pool.py --collect [--yes]        # 收池（默认 dry-run）
  python bak_pool.py --gc [--days 7] [--yes]  # 到期清理（默认 dry-run）
  python bak_pool.py --rollback [--yes]       # 按 manifest 回滚（默认 dry-run）

退出码契约：
  0 = 正常（含 dry-run 计划打印；list 模式零散落）
  1 = list 模式发现散落备份（供提醒位区分）
  2 = --yes 执行模式发生部分/全部失败（列明细）

接线说明：check_all.bat 非阻断提醒位只跑 --list（exit 1=有散落），沿用热更检查先例
（锐评 bravo#7 交付先例）——仓库卫生不是静态代码缺陷，硬阻断只会逼出假清理；价值在
每次护栏跑批把散落清单打到眼前，收池/清理由用户拿一键命令拍板。

扫描口径：*.bak 与 *.bak.<时间戳> 两类后缀一并算（锐评原文口径）；豁免目录
.git / node_modules / __pycache__ / tmp / .quarantine（他席隔离暂存区，受管非散落）/
任何 data 目录（池本身与运行时数据不进池）。

纪律说明（2026-12-02 值守轮 bravo）：纯 stdlib 零依赖；零 import server 模块（天然过
check_layering / check_no_exec / check_bare_except 三护栏）；真实移动/删除必须 --yes
显式开启，三种写模式默认全部 dry-run。
"""
import argparse
import datetime
import hashlib
import json
import os
import sys

POOL_REL = os.path.join("server", "data", "bak_pool")
MANIFEST = "manifest.jsonl"
EXCLUDE_DIRS = {".git", "node_modules", "__pycache__", "tmp", ".quarantine"}
# .quarantine 豁免理由：其他会话的隔离暂存区（受管），不是散落污染，收池=冒领同伴工作
EXCLUDE_DIR_NAMES = {"data"}  # 任意层级名为 data 的目录跳过（含池自身 server/data）


def _out(s):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception as e:
        print("[bak_pool] stdout encoding setup failed: %s" % e, file=sys.stderr)
    print(s)


def find_root():
    """项目根 = 本脚本(server/tools/)的上上级；--root 可覆盖（夹具测试）。"""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.dirname(os.path.dirname(here))


def is_bak(name):
    """foo.bak / foo.bak.20261202_144213_214676 都算散落备份。"""
    return name.endswith(".bak") or ".bak." in name


def scan(root):
    """全项目扫描散落备份，返回 [(abs_path, rel_path)]，按 rel 排序。"""
    hits = []
    for cur, dirs, names in os.walk(root):
        keep = []
        for d in dirs:
            if d in EXCLUDE_DIRS or d in EXCLUDE_DIR_NAMES:
                continue
            keep.append(d)
        dirs[:] = keep
        for n in names:
            if is_bak(n):
                p = os.path.join(cur, n)
                hits.append((p, os.path.relpath(p, root)))
    hits.sort(key=lambda x: x[1])
    return hits


def _load_manifest(pool_dir):
    """读 manifest.jsonl（不存在=空表；坏行跳过并有痕提示，不静默吞）。"""
    path = os.path.join(pool_dir, MANIFEST)
    if not os.path.isfile(path):
        return []
    recs = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                recs.append(json.loads(line))
            except Exception as e:
                _out("[bak_pool] ⚠ manifest 行解析失败已跳过: %s (%s)" % (line[:80], e))
    return recs


def _sha1_head(path, n=12):
    h = hashlib.sha1()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()[:n]
    except Exception as e:
        _out("[bak_pool] ⚠ sha1 计算失败 %s: %s" % (path, e))
        return "sha1_err"


def do_list(root, as_json):
    root = os.path.abspath(root)
    hits = scan(root)
    if as_json:
        _out(json.dumps({
            "scanned_root": root,
            "stray_count": len(hits),
            "strays": [rel for _, rel in hits],
        }, ensure_ascii=False))
    else:
        _out("[bak_pool] 散落备份 %d 个（收池命令: python server/tools/bak_pool.py --collect --yes）" % len(hits))
        for _, rel in hits:
            _out("  • %s" % rel)
        if not hits:
            _out("[bak_pool] 仓库卫生：OK，无散落备份。")
    return 1 if hits else 0


def plan_collect(root, hits):
    """收池计划：每项 (src_abs, dst_abs)；池内父目录=原相对路径目录。"""
    pool = os.path.join(root, POOL_REL)
    plan = []
    for abs_path, rel in hits:
        parent_rel = os.path.dirname(rel)
        fname = os.path.basename(rel)
        dst = os.path.join(pool, parent_rel, fname)
        plan.append((abs_path, dst))
    return plan


def do_collect(root, yes):
    root = os.path.abspath(root)
    hits = scan(root)
    if not hits:
        _out("[bak_pool] collect：无散落备份，无事可做。")
        return 0
    plan = plan_collect(root, hits)
    if not yes:
        _out("[bak_pool] [dry-run] 收池计划 %d 项（加 --yes 真实执行）：" % len(plan))
        for src, dst in plan:
            _out("  MOVE %s" % os.path.relpath(dst, root))
        _out("[bak_pool] 池目录: %s" % os.path.relpath(os.path.join(root, POOL_REL), root))
        return 0
    pool = os.path.join(root, POOL_REL)
    manifest_path = os.path.join(pool, MANIFEST)
    os.makedirs(pool, exist_ok=True)
    moved, fails = [], []
    with open(manifest_path, "a", encoding="utf-8") as mf:
        for src, dst in plan:
            try:
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                if os.path.exists(dst):
                    raise RuntimeError("池内已存在同名: %s" % os.path.relpath(dst, root))
                os.replace(src, dst)  # 同盘原子移动
                moved.append((src, dst))
                mf.write(json.dumps({
                    "ts": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "action": "collect",
                    "rel": os.path.relpath(dst, pool),
                    "orig_rel": os.path.relpath(src, root),
                    "sha1_head": _sha1_head(dst),
                }, ensure_ascii=False) + "\n")
            except Exception as e:
                fails.append((src, str(e)))
    for src, dst in moved:
        _out("  ✓ %s -> %s" % (os.path.relpath(src, root), os.path.relpath(dst, pool)))
    if fails:
        _out("[bak_pool] ⚠ %d 项收池失败：" % len(fails))
        for src, err in fails:
            _out("  ✗ %s: %s" % (os.path.relpath(src, root), err))
        return 2
    _out("[bak_pool] collect 完成 %d 项 → %s（manifest 已追加，可 --rollback 回滚）" % (len(moved), pool))
    return 0


def do_gc(root, days, yes):
    root = os.path.abspath(root)
    pool = os.path.join(root, POOL_REL)
    if not os.path.isdir(pool):
        _out("[bak_pool] gc：池目录不存在（尚未收池），无事可做。")
        return 0
    cutoff = datetime.datetime.now() - datetime.timedelta(days=days)
    victims, kept = [], 0
    for cur, dirs, names in os.walk(pool):
        dirs[:] = [d for d in dirs if d not in EXCLUDE_DIRS]
        for n in names:
            if n == MANIFEST:
                continue
            p = os.path.join(cur, n)
            mtime = datetime.datetime.fromtimestamp(os.path.getmtime(p))
            if mtime < cutoff:
                victims.append(p)
            else:
                kept += 1
    if not victims:
        _out("[bak_pool] gc：池内 %d 个备份均未到期（阈值 %d 天），无事可做。" % (kept, days))
        return 0
    if not yes:
        _out("[bak_pool] [dry-run] 到期清理 %d 项（阈值 %d 天，加 --yes 真实执行）：" % (len(victims), days))
        for p in victims:
            _out("  DEL %s" % os.path.relpath(p, root))
        return 0
    deleted, fails = [], []
    for p in victims:
        try:
            os.remove(p)
            deleted.append(p)
        except Exception as e:
            fails.append((p, str(e)))
    # 真空目录自底向上收走（pool 根保留：manifest 所在）
    for cur, dirs, names in os.walk(pool, topdown=False):
        if cur == pool:
            continue
        try:
            if not os.listdir(cur):
                os.rmdir(cur)
        except OSError as e:
            _out("[bak_pool] ⚠ 空目录收走失败 %s: %s" % (cur, e))
    if fails:
        _out("[bak_pool] ⚠ %d 项删除失败：" % len(fails))
        for p, err in fails:
            _out("  ✗ %s: %s" % (os.path.relpath(p, root), err))
        return 2
    _out("[bak_pool] gc 完成：删除 %d 个到期备份（阈值 %d 天），保留 %d 个未到期；manifest 保留可追溯。" % (len(deleted), days, kept))
    return 0


def do_rollback(root, yes):
    root = os.path.abspath(root)
    pool = os.path.join(root, POOL_REL)
    recs = _load_manifest(pool)
    todo = [r for r in recs if r.get("action") == "collect"]
    if not todo:
        _out("[bak_pool] rollback：manifest 无 collect 记录，无事可做。")
        return 0
    plan, seen = [], set()
    for r in todo:
        pool_file = os.path.join(pool, r.get("rel", ""))
        orig = os.path.join(root, r.get("orig_rel", ""))
        if pool_file in seen:
            continue  # 去重：collect→rollback→再collect 循环会让 manifest 出现同池文件多条记录
        seen.add(pool_file)
        if os.path.isfile(pool_file):
            plan.append((pool_file, orig, r))
        else:
            _out("[bak_pool] ⚠ 池内文件已不在（可能已被 gc 清理，无法回滚）: %s" % r.get("rel", "?"))
    if not plan:
        _out("[bak_pool] rollback：无可回滚项（池内 collect 记录对应的文件均已不在）。")
        return 0
    if not yes:
        _out("[bak_pool] [dry-run] 回滚计划 %d 项（加 --yes 真实执行）：" % len(plan))
        for _, _, r in plan:
            _out("  MOVE %s -> %s" % (r.get("rel", "?"), r.get("orig_rel", "?")))
        return 0
    done, fails = [], []
    for pool_file, orig, r in plan:
        try:
            orig_dir = os.path.dirname(orig)
            if orig_dir:
                os.makedirs(orig_dir, exist_ok=True)
            if os.path.exists(orig):
                raise RuntimeError("原位已被占用（现文件已回来？勿覆盖）: %s" % r.get("orig_rel", "?"))
            if not os.path.isfile(pool_file):
                continue  # 已被重复记录先滚/已随 gc 清走——优雅跳过不计失败
            os.replace(pool_file, orig)
            done.append((pool_file, orig, r))
        except Exception as e:
            fails.append((pool_file, str(e)))
    for _, _, r in done:
        _out("  ✓ %s -> %s" % (r.get("rel", "?"), r.get("orig_rel", "?")))
    if fails:
        _out("[bak_pool] ⚠ %d 项回滚失败：" % len(fails))
        for pool_file, err in fails:
            _out("  ✗ %s: %s" % (os.path.relpath(pool_file, pool), err))
        return 2
    _out("[bak_pool] rollback 完成 %d 项，备份已归原位（manifest 记录保留）。" % len(done))
    return 0


def main():
    ap = argparse.ArgumentParser(description="散落 .bak 收池/到期清理/回滚（课题池 bravo#8）")
    ap.add_argument("--list", action="store_true", help="只读清单（默认模式）")
    ap.add_argument("--collect", action="store_true", help="收池（默认 dry-run，--yes 真实执行）")
    ap.add_argument("--gc", action="store_true", help="池内到期清理（默认 dry-run，--yes 真实执行）")
    ap.add_argument("--rollback", action="store_true", help="按 manifest 回滚（默认 dry-run，--yes 真实执行）")
    ap.add_argument("--days", type=int, default=7, help="gc 阈值天数（默认 7）")
    ap.add_argument("--yes", action="store_true", help="真实执行开关（collect/gc/rollback 默认 dry-run）")
    ap.add_argument("--json", action="store_true", help="机器可读输出（--list 时）")
    ap.add_argument("--root", help="扫描根覆盖（默认项目根；供夹具测试）")
    args = ap.parse_args()

    root = args.root if args.root else find_root()

    if args.collect:
        code = do_collect(root, args.yes)
    elif args.gc:
        code = do_gc(root, args.days, args.yes)
    elif args.rollback:
        code = do_rollback(root, args.yes)
    else:
        code = do_list(root, args.json)
    sys.exit(code)


if __name__ == "__main__":
    main()
