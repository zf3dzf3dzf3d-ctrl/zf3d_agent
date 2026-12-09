# -*- coding: utf-8 -*-
"""server/doctor.py —— 跨平台部署自检 + 环境体检（charlie，2026-12-05 跨平台与部署攻坚第三车道）

零第三方依赖（纯 stdlib），可在 Windows/Linux/macOS 三平台直接运行：
    python server/doctor.py            # 人话输出（[PASS]/[WARN]/[FAIL]）
    python server/doctor.py --json     # JSON 输出（CI/脚本消费）
    python server/doctor.py --strict   # WARN 也计为失败（exit 1）

退出码语义：0=通过（--strict 下 warn 也归零失败）；1=存在 FAIL（或 --strict 下有 WARN）。
检查面（16 项）：
  部署自检（本车道新增）：Python 版本/WindowsApps stub、端口占用、platform_compat 兼容层、
  磁盘空间、写入权限、requirements(.lock) 三件套、lock 哈希覆盖、硬编码盘符扫描、启动脚本在位；
  环境体检（合并自旧版 doctor.py，每一项对应一次真实翻车）：中文路径读写、原子写
  （tmp+os.replace，复用生产 steady_store）、关键配置文件 JSON 可解析、状态文件 schema、
  服务 /api/health 探活（未在线不算失败）。
"""
import io
import json
import os
import platform
import re
import shutil
import socket
import sys
import tempfile
import time as _t

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, 'server')
DEFAULT_PORT = 8630
MIN_PY = (3, 11)


def _check(cid, ok, level, detail):
    """组装单项结果。ok=False 且 level='fail' 计失败；ok=False 且 level='warn' 计警告。"""
    return {'id': cid, 'ok': bool(ok), 'level': level, 'detail': detail}


def check_platform_info():
    return _check('platform_info', True, 'info',
                  'system=%s release=%s machine=%s' % (platform.system(), platform.release(), platform.machine()))


def check_python_version():
    v = sys.version_info
    ok = (v.major, v.minor) >= MIN_PY
    return _check('python_version', ok, 'fail' if not ok else 'info',
                  'Python %d.%d.%d（要求 >= %d.%d）' % (v.major, v.minor, v.micro, MIN_PY[0], MIN_PY[1]))


def check_stub():
    """Windows 商店 stub 假 python：静默退出码 49、无输出（requirements.txt 头部注明的坑）。"""
    exe = sys.executable or ''
    if os.name == 'nt' and ('WindowsApps' in exe):
        return _check('python_stub', False, 'fail',
                      '当前解释器疑似 WindowsApps 商店 stub：%s —— 请改用 py 启动器或完整 python.exe' % exe)
    return _check('python_stub', True, 'info', '解释器路径正常：%s' % exe)


def check_port(port=DEFAULT_PORT):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(('127.0.0.1', port))
        return _check('port_available', True, 'info', '端口 %d 空闲' % port)
    except OSError:
        return _check('port_available', False, 'warn',
                      '端口 %d 已被占用——可能服务已在运行；全新部署请先释放该端口' % port)
    finally:
        try:
            s.close()
        except Exception:
            pass


def check_compat_layer():
    """L0 兼容层必须可导入且三平台布尔恰一为真、py_exe 有效。"""
    try:
        if SERVER not in sys.path:
            sys.path.insert(0, SERVER)
        import platform_compat as pc
    except Exception as e:
        return _check('compat_layer', False, 'fail', 'platform_compat 导入失败：%r' % e)
    flags = [bool(getattr(pc, a, False)) for a in ('IS_WIN', 'IS_LINUX', 'IS_MAC')]
    if sum(flags) != 1:
        return _check('compat_layer', False, 'fail',
                      '平台布尔异常 IS_WIN/IS_LINUX/IS_MAC = %r（应恰一为真）' % flags)
    exe = getattr(pc, 'py_exe', None)
    if callable(exe):  # py_exe 可能是取值函数（platform_compat 内部封装），调用拿真实路径
        try:
            exe = exe()
        except Exception:
            exe = None
    if not exe or not os.path.exists(exe):
        return _check('compat_layer', False, 'warn', 'compat.py_exe 指向不存在的解释器：%r' % exe)
    return _check('compat_layer', True, 'info',
                  '兼容层正常（IS_WIN=%s IS_LINUX=%s IS_MAC=%s，py_exe=%s）' % (flags[0], flags[1], flags[2], exe))


