# -*- coding: utf-8 -*-
"""写/触发类端点的 POST 注册（2026-11-23 GET写操作迁POST 安全整改）。

背景：这些端点原先只注册了 GET——GET 写操作可被浏览器预取/<img>跨站触发
（无 Origin 头直穿 _check_origin），与历史免token缺陷叠加曾构成整站攻击面。
本轮将 GET 注册删除、逻辑原样迁到 POST；GET 侧在 domain_legacy_get.py 留有
迁移注释。前端调用方已同步改为 POST（app-backup/app-undo/app-zf3d/
chatbox-00/zf-app-escape）。

不含 /api/iapp/dispatch：其"GET 读 + POST 写"为文档化协议
（mixin_iapp.py usage 字段），AI 工具链 server/engines/common/iapp_tools.py
依赖 GET 读通道，保持不动。confirmed 仅由 syscall 人工审批通道供值，
请求/模型自填值被忽略（iapp_tools 统一确认原语，2026-11-23）。
"""
from routes.dispatcher import route_post
from urllib.parse import parse_qs


@route_post('/api/models/refresh')
def _h_api_models_refresh_post(self, path, parsed):
    """触发一次大模型配置与官网同步（原 GET 逻辑原样迁入）。"""
    # 【fix3#215 2026-12-05 charlie】管理触发操作补确认门：X-Confirm: yes 头
    # （对齐 external_router/mixin_gate 的 X-Confirm 防CSRF范式）或 body confirm=true
    # （兼容 fix2 已上线的 5 处前端调用方 app-canvas/app-zf3d/chatbox-00/01）。
    _xc = ''
    try:
        _xc = str(self.headers.get('X-Confirm') or '').strip().lower()
    except Exception:
        _xc = ''
    try:
        _b = self._read_body()
    except Exception:
        _b = None
    _body_ok = isinstance(_b, dict) and bool(_b.get('confirm'))
    if _xc != 'yes' and not _body_ok:
        self._send_json({'ok': False,
                         'error': '管理触发操作需确认：请求头 X-Confirm: yes 或 body {confirm:true}'}, 403)
        return
    try:
        import zf_model_sync
        r = zf_model_sync.sync()
        self._send_json(r)
    except Exception as e:
        self._send_json({'ok': False, 'err': str(e)}, 500)
    return


def _write_confirm(self):
    """【v52 #215 收敛 2026-12-04】open-folder 写端点服务端门禁（与插件版 _local_confirm
    同语义：本机来源 + confirm；另接受 X-Confirm: yes 头对齐 fix3 范式）。body 有
    _cached_body 缓存，先读不破坏后续 mixin 的二次读取。"""
    try:
        ip = str(self.client_address[0] or '')
    except Exception:
        ip = ''
    if ip not in ('127.0.0.1', '::1', 'localhost'):
        self._send_json({'ok': False, 'error': 'local only'}, 403)
        return False
    try:
        _xc = str(self.headers.get('X-Confirm') or '').strip().lower()
    except Exception:
        _xc = ''
    if _xc == 'yes':
        return True
    try:
        _b = self._read_json()
    except Exception:
        _b = {}
    if isinstance(_b, dict) and _b.get('confirm'):
        return True
    self._send_json({'ok': False,
                     'error': '写端点需确认：X-Confirm: yes 头或 body {confirm:true}'}, 403)
    return False


@route_post('/api/workspace/open-folder')
def _h_api_workspace_open_folder_post(self, path, parsed):
    if not _write_confirm(self):
        return
    self._handle_workspace_open_folder()
    return


@route_post('/api/backup/open-folder')
def _h_api_backup_open_folder_post(self, path, parsed):
    if not _write_confirm(self):
        return
    self._handle_backup_open_folder()
    return


@route_post('/api/tv/refresh')
def _h_api_tv_refresh_post(self, path, parsed):
    self._handle_tv_refresh()
    return


@route_post('/api/escape/new')
def _h_api_escape_new_post(self, path, parsed):
    """开新局：difficulty 走 JSON body，query 参数兼容保留（body 优先）。"""
    try:
        body = self._read_body() or {}
    except Exception:
        body = {}
    qs = parse_qs(parsed.query)
    if isinstance(body, dict):
        for k, v in body.items():
            qs[k] = [str(v)]
    self._handle_escape_new(qs)
    return
