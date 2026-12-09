# -*- coding: utf-8 -*-
"""domain_schtasks —— Windows 计划任务查询/启停 API（设置面板「计划任务」区块）。

2026-12-01 bravo：背景是「3 个 ZF_ 计划任务已从旧仓 6.0.0 迁移指向新仓 6.3.0，
用户希望把它们写进帮助避免他人误会系统有问题，并在设置面板隐私上方加开关」。

安全设计：
- 仅允许白名单内 3 个任务（ZF_ 前缀，本项目自建），禁止任意任务名操作；
- 命令参数全部程序内构造（任务名来自白名单），无用户输入拼接进 shell —— 无注入面；
- 查询走 /query 精确列举，不遍历系统全部任务。
"""
import re
import subprocess

from routes.dispatcher import route_get, route_post

# 白名单：本项目自建的 Windows 计划任务（与 6.3.0 调度脚本一一对应）
SCHTASKS_WHITELIST = (
    ('ZF_iNews_RSS_Fetch', 'iNews 新闻抓取（每 6 小时）'),
    ('ZF_HygieneCheck', '代码卫生巡检（每周一 9:30）'),
    ('ZF_RSI_DailyCheckup', 'RSI 体检（每天 9:00）'),
)
_TASK_NAME_RE = re.compile(r'^[A-Za-z0-9_\-]+$')  # 双保险：任务名格式校验


def _run_schtasks(args):
    """执行 schtasks 子命令，返回 (returncode, stdout)。GBK 解码容错。"""
    try:
        r = subprocess.run(
            ['schtasks'] + list(args),
            capture_output=True, timeout=15,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        out = r.stdout.decode('gbk', errors='replace')
        return r.returncode, out
    except Exception as e:
        return -1, str(e)


def _query_one(name):
    """查单个任务状态，返回 dict（不存在时 enabled=None）。"""
    rc, out = _run_schtasks(['/query', '/tn', name, '/fo', 'LIST', '/v'])
    if rc != 0:
        return {'name': name, 'exists': False, 'enabled': None, 'lastResult': None}
    # 中英文 Windows 兼容：zh=「要运行的任务」区块；en="Scheduled Task State: Enabled"
    enabled = (('要运行' in out and '已启用' in out)
               or ('Scheduled Task State' in out and 'Enabled' in out))
    # 「上次运行时间/结果」行（中英文各自匹配）
    m = re.search(r'上次运行时间:\s*([^\r\n]*)', out) or re.search(r'Last Run Time:\s*([^\r\n]*)', out)
    last_time = m.group(1).strip() if m else None
    m2 = re.search(r'上次结果:\s*(\d+)', out) or re.search(r'Last Result:\s*(\d+)', out)
    last_result = int(m2.group(1)) if m2 else None
    return {'name': name, 'exists': True, 'enabled': enabled,
            'lastTime': last_time, 'lastResult': last_result}


@route_get('/api/schtasks/list')
def handle_schtasks_list(handler, path, parsed):
    try:
        items = []
        for name, desc in SCHTASKS_WHITELIST:
            st = _query_one(name)
            st['desc'] = desc
            items.append(st)
        handler._send_json({'ok': True, 'items': items})
    except Exception as e:
        handler._send_json({'ok': False, 'error': str(e)}, 500)
    return True


@route_post('/api/schtasks/toggle')
def handle_schtasks_toggle(handler, path, parsed):
    try:
        body = handler._read_body() or {}
        name = str(body.get('name') or '')
        enable = bool(body.get('enable'))
        if name not in [n for n, _ in SCHTASKS_WHITELIST] or not _TASK_NAME_RE.match(name):
            handler._send_json({'ok': False, 'error': '任务不在白名单内'}, 403)
            return True
        rc, out = _run_schtasks(['/change', '/tn', name, enable and '/enable' or '/disable'])
        if rc != 0:
            handler._send_json({'ok': False, 'error': out.strip() or ('schtasks 退出码 %d' % rc)}, 500)
            return True
        st = _query_one(name)
        handler._send_json({'ok': True, 'item': st})
    except Exception as e:
        handler._send_json({'ok': False, 'error': str(e)}, 500)
    return True
