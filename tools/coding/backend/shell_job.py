#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shell_job — shell 后台执行引擎（D6·alpha 车道 2026-12-06）

对标世界顶级：
  - Claude Code   run_in_background → BashOutput / KillShell（后台 shell + 增量读流 + 树杀）
  - OpenAI Responses API  background=true → job id → 状态检索
  - Codex CLI / Aider  后台长任务轮询模型

架构（与同步 run.py 互补，同步路径零改动）：
  - spawn：Popen 后台起进程，stdout/stderr 追加写入 job 目录 out.log/err.log；
    meta.json 落盘 = 跨重启续接的账本（状态机 running→finished/failed/killed/lost）。
  - 退出码双通道：①reaper 守护线程 proc.wait() 收割（服务不重启时主通道）；
    ②wrapper 兜底：handle 后台分支把命令包一层 cmd /c "... & call echo %^errorlevel% > exit.code"，
    服务重启丢了 reaper 时退出码照样落盘；snapshot() 以 wrapper 文件优先补全。
  - job_output：offset 增量读 / tail N 行 / wait_new_s 等新内容（防 AI 空转重查）。
  - job_wait：轮询状态至 finished/failed/killed/timeout，返回快照。
  - job_kill：taskkill /T /F 整树（POSIX killpg），对齐 run._kill_tree。
  - reap_on_boot：服务重启后扫 running job——活着挂轻量收割线程续接，死了按
    exit.code 归档（无码如实标 lost，不撒谎）。
  - 环境净化：复用 run.py 已加载的 _zf_sandbox.sanitize_env（同源同一围栏）。

安全：job_id 严格 [a-z0-9-] 白名单防路径注入；kill 只对已登记 pid；
     输出读取 fail-soft（文件缺失返回空串）。
