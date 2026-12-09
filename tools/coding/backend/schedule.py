#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""schedule - Run shell commands at a controlled interval."""

import json
import os
import subprocess
import sys
import threading
import time
from collections import deque

# 【bravo 2026-12-05 二轮 A2】cron 表达式触发器（同目录 cron_expr.py，纯标准库）。
# 显式把本文件目录插到 sys.path：无论框架以何种 cwd/方式加载本工具，
# 兄弟模块都能被 from cron_expr import ... 命中（alpha 的内联导入同样受益）。
try:
    import cron_expr  # noqa: F401
except ImportError:
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import cron_expr  # noqa: F401
    except ImportError:
        cron_expr = None  # start 用 cron 参数时显式报错（fail-closed）

# 【alpha 2026-12-06 定时调度二期·D2】task_dag 依赖编排评估器（同目录纯函数库）：
# start 用 depends_on 时做存在性/环检测 fail-closed 校验；_run_loop 每轮做依赖门禁。
try:
    import task_dag  # noqa: F401
except ImportError:
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import task_dag  # noqa: F401
    except ImportError:
        task_dag = None  # start 用 depends_on 参数时显式报错（fail-closed）


TOOL_NAME = 'schedule'
MAX_ACTIVE_TASKS = 10
MIN_INTERVAL_SECONDS = 0.5
MAX_INTERVAL_SECONDS = 86400
DEFAULT_COMMAND_TIMEOUT = 300
MAX_COMMAND_TIMEOUT = 3600
# 【2026-12-05 bravo·Shell执行与后台任务攻坚】三大可观测性/可靠性升级：
HISTORY_LIMIT = 20                # H1 执行历史：每任务滚动保留最近 N 次记录（内存态，不落盘）
HISTORY_TAIL_CHARS = 4000         # H1 单条记录输出尾最多保留字符数
FAIL_AUTO_STOP_THRESHOLD = 3      # H2 连续失败自动停默认阈值（0=禁用，start 可传 fail_threshold 覆盖）
_MAX_BACKOFF_MS = 30 * 60000      # 【二轮 B】熔断指数退避上限 30 分钟
BACKOFF_BASE_MS = 60000           # 【二轮 B3】退避基数默认 60s（start 可传 backoff_base_ms，0=禁用退避）
# 【W3 持久化 2026-10-30】任务定义落盘 server/data/schedules.json，重启后回载。
# 【auto_start 2026-11-25 bravo 修复死机缺口】带 auto_start=true 的任务重启后自动续跑；
#   手动 stop 视为用户意图，清除 auto_start（重启后不再复活）。
PERSIST_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__))))), 'server', 'data', 'schedules.json')
_PERSIST_FIELDS = ('name', 'code', 'interval', 'command_timeout', 'max_times',
                   'stop_on_success', 'stop_on_output', 'times_executed',
                   'last_exit_code', 'last_executed_at', 'started_at', 'auto_start',
                   'fail_threshold',
                   # 【bravo 2026-12-05 二轮 A2/B】cron 触发器 + 指数退避熔断字段持久化
                   'cron', 'fail_backoff_ms', 'backoff_base_ms',
                   # 【alpha 2026-12-06 二期 D2】依赖编排四字段持久化：restart/重启后定义不丢
                   'depends_on', 'depends_mode', 'depends_timeout_secs')
# 【alpha 2026-12-05 定时调度攻坚 P1-2】cron 表达式随任务持久化：restart/重启后定义不丢
CRON_MISFIRE_GRACE = 3600.0  # cron 任务错过补跑窗口（秒）；业界 APScheduler misfire_grace_time 同义

# 【2026-11-25 bravo 修复】任务命令统一在项目根目录执行：
# server 进程重启后 cwd 可能漂移（01:15 重启后漂离项目根，相对路径命令全部
# "系统找不到指定的路径" exit 1）。显式锚定 cwd=项目根，任务命令写相对路径即稳。
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))
_tasks = {}
_tasks_lock = threading.Lock()


def _save_tasks_locked():
    """必须在已持有 _tasks_lock 时调用。全量快照写 json（tmp+rename 原子替换）。"""
    try:
        os.makedirs(os.path.dirname(PERSIST_PATH), exist_ok=True)
        snapshot = [{k: task.get(k) for k in _PERSIST_FIELDS} for task in _tasks.values()]
        tmp = PERSIST_PATH + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(snapshot, f, ensure_ascii=False, indent=1)
        os.replace(tmp, PERSIST_PATH)
    except Exception:
        pass  # 持久化失败不影响主流程


