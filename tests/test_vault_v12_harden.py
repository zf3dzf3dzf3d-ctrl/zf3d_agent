# -*- coding: utf-8 -*-
"""vault v1.2 加固回归（foxtrot·26类攻坚类8）
四防线: ①主密钥 DPAPI 封裹 fail-closed ②Windows ACL 加固 ③key_rotate 全库重加密 ④存取回归
全程用 tmp 隔离目录, 绝不触碰真实 private/密码库。
"""
import os
import sys
import io
import json
import base64
import shutil
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server'))
import vault  # noqa: E402
import secure_store  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=''):
    if cond:
        PASS.append(name)
        print('PASS %s' % name)
    else:
        FAIL.append(name)
        print('FAIL %s | %s' % (name, detail))


def fresh_vault():
    d = tempfile.mkdtemp(prefix='zf_vault_t_')
    vault.VAULT_DIR = d
    vault.VAULT_FILE = os.path.join(d, 'vault.json')
    vault.KEY_FILE = os.path.join(d, '.vault_key')
    return d


def write_keyfile(raw_bytes):
    with open(vault.KEY_FILE, 'wb') as f:
        f.write(raw_bytes)


def seed_item(site, token, uname='u1'):
    with vault._lock:
        data = vault._read_all()
        data.setdefault('items', []).append(
            {'site': site, 'username': uname, 'password': token,
             'note': '', 'updated_at': 't'})
        vault._write_all(data)


