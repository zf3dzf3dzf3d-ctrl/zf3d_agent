# -*- coding: utf-8 -*-
"""market_sign.py —— 市场包 ed25519 签名与验证 + 审核流状态机。

对标：Chrome Web Store（安装时验签）、Sigstore（公钥指纹绑定）、crates.io（审核状态机）。
存储：private/market/（HTTP 不可直读）。
CLI：keygen / sign <dir> <priv.pem> / verify <dir>
"""
import base64
import hashlib
import io
import json
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_SIG_DB = os.path.join(_ROOT, 'private', 'market', 'market_signings.json')
_CFG_PATH = os.path.join(_ROOT, 'private', 'market', 'market_governance.json')
_FILE_SKIP = {'manifest.json'}
_WALK_SKIP = {'.git', '__pycache__'}


def _ed25519():
    from cryptography.hazmat.primitives.asymmetric import ed25519 as _ed
    from cryptography.hazmat.primitives import serialization as _ser
    return _ed, _ser


def keygen(out_dir=None):
    """生成发布者 Ed25519 密钥对。"""
    ed, ser = _ed25519()
    key = ed.Ed25519PrivateKey.generate()
    priv = key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
    pub = key.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    out_dir = out_dir or os.path.join(_ROOT, 'private', 'market', 'keys')
    os.makedirs(out_dir, exist_ok=True)
    name = 'publisher_' + time.strftime('%Y%m%d_%H%M%S')
    priv_path = os.path.join(out_dir, name + '_priv.pem')
    pub_path = os.path.join(out_dir, name + '_pub.hex')
    with io.open(priv_path, 'wb') as f:
        f.write(priv)
    with io.open(pub_path, 'w', encoding='utf-8') as f:
        f.write(pub.hex() + '\n')
    return {'pub_hex': pub.hex(), 'priv_path': priv_path, 'pub_path': pub_path}


def manifest_hash(root):
    """包目录载荷清单哈希：全部文件（跳过 manifest/.git/__pycache__）sha256 排序清单的 sha256。"""
    h = hashlib.sha256()
    entries = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in _WALK_SKIP]
        for fn in filenames:
            if fn in _FILE_SKIP:
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, root).replace('\\', '/')
            with io.open(full, 'rb') as f:
                digest = hashlib.sha256(f.read()).hexdigest()
            entries.append('%s  %s' % (digest, rel))
    for line in sorted(entries):
        h.update(line.encode('utf-8'))
    return h.hexdigest()


def sign_package(root, priv_path):
    """签名包目录并落记录。"""
    ed, ser = _ed25519()
    from cryptography.hazmat.primitives import serialization as ser2
    pem_key = ser2.load_pem_private_key(io.open(priv_path, 'rb').read(), password=None)
    raw = pem_key.private_bytes(ser2.Encoding.Raw, ser2.PrivateFormat.Raw, ser2.NoEncryption())
    key = ed.Ed25519PrivateKey.from_private_bytes(raw)
    payload = manifest_hash(root)
    sig = key.sign(payload.encode('utf-8'))
    pub = key.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    rec = {
        'id': os.path.basename(os.path.abspath(root)),
        'algorithm': 'ed25519',
        'payload_sha256': payload,
        'signature_b64': base64.b64encode(sig).decode('ascii'),
        'pub_hex': pub.hex(),
        'signed_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
    }
    st = _load_db()
    st[rec['id']] = dict(st.get(rec['id']) or {}, **rec)
    _save_db(st)
    return rec


def verify_package(root, trusted_pub_hex_list=None):
    """验证包目录：载荷一致 + ed25519 验签 + 发布者信任（可选）。"""
    pid = os.path.basename(os.path.abspath(root))
    payload = manifest_hash(root)
    rec = _load_db().get(pid)
    if not rec:
        return {'ok': False, 'reason': 'unsigned'}
    if rec.get('payload_sha256') != payload:
        return {'ok': False, 'reason': 'payload-hash-mismatch',
                'detail': '包内容与签名时不一致（被篡改或再打包）'}
    if trusted_pub_hex_list and rec.get('pub_hex') not in trusted_pub_hex_list:
        return {'ok': False, 'reason': 'publisher-not-trusted'}
    ed, _s = _ed25519()
    try:
        key = ed.Ed25519PublicKey.from_public_bytes(bytes.fromhex(rec['pub_hex']))
        key.verify(base64.b64decode(rec['signature_b64']), payload.encode('utf-8'))
    except Exception as e:
        return {'ok': False, 'reason': 'bad-signature', 'detail': str(e)[:200]}
    return {'ok': True, 'rec': {'algorithm': rec['algorithm'], 'signed_at': rec.get('signed_at'),
                                'pub_hex': rec['pub_hex'][:16] + '...'}}


