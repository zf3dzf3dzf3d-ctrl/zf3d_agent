# -*- coding: utf-8 -*-
"""ui.dockapps-gameasset：Dock 程序「i游戏素材」声明型插件。

照 ui.dockapps-basic 模式：薄壳启动器（createAppWindow + 懒加载 zf-app-gameasset.js），
经 ZFDockBridge 扩展面取 dock 内部工具；窗口逻辑全在 public/js/zf-app-gameasset.js。
配套后端插件 route.gameasset（/api/gameasset/*）。
disable 本插件 → ui-mounts 不再注入 → 图标消失；已开窗口刷新即清。
"""
import os


def setup(ctx):
    ctx.ui.mount("dock-app", ["ui/dockapps-gameasset.js"])
    ctx.log.info("ui.dockapps-gameasset mounted gameasset-app at dock-app")


def teardown(ctx):
    ctx.log.info("ui.dockapps-gameasset teardown")
