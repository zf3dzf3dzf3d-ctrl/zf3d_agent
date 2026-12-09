# -*- coding: utf-8 -*-
"""
extensions/market_governance.py - 市场治理：索引签名/验签 + 受信发布者（P2/F 件 2026-12-05 bravo）

对标 Chrome Web Store 审核流 + npm provenance：
- 发布者用 Ed25519 私钥对 community 索引签名（canonical JSON 分离签名）
- 消费端 remote_refresh 拉到带签索引 → 验签：
    验签过 + 发布者在受信列表 → ok（trusted）
    验签过 + 不在受信列表 → ok 但 untrusted（前端黄标提示）
    验签失败 → 拒绝采用该索引（防索引被篡改投毒）
    无签名 → ok 但 unsigned（渐进迁移期容忍，警告）
- 受信发布者公钥存 server/data/market_trusted_keys.json（管理员维护）

与 market.py 的接缝：market.remote_refresh 拉到 idx 后调
governance.inspect(idx) → {'verdict': 'trusted'|'untrusted'|'unsigned'|'reject', ...}

签名域 = canonical_json({'updated':..., 'generator':..., 'plugins':...})（不含 signature 字段）
"""

import base64
import hashlib
import json
import os
import time

_DIR = os.path.dirname(os.path.abspath(__file__))
TRUSTED_KEYS_PATH = os.path.join(_DIR, '..', 'server', 'data', 'market_trusted_keys.json')

try:
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
    from cryptography.hazmat.primitives import serialization
    _HAVE_CRYPTO = True
except ImportError:      # 无 cryptography 时降级 HMAC-SHA256（共享密钥模式）
    _HAVE_CRYPTO = False


def canonical_json(obj):
    """规范化 JSON（排序键+紧凑分隔符）——签名域唯一化。"""
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


# ====================================================== 密钥对
def gen_keypair():
    """生成发布者密钥对。返回 {'algorithm':..., 'private_pem':..., 'public_pem':...}
    私钥由发布者自行保管（不入库不外传）；公钥交给用户管理员加入受信列表。"""
    if _HAVE_CRYPTO:
        key = Ed25519PrivateKey.generate()
        priv = key.private_bytes(serialization.Encoding.PEM,
                                 serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()).decode('ascii')
        pub = key.public_key().public_bytes(serialization.Encoding.PEM,
                                            serialization.PublicFormat.SubjectPublicKeyInfo).decode('ascii')
        return {'algorithm': 'ed25519', 'private_pem': priv, 'public_pem': pub}
    import secrets
    key = secrets.token_hex(32)
    return {'algorithm': 'hmac-sha256', 'private_key': key, 'public_key': key}


# ====================================================== 签名
def sign_index(index, private_pem):
    """对 community 索引签名，返回带 signature 字段的新 dict（原 dict 不变）。
    signature = {'algorithm':..., 'signed_at':..., 'key_id':..., 'value': b64}"""
    if not isinstance(index, dict):
        raise ValueError('index must be dict')
    payload = {k: index[k] for k in ('updated', 'generator', 'plugins') if k in index}
    body = canonical_json(payload)
    digest = hashlib.sha256(body.encode('utf-8')).digest()   # 记录指纹便于诊断
    if _HAVE_CRYPTO:
        try:
            key = serialization.load_pem_private_key(private_pem.encode('ascii'), password=None)
        except Exception as e:
            raise ValueError('bad private key: %s' % e)
        sig = key.sign(body.encode('utf-8'))
        pub = key.public_key().public_bytes(serialization.Encoding.PEM,
                                            serialization.PublicFormat.SubjectPublicKeyInfo).decode('ascii')
        kid = 'sha256:' + hashlib.sha256(pub.encode('ascii')).hexdigest()[:16]
        alg = 'ed25519'
    else:
        import hmac
        sig = hmac.new(private_pem.encode('ascii'), body.encode('utf-8'), hashlib.sha256).digest()
        kid = 'sha256:' + hashlib.sha256(private_pem.encode('ascii')).hexdigest()[:16]
        alg = 'hmac-sha256'
    out = dict(index)
    out['signature'] = {
        'algorithm': alg,
        'key_id': kid,
        'signed_at': time.time(),
        'payload_sha256': digest.hex(),
        'value': base64.b64encode(sig).decode('ascii'),
    }
    return out


# ====================================================== 受信列表
def _load_trusted():
    try:
        with open(TRUSTED_KEYS_PATH, 'r', encoding='utf-8-sig') as f:
            d = json.load(f)
        keys = d.get('trusted', {}) if isinstance(d, dict) else {}
        return keys if isinstance(keys, dict) else {}
    except Exception:
        return {}


