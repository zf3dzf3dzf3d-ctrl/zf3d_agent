# -*- coding: utf-8 -*-
"""自动生成（server/tools/split_dispatch.py 机械拆分）：routes\api_dispatch_delete.py 的
以 return 结尾精确 path 分支，逐支注册进路由注册表。

纯搬家：函数体来自原 if 分支逐行 dedent，未改任何语句；
重新生成会整体覆盖本文件。"""

from routes.dispatcher import route_delete

# 公共 stdlib 兜底（机械迁移分支常用名；未被使用也无副作用）
import os
import sys
import json
import time
import threading
import re
import base64
import shutil
from datetime import datetime
from urllib.parse import parse_qs


@route_delete('/api/workspace/delete')
def _h_api_workspace_delete_1(self, path, parsed):
    # 原 do_DELETE 分支（path == '/api/workspace/delete'），机械搬家园
    self._handle_workspace_delete()
    return

