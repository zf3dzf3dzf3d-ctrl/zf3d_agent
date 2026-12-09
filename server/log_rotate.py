from typing import Any  # charlie: annotation_gate 红盘修复 2026-12-05
# -*- coding: utf-8 -*-
"""【fix2#119/#120/#122/#137 2026-12-04】统一有界追加日志助手。

append_capped(path, line)：追加一行；文件超 max_bytes 时原子轮转为只保留
末尾 keep_bytes 的截断版（os.replace 原子替换，丢最旧保最新）。
进程内线程安全（模块锁）；所有异常吞掉——日志故障绝不影响业务主流程。
"""
import os
import threading

_LOCK = threading.Lock()


def append_capped(path, line, max_bytes=2 * 1024 * 1024, keep_bytes=512 * 1024) -> Any:
    """有界追加：超限只保留末尾 keep_bytes。"""
    try:
        d = os.path.dirname(str(path))
        if d:
            os.makedirs(d, exist_ok=True)
        with _LOCK:
            try:
                if os.path.exists(path) and os.path.getsize(path) > max_bytes:
                    with open(path, 'r', encoding='utf-8', errors='replace') as f:
                        f.seek(-keep_bytes, os.SEEK_END)
                        tail = f.read()
                    tmp = str(path) + '.tmp'
                    with open(tmp, 'w', encoding='utf-8') as f:
                        f.write(tail)
                    os.replace(tmp, path)
            except Exception:
                pass  # 轮转失败退化为普通追加
            with open(path, 'a', encoding='utf-8') as f:
                f.write(line)
    except Exception:
        pass