def _load_tasks():
    """模块加载时回载历史任务定义。

    【2026-11-25 bravo 修复】原版重启后全部 running=False（persisted, not auto-started），
    导致昨晚建立的「永不停止」基础设施（evolution_heartbeat / watchdog_keeper 等）
    重启即瘫痪、看门狗心跳停摆（用户体感死机）。现补 auto_start 标记：
    带标记的任务重启后自动拉起（跳过首轮 sleep 立即跑一次，恢复心跳不过夜）；
    手动 stop 清除标记（用户意图优先，不会"杀不死"）。
    """
    try:
        with open(PERSIST_PATH, 'r', encoding='utf-8') as f:
            snapshot = json.load(f)
        to_autostart = []
        for item in snapshot or []:
            name = item.get('name')
            if not name or name in _tasks:
                continue
            auto_start = bool(item.get('auto_start', False))
            # 【fix3#34c 2026-12-04 echo车道】重启复活风险处理（审计#34）：历史持久化
            # 标记仍尊重（保住既有心跳基础设施，避免用户体感死机回归），但复活动作
            # 必须 stderr 留痕可审计；新任务的 auto_start 只能经代码内置名单
            # _AUTOSTART_BUILTIN（body 直传已在 start 分支废弃，见 fix3#34b）。
            if auto_start:
                import sys as _sys34
                print('[schedule] 重启复活(auto_start): %s（fix3#34c 留痕）' % name,
                      file=_sys34.stderr)
            _tasks[name] = {
                'name': name, 'code': item.get('code', ''),
                'interval': float(item.get('interval', 60)),
                'cron': str(item.get('cron', '') or ''),  # 【alpha P1-2】重启回载 cron 定义
                'command_timeout': float(item.get('command_timeout', DEFAULT_COMMAND_TIMEOUT)),
                'max_times': int(item.get('max_times', 0)),
                'stop_on_success': bool(item.get('stop_on_success', False)),
                'stop_on_output': item.get('stop_on_output', ''),
                'running': False,
                'times_executed': int(item.get('times_executed', 0)),
                'last_output': '', 'last_exit_code': item.get('last_exit_code'),
                'last_executed_at': item.get('last_executed_at', ''),
                'started_at': item.get('started_at', ''),
                'auto_start': auto_start,
                # 【bravo 2026-12-05】回载任务补运行态新字段，防 status/history 触发 KeyError
                'history': deque(maxlen=HISTORY_LIMIT),
                'fail_streak': 0,
                'fail_threshold': int(item.get('fail_threshold', FAIL_AUTO_STOP_THRESHOLD)),
                'backoff_base_ms': int(item.get('backoff_base_ms', BACKOFF_BASE_MS)),  # 【二轮 B3】回载退避基数
                'fail_backoff_ms': 0,  # 【bravo 二轮 B】重启后退避复位，自愈从新周期开始
                'output_tail_limit': int(item.get('output_tail_limit', HISTORY_TAIL_CHARS)),  # 【bravo 二轮 C】
                'next_run_at': None,
                'stop_reason': 'server restarted (persisted, not auto-started)',
                'stop_event': threading.Event(), 'process': None, 'thread': None,
            }
            if auto_start:
                to_autostart.append(name)
        for name in to_autostart:
            task = _tasks.get(name)
            if task is None:
                continue
            running_count = sum(1 for t in _tasks.values() if t.get('running'))
            if running_count >= MAX_ACTIVE_TASKS:
                task['stop_reason'] = 'server restarted (auto_start deferred: task limit)'
                continue
            task['running'] = True
            task['started_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
            task['stop_reason'] = ''
            task['stop_event'] = threading.Event()
            task['gen'] = int(task.get('gen', 0)) + 1  # 【2026-11-25 alpha】代数：每次(重)启动+1，旧线程凭过期代数自杀，防新旧互杀
            thread = threading.Thread(target=_run_loop, args=(name, task['gen']), daemon=True)
            task['thread'] = thread
            try:
                thread.start()  # _run_loop 首轮立即执行（无 sleep 前置），心跳即时恢复
            except Exception:
                # 【2026-11-25 charlie 补】thread.start() 失败禁止留下 running=True 假活：
                # 05:11 重启实证：start 抛异常被本函数外层 except 吞掉，
                # evolution_watchdog_keeper 声明假活（标记在、零执行）10 分钟无人发现。
                # 回滚 running 标记保证「状态=线程」一致；auto_start 保留，下次重启再试。
                task['running'] = False
                task['stop_reason'] = 'auto_start 失败：thread.start() 异常（标记已回滚，不假活）'
                task['gen'] = max(0, int(task.get('gen', 1)) - 1)
    except FileNotFoundError:
        pass
    except Exception:
        pass  # 损坏文件不阻塞工具加载


_load_tasks()


def _stop_process(process):
    if process is None or process.poll() is not None:
        return
    try:
        process.terminate()
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
    except OSError:
        pass


# 【fix3#34 2026-12-04 echo车道】代码内置 auto_start 白名单（审计#34）：对话层 body
# 直传 auto_start 一律忽略；仅此名单内的基础设施任务允许重启复活（当前为空集，
# 需要常驻任务时在此处代码内置添加，对话层永远无法自我授权常驻）。
_AUTOSTART_BUILTIN = frozenset()

# 【fix3#34】第二 shell 通道出网闸桥接（与 run_code 主通道同款 _egress；缺位时桥
# 项目根 server/ 尾插导入——append 防同名单劫持，与 #106 口径一致）。
try:
    import _egress as _egress_mod
except ImportError:
    try:
        import sys as _sys_imp
        _SRV_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.dirname(os.path.abspath(__file__))))), 'server')
        if _SRV_DIR not in _sys_imp.path:
            _sys_imp.path.append(_SRV_DIR)
        import _egress as _egress_mod
    except Exception:
        _egress_mod = None

_EGRESS_FAIL_REASON = ''  # 【二期攻坚 2026-12-06 bravo】桥接失败原因留痕（fail-closed 拒绝信息用）


def _egress_gate(code):
    """【二期攻坚 2026-12-06 bravo·持久化出网闸】第二 shell 通道出网闸纯函数化。

    语义（红线2a：授权类检查不可用=不放行）：
    - _egress_mod 可用：check 判定 block / 自身抛错 → PermissionError（fail-closed，v52#34 口径）
    - _egress_mod 为 None（桥接失败）：默认 fail-closed 拒绝执行；
      逃生口环境变量 ZF_EGRESS_FAILCLOSED=0 显式降级为放行（旧行为）。
    纯函数无副作用（只读全局），测试可注入假 _egress_mod 后直调。
    返回 None=放行（调用方继续），拒绝时抛 PermissionError。
    """
    if _egress_mod is None:
        if os.environ.get('ZF_EGRESS_FAILCLOSED', '1') != '0':
            raise PermissionError(
                '[二期#出网闸] 出网闸模块不可用（桥接失败: %s），定时 shell 通道 fail-closed 拒绝执行；'
                '如确需放行请显式设置 ZF_EGRESS_FAILCLOSED=0'
                % (_EGRESS_FAIL_REASON or '未知原因'))
        return None  # 显式降级：闸缺失放行（旧行为，留痕见上方日志）
    try:
        _dec, _ereason = _egress_mod.check('shell', code[:100], text=code, actor='schedule')
    except (OSError, ValueError, TypeError) as _ee:
        raise PermissionError('[v52#34] 出网闸不可用，fail-closed 拒绝: %r' % (_ee,))
    if _dec == 'block':
        raise PermissionError('[fix3#34] 定时任务出网扫描命中已拒绝: %s' % _ereason)
    return None


