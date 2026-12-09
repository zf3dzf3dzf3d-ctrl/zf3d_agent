# -*- coding: utf-8 -*-
"""sandbox_ac.py - AppContainer 真隔离档（M1.0 选型的生产化实装，2026-12-06 alpha）。

选型依据（docs/沙箱技术验证-M1.0-20261124.md 实测结论）：
- AppContainer：断外网（WFP 默认拒）+ private/.git/执法文件全拒 + 工作区可写，
  内嵌解释器兼容 —— Windows 侧唯一入选的强隔离路线
- Safer 受限令牌：实测与无沙箱等价，已否决，本模块不实现
- Job Object：资源围栏与 UI 限制，由 sandbox.py 的 job 档提供，本档叠加复用

隔离语义（AC 档承诺）：
- 文件系统：仅用户可写目录+项目可写白名单（ACL 由 util_acl/apply_acl 布防）
- 网络：默认全断；需出网时经 tools/sandbox/loopback_exempt.py 授权回环，
  由沙箱内建的强制代理 env（ZF_AC_BROKER_PORT，bravo 车道接线）把流量收进 broker 漏斗
- UI 隔离：JOB_OBJECT_UILIMIT_* 全家桶（剪贴板/全局原子/桌面切换/SetForegroundWindow）
- 进程围栏：kill-on-close + 超时整树收割 + CREATE_SUSPENDED 先入 Job 再放行（无逃逸窗口）

失败语义：任何环节失败抛 OSError/RuntimeError，由 sandbox.run_isolated 统一走
降级链 appcontainer→job（STRICT=1 时 fail-closed 不降级）。
"""
import ctypes
import ctypes.wintypes
import logging
import os

log = logging.getLogger(__name__)

AC_CONTAINER_NAME = os.environ.get('ZF_SANDBOX_AC_NAME', 'ZF.Sandbox.Run')

# Win32 常量（launcher.ps1 M1.0 验证过的同一套）
_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_PROC_THREAD_ATTR_SECURITY_CAPABILITIES = 0x00020009
_CREATE_SUSPENDED = 0x00000004
_CREATE_NO_WINDOW = 0x08000000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_STARTF_USESTDHANDLES = 0x00000100
_INFINITE = 0xFFFFFFFF
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 0x00000102
_HANDLE_FLAG_INHERIT = 0x00000001

# JOB_OBJECT_UILIMIT_* （M1.0 实测：剪贴板唯一封锁手段）
_JOB_UILIMIT_DESKTOP = 0x00000001
_JOB_UILIMIT_DISPLAYSETTINGS = 0x00000010
_JOB_UILIMIT_EXITWINDOWS = 0x00000020
_JOB_UILIMIT_READCLIPBOARD = 0x00000040
_JOB_UILIMIT_WRITECLIPBOARD = 0x00000080
_JOB_UILIMIT_SYSTEMPARAMETERS = 0x00000100
_JOB_UILIMIT_DISPLAYDESKTOP = 0x00000200
_JOB_UILIMIT_GLOBALATOMS = 0x00000400
_JOB_UILIMIT_SENDMESSAGE = 0x00000800
_JOB_UILIMIT_ALL = 0x00000FFF

_k32 = ctypes.WinDLL('kernel32', use_last_error=True)
_uenv = ctypes.WinDLL('userenv', use_last_error=True)
_adv32 = ctypes.WinDLL('advapi32', use_last_error=True)

# ---- 返回值/参数签名绑定（防 64 位句柄被默认 c_int 截断 → 句柄失效）----
_k32.CreateJobObjectW.restype = ctypes.c_void_p
_k32.SetInformationJobObject.restype = ctypes.c_int
_k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32,
                                         ctypes.c_void_p, ctypes.c_uint32]
_k32.WaitForSingleObject.restype = ctypes.c_uint32
_k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
_k32.CreateProcessW.restype = ctypes.c_int
_k32.CreateProcessW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p,
                                ctypes.c_void_p, ctypes.c_int, ctypes.c_uint32,
                                ctypes.c_void_p, ctypes.c_wchar_p,
                                ctypes.c_void_p, ctypes.c_void_p]
