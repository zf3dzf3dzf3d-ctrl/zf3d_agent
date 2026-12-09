# -*- coding: utf-8 -*-
"""route.kernel-syscall 入口（fix3#14 补齐 fix2 漏交付的入口文件）。

载入 kernel_syscall_routes（装饰器注册即生效）；
端点自带 _local_only 守卫（仅 127.0.0.1/::1/localhost 可调）。
"""
import os
import sys


def setup(ctx):
    _here = os.path.dirname(os.path.abspath(__file__))
    if _here not in sys.path:
        sys.path.insert(0, _here)
    import kernel_syscall_routes  # noqa: F401  导入即注册
    ctx.log.info("route.kernel-syscall: registered (fix3#14)")


def teardown(ctx):
    ctx.log.info("route.kernel-syscall teardown（注册栈恢复原接线）")
