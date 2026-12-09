# -*- coding: utf-8 -*-
"""domain_proxy_routes —— AI 对话代理端点接线修复（2026-12-08，v38）。

背景：2026-11-23 路由自动拆分重构时，对话代理两条端点的分发接线被遗漏
（handler 本体完好保留在 routes/mixin_proxy.py：_handle_proxy L160 /
_handle_proxy_stream L215）。git 铁证：重构前（commit 21d124374e）
api_dispatch_post.py L1106-1117 有直连接线：
    if path == '/api/proxy':        self._handle_proxy()
    if path == '/api/proxy_stream': self._handle_proxy_stream()
丢失症状：CodingPlan智谱等走「朱峰通道/旧代理路径」的模型线路发消息报
「Unknown path: /api/proxy」；chat_pool 探测 fallback 亦依赖此路径。
老版本（≤6.2.0）进程因内存中仍是拆分前完整分发链而正常，新起进程必暴露。

范式：B3 domain_* 样板（domain_dock_models_routes.py 同款）。
"""
from routes.dispatcher import route_post


@route_post('/api/proxy')
def _h_api_proxy_post(self, path, parsed):
    self._handle_proxy()
    return


@route_post('/api/proxy_stream')
def _h_api_proxy_stream_post(self, path, parsed):
    self._handle_proxy_stream()
    return
