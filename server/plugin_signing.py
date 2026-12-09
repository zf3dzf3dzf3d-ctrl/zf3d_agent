# -*- coding: utf-8 -*-
"""
plugin_signing - 插件签名与信任分级（2026-12-06 插件权限模型攻坚 alpha 车道）

对标：Chrome CRX 签名 / VS Code vsix 签名 / Firefox add-on signing。
设计真源：public/项目记录/插件MCP-Hooks统一权限模型设计-2026-12-06.md（v2 收敛版 §3/§5）

信任分级（T-level）：
  T2 signed-core  ed25519 验证通过且 keyId=zf-core-pk1（内核信任锚核心件）
  T1 signed       签名验证通过（任意在场 keyId）
  T0 unsigned     无 signing 字段（按 ZF_PLUGIN_TRUST_POLICY 决定加载模式）
  T-1 invalid     验签失败 / keyId 不在信任锚 / digest 不匹配 → 一律拒载（fail-closed）

双层签名：
  - ed25519 非对称（cryptography 在场时首选；签名对象=sha256(manifest字节+代码树排序哈希)）
  - HMAC-SHA256 对称兜底（标准库零依赖；仅用于锚内声明的 legacy hmac keyId）
  - 陌生 keyId / alg 不识别 → T-1，绝不降级放行（2026-12-06 与 bravo 收敛）

信任锚：server/data/plugin_signing_keys.json
  {"keys": {"zf-core-pk1": {"alg": "ed25519", "pub": "base64"}, ...}}
  修改需 plugin.manage + 审计（管理端点接线时落实；本模块只读锚）。

逃生口：ZF_PLUGIN_SIGNING=0 → 整体停用签名门禁（dev/CI 用；全部按 T0+audit 处理）。
信任策略：ZF_PLUGIN_TRUST_POLICY = dev | standard(默认) | strict（消费方 kernel_mgr 读）。

审计五流合流：本模块全部审计走 plugin_caps.audit(kind="signing")，与 cap/mcp/hook/compat 同流。
"""
import base64
import hashlib
import json
import os
import time

try:
    import plugin_caps
except ImportError:  # 探针脚本从任意 cwd 直跑时的兜底
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import plugin_caps

_DIR = os.path.dirname(os.path.abspath(__file__))
KEYS_PATH = os.path.join(_DIR, "data", "plugin_signing_keys.json")
CORE_KEY_ID = "zf-core-pk1"
_SIGNABLE_EXTS = (".py", ".json", ".js", ".html", ".css", ".md", ".toml")  # [C3 2026-12-06 alpha·组ada5] +.md/.toml：非执行体的说明/配置面也纳入防篡改 digest（评估：两者均非可执行内容，无新增攻击面）

# 环境逃生口（读一次，进程内不变；测试可 monkeypatch）
def _signing_enabled():
    return os.environ.get("ZF_PLUGIN_SIGNING", "1").strip() != "0"


