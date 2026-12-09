# -*- coding: utf-8 -*-
"""i密码 · 全局统一密码保险库（用户令 2026-12-03：强化密码、全局走这一个、一处防护）

真源目录: private/vault/  （仅此一处，所有密码/AK/凭证全存这里）
  ipassword.key   主密钥（Fernet key 经 Windows DPAPI 加密，绑定本机+当前Windows用户，换机/换用户即失效）
  ipassword.vault 全部条目密文（Fernet = AES128-CBC + HMAC-SHA256，文件泄露也只是密文）

三层防护（集中一处）:
  1. 目录层: private/ 下，HTTP 不可直读(404)、git 忽略(.gitignore /private/)
  2. 密文层: vault 文件是 Fernet 密文，无主密钥读不出任何明文
  3. 本机层: 主密钥经 DPAPI 加密，只在本机当前 Windows 用户下可解

AI 用法:
  python tools/i_password.py init                 # 首次初始化（幂等，已存在则跳过）
  python tools/i_password.py list                 # 列条目键名（永不显示密码）
  echo {"user":"u","password":"p"} | python tools/i_password.py set web/xxx   # 写入（stdin 传 JSON，避免密码进命令行）
  python tools/i_password.py get web/xxx          # 读出完整条目 JSON（AI 自动登录/调API用；对话正文不得回显密码）
  python tools/i_password.py del web/xxx          # 删除条目

供其他工具导入: from i_password import vault_get, vault_set, vault_list, vault_delete
已被接线: tools/i_server_alicloud.py load_ak() 第二优先级自动从 server/alicloud-ak 取 AK
密钥纪律: key/secret 永不写入对话正文与公开目录；新凭证一律 vault_set 归口此处。
"""
import json, os, sys, base64
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VAULT_DIR = os.path.join(ROOT, "private", "vault")
VAULT_PATH = os.path.join(VAULT_DIR, "ipassword.vault")
KEY_PATH = os.path.join(VAULT_DIR, "ipassword.key")


def _fernet():
    from cryptography.fernet import Fernet
    return Fernet(_load_key())


def _load_key():
    with open(KEY_PATH, "r", encoding="utf-8") as f:
        wrapper = json.load(f)
    blob = base64.b64decode(wrapper["blob"])
    if wrapper.get("dpapi"):
        import win32crypt
        _desc, raw = win32crypt.CryptUnprotectData(blob, None, None, None, 0)
        return raw
    return blob  # dpapi=false 为降级模式（不推荐，仅灾备用）


def _save_key_raw(raw):
    """生成/重写主密钥（DPAPI 加密落盘）"""
    import win32crypt
    blob = win32crypt.CryptProtectData(raw, "ipassword-master-key", None, None, None, 0)
    with open(KEY_PATH, "w", encoding="utf-8") as f:
        json.dump({"v": 1, "dpapi": True,
                   "blob": base64.b64encode(blob).decode()}, f)


def vault_init():
    """初始化保险库（幂等）：生成主密钥+空库。返回 True=新建，False=已存在跳过"""
    os.makedirs(VAULT_DIR, exist_ok=True)
    if os.path.exists(KEY_PATH):
        if not os.path.exists(VAULT_PATH):
            _save({})
        return False
    from cryptography.fernet import Fernet
    _save_key_raw(Fernet.generate_key())
    _save({})
    return True


def _load():
    if not os.path.exists(VAULT_PATH):
        return {}
    with open(VAULT_PATH, "rb") as f:
        data = _fernet().decrypt(f.read())
    return json.loads(data.decode("utf-8"))


def _save(d):
    token = _fernet().encrypt(json.dumps(d, ensure_ascii=False).encode("utf-8"))
    with open(VAULT_PATH, "wb") as f:
        f.write(token)


def vault_set(key, secret, meta=None):
    """写入/更新条目。key 形如 'server/alicloud-ak'；secret 为 dict 或字符串"""
    d = _load()
    d[key] = {
        "secret": secret if isinstance(secret, str) else json.dumps(secret, ensure_ascii=False),
        "meta": meta or {},
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    _save(d)
    return key


def vault_get(key):
    """读条目，返回 {secret, meta, updated} 或 None"""
    return _load().get(key)


def vault_list():
    return sorted(_load().keys())


def vault_delete(key):
    d = _load()
    if key in d:
        del d[key]
        _save(d)
        return True
    return False


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "init":
        print("VAULT_CREATED" if vault_init() else "VAULT_EXISTS")
    elif cmd == "list":
        ks = vault_list()
        print("\n".join(ks) if ks else "(empty)")
    elif cmd == "set" and len(sys.argv) > 2:
        payload = sys.stdin.read().strip()
        if not payload:
            print("ERR: stdin 需传 JSON（echo '{...}' | python tools/i_password.py set <key>）")
            sys.exit(2)
        vault_set(sys.argv[2], json.loads(payload))
        print("SAVED %s" % sys.argv[2])
    elif cmd == "get" and len(sys.argv) > 2:
        ent = vault_get(sys.argv[2])
        if not ent:
            print("NOT_FOUND %s" % sys.argv[2])
            sys.exit(3)
        print(json.dumps(ent, ensure_ascii=False))
    elif cmd == "del" and len(sys.argv) > 2:
        print("DELETED" if vault_delete(sys.argv[2]) else "NOT_FOUND")
    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
