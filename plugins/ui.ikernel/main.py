# -*- coding: utf-8 -*-
"""ui.ikernel：i内核 Dock 图标与管理窗口（charlie 2026-12-03）。

用户夜令四要素：图标可见 / 可以使用 / 可派多个干活。
窗口资产 ui/ikernel.js 通过 ZFDockBridge 注册 dock 图标，业务走 /api/ikernel/*
后端进程管理器（server/routes/domain_ikernel.py）驱动 Rust i-kernel-poc.exe 多实例。
"""


def setup(ctx):
    ctx.ui.mount("dock-app", ["ui/ikernel.js"])
    ctx.log.info("ui.ikernel mounted 1 app at dock-app (ikernel)")


def teardown(ctx):
    ctx.log.info("ui.ikernel teardown")
