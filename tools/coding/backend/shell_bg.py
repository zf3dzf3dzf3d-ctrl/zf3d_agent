#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shell_bg - 后台 Shell 任务会话管理（对标业界 BashOutput/KillShell 后台任务模式）

解决痛点：run_code 同步执行单命令最长 120s，长任务（构建/训练/批量下载/长测试套件）
会被超时截断且无法断续观察。本工具把长命令转入后台会话：
  start 立即返回 task_id → poll 增量读新输出 → read 取全量/尾段 → kill 中止 →
  list/gc 管理生命周期。AI 可在长任务运行期间继续干别的，轮询收割结果。

【v2 三期升级 2026-12-05 · 对标世界先进】
  [S] 跨重启持久恢复（对标 tmux detach/attach）：会话元数据落盘
      server/data/shell_bg_sessions.json；服务重启后首次调用时自动 restore——
      running 状态经 PID 存活校验（PID 活→保持 running 可继续收割输出已断标记
      output_lost；PID 死→标 interrupted），kill 对 interrupted 也可清残留进程树
      （防孤儿），gc 清档案同步删落盘记录。输出缓冲不持久（管道随进程死亡断开，
      restored 任务 bytes 保留元数据、read 返回空并注明）。
  [T] 自适应超时推荐（对标 systemd Budgeting/自适应超时实践）：按命令签名
      （首 token+长度桶）记录历史耗时（持久化，保留最近 20 样本），start 返回
      suggested_timeout=p95×1.5（钳 [MIN_DURATION, MAX_DURATION_CAP]）；任务结束时
      自动回写耗时样本。
  [F] 输出流检索（对标 tmux capture-pane -S/-E + grep 过滤）：read 支持
      grep（正则，返回匹配行+行号，上限 MAX_GREP_LINES）与 tail_n（最后 N 行）。

安全策略（与 run.py 同口径，直接复用其安全闸，不另造弱闸）：
  1. 总开关：private/port.json allow_shell=false 时整体禁用（复用 _shell_allowed）
  2. 命令黑名单：复用 run.py _classify 全链（危险片段/PS 危险 cmdlet/系统敏感目录/
     只读保护清单/词序归一），blocked 即拒
  3. 并发上限 MAX_CONCURRENT=16 个后台会话，防进程泄漏
  4. 单任务默认最长 30 分钟（max_duration 可调 10s~7200s），超时自动杀进程树
  5. 输出环形缓冲上限 512KB（丢头保尾+dropped 计数），防长任务日志撑爆内存
  6. 会话注册表模块级持久（工具后端模块为常驻 import，跨调用状态可靠，
     与 run.py _RUN_SEMAPHORE 卡死自愈同机制）
