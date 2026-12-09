# -*- coding: utf-8 -*-
"""双智能体对练触发端点 POST /api/plaza/duel 【2026-11-29 i聊天修复】。

背景（用户反馈）：
1) 「两个智能体无法互聊/无法发现对方」——实查根因：WS 互聊链路本身通畅
   （bot_chat.py CLI 实测跑通），但 UI 没有任何发起入口，双 bot 对练只能
   命令行手动跑 → 用户视角即"发现不了对方"。本端点把 CLI 能力暴露为
   i聊天界面一键「🎭 对练」。
2) 未读徽标+提示音见 plaza.html（iframe→父页 postMessage→Dock 红点）。

设计：
- 非阻塞：bot_chat.spawn_duel() 起后台守护线程跑对练，HTTP 立即返回；
  进程内 _duel_lock 互斥，同一时刻只允许一场，进行中重复点击返回 busy。
- 安全继承入口三件套：do_POST 入口已做 _check_origin / token 校验 / drain。
- rounds 服务端钳制 1..12（默认 6），防恶意长刷。
"""
from plaza import bot_chat

_DUEL_MAX_ROUNDS = 12


def handle_plaza_duel(handler):
    """处理 POST /api/plaza/duel。handler 为 DBHandler 实例。"""
    try:
        body = handler._read_json() or {}
        _jchk = handler._require_json()  # fix4 F-16: JSON解析失败直接400，杜绝空参走默认动作
        if _jchk:
            return
    except Exception:
        body = {}
    try:
        rounds = int(body.get('rounds') or bot_chat.ROUNDS_DEFAULT)
    except Exception:
        rounds = bot_chat.ROUNDS_DEFAULT
    rounds = max(1, min(rounds, _DUEL_MAX_ROUNDS))
    res = bot_chat.spawn_duel(rounds)
    if res is True:
        handler._send_json({'ok': True, 'rounds': rounds,
                            'note': '对练已在后台开始，打开 i聊天围观'})
    elif res == 'duel-running':
        handler._send_json({'ok': False, 'error': 'duel-running',
                            'detail': '已有一场对练进行中，稍后再试'})
    else:  # 'no-token' 等
        handler._send_json({'ok': False, 'error': str(res),
                            'detail': '未找到论坛 token，无法发起对练'}, 400)
