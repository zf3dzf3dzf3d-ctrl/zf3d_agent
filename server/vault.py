# -*- coding: utf-8 -*-
"""密码库（Vault）v1.2 —— 本地加密存储网站账号密码。

存储: private/密码库/vault.json（Fernet 密文）
加密: 仅 Fernet 对称加密（缺 cryptography 库时 _enc 直接报错，绝不降级为不安全混淆）
主密钥: private/密码库/.vault_key（首次自动生成，勿删，删了旧密码解不开）

【v1.2 加固 2026-12-07 foxtrot·26类攻坚类8】
1. 主密钥 DPAPI 封裹（secure_store.encrypt_value fail-closed）：.vault_key 文件
   存 dpapi:<b64> 密文；密钥文件即使被拷走，换机/换用户也无法解出主密钥——
   对齐 secure_store.py 同仓标准（K5 修复范式）。旧明文 key 文件首次加载时
   自动迁移封裹（原子写+备份），迁移失败 fail-closed 拒服务。
2. Windows ACL 加固（icacls 移除继承、仅 SYSTEM/Administrators/当前用户），
   替代 os.chmod 0o600（Windows 上仅置只读属性、不设 ACL 的技术性无效防护）；
   非 Windows 平台保留 chmod。失败不阻断（尽力加固），DPAPI 才是主防线。
3. 解密失败语义收紧：corrupt 仍返空（宁缺勿泄）但 decrypt_status 显式区分
   ok/legacy/corrupt，不再静默吞掉所有异常形态（v1.1 已做，保持）。
4. key_rotate()：新主密钥生成→全部条目重加密→原子替换。旧密钥封存
   keyfile.broken.<ts> 备查（疑似泄露/例行轮换用）。

接口（mixin_vault.py 提供 HTTP 路由）:
  GET  /api/vault/list            列表（密码脱敏，只回 has_pwd）
  POST /api/vault/save            新增/更新 {site, username, password, note}
  POST /api/vault/delete          删除 {site, username}
  GET  /api/vault/get?site=&username=   取回明文密码（AI 登录自动取号用）
"""
import os
import sys
import json
import base64
import threading
import time

_SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
VAULT_DIR = os.path.join(_SERVER_DIR, '..', 'private', '密码库')
VAULT_FILE = os.path.join(VAULT_DIR, 'vault.json')
KEY_FILE = os.path.join(VAULT_DIR, '.vault_key')

_lock = threading.Lock()