def check_disk(min_gb=2.0, warn_gb=5.0):
    try:
        total, used, free = shutil.disk_usage(ROOT)
        free_gb = free / (1024 ** 3)
        if free_gb < min_gb:
            return _check('disk_space', False, 'fail', '磁盘剩余 %.2f GB（低于部署下限 %.0f GB）' % (free_gb, min_gb))
        if free_gb < warn_gb:
            return _check('disk_space', False, 'warn', '磁盘剩余 %.2f GB（低于建议 %.0f GB）' % (free_gb, warn_gb))
        return _check('disk_space', True, 'info', '磁盘剩余 %.2f GB' % free_gb)
    except Exception as e:
        return _check('disk_space', False, 'warn', '磁盘检测失败：%r' % e)


def check_write_perm():
    """仓库根与 server/data/ 两处真实写删测试（部署最常见的静默失败源）。"""
    results = []
    for d in (ROOT, os.path.join(SERVER, 'data')):
        try:
            os.makedirs(d, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix='zf_doctor_', dir=d)
            os.write(fd, b'zf-doctor-probe')
            os.close(fd)
            os.remove(tmp)
            results.append('%s OK' % os.path.relpath(d, ROOT))
        except Exception as e:
            return _check('write_perm', False, 'fail', '写入失败 %s：%r' % (os.path.relpath(d, ROOT), e))
    return _check('write_perm', True, 'info', '写入权限正常（%s）' % '；'.join(results))


def check_requirements():
    """requirements.txt + 跨平台 lock 必须在库；Windows 下 win.lock 也必须在库。"""
    missing = []
    req = os.path.join(ROOT, 'requirements.txt')
    if not os.path.exists(req):
        missing.append('requirements.txt')
    lock = os.path.join(SERVER, 'requirements.lock')
    if not os.path.exists(lock):
        missing.append('server/requirements.lock')
    if os.name == 'nt':
        wlock = os.path.join(SERVER, 'requirements.win.lock')
        if not os.path.exists(wlock):
            missing.append('server/requirements.win.lock')
    if missing:
        return _check('requirements_locks', False, 'fail', '缺失依赖清单：%s' % '、'.join(missing))
    return _check('requirements_locks', True, 'info',
                  'requirements.txt + server/requirements.lock%s 在位' % (' + server/requirements.win.lock' if os.name == 'nt' else ''))


def check_lock_hashes():
    lock = os.path.join(SERVER, 'requirements.lock')
    try:
        with io.open(lock, encoding='utf-8', errors='ignore') as f:
            body = f.read()
        n = body.count('--hash=')
        if n == 0:
            return _check('lock_hashes', False, 'warn',
                          'requirements.lock 无 --hash 条目：请运行 py tools/quality/add_lock_hashes.py 补哈希')
        return _check('lock_hashes', True, 'info', 'requirements.lock 含 %d 个 --hash 条目' % n)
    except Exception as e:
        return _check('lock_hashes', False, 'warn', 'lock 哈希检查失败：%r' % e)


