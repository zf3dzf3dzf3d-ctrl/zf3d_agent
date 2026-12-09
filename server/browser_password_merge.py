# -*- coding: utf-8 -*-
"""
🔑 密码库修复：把源 profile 的密码解密→用主 profile 密钥重加密→并入主 Login Data
解决「Login Data 拷过来但密码库显示为空」（密钥不配套）问题。只增不删、按 realm+username 去重。
"""
import os, json, sqlite3, tempfile, shutil, base64, ctypes
from ctypes import wintypes

from util_log import get_logger

log = get_logger('browser_password_merge')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN_PROF = os.path.join(ROOT, 'private', '浏览器数据', 'profiles', 'default')  # 2026-10-30: 与引擎 config data_dir 一致；旧 server/data/browser_profile 已归档
# 【fix3#59】原 SRC_PROF 与 MAIN_PROF 同值（源=目标：自并自=空操作，且临时副本读自身、
# 写回主库逻辑形同虚设）。真源=默认主档（外部导入档放到 profiles/import-src），
# 不存在时 merge() 显式报错提示，绝不静默自并。
SRC_PROF = os.path.join(ROOT, 'private', '浏览器数据', 'profiles', 'import-src')


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi(data):
    buf = ctypes.create_string_buffer(data, len(data))
    fin = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    fout = _DATA_BLOB()
    ok = ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(fin), None, None, None, None, 0, ctypes.byref(fout))
    if not ok:
        raise OSError('CryptUnprotectData failed')
    out = ctypes.string_at(fout.pbData, fout.cbData)
    ctypes.windll.kernel32.LocalFree(fout.pbData)
    return out


def _get_key(local_state_path):
    with open(local_state_path, 'r', encoding='utf-8') as f:
        ls = json.load(f)
    key_b64 = ls['os_crypt']['encrypted_key']
    key = base64.b64decode(key_b64)[5:]  # 去 DPAPI 前缀
    return _dpapi(key)


def _decrypt(blob, key):
    if blob[:3] in (b'v10', b'v11'):
        from Crypto.Cipher import AES
        nonce, ct = blob[3:15], blob[15:]
        pt = AES.new(key, AES.MODE_GCM, nonce=nonce).decrypt(ct)[:-16]
        return pt.decode('utf-8', 'replace')
    return _dpapi(blob).decode('utf-8', 'replace')


def _encrypt(plain, key):
    from Crypto.Cipher import AES
    nonce = os.urandom(12)
    cipher = AES.new(key, AES.MODE_GCM, nonce=nonce)
    ct, tag = cipher.encrypt_and_digest(plain.encode('utf-8'))
    return b'v10' + nonce + ct + tag


def _main_db_in_use(path):
    """【fix4 F-25 2026-12-05】在用检测：以独占方式（dwShareMode=0）试探打开主库——
    Chromium 打开 SQLite 时带共享位，独占打开会失败，以此判定"浏览器正持有该库"。
    原实现合并完成直接 shutil.copy2 盖掉在用库，可能损坏运行中的 Login Data。"""
    import ctypes as _ct
    GENERIC_WRITE = 0x40000000
    OPEN_EXISTING = 3
    FILE_ATTRIBUTE_NORMAL = 0x80
    try:
        h = _ct.windll.kernel32.CreateFileW(
            str(path), GENERIC_WRITE, 0, None, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, None)
    except Exception:
        return True  # 探测自身异常按"在用"处理（宁可拒并不可盖库）
    if h is None or h == -1 or h == _ct.c_void_p(-1).value:
        return True
    _ct.windll.kernel32.CloseHandle(h)
    return False


def merge():
    src_ld = os.path.join(SRC_PROF, 'Default', 'Login Data')
    main_ld = os.path.join(MAIN_PROF, 'Default', 'Login Data')
    assert os.path.isfile(src_ld), '源 Login Data 不存在'
    assert os.path.isfile(main_ld), '主 Login Data 不存在'
    if os.path.normcase(os.path.abspath(SRC_PROF)) == os.path.normcase(os.path.abspath(MAIN_PROF)):
        raise RuntimeError('源 profile 与主 profile 相同（fix3#59 防自并自）')
    src_key = _get_key(os.path.join(SRC_PROF, 'Local State'))
    main_key = _get_key(os.path.join(MAIN_PROF, 'Local State'))

    # 【fix3#59】mktemp 竞态：改 mkstemp（O_EXCL 原子创建，防符号链接/抢占竞态）
    _fd, tmp = tempfile.mkstemp(suffix='.db')
    os.close(_fd)
    shutil.copy2(src_ld, tmp)
    sconn = sqlite3.connect(tmp)
    rows = sconn.execute(
        'SELECT origin_url, action_url, username_element, username_value, '
        'password_element, password_value, signon_realm, date_created, times_used '
        'FROM logins').fetchall()
    sconn.close()
    os.remove(tmp)

    _fd2, tmp2 = tempfile.mkstemp(suffix='.db')
    os.close(_fd2)
    shutil.copy2(main_ld, tmp2)
    mconn = sqlite3.connect(tmp2)
    existing = {(r[0], r[1]) for r in mconn.execute('SELECT signon_realm, username_value FROM logins')}
    added = 0
    for (origin, action, ue, un, pe, pv, realm, dt, tu) in rows:
        if (realm, un) in existing or not un:
            continue
        try:
            plain = _decrypt(pv, src_key)
        except Exception:
            continue  # 解不开的跳过，不写坏库
        enc = _encrypt(plain, main_key)
        mconn.execute(
            'INSERT INTO logins (origin_url, action_url, username_element, username_value, '
            'password_element, password_value, signon_realm, date_created, times_used, '
            'date_last_used, blacklisted_by_user, scheme) '
            'VALUES (?,?,?,?,?,?,?,?,?,?,0,?)',
            (origin, action, ue, un, pe, enc, realm, dt, tu, 0, 'Chrome'))
        existing.add((realm, un))
        added += 1
    mconn.commit()
    n = mconn.execute('SELECT COUNT(*) FROM logins').fetchone()[0]
    mconn.close()
    os.makedirs(os.path.dirname(main_ld), exist_ok=True)
    # 【fix4 F-25】覆盖前检测主库是否被浏览器进程占用：在用即拒（原实现直接盖掉在用库）
    if _main_db_in_use(main_ld):
        os.remove(tmp2)
        raise RuntimeError('主 Login Data 正被浏览器进程占用，拒绝合并覆盖；请先关闭浏览器再试')
    shutil.copy2(tmp2, main_ld)
    os.remove(tmp2)
    return {'ok': True, 'src_rows': len(rows), 'added': added, 'main_total': n}


if __name__ == '__main__':
    log.info(json.dumps(merge(), ensure_ascii=False))