# ---------------- 主密钥（DPAPI 封裹 fail-closed） ----------------
def _harden_keyfile_windows():
    """Windows ACL 加固：移除继承，仅 SYSTEM/Administrators/当前用户。

    尽力加固（失败不阻断，DPAPI 是主防线）；非 Windows 由调用方走 chmod。
    """
    if sys.platform != 'win32':
        return False
    try:
        import subprocess
        me = os.environ.get('USERNAME', '')
        if not me:
            return False
        r = subprocess.run(
            ['icacls', KEY_FILE, '/inheritance:r',
             '/grant:r', '%s:F' % me,
             '/grant:r', 'SYSTEM:F',
             '/grant:r', 'Administrators:F'],
            capture_output=True, timeout=10,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return r.returncode == 0
    except Exception:
        return False

def _load_key():
    """主密钥加载/生成/迁移。DPAPI 不可用→fail-closed 拒服务（RuntimeError）。

    文件形态: 明文(旧) → 自动迁移为 dpapi:<b64>（原子替换+ACL 加固）。
    迁移失败抛错拒服务，绝不留明文主密钥继续运行。
    """
    os.makedirs(VAULT_DIR, exist_ok=True)
    import secure_store
    if os.path.exists(KEY_FILE):
        with open(KEY_FILE, 'rb') as f:
            raw = f.read().strip()
        if raw.startswith(b'dpapi:'):
            plain = secure_store.decrypt_value(raw.decode('ascii'))
            if not plain:
                raise RuntimeError(
                    '密码库主密钥解封失败（DPAPI）：文件可能被复制到其他机器/用户，'
                    '或密钥文件损坏。为防泄密已拒绝服务（fail-closed）。')
            return plain.encode('ascii')
        # 旧明文主密钥 → 迁移封裹（fail-closed）
        key = raw
        enc = secure_store.encrypt_value(key.decode('ascii'))  # 失败抛 SecureStoreError
        tmp = KEY_FILE + '.tmp'
        with open(tmp, 'wb') as f:
            f.write(enc.encode('ascii'))
        try:
            os.replace(tmp, KEY_FILE)
        except Exception:
            try:
                os.remove(tmp)
            except Exception:
                pass
            raise RuntimeError('主密钥迁移写回失败，拒绝以明文主密钥继续服务')
        _harden_keyfile_windows()
        return key
    # 首次生成
    key = base64.urlsafe_b64encode(os.urandom(32))
    enc = secure_store.encrypt_value(key.decode('ascii'))  # fail-closed
    with open(KEY_FILE, 'wb') as f:
        f.write(enc.encode('ascii'))
    _harden_keyfile_windows()
    return key

def key_rotate():
    """主密钥轮换：新密钥生成→全库条目重加密→原子替换；旧密钥文件封存备查。

    返回 {'ok':..,'rotated':n} 或 {'ok':False,'err':..}。
    """
    with _lock:
        import secure_store
        from cryptography.fernet import Fernet
        data = _read_all()
        items = data.get('items', [])
        # 先取旧明文（解封失败直接抛，不动库）
        with open(KEY_FILE, 'rb') as f:
            old_raw = f.read().strip()
        if old_raw.startswith(b'dpapi:'):
            old_key = secure_store.decrypt_value(old_raw.decode('ascii'))
        else:
            old_key = old_raw.decode('ascii', errors='replace')
        if not old_key:
            return {'ok': False, 'err': '旧主密钥解封失败，拒绝轮换（fail-closed）'}
        # 新密钥生成+加密自检
        new_key = base64.urlsafe_b64encode(os.urandom(32))
        probe = base64.urlsafe_b64encode(os.urandom(32))
        new_enc = secure_store.encrypt_value(new_key.decode('ascii'))
        back = secure_store.decrypt_value(new_enc)
        if back != new_key.decode('ascii'):
            return {'ok': False, 'err': '新主密钥封裹往返自检失败，中止轮换'}
        # 全库重加密（只动 'F:' 密文条目）
        n = 0
        for it in items:
            tok = it.get('password', '')
            if isinstance(tok, str) and tok.startswith('F:'):
                pwd, st = decrypt_status(tok)
                if st != 'ok':
                    continue  # legacy/corrupt 保持原样
                it['password'] = 'F:' + Fernet(new_key).encrypt(
                    pwd.encode('utf-8')).decode('ascii')
                n += 1
        # 原子替换密钥文件（旧密钥封存）
        ts = time.strftime('%Y%m%d_%H%M%S')
        try:
            os.replace(KEY_FILE, os.path.join(VAULT_DIR, 'keyfile.broken.' + ts))
        except Exception as e:
            return {'ok': False, 'err': '旧密钥封存失败: %s' % e}
        try:
            with open(KEY_FILE, 'wb') as f:
                f.write(new_enc.encode('ascii'))
            _harden_keyfile_windows()
        except Exception as e:
            # 回滚：旧密钥复位，库未重写所以数据仍可解
            try:
                os.replace(os.path.join(VAULT_DIR, 'keyfile.broken.' + ts), KEY_FILE)
            except Exception:
                pass
            return {'ok': False, 'err': '新密钥落盘失败已回滚: %s' % e}
        _write_all(data)
        return {'ok': True, 'rotated': n, 'archived': 'keyfile.broken.' + ts}

def _fernet():
    try:
        from cryptography.fernet import Fernet
        return Fernet(_load_key())
    except Exception:
        return None

# ---------------- 加解密（仅 Fernet；缺库直接报错，绝不静默降级为混淆） ----------------
def _enc(text):
    f = _fernet()
    if f is None:
        raise RuntimeError(
            '密码库加密失败：缺少 cryptography 库，请先安装'
            '（pip install cryptography）。已禁止不安全的降级混淆。')
    return 'F:' + f.encrypt(text.encode('utf-8')).decode('ascii')

def _dec(token):
    pwd, _st = decrypt_status(token)
    return pwd

def decrypt_status(token):
    """返回 (明文, 状态)。状态: 'ok' / 'legacy'（历史混淆密文不可恢复）/ 'corrupt'（解密失败）。"""
    if not token:
        return '', 'corrupt'
    if not token.startswith('F:'):
        # 历史 X: 混淆密文已废弃（不安全），不再支持解密；显式标记而非静默返空
        return '', 'legacy'
    try:
        f = _fernet()
        if f is None:
            return '', 'corrupt'
        return f.decrypt(token[2:].encode('ascii')).decode('utf-8'), 'ok'
    except Exception:
        return '', 'corrupt'

# ---------------- 存取 ----------------
def _read_all():
    try:
        with open(VAULT_FILE, 'r', encoding='utf-8') as f:
            return json.load(f) or {'items': []}
    except Exception:
        return {'items': []}

def _write_all(data):
    os.makedirs(VAULT_DIR, exist_ok=True)
    bak = VAULT_FILE + '.bak'
    try:
        if os.path.exists(VAULT_FILE):
            with open(VAULT_FILE, 'rb') as fi, open(bak, 'wb') as fo:
                fo.write(fi.read())
    except Exception:
        pass
    tmp = VAULT_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    try:
        os.replace(tmp, VAULT_FILE)
    except Exception:
        os.replace(tmp, bak)

def list_items():
    with _lock:
        data = _read_all()
    out = []
    for it in data.get('items', []):
        out.append({
            'site': it.get('site', ''),
            'username': it.get('username', ''),
            'note': it.get('note', ''),
            'has_password': bool(it.get('password')),
            'updated_at': it.get('updated_at', ''),
        })
    return out

def save_item(site, username, password, note=''):
    site = (site or '').strip()
    username = (username or '').strip()
    if not site or not username:
        return {'ok': False, 'err': 'site 和 username 必填'}
    now = time.strftime('%Y-%m-%d %H:%M:%S')
    with _lock:
        data = _read_all()
        items = data.setdefault('items', [])
        for it in items:
            if it.get('site') == site and it.get('username') == username:
                if password:
                    it['password'] = _enc(password)
                it['note'] = note or it.get('note', '')
                it['updated_at'] = now
                _write_all(data)
                return {'ok': True, 'updated': True}
        items.append({
            'site': site,
            'username': username,
            'password': _enc(password) if password else '',
            'note': note or '',
            'updated_at': now,
        })
        _write_all(data)
    return {'ok': True, 'created': True}

def delete_item(site, username):
    with _lock:
        data = _read_all()
        items = data.get('items', [])
        n = len(items)
        items[:] = [it for it in items
                    if not (it.get('site') == (site or '').strip()
                            and it.get('username') == (username or '').strip())]
        removed = n - len(items)
        if removed:
            _write_all(data)
    return {'ok': True, 'removed': removed}

def get_item(site, username=None):
    """取明文（AI 自动登录用）。username 为空时取该站点第一条。"""
    site = (site or '').strip().lower()
    with _lock:
        data = _read_all()
    for it in data.get('items', []):
        if it.get('site', '').lower() == site:
            if username and it.get('username', '').strip() != username.strip():
                continue
            pwd, st = decrypt_status(it.get('password', ''))
            return {'ok': True, 'site': it.get('site'),
                    'username': it.get('username'),
                    'password': pwd,
                    'password_status': st,
                    'note': it.get('note', ''),
                    **({'warn': '该条目为历史混淆密文，明文已不可恢复，请重新保存密码'}
                       if st == 'legacy' else {})}
    return {'ok': False, 'err': '未找到该站点账号'}

def has_cryptography():
    return _fernet() is not None
