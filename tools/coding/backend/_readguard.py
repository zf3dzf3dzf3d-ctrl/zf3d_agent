#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
_readguard - 重复读拦截守卫（验证#97 2026-12-04 alpha车道补建）

此前 read.py / read_lines.py 三处 `from tools.coding.backend import _readguard`
全部 try/except 包裹，而本模块从未落盘——import 失败被吞，重复读拦截完全失效
（同一文件反复读白耗上下文，协议承诺的 🔁 提示永远不出现）。

实现口径（与调用方契约一致）：
- should_serve_content(path, read_count, force, chat_id='') -> (serve: bool, note: str|None)
- force=True 一律放行（用户显式要求重读）
- 文件指纹（mtime_ns, size）与上次读到时一致 → 拦截并给 🔁 提示
- 放行时登记最新指纹：本次调用即视为即将读取，下次同指纹未 force 则拦
- 文件被修改（指纹变化）→ 自动放行，符合「确认文件已修改时传 force 重读」协议

【2026-12-05 alpha车道·编辑精度攻坚】会话隔离指纹（v2）：
原实现 _SEEN 为进程级单指纹——server 长驻跨对话保留，新对话窗口的模型
上下文为空、从未见过该文件，却仍被「已读过」误拦（本席实测复现：
本对话首读 replace_text.py / read_file.py 被 🔁 拦截即此 bug）。
v2 改为 path -> {chat_id: sig} 多会话登记：
- 拦截条件收紧为「同一会话(chat_id)读过同一指纹版本」
- 不同会话互不干扰：新会话首读必放行（其上下文确实是空的）
- 同会话重读同版本仍拦（省上下文的原目标不受损）
- chat_id 缺省为空串：旧调用方不传时退化为「任意会话读过即拦」——
  与 v1 行为完全兼容，逐步迁移调用方传 chat_id。
- 每路径最多登记 8 个会话指纹（FIFO 淘汰），防长驻进程字典无限膨胀。

【v2.1 2026-12-05 alpha】登记键归一化：_key()=normcase+abspath（与 _mustread._key 同口径）。
read 侧以「候选命中路径」形态登记（相对输入已拼 project_dir），write 侧 forget_path
传的路径形态可能不同（相对/绝对/大小写）——键不归一时 forget 静默失效、同文件双键并存。
归一后读写两侧必命中同一键；v2.0 的旧裸键条目随进程重启自然消亡（字典内存量级，无害）。
"""

import os
from collections import OrderedDict

# 归一化路径 -> OrderedDict{chat_id: (mtime_ns, size)}，chat 侧 FIFO 上限 8
_SEEN_BY_CHAT = {}


def _key(path):
    """登记键归一化（v2.1）：abspath+normcase，消除读写两侧路径形态差。"""
    return os.path.normcase(os.path.abspath(path))

_CHAT_KEEP = 8


def should_serve_content(path, read_count=0, force=False, chat_id=''):
    """判断是否回正文。返回 (serve, note)。文件不存在时不拦（交由调用方报 File not found）。

    chat_id：调用会话标识（ctx.chat_id）。传了才启用会话隔离；
    不传（=''）时兼容 v1 口径（任意会话读过同版本即拦）。
    """
    try:
        st = os.stat(path)
    except OSError:
        return True, None
    sig = (st.st_mtime_ns, st.st_size)
    key = _key(path)  # 【v2.1】归一化键
    per_chat = _SEEN_BY_CHAT.get(key)
    prev = per_chat.get(chat_id) if per_chat else None
    if force:
        _register(key, chat_id, sig)
        return True, None
    if prev is not None and prev == sig:
        return False, ('🔁 该文件已读过且未变更，重复内容不再返回（节省上下文）。'
                       '确认文件已被修改或必须重读时请传 force: true')
    _register(key, chat_id, sig)
    return True, None


def _register(key, chat_id, sig):
    """登记某会话对某路径某版本的读取（key 已归一）；每路径 chat 数超限 FIFO 淘汰最旧。"""
    per_chat = _SEEN_BY_CHAT.get(key)
    if per_chat is None:
        per_chat = OrderedDict()
        _SEEN_BY_CHAT[key] = per_chat
    if chat_id in per_chat:
        per_chat.move_to_end(chat_id)  # 刷新 LRU 位次
    per_chat[chat_id] = sig
    while len(per_chat) > _CHAT_KEEP:
        per_chat.popitem(last=False)


def forget_path(path):
    """外部（如写侧成功编辑后）可调用：清除该路径全部会话登记，下次读必回正文。
    【v2.1】键经 _key() 归一化，与读侧登记键必命中同一字典槽（v2.0 莻键直 pop
    会因路径形态差静默失效）。"""
    _SEEN_BY_CHAT.pop(_key(path), None)


def freshness_warn(path):
    """【F2 新鲜度检测·编辑精度二期 bravo 2026-12-05】读取后外部改动检测。

    语义：读侧 _register 登记了「某会话读到某版本(mtime_ns,size)」；编辑前比对
    当前文件指纹与登记指纹——不一致 = 文件在 AI 读取后被外部（用户/其他进程/其他
    AI 席）改过，此时 AI 凭陈旧记忆构造的 old_text 可能已失效（Aider 同款守卫，
    防「读过→外部改→AI 凭旧图改错位」）。一致或无登记 → 返回 None（静默，零打扰）。
    纯检查不改状态（不登记不清除），供编辑工具预检调用。
    """
    try:
        st = os.stat(path)
    except OSError:
        return None  # 文件不存在/不可达：交给后续正常流程报错，本层不越权
    sig = (st.st_mtime_ns, st.st_size)
    entry = _SEEN_BY_CHAT.get(_key(path))
    if not entry:
        return None  # 本会话从未读过 → 无陈旧记忆风险，静默放行
    stale = [cid for cid, s in entry.items() if s != sig]
    if not stale:
        return None  # 指纹一致：读取后无外部改动，静默放行
    return ('新鲜度警告: 文件在 AI 读取后已被外部修改（指纹变化，涉及会话 %d 个）'
            '——old_text 可能基于陈旧内容构造，建议先 read_file 重读确认再编辑' % len(stale))
