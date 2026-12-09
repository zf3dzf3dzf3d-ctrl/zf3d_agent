# -*- coding: utf-8 -*-
"""
server/plugin_sidecar.py - sidecar 兼容垫片（P2/E 件 bravo 2026-12-05）

唯一真源 = extensions/plugin_sidecar.py（alpha 实现：RPC 代理 ctx 白名单面 +
kernel_mgr 接线 + enable/call/disable/status 生命周期管理）。
本垫片消除「server/plugin_sidecar」与「extensions/plugin_sidecar」双源同名冲突：
server 域名下 import 时转发到唯一真源，防 sys.path 顺序坑。
"""

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_EXT = _os.path.join(_ROOT, 'extensions')
if _EXT not in _sys.path:
    _sys.path.insert(0, _EXT)

from extensions.plugin_sidecar import (  # noqa: F401
    SidecarError,
    SidecarTimeout,
    enable_sidecar,
    disable_sidecar,
    call_sidecar,
    sidecar_status,
    shutdown_all,
    manifest_wants_sidecar,
)

CALL_TIMEOUT = 30.0


def stats():
    """诊断面（对齐 alpha 版 sidecar_status）。"""
    return sidecar_status()