def _run_command(name, code, command_timeout, stop_event):
    process = None
    try:
        # 【P1#34 修复 2026-12-04 alpha车道】定时任务第二 shell 通道接入 zf-trash 删除拦截：
        # run_code 主通道删除命令已被改写进垃圾箱，本通道此前裸奔（del/rm 直达真删）。
        try:
            from trash_intercept import rewrite_command
            code, _tnotes = rewrite_command(code, PROJECT_ROOT, source='schedule')
        except Exception:
            pass  # 拦截器自身异常不阻塞定时任务（原样执行，与主通道口径一致）
        # 【fix3#34 2026-12-04 echo车道】第二 shell 通道补齐主通道同款双闸（审计#34）：
        # alpha 只接了删除拦截，高危命令闸与出网文本闸此前缺位——定时任务成了绕过
        # run_code 主通道守卫的后门。命中即抛错走下方 except 记失败输出（fail-closed）。
        import re as _re34
        _toks = set(code.lower().split())
        if ({'git', 'reset', '--hard'} <= _toks
                or {'git', 'clean'} <= _toks
                or _re34.search(r'(?i)\bdel\s+/[fsq]', code)
                or _re34.search(r'(?i)\brd\s+/s', code)
                or _re34.search(r'(?i)\b(format|shutdown|bcdedit)\b', code)
                or _re34.search(r'(?i)\btaskkill\s+/f', code)
                or _re34.search(r'(?i)\brm\s+-[a-z]*[rf]', code)):
            raise PermissionError('[fix3#34] 定时任务含高危命令已拒绝（删除/重置/系统类）：%s' % code[:120])
        # 【二期攻坚 2026-12-06 bravo】出网闸收敛为 _egress_gate 纯函数调用（原内联
        # 块含「_egress_mod is None 静默跳过」缺口——持久化任务重启后桥接失效即无闸裸奔）。
        _egress_gate(code)
        # 【v52 #34 续 2026-12-04】第二通道补 path_guard 越界写扫描（对齐主通道
        # run.py:_run_one_inner 同款；此前 echo>C:\_pwn.txt 类越界写在定时通道畅通）。
        # 辅助层异常放行不阻断（硬底线=系统敏感目录+只读保护+上面的高危/出网闸）。
        try:
            import sys as _sys2
            _pg_dir = os.path.abspath(os.path.join(
                os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'server'))
            if _pg_dir not in _sys2.path:
                _sys2.path.insert(0, _pg_dir)
            import path_guard as _pgx
            for _tgt in _pgx.scan_code_for_writes(code):
                _ok, _why = _pgx.check_write_target(_tgt, PROJECT_ROOT)
                if not _ok:
                    raise PermissionError('[v52#34] 定时任务越界写目标已拒绝: %s' % _why)
        except PermissionError:
            raise
        except (OSError, ValueError, TypeError) as _pge:
            print('[schedule] path_guard 兜底跳过: %r' % _pge, file=sys.stderr)

        process = subprocess.Popen(
            code,
            shell=True,
            cwd=PROJECT_ROOT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding='gbk',
            errors='replace',
            creationflags=getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0),
        )
        with _tasks_lock:
            task = _tasks.get(name)
            if task is not None:
                task['process'] = process

        deadline = time.monotonic() + command_timeout
        while process.poll() is None:
            if stop_event.wait(0.2):
                _stop_process(process)
                return '', None, 'manual stop'
            if time.monotonic() >= deadline:
                _stop_process(process)
                return '', None, f'command timeout ({command_timeout}s)'

        output = (process.stdout.read() if process.stdout else '').strip()
        return output, process.returncode, ''
    except Exception as exc:
        # 【fix2#34 2026-12-04 delta车道】异常仅静默返回无日志——定时任务反复失败
        # 不可排查（审计#34）。stderr 留痕后再返回（返回契约不变）。
        try:
            import sys as _sys
            print('[schedule] 任务 %s 执行异常: %r' % (name, exc), file=_sys.stderr)
        except Exception:
            pass
        return str(exc), -1, ''
    finally:
        with _tasks_lock:
            task = _tasks.get(name)
            if task is not None and task.get('process') is process:
                task['process'] = None


def _cron_misfire_due(cron_expr_str, last_at):
    """【alpha 2026-12-05 定时调度攻坚 P0-1(A轨)】cron 任务是否处于「错过触发点
    且在补跑窗口内」状态。判定：上次执行(last_at)之后的下一个 cron 触发点已过去、
    且距今 <= CRON_MISFIRE_GRACE → True（重启后应立即补跑一次）。
    业界对齐：APScheduler misfire_grace_time 默认语义；防两类时序 bug——
    ① 9:05 重启漏跑（错过 9:00 点）→ 补跑；② 8:55 重启提前跑（9:00 未到）→ 等到点。
    从未跑过（last_at 空）→ False：不算 misfire，等下一个未来触发点（保守语义）。"""
    try:
        from cron_expr import next_run as _cn
        if not last_at:
            return False
        _last_ts = time.mktime(time.strptime(last_at, '%Y-%m-%d %H:%M:%S'))
        _missed = float(_cn(cron_expr_str, _last_ts))
        _now = time.time()
        return _missed <= _now and (_now - _missed) <= CRON_MISFIRE_GRACE
    except Exception:
        return False


def _cron_wait_secs(cron_expr_str):
    """【alpha P1-2】距 cron 下一个触发点的秒数（下限 0.5s 防忙转，上限 MAX_INTERVAL_SECONDS 防呆）。"""
    try:
        from cron_expr import next_run as _cn
        _nxt = float(_cn(cron_expr_str))
        return max(0.5, min(_nxt - time.time(), MAX_INTERVAL_SECONDS))
    except Exception:
        return 60.0