def check_hardpath(max_files=3000):
    """扫描 server/ 代码（排除 data/ 归档区与 __pycache__）硬编码盘符。

    【攻坚二期 2026-12-05 alpha】检测升级，压误报保真债：
    - 跳过整行注释（# 开头）；
 - 白名单正确跨平台范式：os.environ.get('X', 默认值拼接) / shutil.which(...) or 裸命令名
      （env/PATH 优先 + 盘符兜底，换机自适应，不属可移植性债）；
    - 整文件跳过 selftest.py（测试故意写入坏样本，假阳性源）；
    warn 时 detail 附命中 Top5 文件便于定位。纯信息/告警，不计 fail。
    """
    pat = re.compile(r'["\']([A-Za-z]:[\\/])')
    ok_pat = re.compile(r'os\.environ\.get\(|shutil\.which\(|[^.\w]which\(|os\.name\s*==')  # os.name== 分支：平台条件默认值（如 ffmpeg_path._DEFAULT 的 nt/posix 双分支）属有意设计
    skip_files = {'selftest.py'}
    hits_files = {}
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(SERVER):
        dirnames[:] = [d for d in dirnames if d not in ('data', '__pycache__', '.git')]
        for fn in filenames:
            if not fn.endswith('.py'):
                continue
            scanned += 1
            if scanned > max_files:
                break
            if fn in skip_files:
                continue
            try:
                with io.open(os.path.join(dirpath, fn), encoding='utf-8', errors='ignore') as f:
                    for ln in f:
                        if not pat.search(ln):
                            continue
                        if ok_pat.search(ln):
                            continue  # env 兜底/which 优先正确范式
                        if ln.strip().startswith('#'):
                            continue  # 整行注释
                        hits_files[fn] = hits_files.get(fn, 0) + 1
            except Exception:
                continue
    if hits_files:
        top = ', '.join('%s(%d)' % (k, v) for k, v in
                        sorted(hits_files.items(), key=lambda kv: -kv[1])[:5])
        return _check('hardpath_scan', False, 'warn',
                      '%d/%d 个 server 代码文件含硬编码盘符（Top: %s）' % (len(hits_files), scanned, top))
    return _check('hardpath_scan', True, 'info',
                  'server 代码无硬编码盘符（扫描 %d 文件；env兜底/which优先/注释已白名单）' % scanned)


def check_launchers():
    """Windows 车道启动器在位性；非 Windows 平台降为 info 跳过。"""
    if os.name != 'nt':
        return _check('launchers', True, 'info', '非 Windows 平台，Windows 启动器检查跳过')
    bat = os.path.join(ROOT, '.启动朱峰智能体.bat')
    vbs = os.path.join(ROOT, '启动朱峰智能体_无窗口.vbs')
    have = [n for n, p in (('启动bat', bat), ('无窗口vbs', vbs)) if os.path.exists(p)]
    if not have:
        return _check('launchers', False, 'warn', '未找到任何 Windows 启动器（启动bat/无窗口vbs）')
    return _check('launchers', True, 'info', 'Windows 启动器在位：%s' % '、'.join(have))


# ---- 环境体检五项（合并自旧版 doctor.py，每一项对应一次真实翻车史） ----

def check_chinese_paths():
    """中文路径 + 中文内容写读回环（旧 T02）：编码不对则全站故障。"""
    probe_dir = os.path.join(SERVER, 'data', '体检探针目录')
    probe = os.path.join(probe_dir, '记忆探针.md')
    try:
        os.makedirs(probe_dir, exist_ok=True)
        with io.open(probe, 'w', encoding='utf-8') as f:
            f.write('中文内容测试')
        with io.open(probe, 'r', encoding='utf-8') as f:
            back = f.read()
        ok = (back == '中文内容测试')
        detail = '中文路径 + 中文内容写读回环正常' if ok else '中文内容写读回环不一致（编码损坏）'
    except Exception as e:
        ok, detail = False, '中文路径探针失败：%r' % e
    finally:
        try:
            os.remove(probe)
            os.rmdir(probe_dir)
        except OSError:
            pass
    return _check('chinese_paths', ok, 'fail' if not ok else 'info', detail)


def check_atomic_write():
    """原子写探针（旧 T03）：tmp+os.replace，复用生产同款 steady_store。"""
    try:
        if SERVER not in sys.path:
            sys.path.insert(0, SERVER)
        from engines.common import steady_store  # 生产同款实现；缺失时降级 warn 不硬崩
    except Exception as e:
        return _check('atomic_write', False, 'warn', 'steady_store 不可用，原子写未探（%r）' % e)
    try:
        st = steady_store.JobStore(os.path.join(SERVER, 'data', '.doctor_probe.json'))
        try:
            assert st.update('probe', 'claimed', task='doctor'), 'update claimed 失败'
            assert st.update('probe', 'done', result='ok'), 'update done 失败'
            assert not os.path.exists(st.path + '.tmp'), '残留 .tmp——原子替换未生效'
            return _check('atomic_write', True, 'info', 'tmp+os.replace 原子写往返正常')
        finally:
            try:
                os.remove(st.path)
            except OSError:
                pass
    except Exception as e:
        return _check('atomic_write', False, 'fail', '原子写探针失败：%r' % e)


