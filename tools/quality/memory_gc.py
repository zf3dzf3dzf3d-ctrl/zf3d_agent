# -*- coding: utf-8 -*-
"""
进化建议#1 记忆库治理：md5 判重 + 冗余副本归档（绝不直接删除）
用法:
  python tools/quality/memory_gc.py           # 干跑：只报告冗余，不动任何文件
  python tools/quality/memory_gc.py --apply   # 把冗余副本移入 private/记忆/_gc_archive/（保留每组首份）
"""
import argparse
import hashlib
import shutil
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MEM_DIR = ROOT / "private" / "记忆"
ARCHIVE_NAME = "_gc_archive"


def md5_of(p: Path) -> str:
    h = hashlib.md5()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真执行：冗余副本移入归档目录")
    args = ap.parse_args()

    if not MEM_DIR.is_dir():
        print(f"[SKIP] 记忆目录不存在: {MEM_DIR}")
        return 0

    groups = defaultdict(list)
    total = 0
    for p in sorted(MEM_DIR.rglob("*")):
        if p.is_file() and ARCHIVE_NAME not in p.parts and ".git" not in p.parts:
            total += 1
            try:
                groups[md5_of(p)].append(p)
            except OSError as e:
                print(f"[WARN] 读不了 {p.name}: {e}")

    dup_groups = {h: ps for h, ps in groups.items() if len(ps) > 1}
    dup_files = sum(len(ps) - 1 for ps in dup_groups.values())
    dup_bytes = sum(sum(f.stat().st_size for f in ps[1:]) for ps in dup_groups.values())

    print(f"=== 记忆库治理报告（{'APPLY 归档' if args.apply else 'DRY-RUN 干跑'}）===")
    print(f"扫描根: {MEM_DIR}")
    print(f"文件总数: {total}  唯一 md5 组: {len(groups)}  重复组: {len(dup_groups)}  可归档冗余: {dup_files} 份 / {dup_bytes/1024/1024:.2f} MB")

    if not dup_groups:
        print("[OK] 无冗余副本，记忆库干净。")
        return 0

    archived = failed = 0
    for h, ps in sorted(dup_groups.items(), key=lambda kv: -len(kv[1])):
        keep = ps[0]
        print(f"\n组 {h[:12]}  保留: {keep.relative_to(MEM_DIR)}")
        for dup in ps[1:]:
            rel = dup.relative_to(MEM_DIR)
            print(f"  冗余: {rel}")
            if args.apply:
                dst = MEM_DIR / ARCHIVE_NAME / rel
                try:
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(dup), str(dst))
                    archived += 1
                except OSError as e:
                    failed += 1
                    print(f"    [FAIL] 归档失败: {e}")

    if args.apply:
        print(f"\n[RESULT] 已归档 {archived} 份 → {MEM_DIR / ARCHIVE_NAME}  失败 {failed} 份")
        return 1 if failed else 0
    print(f"\n[TIP] 预演结束，未动任何文件。确认后加 --apply 归档 {dup_files} 份冗余。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
