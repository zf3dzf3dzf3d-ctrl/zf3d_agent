# -*- coding: utf-8 -*-
"""ui.ov-viewer：i缩小整理模式·对话查看窗口（bravo车道 2026-12-06）。

用户令：在 i缩小整理模式（总览态）单击某个对话节点，右侧弹出查看窗口——
完整消息流（含思维链）+ 底部输入框可直接发消息，与普通模式对话框体验一致。

R4「一切皆插件」合规：前端资源经 ctx.ui.mount 走 /plugins-ui/ 下发，
不动 index.html 静态标签。消费点（app-canvas-overview.js 事件层四处钩子）
全为防御式调用（window.ZFOvViewer && ...），disable 本插件 → 优雅降级不报错。

发送/数据真源复用普通模式既有链路：chat.history.push({role:'user',content})
→ App.sendToModel(el, chat)，零新增后端。
"""

def setup(ctx):
    # 范式照抄 plugins/ui.fps-guard/main.py：相对路径含 ui/ 前缀
    ctx.ui.mount("ov-viewer", ["ui/ov-viewer.js"])
    ctx.log.info("ui.ov-viewer mounted at ov-viewer (via /plugins-ui/)")

def teardown(ctx):
    ctx.log.info("ui.ov-viewer teardown")