def check_key_files():
    """关键配置文件 JSON 可解析（旧 T05）：缺失=warn（新机合法），损坏=fail。"""
    items = [('private/port.json', os.path.join(ROOT, 'private', 'port.json')),
             ('public/config/models.json', os.path.join(ROOT, 'public', 'config', 'models.json')),
             ('private/api_keys.json', os.path.join(ROOT, 'private', 'api_keys.json')),
             ('server/data/trustee_macros.json', os.path.join(SERVER, 'data', 'trustee_macros.json'))]
    missing, corrupt, okn = [], [], []
    for name, p in items:
        if not os.path.isfile(p):
            missing.append(name)
            continue
        try:
            with io.open(p, 'r', encoding='utf-8-sig') as f:
                json.load(f)
            okn.append(name)
        except Exception as e:
            corrupt.append('%s(%s)' % (name, e))
    if corrupt:
        return _check('key_files', False, 'fail', '配置文件损坏：%s' % '；'.join(corrupt))
    if missing:
        return _check('key_files', False, 'warn',
                      '可解析: %s；缺失（新机合法）: %s' % ('、'.join(okn) or '无', '、'.join(missing)))
    return _check('key_files', True, 'info', '全部可解析：%s' % '、'.join(okn))


def check_state_files():
    """状态文件 schema 健康（旧 T06）：town_jobs.json/trustee.json；损坏=warn（重启会重建）。"""
    msgs = []
    ok = True
    tj = os.path.join(SERVER, 'data', 'town_jobs.json')
    if os.path.isfile(tj):
        try:
            with io.open(tj, 'r', encoding='utf-8') as f:
                d = json.load(f)
            jobs = d.get('jobs')
            if not isinstance(jobs, list):
                ok = False
                msgs.append('town_jobs.json schema 异常（jobs 非列表）')
            else:
                n_open = sum(1 for j in jobs if isinstance(j, dict) and j.get('state') not in ('done', 'failed', 'dead'))
                msgs.append('town_jobs.json %d 条(在途%d)' % (len(jobs), n_open))
        except Exception as e:
            ok = False
            msgs.append('town_jobs.json 损坏: %s（下次重启会重建，历史丢失）' % e)
    st = os.path.join(SERVER, 'data', 'trustee.json')
    if os.path.isfile(st):
        try:
            with io.open(st, 'r', encoding='utf-8') as f:
                json.load(f)
            msgs.append('trustee.json 可解析')
        except Exception as e:
            ok = False
            msgs.append('trustee.json 损坏: %s' % e)
    if not msgs:
        return _check('state_files', True, 'info', '状态文件尚不存在（首单派发后生成）')
    return _check('state_files', ok, 'warn' if not ok else 'info', '；'.join(msgs))


def check_server_online():
    """服务探活（旧 T07）：未在线不算失败（全新部署本来就没起）。"""
    import urllib.request
    port = DEFAULT_PORT
    try:
        with io.open(os.path.join(ROOT, 'private', 'port.json'), 'r', encoding='utf-8-sig') as f:
            port = int(json.load(f).get('api_port', DEFAULT_PORT))
    except Exception:
        pass
    try:
        with urllib.request.urlopen('http://127.0.0.1:%d/api/health' % port, timeout=3) as r:
            if r.status == 200:
                return _check('server_online', True, 'info', '服务在线（port %d，/api/health 200）' % port)
            return _check('server_online', True, 'info', '服务在线但 /api/health 状态 %s（port %d）' % (r.status, port))
    except Exception:
        return _check('server_online', True, 'info', '服务未在线（port %d）——启动后即可访问，非自检失败' % port)