"""
import os
import re
import time
import threading
import collections
import subprocess
import json

TOOL_NAME = 'shell_bg'

_IS_NT = os.name == 'nt'
_CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if _IS_NT else 0

# 复用 run.py 安全闸与进程树收割/智能解码（同目录，import 失败兜底直 import）
try:
    from tools.coding.backend import run as _runmod
except ImportError:
    import run as _runmod

_LOCK = threading.RLock()
_TASKS = {}       # task_id -> task dict（含 running 与 finished）
_SEQ = 0
_DUR_HIST = {}    # 命令签名 -> [耗时样本]（自适应超时数据源，持久化）
_RESTORED = False # 跨重启恢复一次性开关

MAX_CONCURRENT = 16          # 同时 running 的后台任务上限
MAX_FINISHED_KEEP = 32       # 已完成会话保留数（gc 后）
FINISHED_MIN_TTL = 60        # 已完成任务最短保留秒数（wait until_task 的可靠等待窗口：
                             # 刚结束的任务即使超出保留数也不立即清，防「start 触发 gc
                             # 误删刚完成未收割任务」——2026-12-05 行为测试 #17 实锤修复）
MAX_BUFFER = 512 * 1024      # 单任务输出缓冲上限（字节，丢头保尾）
DEFAULT_MAX_DURATION = 1800  # 默认单任务最长 30 分钟
MIN_DURATION = 10
MAX_DURATION_CAP = 7200      # 上限 2 小时
MAX_OUTPUT_CHARS = 20000     # 单次 poll/read 返回给模型的输出字符上限
MAX_HISTORY_SAMPLES = 20     # 自适应超时：每签名保留的历史耗时样本数
MAX_GREP_LINES = 200         # grep 返回匹配行上限
MAX_GREP_CHARS = 8000        # grep 返回内容字符上限

# 落盘：server/data/shell_bg_sessions.json（跨重启会话档案 + 耗时样本）
_DATA_DIR = os.path.join('server', 'data')
PERSIST_PATH = os.path.join(_DATA_DIR, 'shell_bg_sessions.json')
DUR_HIST_PATH = os.path.join(_DATA_DIR, 'shell_bg_durhist.json')


def _sig_of(cmd):
    """命令签名：首 token + 长度桶（同型命令归一类，供自适应超时统计）。"""
    head = cmd.strip().split()[0] if cmd.strip() else ''
    return '%s|len%d' % (head.lower(), min(len(cmd) // 50, 10))


def _persist_dict(t):
    """任务可持久化投影（不含 proc/lines/new 运行时态）。"""
    return {
        'id': t['id'], 'cmd': t['cmd'], 'cwd': t.get('cwd', ''),
        'status': t['status'], 'started': t['started'], 'ended': t.get('ended'),
        'exit_code': t.get('exit_code'), 'pid': t.get('pid'),
        'max_duration': t.get('max_duration'), 'bytes': t.get('bytes', 0),
        'dropped': t.get('dropped', 0),
        'restarted': t.get('restarted', False),
        'output_lost': t.get('output_lost', False),
    }


def _save_locked():
    """落盘会话档案（须持锁；原子写 os.replace；失败静默——持久化尽力而为不拖垮主链）。"""
    try:
        os.makedirs(_DATA_DIR, exist_ok=True)
        payload = {'ver': 2, 'saved_at': _now(),
                   'tasks': {tid: _persist_dict(t) for tid, t in _TASKS.items()},
                   'dur_hist': _DUR_HIST}
        tmp = PERSIST_PATH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, PERSIST_PATH)
    except Exception:
        pass


def _pid_alive_matches(pid, cmd):
    """PID 存活且映像名与命令首 token 匹配（防 PID 复用误判）。非 NT 退化为仅存活检查。"""
    if not pid:
        return False
    first = cmd.strip().split()[0] if cmd.strip() else ''
    img = ''
    try:
        out = subprocess.run(
            ['tasklist', '/FI', 'PID eq %d' % int(pid), '/FO', 'CSV', '/NH'],
            capture_output=True, timeout=5, creationflags=_CREATE_NO_WINDOW)
        line = out.stdout.decode('utf-8', 'replace').strip()
        if line and '"' in line:
            img = line.split('"')[1]
    except Exception:
        return False
    if not img or img.lower() in ('info:', ''):
        return False
    if _IS_NT and first:
        base = os.path.basename(first).lower()
        if base.endswith('.exe'):
            base = base[:-4]
        img_base = img.lower()
        if img_base.endswith('.exe'):
            img_base = img_base[:-4]
        return base in img_base or img_base in base
    return True


def _kill_orphan(pid, cmd):
    """对 interrupted 会话的残留进程做二次校验后清理（taskkill /T /F）。"""
    if not pid or not _pid_alive_matches(pid, cmd):
        return False
    try:
        subprocess.run(['taskkill', '/T', '/F', '/PID', str(pid)],
                       capture_output=True, timeout=10,
                       creationflags=_CREATE_NO_WINDOW)
        return True
    except Exception:
        return False


def _restore_once():
    """进程生命周期内仅一次：从落盘恢复会话档案+耗时样本。
    running 状态经 PID 存活+映像名校验：活→保持 running（标 restarted/output_lost，
    旧输出管道已断收不到）；死→标 interrupted（可用 kill 清残留树）。"""
    global _RESTORED
    with _LOCK:
        if _RESTORED:
            return
        _RESTORED = True
    data = None
    try:
        with open(PERSIST_PATH, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception:
        data = None
    if not data:
        return
    with _LOCK:
        for tid, d in data.get('tasks', {}).items():
            if tid in _TASKS:
                continue
            st = d.get('status', 'done')
            if st == 'running':
                if _pid_alive_matches(d.get('pid'), d.get('cmd', '')):
                    d['restarted'] = True
                    d['output_lost'] = True   # 输出通道随旧进程断开，历史输出取不到
                else:
                    st = 'interrupted'
                    d['status'] = st
                    d['restarted'] = True
                    d['ended'] = d.get('ended') or _now()
                    d['exit_code'] = None
            _TASKS[tid] = {
                'id': d['id'], 'cmd': d.get('cmd', ''), 'cwd': d.get('cwd', ''),
                'proc': None, 'status': st,
                'started': d.get('started') or _now(),
                'ended': d.get('ended'), 'exit_code': d.get('exit_code'),
                'lines': collections.deque(),
                'bytes': d.get('bytes', 0), 'dropped': d.get('dropped', 0),
                'new': '', 'max_duration': d.get('max_duration', DEFAULT_MAX_DURATION),
                'err': '', 'pid': d.get('pid'),
                'restarted': d.get('restarted', False),
                'output_lost': d.get('output_lost', False),
            }
        for k, v in data.get('dur_hist', {}).items():
            _DUR_HIST.setdefault(k, list(v))
        _gc_locked(force=False)


def _record_duration(cmd, dur):
    """回写耗时样本（自适应超时数据源），原子落盘独立小文件。"""
    sig = _sig_of(cmd)
    with _LOCK:
        hist = _DUR_HIST.setdefault(sig, [])
        hist.append(round(float(dur), 2))
        del hist[:-MAX_HISTORY_SAMPLES]
        snap = {k: list(v) for k, v in _DUR_HIST.items()}
    try:
        os.makedirs(_DATA_DIR, exist_ok=True)
        tmp = DUR_HIST_PATH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(snap, f, ensure_ascii=False)
        os.replace(tmp, DUR_HIST_PATH)
    except Exception:
        pass


def _restore_info():
    """恢复摘要（供 restore 动作与首次调用提示）。"""
    with _LOCK:
        n = len(_TASKS)
        ni = sum(1 for t in _TASKS.values()
                 if t.get('restarted') and t['status'] == 'interrupted')
    return n, ni


def _maybe_record_dur(t):
    """任务终结时回写耗时样本（幂等：dur_recorded 旗标；restarted 会话时长含停机期不采）。
    在 _reap 持锁段内调用；_record_duration 内部 RLock 可重入安全。"""
    if t.get('dur_recorded') or t.get('restarted'):
        return
    if not t.get('ended'):
        return
    t['dur_recorded'] = True
    try:
        dur = t['ended'] - t['started']
    except Exception:
        return
    if dur > 0:
        _record_duration(t['cmd'], dur)


def _suggest_timeout(cmd):
    """按签名历史耗时给建议超时：p95（最近邻秩）×1.5，钳 [MIN_DURATION, MAX_DURATION_CAP]。
    无样本返回 None（首次运行无从推荐）。"""
    with _LOCK:
        hist = list(_DUR_HIST.get(_sig_of(cmd), []))
    if not hist:
        return None
    hist.sort()
    n = len(hist)
    idx = min(n - 1, -(-n * 95 // 100) - 1)   # ceil(0.95n)-1
    p95 = hist[idx]
    return round(max(MIN_DURATION, min(MAX_DURATION_CAP, p95 * 1.5)), 1)


def _now():
    return time.time()


def _alloc_task(cmd, cwd, max_duration):
    """分配 task_id 并登记（调用方须已过安全闸）。满了抛 RuntimeError。"""
    global _SEQ
    with _LOCK:
        running = [t for t in _TASKS.values() if t['status'] == 'running']
        if len(running) >= MAX_CONCURRENT:
            raise RuntimeError(
                '后台任务并发已达上限 %d，请先收割（poll/read）或终止（kill）/清理（gc）'
                '现有任务再启动新任务' % MAX_CONCURRENT)
        _SEQ += 1
        tid = 'bg_%d_%d' % (int(_now()), _SEQ)
        t = {
            'id': tid,
            'cmd': cmd,
            'cwd': cwd,
            'proc': None,
            'status': 'running',     # running/done/timeout/killed/error
            'started': _now(),
            'ended': None,
            'exit_code': None,
            'lines': collections.deque(),   # (tag, text) 环形缓冲
            'bytes': 0,
            'dropped': 0,
            'new': '',               # 自上次 poll/read 后新增输出（增量指针）
            'max_duration': max_duration,
            'err': '',
            'pid': None,             # 子进程 PID（持久化+跨重启存活校验用）
            'restarted': False,      # 服务重启后恢复的会话
            'output_lost': False,    # 恢复会话输出通道已断
        }
        _TASKS[tid] = t
        _gc_locked(force=False)
        return t


def _pump(t, stream, tag):
    """管道读线程：持续读子进程输出进环形缓冲（丢头保尾）。"""
    try:
        for raw in iter(stream.readline, b''):
            if not raw:
                break
            try:
                text = _runmod._smart_decode(raw)
            except Exception:
                text = raw.decode('utf-8', 'replace')
            with _LOCK:
                t['lines'].append((tag, text))
                t['bytes'] += len(text.encode('utf-8', 'replace'))
                t['new'] += text
                while t['bytes'] > MAX_BUFFER and t['lines']:
                    _, drop_line = t['lines'].popleft()
                    t['bytes'] -= len(drop_line.encode('utf-8', 'replace'))
                    t['dropped'] += 1
    except Exception:
        pass
    finally:
        try:
            stream.close()
        except Exception:
            pass


def _reap(t):
    """单任务状态推进：探活/收尸/超时治理。返回 task 快照（不含 proc）。"""
    with _LOCK:
        proc = t['proc']
        if t['status'] == 'running' and t.get('restarted') and proc is None:
            # 重启恢复的会话：输出管道已断，靠 PID 存活探活；旧 max_duration 不适用
            if not _pid_alive_matches(t.get('pid'), t.get('cmd', '')):
                t['status'] = 'interrupted'
                t['ended'] = _now()
                t['exit_code'] = None
                _save_locked()
        elif t['status'] == 'running':
            # 超时治理
            if _now() - t['started'] > t['max_duration']:
                try:
                    _runmod._kill_tree(proc)
                except Exception:
                    pass
                t['status'] = 'timeout'
                t['ended'] = _now()
                try:
                    t['exit_code'] = proc.poll()
                except Exception:
                    t['exit_code'] = -1
                _maybe_record_dur(t)
            elif proc is not None and proc.poll() is not None:
                # 自然结束：等读线程排空（短暂 grace）
                t['status'] = 'done'
                t['ended'] = _now()
                t['exit_code'] = proc.returncode
                _maybe_record_dur(t)
        return {
            'id': t['id'],
            'cmd': t['cmd'][:200],
            'status': t['status'],
            'elapsed': round((t['ended'] or _now()) - t['started'], 1),
            'exit_code': t['exit_code'],
            'bytes': t['bytes'],
            'dropped': t['dropped'],
            'max_duration': t['max_duration'],
            'pid': t.get('pid'),
            'restarted': t.get('restarted', False),
            'output_lost': t.get('output_lost', False),
        }


def _gc_locked(force=True):
    """清理已完成会话：仅保留最近 MAX_FINISHED_KEEP 个，且任何任务完成后至少
    保 FINISHED_MIN_TTL 秒（wait until_task 可靠窗口，见常量注释）。须持锁调用。"""
    now = _now()
    finished = sorted(
        [(t['ended'] or t['started'], tid) for tid, t in _TASKS.items()
         if t['status'] != 'running'],
        reverse=True)
    removed = 0
    for i, (ended, tid) in enumerate(finished):
        if i < MAX_FINISHED_KEEP:
            continue
        if now - ended < FINISHED_MIN_TTL:
            continue  # TTL 内不清（哪怕超出保留数），保住刚完成未收割的任务
        _TASKS.pop(tid, None)
        removed += 1
    if removed:
        _save_locked()
    if force:
        return removed


def _drain_new(t):
    """取走增量输出并清零指针（须持锁）。"""
    with _LOCK:
        new = t['new']
        t['new'] = ''
        return new


def _clip(text, limit=MAX_OUTPUT_CHARS):
    if len(text) <= limit:
        return text
    return text[:limit // 3] + '\n...[中段截断 %d 字符]...\n' % (len(text) - limit) + text[-(limit // 3):]


def _get_task(task_id):
    with _LOCK:
        t = _TASKS.get(task_id)
        if t is None:
            return None
        return t


def _do_wait(body, ctx):
    """v2.1: 等待后台任务完成（内嵌 until_task，免 AI 空转轮询）。
    until_task 可为 start 时给的 name 或 task_id；timeout_s 默认 300 上限 3600。
    完成即返回任务快照；超时返回 running 快照+timeout 标记。"""
    key = str(body.get('until_task', '') or '')
    if not key:
        ctx.send_json({'ok': False, 'error': 'wait 需 until_task 参数（任务 name 或 task_id）'})
        return
    try:
        timeout = float(body.get('timeout_s', 300))
    except (TypeError, ValueError):
        timeout = 300.0
    timeout = min(max(timeout, 1.0), 3600.0)
    t0 = time.time()
    while True:
        with _LOCK:
            t = next((x for x in _TASKS.values()
                      if x.get('name') == key or x['id'] == key), None)
        if t is None:
            ctx.send_json({'ok': False, 'error': '找不到任务: %s' % key})
            return
        snap = _reap(t)
        if snap['status'] != 'running':
            snap['ok'] = True
            snap['task_id'] = t['id']
            snap['waited_s'] = round(time.time() - t0, 1)
            ctx.send_json(snap)
            return
        if time.time() - t0 >= timeout:
            ctx.send_json({'ok': False, 'timeout': True, 'task_id': t['id'],
                           'status': 'running', 'waited_s': round(time.time() - t0, 1),
                           'hint': '仍在运行；可继续 wait 或 poll 收增量输出'})
            return
        time.sleep(0.5)


class _CaptureCtx:
    """捕获 send_json/send_error 的响应 dict 并透传真实 ctx——
    使 handle 同时返回响应（回归套件契约：r = sb.handle(body, ctx)）。
    HTTP 分发链不受影响（返回值被忽略）。"""

    def __init__(self, real):
        self._real = real
        self.captured = None

    def send_json(self, d):
        self.captured = d
        return self._real.send_json(d)

    def send_error(self, m):
        self.captured = {'ok': False, 'error': m}
        return self._real.send_error(m)

    def __getattr__(self, name):
        return getattr(self._real, name)


def handle(body, ctx):
    cap = _CaptureCtx(ctx)
    try:
        action = body.get('action', 'list')

        # 总开关：与 run.py 同一闸
        try:
            if not _runmod._shell_allowed():
                cap.send_json({'ok': False,
                               'error': 'shell 执行已被禁用（private/port.json 中 allow_shell=false）'})
                return cap.captured
        except Exception as _e:
            cap.send_json({'ok': False, 'error': 'shell 开关检查异常: %r' % _e})
            return cap.captured

        _restore_once()   # 跨重启会话档案恢复（幂等，进程生命周期内一次）

        if action == 'restore':
            n, ni = _restore_info()
            cap.send_json({'ok': True, 'restored': True, 'tasks': n,
                           'interrupted': ni,
                           'note': '重启后会话档案已恢复；interrupted=进程已死（可 kill 清残留树）；'
                                   'running=外部进程仍活（可 poll 探活，历史输出已失）'})
            return cap.captured
        if action == 'start':
            _do_start(body, cap)
        elif action == 'poll':
            _do_poll(body, cap)
        elif action == 'read':
            _do_read(body, cap)
        elif action == 'kill':
            _do_kill(body, cap)
        elif action == 'wait':
            _do_wait(body, cap)
        elif action == 'list':
            _do_list(cap)
        elif action == 'gc':
            _do_gc(cap)
        else:
            cap.send_error('不支持的操作: %s（可用: start/poll/read/kill/wait/list/gc/restore）' % str(action))
    except Exception as e:
        cap.send_error(str(e))
    return cap.captured


def _do_start(body, ctx):
    cmd = str(body.get('cmd', '') or '').strip()
    if not cmd:
        ctx.send_json({'ok': False, 'error': 'cmd 必填'})
        return

    # 安全闸：与 run.py 同口径（_classify 全链黑名单）
    try:
        level, tok = _runmod._classify(cmd)
    except Exception as _e:
        ctx.send_json({'ok': False, 'error': '安全检查异常，fail-closed 拒绝: %r' % _e})
        return
    if level == 'blocked':
        ctx.send_json({'ok': False, 'blocked': True,
                       'reason': '命令包含危险片段 "%s"，已被安全策略拦截（shell_bg 与 run_code 同口径）' % tok})
        return

    max_duration = body.get('max_duration', DEFAULT_MAX_DURATION)
    try:
        max_duration = float(max_duration)
    except (TypeError, ValueError):
        max_duration = DEFAULT_MAX_DURATION
    max_duration = max(MIN_DURATION, min(MAX_DURATION_CAP, max_duration))

    cwd = ctx.project_dir if getattr(ctx, 'project_dir', None) else os.getcwd()

    # 自适应超时推荐（v2：按历史耗时 p95×1.5；无样本时为 None 不强加）
    suggested = _suggest_timeout(cmd)

    try:
        t = _alloc_task(cmd, cwd, max_duration)
    except RuntimeError as e:
        ctx.send_json({'ok': False, 'error': str(e)})
        return
    t['name'] = str(body.get('name', '') or '')   # v2.1: 可选命名（wait until_task 按名等待用）

    try:
        proc = subprocess.Popen(
            cmd, cwd=cwd, shell=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW)
    except Exception as e:
        with _LOCK:
            _TASKS.pop(t['id'], None)
        ctx.send_json({'ok': False, 'error': '启动失败: %r' % e})
        return

    with _LOCK:
        t['proc'] = proc
        t['pid'] = proc.pid
        _save_locked()
    threading.Thread(target=_pump, args=(t, proc.stdout, 'out'), daemon=True).start()
    threading.Thread(target=_pump, args=(t, proc.stderr, 'err'), daemon=True).start()

    resp = {
        'ok': True,
        'task_id': t['id'],
        'status': 'running',
        'max_duration': max_duration,
        'pid': proc.pid,
        # v2.1: 恒给出 int 建议超时（有历史=p95×1.5，无历史=本次 max_duration 兜底）
        'suggested_timeout': int(round(suggested)) if suggested else int(max_duration),
        'hint': '用 shell_bg(action=poll, task_id="%s") 增量收输出；'
                '完成后 read 取全量；提前中止用 kill' % t['id'],
    }
    if suggested:
        resp['hint'] += '；该型命令历史耗时建议 max_duration≈%ss' % suggested
    ctx.send_json(resp)


def _do_poll(body, ctx):
    task_id = str(body.get('task_id', '') or '')
    t = _get_task(task_id)
    if t is None:
        ctx.send_json({'ok': False, 'error': '任务不存在或已被清理: %s（list 查看现存任务）' % task_id})
        return
    snap = _reap(t)
    new = _drain_new(t)
    snap['ok'] = True
    snap['task_id'] = t['id']   # v2 别名：与 start/kill 返回口径统一（v1 键 id 保留兼容）
    snap['new_output'] = _clip(new) if new else ''
    if t['status'] != 'running' and not t['proc'] is None:
        try:
            with _LOCK:
                t['proc'] = None  # 收尾释放进程句柄引用
        except Exception:
            pass
    if snap['status'] == 'running':
        snap['hint'] = '仍在运行，可稍后再 poll 或 wait(action=until_task, task_id="%s") 阻塞等完成' % t['id']
    ctx.send_json(snap)


def _do_read(body, ctx):
    task_id = str(body.get('task_id', '') or '')
    t = _get_task(task_id)
    if t is None:
        ctx.send_json({'ok': False, 'error': '任务不存在或已被清理: %s' % task_id})
        return
    snap = _reap(t)
    mode = str(body.get('mode', 'tail'))
    if body.get('grep'):                 # v2.1 顶层简写: read(task_id, grep='TTL') ≙ mode=grep+pattern
        mode = 'grep'
        body.setdefault('pattern', body.get('grep'))
    elif body.get('tail_n') is not None:  # v2.1 顶层简写: read(task_id, tail_n=2) ≙ mode=tail_n
        mode = 'tail_n'
    with _LOCK:
        texts = [ln for _, ln in t['lines']]
    full = ''.join(texts)

    out = ''
    grep_lines = None
    if mode == 'grep':
        pat = str(body.get('pattern', '') or '')
        if not pat:
            ctx.send_json({'ok': False, 'error': 'mode=grep 需 pattern 参数'})
            return
        try:
            rx = re.compile(pat, re.IGNORECASE)
        except re.error as e:
            ctx.send_json({'ok': False, 'error': '正则无效: %r' % e})
            return
        else:
            lines = full.splitlines()
            hits = [(i + 1, ln) for i, ln in enumerate(lines) if rx.search(ln)]
            grep_lines = len(hits)
            out = ''.join('L%d: %s\n' % (i, ln) for i, ln in hits[:MAX_GREP_LINES])
            if len(hits) > MAX_GREP_LINES:
                out += '...[共 %d 行匹配，仅显示前 %d 行]' % (len(hits), MAX_GREP_LINES)
    else:
        if mode == 'tail_n':
            n = body.get('n', 50)
            try:
                n = max(1, min(2000, int(n)))
            except (TypeError, ValueError):
                n = 50
            out = '\n'.join(lines[-n:]) + '\n' if (lines := full.splitlines()) else ''
        elif mode == 'head':
            out = full[:MAX_OUTPUT_CHARS]
        else:  # tail（默认：最新输出最有价值）
            out = full[-MAX_OUTPUT_CHARS:]

    resp = {
        'ok': True,
        'task_id': t['id'],
        'status': snap['status'],
        'exit_code': snap['exit_code'],
        'elapsed': snap['elapsed'],
        'bytes': snap['bytes'],
        'dropped_lines': snap['dropped'],
        'mode': mode,
        'output': _clip(out),
    }
    if grep_lines is not None:
        resp['match_lines'] = grep_lines
    if t.get('output_lost'):
        resp['output_lost'] = True
        resp['note'] = '会话经服务重启恢复，旧输出管道已断、历史输出不可得'
    ctx.send_json(resp)


def _do_kill(body, ctx):
    task_id = str(body.get('task_id', '') or '')
    t = _get_task(task_id)
    if t is None:
        ctx.send_json({'ok': False, 'error': '任务不存在: %s' % task_id})
        return
    with _LOCK:
        st = t['status']
        if st == 'running':
            proc = t['proc']
        elif st in ('interrupted', 'timeout') and t.get('pid'):
            proc = None
            orphan_pid, orphan_cmd = t['pid'], t['cmd']
        else:
            ctx.send_json({'ok': True, 'task_id': t['id'],
                           'status': st, 'note': '任务已结束，无需 kill'})
            return
    if st == 'running':
        try:
            _runmod._kill_tree(proc)
        except Exception as e:
            ctx.send_json({'ok': False, 'error': '终止失败: %r' % e})
            return
        with _LOCK:
            t['status'] = 'killed'
            t['ended'] = _now()
            try:
                t['exit_code'] = proc.poll()
            except Exception:
                t['exit_code'] = -1
            _maybe_record_dur(t)
            _save_locked()
        note = '进程树已终止'
    else:
        # v2: interrupted/timeout 会话进程对象已失——PID 二次校验后清残留树（防孤儿）
        cleaned = _kill_orphan(orphan_pid, orphan_cmd)
        with _LOCK:
            if cleaned:
                t['orphan_cleaned'] = True
                t['ended'] = t.get('ended') or _now()
            _save_locked()
        note = '残留进程树已清理' if cleaned else '进程已不存在（无残留）'
    ctx.send_json({'ok': True, 'task_id': t['id'], 'status': 'killed',
                   'note': note})


def _do_list(ctx):
    with _LOCK:
        ids = list(_TASKS.keys())
    snaps = []
    for tid in ids:
        t = _get_task(tid)
        if t is not None:
            snaps.append(_reap(t))
    running = sum(1 for s in snaps if s['status'] == 'running')
    interrupted = sum(1 for s in snaps if s['status'] == 'interrupted')
    ctx.send_json({
        'ok': True,
        'count': len(snaps),
        'running': running,
        'interrupted': interrupted,
        'max_concurrent': MAX_CONCURRENT,
        'tasks': snaps,
    })


def _do_gc(ctx):
    with _LOCK:
        removed = _gc_locked(force=True)
    ctx.send_json({'ok': True, 'removed': removed,
                   'kept_finished': MAX_FINISHED_KEEP,
                   'remaining': len(_TASKS)})
