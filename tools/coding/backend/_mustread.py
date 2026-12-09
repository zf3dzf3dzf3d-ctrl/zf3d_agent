# -*- coding: utf-8 -*-
"""改必读闸门（2026-09-21）：写入/替换成功的文件，必须被 read/read_lines 回读一次，
否则 task_complete 会被拒绝，防止「改完就不管、不看结果」。

机制：
  - write / replace_text 成功写入 → _mustread.mark(path) 登记待确认；
  - read / read_lines 成功返回文件内容（经 _readguard 放行）→ _mustread.mark_read(path) 销账；
  - task_complete 时若仍有待确认文件且 success=true → 返回 ok=false，要求先回读再收尾。
  - 进程级缓存，重启自然清空（放行，安全方向）；只读确认，不阻断读写本身。
"""
import os
import threading

# {abs_path: {'mtime': float, 'tool': str, 'chat_id': str}}
_PENDING = {}
_LOCK = threading.Lock()


def _key(path):
    return os.path.normcase(os.path.abspath(path))


def mark(path, tool='', chat_id=''):
    """写入/替换成功后登记待确认文件。"""
    try:
        mt = os.path.getmtime(path)
    except OSError:
        mt = 0.0
    with _LOCK:
        _PENDING[_key(path)] = {'mtime': mt, 'tool': tool, 'chat_id': chat_id or ''}


def mark_read(path, content_chars=None, chat_id='', min_chars=200):
    """回读到该文件内容后销账（read/read_lines 放行内容时调用）。

    【fix2#96 2026-12-04 delta车道】新增 content_chars/chat_id 参数：
    - content_chars：本次真实回读的字符数，小于 min_chars 不销账（防读1行糊弄）；
    - chat_id：调用会话标识，与登记会话不一致不销账（防跨会话互销）。
    老调用方（不传参）保持原语义兼容。
    """
    _key_abs = _key(path)
    with _LOCK:
        ent = _PENDING.get(_key_abs)
        if ent is None:
            return
        # 【fix2#96 2026-12-04 delta车道】销账三重校验（审计#96：读1行/截断回读即销账、
        # 任意会话可销任意会话的账）：
        # ① 最小阅读量：content_chars < min_chars（默认200字）不销账——防止读1行/截断
        #    回读糊弄；read/read_lines 真实读到足够内容才传参放行；
        # ② 会话绑定：调用方传 chat_id 时必须与登记会话一致才销账（跨会话不互销）；
        # ③ mtime 一致：登记后文件又被写入（mtime 变了）视为新改动，保留待确认。
        if content_chars is not None and content_chars < min_chars:
            return
        if chat_id and ent.get('chat_id') and chat_id != ent.get('chat_id'):
            return
        try:
            cur_mt = os.path.getmtime(path)
        except OSError:
            cur_mt = 0.0
        reg_mt = ent.get('mtime') or 0.0
        if reg_mt and cur_mt and abs(cur_mt - reg_mt) > 1e-6:
            return
        _PENDING.pop(_key_abs, None)


def pending():
    """返回仍待确认的文件列表 [{path, tool}]（清理已不存在的）。"""
    with _LOCK:
        dead = [k for k in _PENDING if not os.path.isfile(k)]
        for k in dead:
            _PENDING.pop(k, None)
        return [{'path': k, 'tool': v.get('tool', '')} for k, v in _PENDING.items()]