def _run_loop(name, gen=0):
    # 【alpha P0-1/P1-2】cron 任务首轮守卫标记：每线程启动只判定一次 misfire（补跑 or 等到点）
    _cron_first_guard = True
    while True:
        with _tasks_lock:
            task = _tasks.get(name)
            if task is None or not task['running']:
                return
            # 【2026-11-25 alpha】代数校验：本线程代数≠任务当前代数=被新一代顶替，自杀退出。
            # 防御两类假活并存：①重启窗口期旧线程醒来发现任务被重建；②手动 start 覆盖时
            # 旧线程还在 sleep(interval)，stop_event.set() 后旧线程若仍卡执行中，靠 gen 失配退出。
            if int(task.get('gen', 0)) != gen:
                task['stop_reason'] = '代数失配退出(gen=%s≠%s，被新一代顶替)' % (gen, task.get('gen'))
                return
            code = task['code']
            command_timeout = task['command_timeout']
            stop_event = task['stop_event']
            _cron = str(task.get('cron') or '')
            _last_at = str(task.get('last_executed_at') or '')

        # 【alpha P0-1/P1-2】cron 首轮守卫（锁外等待，stop 可中断）：
        # 错过触发点且在 grace 内 → 直接落主循环本轮补跑；否则先睡到下一个触发点再执行
        # （防「重启即提前跑」——旧行为首轮无条件立即执行，对 cron 任务语义错误）。
        if _cron and _cron_first_guard:
            _cron_first_guard = False
            if not _cron_misfire_due(_cron, _last_at):
                _wait = _cron_wait_secs(_cron)
                if stop_event.wait(_wait):
                    with _tasks_lock:
                        task = _tasks.get(name)
                        if task is not None and int(task.get('gen', 0)) == gen:
                            task['running'] = False
                            task['stop_reason'] = 'manual stop'
                    return
                continue  # 睡到触发点，重进主循环执行

        # 【alpha 2026-12-06 二期 D2】依赖门禁（锁外判定，task_dag 纯函数零 IO）：
        # 依赖未满足 → 睡 min(interval, 15s) 重查，绝不执行命令；等待起点 depends_since_ms
        # 首次未满足时登记，超时(depends_timeout_secs>0)则任务自停并留因（防 all_success 死等）。
        _dep_names = []
        _dep_mode = 'all_success'
        _dep_timeout = 0
        _dep_since = 0
        _dep_interval = 60.0
        with _tasks_lock:
            task = _tasks.get(name)
            if task is not None and int(task.get('gen', 0)) == gen:
                _dep_names = list(task.get('depends_on') or [])
                _dep_mode = task.get('depends_mode') or 'all_success'
                _dep_timeout = int(task.get('depends_timeout_secs', 0) or 0)
                _dep_since = int(task.get('depends_since_ms', 0) or 0)
                _dep_interval = float(task.get('interval', 60) or 60)
        if _dep_names:
            if task_dag is None:
                # 模块缺失属异常态：fail-closed 不执行，留因自停（下轮守卫兜底）
                with _tasks_lock:
                    task = _tasks.get(name)
                    if task is not None and int(task.get('gen', 0)) == gen:
                        task['running'] = False
                        task['stop_reason'] = 'depends_on 依赖门禁异常: task_dag 模块缺失'
                return
            with _tasks_lock:
                _snapshot = {t['name']: dict(t) for t in _tasks.values()}
            _ok, _why = task_dag.deps_satisfied(
                {'depends_on': _dep_names, 'depends_mode': _dep_mode}, _snapshot)
            if not _ok:
                _now_ms = int(time.time() * 1000)
                if not _dep_since:
                    _dep_since = _now_ms  # 首次等待登记
                if _dep_timeout and (_now_ms - _dep_since) >= _dep_timeout * 1000:
                    with _tasks_lock:
                        task = _tasks.get(name)
                        if task is not None and int(task.get('gen', 0)) == gen:
                            task['running'] = False
                            task['stop_reason'] = ('依赖等待超时(%ds): %s'
                                                   % (_dep_timeout, _why))
                            task['depends_since_ms'] = 0
                            _save_tasks_locked()
                    print('[schedule依赖] 任务 %s 依赖等待超时自停: %s'
                          % (name, _why), file=sys.stderr)
                    return
                with _tasks_lock:
                    task = _tasks.get(name)
                    if task is not None and int(task.get('gen', 0)) == gen:
                        task['depends_since_ms'] = _dep_since
                        _save_tasks_locked()
                if stop_event.wait(min(_dep_interval, 15.0)):
                    with _tasks_lock:
                        task = _tasks.get(name)
                        if task is not None and int(task.get('gen', 0)) == gen:
                            task['running'] = False
                            task['stop_reason'] = 'manual stop'
                    return
                continue  # 依赖未就绪，重进主循环重查（不动 times_executed）
            elif _dep_since:
                with _tasks_lock:
                    task = _tasks.get(name)
                    if task is not None and int(task.get('gen', 0)) == gen:
                        task['depends_since_ms'] = 0  # 依赖就绪，清等待起点
                        _save_tasks_locked()

        _t0 = time.monotonic()  # 【bravo 2026-12-05】单次执行耗时统计（进执行历史）
        output, exit_code, stop_reason = _run_command(
            name, code, command_timeout, stop_event
        )
        _dur_ms = int((time.monotonic() - _t0) * 1000)

        with _tasks_lock:
            task = _tasks.get(name)
            if task is None or int(task.get('gen', 0)) != gen:
                # 【2026-11-25 alpha】代数失配=本线程已被 restart/stop 顶替：禁止触碰新一代
                # 任务状态。实测 bug：restart 后旧线程曾把 running=False/'manual stop' 写回
                # 新一代任务并存盘，造成「线程活着但磁盘假死」的持久化污染。
                return
            task['times_executed'] += 1
            task['last_output'] = output
            task['last_exit_code'] = exit_code
            task['last_executed_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
            # 【bravo 2026-12-05 H1】执行历史滚动留痕：不再只有被原地覆盖的 last_output，
            # 最近 N 次（时间/退出码/耗时/输出尾）随时可查，排查「定时任务反复失败」不再盲人摸象。
            task.setdefault('history', deque(maxlen=HISTORY_LIMIT)).append({
                'seq': task['times_executed'],
                'at': task['last_executed_at'],
                'exit_code': exit_code,
                'duration_ms': _dur_ms,
                'output_tail': (output or '')[-int(task.get('output_tail_limit', HISTORY_TAIL_CHARS)):],
            })
            _save_tasks_locked()  # 每次执行后持久化，防止重启丢运行痕迹
            task['next_run_at'] = None  # 先清；本轮若继续才会进入睡眠段重设（H3）
            if stop_reason:
                task['running'] = False
                task['stop_reason'] = stop_reason
                return
            if task['stop_on_success'] and exit_code == 0:
                task['running'] = False
                task['stop_reason'] = 'success (exit code 0)'
                return
            if task['stop_on_output'] and task['stop_on_output'] in output:
                task['running'] = False
                task['stop_reason'] = 'output matched: ' + task['stop_on_output']
                return
            # 【bravo 2026-12-05 二轮 B】熔断指数退避自动恢复：连续失败时下次等待按
            # 2^n 倍增（cap 30 分钟），任何一次成功即清零复位；留充分自愈窗口，
            # 熔断硬停仍由 fail_threshold 把守（退避只是软保护，优先于硬停触发前缓解）。
            _thr = int(task.get('fail_threshold', FAIL_AUTO_STOP_THRESHOLD) or 0)
            _base_ms = int(task.get('backoff_base_ms', BACKOFF_BASE_MS))  # 【二轮 B3】退避基数可配置，0=禁用退避
            _backoff_ms = 0
            if exit_code == 0:
                task['fail_streak'] = 0
                task['fail_backoff_ms'] = 0
            else:
                task['fail_streak'] = int(task.get('fail_streak', 0)) + 1
                _backoff_ms = min(_base_ms * 2 ** max(0, task['fail_streak'] - 1),
                                  _MAX_BACKOFF_MS) if _base_ms > 0 else 0
                task['fail_backoff_ms'] = _backoff_ms
                if 0 < _thr <= task['fail_streak']:
                    task['running'] = False
                    task['stop_reason'] = ('自动停止：连续失败 %d 次达阈值 fail_threshold=%d'
                                           % (task['fail_streak'], _thr))
                    # 【bravo 二轮 B2】熔断事件 stderr 留痕（collab_blackboard 模块不存在，
                    # 改用与 fix3#34c 重启复活同款的 stderr 审计通道，server 日志可查）
                    print('[schedule熔断] 任务 %s 连续失败 %d 次（阈值%d）已自动停'
                          % (name, task['fail_streak'], _thr), file=sys.stderr)
                    return
            if task['max_times'] > 0 and task['times_executed'] >= task['max_times']:
                task['running'] = False
                task['stop_reason'] = f"max_times reached ({task['max_times']})"
                return
            if task.get('cron'):
                # 【alpha P1-2】cron 任务：按表达式精确推算下次触发（固定 interval 失效）
                _wait = _cron_wait_secs(task['cron'])
            else:
                _wait = task['interval']
            # 【bravo 二轮 B】熔断指数退避优先于常规节拍：上轮失败(fail_backoff_ms>0)时
            # 下次等待取 max(常规, 退避)，给系统自愈窗口；成功轮该值已清零复位。
            _backoff_ms = int(task.get('fail_backoff_ms', 0) or 0)
            if _backoff_ms > 0:
                _wait = max(_wait, _backoff_ms / 1000.0)
            # 【bravo H3】下次运行时间（本次执行完+等待 预估），stop 即清
            task['next_run_at'] = time.strftime(
                '%Y-%m-%d %H:%M:%S', time.localtime(time.time() + _wait))

        if stop_event.wait(_wait):
            with _tasks_lock:
                task = _tasks.get(name)
                if task is not None and int(task.get('gen', 0)) == gen:
                    task['running'] = False
                    task['stop_reason'] = 'manual stop'
                # 【2026-11-25 alpha】gen 失配（被新一代顶替）时静默退出，
                # 不污染新一代任务状态（同上，实测 restart 污染 bug 的另一半）
            return


def _task_summary(task, include_output=False, include_history=False):
    result = {
        'name': task['name'],
        'running': task['running'],
        'code': task['code'],
        'interval': task['interval'],
        'cron': str(task.get('cron') or ''),  # 【alpha P1-2】cron 表达式随摘要输出
        'command_timeout': task['command_timeout'],
        'max_times': task['max_times'],
        'stop_on_success': task['stop_on_success'],
        'stop_on_output': task['stop_on_output'],
        'times_executed': task['times_executed'],
        # 【alpha 2026-12-06 二期 D2】依赖编排四字段透出（list/summary 可观测）
        'depends_on': task.get('depends_on') or [],
        'depends_mode': task.get('depends_mode') or 'all_success',
        'depends_timeout_secs': int(task.get('depends_timeout_secs', 0) or 0),
        'depends_since_ms': int(task.get('depends_since_ms', 0) or 0),
        'last_exit_code': task['last_exit_code'],
        'last_executed_at': task['last_executed_at'],
        'started_at': task['started_at'],
        'stop_reason': task['stop_reason'],
        # 【bravo 2026-12-05】可靠性/可观测性新字段：连续失败计数+熔断阈值+下次运行预估
        'fail_streak': int(task.get('fail_streak', 0)),
        'fail_threshold': int(task.get('fail_threshold', FAIL_AUTO_STOP_THRESHOLD)),
        'fail_backoff_ms': int(task.get('fail_backoff_ms', 0) or 0),  # 【bravo 二轮 B】当前退避等待
        'backoff_base_ms': int(task.get('backoff_base_ms', BACKOFF_BASE_MS)),  # 【二轮 B3】
        'output_tail_limit': int(task.get('output_tail_limit', HISTORY_TAIL_CHARS)),  # 【bravo 二轮 C】
        'next_run_at': task.get('next_run_at'),
    }
    if include_output:
        result['last_output'] = task['last_output']
    if include_history:
        # 【bravo 2026-12-05 H1】执行历史随 summary 输出（deque → list）
        result['history'] = list(task.get('history') or [])
    return result


def handle(body, ctx):
    try:
        action = body.get('action', '')
        name = body.get('name', '').strip()

        if action == 'start':
            code = body.get('code', '')
            interval = float(body.get('interval', 60))
            max_times = int(body.get('max_times', 0))
            command_timeout = float(body.get('command_timeout', DEFAULT_COMMAND_TIMEOUT))
            fail_threshold = int(body.get('fail_threshold', FAIL_AUTO_STOP_THRESHOLD))
            # 【bravo 二轮 B3】退避基数可配置：0=失败后立即按常规节拍重试（禁用退避）
            backoff_base = int(body.get('backoff_base_ms', BACKOFF_BASE_MS))
            # 【bravo 2026-12-05 二轮 C】历史 output_tail 长度可配置
            # （cron 参数校验见下方 alpha P1-2 块，本处不再重复校验）
            output_tail = int(body.get('output_tail_limit', HISTORY_TAIL_CHARS))
            # 【alpha 2026-12-05 定时调度攻坚 P1-2】cron 5 字段表达式（与 interval 并存，
            # 有 cron 时 sleep 按 cron_expr.next_run 精确等待而非固定 interval）。
            # fail-closed：非法表达式 start 即拦截，绝不静默退化成 interval。
            cron = str(body.get('cron', '') or '').strip()
            if cron:
                try:
                    from cron_expr import validate as _cron_validate
                except ImportError:
                    ctx.send_error('cron_expr 模块不可用，无法使用 cron 参数')
                    return
                _cok, _cerr = _cron_validate(cron)
                if not _cok:
                    ctx.send_error('cron 表达式无效: %s' % _cerr)
                    return
            if not name:
                ctx.send_error('缺少 name 参数')
                return
            if not code:
                ctx.send_error('缺少 code 参数')
                return
            if not MIN_INTERVAL_SECONDS <= interval <= MAX_INTERVAL_SECONDS:
                ctx.send_error(f'interval 必须在 {MIN_INTERVAL_SECONDS} 到 {MAX_INTERVAL_SECONDS} 秒之间')
                return
            if max_times < 0:
                ctx.send_error('max_times 不能小于 0')
                return
            if fail_threshold < 0:
                ctx.send_error('fail_threshold 不能小于 0（0=禁用连续失败自动停）')
                return
            if not 1 <= command_timeout <= MAX_COMMAND_TIMEOUT:
                ctx.send_error(f'command_timeout 必须在 1 到 {MAX_COMMAND_TIMEOUT} 秒之间')
                return
            if not 100 <= output_tail <= 20000:
                ctx.send_error('output_tail_limit 必须在 100 到 20000 字符之间')
                return
            if not 0 <= backoff_base <= 60000:
                ctx.send_error('backoff_base_ms 必须在 0 到 60000 毫秒之间')
                return
            # 【alpha 2026-12-06 二期 D2】依赖编排参数解析+fail-closed 校验。
            # 语义对标 Celery canvas 三原语：all_success=chain(默认)/any_success=竞争/
            # all_done=清理串联；依赖不存在或构成环 start 即拒绝，绝不静默死等。
            depends_on = body.get('depends_on') or []
            if not isinstance(depends_on, list) or any(
                    not isinstance(x, str) or not x.strip() for x in depends_on):
                ctx.send_error('depends_on 必须是非空字符串数组')
                return
            depends_on = [x.strip() for x in depends_on]
            depends_mode = str(body.get('depends_mode') or 'all_success').strip()
            depends_timeout = int(body.get('depends_timeout_secs', 0) or 0)
            if depends_on:
                if task_dag is None:
                    ctx.send_error('task_dag 模块不可用，无法使用 depends_on 参数')
                    return
                if depends_mode not in task_dag.VALID_MODES:
                    ctx.send_error('depends_mode 必须是 %s 之一'
                                   % '/'.join(task_dag.VALID_MODES))
                    return
                if name in depends_on:
                    ctx.send_error('depends_on 不能包含自身（自环）')
                    return
                if depends_timeout < 0 or depends_timeout > 86400:
                    ctx.send_error('depends_timeout_secs 必须在 0 到 86400 秒之间（0=永不超时）')
                    return
                with _tasks_lock:
                    _names_now = [t['name'] for t in _tasks.values()]
                _missing = [d for d in depends_on if d not in _names_now]
                if _missing:
                    ctx.send_error('依赖任务不存在: %s（须先 start 依赖任务）'
                                   % ','.join(_missing))
                    return
                try:
                    task_dag.assert_acyclic(
                        [{'name': t['name'], 'depends_on': t.get('depends_on') or []}
                         for t in list(_tasks.values())],
                        extra_edges=[(name, d) for d in depends_on])
                except ValueError as e:
                    ctx.send_error('依赖编排拒绝: %s' % e)
                    return

            with _tasks_lock:
                existing = _tasks.get(name)
                if existing and existing['running']:
                    # 【2026-11-25 charlie 补】假活检测：标记 running=True 但线程不存在/已死
                    # （重启初期 thread.start() 失败留下的残迹，实证 05:11 keeper 假活 10 分钟）。
                    # 回收假活标记放行重启，代替误导性的「已在运行中」拒绝。
                    t_alive = existing.get('thread')
                    if t_alive is None or not t_alive.is_alive():
                        existing['running'] = False
                        existing['stop_reason'] = '检测到假活(running标记在但线程已死)，已自动回收并重启'
                    else:
                        ctx.send_error('任务 ' + name + ' 已在运行中')
                        return
                if sum(1 for task in _tasks.values() if task['running']) >= MAX_ACTIVE_TASKS:
                    ctx.send_error(f'运行中的任务已达到上限 ({MAX_ACTIVE_TASKS})')
                    return
                stop_event = threading.Event()
                task = {
                    'name': name, 'code': code, 'interval': interval,
                    'command_timeout': command_timeout, 'max_times': max_times,
                    'stop_on_success': bool(body.get('stop_on_success', False)),
                    'stop_on_output': body.get('stop_on_output', ''), 'running': True,
                    # 【fix3#34 2026-12-04 echo车道】auto_start 改代码内置置位（审计#34）：
                    # 不信任 body 直传——AI 可在 start 调用里自带 auto_start=true 让任务
                    # 重启后静默复活。现仅 _AUTOSTART_BUILTIN 代码内置名单生效，传值无效。
                    'auto_start': name in _AUTOSTART_BUILTIN,
                    'times_executed': 0, 'last_output': '', 'last_exit_code': None,
                    'last_executed_at': '', 'started_at': time.strftime('%Y-%m-%d %H:%M:%S'),
                    'stop_reason': '', 'stop_event': stop_event, 'process': None,
                    # 【bravo 2026-12-05】新任务初始化三大新字段
                    'history': deque(maxlen=HISTORY_LIMIT),
                    'fail_streak': 0,
                    'fail_threshold': fail_threshold,
                    'backoff_base_ms': backoff_base,  # 【二轮 B3】退避基数（0=禁用）
                    'next_run_at': None,
                    # 【alpha 2026-12-05 定时调度攻坚 P1-2】cron 表达式（空=纯 interval 语义）
                    'cron': cron,
                    # 【bravo 二轮 C】历史 output_tail 长度（100~20000 字符）
                    'output_tail_limit': output_tail,
                    # 【alpha 2026-12-06 二期 D2】依赖编排四字段（depends_since_ms 由循环维护）
                    'depends_on': depends_on,
                    'depends_mode': depends_mode,
                    'depends_timeout_secs': depends_timeout,
                    'depends_since_ms': 0,
                }
                # 【bravo 二轮 A2】cron 任务启动即预告下次触发点（interval 任务由循环负责）
                if cron:
                    try:
                        from cron_expr import next_run as _cn2
                        task['next_run_at'] = time.strftime(
                            '%Y-%m-%d %H:%M:%S', time.localtime(_cn2(cron)))
                    except Exception:
                        pass
                # 【2026-11-25 alpha】手动 start 覆盖旧任务前，先给旧线程升代数引爆
                # （旧 _run_loop 醒来发现 gen 不匹配即自杀，防新旧线程并存互踩 last_output/times）
                old = existing  # existing 在上方假活检测分支里可能已被回收标记，但线程对象仍要引爆
                if old is not None:
                    old['gen'] = int(old.get('gen', 0)) + 1000  # 远超新代数，旧线程醒来即退
                    ev_old = old.get('stop_event')
                    if ev_old is not None:
                        ev_old.set()  # 唤醒 sleep 中的旧线程让它尽快看到新代数
                task['gen'] = 1
                thread = threading.Thread(target=_run_loop, args=(name, 1), daemon=True)
                task['thread'] = thread
                _tasks[name] = task
                thread.start()
                _save_tasks_locked()
            ctx.send_json({'ok': True, 'message': '任务 ' + name + ' 已启动', **_task_summary(task)})
            return

        if action == 'restart':
            # 【2026-11-25 alpha】restart = 假活克星：先停后启，复用磁盘上的持久化配置。
            # 针对 07:55 实锤的「autostart 线程创建成功却卡死不执行」假活——该状态下
            # running=True 且线程 is_alive()，手动 start 被「已在运行中」拒绝（08:06 实撞），
            # 唯一出路是完整 stop(保留 auto_start) + start(按磁盘配置重建线程)。
            # 与手动 stop 的语义差：restart 不清 auto_start（用户意图是修不是杀）。
            if not name:
                ctx.send_error('缺少 name 参数')
                return
            with _tasks_lock:
                task = _tasks.get(name)
                if task is None:
                    ctx.send_error('任务 ' + name + ' 不存在（restart 需已有持久化配置）')
                    return
                task['gen'] = int(task.get('gen', 0)) + 1      # 升代数引爆旧线程
                ev = task.get('stop_event')
                if ev is not None:
                    ev.set()                                     # 唤醒 sleep 中的旧线程
                task['running'] = False                          # 让旧线程醒来即退（gen 已失配）
                task['stop_reason'] = 'restart: 旧线程已引爆'
                process = task.get('process')
                saved = {
                    'code': task['code'], 'interval': task['interval'],
                    'command_timeout': task['command_timeout'],
                    'max_times': task['max_times'],
                    'stop_on_success': task['stop_on_success'],
                    'stop_on_output': task['stop_on_output'],
                    'auto_start': bool(task.get('auto_start', False)),
                    'fail_threshold': int(task.get('fail_threshold', FAIL_AUTO_STOP_THRESHOLD)),  # 【bravo 2026-12-05】restart 保留熔断阈值
                    'backoff_base_ms': int(task.get('backoff_base_ms', BACKOFF_BASE_MS)),  # 【二轮 B3】restart 保留退避基数
                    'cron': task.get('cron'),  # 【二轮 A2】restart 保留 cron 触发器配置
                    'output_tail_limit': int(task.get('output_tail_limit', HISTORY_TAIL_CHARS)),  # 【二轮 C】
                    'depends_on': task.get('depends_on') or [],  # 【alpha 二期 D2】restart 保留依赖编排
                    'depends_mode': task.get('depends_mode') or 'all_success',
                    'depends_timeout_secs': int(task.get('depends_timeout_secs', 0) or 0),
                }
                _save_tasks_locked()
            _stop_process(process)  # 锁外杀子进程，防持锁阻塞
            # ── start 段：复用 saved 配置重建线程（与 start 分支同构，gen 续增防撞号）──
            with _tasks_lock:
                task = _tasks.get(name)
                if task is None:
                    ctx.send_error('任务 ' + name + ' 在 restart 中途丢失')
                    return
                if sum(1 for t in _tasks.values() if t['running']) >= MAX_ACTIVE_TASKS:
                    ctx.send_error(f'运行中的任务已达到上限 ({MAX_ACTIVE_TASKS})')
                    return
                task.update(saved)
                task['running'] = True
                task['started_at'] = time.strftime('%Y-%m-%d %H:%M:%S')
                task['stop_reason'] = ''
                task['stop_event'] = threading.Event()
                task['gen'] = int(task.get('gen', 0)) + 1
                thread = threading.Thread(target=_run_loop, args=(name, task['gen']), daemon=True)
                task['thread'] = thread
                try:
                    thread.start()
                    _save_tasks_locked()
                except Exception:
                    task['running'] = False
                    task['stop_reason'] = 'restart 失败：thread.start() 异常（标记已回滚）'
                    task['gen'] = max(0, int(task.get('gen', 1)) - 1)
            ctx.send_json({'ok': True, 'message': '任务 ' + name + ' 已重启（代数=%s）' % task.get('gen'),
                           **_task_summary(task)})
            return

        if action == 'stop':
            if not name:
                ctx.send_error('缺少 name 参数')
                return
            with _tasks_lock:
                task = _tasks.get(name)
                if task is None:
                    ctx.send_error('任务 ' + name + ' 不存在')
                    return
                task['running'] = False
                # 手动 stop 视为用户意图：清除 auto_start，重启后不再复活
                task['auto_start'] = False
                task['stop_reason'] = 'manual stop'
                task['stop_event'].set()
                task['next_run_at'] = None  # 【bravo 2026-12-05】停止后不再预告下次运行
                task['fail_streak'] = 0     # 【bravo 2026-12-05】手动干预即清失败计数
                process = task.get('process')
                _save_tasks_locked()
            _stop_process(process)
            ctx.send_json({'ok': True, 'message': '任务 ' + name + ' 已停止', 'name': name})
            return

        if action == 'list':
            with _tasks_lock:
                tasks = [_task_summary(task) for task in _tasks.values()]
            ctx.send_json({'ok': True, 'tasks': tasks, 'max_active_tasks': MAX_ACTIVE_TASKS})
            return

        # 【bravo 2026-12-05 H1】history：查某任务最近 N 次执行历史（时间/退出码/耗时/输出尾）
        if action == 'history':
            if not name:
                ctx.send_error('缺少 name 参数')
                return
            with _tasks_lock:
                task = _tasks.get(name)
                if task is None:
                    ctx.send_error('任务 ' + name + ' 不存在')
                    return
                result = _task_summary(task, include_history=True)
            ctx.send_json({'ok': True, **result})
            return

        # 【bravo 2026-12-05 H4】remove：彻底删除任务定义（start 只能覆盖不能清除，
        # 任务堆积后 list 越来越长；手动 stop 仅停线程，定义仍留）。运行中先停再删。
        if action == 'remove':
            if not name:
                ctx.send_error('缺少 name 参数')
                return
            with _tasks_lock:
                task = _tasks.get(name)
                if task is None:
                    ctx.send_error('任务 ' + name + ' 不存在')
                    return
                task['running'] = False
                task['auto_start'] = False
                task['stop_event'].set()
                task['gen'] = int(task.get('gen', 0)) + 1000  # 升代引爆执行线程，防删后旧线程写回
                process = task.get('process')
                _tasks.pop(name, None)
                _save_tasks_locked()
            _stop_process(process)  # 锁外杀子进程
            ctx.send_json({'ok': True, 'message': '任务 ' + name + ' 已删除', 'name': name})
            return

        if action == 'nl':
            # 【二期攻坚 2026-12-06 bravo·AI 原生调度层】人话建任务两段式：
            # confirm=false（默认）只解析回显不落盘；confirm=true 经 agent_scheduler
            # 解析后创建 B 轨员工定时器（人话进、定时任务出——员工窗按 prompt 原文
            # 用 AI 执行，无需翻译成命令）。解析 fail-closed：歧义返回候选清单。
            _ags = None
            try:
                _srv = os.path.join(PROJECT_ROOT, 'server')
                if _srv not in sys.path:
                    sys.path.insert(0, _srv)
                import agent_scheduler as _ags
            except Exception:
                _ags = None
            if _ags is None:
                ctx.send_error('agent_scheduler 模块不可用（AI 原生调度层缺失）')
                return None
            nl_text = str(body.get('text') or '').strip()
            if not nl_text:
                ctx.send_error('nl 需要非空 text（人话描述，如「每天 09:30 检查邮箱」）')
                return None
            parsed = _ags.parse_schedule_text(nl_text)
            if not parsed.get('ok'):
                ctx.send_result({'ok': False, 'needs_clarification': True,
                                 'reason': parsed.get('reason'), 'candidates': parsed.get('candidates')})
                return None
            if not body.get('confirm'):
                ctx.send_result({'ok': True, 'stage': 'preview', 'explain': parsed.get('explain'),
                                 'schedule': parsed.get('schedule'),
                                 'hint': '确认无误请带 confirm=true 重新调用'})
                return None
            try:
                import employee_scheduler as _emp
            except Exception:
                _emp = None
            if _emp is None:
                ctx.send_error('employee_scheduler 模块不可用，无法落盘定时器')
                return None
            _name = str(body.get('name') or ('nl-%s' % time.strftime('%m%d%H%M%S')))
            _box = str(body.get('box_id') or '').strip()
            if not _box:
                ctx.send_error('nl 建任务需要 box_id（目标员工对话窗 id）')
                return None
            _sched = dict(parsed.get('schedule') or {})
            _t = _emp.add_timer(_name, _box, nl_text, _sched)
            ctx.send_result({'ok': True, 'stage': 'created', 'timer': _t,
                             'explain': parsed.get('explain')})
            return None

        if action == 'status':
            if not name:
                ctx.send_error('缺少 name 参数')
                return
            with _tasks_lock:
                task = _tasks.get(name)
                if task is None:
                    ctx.send_error('任务 ' + name + ' 不存在')
                    return
                result = _task_summary(task, include_output=True)
            ctx.send_json({'ok': True, **result})
            return

        ctx.send_error('未知操作: ' + str(action))
    except (TypeError, ValueError) as exc:
        ctx.send_error('参数格式无效: ' + str(exc))
    except Exception as exc:
        ctx.send_error(str(exc))
