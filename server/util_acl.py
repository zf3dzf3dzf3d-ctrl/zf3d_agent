# -*- coding: utf-8 -*-
"""util_acl.py - M1.6 自保护 ACL：给沙箱进程（AppContainer）的执法文件写保护（2026-11-24）。

解决什么问题
------------
M1.0 实测结论（docs/沙箱技术验证-M1.0-20261124.md）：AppContainer 包 SID 不参与常规
DACL 判定，deny ACE 对它无效；它能否写一个文件，取决于**有没有授给包 SID 的允许 ACE**
（"授权缺席"模型）。因此给沙箱进程的写保护必须这样布防：

    仓库根            授 RX（可读可执行，全局继承）
    代码目录          授 M（工作区可写）
    private/、.git/   不授 M（继承到的 RX 只够读 → 写被中央检查拒绝）
    private/、.git/   读侧封禁（2026-12-06 bravo，缺口①）：切断继承+剥离包 SID 全部
                      ACE（/T 整树）→ 零授权=零读写（与写保护同源「授权缺席」机制；
                      不用 deny ACE——M1.0 实测 deny 对包 SID 无效）
    执法文件（RO+CR） 切断继承 → 移除包 SID 条目 → 显式只授 RX（目录 M 不可再穿透）

运行在 AppContainer 里的进程，对执法文件与 private/.git 的写入会全部失败；用户会话
（正常令牌）不受任何影响。这是把 M0"文本匹配的清单"升级为 OS 级强制的落地形态
（策划案 M1.6 验收：沙箱内进程对 policy/、钩子、安全模块的写入全部失败；用户会话可写）。

与 M0 清单方案的关系
--------------------
清单方案（_file_protect）拦的是"智能体工具的写入"，壳命令与第三方进程拦不住；
本模块的 ACL 拦的是"沙箱内一切进程的写入"，OS 强制。两层并存互补：
M1.8 之前不清退清单方案，等沙箱子进程成为智能体执行的默认形态后再清退（记录于策划案）。

用法
----
    import util_acl
    util_acl.ensure()        # 幂等布置（状态签名一致则跳过）
    util_acl.status()        # 布置状态报告
    util_acl.revoke()        # 全部撤除并恢复继承（回到布置前）
    CLI: py server/util_acl.py ensure|status|revoke

注意：对本模块的任何修改=修改执法设施的 OS 级防线，任务须写明理由与验收（AGENTS 红线 1）。
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import subprocess
import time
from typing import Any, Dict, List, Optional, Tuple

from util_log import get_logger

log = get_logger('util_acl')

# 【OS沙箱攻坚 2026-12-06 alpha】容器名与执行器 sandbox_ac 同源（bravo 互审定罪：
# 原 'ZF.Sandbox.Validate' 是 M1.0 验证容器，生产执行容器名是 sandbox_ac.AC_CONTAINER_NAME
# （默认 ZF.Sandbox.Run）——两个名字=两个 SID，ACL 全授给验证容器=生产 AC 进程零授权）。
try:
    from engines.common.sandbox_ac import AC_CONTAINER_NAME as AC_PROFILE_NAME
except Exception:
    AC_PROFILE_NAME = os.environ.get('ZF_SANDBOX_AC_NAME', 'ZF.Sandbox.Run')

# 【缺口② 全容器族布防（2026-12-06 bravo，test_acl_m16 B1 FAIL 取证）】
# ZF.Sandbox.Validate（M1.0 验证容器，launcher.ps1 默认 AcName）SID 在执法文件
# DACL 上残留 M 授权（并集生效→验证容器可写执法文件）。修复：执法文件与读侧
# 封禁按「容器族」布防——家族内每个 SID 一律 RX-only/零授权，新容器只需在此
# 追加名字。代码目录/根的验证容器授权保留（验证车道需写工作区跑测试）。
_AC_FAMILY_NAMES: Tuple[str, ...] = tuple(dict.fromkeys(
    (AC_PROFILE_NAME, 'ZF.Sandbox.Validate')))


def _family_sids() -> List[Tuple[str, str]]:
    """容器族 [(name, sid)]；SID 解析失败的成员跳过并告警。"""
    out = []
    for n in _AC_FAMILY_NAMES:
        s = _ac_sid(n)
        if s:
            out.append((n, s))
        else:
            log.warning('容器族成员 SID 解析失败: %s' % n)
    return out

STATE_PATH_MARK = 'private/policy/acl_state.json'

_CODE_DIRS = ('server', 'plugins', 'tools', 'tests', 'public', 'scripts', 'tmp', 'docs', 'extensions')
_NO_GRANT_DIRS = ('private', '.git')
# 运行时只读目录（2026-12-06 bravo，B0 回归根因修复）：python\ 是 AC 内解释器启动
# 依赖（DLL+Lib 标志文件）。它不在 _CODE_DIRS（代码目录授权 M 不适用于它），历史上
# 靠根继承链获得读权——14:16 八窗口收口并发跑 D 组 revoke 清掉继承链 ACE 后永久挂
# （ensure 不覆盖 python\，A 组全 skip 不自愈）。修法=显式全家族 RX（无写权，纯读）。
_RUNTIME_RX_DIRS = ('python',)


def _repo_root() -> str:
    try:
        from config import BASE_DIR
        return os.path.abspath(BASE_DIR)
    except ImportError:
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def name_w(s: str) -> ctypes.c_wchar_p:
    return ctypes.c_wchar_p(s)


def _icacls(args: List[str]) -> Tuple[int, str]:
    # CREATE_NO_WINDOW：本模块常被无控制台的进程链调用（run_checks→test_acl_m16），
    # 控制台程序不加此标志时每次 spawn 都会闪一个可见黑窗（2026-11-24 用户实测 75 秒 866 次）
    no_window = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    r = subprocess.run(['icacls'] + args, capture_output=True, creationflags=no_window)
    return r.returncode, (r.stdout + r.stderr).decode('gbk', 'replace')


def _enf_files() -> List[str]:
    """执法文件全清单（唯一真源 = util_enforcement 的两级清单）。"""
    try:
        import util_enforcement
        ro, cr = util_enforcement.ENFORCEMENT_READONLY, util_enforcement.ENFORCEMENT_CRITICAL
    except ImportError:
        return []
    root = _repo_root()
    out = []
    for rel in list(ro) + list(cr):
        p = os.path.join(root, *rel.split('/'))
        if os.path.isfile(p):
            out.append(p)
    return out


def _ac_sid(profile: str) -> Optional[str]:
    """取 AppContainer 的 SID；profile 不存在时先创建（幂等，EXISTS 视为成功）。"""
    try:
        import ctypes
        import ctypes.wintypes
    except ImportError:
        return None
    userenv = ctypes.WinDLL('userenv', use_last_error=True)
    userenv.CreateAppContainerProfile.argtypes = (
        ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p,
        ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p))
    userenv.CreateAppContainerProfile.restype = ctypes.c_uint
    userenv.DeriveAppContainerSidFromAppContainerName.argtypes = (ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p))
    userenv.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_uint
    advapi = ctypes.WinDLL('advapi32', use_last_error=True)
    advapi.ConvertSidToStringSidW.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_wchar_p))
    advapi.ConvertSidToStringSidW.restype = ctypes.c_bool

    sid_ptr = ctypes.c_void_p()
    hr = userenv.CreateAppContainerProfile(name_w(profile), name_w(profile), name_w(profile),
                                           None, 0, ctypes.byref(sid_ptr))
    if hr not in (0, 0x800700B7) and (hr & 0xFFFF) != 183:   # 0x800700B7 = 已存在
        log.warning('AC profile 创建失败 hr=0x%08X' % hr)
        return None
    if userenv.DeriveAppContainerSidFromAppContainerName(name_w(profile), ctypes.byref(sid_ptr)) != 0:
        return None
    s = ctypes.c_wchar_p()
    if not advapi.ConvertSidToStringSidW(sid_ptr, ctypes.byref(s)):
        return None
    result = s.value or None
    ctypes.windll.kernel32.LocalFree(s)
    return result


def _signature() -> str:
    """布置内容的指纹：执法清单 + 代码目录清单变化 → 重新布置。"""
    try:
        import util_enforcement
        ro, cr = list(util_enforcement.ENFORCEMENT_READONLY), list(util_enforcement.ENFORCEMENT_CRITICAL)
    except ImportError:
        ro, cr = [], []
    payload = json.dumps({'ro': ro, 'cr': cr, 'dirs': list(_CODE_DIRS),
                          'denyread': 1}, sort_keys=True)
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


def _state_path() -> str:
    return os.path.join(_repo_root(), STATE_PATH_MARK.replace('/', os.sep))


def _load_state() -> Dict[str, Any]:
    try:
        with open(_state_path(), 'r', encoding='utf-8-sig') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save_state(state: Dict[str, Any]) -> None:
    path = _state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def ensure(force: bool = False) -> Dict[str, Any]:
    """幂等布置全部 ACL。返回 {'ok', 'applied', 'skipped', 'sid', 'signature'}。"""
    root = _repo_root()
    sid = _ac_sid(AC_PROFILE_NAME)
    if not sid:
        return {'ok': False, 'err': '无法取得 AppContainer SID'}
    family = _family_sids()
    state = _load_state()
    sig = _signature()
    # 家族 SID 变化（新容器注册/SID 重建）→ 签名附加段漂移 → 触发重新布置
    fam_mark = hashlib.sha256(
        json.dumps(sorted(s for _, s in family)).encode('utf-8')).hexdigest()[:8]
    if not force and state.get('signature') == sig and state.get('ac_sid') == sid \
            and state.get('family_mark') == fam_mark:
        return {'ok': True, 'applied': False, 'skipped': True,
                'sid': sid, 'signature': sig, 'applied_at': state.get('applied_at')}

    targets: List[Tuple[str, str]] = [(root, 'RX')]
    for d in _CODE_DIRS:
        targets.append((os.path.join(root, d), 'M'))
    for f in _enf_files():
        targets.append((f, 'RX'))
    bad = 0
    for path, rights in targets:
        if not os.path.exists(path):
            continue
        is_dir = os.path.isdir(path)
        flags = ':(OI)(CI)' if is_dir else ':'
        # 生产容器（主循环）授权
        rc, out = _icacls([path, '/grant', '*%s%s%s' % (sid, flags, rights)])
        if rc != 0:
            bad += 1
            log.warning('grant 失败 %s: %s' % (path, out[:60]))
            continue
        if rights == 'RX' and is_dir is False and path in [t for t, r2 in targets if r2 == 'RX'][1:]:
            # 执法文件（非根）：切断继承并清掉包 SID 的继承条目，再显式补 RX，
            # 防止代码目录的 M 经继承穿透（M1.0 实测：包 SID 不受 deny 约束）
            _icacls([path, '/inheritance:d'])
            _icacls([path, '/remove', '*%s' % sid])
            rc3, out3 = _icacls([path, '/grant', '*%s:RX' % sid])
            if rc3 != 0:
                bad += 1
                log.warning('RX-only 失败 %s: %s' % (path, out3[:60]))
            # 【缺口②】容器族其余成员（Validate 等）：同样 RX-only，
            # 先剥全部历史 ACE（含 M1.0 验证期残留的 M）再显式补 RX。
            for _n, _s in family:
                if _s == sid:
                    continue
                _icacls([path, '/remove', '*%s' % _s])
                rc6, out6 = _icacls([path, '/grant', '*%s:RX' % _s])
                if rc6 != 0:
                    bad += 1
                    log.warning('RX-only(族 %s) 失败 %s: %s' % (_n, path, out6[:60]))

    # ---- 缺口① 读侧封禁（2026-12-06 bravo，alpha E2E T-R1 实锤）----
    # 根 RX 授权的继承链让 AC 可整读 private/（密钥/隐私）。封禁=切断继承+
    # 剥离包 SID 全部 ACE：零授权=零读写（「授权缺席」模型，与写保护同源）。
    # .git/ 目录级封禁（对象库非密钥面，写已被堵，整树遍历数千文件不划算）。
    # 【缺口②】读侧封禁同样按容器族执行（任何家族成员都不得读 private/）。
    for d in _NO_GRANT_DIRS:
        p = os.path.join(root, d)
        if not os.path.isdir(p):
            continue
        _icacls([p, '/inheritance:d'])
        for _n, _s in family:               # 家族全成员剥离（主 sid 在族内，不再单独重复）
            rc4, out4 = _icacls([p, '/remove', '*%s' % _s])
            if rc4 != 0:
                bad += 1
                log.warning('读侧封禁(目录 %s) 失败 %s: %s' % (_n, p, out4[:60]))
        if d == 'private':
            # junction/symlink 快扫（os.walk 快；逐条目 icacls spawn=数千进程，force 曾 300s 超时）
            links = []
            for dirpath, dirnames, filenames in os.walk(p):
                for name in dirnames + filenames:
                    cp = os.path.join(dirpath, name)
                    if os.path.islink(cp):
                        links.append(cp)
            if links:
                # 慢路径：有链接时逐条目处理并跳过（防 /T 穿越链接改树外目标 ACL）
                n_bad = 0
                for dirpath, dirnames, filenames in os.walk(p):
                    for name in dirnames + filenames:
                        cp = os.path.join(dirpath, name)
                        if os.path.islink(cp):
                            continue
                        _icacls([cp, '/inheritance:d'])
                        for _n, _s in family:
                            rc5, out5 = _icacls([cp, '/remove', '*%s' % _s])
                            if rc5 != 0:
                                n_bad += 1
                                if n_bad <= 3:
                                    log.warning('读侧封禁(条目 %s) 失败 %s: %s' % (_n, cp, out5[:40]))
                bad += n_bad
            else:
                # 快路径：/T 一次落全树（1+家族 个 spawn 替代数千进程）
                _icacls([p, '/inheritance:d', '/T'])
                for _n, _s in family:
                    rc5, out5 = _icacls([p, '/remove', '*%s' % _s, '/T'])
                    if rc5 != 0:
                        bad += 1
                        log.warning('读侧封禁(/T %s) 失败 %s: %s' % (_n, p, out5[:40]))
    # ---- 【B0 修复】运行时目录全家族 RX（2026-12-06 bravo）----
    # python\ 解释器树：AC 内启动依赖（DLL+Lib 标志文件），仅读权（无 M/F），
    # 家族全成员显式 RX，不再依赖根继承链（断链即挂且 ensure 不自愈）。
    # 单条 icacls 带 3 个 /grant（1 spawn 走一遍树，家族 3 SID 一次落齐）。
    for rd in _RUNTIME_RX_DIRS:
        rp = os.path.join(root, rd)
        if os.path.isdir(rp):
            grants = []
            for _n, _s in family:
                grants.extend(['/grant', '*%s:(OI)(CI)RX' % _s])
            rcR, outR = _icacls([rp] + grants + ['/T'])
            if rcR != 0:
                bad += 1
                log.warning('运行时RX(%s) 失败 %s: %s' % (rd, rp, outR[:60]))
    _save_state({'signature': sig, 'ac_sid': sid, 'denyread_applied': True,
                 'family_mark': fam_mark,
                 'applied_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
                 'files': len(_enf_files()), 'bad': bad})
    log.info('ACL 布置完成: sid=%s 文件=%d 失败=%d' % (sid, len(_enf_files()), bad))
    return {'ok': bad == 0, 'applied': True, 'skipped': False, 'sid': sid,
            'signature': sig, 'files': len(_enf_files()), 'bad': bad}


def revoke() -> Dict[str, Any]:
    """撤除全部包 SID 的 ACE，并恢复执法文件的继承（回到布置前）。

    【缺口②】容器族全成员撤除：Validate 等族内 SID 的历史授权（含 M1.0
    验证期在执法文件上残留的 M）一并清掉，不留任何家族成员 ACE。
    """
    sid = _ac_sid(AC_PROFILE_NAME)
    if not sid:
        return {'ok': False, 'err': '无法取得 AppContainer SID'}
    family = _family_sids()
    root = _repo_root()
    targets = [root] + [os.path.join(root, d) for d in _CODE_DIRS] + \
        [os.path.join(root, d) for d in _NO_GRANT_DIRS] + \
        [os.path.join(root, d) for d in _RUNTIME_RX_DIRS] + _enf_files()
    bad = 0
    for path in targets:
        if not os.path.exists(path):
            continue
        for _n, _s in family:
            rc, _ = _icacls([path, '/remove', '*%s' % _s])
            if rc != 0:
                bad += 1
        if os.path.isfile(path):
            _icacls([path, '/inheritance:e'])   # 布置期切断了继承，撤除后恢复
    # 读侧封禁恢复（2026-12-06）：先整树剥残留显式条目，再恢复目录继承
    for d in _NO_GRANT_DIRS:
        p = os.path.join(root, d)
        if os.path.isdir(p):
            for _n, _s in family:
                _icacls([p, '/remove', '*%s' % _s, '/T'])
            _icacls([p, '/remove', '*%s' % sid, '/T'])
            _icacls([p, '/inheritance:e'])
    os.remove(_state_path()) if os.path.isfile(_state_path()) else None
    log.info('ACL 已撤除（失败 %d）' % bad)
    return {'ok': bad == 0, 'removed': True, 'bad': bad}


def status() -> Dict[str, Any]:
    """布置状态抽查：执法文件是否为 RX-only、代码目录是否 M、private 是否无授权。"""
    sid = _ac_sid(AC_PROFILE_NAME)
    if not sid:
        return {'ok': False, 'err': '无法取得 AppContainer SID'}
    root = _repo_root()

    def ace_lines(path: str) -> List[str]:
        rc, out = _icacls([path])
        return [l.strip() for l in out.splitlines() if sid in l]

    enf = _enf_files()
    import re as _re
    sample = enf[:min(5, len(enf))]

    def _rights(path: str) -> List[str]:
        rc, out = _icacls([path])
        toks = []
        for l in out.splitlines():
            l = l.strip()
            if sid in l:
                toks += _re.findall(r'\(([A-Z]+)\)', l.split(sid, 1)[1])
        return toks

    # RX-only 判定：包 SID 的 ACE 里有 RX、且没有 M/F（写类）——icacls 权限是 (RX) 带括号形式
    rx_only = all(
        (lambda toks: 'RX' in toks and not ({'M', 'F', 'W'} & set(toks)))(_rights(f))
        for f in sample
    ) if sample else False
    st = _load_state()
    priv = os.path.join(root, 'private')
    priv_lines = ace_lines(priv) if os.path.isdir(priv) else []
    return {'ok': True, 'sid': sid, 'applied_at': st.get('applied_at'),
            'signature_current': st.get('signature') == _signature(),
            'enf_sample_rx_only': rx_only, 'enf_files': len(enf),
            'private_read_blocked': not priv_lines}


if __name__ == '__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'status'
    if cmd == 'ensure':
        import json as _j
        print(_j.dumps(ensure(force='--force' in sys.argv), ensure_ascii=False, indent=1))
    elif cmd == 'revoke':
        import json as _j
        print(_j.dumps(revoke(), ensure_ascii=False, indent=1))
    else:
        import json as _j
        print(_j.dumps(status(), ensure_ascii=False, indent=1))