_k32.AssignProcessToJobObject.restype = ctypes.c_int
_k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
_k32.TerminateJobObject.restype = ctypes.c_int
_k32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
_k32.ResumeThread.restype = ctypes.c_uint32
_k32.ResumeThread.argtypes = [ctypes.c_void_p]
_k32.SetHandleInformation.restype = ctypes.c_int
_k32.SetHandleInformation.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32]
_k32.ReadFile.restype = ctypes.c_int
_k32.ReadFile.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                          ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
_k32.GetExitCodeProcess.restype = ctypes.c_int
_k32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
_k32.CreatePipe.restype = ctypes.c_int
_k32.CreatePipe.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_void_p),
                            ctypes.c_void_p, ctypes.c_uint32]
_k32.InitializeProcThreadAttributeList.restype = ctypes.c_int
_k32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, ctypes.c_uint32,
                                                   ctypes.c_uint32, ctypes.POINTER(ctypes.c_size_t)]
_k32.UpdateProcThreadAttribute.restype = ctypes.c_int
_k32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_size_t,
                                           ctypes.c_void_p, ctypes.c_size_t,
                                           ctypes.c_void_p, ctypes.c_void_p]
_uenv.DeriveAppContainerSidFromAppContainerName.restype = ctypes.c_uint32
_uenv.DeriveAppContainerSidFromAppContainerName.argtypes = [ctypes.c_wchar_p,
                                                            ctypes.POINTER(ctypes.c_void_p)]
_uenv.CreateAppContainerProfile.restype = ctypes.c_int32
_uenv.CreateAppContainerProfile.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p,
                                            ctypes.c_wchar_p, ctypes.c_void_p,
                                            ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
_adv32.ConvertSidToStringSidW.restype = ctypes.c_int
_adv32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p,
                                          ctypes.POINTER(ctypes.c_wchar_p)]
_adv32.ConvertStringSecurityDescriptorToSecurityDescriptorW.restype = ctypes.c_int
_adv32.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [
    ctypes.c_wchar_p, ctypes.c_uint32,
    ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(ctypes.c_uint32)]


class _SECURITY_CAPABILITIES(ctypes.Structure):
    _fields_ = [('AppContainerSid', ctypes.c_void_p),
                ('Capabilities', ctypes.c_void_p),
                ('CapabilityCount', ctypes.c_uint32)]


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [('cb', ctypes.c_uint32),
                ('lpReserved', ctypes.c_wchar_p),
                ('lpDesktop', ctypes.c_wchar_p),
                ('lpTitle', ctypes.c_wchar_p),
                ('dwX', ctypes.c_uint32), ('dwY', ctypes.c_uint32),
                ('dwXSize', ctypes.c_uint32), ('dwYSize', ctypes.c_uint32),
                ('dwXCountChars', ctypes.c_uint32), ('dwYCountChars', ctypes.c_uint32),
                ('dwFillAttribute', ctypes.c_uint32), ('dwFlags', ctypes.c_uint32),
                ('wShowWindow', ctypes.c_uint16), ('cbReserved2', ctypes.c_uint16),
                ('lpReserved2', ctypes.c_void_p),
                ('hStdInput', ctypes.c_void_p),
                ('hStdOutput', ctypes.c_void_p),
                ('hStdError', ctypes.c_void_p)]


class _STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [('StartupInfo', _STARTUPINFOW), ('lpAttributeList', ctypes.c_void_p)]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [('hProcess', ctypes.c_void_p), ('hThread', ctypes.c_void_p),
                ('dwProcessId', ctypes.c_uint32), ('dwThreadId', ctypes.c_uint32)]


