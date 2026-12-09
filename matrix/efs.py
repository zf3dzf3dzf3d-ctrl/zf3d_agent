# -*- coding: utf-8 -*-
"""【已正名→ifes.py】底片层真名 IFES = If-Else Store（「如果/否则」缩写）。

本文件降级为兼容 shim：旧代码 `from efs import EFS` 继续可用。
历史 runs/*/efs.jsonl 产物按 append-only 语义保留原文件名不改名。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ifes import IFES

EFS = IFES  # 兼容别名
