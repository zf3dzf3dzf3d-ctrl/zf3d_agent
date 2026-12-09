# -*- coding: utf-8 -*-
"""dsh 扩展 stub（2026-11-27 charlie 补）。

历史：extensions/dsh 桥已移除，但 server/hot_reload.py PY_MODULES 仍注册
'../extensions/dsh/__init__.py' → 每次全量热重载必 ModuleNotFoundError →
关键链路判定失败 → DBHandler 永不重建 → 所有新路由钩子无法热生效。

本 stub 让注册表项重新可解析（导入无副作用），恢复热重载全链路。
真正的 dsh 桥回归时直接覆盖本文件即可。
"""
