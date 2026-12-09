# -*- coding: utf-8 -*-
"""ui.fps-guard：FPS 全局守卫/自动降级真源（FPS攻坚战·二批 2026-12-05 alpha）。

R4「一切皆插件」收编：原 public/js/zf-fps-guard.js 静态标签迁移为插件下发，
index.html 静态 <script> 预算 237→236 回绿。
12+ 处 window.FpsGuard.allow 消费点全为防御式调用（window.FpsGuard && ...），
插件挂载晚到无碍；disable 本插件 → ui_mounts 不含声明 → 前端不注入 →
消费点短路跳过（优雅降级，不报错）。
"""

def setup(ctx):
    # 声明走 /plugins-ui/ 静态通道（相对路径含 ui/ 前缀），范式照抄 plugins/ui.demo/main.py
    ctx.ui.mount("fps-guard", ["ui/fps-guard.js"])
    ctx.log.info("ui.fps-guard mounted at fps-guard (via /plugins-ui/)")

def teardown(ctx):
    ctx.log.info("ui.fps-guard teardown")
