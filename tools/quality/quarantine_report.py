# -*- coding: utf-8 -*-
"""
隔离台账查询 CLI —— 治理「根层白名单外文件神秘搬走」不可见问题
（组 collab_1796437528731_77c9·bravo 线交付1，2026-12-05）

背景（用户点名问题）：
  入库卫生五查闸门（tools/coding/backend/self_check.py::_guard_hygiene 第⑤查）
  会把根目录白名单外的「新增文件」隔离到 private/rollback_quarantine/ 并从暂存区
  移除+删除工作区副本。隔离动作只发生在自动快照的 commit 进程里，stdout 一行
  print 没人看；而 private/ 目录 HTTP 不可读、read_file 工具也读不了——别的
  agent（和用户）看到的现象就是「文件神秘消失了」，从而误判项目现状。

  本 CLI 把 quarantine.log + 隔离副本目录变成一行命令可查：谁、何时、因什么
  被隔离，副本叫什么名（可手工取回），超龄清扫（48h→zf-trash）也一并可见。

用法：
  python tools/quality/quarantine_report.py            # 摘要：最近 20 条隔离事件
  python tools/quality/quarantine_report.py -n 50      # 最近 50 条
  python tools/quality/quarantine_report.py --active   # 只看仍在隔离区的活副本
  python tools/quality/quarantine_report.py --find 路径片段   # 按原路径搜事件

设计红线：
  - 只读：绝不移动/删除/恢复任何文件（取回是人工动作，留给人判断）；
  - 不 import private/ 下任何东西，日志按文本读；
  - quarantin.log 写入端（self_check._quarantine_worktree）格式：
    '%Y-%m-%d %H:%M:%S | 理由 | 原路径 | 副本名'
"""
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
QUAR_DIR = os.path.join(ROOT, 'private', 'rollback_quarantine')
QUAR_LOG = os.path.join(QUAR_DIR, 'quarantine.log')

# 48h 超龄清扫窗口，与 self_check._QUARANTINE_MAX_AGE_SEC 同源（读不到就取默认）
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from self_check import _QUARANTINE_MAX_AGE_SEC  # noqa: E402
except (ImportError, AttributeError):
    _QUARANTINE_MAX_AGE_SEC = 48 * 3600


def _load_events(limit=None):
    """读 quarantine.log，返回事件列表（旧→新排列，取尾部 limit 条）。"""
    if not os.path.isfile(QUAR_LOG):
        return []
    events = []
    try:
        with open(QUAR_LOG, 'r', encoding='utf-8', errors='replace') as f:
            for line in f:
                line = line.rstrip('\n')
                if not line.strip():
                    continue
                parts = [p.strip() for p in line.split('|')]
                if len(parts) >= 4:
                    events.append({
                        'time': parts[0],
                        'reason': parts[1],
                        'path': parts[2],
                        'copy': parts[3],
                    })
                elif len(parts) >= 2:
                    # 隔离失败行：'%s | 隔离失败 %s | %s | %r' 四段其实也有四段
                    events.append({
                        'time': parts[0],
                        'reason': ' | '.join(parts[1:-2]) or parts[1],
                        'path': parts[-2],
                        'copy': parts[-1],
        })
                else:
                    events.append({'time': parts[0], 'reason': line, 'path': '?', 'copy': '?'})
    except OSError as e:
        print('[quarantine_report] 日志读取失败：%r' % e)
    return events if limit is None else events[-limit:]


def _active_copies():
    """列仍在隔离区的活副本（未被 48h 清扫转移走的）。"""
    out = []
    if not os.path.isdir(QUAR_DIR):
        return out
    now = time.time()
    try:
        names = os.listdir(QUAR_DIR)
    except OSError:
        return out
    for n in names:
        if n == 'quarantine.log':
            continue
        p = os.path.join(QUAR_DIR, n)
        if not os.path.isfile(p):
            continue  # 子目录=人工整理的证据区，不列
        try:
            age_h = (now - os.path.getmtime(p)) / 3600.0
        except OSError:
            continue
        out.append((n, age_h))
    out.sort(key=lambda x: x[1])
    return out


def main():
    args = sys.argv[1:]
    limit = 20
    active_only = False
    find = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == '-n' and i + 1 < len(args):
            limit = int(args[i + 1]); i += 2
        elif a == '--active':
            active_only = True; i +=  1
        elif a == '--find' and i + 1 < len(args):
            find = args[i + 1]; i += 2
        else:
            i += 1
    if active_only:
        copies = _active_copies()
        print('== 隔离区活副本（%d 个，超 %dh 自动转 zf-trash）=='
              % (len(copies), _QUARANTINE_MAX_AGE_SEC // 3600))
        for n, age_h in copies:
            print('  %6.1fh  %s' % (age_h, n))
        if not copies:
            print('  （无——隔离区当前为空）')
        return 0
    events = _load_events(limit)
    if find:
        needle = find.lower()
        events = [e for e in _load_events(None) if needle in e['path'].lower()
                  or needle in e['copy'].lower()]
        print('== 按路径搜索「%s」：%d 条事件 ==' % (find, len(events)))
    else:
        print('== 隔离台账最近 %d 条（全量 %s）=='
              % (limit, os.path.isfile(QUAR_LOG) and '见 quarantine.log' or '无日志'))
    for e in events:
        print('  %s | %s | %s' % (e['time'], e['reason'], e['path']))
        print('      副本: %s' % e['copy'])
    if not events:
        print('  （无隔离事件——没有文件被神秘搬走过）')
        print()
        print('  提示：根层新文件请放 tmp/（探针/调试产物）或登记白名单')
        print('  （tools/coding/backend/_file_protect.py::_ROOT_OK_NAMES；2026-12-07 类24修复起'
              '后缀级免检 _ROOT_OK_EXTS 已删，可执行脚本同样按名单登记）。')
    return 0


if __name__ == '__main__':
    sys.exit(main())
