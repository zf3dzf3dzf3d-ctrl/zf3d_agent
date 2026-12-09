# -*- coding: utf-8 -*-
"""HTTP 路由处理（聚合入口）。

原来 3000+ 行的 HandlerRoutes 已按业务拆分到 routes/ 包：
  mixin_proxy.py     - API 代理（转发第三方 AI 服务 / 流式 SSE / 系统提示词注入）
  mixin_static.py    - 静态文件 / 健康检查 / 版本 / 监控
  mixin_pixel.py     - 像素动画（display / GIF 导出）
  mixin_dispatch.py  - GET/POST/DELETE 路由分发
  mixin_project.py   - 项目文件夹 / 文件系统 / 项目记忆
  mixin_settings.py  - 各类配置 JSON 读写（健康守护 / 循环模式 / 用户设置等）
  mixin_db.py        - /api/db/* 数据库读写
  mixin_hotreload.py - 热更新 SSE / 状态 / 手动重载
  mixin_models.py    - 大模型配置 / 提示词生成
  mixin_backup.py    - 项目备份（zip 快照 / 恢复 / 删除）

扩展方式：新建 mixin_xxx.py（继承 MixinBase），在下方 HandlerRoutes 中追加基类即可。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from routes._shared import *  # noqa: F401,F403  保持原模块级符号对旧引用可见
from routes.mixin_base import MixinBase
from routes.mixin_core import MixinCore
from routes.mixin_proxy import MixinProxy
from routes.mixin_static import MixinStatic
from routes.mixin_pixel import MixinPixel
from routes.mixin_project import MixinProject
from routes.mixin_project_fs import MixinProjectFs
from routes.mixin_refboard import MixinRefboard
from routes.mixin_settings import MixinSettings
from routes.mixin_components import MixinComponents
from routes.mixin_db import MixinDb
from routes.mixin_hotreload import MixinHotreload
from routes.mixin_ui_sync import MixinUiSync
from routes.mixin_models import MixinModels
from routes.mixin_backup import MixinBackup
from routes.mixin_media import MixinMedia
from routes.mixin_ext import MixinExt
from routes.api_dispatch_get import MixinDispatchGet
from routes.api_dispatch_post import MixinDispatchPost
from routes.api_dispatch_delete import MixinDispatchDelete
from routes.mixin_zf3d import Zf3dRoutesMixin
from routes.mixin_gate import MixinGate
from routes.mixin_chat_pool import MixinChatPool
from routes.mixin_trustee import MixinTrustee
from routes.mixin_scenes import MixinScenes
from routes.mixin_table_viewer import MixinTableViewer
from routes.mixin_browser import MixinBrowser
from routes.mixin_demo import MixinDemo
from routes.mixin_novel import MixinNovel
from routes.mixin_docs import MixinDocs
from routes.mixin_comics import MixinComics
from routes.mixin_iappevent import MixinIappEvent
from routes.mixin_convert import MixinConvert
from routes.mixin_trash import MixinTrash
from routes.mixin_workbench import MixinWorkbench
from routes.mixin_avatar import MixinAvatar
from routes.mixin_settings_brain import MixinSettingsBrain
from routes.mixin_webproxy import MixinWebproxy
from routes.mixin_vault import MixinVault
from routes.mixin_loop_s import MixinLoopS
from routes.mixin_jobs import MixinJobs
from routes.mixin_schedule import MixinSchedule
from routes.mixin_hardware import MixinHardware
from routes.mixin_engineering import MixinEngineering
from routes.mixin_notes import MixinNotes
from routes.mixin_tvproxy import MixinTvproxy
from routes.mixin_tv import MixinTv
from routes.mixin_ihome import MixinIhome
from routes.mixin_games import MixinGames
from routes.mixin_video import MixinVideo
from routes.mixin_news import MixinNews
from routes.mixin_image import MixinImage
from routes.mixin_webmarks import _WebmarksMixin
from routes.mixin_iapp import MixinIapp
from routes.mixin_idol import MixinIdol
from routes.mixin_skill import MixinSkill
from routes.mixin_idwatch import MixinIdwatch
from routes.mixin_escape import MixinEscape
from routes.mixin_iauth import MixinIauth
from routes.mixin_restart_ledger import MixinRestartLedger
from routes.mixin_web import MixinWeb


class HandlerRoutes(
    MixinDispatchGet,
    MixinDispatchPost,
    MixinDispatchDelete,
    MixinCore,
    MixinProxy,
    MixinStatic,
    MixinPixel,
    MixinProject,
    MixinProjectFs,
    MixinRefboard,
    MixinSettings,
    MixinComponents,
    MixinDb,
    MixinHotreload,
    MixinUiSync,
    MixinModels,
    MixinBackup,
    MixinMedia,
    MixinExt,
    Zf3dRoutesMixin,
    MixinGate,
    MixinChatPool,
    MixinTrustee,
    MixinScenes,
    MixinTableViewer,
    MixinBrowser,
    MixinDemo,
    MixinNovel,
    MixinDocs,
    MixinComics,
    MixinConvert,
    MixinTrash,
    MixinWorkbench,
    MixinAvatar,
    MixinSettingsBrain,
    MixinWebproxy,
    MixinVault,
    MixinLoopS,
    MixinJobs,
    MixinSchedule,
    MixinHardware,
    MixinEngineering,
    MixinNotes,
    MixinTvproxy,
    MixinTv,
    MixinIhome,
    MixinGames,
    MixinVideo,
    MixinNews,
    MixinImage,
    _WebmarksMixin,
    MixinIapp,
    MixinIappEvent,
    MixinIdol,
    MixinIdwatch,
    MixinEscape,
    MixinIauth,
    MixinRestartLedger,
    MixinWeb,
    MixinSkill,
    MixinBase,
):
    """路由处理（由各 Mixin 组成）"""
    pass

# touch 2026-11-11 12:44
