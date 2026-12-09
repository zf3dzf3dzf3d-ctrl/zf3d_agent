# -*- coding: utf-8 -*-
"""file_tracker.py — D4 文件访问追踪层（charlie 2026-12-06 上下文攻坚·S2 伴生）

对标：Anthropic compaction 官方语义「压缩后携带最近访问的 5 个文件继续工作」
（Effective context engineering for AI agents, 2025-09-29）。
组方案「上下文与长任务管理-世界级攻坚方案-charlie-2026-12-05.md」§六 挂账项：
「Anthropic『5 个最近访问文件』：需要文件访问追踪层（现无），记入 P2 一起考虑」——本模块即该 P2 交付。

设计（零依赖/std-lib only，与 task_ledger/bounded_read 同纪律）：
- 记录侧 record(tool, args, ok)：滚动窗口 LIFO，最多 _MAX_ENTRIES(200) 条，去重提升（同名文件后访问前置）。
- 注入侧 recent_files(n=5)：折叠摘要尾部一行「[最近访问文件]」提示，压缩后 AI 第一时间找回工作现场。
- 持久化 server/data/file_access.json（原子写 .tmp→replace，崩溃安全）。
- 开关 ZF_FILE_TRACKER=0 全层关闭（record 变 no-op，recent_files 返回 ''）。
- 双重容错：模块缺失/异常 → 调用方静默跳过（与 plan_hook/task_ledger 钩子同款纪律）。

handle() 能力面（与 task_ledger 同款）：
  {'action':'record','tool':..,'args':{..},'ok':True}
  {'action':'recent','n':5}
  {'action':'clear'}
"""
import json
import os
import time
import threading

_DIR = os.path.normpath(os.path.join(os.path.dirname(__file__), '..', '..', '..', 'server', 'data'))
_PATH = os.path.join(_DIR, 'file_access.json')
_MAX_ENTRIES = 200
_LOCK = threading.Lock()

# 工具名 → 参数里的路径键（按优先级取第一个命中的键）
_PATH_KEYS = ['path', 'paths', 'file', 'filename', 'target', 'url', 'pattern', 'selector']

# 只追踪这些文件访问类工具（其余工具不产噪音）
_TRACK_TOOLS = {
    'read_file', 'read_lines', 'write_file', 'replace_text', 'move_file',
    'find_files', 'search_in_files', 'tree_dir', 'file_info',
    'browser_control', 'run_code',
}


def _load():
    try:
        with open(_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get('entries'), list):
            return data
    except Exception:
        pass
    return {'entries': []}


def _save(data):
    os.makedirs(_DIR, exist_ok=True)
    tmp = _PATH + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, _PATH)


def _extract_files(tool, args):
    """从工具参数中提取被访问的文件/路径（str 或 list[str]）。"""
    if not isinstance(args, dict):
        return []
    out = []
    for k in _PATH_KEYS:
        v = args.get(k)
        if isinstance(v, str) and v.strip() and not v.strip().startswith('{'):
            out.append(v.strip())
        elif isinstance(v, list):
            out.extend(x.strip() for x in v if isinstance(x, str) and x.strip())
        if out:
            break  # 首个命中键即止（paths 优先于 path 语义由工具自身保证）
    # run_code 特例：从命令文本里扒 path= 参数（read_lines/run_code 组合常见）
    if not out and tool in ('run_code', 'browser_control'):
        code = args.get('code') or args.get('url') or ''
        if isinstance(code, str):
            import re
            m = re.findall(r'(?:path|url)\s*=\s*[\'"]?([^\'"\s]{4,120})', code)
            out = [x for x in m if not x.startswith('http') or tool == 'browser_control'][:3]
    return out[:5]  # 单次调用最多记 5 个路径


def record(tool, args=None, ok=True):
    """记录一次文件访问调用（agent_loop L2120 挂点每轮调用；非追踪工具/关断/异常一律静默）。"""
    if os.environ.get('ZF_FILE_TRACKER', '1').strip() == '0':
        return
    try:
        tool = str(tool or '')
        if tool not in _TRACK_TOOLS:
            return
        files = _extract_files(tool, args if isinstance(args, dict) else {})
        if not files:
            return
        now = time.time()
        with _LOCK:
            data = _load()
            entries = data.get('entries', [])
            for fp in files:
                # 去重提升：同名文件旧条目前置删除，新条目插头部（LIFO）
                entries = [e for e in entries if e.get('file') != fp]
                entries.insert(0, {'file': fp, 'tool': tool, 'ts': now, 'ok': bool(ok)})
            data['entries'] = entries[:_MAX_ENTRIES]
            _save(data)
    except Exception:
        pass  # 追踪层任何异常绝不影响主环


def recent_files(n=5):
    """返回「最近访问文件」注入行（无记录/关断/异常 → ''）。折叠摘要尾部一行。"""
    if os.environ.get('ZF_FILE_TRACKER', '1').strip() == '0':
        return ''
    try:
        n = max(1, min(int(n or 5), 20))
        with _LOCK:
            data = _load()
        entries = [e for e in data.get('entries', []) if e.get('file')]
        if not entries:
            return ''
        lines = []
        for e in entries[:n]:
            age_h = (time.time() - float(e.get('ts') or 0)) / 3600.0
            age_s = ('%.1f小时前' % age_h) if age_h >= 1 else ('%d分钟前' % max(0, age_h * 60))
            lines.append('%s（%s·%s）' % (e['file'], age_s, e.get('tool') or '?'))
        return (u'[最近访问文件] 压缩前你正在操作这些文件（续做前可 read_file 找回现场）：'
                + u'；'.join(lines))
    except Exception:
        return ''


def clear():
    with _LOCK:
        try:
            _save({'entries': []})
        except Exception:
            pass


def handle(params):
    """能力面入口（与 task_ledger.handle 同款）。"""
    p = params if isinstance(params, dict) else {}
    act = str(p.get('action') or 'recent')
    if act == 'record':
        record(p.get('tool'), p.get('args'), p.get('ok', True))
        return {'ok': True, 'action': 'record'}
    if act == 'recent':
        return {'ok': True, 'action': 'recent', 'line': recent_files(p.get('n', 5))}
    if act == 'clear':
        clear()
        return {'ok': True, 'action': 'clear'}
    return {'ok': False, 'error': 'unknown action: %s' % act}
