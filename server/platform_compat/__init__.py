# -*- coding: utf-8 -*-
"""平台兼容层（L0 gate）——平铺治理试点：server/platform_compat.py 迁此为包。

分层（试点方案 §分层模型）：
  gate.py      L0 纯原语，只依赖 stdlib
  __init__.py  平铺时代公共 API 全量再导出（server/ 顶层模块 `from platform_compat import py_exe` 零改动继续工作）

迁移安全：legacy 原文全文保底于 server/platform_compat/_legacy.py。
"""
from platform_compat.gate import (
    IS_WIN, IS_MAC, IS_LINUX,
    machine_guid, py_exe, screen_size, lock_file, unlock_file,
)

__all__ = [
    'IS_WIN', 'IS_MAC', 'IS_LINUX',
    'machine_guid', 'py_exe', 'screen_size', 'lock_file', 'unlock_file',
]
