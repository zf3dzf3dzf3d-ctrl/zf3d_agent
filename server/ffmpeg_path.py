from typing import Any  # charlie: annotation_gate 红盘修复 2026-12-05
# -*- coding: utf-8 -*-
"""【fix2#210 2026-12-04】ffmpeg 路径单源解析：env ZF_FFMPEG > private/port.json
（ffmpeg_path 字段）> 默认 C:\\ffmpeg\\bin\\ffmpeg.exe。server/routes/domain_music.py
与 plugins/route.music/music_routes.py 两个副本统一走本模块，不再各自硬编码（防分叉复发）。"""
import json
import os

# 跨平台默认值【bravo 2026-12-05 跨平台攻坚】：Windows 沿用 C:\ffmpeg\bin\ffmpeg.exe；
# Linux/macOS 无此固定路径，回退裸名 'ffmpeg' 由 subprocess 沿 PATH 查找（env/port.json 覆盖逻辑不变）。
_DEFAULT = os.path.join('C:' + os.sep, 'ffmpeg', 'bin', 'ffmpeg.exe') if os.name == 'nt' else 'ffmpeg'  # 【盘符治理 2026-12-05 alpha】默认值拼接写法，env/which 优先在前


def resolve() -> Any:
    v = (os.environ.get('ZF_FFMPEG') or '').strip()
    if v:
        return v
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        with open(os.path.join(root, 'private', 'port.json'), encoding='utf-8-sig') as f:
            v = str(json.load(f).get('ffmpeg_path') or '').strip()
            if v:
                return v
    except Exception:
        pass
    # 【盘符治理 2026-12-05 alpha】默认值前先探 PATH（ffmpeg 已入 PATH 的机器直接用）
    # 【吞异常治理 2026-12-06 charlie】shutil.which 内部已吞 OSError（找不到返回 None 不抛），
    # 此处 try 无现实可抛面，去壳直调。
    if os.name == 'nt':
        import shutil as _sh
        w = _sh.which('ffmpeg.exe') or _sh.which('ffmpeg')
        if w:
            return w
    return _DEFAULT
