# -*- coding: utf-8 -*-
"""T3-D1 内核对话句柄（chat_ctx TLS 通道）——攻坚战役A 2026-12-05 bravo
设计真源：private/记忆/全局/一切皆插件-T3前置设计-内核对话句柄-20261201.md

解决什么：插件工具 exec(args) 拿不到「这次调用来自哪个对话」——协作/画像/记忆类
插件无法做 per-chat 隔离。此前 dual_protocol.py 等调用方只能靠 args 显式塞
chat_id（断链：多数调用方不知道 chat_id）。

怎么用（插件作者视角）：
    from kernel_chatctx import current_chat
    chat_id = current_chat()      # 无上下文时返回 ''，绝不抛异常

线程模型：服务端 ThreadingHTTPServer 每请求独立线程（与 chat_gate.py/db.py/
anthropic_adapter._STREAM_TLS 同款惯例）；调用方 set→exec→finally restore
严格配对，同线程嵌套调用安全（保存 prev 再恢复），跨线程零争用。
"""
import threading

_TLS = threading.local()


def set_current_chat(chat_id):
    """绑定当前线程的对话句柄，返回 restore 函数（调用方 finally 调用）。
    嵌套安全：内部保存旧值，restore 恢复旧值而非清空。"""
    prev = getattr(_TLS, 'chat_id', None)
    _TLS.chat_id = str(chat_id or '')

    def _restore():
        _TLS.chat_id = prev

    return _restore


def current_chat():
    """读当前线程绑定的对话句柄（chat_id 字符串）；无绑定返回 ''。"""
    return str(getattr(_TLS, 'chat_id', '') or '')
