from typing import Any  # charlie: annotation_gate 红盘修复 2026-12-05
# -*- coding: utf-8 -*-
"""生成峰控文件桥访问密钥：写入 private\fk_key.txt 并打印。

生成后 fk 接口（files/changes/download/thumb/upload）强制校验
X-FK-Key 请求头，需把打印的 key 配到手机端（峰控 App 文件 Tab）。
删除 private\fk_key.txt 即关闭鉴权，恢复局域网放行。
"""
import os
import secrets

from util_log import get_logger

log = get_logger('gen_fk_key')
BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
p = os.path.join(BASE, 'private', 'fk_key.txt')

def _mask(k) -> Any:
    """日志脱敏：仅保留前4后4，防密钥全文进日志（P0#100/P2#51）"""
    return (k[:4] + '****' + k[-4:]) if len(k) > 8 else '****'

if os.path.exists(p):
    with open(p, 'r', encoding='utf-8') as f:
        k = (f.read() or '').strip()
    log.info('已存在 key（未覆盖，日志脱敏）：%s', _mask(k))
else:
    k = secrets.token_hex(16)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'w', encoding='utf-8') as f:
        f.write(k)
    log.info('已生成 key（日志脱敏）：%s', _mask(k))
log.info('文件位置: %s', p)
# 完整密钥仅控制台一次性输出，不写入日志文件（修复：密钥全文进日志 P0#100/P2#51）
print('X-FK-Key:', k)
log.info('开启后手机端请求需携带请求头  X-FK-Key: <见上方控制台输出或 private/fk_key.txt>；删除该文件即关闭鉴权。')
