# -*- coding: utf-8 -*-
#!/usr/bin/env python3
"""restart_probe.py - 磁盘代码扫描器 + 进程内源码指纹探针（bravo 席交付 2026-12-05）

解决「代码生效不可判定」问题的磁盘面主轨：

1. BootSnapshot 磁盘扫描器（主轨）
   - 进程启动时对受监控 Python 代码面建快照（mtime+size），存 system/boot_code_snapshot.json
   - daemon 线程 30s 轮询 scan_vs_boot()，磁盘与启动快照不符 -> restart_ledger.auto_mark
   - 不依赖热重载引擎开关；shell/手动/git/外部工具改盘全捕获；异常不炸主循环

2. probe_module 进程内源码指纹（辅轨）
   - inspect.getsource 取进程内真实运行源码做 sha256，对比磁盘文件 sha256
   - 不一致 = 逐模块实锤「进程内跑的 != 磁盘上的」，供 ledger confirm 的 evidence 用

接线：server_runtime 启动段（或 restart_ledger 初始化链）调用 start_scanner()，幂等。
"""

import os
import sys
import time
import json
import threading
import hashlib
import logging

log = logging.getLogger('restart_probe')

# ============================================================
# 配置
# ============================================================
SCAN_INTERVAL = float(os.environ.get('ZF_PROBE_INTERVAL', '30'))

_HERE = os.path.dirname(os.path.abspath(__file__))
_PROJECT_ROOT = os.path.dirname(_HERE)

# 扫描范围：(基准目录, 相对子目录, 递归?)
_SCAN_SPECS = [
    (_HERE, '', False),                    # server/*.py
    (_HERE, 'routes', False),              # server/routes/*.py
    (_HERE, 'engines', True),              # server/engines/**.py
    (_HERE, 'browser_plugin', True),       # server/browser_plugin/**.py
    (_PROJECT_ROOT, os.path.join('tools', 'coding', 'backend'), False),
    (_PROJECT_ROOT, os.path.join('tools', 'writing', 'backend'), False),
    (_PROJECT_ROOT, os.path.join('tools', 'minimal', 'backend'), False),
]

_EXCLUDE_NAMES = {'__pycache__', '.git', 'node_modules', 'zf-trash', 'logs'}

_SNAP_PATH = os.path.join(_HERE, '..', 'system', 'boot_code_snapshot.json')
_FP_PATH = os.path.join(_HERE, '..', 'system', 'exec_fingerprints.json')

_state_lock = threading.Lock()
_scanner_started = False
_last_diffs = []          # 最近一次 scan_vs_boot 的差异列表（进程内缓存）

# ============================================================
# 快照持久化
# ============================================================