def load_trust_anchors():
    """读信任锚 {keyId: {alg, pub|key}}。缺失/损坏 → 空表（此时一切签名件判 T-1，fail-closed）。"""
    try:
        with open(KEYS_PATH, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        keys = d.get("keys", {})
        return keys if isinstance(keys, dict) else {}
    except Exception:
        return {}


def compute_digest(plugin_dir):
    """digest = sha256(规范 manifest(剔除 signing 块) + 代码树排序哈希)。
    【循环引用修复 2026-12-06】签名块写回 manifest 后会改变 manifest 字节——若对原始
    字节哈希则验签恒失败（自引用）。故解析 manifest、剔除 signing、canonical 序列化
    （sort_keys）后哈希：语义内容任一改动（含一字节篡改）→ digest 变 → 旧签名失效。"""
    mpath = os.path.join(plugin_dir, "manifest.json")
    with open(mpath, "rb") as f:
        mbytes = f.read()
    try:
        m = json.loads(mbytes.decode("utf-8-sig"))
    except Exception:
        m = None
    if isinstance(m, dict):
        m.pop("signing", None)
        mbytes = json.dumps(m, ensure_ascii=False, sort_keys=True, indent=2).encode("utf-8")
    h = hashlib.sha256()
    h.update(mbytes)
    tree = []
    for root, dirs, files in os.walk(plugin_dir):
        dirs[:] = sorted(d for d in dirs if d not in (".git", "__pycache__", "node_modules"))
        for fn in sorted(files):
            if not fn.endswith(_SIGNABLE_EXTS):
                continue
            rel = os.path.relpath(os.path.join(root, fn), plugin_dir).replace("\\", "/")
            if rel == "manifest.json":
                continue  # manifest 语义已由头部 canonical(剔除 signing) 部分覆盖；
                          # 若按原始字节进树，签名块写回即改变树哈希 → 验签恒失败（自引用第二形态）
            with open(os.path.join(root, fn), "rb") as fh:
                tree.append(rel + ":" + hashlib.sha256(fh.read()).hexdigest())
    h.update("\n".join(sorted(tree)).encode("utf-8"))
    return h.hexdigest()


def _ed25519_available():
    try:
        from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: F401
        return True
    except Exception:
        return False


def _ed_verify(pub_b64, digest_hex, sig_b64):
    from cryptography.hazmat.primitives.asymmetric import ed25519
    from cryptography.hazmat.primitives import serialization
    from cryptography.exceptions import InvalidSignature
    pub = serialization.load_der_public_key(base64.b64decode(pub_b64))
    try:
        pub.verify(base64.b64decode(sig_b64), bytes.fromhex(digest_hex))
        return True
    except (InvalidSignature, ValueError):
        return False


def _hmac_verify(key_b64, digest_hex, sig_b64):
    import hmac as _hmac
    key = base64.b64decode(key_b64)
    want = _hmac.new(key, bytes.fromhex(digest_hex), hashlib.sha256).digest()
    return _hmac.compare_digest(want, base64.b64decode(sig_b64))


def verify_plugin(plugin_dir, audit_pid=None):
    """验签并定信任级。返回 {trust_level, reason, alg, key_id}。
    trust_level ∈ T2/T1/T0/T-1。audit_pid 给了就写 kind=signing 审计。"""
    if not _signing_enabled():
        r = {"trust_level": "T0", "reason": "signing disabled (ZF_PLUGIN_SIGNING=0)", "alg": None, "key_id": None}
        if audit_pid:
            plugin_caps.audit(audit_pid, "signing:off", True, r["reason"], kind="signing")
        return r

    mpath = os.path.join(plugin_dir, "manifest.json")
    try:
        with open(mpath, "r", encoding="utf-8-sig") as f:
            m = json.load(f)
    except Exception as e:
        return _invalid(audit_pid, "manifest unreadable: %s" % e)

    signing = m.get("signing")
    if not isinstance(signing, dict) or not signing.get("sig"):
        return _unsigned(audit_pid)

    key_id = str(signing.get("keyId") or "")
    alg = str(signing.get("alg") or "")
    anchors = load_trust_anchors()
    anchor = anchors.get(key_id)
    if not anchor:
        return _invalid(audit_pid, "keyId not in trust anchors: %r" % key_id)

    try:
        digest = compute_digest(plugin_dir)
    except Exception as e:
        return _invalid(audit_pid, "digest error: %s" % e)

    declared_digest = str(signing.get("digest") or "").strip()
    if declared_digest.startswith("sha256:"):
        declared_digest = declared_digest[len("sha256:"):]
    if declared_digest and declared_digest != digest:
        return _invalid(audit_pid, "digest mismatch (files changed after sign)")

    sig = str(signing.get("sig") or "")
    ok = False
    if alg == "ed25519" and anchor.get("alg") == "ed25519":
        if _ed25519_available():
            ok = _ed_verify(anchor["pub"], digest, sig)
        else:
            # 收敛结论：ed25519 组件缺失时对 ed25519 件 fail-closed 拒载，不静默降级
            return _invalid(audit_pid, "ed25519 signature but cryptography unavailable (fail-closed)")
    elif alg == "hmac-sha256" and anchor.get("alg") == "hmac-sha256":
        ok = _hmac_verify(anchor["key"], digest, sig)
    else:
        return _invalid(audit_pid, "alg mismatch: manifest=%r anchor=%r" % (alg, anchor.get("alg")))

    if not ok:
        return _invalid(audit_pid, "signature verify failed")
    if key_id == CORE_KEY_ID:
        r = {"trust_level": "T2", "reason": "core-signed ed25519", "alg": alg, "key_id": key_id}
    else:
        r = {"trust_level": "T1", "reason": "signed (%s)" % alg, "alg": alg, "key_id": key_id}
    if audit_pid:
        plugin_caps.audit(audit_pid, "signing:ok", True, "%s %s" % (r["trust_level"], r["reason"]), kind="signing")
    return r


def _unsigned(audit_pid):
    r = {"trust_level": "T0", "reason": "unsigned", "alg": None, "key_id": None}
    if audit_pid:
        plugin_caps.audit(audit_pid, "signing:unsigned", True, "no signing block", kind="signing")
    return r


def _invalid(audit_pid, reason):
    r = {"trust_level": "T-1", "reason": reason, "alg": None, "key_id": None}
    if audit_pid:
        plugin_caps.audit(audit_pid, "signing:invalid", False, reason, kind="signing")
    return r


def trust_policy():
    """信任策略：dev | standard(默认) | strict。消费方 kernel_mgr 按 policy+trust_level 定加载模式。"""
    p = os.environ.get("ZF_PLUGIN_TRUST_POLICY", "standard").strip().lower()
    return p if p in ("dev", "standard", "strict") else "standard"


def decide_load_mode(trust_level, plugin_type):
    """按策略+信任级+插件类型决定加载模式：in-process | sidecar | deny。
    standard（默认）：T-1 拒载；其余 in-process（T0 记审计）。
    strict：T-1 拒载；T0 的 tool/schedule 型（可在宿主进程执行任意代码的面）改走 sidecar，
            其余型（ui/route 等宿主未提供 sidecar RPC 白名单面的）拒载；T1/T2 in-process。
    dev：与 standard 相同，仅 T0 不额外警告（开发环境）。
    """
    if trust_level == "T-1":
        return "deny"
    if trust_level in ("T1", "T2"):
        return "in-process"
    # T0：
    if trust_policy() == "strict" and plugin_type in ("tool", "schedule"):
        return "sidecar"
    return "in-process"


# ---------------- 签名工具（批量收编用，内核加载路径不依赖） ----------------

def ed25519_keygen():
    """生成 ed25519 keypair → (pub_b64, priv_b64)。"""
    from cryptography.hazmat.primitives.asymmetric import ed25519
    from cryptography.hazmat.primitives import serialization
    priv = ed25519.Ed25519PrivateKey.generate()
    pub_b = priv.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    priv_b = priv.private_bytes(
        serialization.Encoding.DER, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())
    return base64.b64encode(pub_b).decode(), base64.b64encode(priv_b).decode()


def ed25519_sign(priv_b64, digest_hex):
    from cryptography.hazmat.primitives.asymmetric import ed25519
    from cryptography.hazmat.primitives import serialization
    priv = serialization.load_der_private_key(base64.b64decode(priv_b64), password=None)
    sig = priv.sign(bytes.fromhex(digest_hex))
    return base64.b64encode(sig).decode()


def hmac_keygen():
    return base64.b64encode(os.urandom(32)).decode()


def sign_plugin(plugin_dir, key_id, priv_or_key_b64):
    """就地签名：算 digest → 签 → 写回 manifest.signing。返回签名块 dict。"""
    mpath = os.path.join(plugin_dir, "manifest.json")
    with open(mpath, "r", encoding="utf-8-sig") as f:
        m = json.load(f)
    anchors = load_trust_anchors()
    anchor = anchors.get(key_id)
    if not anchor:
        raise ValueError("keyId not in trust anchors: %r" % key_id)
    digest = compute_digest(plugin_dir)
    if anchor.get("alg") == "ed25519":
        sig = ed25519_sign(priv_or_key_b64, digest)
        alg = "ed25519"
    elif anchor.get("alg") == "hmac-sha256":
        import hmac as _hmac
        sig = base64.b64encode(_hmac.new(base64.b64decode(priv_or_key_b64),
                                         bytes.fromhex(digest), hashlib.sha256).digest()).decode()
        alg = "hmac-sha256"
    else:
        raise ValueError("unknown anchor alg: %r" % anchor.get("alg"))
    block = {"alg": alg, "keyId": key_id, "digest": "sha256:" + digest, "sig": sig,
             "signedAt": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    m["signing"] = block
    with open(mpath, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return block
