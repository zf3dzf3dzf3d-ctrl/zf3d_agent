# -*- coding: utf-8 -*-
"""diff_broad_except_gate 端到端红绿回归（手动跑：py tools/quality/diff_gate_e2e_check.py）

9 用例：GREEN-1 空暂存 / GREEN-2 干净新增 / RED-1 宽泛except拦 / RED-2 F821拦 /
RED-3 修改涨except拦 / RED-4 TOCTOU暂存脏+工作区洗白拦 / GREEN-3 豁免标记放行 /
read-tree / add。

设计要点：
  - GIT_INDEX_FILE 隔离索引——排除本仓快照守护的 add/commit 竞态（2026-12-06 教训）；
  - 受害者文件=门禁自身（tools/quality/diff_broad_except_gate.py）：它被第5棒
    自己守着永保零宽泛 except，HEAD 基线恒 0，用例不随业务文件演化而失效；
  - fixture 写入 tmp/（.gitignore 区），git add -f 进隔离索引，测毕工作区还原。
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GATE = str(ROOT / "tools" / "quality" / "diff_broad_except_gate.py")
VICTIM = "tools/quality/diff_broad_except_gate.py"   # 自引用受害者（见 docstring）


def sh(*args):
    env = dict(os.environ)
    env["GIT_INDEX_FILE"] = str(_IDX)
    r = subprocess.run(list(args), cwd=str(ROOT), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", env=env)
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def gate():
    return sh(sys.executable, GATE)


def main():
    global _IDX
    results = []
    with tempfile.TemporaryDirectory() as td:
        _IDX = str(Path(td) / "idx")
        fx = ROOT / "tmp" / "gate_e2e"
        fx.mkdir(parents=True, exist_ok=True)

        results.append(("read-tree HEAD", sh("git", "read-tree", "HEAD")[0] == 0, ""))

        rc, out, _ = gate()
        results.append(("GREEN-1 空暂存 PASS", rc == 0 and "无 .py 变更" in out, out))

        clean = fx / "clean_demo.py"
        clean.write_text("import json\n\n\ndef f(x):\n    try:\n        return json.loads(x)\n    except ValueError:\n        return None\n", encoding="utf-8")
        rc, _, err = sh("git", "add", "-f", "--", "tmp/gate_e2e/clean_demo.py")
        results.append(("add clean", rc == 0, err))
        rc, out, err = gate()
        results.append(("GREEN-2 干净新增 PASS", rc == 0 and "通过" in out, out + err))

        bad = fx / "bad_demo.py"
        bad.write_text("try:\n    risky()\nexcept Exception:\n    pass\n", encoding="utf-8")
        sh("git", "add", "-f", "--", "tmp/gate_e2e/bad_demo.py")
        rc, out, err = gate()
        results.append(("RED-1 宽泛except BLOCKED",
                        rc != 0 and any("bad_demo" in ln for ln in out.splitlines()), out + err))

        bad2 = fx / "bad_f821.py"
        bad2.write_text("def f():\n    return undefined_name_xyz\n", encoding="utf-8")
        sh("git", "reset", "--", "tmp/gate_e2e/bad_demo.py")
        bad.unlink()
        sh("git", "add", "-f", "--", "tmp/gate_e2e/bad_f821.py")
        rc, out, err = gate()
        results.append(("RED-2 F821 BLOCKED",
                        rc != 0 and any("bad_f821" in ln and "F821" in ln
                                        for ln in out.splitlines()), out + err))

        # RED-3：修改文件涨宽泛 except → 拦（受害者=门禁自身，HEAD 基线恒 0）
        mod = ROOT / VICTIM
        orig = mod.read_text(encoding="utf-8", errors="replace")
        head_src = sh("git", "show", "HEAD:" + VICTIM)[1]
        try:
            mod.write_text(head_src + "\ntry:\n    pass\nexcept Exception:\n    pass\n", encoding="utf-8")
            sh("git", "add", "-f", "--", VICTIM)
            rc, out, err = gate()
            results.append(("RED-3 修改涨except BLOCKED",
                            rc != 0 and any(VICTIM in ln for ln in out.splitlines()), out + err))

            # RED-4：TOCTOU——暂存脏 + 工作区洗白 → 仍拦（bravo 2026-12-06 绕过尝试复现）
            mod.write_text(head_src, encoding="utf-8")
            rc, out, err = gate()
            results.append(("RED-4 TOCTOU暂存脏/工作区净 BLOCKED",
                            rc != 0 and any(VICTIM in ln and "只许降" in ln
                                            for ln in out.splitlines()), out + err))
        finally:
            mod.write_text(orig, encoding="utf-8")
            sh("git", "reset", "--", VICTIM)

        sh("git", "reset", "--", "tmp/gate_e2e/bad_f821.py")
        bad2.unlink()
        okf = fx / "ok_marker.py"
        okf.write_text("import json\n\n\ndef risky():\n    raise ValueError('x')\n\n\ndef f(x):\n    try:\n        return risky() if x else json.loads(x)\n    except Exception:  # zf-ok: broad-except: 第三方库抛任意异常需兜底\n        return None\n", encoding="utf-8")
        sh("git", "add", "-f", "--", "tmp/gate_e2e/ok_marker.py")
        rc, out, err = gate()
        results.append(("GREEN-3 豁免标记 PASS", rc == 0, out + err))

        okf.unlink()
        try:
            clean.unlink()
        except OSError:
            pass

    print("=" * 60)
    allpass = True
    for name, okc, detail in results:
        print(("PASS " if okc else "FAIL ") + name)
        if not okc:
            allpass = False
            print("   detail:", detail[:400])
    print("=" * 60)
    print("E2E_RESULT:", "ALL_GREEN" if allpass else "HAS_FAILURE")
    return 0 if allpass else 1


if __name__ == "__main__":
    with __import__("contextlib").suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