def check_root_hygiene():
    """server 根目录卫生门禁（治理20261206 charlie）：.bak 红线 + 重定向日志回流侦测。

    - server 根出现 *.bak → fail（自家 R2 红线：bak 不许落版本区）
    - 已重定向的日志名（restart_out/tray_child_server/auto_idle_restart/global_hotkey/
      server_stdout/crash/diag_body_400/录屏诊断）在根目录出现：
        mtime 晚于门禁时刻 = 新回流 → fail；更早 = 历史残留 → warn（迁 server/logs/ 或 archive）
    - 其他根级 .log/.jsonl → warn（人工判断）
    """
    import time as _t
    gate_ts = _t.mktime((2026, 12, 6, 6, 50, 0, 0, 0, 0))
    server_dir = os.path.join(ROOT, 'server')
    fails, warns = [], []
    KNOWN = ('restart_out', 'tray_child_server', 'auto_idle_restart', 'global_hotkey',
             'server_stdout', 'crash', 'diag_body_400', '录屏诊断')
    for name in os.listdir(server_dir):
        low = name.lower()
        if low.endswith('.bak'):
            fails.append(name + ' (.bak 违 R2)')
            continue
        if not low.endswith(('.log', '.jsonl')):
            continue
        stem = os.path.splitext(name)[0].lower()
        if any(stem.startswith(k.lower()) for k in KNOWN):
            try:
                fresh = os.path.getmtime(os.path.join(server_dir, name)) > gate_ts
            except OSError:
                fresh = False
            (fails if fresh else warns).append(name + (' (新回流!)' if fresh else ' (历史残留)'))
        else:
            warns.append(name)
    ok = not fails
    if ok:
        detail = '根目录干净' + (('；warn: ' + ', '.join(warns)) if warns else '')
    else:
        detail = '残留: %s %s' % ('; '.join(fails), ('warn: ' + ', '.join(warns)) if warns else '')
    return _check('root_hygiene', ok, 'fail', detail)


