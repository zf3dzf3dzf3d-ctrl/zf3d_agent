# -*- coding: utf-8 -*-
"""tmp 目录清理机制 cleanup_tmp.py（P0-1 止血）

把 tmp/ 下超过 N 天（默认 30）的脚本归档到 zf-trash/tmp-archive-<日期>/，绝不物理删除。
用法：
  python tools/quality/cleanup_tmp.py            # dry-run：只列出将归档的文件
  python tools/quality/cleanup_tmp.py --apply    # 实际移动（归档不删除，可找回）
  python tools/quality/cleanup_tmp.py --days 60  # 自定义阈值
安全设计：只动 tmp/，只移动不删除，目标已存在同名时自动加序号不覆盖。
"""
import io, pathlib, shutil, sys, time

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
ROOT = pathlib.Path(__file__).resolve().parents[2]
TMP = ROOT / "tmp"
TRASH = ROOT / "zf-trash"


def main():
    days = 30
    apply = False
    argv = sys.argv[1:]
    if "--days" in argv:
        days = int(argv[argv.index("--days") + 1])
    if "--apply" in argv:
        apply = True

    if not TMP.exists():
        print("[skip] tmp/ 不存在")
        return 0
    now = time.time()
    cutoff = now - days * 86400
    expired = [f for f in TMP.rglob("*") if f.is_file() and f.stat().st_mtime < cutoff]

    print(f"模式={'APPLY 实际归档' if apply else 'DRY-RUN 预览'}  阈值={days}天  到期文件={len(expired)}")
    stamp = time.strftime("%Y%m%d")
    dest_dir = TRASH / f"tmp-archive-{stamp}"
    moved = 0
    for f in expired:
        rel = f.relative_to(TMP)
        target = dest_dir / rel
        print(f"  {rel}  ->  {target.relative_to(ROOT)}")
        if apply:
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():  # 同名不覆盖，加序号
                i = 1
                while target.with_name(f"{target.stem}_{i}{target.suffix}").exists():
                    i += 1
                target = target.with_name(f"{target.stem}_{i}{target.suffix}")
            shutil.move(str(f), str(target))
            moved += 1
    if apply:
        print(f"[done] 已归档 {moved} 个文件到 {dest_dir.relative_to(ROOT)}（未删除任何文件）")
    else:
        print("[dry-run] 未做任何改动；加 --apply 执行归档")
    return 0


if __name__ == "__main__":
    sys.exit(main())