class _SI_COUNTS(ctypes.Structure):
    _fields_ = [('PageFaultCount', ctypes.c_uint32),
                ('PeakWorkingSetSize', ctypes.c_size_t),
                ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPagedPoolUsage', ctypes.c_size_t),
                ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
                ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
                ('PagefileUsage', ctypes.c_size_t),
                ('PeakPagefileUsage', ctypes.c_size_t)]


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [('ReadOperationCount', ctypes.c_uint64),
                ('WriteOperationCount', ctypes.c_uint64),
                ('OtherOperationCount', ctypes.c_uint64),
                ('ReadTransferCount', ctypes.c_uint64),
                ('WriteTransferCount', ctypes.c_uint64),
                ('OtherTransferCount', ctypes.c_uint64)]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64),
                ('PerJobUserTimeLimit', ctypes.c_int64),
                ('LimitFlags', ctypes.c_uint32),
                ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t),
                ('ActiveProcessLimit', ctypes.c_uint32),
                ('Affinity', ctypes.c_size_t),
                ('PriorityClass', ctypes.c_uint32),
                ('SchedulingClass', ctypes.c_uint32)]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [('BasicLimitInformation', _JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ('IoInfo', _IO_COUNTERS),
                ('ProcessMemoryLimit', ctypes.c_size_t),
                ('JobMemoryLimit', ctypes.c_size_t),
                ('PeakProcessMemoryUsed', ctypes.c_size_t),
                ('PeakJobMemoryUsed', ctypes.c_size_t)]


class _SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [('nLength', ctypes.c_uint32),
                ('lpSecurityDescriptor', ctypes.c_void_p),
                ('bInheritHandle', ctypes.c_int)]


def _make_pipe(sa):
    """匿名管道一对，返回 (r, w) 原生句柄（int）。失败返回 (None, None)。

    sa 必须带含 AC 包组的 DACL（见 _make_pipe_sa）：AC 子进程令牌只有容器 SID，
    默认 DACL 不放行 → 句柄继承时内核按子进程令牌 ACL 检查 → cmd.exe 拿到句柄
    但写入 ACCESS_DENIED（T5 空 stdout 根因，Chromium 沙箱同款坑）。
    """
    r = ctypes.c_void_p()
    w = ctypes.c_void_p()
    ok = _k32.CreatePipe(ctypes.byref(r), ctypes.byref(w), ctypes.byref(sa), 0)
    if not ok:
        return None, None
    return r.value, w.value


def _make_pipe_sa():
    """管道 SECURITY_ATTRIBUTES：DACL 授 OwnerRights/Administrators/ALL APPLICATION PACKAGES。

    AC 匿名管道无名字空间，第三方进程打不开；GA 给 AC 组只对继承句柄生效，安全。
    """
    sa = _SECURITY_ATTRIBUTES()
    sa.nLength = ctypes.sizeof(sa)
    sa.bInheritHandle = True
    sd = ctypes.c_void_p()
    sd_size = ctypes.c_uint32(0)
    ok = _adv32.ConvertStringSecurityDescriptorToSecurityDescriptorW(
        'D:(A;;GA;;;OW)(A;;GA;;;BA)(A;;GA;;;AC)', 1,
        ctypes.byref(sd), ctypes.byref(sd_size))
    sa.lpSecurityDescriptor = sd if ok else None  # SDDL 失败退默认 DACL（stdout 可能空）
    return sa, sd


def _ac_sid_str(name):
    """容器名 → SID 字符串。失败返回 None。"""
    sid = ctypes.c_void_p()
    hr = _uenv.DeriveAppContainerSidFromAppContainerName(
        ctypes.c_wchar_p(name), ctypes.byref(sid))
    if hr != 0:
        return None
    s = ctypes.c_wchar_p()
    ok = _adv32.ConvertSidToStringSidW(sid, ctypes.byref(s))
    buf = s.value if ok else None
    _k32.LocalFree(sid)
    return buf


def ensure_profile(name=AC_CONTAINER_NAME):
    """确保 AppContainer profile 存在（幂等；已存在时 0x800706D4 直接用）。"""
    sid = ctypes.c_void_p()
    hr = _uenv.CreateAppContainerProfile(
        ctypes.c_wchar_p(name), ctypes.c_wchar_p(name),
        ctypes.c_wchar_p('ZF sandbox runner'),
        None, 0, ctypes.byref(sid))
    hr_u = hr & 0xFFFFFFFF  # HRESULT 有符号化：ctypes 默认 c_int，0x800700B7 会变负数
    if hr == 0:
        _k32.LocalFree(sid)
        return True, 'created'
    if hr_u == 0x800700B7:  # HRESULT_FROM_WIN32(ERROR_ALREADY_EXISTS=183)，已建档直接复用
        return True, 'exists'
    return False, '0x%08X' % hr_u


def available():
    """AC 路线可用性探测：SID 能否派生（profile 已存在）或能否建档。进程内缓存。"""
    global _AC_OK
    if _AC_OK is not None:
        return _AC_OK
    ok, why = ensure_profile()
    _AC_OK = bool(ok)
    if not _AC_OK:
        log.warning('[sandbox-ac] AppContainer profile 不可用 (%s)，将降级 job 档', why)
    return _AC_OK


_AC_OK = None


def ac_env_patch(env):
    """AC 档环境补丁：回环豁免存在时强制代理指向 broker 漏斗；无豁免=纯断网。

    ZF_AC_BROKER_PORT 由宿主侧（bravo 车道 util_acl.ensure / broker ensure）在
    授权回环豁免时写入。此处只做补充，不覆盖调用方显式传入的代理值。
    """
    env = dict(env or {})
    port = os.environ.get('ZF_AC_BROKER_PORT', '')
    if port.isdigit():
        proxy = 'http://127.0.0.1:' + port
        env.setdefault('HTTP_PROXY', proxy)
        env.setdefault('HTTPS_PROXY', proxy)
        # ACL 可写目录与项目根直连不走代理（本机文件面操作）
        env['NO_PROXY'] = '127.0.0.1,localhost'
    return env


def _loopback_exempt_allow(ac_name):
    """给容器布防回环豁免（复用 tools/sandbox/loopback_exempt.py 单源实现，2026-12-06）。

    缺口②修复（alpha E2E 实锤）：AC 默认连 127.0.0.1 都收不到——不布防此步，
    ac_env_patch 注入的 broker 强制代理端口对子进程物理不可达，「网络走强制代理」
    是死配置。布防失败（如非管理员）不阻断 AC 执行：Job/ACL 围栏仍有效，子进程
    保持全断网（fail-closed 安全侧），降级原因写进返回 note。
    逃生口：ZF_SANDBOX_AC_NO_LOOPBACK=1 显式跳过布防（完全断网模式）。
    """
    import os as _os
    if _os.environ.get('ZF_SANDBOX_AC_NO_LOOPBACK') == '1':
        return True, '跳过（ZF_SANDBOX_AC_NO_LOOPBACK=1，完全断网模式）'
    try:
        import importlib.util
        p = _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.dirname(
            _os.path.dirname(_os.path.abspath(__file__))))),
            'tools', 'sandbox', 'loopback_exempt.py')
        spec = importlib.util.spec_from_file_location('zf_loopback_exempt', p)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        ok, out = mod.allow(ac_name)
        # 回读清单仅作告警参考（CheckNetIsolation 输出 GBK 乱码会造成假阴性，
        # 不与 ok 相与——布防是否真生效以行为级验证为准，如 verify_gate V2）
        in_list, _out2 = mod.is_exempt(ac_name)
        if ok and not in_list:
            log.warning('回环豁免回读未确认（可能为输出编码假阴性），以行为验证为准')
        return bool(ok), (out or '')[:200]
    except Exception as e:
        return False, repr(e)