def main():
    from cryptography.fernet import Fernet

    # ---- A. 主密钥 DPAPI 封裹 ----
    d = fresh_vault()
    try:
        k1 = vault._load_key()
        with open(vault.KEY_FILE, 'rb') as f:
            raw = f.read().strip()
        check('A1 新库主密钥文件为 dpapi 封裹(非明文)',
              raw.startswith(b'dpapi:'), 'raw[:16]=%r' % raw[:16])
        back = secure_store.decrypt_value(raw.decode('ascii'))
        check('A2 封裹往返一致(能解回原 key)', back == k1.decode('ascii'))
        k2 = vault._load_key()
        check('A3 二次加载稳定(同一 key)', k2 == k1)
    except Exception as e:
        check('A1-A3 DPAPI 封裹链路', False, repr(e))

    # A4 旧明文 key 自动迁移
    d = fresh_vault()
    try:
        legacy_key = base64.urlsafe_b64encode(os.urandom(32))
        write_keyfile(legacy_key)
        got = vault._load_key()
        with open(vault.KEY_FILE, 'rb') as f:
            raw = f.read().strip()
        check('A4 旧明文 key 自动迁移为 dpapi 封裹且 key 不变',
              raw.startswith(b'dpapi:') and got == legacy_key,
              'raw[:12]=%r match=%s' % (raw[:12], got == legacy_key))
    except Exception as e:
        check('A4 旧明文迁移', False, repr(e))

    # A5 损坏/换机场景 fail-closed（中段篡改: DPAPI 尾部 4 字符为描述区可选数据
    # 不强制进 MAC，尾部篡改随机性成功——tmp/foxtrot_dpapi_tamper_probe.py 实测
    # 4 密钥 case3 尾部篡改解密成功 key_equal=True；中段篡改 4/4 全拒。故取中段。）
    d = fresh_vault()
    try:
        k = vault._load_key()
        good = open(vault.KEY_FILE, 'rb').read().strip().decode('ascii')
        n = len(good)
        mid = n // 2
        seg = good[mid:mid + 4]
        pad = 'AAAA' if seg != 'AAAA' else 'BBBB'
        bad = good[:mid] + pad + good[mid + 4:]
        write_keyfile(bad.encode('ascii'))
        try:
            vault._load_key()
            check('A5 篡改密文 fail-closed 拒服务', False, '未抛异常')
        except RuntimeError:
            check('A5 篡改密文 fail-closed 拒服务', True)
        except Exception as e:
            check('A5 篡改密文 fail-closed 拒服务', False, '异常类型=%r' % e)
    except Exception as e:
        check('A5 篡改密文 fail-closed 拒服务', False, repr(e))

    # ---- B. Windows ACL 加固 ----
    d = fresh_vault()
    try:
        vault._load_key()
        hardened = vault._harden_keyfile_windows()
        # 本机 Windows 应 True；尽力加固语义, 非 Windows/无 USERNAME 环境 False 可接受
        is_win = sys.platform == 'win32' and os.environ.get('USERNAME')
        check('B1 keyfile ACL 加固执行结果', (hardened is True) if is_win else (hardened in (True, False)),
              'hardened=%r win=%s' % (hardened, is_win))
    except Exception as e:
        check('B1 keyfile ACL 加固执行结果', False, repr(e))

    # ---- C. key_rotate ----
    d = fresh_vault()
    try:
        old_key = vault._load_key()
        # 造库: 2 条 F 密文 + 1 条 legacy + 1 条 corrupt
        seed_item('a.com', 'F:' + Fernet(old_key).encrypt(b'pw-a').decode('ascii'))
        seed_item('b.com', 'F:' + Fernet(old_key).encrypt(b'pw-b').decode('ascii'), 'u2')
        seed_item('legacy.com', 'X:oldstyle')
        seed_item('bad.com', 'F:deadbeef-not-valid')
        r = vault.key_rotate()
        check('C1 rotate 成功且只重加密有效密文',
              r.get('ok') and r.get('rotated') == 2, 'r=%r' % r)
        new_key = vault._load_key()
        check('C2 rotate 后主密钥已更换', new_key != old_key)
        # 数据完整: 两条可解, legacy/corrupt 原样
        data = vault._read_all()
        bys = {it['site']: it for it in data['items']}
        pa = Fernet(new_key).decrypt(bys['a.com']['password'][2:])
        pb = Fernet(new_key).decrypt(bys['b.com']['password'][2:])
        check('C3 重加密后数据完整可解', pa == b'pw-a' and pb == b'pw-b')
        check('C4 legacy/corrupt 条目保持原样未被破坏',
              bys['legacy.com']['password'] == 'X:oldstyle'
              and bys['bad.com']['password'] == 'F:deadbeef-not-valid')
        archived = [f for f in os.listdir(d) if f.startswith('keyfile.broken.')]
        check('C5 旧密钥封存 keyfile.broken.* 在位', len(archived) == 1,
              'list=%r' % archived)
    except Exception as e:
        check('C1-C5 key_rotate 链路', False, repr(e))

    # C6 DPAPI 解封失败时 rotate 拒绝(fail-closed)
    d = fresh_vault()
    try:
        vault._load_key()
        orig = secure_store.decrypt_value
        secure_store.decrypt_value = lambda v: ''
        try:
            r = vault.key_rotate()
            ok = (not r.get('ok')) and ('拒绝' in (r.get('err') or ''))
        finally:
            secure_store.decrypt_value = orig
        check('C6 解封失败 rotate 拒绝(fail-closed)', ok, 'r=%r' % r)
    except Exception as e:
        check('C6 解封失败 rotate 拒绝(fail-closed)', False, repr(e))

    # ---- D. 存取回归 ----
    d = fresh_vault()
    try:
        vault._load_key()
        r1 = vault.save_item('test.com', 'alice', 's3cret', 'note1')
        g1 = vault.get_item('test.com', 'alice')
        check('D1 save/get 往返明文一致',
              r1.get('ok') and g1.get('ok') and g1.get('password') == 's3cret'
              and g1.get('password_status') == 'ok')
        seed_item('old.com', 'X:legacy-token')
        g2 = vault.get_item('old.com')
        check('D2 legacy 条目显式标记+warn',
              g2.get('ok') and g2.get('password_status') == 'legacy'
              and bool(g2.get('warn')))
        lst = vault.list_items()
        check('D3 list 脱敏(无 password 字段)',
              all('password' not in it for it in lst) and len(lst) == 2)
        r3 = vault.delete_item('test.com', 'alice')
        check('D4 delete 生效', r3.get('removed') == 1
              and not vault.get_item('test.com', 'alice').get('ok'))
    except Exception as e:
        check('D1-D4 存取回归', False, repr(e))

    print('===== vault v1.2 加固回归: %d PASS / %d FAIL =====' % (len(PASS), len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == '__main__':
    sys.exit(main())