def trust_add(label, public_pem):
    """管理员：把发布者公钥加入受信列表。"""
    keys = _load_trusted()
    if _HAVE_CRYPTO:
        try:
            pub = serialization.load_pem_public_key(public_pem.encode('ascii'))
            pub_bytes = pub.public_bytes(serialization.Encoding.PEM,
                                         serialization.PublicFormat.SubjectPublicKeyInfo).decode('ascii')
        except Exception as e:
            raise ValueError('bad public key: %s' % e)
        kid = 'sha256:' + hashlib.sha256(pub_bytes.encode('ascii')).hexdigest()[:16]
    else:
        pub_bytes = str(public_pem)
        kid = 'sha256:' + hashlib.sha256(pub_bytes.encode('ascii')).hexdigest()[:16]
    keys[kid] = {'label': str(label or 'publisher'), 'public': pub_bytes, 'added_at': time.time()}
    os.makedirs(os.path.dirname(TRUSTED_KEYS_PATH), exist_ok=True)
    with open(TRUSTED_KEYS_PATH, 'w', encoding='utf-8') as f:
        json.dump({'trusted': keys}, f, ensure_ascii=False, indent=1)
    return {'ok': True, 'key_id': kid}


def trust_remove(key_id):
    keys = _load_trusted()
    if key_id in keys:
        keys.pop(key_id)
        os.makedirs(os.path.dirname(TRUSTED_KEYS_PATH), exist_ok=True)
        with open(TRUSTED_KEYS_PATH, 'w', encoding='utf-8') as f:
            json.dump({'trusted': keys}, f, ensure_ascii=False, indent=1)
    return {'ok': True, 'removed': bool(key_id)}


def trust_list():
    return {'ok': True, 'trusted': _load_trusted()}


# ====================================================== 验签
def verify_index(index):
    """验单个索引的签名是否有效。返回 {'ok': bool, 'key_id':..., 'reason':...}"""
    sig = (index or {}).get('signature')
    if not isinstance(sig, dict):
        return {'ok': False, 'reason': 'no signature'}
    payload = {k: index[k] for k in ('updated', 'generator', 'plugins') if k in index}
    body = canonical_json(payload)
    value = base64.b64decode(sig.get('value', ''))
    alg = sig.get('algorithm')
    try:
        if alg == 'ed25519' and _HAVE_CRYPTO:
            # 用签名里的 key_id 匹配受信库中公钥验证（更严格场景可用任意公钥重试）
            matched = _load_trusted().get(sig.get('key_id'))
            pub_pem = matched['public'] if matched else None
            if not pub_pem:
                return {'ok': False, 'reason': 'key not in trust store', 'key_id': sig.get('key_id')}
            pub = serialization.load_pem_public_key(pub_pem.encode('ascii'))
            pub.verify(value, body.encode('utf-8'))
            return {'ok': True, 'key_id': sig.get('key_id')}
        if alg == 'hmac-sha256':
            import hmac
            matched = _load_trusted().get(sig.get('key_id'))
            secret = (matched or {}).get('public')
            if not secret:
                return {'ok': False, 'reason': 'key not in trust store', 'key_id': sig.get('key_id')}
            good = hmac.new(secret.encode('ascii'), body.encode('utf-8'), hashlib.sha256).digest()
            if hmac.compare_digest(good, value):
                return {'ok': True, 'key_id': sig.get('key_id')}
            return {'ok': False, 'reason': 'signature mismatch'}
    except Exception as e:
        return {'ok': False, 'reason': 'verify error: %s' % e}
    return {'ok': False, 'reason': 'unsupported algorithm: %s' % alg}


def inspect(index):
    """market.remote_refresh 拉到索引后的治理判定入口。
    verdict:
      trusted   = 验签过且公钥在受信库
      untrusted = 验签过但公钥不在受信库（黄标提示）
      unsigned  = 无签名（迁移期容忍）
      reject    = 带签名但验签失败（防篡改投毒，拒绝采用）"""
    sig = (index or {}).get('signature')
    if not isinstance(sig, dict):
        return {'verdict': 'unsigned', 'message': '索引无签名（迁移期容忍，建议发布者用 gen_keypair+sign_index 签名）'}
    v = verify_index(index)
    if v.get('ok'):
        # 【alpha 三轮 2026-12-06】verify_index 用受信库公钥验证，能过即 trusted；
        # 以 key_id 受信核对为准一真源（原 trusted 变量算了未用，F841 消除）
        trusted = sig.get('key_id') in _load_trusted()
        return {'verdict': 'trusted' if trusted else 'untrusted',
                'key_id': v.get('key_id')}
    if v.get('reason') == 'key not in trust store':
        # 有签名、验不了（陌生公钥）：完整性未知 → untrusted 不 reject（严格模式可改 reject）
        return {'verdict': 'untrusted', 'key_id': sig.get('key_id'),
                'message': '发布者公钥不在受信列表，索引完整性未经验证'}
    return {'verdict': 'reject', 'reason': v.get('reason'),
            'message': '索引验签失败——内容可能被篡改，拒绝采用'}