def check_tool_meta_mirror():
    """D7（bravo 2026-12-06）：前端 TOOLS_META 镜像漂移体检。

    镜像件 public/js/tools-defs-meta.js 是后端 TOOL_META 的生成件（tools/quality/
    gen_tools_meta_mirror.py）。改了后端忘跑生成器 → 前端元数据陈旧 → 工具面板
    能力/风险标注与实际行为不符。此处复跑生成器比对（不落盘），漂移=warn 留痕
    （pre-commit 第8棒已硬拦，doctor 只做运行时提醒，不阻断部署体检）。
    """
    import subprocess
    import sys as _sys
    try:
        r = subprocess.run([_sys.executable, 'tools/quality/gen_tools_meta_mirror.py', '--check'],
                           capture_output=True, text=True, cwd=ROOT, timeout=60,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        if r.returncode == 0:
            tail = (r.stdout or '').strip().splitlines()
            return _check('tool_meta_mirror', True, 'fail',
                          tail[-1] if tail else '前端 META 镜像与后端真源一致')
        return _check('tool_meta_mirror', False, 'warn',
                      '前端 META 镜像漂移（生成器漏跑）：跑 python\\python.exe tools\\quality\\gen_tools_meta_mirror.py')
    except Exception as e:
        return _check('tool_meta_mirror', False, 'warn', 'META 镜像体检执行失败（不阻断）：%r' % e)


def check_zf_env_registry():
    """ZF_* 逃生口环境变量登记表漂移审计（治理20261206 第13组 C8 bravo）。

    扫描生产域（server/tools/plugins/engines）代码全部 ZF_* 读取点，与
    docs/ZF逃生口环境变量登记表.md 对账：
    - 未登记（代码有读取点/表无）→ warn：新逃生口未入账，可见性缺口；
    - 幽灵登记（表有/生产代码已无读取点）→ warn：死账，误导运维。
    扫描器与登记表：server/zf_env_registry.py（--gen 可重生成表初稿）。
    """
    try:
        here = os.path.dirname(os.path.abspath(__file__))
        if here not in sys.path:
            sys.path.insert(0, here)
        import zf_env_registry as zfer
        found, nfiles = zfer.scan_env_vars()
        registered = zfer.load_registry()
        missing, ghost = zfer.diff_drift(found, registered)
        if not missing and not ghost:
            return _check('zf_env_registry', True, 'info',
                          'ZF_* 登记表与代码一致（生产文件 %d，变量 %d 全登记）' % (nfiles, len(found)))
        bits = []
        if missing:
            bits.append('未登记 %d 个（Top5: %s）' % (len(missing), ', '.join(sorted(missing)[:5])))
        if ghost:
            bits.append('幽灵登记 %d 个（%s）' % (len(ghost), ', '.join(sorted(ghost)[:5])))
        return _check('zf_env_registry', False, 'warn',
                      'ZF_* 逃生口登记表漂移：%s（请更新 docs/ZF逃生口环境变量登记表.md）' % '；'.join(bits))
    except Exception as e:
        return _check('zf_env_registry', False, 'warn', 'zf_env 审计执行失败（不阻断 doctor）：%r' % e)


def run_all_checks():
    checks = [
        check_platform_info(),
        check_python_version(),
        check_stub(),
        check_compat_layer(),
        check_port(),
        check_disk(),
        check_write_perm(),
        check_requirements(),
        check_lock_hashes(),
        check_hardpath(),
        check_launchers(),
        check_zf_env_registry(),  # 治理20261206 第13组C8：ZF_* 逃生口登记表漂移审计（bravo）
        check_root_hygiene(),  # 治理20261206：server 根目录残留+日志回流门禁（charlie 治理自证车道）
        check_tool_meta_mirror(),  # D7（bravo 2026-12-06）：前端 META 镜像漂移体检（生成器漏跑侦测）
        check_rebuild_baseline(),  # D9 评测基线并入：重构分支冻结清单对账，防静默丢分支（bravo 2026-12-06）
        # 环境体检（旧 doctor.py 合并）
        check_chinese_paths(),
        check_atomic_write(),
        check_key_files(),
        check_state_files(),
        check_server_online(),
    ]
    n_fail = sum(1 for c in checks if not c['ok'] and c['level'] == 'fail')
    n_warn = sum(1 for c in checks if not c['ok'] and c['level'] == 'warn')
    return {
        'ok': n_fail == 0,
        'fail': n_fail,
        'warn': n_warn,
        'python': '%d.%d.%d' % sys.version_info[:3],
        'os': platform.platform(),
        'checks': checks,
    }


def _human(report):
    lines = []
    lines.append('==== 朱峰智能体 部署自检+环境体检 (server/doctor.py) ====')
    lines.append('环境: Python %s @ %s' % (report['python'], report['os']))
    for c in report['checks']:
        m = '[FAIL]' if (not c['ok'] and c['level'] == 'fail') else ('[WARN]' if not c['ok'] else '[PASS]')
        lines.append('%s %-18s %s' % (m, c['id'], c['detail']))
    lines.append('----')
    lines.append('结果: %s（FAIL=%d WARN=%d）' % ('通过' if report['ok'] else '未通过', report['fail'], report['warn']))
    return '\n'.join(lines)


def check_rebuild_baseline():
    """重构基线回归门禁（D9 评测基线并入，bravo 2026-12-06）。

    docs/重构基线-20261130-{get,post}分支清单.txt 是 2026-11-30 巨型 if-elif
    分发链机械迁移前的冻结分支清单（get 199 行 / post 223 行）。对每一行
    "N: if path == '/api/xxx'" 分支行，要求其路径子串 "( /api/xxx)" 仍出现在
    现行分发链（api_dispatch_get/post.py）源码里——防重构中静默丢分支。
    基线文件缺失=warn（首迁机合法）；分支丢失=fail（真回归）。
    """
    results = []
    for name, rel in (('get', 'docs/重构基线-20261130-get分支清单.txt'),
                      ('post', 'docs/重构基线-20261130-post分支清单.txt')):
        base_p = os.path.join(ROOT, rel)
        if not os.path.isfile(base_p):
            return _check('rebuild_baseline', False, 'warn', '基线清单缺失: %s（无法对账）' % rel)
        cur_p = os.path.join(ROOT, 'server', 'routes', 'api_dispatch_%s.py' % name)
        try:
            cur = io.open(cur_p, 'r', encoding='utf-8').read()
            base = io.open(base_p, 'r', encoding='utf-8').read().splitlines()
        except Exception as e:
            return _check('rebuild_baseline', False, 'warn', '%s 基线对账读失败: %r' % (name, e))
        # 现行真源 = routes 目录全部源码拼接（@route_get 注册表 + legacy 巨链都在其中）
        routes_dir = os.path.join(ROOT, 'server', 'routes')
        for fn in os.listdir(routes_dir):
            if fn.endswith('.py'):
                try:
                    cur += io.open(os.path.join(routes_dir, fn), 'r', encoding='utf-8').read()
                except Exception:
                    pass
        # 插件自有路由（如 ui.fps-guard 走插件 mixin）也在对账范围
        plugins_dir = os.path.join(ROOT, 'plugins')
        if os.path.isdir(plugins_dir):
            for dirpath, _dirs, files in os.walk(plugins_dir):
                for fn in files:
                    if fn.endswith('.py'):
                        try:
                            cur += io.open(os.path.join(dirpath, fn), 'r', encoding='utf-8', errors='replace').read()
                        except Exception:
                            pass
        lost = []
        n_branch = 0
        # 有案可查的退役分支白名单：插件化迁移退役（b2009abb 2026-12-05 ui.fps-guard 插件
        # 收编后 js 为 0 字节占位、API 无任何生产消费点，属「有案可查的退役」而非回归）。
        # 后续退役分支退役时在此登记 路径→理由，保持台账可追溯。
        RETIRED = {
            '/api/fps-guard/list': 'ui.fps-guard 插件化退役(b2009abb),js 0字节占位无消费',
            '/api/fps-guard/report': 'ui.fps-guard 插件化退役(b2009abb),js 0字节占位无消费',
        }
        for line in base:
            m = re.match(r'\s*\d+:\s*(?:el)?if path == [\'"]([^\'"]+)[\'"]', line)
            if not m:
                continue
            n_branch += 1
            p = m.group(1)
            if p in RETIRED:
                continue  # 退役白名单：有案可查，不算丢失（台账见 RETIRED 注释）
            # 现行链形态：if path == '/api/x'（单/双引号两种）或已迁注册表 @route_get('/api/x')
            if ("'%s'" % p) not in cur and ('"%s"' % p) not in cur:
                lost.append(p)
        results.append('%s基线 %d 分支, 退役 %d, 丢 %d' % (name, n_branch, len(RETIRED), len(lost)))
        if lost:
            return _check('rebuild_baseline', False, 'fail',
                          '%s：基线分支在现行分发链中丢失: %s（重构回归！）' % ('；'.join(results), ', '.join(lost[:5])))
    return _check('rebuild_baseline', True, 'info', '重构基线对账通过：%s' % '；'.join(results))


def collect_fixables():
    """一键修复项收集（D9 /doctor 产品化，bravo 2026-12-06）。

    返回 [{id, title, desc, safe}]；safe=True 表示无需确认可由页面一键执行。
    全部走 server/trash.py 回收区（可恢复），不真删。
    """
    import trash
    out = []
    server_dir = os.path.join(ROOT, 'server')
    gate_ts = _t.mktime((2026, 12, 6, 6, 50, 0, 0, 0, 0))
    KNOWN = ('restart_out', 'tray_child_server', 'auto_idle_restart', 'global_hotkey',
             'server_stdout', 'crash', 'diag_body_400', '录屏诊断')
    baks, logs = [], []
    try:
        for name in os.listdir(server_dir):
            low = name.lower()
            p = os.path.join(server_dir, name)
            if low.endswith('.bak'):
                baks.append(p)
                continue
            if low.endswith(('.log', '.jsonl')):
                stem = os.path.splitext(name)[0].lower()
                if any(stem.startswith(k.lower()) for k in KNOWN):
                    try:
                        fresh = os.path.getmtime(p) > gate_ts
                    except OSError:
                        fresh = False
                    logs.append(p + ('|fresh' if fresh else '|stale'))
    except OSError:
        pass
    if baks:
        out.append({'id': 'server_bak', 'title': '清理 server/ 根 *.bak',
                    'desc': '%d 个（R2 红线：bak 不落版本区，移入回收区 zf-trash 可恢复）' % len(baks),
                    'safe': True, '_files': baks})
    if logs:
        out.append({'id': 'server_logs', 'title': '清理 server/ 根残留日志',
                    'desc': '%d 个（重定向日志回流/历史残留，移入回收区可恢复）' % len(logs),
                    'safe': True, '_files': [x.split('|')[0] for x in logs]})
    try:
        import zf_env_registry as zfer
        found, _nf = zfer.scan_env_vars()
        registered = zfer.load_registry()
        missing, _ghost = zfer.diff_drift(found, registered)
        if missing:
            out.append({'id': 'regen_env_registry', 'title': '重生成 ZF_* 登记表',
                        'desc': '%d 个未登记（docs/ZF逃生口环境变量登记表.md 追加，需重启进程生效）' % len(missing),
                        'safe': True, '_missing': sorted(missing)})
    except Exception:
        pass
    items = trash.list_items()
    if items:
        out.append({'id': 'empty_trash', 'title': '回收区 47 天保留期清理',
                    'desc': '当前 %d 条在箱（到期可清；purge 不可恢复）' % len(items),
                    'safe': False})
    return out


def run_fix(action, item_id=None):
    """执行修复动作（/api/doctor/fix 后端）。返回 (ok, detail)。

    - server_bak / server_logs: 逐个 move_to_trash（回收区可恢复），失败逐条收集不中断；
    - restart_check_fix: 重跑 check_root_hygiene 回读验证（自证闭环）;
    - empty_trash: 仅清过期条目（purge 到期项；safe=False 已在页面二次确认）;
    - regen_env_registry: gen_registry_md 重写登记表（git 可回滚）。
    """
    import trash
    if action == 'server_bak' or action == 'server_logs':
        moved, errs = [], []
        fx_found = False
        for fx in collect_fixables():
            if fx['id'] == action:
                fx_found = True
                for p in fx.get('_files') or []:
                    try:
                        trash.move_to_trash(p, source='doctor_fix')
                        moved.append(os.path.basename(p))
                    except Exception as e:
                        errs.append('%s: %r' % (os.path.basename(p), e))
        if not fx_found:
            return False, '当前无 %s 项（清单已空，可能已被清理）' % action
        return (not errs), ('已移入回收区 %d 个: %s%s' % (len(moved), ', '.join(moved[:5]), ('；失败: %s' % '; '.join(errs[:3])) if errs else ''))
    if action == 'restart_check_fix':
        c = check_root_hygiene()
        return c['ok'], c['detail']
    if action == 'empty_trash':
        now = _t.time() * 1000
        purged, errs = 0, []
        for it in trash.list_items():
            if (it.get('expires_at') or 0) <= now:
                try:
                    trash.purge(it['id'])
                    purged += 1
                except Exception as e:
                    errs.append('#%s: %r' % (it.get('id'), e))
        return (not errs), ('已清除过期 %d 条%s' % (purged, ('；失败: %s' % '; '.join(errs[:3])) if errs else ''))
    if action == 'regen_env_registry':
        try:
            import zf_env_registry as zfer
            md = zfer.gen_registry_md()
            reg = os.path.join(ROOT, 'docs', 'ZF逃生口环境变量登记表.md')
            with io.open(reg, 'w', encoding='utf-8', newline='\n') as f:
                f.write(md)
            return True, '登记表已重生成: %s（git 可回滚）' % reg
        except Exception as e:
            return False, '重生成失败: %r' % e
    return False, '未知动作: %s' % action


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    strict = '--strict' in argv
    as_json = '--json' in argv
    report = run_all_checks()
    exit_fail = report['fail'] + (report['warn'] if strict else 0)
    if as_json:
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(_human(report))
    return 1 if exit_fail else 0


if __name__ == '__main__':
    sys.exit(main())
