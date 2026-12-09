# -*- coding: utf-8 -*-
"""provider 注册表 —— 可插拔设计。新增引擎：写一个文件、import 并注册即可。"""
import threading

_lock = threading.Lock()
_registry = {}
_active = None          # 当前 provider 实例（None = 未初始化/被禁用）


class BaseProvider:
    """流式 TTS provider 基类。子类实现 synthesize_stream。"""
    name = 'base'

    def available(self):
        """是否可用（如是否配置了 key）。"""
        return False

    def synthesize_stream(self, text, voice=None, rate=100):
        """生成器，逐段产出 mp3 bytes。阻塞在生成器内是安全的（worker 线程）。"""
        yield b''


def register(provider):
    with _lock:
        _registry[provider.name] = provider
    return provider


def get(name=None):
    """按名字取 provider；不传名字返回第一个 available 的；都没有返回 None。"""
    with _lock:
        if name:
            p = _registry.get(name)
            return p if (p and p.available()) else None
        for p in _registry.values():
            try:
                if p.available():
                    return p
            except Exception:
                continue
        return None


def names():
    with _lock:
        return list(_registry.keys())


def set_active(p):
    global _active
    with _lock:
        _active = p


def active():
    with _lock:
        return _active


def stop_requested():
    """【M2】停止令牌透传：供 provider 生成器内自查（如 edge.py 逐帧查停）。"""
    try:
        from .. import queue as _tq
        return _tq.stop_requested()
    except Exception:
        return False


# 【M2 TTS 去单点】链式回退顺序：付费主路 → 免费兜底 → 静默终局
FAILOVER = ('volc', 'edge', 'null')


def chain(prefer=None):
    """按 FAILOVER 顺序返回当前可用 provider 列表（prefer 显式插队最前）。
    worker 逐跳尝试：首块前失败静默降级，已播出后失败广播 error 终止。"""
    order = ([prefer] if prefer else []) + list(FAILOVER)
    out, seen = [], set()
    with _lock:
        for nm in order:
            if nm in seen:
                continue
            seen.add(nm)
            p = _registry.get(nm)
            if p is None:
                continue
            try:
                if p.available():
                    out.append(p)
            except Exception:
                continue
    return out


# —— 导入即注册所有内置 provider ——
from . import volc as _volc      # noqa: E402,F401
from . import edge as _edge      # noqa: E402,F401  【M2】免费兜底第二跳
from . import null as _null      # noqa: E402,F401
