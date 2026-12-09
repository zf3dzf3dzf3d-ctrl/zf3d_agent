# -*- coding: utf-8 -*-
"""domain_zf3d_routes —— zf3d 全端点接线修复件（2026-12-08 v37）。

背景：2026-11-23 路由自动拆分重构时，zf3d 域的分发接线被遗漏（handler 本体
完好保留在 mixin_zf3d / zf3d_login / zf3d_relay），api_dispatch_get/post 的
if-elif 巨链里只留下 stub（'zf3d module removed'）。后果：
  - 老版本（<=6.2.0）进程内存中仍是拆分前完整分发链 -> 一切正常；
  - 从磁盘新起的进程（全新安装/升级首启）-> 全部 zf3d 端点落 stub。
    表现：朱峰模型「开通失败：zf3d module removed」、签到/状态/心跳全灭。

接线清单（前端 9 条在用端点，来源 grep public/js）：
  GET  /api/zf3d/ai-token           开通朱峰模型（api-key-quick-dialog）
  GET  /api/zf3d/status             登录/签到状态（顶栏/气泡轮询）
  GET  /api/zf3d/ai-balance         AI 余额
  GET  /api/zf3d/identity-ticket    身份票签发
  GET  /api/zf3d/remote_sync        手机峰控同步
  POST /api/zf3d/checkin            签到
  POST /api/zf3d/login              登录
  POST /api/zf3d/relay-proxy        中转代理（db.js 查看答案）
  POST /api/zf3d/heartbeat-config   心跳配置保存

范式：B3 domain_* 样板（domain_dock_models_routes.py v36 同款）。
不接线（无独立前端调用方，保持 stub 语义）：logo-img、heartbeat-status。
"""
from routes.dispatcher import route_get, route_post
from urllib.parse import parse_qs


# ---------- GET 类 ----------

@route_get('/api/zf3d/ai-token')
def _h_api_zf3d_ai_token(self, path, parsed):
    self._handle_zf3d_ai_token()
    return


@route_get('/api/zf3d/status')
def _h_api_zf3d_status(self, path, parsed):
    self._handle_zf3d_status()
    return


@route_get('/api/zf3d/ai-balance')
def _h_api_zf3d_ai_balance(self, path, parsed):
    self._handle_zf3d_ai_balance()
    return


@route_get('/api/zf3d/identity-ticket')
def _h_api_zf3d_identity_ticket(self, path, parsed):
    self._handle_zf3d_identity_ticket()
    return


@route_get('/api/zf3d/remote_sync')
def _h_api_zf3d_remote_sync(self, path, parsed):
    self._handle_zf3d_remote_sync(qs=parse_qs(parsed.query))
    return


# ---------- POST 类 ----------

@route_post('/api/zf3d/checkin')
def _h_api_zf3d_checkin(self, path, parsed):
    self._handle_zf3d_checkin()
    return


@route_post('/api/zf3d/login')
def _h_api_zf3d_login(self, path, parsed):
    self._handle_zf3d_login()
    return


@route_post('/api/zf3d/relay-proxy')
def _h_api_zf3d_relay_proxy(self, path, parsed):
    self._handle_zf_relay_proxy()
    return


@route_post('/api/zf3d/heartbeat-config')
def _h_api_zf3d_heartbeat_config(self, path, parsed):
    self._handle_zf3d_heartbeat_config()
    return