def main(argv):
    if len(argv) >= 1 and argv[0] == 'keygen':
        print(json.dumps(keygen(), ensure_ascii=False, indent=1))
        return 0
    if len(argv) >= 3 and argv[0] == 'sign':
        print(json.dumps(sign_package(argv[1], argv[2]), ensure_ascii=False, indent=1))
        return 0
    if len(argv) >= 2 and argv[0] == 'verify':
        r = verify_package(argv[1])
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0 if r.get('ok') else 2
    print('用法: market_sign.py keygen | sign <dir> <priv.pem> | verify <dir>')
    return 1


# ---------------- 审核流状态机（crates.io moderation 对标） ----------------

VALID_STATES = ('pending', 'approved', 'published', 'rejected', 'auto_approved')
_VALID_TRANSITIONS = {
    'pending': ('approved', 'rejected'),
    'approved': ('published', 'rejected'),
    'auto_approved': ('published',),
    'published': (),
    'rejected': ('pending',),   # 允许重新提审
}


def _load_db():
    """读签名/审核库（不存在返回 {}）。"""
    try:
        with io.open(_SIG_DB, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def _save_db(st):
    os.makedirs(os.path.dirname(_SIG_DB), exist_ok=True)
    tmp = _SIG_DB + '.tmp'
    with io.open(tmp, 'w', encoding='utf-8') as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _SIG_DB)


def _cfg():
    try:
        with io.open(_CFG_PATH, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {'trusted_publishers': ['local']}


def _trusted_publishers():
    return _cfg().get('trusted_publishers') or ['local']


def review_submit(pid, version, submitter='local'):
    """提审：信任发布者 auto_approved，否则 pending。"""
    st = _load_db()
    item = st.setdefault(pid, {})
    item[version] = {
        'state': 'auto_approved' if submitter in _trusted_publishers() else 'pending',
        'submitted_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
        'submitter': submitter,
    }
    _save_db(st)
    return dict(item[version])


def review_decide(pid, version, decision):
    """审核决策（守门状态机，非法转移 ValueError）。decision: approved/published/rejected。"""
    st = _load_db()
    rec = (st.get(pid) or {}).get(version)
    if not rec:
        return {'ok': False, 'error': 'no submission'}
    cur = rec.get('state')
    if decision not in ('approved', 'published', 'rejected'):
        return {'ok': False, 'error': 'decision must be approved/published/rejected'}
    if decision not in _VALID_TRANSITIONS.get(cur, ()):
        return {'ok': False, 'error': 'illegal transition %s -> %s' % (cur, decision)}
    rec['state'] = decision
    rec['decided_at'] = time.strftime('%Y-%m-%dT%H:%M:%S')
    _save_db(st)
    return {'ok': True, 'state': decision}


def review_status(pid=None):
    """审核记录（区分签名记录：签名记录含 algorithm 键，审核记录值为 {version: {...}}）。"""
    st = _load_db()
    out = {}
    for k, v in st.items():
        if isinstance(v, dict) and 'algorithm' in v:
            continue  # 签名记录，非审核记录
        if isinstance(v, dict):
            out[k] = v
    if pid:
        return out.get(pid) or {}
    return out


def market_sign_status():
    """给 market.py 的治理状态汇总（签名记录数+审核分布）。"""
    st = _load_db()
    signings = sum(1 for v in st.values() if isinstance(v, dict) and 'algorithm' in v)
    review = {}
    for pid, vers in review_status().items():
        for ver, rec in vers.items():
            s = rec.get('state') if isinstance(rec, dict) else '?'
            review[s] = review.get(s, 0) + 1
    return {'signings': signings, 'review': review}


def _trusted_pub_hexes():
    """信任公钥清单：治理配置 trusted_keys + 本地生成的全部公钥文件。"""
    pubs = set(_cfg().get('trusted_keys') or [])
    try:
        keys_dir = os.path.join(_ROOT, 'private', 'market', 'keys')
        if os.path.isdir(keys_dir):
            for fn in os.listdir(keys_dir):
                if fn.endswith('_pub.hex'):
                    with io.open(os.path.join(keys_dir, fn), encoding='utf-8') as f:
                        h = f.read().strip().lower()
                    if len(h) == 64:
                        pubs.add(h)
    except Exception:
        pass
    return sorted(pubs)


def trust_publisher(pub_hex, revoke=False):
    """治理配置增删信任公钥（本地 keygen 产物自动在名单，此处管理外部发布者）。"""
    cfg = _cfg()
    keys = set(cfg.get('trusted_keys') or [])
    pub_hex = str(pub_hex).strip().lower()
    if revoke:
        keys.discard(pub_hex)
    else:
        if len(pub_hex) != 64:
            return {'ok': False, 'error': 'pub_hex 需 64 位 hex'}
        keys.add(pub_hex)
    cfg['trusted_keys'] = sorted(keys)
    os.makedirs(os.path.dirname(_CFG_PATH), exist_ok=True)
    tmp = _CFG_PATH + '.tmp'
    with io.open(tmp, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _CFG_PATH)
    return {'ok': True, 'trusted_keys': cfg['trusted_keys']}


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
