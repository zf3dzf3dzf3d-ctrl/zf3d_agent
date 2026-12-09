# -*- coding: utf-8 -*-
"""桌面真人确认工具（S-02/S-12 修复共用防线，2026-12-03 charlie）

给本机高危操作（token 发放、代码执行）加"真人拍板"闸门：
服务端弹置顶 tkinter 确认框，用户在桌面上亲点【允许】才放行。

设计原则（fail-closed，宁可错杀）：
- 超时未确认=拒绝；用户点否/直接关框=拒绝；tkinter 不可用/弹框异常=拒绝；
- 非图形环境（会话隔离/无显示器/SSH）tkinter 弹框必然失败 → 天然拒绝；
- 确认通过后缓存 TTL 秒（默认 120s），同端点连环调用不反复打扰；
- 多请求并发弹窗互斥（同一时刻只有一个确认框），排队后续请求。

用法：
    from util_desktop_confirm import require_desktop_confirm
    if not require_desktop_confirm("描述", endpoint="local-token"):
        return 403 响应
"""
import os
import threading
import time

from util_log import get_logger

log = get_logger('desktop_confirm')

_CONFIRM_TTL = 120.0          # 确认缓存有效期（秒）
_BOX_TIMEOUT = 60.0           # 确认框等待上限（秒），超时=拒绝
_lock = threading.Lock()      # 保护缓存字典
_cache = {}                   # endpoint -> 到期时间戳
_box_mutex = threading.Lock() # 弹窗互斥：同一时刻仅一个确认框


def reset_confirm_cache():
    """测试用：清空确认缓存。"""
    with _lock:
        _cache.clear()


def _tk_confirm(title, message, timeout):
    """弹 tkinter 置顶确认框；任何异常都返回 False（fail-closed）。
    在独立线程弹框（tkinter 主循环不能在 HTTP 工作线程直接跑主循环卡死服务），
    HTTP 线程阻塞等待结果，直到用户拍板或超时。"""
    result = {"ok": False}

    def _worker():
        try:
            import tkinter as tk
            from tkinter import messagebox
            root = tk.Tk()
            root.withdraw()          # 不显示主窗
            root.attributes("-topmost", True)
            root.after(int(timeout * 1000), root.destroy)  # 超时强关=拒绝
            ok = messagebox.askyesno(title, message, parent=root)
            try:
                root.destroy()
            except Exception:
                pass
            result["ok"] = bool(ok)
        except Exception as e:
            log.warning("确认框失败（按拒绝处理）: %s", e)
            result["ok"] = False

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join(timeout + 5)  # 给框留 5s 收尾余量；到点仍拿不到结果=拒绝
    return result["ok"]


def ask(title, message):
    """兼容旧 API（测试通道）；生产请用 require_desktop_confirm。"""
    return require_desktop_confirm(message, endpoint="legacy-ask")


def require_desktop_confirm(message, endpoint="default",
                            ttl=None, box_timeout=None):
    """请求桌面真人确认。返回 True=放行；False=拒绝（含缓存过期/异常/超时）。
    endpoint 用于缓存隔离（不同高危端点各自计 TTL）。"""
    # 测试通道（先于缓存检查：env=0 强拒不可被热缓存绕过）
    _env = os.environ.get('ZF_DESKTOP_CONFIRM')
    if _env == '1':
        return True
    if _env == '0':
        return False
    ttl = _CONFIRM_TTL if ttl is None else float(ttl)
    box_timeout = _BOX_TIMEOUT if box_timeout is None else float(box_timeout)
    now = time.time()
    with _lock:
        exp = _cache.get(endpoint)
        if exp and exp > now:
            return True  # 缓存期内免弹窗
    # 缓存外：弹框（互斥，防并发双重弹窗）
    with _box_mutex:
        # 双检查：排队期间可能已被前一个弹窗放行并写入缓存
        with _lock:
            exp = _cache.get(endpoint)
            if exp and exp > time.time():
                return True
        ok = _tk_confirm("安全确认",
                         message, box_timeout)
        if not ok:
            log.info("桌面确认被拒/超时（endpoint=%s）", endpoint)
            return False
        with _lock:
            _cache[endpoint] = time.time() + ttl
        log.info("桌面确认通过（endpoint=%s，TTL %ss）", endpoint, ttl)
        return True
