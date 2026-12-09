# -*- coding: utf-8 -*-
"""domain_dock_models_routes —— 首装双空白修复路由接线件（2026-12-08）。

背景：2026-11-23 路由自动拆分重构时，以下端点的分发接线被遗漏（handler 本体
完好保留在 mixin_models / mixin_iappevent / engines.common.dock_state）：
  - GET/POST /api/models/config   设置页模型列表数据源（丢失→设置页零模型）
  - GET  /api/iapp/cmds           i桌面 Dock 指令轮询（丢失→图标区残缺）
  - GET  /api/iapp/activity       最近活动查询
  - POST /api/iapp/event          前端埋点上报
  - POST /api/iapp/cmd            AI 下达开窗指令
  - POST /api/dock/state-save     i桌面布局落盘（丢失→拖拽排序存不上）
老版本（≤6.2.0）进程因内存中仍是拆分前完整分发链而表现正常，从磁盘新起的
进程（全新安装/升级首启）才暴露——首装环境即「设置零模型 + Dock 空图标」。

范式：B3 domain_* 样板（domain_lab.py / domain_write_ops_post.py）。
"""
from routes.dispatcher import route_get, route_post
from urllib.parse import parse_qs

try:
    from engines.common import dock_state as _dock_state_mod
except ImportError:
    # engines 非包结构时按文件路径直载（模块内 _STATE_FILE 用绝对路径，与导入方式无关）
    import importlib.util as _ilu
    import os as _os
    _p = _os.path.normpath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)),
                                         '..', '..', 'engines', 'common', 'dock_state.py'))
    _spec = _ilu.spec_from_file_location('zf_dock_state_engine', _p)
    _dock_state_mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_dock_state_mod)


# ---------- 模型配置（设置页数据源） ----------

@route_get('/api/models/config')
def _h_api_models_config_get(self, path, parsed):
    self._handle_models_config_get()
    return


@route_post('/api/models/config')
def _h_api_models_config_post(self, path, parsed):
    self._handle_models_config_post()
    return


# ---------- iapp：Dock 指令轮询 / 活动 / 埋点 / 开窗指令 ----------

@route_get('/api/iapp/cmds')
def _h_api_iapp_cmds_get(self, path, parsed):
    self._handle_iapp_cmds_get(qs=parse_qs(parsed.query))
    return


@route_get('/api/iapp/activity')
def _h_api_iapp_activity_get(self, path, parsed):
    self._handle_iapp_activity(qs=parse_qs(parsed.query))
    return


@route_post('/api/iapp/event')
def _h_api_iapp_event_post(self, path, parsed):
    try:
        body = self._read_body()
    except Exception:
        body = None
    self._handle_iapp_event(qs=parse_qs(parsed.query), body=body)
    return


@route_post('/api/iapp/cmd')
def _h_api_iapp_cmd_post(self, path, parsed):
    try:
        body = self._read_body()
    except Exception:
        body = None
    self._handle_iapp_cmd_post(qs=parse_qs(parsed.query), body=body)
    return


# ---------- i桌面布局落盘 ----------

@route_post('/api/dock/state-save')
def _h_api_dock_state_save_post(self, path, parsed):
    try:
        body = self._read_body()
    except Exception:
        body = None
    if not isinstance(body, dict):
        self._send_json({'ok': False, 'error': 'body 必须为 JSON 对象'}, 400)
        return
    self._send_json(_dock_state_mod.dock_state_save(body))
    return
