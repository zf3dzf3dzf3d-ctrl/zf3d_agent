# -*- coding: utf-8 -*-
"""migrate_manifests_spec3 - 47 存量 manifest 五维声明迁移 + 重签（2026-12-06 权限模型统一 alpha）

任务原文：「manifests 大规模补权限 schema」。本脚本一次性把 plugins/*/manifest.json
从 spec1 迁到 spec3 五维声明（resources/exposes/risk/signing + requiredCaps），
迁移后自动批量重签（复用 sign_all_plugins 的私钥与 plugin_signing.sign_plugin），
最后跑 validate_spec3_manifest + verify-all 双验，全绿才收工。

迁移规则（保守声明——声明即承诺，宁可少不可多）：
- spec: 1 -> 3
- capabilities -> requiredCaps（原名迁移；spec2 语义requiredCaps=必须授予才能启）
- exposes.tools: 由 manifest.tools[] 推导（有 tools 声明才生成；tool 型 exposure=internal，
  需 MCP 暴露的按 mcp.invoke 能力判定）；exposes.routes: 由 routes/mounts 推导（仅声明不新增权限）
- exposes.hooks: 仅当 entry.py 里真实 import/调用 hooks 触发器时才声明（默认不声明——
  声明 hooks 必须持 hooks.use 特权能力，宁缺勿滥；真有 hook 需求的插件后续单独立项加）
- resources.fs: 沿用已有 resources.fs（read/write -> mode/paths 归一）；无则不生成（默认拒绝）
- risk.flags: 沿用已有 risk.level/reasons，flags 按能力映射（cap->flag 对照表），
  reasons 保留原值（校验器宽容放行人类可读字段）

用法：
  python\\python.exe tools\\migrate_manifests_spec3.py          # dry-run 预览（不改文件）
  python\\python.exe tools\\migrate_manifests_spec3.py apply    # 真写 + 重签 + 双验
  python\\python.exe tools\\migrate_manifests_spec3.py verify   # 只跑双验（不迁移）
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))

import plugin_caps as pc  # noqa: E402
import plugin_signing as ps  # noqa: E402

PLUGIN_ROOT = os.path.join(ROOT, "plugins")
PRIV_PATH = os.path.join(ROOT, "server", "data", "plugin_signing_priv.json")

# cap -> risk flag 对照（声明即承诺；有特权能力就标对应 flag）
CAP_FLAGS = {
    "tool.register": "registers-tools",
    "http.route": "http-routes",
    "ui.mount": "ui-mounts",
    "store.rw": "store-rw",
    "schedule.every": "schedules-tasks",
    "event.use": "listens-events",
    "log.write": "writes-logs",
    "plugin.manage": "manages-plugins",
    "mcp.invoke": "mcp-exposed",
    "hooks.use": "hooks-registered",
    "signing.manage": "manages-signing",
}
# type 默认 risk level（已有 risk.level 优先）
TYPE_RISK = {"tool": "medium", "engine": "high", "gateway": "high", "schedule": "medium",
             "ui": "low", "bundle": "medium", "infra": "high"}


def load_manifest(pdir):
    with open(os.path.join(pdir, "manifest.json"), encoding="utf-8-sig") as f:
        return json.load(f)


def derive(m):
    """把 spec1 manifest 迁移为 spec3 五维声明（纯函数，返回新 dict；不改输入）。"""
    nm = dict(m)
    pid = str(m.get("id") or "?")
    caps = list(m.get("capabilities") or [])
    typ = str(m.get("type") or "tool")

    # 1) spec + caps 迁移
    nm["spec"] = 3
    nm.pop("capabilities", None)
    nm["requiredCaps"] = caps

    # 2) exposes：tools/routes 从现有 contributions 推导，hooks 一律不声明（保守）
    exp = {}
    tools = m.get("tools") or []
    if tools:
        ts = []
        for t in tools:
            if isinstance(t, dict) and str(t.get("name") or "").strip():
                # mcp.invoke 能力持有者 → exposure=mcp（可被 MCP 客户端调用），否则 internal
                ts.append({"name": str(t["name"]).strip(),
                           "exposure": "mcp" if "mcp.invoke" in caps else "internal"})
        if ts:
            exp["tools"] = ts
    routes = list(m.get("routes") or [])
    mounts = m.get("mounts") or []
    if isinstance(mounts, dict):
        mounts = list(mounts.keys())
    extra_routes = [r if str(r).startswith("/") else "/" + str(r) for r in mounts]
    all_routes = sorted(set(routes + extra_routes))
    if all_routes:
        exp["routes"] = all_routes
    if exp:
        nm["exposes"] = exp

    # 3) resources：沿用已有 fs（read/write -> mode/paths 归一）；无则不生成
    res_old = m.get("resources") or {}
    fs_old = res_old.get("fs") or {}
    if fs_old:
        mode = "rw" if fs_old.get("write") else "ro"
        paths = sorted(set(list(fs_old.get("read") or []) + list(fs_old.get("write") or [])))
        nm["resources"] = {"fs": {"mode": mode, "paths": paths}}
    # 其余 resources 子键（net/host_introspect）现网全无，默认不生成（默认拒绝）

    # 4) risk：level 已有优先，否则按 type；flags 按能力映射；reasons 保留
    risk_old = m.get("risk") or {}
    lvl = risk_old.get("level") or TYPE_RISK.get(typ, "medium")
    flags = sorted({CAP_FLAGS[c] for c in caps if c in CAP_FLAGS})
    nr = {"level": lvl, "flags": flags}
    if risk_old.get("reasons"):
        nr["reasons"] = risk_old["reasons"]
    nm["risk"] = nr
    return nm


def run_migrate(apply=False):
    report = {"migrated": [], "skipped_spec3": [], "invalid": []}
    for name in sorted(os.listdir(PLUGIN_ROOT)):
        pdir = os.path.join(PLUGIN_ROOT, name)
        mp = os.path.join(pdir, "manifest.json")
        if not os.path.isfile(mp):
            continue
        m = load_manifest(pdir)
        if int(m.get("spec") or 1) >= 3:
            report["skipped_spec3"].append(name)
            continue
        nm = derive(m)
        errs = pc.validate_caps_manifest(nm) + pc.validate_spec3_manifest(nm)
        if errs:
            report["invalid"].append((name, errs))
            continue
        if apply:
            with open(mp, "w", encoding="utf-8", newline="\n") as f:
                json.dump(nm, f, ensure_ascii=False, indent=1)
        report["migrated"].append(name)
    return report


def run_sign_all():
    with open(PRIV_PATH, encoding="utf-8") as f:
        d = json.load(f)
    if d.get("keyId") != ps.CORE_KEY_ID:
        raise SystemExit("priv key keyId mismatch: %r" % d.get("keyId"))
    priv = d["priv"]
    n = 0
    for name in sorted(os.listdir(PLUGIN_ROOT)):
        pdir = os.path.join(PLUGIN_ROOT, name)
        if not os.path.isfile(os.path.join(pdir, "manifest.json")):
            continue
        ps.sign_plugin(pdir, ps.CORE_KEY_ID, priv)
        n += 1
    return n


def run_refresh_allowlist():
    """manifest 变更后必须刷新 hash allowlist（kernel L200-208 强校验，不刷全拒载）。"""
    import subprocess
    gen = os.path.join(ROOT, "tools", "gen_plugin_hash_allow.py")
    if not os.path.isfile(gen):
        print("WARN: %s missing — allowlist NOT refreshed" % gen)
        return False
    r = subprocess.run([sys.executable, "-X", "utf8", gen], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=ROOT, timeout=120)
    print(r.stdout[-500:] if r.stdout else "", r.stderr[-300:] if r.stderr else "")
    return r.returncode == 0


def run_verify_all():
    n_bad = 0
    dist = {}
    for name in sorted(os.listdir(PLUGIN_ROOT)):
        pdir = os.path.join(PLUGIN_ROOT, name)
        if not os.path.isfile(os.path.join(pdir, "manifest.json")):
            continue
        r = ps.verify_plugin(pdir)
        tl = r.get("trust_level")
        dist[tl] = dist.get(tl, 0) + 1
        if tl not in ("T2", "T1", "T0"):
            n_bad += 1
            print("BAD %s: %s" % (name, r.get("reason")))
        # spec3 结构双验
        m = load_manifest(pdir)
        verrs = pc.validate_caps_manifest(m) + pc.validate_spec3_manifest(m)
        if verrs:
            n_bad += 1
            print("SPEC3-INVALID %s: %s" % (name, verrs))
    print("verify-all: trust=%s bad=%d" % (json.dumps(dist), n_bad))
    return n_bad


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "verify":
        sys.exit(1 if run_verify_all() else 0)
    rep = run_migrate(apply=(cmd == "apply"))
    print("migrated=%d skipped_spec3=%d invalid=%d (apply=%s)"
          % (len(rep["migrated"]), len(rep["skipped_spec3"]), len(rep["invalid"]), cmd == "apply"))
    for name, errs in rep["invalid"]:
        print("INVALID %s: %s" % (name, errs))
    if cmd == "apply" and not rep["invalid"]:
        n = run_sign_all()
        print("re-signed %d plugins" % n)
        # 【alpha 自审补漏 2026-12-06】重签必刷 allowlist（此前定义未接线，
        # 导致重签后 kernel/policy 按 hash mismatch 全拒载的策略漂移）
        if run_refresh_allowlist():
            print("allowlist refreshed")
        else:
            print("WARN: allowlist refresh failed — kernel will deny all; run gen_plugin_hash_allow.py")
        sys.exit(1 if run_verify_all() else 0)
    elif cmd == "apply":
        print("apply aborted: invalid manifests above — fix first, nothing signed")
        sys.exit(2)
    else:
        for name in rep["migrated"][:5]:
            print("DRY-RUN sample %s:" % name)
            m = load_manifest(os.path.join(PLUGIN_ROOT, name))
            print(json.dumps({k: derive(m).get(k) for k in ("spec", "requiredCaps", "exposes", "risk")},
                             ensure_ascii=False)[:400])
        print("(dry-run: no files touched; run with apply to write+re-sign+verify)")


if __name__ == "__main__":
    main()