"""
import os
import io
import sys
import json
import time
import uuid
import subprocess
import threading

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
JOBS_ROOT = os.path.join(_PROJECT_ROOT, 'private', 'db', 'tool_jobs')

_REAPER_LOCK = threading.Lock()
_REAPERS = {}          # job_id -> threading.Thread（防重复挂）

# meta.json 持久化白名单（防运行时对象混入序列化）
_META_KEYS = ('job_id', 'cmd', 'cwd', 'pid', 'state', 'started_at', 'finished_at',
              'exit_code', 'timeout_s', 'timed_out', 'isolation', 'kill_reason',
              'host_boot_reap')

_ALPHABET = 'abcdefghijklmnopqrstuvwxyz0123456789-'


def _ensure_root():
    try:
        os.makedirs(JOBS_ROOT, exist_ok=True)
    except Exception:
        pass


def job_dir(job_id):
    """job_id → job 目录（白名单校验防注入；不存在抛 FileNotFoundError）。"""
    jid = str(job_id or '').strip().lower()
    if not jid or len(jid) > 64 or any(c not in _ALPHABET for c in jid):
        raise ValueError('非法 job_id: %r' % (job_id,))
    d = os.path.join(JOBS_ROOT, jid)
    if not os.path.isdir(d):
        raise FileNotFoundError('job 不存在: %s' % jid)
    return d


def new_job_id():
    return time.strftime('%Y%m%d%H%M%S', time.localtime()) + '-' + uuid.uuid4().hex[:8]


# ---------------------------------------------------------------- meta 持久化

def _meta_path(jid):
    return os.path.join(JOBS_ROOT, jid, 'meta.json')


def write_meta(meta):
    _ensure_root()
    d = os.path.join(JOBS_ROOT, meta['job_id'])
    os.makedirs(d, exist_ok=True)
    clean = {k: meta.get(k) for k in _META_KEYS if k in meta}
    tmp = _meta_path(meta['job_id']) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(clean, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _meta_path(meta['job_id']))  # Windows 原子覆盖


def read_meta(job_id):
    try:
        d = job_dir(job_id)
    except (ValueError, FileNotFoundError):
        return None
    try:
        with open(_meta_path(os.path.basename(d)), 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def update_meta(job_id, **kw):
    m = read_meta(job_id) or {'job_id': job_id}
    m.update(kw)
    write_meta(m)
    return m


def list_jobs(limit=50):
    _ensure_root()
    out = []
    try:
        names = sorted(os.listdir(JOBS_ROOT), reverse=True)
    except OSError:
        return []
    for n in names[:max(1, min(200, int(limit)))]:
        m = read_meta(n)
        if m:
            out.append(m)
    return out


# ---------------------------------------------------------------- 流读取

def _decode(b):
    if not b:
        return ''
    if b.startswith(b'\xef\xbb\xbf'):
        try:
            return b[3:].decode('utf-8')
        except UnicodeDecodeError:
            pass
    for enc in ('utf-8', 'gbk', 'cp936'):
        try:
            return b.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return b.decode('utf-8', 'replace')


def read_stream(job_id, which='stdout', offset=0, max_bytes=60000,
                tail_lines=0, wait_new_s=0):
    """增量读输出流。
    - offset 模式：从 offset 读 max_bytes，返回 (text, new_offset, extra)
    - tail 模式（tail_lines>0）：取尾部 N 行，new_offset=文件尾
    - wait_new_s>0 且本次读到的内容为空/无增长时短暂轮询（≤30s 钳制），
      让「等编译输出」这类场景一次调用拿到新数据，不用 AI 反复空查。
    """
    d = job_dir(job_id)
    fp = os.path.join(d, 'out.log' if which != 'stderr' else 'err.log')
    deadline = time.time() + max(0.0, min(30.0, float(wait_new_s or 0)))
    size = 0
    while True:
        try:
            size = os.path.getsize(fp)
        except OSError:
            size = 0
        if size > 0 or time.time() >= deadline:
            break
        time.sleep(0.25)
    try:
        with open(fp, 'rb') as f:
            if tail_lines and tail_lines > 0:
                f.seek(0, os.SEEK_END)
                end = f.tell()
                # 向前扫最多 ~1MB 找 N 行；空文件也返回合法空文本
                if end == 0:
                    return '', 0, {'size': 0}
                chunk = min(end, 1048576)
                f.seek(max(0, end - chunk))
                data = f.read()
                lines = data.split(b'\n')
                if len(lines) > tail_lines:
                    data = b'\n'.join(lines[-(tail_lines + 1):])
                raw, new_off = data, end
            else:
                off = max(0, int(offset or 0))
                f.seek(off)
                raw = f.read(max(1024, min(200000, int(max_bytes or 60000))))
                new_off = off + len(raw)
    except OSError:
        return '', int(offset or 0), {'size': size}
    return _decode(raw), new_off, {'size': size}


# ---------------------------------------------------------------- 退出码收割

def _read_wrapper_exit(job_id):
    try:
        with open(os.path.join(JOBS_ROOT, job_id, 'exit.code'),
                  'r', encoding='utf-8') as f:
            return int((f.read() or '').strip() or '-999999')
    except Exception:
        return None


def _reaper(job_id, proc, timeout_s):
    """守护线程：wait() 收割退出码落 meta（服务不重启时主通道）。"""
    timed_out = False
    try:
        if timeout_s:
            try:
                proc.wait(timeout=float(timeout_s))
            except Exception:
                timed_out = True
                kill_job(job_id, reason='timeout')
                try:
                    proc.wait(timeout=10)
                except Exception:
                    pass
        else:
            proc.wait()
    except Exception:
        pass
    try:
        rc = proc.returncode
    except Exception:
        rc = None
    if timed_out:
        state, ec = 'failed', (-1 if rc is None else rc)
    elif rc is None:
        state, ec = 'lost', -1
    else:
        state, ec = ('finished' if rc == 0 else 'failed'), rc
    update_meta(job_id, state=state, finished_at=time.time(),
                exit_code=ec, timed_out=bool(timed_out), host_boot_reap=False)
    with _REAPER_LOCK:
        _REAPERS.pop(job_id, None)


def _win(pid, alive):
    """pid 存活探测（Windows tasklist / POSIX kill 0）。alive 判定函数式复用。"""
    try:
        if os.name == 'nt':
            r = subprocess.run(['tasklist', '/FI', 'PID eq %s' % pid, '/NH'],
                               capture_output=True, timeout=8,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return str(pid) in (r.stdout or b'').decode('gbk', 'replace')
        os.kill(int(pid), 0)
        return True
    except Exception:
        return False


def spawn(cmd, cwd, timeout_s=0):
    """后台拉起命令（cmd 已过同步通道全部闸门）。返回 (meta, err)。
    环境净化复用 run.py 的 _zf_sandbox；Windows DETACHED+新进程组，POSIX 新会话。
    沙箱 Job Object 不用于后台 job：DETACHED+长生命周期与 KILL_ON_JOB_CLOSE
    （服务退出全灭）语义冲突——后台 job 的围栏=spawn 前全闸门+env 净化+pid 登记可杀。
    """
    _ensure_root()
    jid = new_job_id()
    d = os.path.join(JOBS_ROOT, jid)
    try:
        os.makedirs(d, exist_ok=True)
    except Exception as e:
        return None, 'job 目录创建失败: %r' % e
    out_fp = os.path.join(d, 'out.log')
    err_fp = os.path.join(d, 'err.log')
    iso_env = None
    iso_note = 'off'
    try:
        # run.py 模块级已加载 _zf_sandbox（沙箱不可用时其值为 None）
        import importlib
        if 'tools.coding.backend.run' in sys.modules:
            _run = sys.modules['tools.coding.backend.run']
        else:
            _run = importlib.import_module('tools.coding.backend.run')
        _zf = getattr(_run, '_zf_sandbox', None)
        if _zf is not None:
            try:
                if _zf.sandbox_mode() != 'off':
                    iso_env = _zf.sanitize_env(None)
                    iso_note = 'env-sanitized'
            except Exception:
                pass
    except Exception:
        pass
    kw = dict(cwd=cwd or _PROJECT_ROOT,
              stdin=subprocess.DEVNULL,
              stdout=open(out_fp, 'ab', buffering=0),
              stderr=open(err_fp, 'ab', buffering=0))
    if iso_env is not None:
        kw['env'] = iso_env
    if os.name == 'nt':
        kw['creationflags'] = (getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
                               | getattr(subprocess, 'DETACHED_PROCESS', 0)
                               | getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    else:
        kw['start_new_session'] = True
    try:
        proc = subprocess.Popen(cmd, shell=True, **kw)
    except Exception as e:
        return None, 'spawn 失败: %r' % e
    meta = dict(job_id=jid, cmd=str(cmd)[:500], cwd=cwd or _PROJECT_ROOT,
                pid=proc.pid, state='running', started_at=time.time(),
                finished_at=None, exit_code=None, timeout_s=int(timeout_s or 0),
                timed_out=False, isolation=iso_note, kill_reason=None,
                host_boot_reap=False)
    try:
        write_meta(meta)
    except Exception as e:
        try:
            _kill_pid(proc.pid)
        except Exception:
            pass
        return None, 'meta 落盘失败: %r' % e
    t = threading.Thread(target=_reaper, args=(jid, proc, meta['timeout_s']),
                         daemon=True, name='shelljob-reap-' + jid)
    with _REAPER_LOCK:
        _REAPERS[jid] = t
    t.start()
    return meta, None


# ---------------------------------------------------------------- kill

def _kill_pid(pid):
    if not pid:
        return False, '无 pid'
    try:
        if os.name == 'nt':
            r = subprocess.run(['taskkill', '/T', '/F', '/PID', str(pid)],
                               capture_output=True, timeout=12,
                               creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return (r.returncode == 0), 'taskkill rc=%s' % r.returncode
        import signal
        os.killpg(os.getpgid(int(pid)), signal.SIGKILL)
        return True, 'killpg ok'
    except Exception as e:
        return False, 'kill 失败: %s' % str(e)[:120]


def kill_job(job_id, reason='manual'):
    m = read_meta(job_id)
    if not m:
        return False, 'job 不存在: %s' % job_id
    if m.get('state') in ('finished', 'failed', 'killed', 'lost'):
        return True, 'job 已终态(%s)，跳过 kill' % m.get('state')
    ok, note = _kill_pid(m.get('pid'))
    cur = read_meta(job_id) or m
    update_meta(job_id, state='killed', kill_reason=reason,
                finished_at=cur.get('finished_at') or time.time(),
                exit_code=(-1 if cur.get('exit_code') is None else cur['exit_code']))
    return ok, note


# ---------------------------------------------------------------- 重启续接

def reap_on_boot():
    """服务重启后续接：running job 探活——活着挂轻量收割线程；死了按 exit.code
    （wrapper 兜底文件/旧 meta）归档，无码如实标 lost。返回处理条数。"""
    n = 0
    for m in list_jobs(limit=200):
        if m.get('state') != 'running':
            continue
        jid = m['job_id']
        n += 1
        pid = m.get('pid')
        alive = bool(pid) and _win(pid, None)
        if alive:
            t = threading.Thread(target=_boot_reap, args=(jid, pid),
                                 daemon=True, name='shelljob-boot-' + jid)
            with _REAPER_LOCK:
                _REAPERS[jid] = t
            t.start()
        else:
            ec = _read_wrapper_exit(jid)
            if ec is None:
                ec = m.get('exit_code')
            if ec is None or ec == -999999:
                update_meta(jid, state='lost', finished_at=time.time(),
                            exit_code=-1, host_boot_reap=True)
            else:
                update_meta(jid, state=('finished' if ec == 0 else 'failed'),
                            finished_at=time.time(), exit_code=ec,
                            host_boot_reap=True)
    return n


def _boot_reap(job_id, pid):
    """重启后续接的轻量收割：探活轮询；退出后 wrapper exit.code 优先。"""
    while _win(pid, None):
        time.sleep(1.0)
    ec = _read_wrapper_exit(job_id)
    if ec is None or ec == -999999:
        cur = read_meta(job_id) or {}
        ec = cur.get('exit_code')
    if ec is None or ec == -999999:
        update_meta(job_id, state='lost', finished_at=time.time(),
                    exit_code=-1, host_boot_reap=True)
    else:
        update_meta(job_id, state=('finished' if ec == 0 else 'failed'),
                    finished_at=time.time(), exit_code=ec, host_boot_reap=True)
    with _REAPER_LOCK:
        _REAPERS.pop(job_id, None)


# ---------------------------------------------------------------- 快照

def snapshot(job_id, tail_lines=0):
    """job 快照（job_wait / status 共用）。wrapper exit.code 比 meta 新时以它为准。"""
    m = read_meta(job_id)
    if not m:
        return None
    d = job_dir(job_id)
    info = dict(m)
    for fp, key in (('out.log', 'out_bytes'), ('err.log', 'err_bytes')):
        try:
            info[key] = os.path.getsize(os.path.join(d, fp))
        except OSError:
            info[key] = 0
    if info.get('exit_code') is None:
        wec = _read_wrapper_exit(job_id)
        if wec is not None and wec != -999999:
            info['exit_code'] = wec
            if info.get('state') == 'running':
                info['state'] = 'finished' if wec == 0 else 'failed'
    if tail_lines and tail_lines > 0:
        txt, _o, _x = read_stream(job_id, 'stdout', 0, 60000, tail_lines=tail_lines)
        info['tail'] = txt
    return info