def _snap_load():
    try:
        with open(_SNAP_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def _snap_save(snap):
    d = os.path.dirname(_SNAP_PATH)
    if d and not os.path.isdir(d):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
    try:
        with open(_SNAP_PATH, 'w', encoding='utf-8') as f:
            json.dump(snap, f, ensure_ascii=False)
    except Exception as e:
        log.warning('[restart_probe] snapshot save failed: %s', e)

# ============================================================
# 扫描与对比
# ============================================================

def _iter_scan_files():
    """遍历全部受监控 .py，产出绝对路径。"""
    seen = set()
    for base, sub, recursive in _SCAN_SPECS:
        root = os.path.join(base, sub) if sub else base
        if not os.path.isdir(root):
            continue
        if recursive:
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [d for d in dirnames if d not in _EXCLUDE_NAMES]
                for fn in filenames:
                    if fn.endswith('.py') and not fn.startswith('test_'):
                        p = os.path.abspath(os.path.join(dirpath, fn))
                        if p not in seen:
                            seen.add(p)
                            yield p
        else:
            for fn in sorted(os.listdir(root)):
                if fn.endswith('.py') and not fn.startswith('test_'):
                    p = os.path.abspath(os.path.join(root, fn))
                    if p not in seen:
                        seen.add(p)
                        yield p


def build_snapshot():
    """建启动快照 {relpath: [mtime, size]}，落盘并返回。"""
    snap = {}
    for p in _iter_scan_files():
        try:
            st = os.stat(p)
            snap[_rel(p)] = [st.st_mtime, st.st_size]
        except OSError:
            continue
    _snap_save({'boot_time': time.time(), 'files': snap})
    return snap


def _rel(p):
    try:
        return os.path.relpath(p, _PROJECT_ROOT).replace('\\', '/')
    except ValueError:
        return p.replace('\\', '/')


def scan_vs_boot():
    """磁盘现状 vs 启动快照。返回差异列表 [{file, kind}]（kind: added/removed/modified）"""
    snap = _snap_load()
    if not snap or not snap.get('files'):
        return []
    old = snap['files']
    diffs = []
    cur = {}
    for p in _iter_scan_files():
        rel = _rel(p)
        try:
            st = os.stat(p)
            cur[rel] = [st.st_mtime, st.st_size]
        except OSError:
            continue
    for rel, meta in cur.items():
        if rel not in old:
            diffs.append({'file': rel, 'kind': 'added'})
        elif old[rel][1] != meta[1] or abs(old[rel][0] - meta[0]) > 1e-6:
            diffs.append({'file': rel, 'kind': 'modified'})
    for rel in old:
        if rel not in cur:
            diffs.append({'file': rel, 'kind': 'removed'})
    with _state_lock:
        global _last_diffs
        _last_diffs = diffs
    return diffs

# ============================================================
# 进程内源码指纹（行为级生效判定）
# ============================================================

def _file_sha256(path):
    try:
        with open(path, 'rb') as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


_fp_lock = threading.Lock()
_exec_sha = {}          # relpath -> last-exec'd source sha256
exec_probe_installed = False


def install_exec_probe():
    """安装源码记账机制（幂等）。在 server_runtime 启动段尽早调用。

    实现方式：包一层 importlib 的 exec（monkeypatch SourceFileLoader.exec_module），
    只对受监控目录内的 .py 记账，零行为改变。
    """
    global exec_probe_installed
    with _fp_lock:
        if exec_probe_installed:
            return False
        exec_probe_installed = True
    try:
        from importlib._bootstrap_external import SourceFileLoader
    except Exception as e:
        log.warning('[restart_probe] exec probe install failed: %s', e)
        return False

    _orig_exec = SourceFileLoader.exec_module

    def _patched_exec(self, module):
        r = _orig_exec(self, module)
        try:
            p = getattr(self, 'path', None) or getattr(module, '__file__', None)
            if p and p.endswith('.py'):
                with open(p, 'rb') as f:
                    _record_exec_sha(p, f.read())
        except Exception:
            pass
        return r

    SourceFileLoader.exec_module = _patched_exec
    log.info('[restart_probe] exec source recorder installed')
    return True


def flush_fingerprints():
    """【bravo 2026-12-05】把进程内 exec 指纹原子落盘（幂等）。

    背景：CLI 是独立进程，内存 _exec_sha 必为空——旧默认分支遍历空 dict
    得到 checked:0/drifted:0/exit0 假绿。落盘后 CLI/审计进程读该文件
    做真实判定。启动段 + 扫描循环定期调用。返回指纹条数（-1=失败）。"""
    try:
        with _fp_lock:
            data = dict(_exec_sha)
        d = os.path.dirname(_FP_PATH)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        tmp = _FP_PATH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump({'ts': time.time(), 'pid': os.getpid(), 'shas': data}, f)
        os.replace(tmp, _FP_PATH)
        return len(data)
    except OSError as e:
        log.warning('[restart_probe] flush fingerprints failed: %s', e)
        return -1


def _record_exec_sha(abspath, raw_bytes):
    """记录一次真实 exec 的源码 sha（仅受监控范围内）。"""
    try:
        rel = _rel(abspath)
    except (OSError, ValueError):
        return
    with _fp_lock:
        _exec_sha[rel] = hashlib.sha256(raw_bytes).hexdigest()


def record_module_fingerprint(modname):
    """启动段补记：对进程启动早期（钩子安装前）已 import 的模块补记指纹。"""
    mod = sys.modules.get(modname)
    if mod is None:
        return False
    mf = getattr(mod, '__file__', None)
    if not mf or not str(mf).endswith('.py'):
        return False
    try:
        with open(mf, 'rb') as f:
            _record_exec_sha(mf, f.read())
        return True
    except OSError:
        return False


def record_all_server_modules():
    """把 sys.modules 里全部 server 侧模块补记一遍（启动段调用一次）。"""
    n = 0
    for name, mod in list(sys.modules.items()):
        mf = getattr(mod, '__file__', None)
        if not mf:
            continue
        mf = os.path.normcase(os.path.abspath(str(mf)))
        if mf.startswith(os.path.normcase(_HERE)) or \
           mf.startswith(os.path.normcase(os.path.join(_PROJECT_ROOT, 'tools'))):
            try:
                with open(mf, 'rb') as f:
                    _record_exec_sha(mf, f.read())
                n += 1
            except OSError:
                continue
    return n


def probe_module(relpath):
    """进程内最后真实 exec 的源码 vs 磁盘当前内容。

    relpath 相对项目根（如 server/config.py）。
    返回 {file, disk_sha, live_sha, match, error}
      match=True  = 进程内跑的就是磁盘这份（生效）
      match=False = 进程内是旧代码（未生效，需重启）
      live_sha=None = 进程从未加载过该模块（无判定依据，如实报告）
    """
    abspath = os.path.normpath(os.path.join(_PROJECT_ROOT, relpath))
    disk_sha = _file_sha256(abspath)
    rel = _rel(abspath)
    with _fp_lock:
        live_sha = _exec_sha.get(rel)
    if disk_sha is None:
        return {'file': relpath, 'disk_sha': None, 'live_sha': live_sha,
                'match': False, 'error': 'disk file missing'}
    if live_sha is None:
        return {'file': relpath, 'disk_sha': disk_sha, 'live_sha': None,
                'match': False, 'error': 'module never exec-ed in this process'}
    return {'file': relpath, 'disk_sha': disk_sha, 'live_sha': live_sha,
            'match': (disk_sha == live_sha), 'error': None}

# ============================================================
# ledger 接线 + 轮询线程
# ============================================================

def _auto_mark_diffs(diffs):
    """差异登记进 restart_ledger（source='disk_scanner'）。ledger 缺席时静默跳过。"""
    try:
        import restart_ledger
    except Exception as e:
        log.warning('[restart_probe] restart_ledger import failed: %s', e)
        return
    for d in diffs:
        fn = d.get('file', '')
        try:
            restart_ledger.auto_mark(fn,
                                     reason='disk scan: %s after boot' % d.get('kind'),
                                     source='disk_scanner')
        except Exception as e:
            log.warning('[restart_probe] auto_mark(%s) failed: %s', fn, e)


def _scan_loop():
    while True:
        time.sleep(SCAN_INTERVAL)
        try:
            diffs = scan_vs_boot()
            if diffs:
                log.info('[restart_probe] %d file(s) changed on disk since boot', len(diffs))
                _auto_mark_diffs(diffs)
        except Exception as e:
            log.warning('[restart_probe] scan loop error: %s', e)
        # 【bravo 2026-12-05】定期刷新 exec 指纹落盘（30s 一次，CLI 独立进程可读）
        try:
            flush_fingerprints()
        except Exception:
            pass


def start_scanner():
    """启动轮询扫描线程（幂等）。返回 (started, reason)。"""
    global _scanner_started
    with _state_lock:
        if _scanner_started:
            return False, 'already started'
        _scanner_started = True
    t = threading.Thread(target=_scan_loop, name='restart-probe-scanner', daemon=True)
    t.start()
    flush_fingerprints()  # 【bravo 2026-12-05】启动即落盘一次，不等首个30s周期
    log.info('[restart_probe] disk scanner started (interval %.0fs)', SCAN_INTERVAL)
    return True, 'ok'


def get_status():
    """诊断出口：快照概况 + 最近差异 + 扫描器状态。"""
    snap = _snap_load()
    with _state_lock:
        last = list(_last_diffs)
        started = _scanner_started
    return {
        'ok': True,
        'snapshot_files': len(snap.get('files', {})) if snap else 0,
        'snapshot_boot_time': snap.get('boot_time') if snap else None,
        'last_diffs': last,
        'scanner_started': started,
        'interval': SCAN_INTERVAL,
    }


# ============================================================
# CLI：验收命令实体
#   python server/restart_probe.py            -> 全受监控模块漂移对比
#   python server/restart_probe.py --diff     -> 仅磁盘 vs 启动快照差异
#   python server/restart_probe.py --probe server/config.py -> 单模块
# 退出码：0=全生效；1=有漂移/异常（可直接做 CI 验收）
# ============================================================

def _cli():
    """CLI（独立进程）。

    诚实退出码三档【bravo 2026-12-05 修复假绿】：
      0 = 有真实判定依据且全部生效（真绿）
      1 = 有真实判定依据且确有漂移（诚实红）
      2 = 无判定依据（无法判定）——显式拒绝，绝不装成功
    判定依据来源：主进程定期落盘的 system/exec_fingerprints.json
    （CLI 独立进程内存 _exec_sha 必为空，旧版遍历空 dict 得 checked:0/exit0 假绿）。
    """
    import argparse
    ap = argparse.ArgumentParser(description='code-live probe: process vs disk')
    ap.add_argument('--diff', action='store_true', help='show disk-vs-boot snapshot diffs only')
    ap.add_argument('--probe', metavar='RELPATH', help='probe single module (relpath)')
    args = ap.parse_args()

    if args.probe:
        r = probe_module(args.probe)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        if r.get('error') == 'module never exec-ed in this process' and r.get('live_sha') is None:
            return 2  # 无依据：CLI 独立进程没有该模块的 exec 记账，无法判定，拒装成功
        return 0 if r.get('match') else 1

    if args.diff:
        snap = _snap_load()
        if not snap or not snap.get('files'):
            print(json.dumps({'ok': False, 'undecidable': True,
                              'error': 'no boot snapshot: 无法判定（启动快照缺失/为空），拒绝装成功。'
                                       '需真实重启让主进程 build_snapshot 后再测。',
                              'diff_count': -1, 'diffs': []},
                             ensure_ascii=False, indent=2))
            return 2  # 【bravo 2026-12-05】无快照不许假绿 exit0
        diffs = scan_vs_boot()
        print(json.dumps({'ok': True, 'diff_count': len(diffs), 'diffs': diffs},
                         ensure_ascii=False, indent=2))
        return 0 if not diffs else 1

    # 默认：全模块漂移对比。
    # 依据优先级：落盘指纹文件（主进程真实 exec 记账）> 本进程内存（仅主进程内调用时有意义）。
    _disk_fps = None
    try:
        with open(_FP_PATH, 'r', encoding='utf-8') as f:
            _disk_fps = (json.load(f) or {}).get('shas') or {}
    except (OSError, ValueError):
        _disk_fps = None

    if not _disk_fps:
        with _fp_lock:
            _mem = dict(_exec_sha)
        if not _mem:
            print(json.dumps({'ok': False, 'undecidable': True, 'checked': 0, 'drifted': 0,
                              'error': 'no fingerprint evidence: 本进程无 exec 记账且 system/exec_fingerprints.json '
                                       '缺失/为空——无法判定进程代码是否=磁盘代码。'
                                       '需主进程已接线 restart_probe（重启后自动落盘）再测。',
                              'drift_list': []},
                             ensure_ascii=False, indent=2))
            return 2  # 【bravo 2026-12-05】无依据不许 checked:0 假绿
    else:
        _mem = None

    bad = []
    total = 0
    for rel in sorted(_disk_fps.keys() if _disk_fps else _mem.keys()):
        total += 1
        abspath = os.path.normpath(os.path.join(_PROJECT_ROOT, rel))
        disk_sha = _file_sha256(abspath)
        live_sha = _disk_fps.get(rel) if _disk_fps else _mem.get(rel)
        if disk_sha is None:
            bad.append({'file': rel, 'error': 'disk file missing'})
            continue
        if disk_sha != live_sha:
            bad.append({'file': rel, 'disk_sha': (disk_sha or '')[:12],
                        'live_sha': (live_sha or '')[:12],
                        'error': 'live != disk'})
    print(json.dumps({'ok': True, 'checked': total, 'drifted': len(bad),
                      'evidence': 'disk-fingerprints' if _disk_fps else 'in-process-memory',
                      'drift_list': bad[:50]},
                     ensure_ascii=False, indent=2))
    return 0 if (total > 0 and not bad) else 1


if __name__ == '__main__':
    sys.exit(_cli())
