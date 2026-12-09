# -*- coding: utf-8 -*-
"""browser_engine —— DEPRECATED 兼容壳（第9组-B2 · bravo · 20261206）。

[20261206 第9组-B2 bravo] 修复历史 ImportError 并降级为兼容层：
  原本 import 不存在的 .engine（BrowserEngine）一 import 即崩，本包从未接线。
  活跃浏览器引擎真身 = server/browser_plugin/engine.py（mixin_browser.py L39、
  tools/minimal/backend/browser_control.py L81 均 import 它）。

现有对外承诺（全部真实可用，指向活跃引擎）：
    from browser_engine import DEFAULT_CONFIG, BrowserConfig   # 配置单一真源
    from browser_engine import register_action, get_actions    # → plugin.engine 注册表
    from browser_engine import get_session, list_sessions, close_session
新代码请直接 import browser_plugin.engine；本包仅为历史路径兼容保留。
"""
from browser_plugin.config_core import DEFAULT_CONFIG  # 单一真源 re-export
from .config import BrowserConfig  # noqa: F401 — 兼容旧 API（本包 config.py 兼容壳）
from browser_plugin.engine import (  # noqa: F401 — 注册表真身直通
    register as register_action,
    list_actions as get_actions,
    get_session,
    list_sessions,
    close_session,
)

__all__ = ['DEFAULT_CONFIG', 'BrowserConfig', 'register_action', 'get_actions',
           'get_session', 'list_sessions', 'close_session']
