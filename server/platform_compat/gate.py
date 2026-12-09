# -*- coding: utf-8 -*-
"""gate 层（L0）：跨平台兼容原语。纯 stdlib，禁止 import 任何 server/* 或第三方库。
迁自 server/platform_compat.py（原文 archive tmp/charlie-flatfile/legacy_platform_compat.py）。
分层规则见包内 README（L0 gate 不依赖任何上层；L1+ 可依赖 L0）。
"""
import os
import sys
import subprocess

IS_WIN = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
IS_LINUX = not IS_WIN and not IS_MAC


def machine_guid():
    """跨平台取机器唯一标识（Windows 注册表 MachineGuid / mac IOPlatformUUID / Linux machine-id）"""
    try:
        if IS_WIN:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"SOFTWARE\Microsoft\Cryptography") as k:
                return winreg.QueryValueEx(k, "MachineGuid")[0]
        if IS_MAC:
            out = subprocess.check_output(
                ["ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                text=True, timeout=5, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            for line in out.splitlines():
                if "IOPlatformUUID" in line:
                    return line.split('"')[-2]
        if IS_LINUX:
            for p in ("/etc/machine-id", "/var/lib/dbus/machine-id"):
                if os.path.exists(p):
                    return open(p, encoding="utf-8-sig").read().strip()
    except Exception:
        pass
    return None


def py_exe(base_dir=None):
    """返回本项目 Python 解释器绝对路径（跨平台）。优先嵌入式 python/python.exe，
    Windows 回退 sys.executable；Linux/macOS 优先 .venv/bin/python，再回退系统 python3。"""
    if base_dir is None:
        # 兼容层自身位于 server/platform_compat/gate.py：项目根 = 三级上级
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    embedded = os.path.join(base_dir, "python", "python.exe")
    if os.path.exists(embedded):
        # 【任务管理器显示名 2026-11-27】优先改名后的 朱峰智能体无限.exe（PE 子系统 GUI，
        # tools/patch_exe_no_console.py 2026-11-22 修复启动弹空黑控制台）
        branded = os.path.join(base_dir, "python", "朱峰智能体无限.exe")
        if os.path.exists(branded):
            return branded
        return embedded
    if IS_WIN:
        return sys.executable
    venv_py = os.path.join(base_dir, ".venv", "bin", "python")
    if os.path.exists(venv_py):
        return venv_py
    cand = "/usr/local/bin/python3" if IS_MAC else "/usr/bin/python3"
    return cand if os.path.exists(cand) else "python3"


def screen_size():
    """跨平台取屏幕分辨率；失败回退 1920x1080"""
    try:
        if IS_WIN:
            import ctypes
            user32 = ctypes.windll.user32
            return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        w, h = root.winfo_screenwidth(), root.winfo_screenheight()
        root.destroy()
        return w, h
    except Exception:
        return 1920, 1080


def lock_file(fp, timeout=5.0):
    """跨进程文件锁：Windows msvcrt.locking / POSIX fcntl.flock。True=拿到锁。"""
    import time
    deadline = time.time() + timeout
    while True:
        try:
            if IS_WIN:
                import msvcrt
                fp.seek(0)
                msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fp.seek(0)
                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except Exception:
            if time.time() >= deadline:
                return False
            time.sleep(0.05)


def unlock_file(fp):
    """释放 lock_file 取得的锁（幂等）"""
    try:
        fp.seek(0)
        if IS_WIN:
            import msvcrt
            msvcrt.locking(fp.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fp.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass
