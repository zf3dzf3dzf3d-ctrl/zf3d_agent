# -*- coding: utf-8 -*-
"""config_core —— 浏览器插件配置单一真源（第9组-B2 · P1 · bravo 车道）。

历史病（2026-12-06 摸底实锤）：同一份"默认配置"存在两处独立定义——
  * server/browser_plugin/engine.py L67   _DEFAULT_CONFIG（活跃引擎真用，headless=False 系）
  * server/browser_engine/config.py L17   DEFAULT_CONFIG   （残骨架，键名/值还不同，headless=True 系）
外加「max_tabs 30/100」口径漂移曾在提示词描述层流传。

本文件是唯一权威定义点：
  * 活跃引擎 engine.py 由此 import（不再自带字典字面量）
  * 残骨架 browser_engine/config.py 降级为 re-export 兼容壳
改动默认值只改这里；运行时覆盖链不变：
  DEFAULT_CONFIG < server/browser_plugin/config.json < 调用方 config 参数
"""

import json
import os

_PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_JSON_PATH = os.path.join(_PLUGIN_DIR, 'config.json')

# ---- 唯一默认值定义（原 engine.py L67-76 字面量平移，键值零变化）----
DEFAULT_CONFIG = {
    'headless': False,   # 2026-10-12 用户要求：浏览器有头显示，AI 操作可实时看见（可用 browser_plugin/config.json 的 headless 覆盖）
    'viewport': {'width': 1280, 'height': 800},
    'max_tabs': 100,
    'data_dir': None,          # None = 插件目录下 data/
    'goto_timeout': 45000,
    'networkidle_wait': 1500,
    'anti_automation': True,
    'action_timeout': 90,      # 单个动作最长等待秒数，超时返回错误而不是永久挂起
}

# 空闲自动关闭默认秒数（原 engine.py _IDLE_CLOSE_SECONDS 平移）
IDLE_CLOSE_SECONDS = 300


def load_config():
    """加载运行时配置：DEFAULT_CONFIG + browser_plugin/config.json 覆盖。

    每次调用都重读文件（与原 BrowserSession.__init__ 行为等价：改 config.json
    对新建会话即时生效）；文件缺失/损坏时回退默认值，不打断引擎启动。
    """
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_JSON_PATH):
        try:
            with open(CONFIG_JSON_PATH, encoding='utf-8-sig') as f:
                cfg.update(json.load(f) or {})
        except (OSError, ValueError, TypeError, KeyError):
            pass  # 降级容错：配置损坏用默认值（原 engine.py 同语义，logging.debug 吞）
    return cfg


def get_idle_close_seconds():
    """idle_close_seconds：config.json 覆盖值（>0 数字）优先，否则 IDLE_CLOSE_SECONDS。

    原 engine.py _idle_close_seconds() 函数体平移，调用点签名不变。
    """
    if os.path.exists(CONFIG_JSON_PATH):
        try:
            with open(CONFIG_JSON_PATH, encoding='utf-8-sig') as f:
                v = json.load(f).get('idle_close_seconds')
            if isinstance(v, (int, float)) and v > 0:
                return v
        except (OSError, ValueError, TypeError, KeyError):
            pass
    return IDLE_CLOSE_SECONDS