def run_ac(cmd, timeout=60, cwd=None, env=None, shell=False,
           mem_limit_mb=2048, job_h=None, ac_name=AC_CONTAINER_NAME,
           job_optional=False):
    """AppContainer + Job 双围栏执行。返回 (rc, stdout_bytes, stderr_bytes, note)。

    job_h：外部传入已建好的 Job 句柄（run_isolated 统一管理生命周期）；
    None 则本函数自建自关。
    """
    # 1) profile 幂等确保
    ok, why = ensure_profile(ac_name)
    if not ok:
        raise RuntimeError('CreateAppContainerProfile failed: %s' % why)

    # 1.5) 回环豁免布防（缺口②修复 2026-12-06）：不布防则 broker 代理端口对 AC 物理不可达
    lb_ok, lb_out = _loopback_exempt_allow(ac_name)

    # 2) 派生 SID
    sid = ctypes.c_void_p()
    hr = _uenv.DeriveAppContainerSidFromAppContainerName(
        ctypes.c_wchar_p(ac_name), ctypes.byref(sid))
    if hr != 0:
        raise RuntimeError('DeriveAppContainerSid failed: 0x%08X' % (hr & 0xFFFFFFFF))

    own_job = job_h is None
    pipe_sa, pipe_sd = _make_pipe_sa()
    if own_job:
        job_h = _create_job(mem_limit_mb)
        if not job_h:
            if job_optional:
                # 探测口：run_code 等嵌套 Job 环境下 SetInformation 会被宿主 Job 拒绝
                # （实测 prod sandbox._create_job 同样失败），仅 AC 无 Job 跑验证 ACL 语义。
                # 生产默认 job_optional=False：Job 建不了就 fail-closed 拒执行。
                job_h = None
            else:
                raise OSError('CreateJobObject failed')

    r_out, w_out = _make_pipe(pipe_sa)
    r_err, w_err = _make_pipe(pipe_sa)
    attr_list = None
    pi = None
    try:
        if not r_out or not r_err:
            raise OSError('CreatePipe failed')

        # 3) 属性表：SECURITY_CAPABILITIES 挂 AppContainer SID
        size = ctypes.c_size_t(0)
        _k32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(size.value)
        attr_list = ctypes.cast(buf, ctypes.c_void_p)
        if not _k32.InitializeProcThreadAttributeList(attr_list, 1, 0, ctypes.byref(size)):
            raise OSError('InitializeProcThreadAttributeList failed: %d' % _k32.GetLastError())

        sc = _SECURITY_CAPABILITIES()
        sc.AppContainerSid = sid  # DeriveAppContainerSid 已返回 c_void_p，直接赋值
        sc.Capabilities = None
        sc.CapabilityCount = 0
        if not _k32.UpdateProcThreadAttribute(
                attr_list, 0, _PROC_THREAD_ATTR_SECURITY_CAPABILITIES,
                ctypes.byref(sc), ctypes.sizeof(sc), None, None):
            raise OSError('UpdateProcThreadAttribute failed: %d' % _k32.GetLastError())

        # 4) 管道可继承
        for h in (w_out, w_err):
            _k32.SetHandleInformation(ctypes.c_void_p(h), _HANDLE_FLAG_INHERIT,
                                      _HANDLE_FLAG_INHERIT)

        # 5) 命令行（复用 job 档语义：shell 时 cmd /s /c 整体包裹）
        if shell:
            cmdline = 'cmd.exe /s /c "%s"' % cmd
        else:
            import subprocess as _sp
            cmdline = _sp.list2cmdline([str(c) for c in cmd])

        # 6) env：调用方清洗后 + AC 代理补丁 → 宽字符环境块
        try:
            import sandbox as _sb
        except Exception:
            try:
                from engines.common import sandbox as _sb
            except Exception:
                _sb = None
        if _sb is not None:
            env = _sb.sanitize_env(env)
        env = ac_env_patch(env)
        if env:
            block = ''.join('%s=%s\x00' % (k, v) for k, v in env.items()) + '\x00'
            env_block = ctypes.c_wchar_p(block)
        else:
            env_block = None

        siex = _STARTUPINFOEXW()
        siex.StartupInfo.cb = ctypes.sizeof(siex)
        siex.lpAttributeList = attr_list  # 关键：属性表指针必须挂进 STARTUPINFOEXW（launcher.ps1 L155 同款）
        siex.StartupInfo.dwFlags = _STARTF_USESTDHANDLES
        siex.StartupInfo.hStdInput = None
        siex.StartupInfo.hStdOutput = ctypes.c_void_p(w_out)
        siex.StartupInfo.hStdError = ctypes.c_void_p(w_err)
        pi = _PROCESS_INFORMATION()
        flags = (_CREATE_SUSPENDED | _CREATE_NO_WINDOW |
                 _CREATE_UNICODE_ENVIRONMENT | _EXTENDED_STARTUPINFO_PRESENT)
        cwd_w = ctypes.c_wchar_p(cwd) if cwd else None
        created = _k32.CreateProcessW(
            None, cmdline, None, None, True, flags, env_block, cwd_w,
            ctypes.byref(siex), ctypes.byref(pi))
        err_no = _k32.GetLastError()
        if not created:
            raise OSError('CreateProcessW(AC) failed: %d' % err_no)

        # 7) 挂 Job 再放行（无逃逸窗口）；失败即杀，绝不双跑
        if job_h is not None:
            if not _k32.AssignProcessToJobObject(ctypes.c_void_p(job_h),
                                                 ctypes.c_void_p(pi.hProcess)):
                _k32.TerminateJobObject(ctypes.c_void_p(job_h), 1)
                raise OSError('AssignProcessToJobObject failed')

        # 7.5) 父进程侧立即关写端（子进程已继承副本），EOF 才能到达读端（T5 根因修复）
        for h in (w_out, w_err):
            try:
                _k32.CloseHandle(ctypes.c_void_p(h))
            except Exception:
                pass
        w_out = w_err = None

        _k32.ResumeThread(ctypes.c_void_p(pi.hThread))
        _k32.CloseHandle(ctypes.c_void_p(pi.hThread))
    finally:
        # CreateProcessW 失败/异常路径：已建资源就地清理（pi 可能未绑定，防御式）
        # 注意：只关写端！读端 r_out/r_err 是成功路径 pump 线程的命根子，在段2 finally 关
        for h in (w_out, w_err):
            if h:
                try:
                    _k32.CloseHandle(ctypes.c_void_p(h))
                except Exception:
                    pass
        if attr_list is not None:
            try:
                _k32.DeleteProcThreadAttributeList(attr_list)
            except Exception:
                pass
        if own_job and job_h:
            try:
                _k32.CloseHandle(ctypes.c_void_p(job_h))
            except Exception:
                pass

    # ---- 以下为进程存活后的等待/收割段（读端在此段结束后统一清理）----
    try:
        # 8) 读管道（双线程泵，直读 ReadFile 到 EOF）
        out_data = bytearray()
        err_data = bytearray()
        import threading
        def _pump(h, sink):
            while True:
                buf = ctypes.create_string_buffer(65536)
                got = ctypes.c_uint32(0)
                if not _k32.ReadFile(ctypes.c_void_p(h), buf, 65536,
                                     ctypes.byref(got), None) or got.value == 0:
                    break
                sink.extend(buf.raw[:got.value])
        t1 = threading.Thread(target=_pump, args=(r_out, out_data), daemon=True)
        t2 = threading.Thread(target=_pump, args=(r_err, err_data), daemon=True)
        t1.start()
        t2.start()

        # 9) 等待/收割
        wcode = _k32.WaitForSingleObject(ctypes.c_void_p(pi.hProcess),
                                         int(timeout * 1000))
        timed_out = (wcode == _WAIT_TIMEOUT)
        if timed_out:
            if job_h is not None:
                _k32.TerminateJobObject(ctypes.c_void_p(job_h), 1)
            else:
                _k32.TerminateProcess(ctypes.c_void_p(pi.hProcess), 1)
            _k32.WaitForSingleObject(ctypes.c_void_p(pi.hProcess), 10000)
        t1.join(timeout=5)
        t2.join(timeout=5)
        exit_code = ctypes.c_uint32(0)
        _k32.GetExitCodeProcess(ctypes.c_void_p(pi.hProcess),
                                ctypes.byref(exit_code))
        rc = 124 if timed_out else (exit_code.value if exit_code.value != 0xFFFFFFFF else -1)
        if timed_out:
            err_data += '\n[sandbox] AC档超时整树收割'.encode('utf-8', 'replace')
        note = '[sandbox:ac%s%s]' % (
            '' if lb_ok else ' loopback-exempt布防失败→全断网降级(%s)' % lb_out[:80],
            ' timeout→tree kill' if timed_out else '')
        return rc, bytes(out_data), bytes(err_data), note
    finally:
        # 读端/进程句柄清理；job_h 归属调用方或 own_job 分支已处理
        for h in (r_out, r_err):
            if h:
                try:
                    _k32.CloseHandle(ctypes.c_void_p(h))
                except Exception:
                    pass
        try:
            _k32.CloseHandle(ctypes.c_void_p(pi.hProcess))
        except Exception:
            pass
        if own_job and job_h:
            try:
                _k32.TerminateJobObject(ctypes.c_void_p(job_h), 1)
                _k32.CloseHandle(ctypes.c_void_p(job_h))
            except Exception:
                pass


