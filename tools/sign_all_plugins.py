# -*- coding: utf-8 -*-
"""sign_all_plugins - 存量插件批量签名收编工具（2026-12-06 权限模型统一 alpha 车道）

用法（项目根目录执行）：
  # 1) 首次：生成 zf-core-pk1 密钥对，公钥写信任锚，私钥落 server/data/（gitignore 区，勿外传）
  python\\python.exe tools\\sign_all_plugins.py keygen

  # 2) 批量签名全部插件（47 个存量收编 → T2 core-signed）
  python\\python.exe tools\\sign_all_plugins.py sign-all

  # 3) 验证全部（应全绿 T2）
  python\\python.exe tools\\sign_all_plugins.py verify-all

注意：
- 签名会改写 plugins/*/manifest.json（追加 signing 块）——git 可回滚。
- 任何插件文件再改动都会使签名失效（fail-closed），重新 sign-all 即可。
- 信任锚 server/data/plugin_signing_keys.json 属运行时数据（.gitignore 区），
  部署到新机器时需随私钥一起安全迁移。
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))
import plugin_signing as ps  # noqa: E402

KEYS_PATH = ps.KEYS_PATH
PRIV_PATH = os.path.join(ROOT, "server", "data", "plugin_signing_priv.json")
CORE_KEY_ID = ps.CORE_KEY_ID


def cmd_keygen():
    pub, priv = ps.ed25519_keygen()
    os.makedirs(os.path.dirname(KEYS_PATH), exist_ok=True)
    try:
        with open(KEYS_PATH, "r", encoding="utf-8-sig") as f:
            anchors = json.load(f)
    except Exception:
        anchors = {"keys": {}}
    anchors.setdefault("keys", {})[CORE_KEY_ID] = {"alg": "ed25519", "pub": pub}
    with open(KEYS_PATH, "w", encoding="utf-8") as f:
        json.dump(anchors, f, ensure_ascii=False, indent=1)
    os.makedirs(os.path.dirname(PRIV_PATH), exist_ok=True)
    with open(PRIV_PATH, "w", encoding="utf-8") as f:
        json.dump({"keyId": CORE_KEY_ID, "alg": "ed25519", "priv": priv}, f, indent=1)
    print("OK keygen: pub -> %s, priv -> %s (KEEP SECRET, gitignored area)" % (KEYS_PATH, PRIV_PATH))


def _load_priv():
    with open(PRIV_PATH, "r", encoding="utf-8") as f:
        d = json.load(f)
    if d.get("keyId") != CORE_KEY_ID:
        raise SystemExit("priv key keyId mismatch: %r" % d.get("keyId"))
    return d["priv"]


def cmd_sign_all():
    priv = _load_priv()
    n_ok = n_skip = 0
    proot = os.path.join(ROOT, "plugins")
    for name in sorted(os.listdir(proot)):
        pdir = os.path.join(proot, name)
        if not os.path.isfile(os.path.join(pdir, "manifest.json")):
            continue
        try:
            ps.sign_plugin(pdir, CORE_KEY_ID, priv)
            n_ok += 1
        except Exception as e:
            print("SKIP %s: %s" % (name, e))
            n_skip += 1
    print("OK sign-all: signed=%d skipped=%d" % (n_ok, n_skip))


def cmd_verify_all():
    n_t2 = n_t0 = n_t1 = n_bad = 0
    proot = os.path.join(ROOT, "plugins")
    for name in sorted(os.listdir(proot)):
        pdir = os.path.join(proot, name)
        if not os.path.isfile(os.path.join(pdir, "manifest.json")):
            continue
        r = ps.verify_plugin(pdir)
        tl = r.get("trust_level")
        if tl == "T2":
            n_t2 += 1
        elif tl == "T1":
            n_t1 += 1
        elif tl == "T0":
            n_t0 += 1
        else:
            n_bad += 1
            print("BAD %s: %s" % (name, r.get("reason")))
    print("OK verify-all: T2=%d T1=%d T0=%d invalid=%d" % (n_t2, n_t1, n_t0, n_bad))
    sys.exit(1 if n_bad else 0)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "keygen":
        cmd_keygen()
    elif cmd == "sign-all":
        cmd_sign_all()
    elif cmd == "verify-all":
        cmd_verify_all()
    else:
        print(__doc__)
        sys.exit(2)
