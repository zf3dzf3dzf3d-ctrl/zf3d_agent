#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
restart_preflight.py - 重启预检 + 坏代码回滚验证（守护/重启/热重载统一安全网）

【世界级对标】
- Blue/Green（不可回滚不发布）下沉到单机重启：重启前编译预检（坏代码拦在 kill 前），
  重启后健康验证失败自动回滚重拉。
- systemd ExecStartPre/ExecStartPost：启动前校验、启动后验证。
- Erlang/OTP release handler：升级崩溃自动回退。

【三个断链点（D 车道 2026-12-06）】
1. watchdog→restart_ledger 断链：守护自愈事件只写自己的 jsonl，统一台账看不到。
   → ledger_event() 供 watchdog 调用，统一入账。
2. 重启前无编译预检：写坏 .py 后自动重启 → 旧进程被杀、新进程 import 即崩、服务挂死。
   → preflight_compile()：编译失败=拒绝重启+旧进程不动+坏文件清单入台账。
3. 重启后健康验证失败无回滚 → rollback_restart()：.bak 备份链回滚坏文件后重拉。

落盘：server/logs/restart_ledger.jsonl（复用统一台账，act=preflight/rollback）。
纪律：预检/回滚异常一律吞掉降级，绝不阻断重启主链路。
"""
import json
import os
import subprocess
import sys
import time

_DIR = os.path.dirname(os.path.abspath(__file__))
_BASE = os.path.dirname(_DIR)
_PY = os.path.join(_BASE, 'python', 'python.exe')
_LEDGER = os.path.join(_DIR, 'logs', 'restart_ledger.jsonl')
_COMPILE_TIMEOUT = 60

try:
    from log_rotate import append_capped
except Exception:
    def append_capped(path, line, max_bytes=2097152, keep_bytes=524288):
        try:
            with open(path, 'a', encoding='utf-8') as f:
                f.write(line)
        except Exception:
            pass


def ledger_event(act, detail='', files=None, extra=None):
    """统一台账事件（守护/重启/预检/回滚共用；异常吞绝不阻断主链路）。"""
    rec = {'act': str(act)[:40], 'ts': round(time.time(), 3), 'boot': None,
           'detail': str(detail or '')[:400], 'files': [str(f) for f in (files or [])][:50]}
    try:
        try:
            import restart_ledger as _rl
            rec['boot'] = _rl.boot_id()
        except Exception:
            pass
        if extra:
            try:
                rec.update(extra)
            except Exception:
                pass
        append_capped(_LEDGER, json.dumps(rec, ensure_ascii=False) + '\n')
    except Exception:
        pass
    return rec


def preflight_compile(roots=None, timeout=_COMPILE_TIMEOUT):
    """重启前编译预检：server 根目录 + routes/ + tools/ 全量 py_compile。

    返回 {'ok': bool, 'bad_files': [(file, errline, errmsg)], 'checked': n, 'skipped': reason|None}
    ok=False 时调用方必须拒绝重启（旧进程不动），bad_files 供定位修复。
    """
    roots = roots or [_DIR, os.path.join(_DIR, 'routes'), os.path.join(_DIR, 'tools')]
    targets = []
    for root in roots:
        if not os.path.isdir(root):
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in ('__pycache__', 'logs', 'data', '.git')]
            for fn in filenames:
                if fn.endswith('.py') and not fn.startswith('.'):
                    targets.append(os.path.join(dirpath, fn))
    if not targets:
        return {'ok': True, 'bad_files': [], 'checked': 0, 'skipped': None}
    # 子进程逐文件 py_compile（doraise）+ JSON 回传坏文件清单——compileall 的
    # quiet 输出解析不可靠，此法精确且主进程零污染（坏 import 不会炸本进程）。
    try:
        code = (
            "import json,py_compile,sys\n"
            "bad=[]\n"
            "for p in sys.argv[1:]:\n"
            "    try: py_compile.compile(p, doraise=True)\n"
            "    except Exception as e:\n"
            "        bad.append([p, int(getattr(e,'lineno',0) or 0), str(getattr(e,'msg',e))[:150]])\n"
            "json.dump(bad, sys.stdout)\n"
        )
        proc = subprocess.run([sys.executable, '-c', code] + targets,
                              capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            bad = json.loads((proc.stdout or b'[]').decode('utf-8', 'replace'))
        except Exception:
            bad = []
        if isinstance(bad, list) and bad:
            return {'ok': False, 'bad_files': [(b[0], int(b[1] or 0), str(b[2])[:150]) for b in bad],
                    'checked': len(targets), 'skipped': None}
        if proc.returncode != 0:
            # 子进程自身崩了（极少）：降级放行不阻断重启，如实留痕
            return {'ok': True, 'bad_files': [], 'checked': len(targets),
                    'skipped': 'preflight 子进程异常 rc=%s(降级放行)' % proc.returncode}
        return {'ok': True, 'bad_files': [], 'checked': len(targets), 'skipped': None}
    except subprocess.TimeoutExpired:
        return {'ok': True, 'bad_files': [], 'checked': len(targets),
                'skipped': 'preflight timeout(保护机制降级放行,不阻断重启)'}
    except Exception as e:
        return {'ok': True, 'bad_files': [], 'checked': len(targets),
                'skipped': 'preflight error %s(降级放行)' % str(e)[:100]}


def rollback_restart(restart_fn, health_fn, max_attempts=2, rollback_sources=None):
    """重启后健康验证失败 → 回滚坏文件后重试拉起。

    restart_fn(): 拉起新进程（返回新 PID 或 None）
    health_fn(pid): 健康验证（True/False）
    rollback_sources: 显式回滚清单 [(py文件, 备份路径)]——预检已定位坏文件时由调用方
    传入（首选，精准回滚）；None 时回退全目录扫描最近 .bak（兼容模式，宁可多滚不漏滚）。
    返回 {'ok': bool, 'rolled_back': [file], 'attempts': n, 'detail': str}
    """
    rolled = []
    attempts = 0
    last_detail = ''
    for attempt in range(1, max(1, max_attempts) + 1):
        attempts = attempt
        pid = None
        try:
            pid = restart_fn()
        except Exception as e:
            last_detail = 'restart_fn 异常: %s' % str(e)[:150]
        healthy = False
        if pid is not None or restart_fn is None:
            try:
                healthy = bool(health_fn(pid))
            except Exception as e:
                healthy = False
                last_detail = 'health_fn 异常: %s' % str(e)[:150]
        if healthy:
            ledger_event('rollback', '第%d次尝试健康通过(回滚文件=%d)' % (attempt, len(rolled)),
                         files=rolled)
            return {'ok': True, 'rolled_back': rolled, 'attempts': attempt, 'detail': 'ok'}
        # 不健康 → 回滚后重试。显式清单优先；无清单才全扫（兼容模式）。
        pending = list(rollback_sources or []) or _collect_rollback_candidates()
        if not pending:
            last_detail = '无可回滚备份（.bak 链为空），放弃重试'
            break
        n = _restore_backups(pending)
        rolled.extend([p[0] for p in pending])
        ledger_event('rollback', '第%d次健康失败(%s)→已回滚%d个文件重试' % (attempt, last_detail[:80], n),
                     files=[p[0] for p in pending])
    ledger_event('rollback_failed', '回滚%d个文件后仍失败: %s' % (len(rolled), last_detail), files=rolled)
    return {'ok': False, 'rolled_back': rolled, 'attempts': attempts, 'detail': last_detail or 'health failed'}


def _collect_rollback_candidates(base_dir=None):
    """收集可回滚的 (py文件, 最新备份路径) 清单：同目录 .bak / .bak.时间戳。"""
    base_dir = base_dir or _DIR
    out = []
    for dirpath, dirnames, filenames in os.walk(base_dir):
        dirnames[:] = [d for d in dirnames if d not in ('__pycache__', 'logs', 'data', '.git')]
        for fn in filenames:
            if not fn.endswith('.py') or fn.startswith('.'):
                continue
            full = os.path.join(dirpath, fn)
            baks = []
            for cand in (full + '.bak',):
                if os.path.isfile(cand):
                    baks.append(cand)
            try:
                for nm in os.listdir(dirpath):
                    if nm.startswith(fn + '.bak.'):
                        baks.append(os.path.join(dirpath, nm))
            except OSError:
                pass
            if baks:
                baks.sort(key=lambda p: os.path.getmtime(p), reverse=True)
                out.append((full, baks[0]))
    return out


def _restore_backups(pairs):
    """把备份内容覆盖回源文件（回滚动作）。返回成功恢复数。"""
    n = 0
    for src, bak in pairs:
        try:
            with open(bak, 'r', encoding='utf-8', errors='replace') as f:
                data = f.read()
            tmp = src + '.rbtmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                f.write(data)
            os.replace(tmp, src)
            n += 1
        except Exception:
            continue
    return n
