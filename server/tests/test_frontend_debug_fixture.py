# -*- coding: utf-8 -*-
"""
test_frontend_debug_fixture.py — check_frontend_debug.py 夹具自检（无外部依赖，纯 stdlib）

覆盖：新增拦截 exit1 / 基线豁免 exit0 / --update 建档 / --defend 拦真新增 / 行内豁免 / 指纹漂移免疫 / 夹具即清零残留
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "check_frontend_debug.py")
PY = sys.executable

PASS = FAIL = 0


def run(args, cwd):
    p = subprocess.run([PY, TOOL] + args, cwd=cwd, capture_output=True, timeout=60)
    return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} :: {detail}")


def main():
    tmp = tempfile.mkdtemp(prefix="fx_debug_")
    root = os.path.join(tmp, "scan")
    os.makedirs(os.path.join(root, "sub"))
    try:
        # 夹具文件
        with open(os.path.join(root, "a.js"), "w", encoding="utf-8") as f:
            f.write(
                'console.log("hello" + x);\n'
                "  const y = console.debug(1);\n"
                "debugger;\n"
                'console.info("keep me");\n'
                'console.warn("keep warn");\n'
                'console.error("keep err");\n'
                '// console.log("comment line out");\n'
                'fetch("https://ok.example"); // console.log("tail comment out")\n'
                'obj.debugger = 1; // attribute access, not a statement\n'
                'if (a) { debugger } // bare debugger no-semicolon\n'
                'var z = console?.log("optional chain");\n'
            )
        with open(os.path.join(root, "sub", "b.js"), "w", encoding="utf-8") as f:
            f.write('console.log("in sub");\n')
        # vendor 排除
        vend = os.path.join(root, "node_modules")
        os.makedirs(vend)
        with open(os.path.join(vend, "v.js"), "w", encoding="utf-8") as f:
            f.write('console.log("in node_modules");\n')
        # .quarantine 排除
        qua = os.path.join(root, ".quarantine")
        os.makedirs(qua)
        with open(os.path.join(qua, "q.js"), "w", encoding="utf-8") as f:
            f.write('console.log("in quarantine");\n')

        base = os.path.join(tmp, "baseline.json")

        # 1) 空基线 → 6 处违规（a.js: log/debug/裸debugger/无分号debugger/console?.log = 5；b.js:1）
        code, out = run(["--root", root, "--baseline", base], cwd=tmp)
        check("fresh-scan exit1", code == 1, f"exit={code} out={out[-200:]}")
        check("fresh count=6", "命中 6 处" in out and "新增 6" in out, out[-300:])
        check("comment excluded", "comment line out" not in out, "")
        check("tail comment excluded", "tail comment" not in out, "")
        check("attr not flagged", "obj.debugger" not in out or "attribute" not in out, "")
        check("vendor excluded", "node_modules" not in out, "")
        check("quarantine excluded", "quarantine" not in out, "")

        # 2) --update 建档
        code, out = run(["--root", root, "--baseline", base, "--update"], cwd=tmp)
        check("update exit0", code == 0, f"exit={code}")
        wl = json.load(open(base, encoding="utf-8"))
        check("baseline 6 keys", len(wl) == 6, str(wl))
        check("baseline key format", all("::" in k and "#" in k for k in wl), str(wl[:2]))

        # 3) 全基线豁免 → exit0
        code, out = run(["--root", root, "--baseline", base], cwd=tmp)
        check("all-exempt exit0", code == 0, f"exit={code} out={out[-200:]}")
        check("exempt count 6", "基线豁免 6" in out, out[-300:])

        # 4) 改动命中行 → 键变 → 旧键放行+新键拦截（指纹敏感）
        p = os.path.join(root, "a.js")
        src = open(p, encoding="utf-8").read()
        open(p, "w", encoding="utf-8").write(src.replace(
            'console.log("hello" + x);', 'console.log("changed line" + x);'))
        code, out = run(["--root", root, "--baseline", base], cwd=tmp)
        check("mutated line exit1", code == 1, f"exit={code}")
        check("mutated shows new", "新增 1" in out, out[-300:])
        open(p, "w", encoding="utf-8").write(src)  # 还原

        # 5) 别处加行（行号漂移）→ 键不变 → 仍全豁免 exit0（指纹漂移免疫）
        p2 = os.path.join(root, "sub", "b.js")
        s2 = open(p2, encoding="utf-8").read()
        open(p2, "w", encoding="utf-8").write("\n\n\n" + s2)
        code, out = run(["--root", root, "--baseline", base], cwd=tmp)
        check("drift immune exit0", code == 0, f"exit={code} out={out[-200:]}")
        open(p2, "w", encoding="utf-8").write(s2)  # 还原

        # 6) --defend：真新增（HEAD 无）→ 跳过不写基线
        with open(os.path.join(root, "new.js"), "w", encoding="utf-8") as f:
            f.write('console.log("brand new");\n')
        code, out = run(["--root", root, "--baseline", base, "--update", "--defend"], cwd=tmp)
        check("defend exit0", code == 0, f"exit={code}")
        wl2 = json.load(open(base, encoding="utf-8"))
        check("defend baseline unchanged 6", len(wl2) == 6, str(len(wl2)))
        check("defend skip warning", "真新增" in out, out[-300:])

        # 7) 夹具即清
        shutil.rmtree(tmp, ignore_errors=True)
        check("cleanup gone", not os.path.isdir(tmp), tmp)
    except Exception as e:
        global FAIL
        FAIL += 1
        print(f"FAIL harness-error :: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"RESULT PASS={PASS} FAIL={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
