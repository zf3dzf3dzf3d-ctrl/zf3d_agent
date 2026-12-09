# -*- coding: utf-8 -*-
"""browser_engine —— DEPRECATED 兼容壳（第9组-B2 · bravo · 20261206）。

历史：本包曾按「engine.py/registry.py/actions.py/config.py」蓝图搭骨架，
但从未接线（__init__.py import 不存在的 .engine，一 import 即崩）；
活跃引擎真身是 server/browser_plugin/（mixin_browser.py 与工具层均 import 它）。

[20261206 第9组-B2 bravo] 降级为兼容壳：
  * DEFAULT_CONFIG / BrowserConfig 不再在此处另起一套定义（消除 max_tabs
    30/100 双源打架），统一 re-export 自 browser_plugin.config_core 单一真源；
  * BrowserConfig 保留旧 API（dict 子类 + 属性访问 + reload_file/save），
    配置文件仍读 server/browser_engine_config.json（历史路径不变）；
  * browser_engine.engine 模块不存在，新代码请直接用 browser_plugin.engine。
"""
import json
import os

from browser_plugin.config_core import DEFAULT_CONFIG  # 单一真源 re-export

_SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(_SERVER_DIR, 'browser_engine_config.json')

__all__ = ['DEFAULT_CONFIG', 'BrowserConfig']


class BrowserConfig(dict):
    """dict 子类：支持属性访问，未设置的字段回落默认值（兼容壳，API 不变）。"""

    def __init__(self, overrides=None):
        super().__init__(DEFAULT_CONFIG)
        self.update(overrides or {})
        self.reload_file()

    def __getattr__(self, k):
        try:
            return self[k]
        except KeyError:
            raise AttributeError(k)

    def reload_file(self):
        """从 browser_engine_config.json 合并覆盖项（文件不存在则忽略）。"""
        if os.path.exists(CONFIG_PATH):
            try:
                with open(CONFIG_PATH, 'r', encoding='utf-8-sig') as f:
                    self.update(json.load(f))
            except (OSError, ValueError, TypeError):
                pass
        return self

    def save(self):
        with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(self, f, ensure_ascii=False, indent=2)
        return self