def _create_job(mem_limit_mb):
    """与 sandbox._create_job 同语义的本地版（UI 限制全开 + 内存限额 + kill-on-close）。

    常量按 Win32 权威口径（winnt.h / Microsoft Learn Job Object Limits）：
    - JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    - JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
    - UI 限制走独立 InfoClass JobObjectBasicUIRestrictions（=4，吃 DWORD），
      JOB_OBJECT_UILIMIT_ALL = 0x00000FFF（M1.0 launcher.ps1 实测同款）
    """
    job = _k32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = 0x00002000 | 0x00000200
    info.ProcessMemoryLimit = int(mem_limit_mb) * 1024 * 1024
    if not _k32.SetInformationJobObject(
            ctypes.c_void_p(job), 9,  # JobObjectExtendedLimitInformation（MSDN=9，生产数周实证）
            ctypes.byref(info), ctypes.sizeof(info)):
        _k32.CloseHandle(ctypes.c_void_p(job))
        return None
    uilimit = ctypes.c_uint32(_JOB_UILIMIT_ALL)
    _k32.SetInformationJobObject(
        ctypes.c_void_p(job), 4,  # JobObjectBasicUIRestrictions（MSDN=4，吃 DWORD）
        ctypes.byref(uilimit), ctypes.sizeof(uilimit))  # 失败不致命：老系统降级
    return job
