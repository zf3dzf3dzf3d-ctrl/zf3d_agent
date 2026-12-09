# -*- coding: utf-8 -*-
"""第一层·底片层（正名：IFES = If-Else Store，「如果/否则」缩写）。

用户正名（2026-11-27）：此前误写为 EFS，实为 IFES——底片的本质就是
「如果…否则…」条件分支的原始累积：每条经历都是一次 if(纸命中)
else(升级LLM) 的分支记录；夜间蒸馏把零散 if-else 结晶成决策纸规则表。
append-only 语义不变：底片不涂改，只追加。历史 runs/* 产物文件名保留。
"""
import json
import os
import threading
import time


class IFES:
    """If-Else Store：全部经历逐事件落盘，只追加不改写（底片不涂改）。"""

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._count = 0
        if os.path.exists(path):
            with open(self.path, "r", encoding="utf-8") as f:
                for _ in f:
                    self._count += 1
        else:
            self.append("ifes_birth", {"path": path})

    def append(self, etype, data):
        with self._lock:
            ev = {"seq": self._count, "type": etype, "data": data,
                  "ts": time.time()}
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(ev, ensure_ascii=False) + "\n")
            self._count += 1
        return ev["seq"]

    def replay(self, etype=None):
        """逐事件回放；可按类型过滤。底片→重现经历。"""
        out = []
        if not os.path.exists(self.path):
            return out
        with open(self.path, "r", encoding="utf-8") as f:
            for line in f:
                ev = json.loads(line)
                if etype is None or ev["type"] == etype:
                    out.append(ev)
        return out

    def replay_brief(self, etype=None, limit=12):
        evs = self.replay(etype)
        return " -> ".join("%d:%s" % (e["seq"], e["type"]) for e in evs[:limit])

    def stats(self):
        types = {}
        for ev in self.replay():
            types[ev["type"]] = types.get(ev["type"], 0) + 1
        return types

    def size(self):
        return self._count


# 兼容别名：旧代码 from ifes import EFS 仍可用
EFS = IFES
