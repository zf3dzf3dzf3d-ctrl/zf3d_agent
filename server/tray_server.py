#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
朱峰智能体 - Windows 托盘常驻启动器
以【子进程】方式拉起并守护 server.py（监督线程自动补拉），主线程显示右下角托盘图标。
托盘菜单（左键/右键同一菜单）：显示主界面 / 重启后台 / 关闭。
用法：python tray_server.py   （或打包 exe 后双击）

【架构定稿 2026-11-22 · 根治「右下角出现两个朱峰图标」】
旧版在托盘进程内用后台线程跑 server.main()（"托管模式"）：监听端口的 PID 就是
托盘进程本身。于是所有重启路径（网页重启按钮 / Ctrl+Alt+R 热键 / 空闲自动重启 /
托盘菜单重启）最终都会走到 restart_server.py → find_server_pid() 按 netstat 找到
的监听 PID 恰是托盘进程，再经 /api/app/quit 的停机看门狗 os._exit(0)（或 taskkill）
把托盘进程整个硬杀——Shell_NotifyIcon 没机会 NIM_DELETE，右下角留下一个死图标；
随后 relaunch_tray 又画一个新图标 → 死+活=两个图标，死的那个鼠标划过才消失。
触发源每隔几分钟就有一次（空闲自动重启每 20 分钟一轮），表现为"图标不知不觉变多"。

根治：托盘进程永不参与重启互杀——
  1) server.py 改为托盘拉起的独立子进程（裸 server，监听 PID ≠ 托盘 PID），
     杀旧/拉新永远只发生在裸 server 进程上；
  2) 托盘菜单"重启后台"只触发 restart_server.py，托盘自身不再退出交棒
     （旧"退托盘→补图标"的交棒竞态是双图标的另一半来源）；
  3) 监督线程保住"端口有人服务"：子进程崩溃自动补拉（restart_server 持锁期间让路）；
  4) 退出流程固定顺序：优雅停子进程 → 注销图标(stop/NIM_DELETE) → 才 os._exit。
"""
import os
import sys
import threading
import webbrowser
import socket
import time
import subprocess

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
_PROJECT_ROOT = os.path.dirname(_HERE)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from config import PORT, VERSION

# 【托盘单实例锁】端口被占时旧逻辑会进「附加模式」再画一个托盘图标，
# 双击两次启动脚本/旧托盘未退净时会同时出现两个一模一样的图标。
# 与 quick_ask_tray.py 同款方案：绑定固定锁端口，抢不到说明已有托盘实例，直接退出。
# 【多版本并存】锁端口按版本派生：58700 + (主端口 % 1000)，
# 6.3.0(8630)→59320，5.8.0(8580)→59280，各版本互不误判。
# 端口登记：58766=quick_ask_tray 锁；58790=global_hotkey 锁；托盘锁范围 58700-58999+。
# 【v44 修复 2026-12-09 echo】锁端口固定化（不再按版本派生）：旧版 58700+(PORT%1000)
# 导致覆盖升级后新旧版本托盘锁端口不同、互不知情 → 双图标并存；点新版「关闭」杀掉
# 服务后旧托盘监督线程发现端口空了又自动补拉 → 表现为「关了又活、按三次才关」。
# 固定锁 + 启动时接管式清理旧托盘（见 main() 抢锁段）后，全机永远只活一个托盘。
TRAY_LOCK_PORT = 58700  # 托盘单实例锁端口（只 bind 不 listen；端口登记 58700-58999 段）

# ---- 子进程托管 server.py 所需常量 ----
SERVER_PY = os.path.join(_HERE, 'server.py')
SERVER_LOG = os.path.join(_HERE, 'logs', 'tray_child_server.log')  # 子进程 stdout/stderr 落盘（治理20261206：统一入 logs/）
RESTART_LOCK = os.path.join(_HERE, '.restart_lock')  # restart_server.py 的并发锁文件

# 托管状态（main() 内赋值，监督线程/回调读取）
_child_proc = [None]     # 当前 server.py 子进程（Popen）
_last_spawn = [0.0]      # 上次拉起子进程的时间（补拉冷却用）
_quit_flag = None        # threading.Event：退出流程进行中，监督线程停止补拉


def _port_open(port, timeout=0.5):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=timeout):
            return True
    except OSError:
        return False


def _spawn_child_server():
    """以独立子进程方式拉起裸 server.py（重启链路杀旧/拉新都只发生在它身上，
    托盘进程的存亡与后台重启彻底解耦——双图标的结构性根源在此切断）。
    启动方式与 restart_server.start_new 同款：stdout 重定向落盘 + NO_WINDOW。"""
    exe = sys.executable
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    # 日志超限轮转（保留一代 .log.1）：此刻旧子进程已退出、句柄已释放，改名安全；
    # 改名失败则跳过（下次再试），绝不阻塞拉起。【工程化整改 20261123】
    try:
        if os.path.exists(SERVER_LOG) and os.path.getsize(SERVER_LOG) > 5 * 1024 * 1024:
            try:
                _rotated = SERVER_LOG + '.1'
                if os.path.exists(_rotated):
                    os.remove(_rotated)
                os.replace(SERVER_LOG, _rotated)
            except OSError:
                pass
    except Exception:
        pass
    try:
        out = open(SERVER_LOG, 'ab')
        proc = subprocess.Popen([exe, SERVER_PY], cwd=_PROJECT_ROOT,
                                stdout=out, stderr=subprocess.STDOUT,
                                creationflags=flags)
    except Exception as e:
        print('[Tray] 拉起后台子进程失败:', e)
        return None
    _child_proc[0] = proc
    _last_spawn[0] = time.time()
    print('[Tray] 后台子进程已拉起 PID=%s' % proc.pid)
    return proc


def _restart_in_progress():
    """restart_server.py 正在执行重启（.restart_lock 60 秒内）时监督线程必须让路：
    它自己会杀旧拉新；监督线程若同时补拉，Windows SO_REUSEADDR 下双进程绑同一端口
    不报错但请求会全被投到死 socket（server_runtime._phase_serve 注释里的老坑）。"""
    try:
        return (time.time() - os.path.getmtime(RESTART_LOCK)) < 90
    except OSError:
        return False


def _supervise_server():
    """监督守护线程：只保一件事——「端口有人服务」。
      - 子进程意外退出且端口没人听 → 冷却后补拉（自愈，旧行为是托盘变僵尸图标）；
      - 端口被外部进程服务（restart_server 拉的新进程 / 用户手跑的 server.py）→ 不动，
        端口健康即目标，不纠结服务者是谁；
      - restart_server 持锁期间让路；退出流程中停止补拉。"""
    while not _quit_flag.is_set():
        time.sleep(3)
        try:
            if _port_open(PORT):
                continue
            child = _child_proc[0]
            if child is not None and child.poll() is None:
                continue  # 子进程还活着（启动中/正在优雅关停），给它时间
            if _restart_in_progress():
                continue  # 重启脚本正在杀旧拉新，别抢
            if time.time() - _last_spawn[0] < 15:
                continue  # 补拉冷却，防止异常情况下疯狂拉起
            print('[Tray] 后台服务不在（子进程已退出且端口无监听），自动补拉')
            _spawn_child_server()
        except Exception as e:
            print('[Tray] 监督线程异常:', e)


def _open_ui():
    """优先用 pywebview 独立窗口（桌面客户端），失败回退浏览器。
    单实例：已有窗口进程则发聚焦通知，不再开新窗口。"""
    exe = sys.executable
    script = os.path.join(_HERE, 'webview_client.py')
    if not os.path.exists(script):
        from webview_client import open_url_maximized  # 20261123 补：回退分支缺延迟导入
        open_url_maximized(f'http://127.0.0.1:{PORT}/')
        return
    # 窗口进程单实例检测：锁文件 + OpenProcess + PID 复用校验（与 webview_client 侧对齐）
    try:
        import ctypes, ctypes.wintypes
        kernel32 = ctypes.windll.kernel32
        # 简单方案：用锁文件 + PID 存活检测
        import tempfile
        lock = os.path.join(tempfile.gettempdir(), f'zf_webview_{PORT}.pid')
        alive = False
        if os.path.exists(lock):
            try:
                pid = int(open(lock).read().strip())
                # OpenProcess 成功且未退出视为存活
                SYNCHRONIZE = 0x00100000
                h = kernel32.OpenProcess(SYNCHRONIZE, False, pid)
                if h:
                    kernel32.CloseHandle(h)
                    alive = True
                else:
                    # 进程已死：清掉残留锁文件
                    try:
                        os.remove(lock)
                    except Exception:
                        pass
            except Exception:
                alive = False
        if alive:
            env = dict(os.environ)
            env['ZF_UI_FOCUS_NOTIFY'] = '1'
            subprocess.Popen([exe, script], env=env,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            return
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        subprocess.Popen([exe, script], cwd=_PROJECT_ROOT,
                         creationflags=flags)
        # 延迟写入 PID 锁（窗口进程自己也会写，这里兜底）
        return
    except Exception:
        pass
    # 【初始最大化修复 2026-10-27】回退浏览器也用 --start-maximized 启动
    try:
        from webview_client import open_url_maximized
        open_url_maximized(f'http://127.0.0.1:{PORT}/')
        return
    except Exception:
        pass
    webbrowser.open(f'http://127.0.0.1:{PORT}/')


def _make_icon_image():
    """优先用项目 public/logo.ico，没有就用程序生成的蓝色方块图标"""
    ico_path = os.path.join(_PROJECT_ROOT, 'public', 'logo.ico')
    if os.path.exists(ico_path):
        try:
            from PIL import Image
            return Image.open(ico_path).convert('RGBA')
        except Exception:
            pass
    # 优先用项目自带 logo 图标
    ico = os.path.join(_PROJECT_ROOT, 'public', 'logo.ico')
    if os.path.exists(ico):
        try:
            from PIL import Image as _PILImage
            return _PILImage.open(ico)
        except Exception:
            pass
    from PIL import Image, ImageDraw
    img = Image.new('RGBA', (64, 64), (25, 118, 210, 255))
    d = ImageDraw.Draw(img)
    d.rectangle([12, 26, 52, 50], fill=(255, 255, 255, 230))
    d.polygon([(32, 10), (52, 26), (12, 26)], fill=(255, 255, 255, 230))
    return img


def _notify(icon, title, message):
    """托盘气泡通知（C1）。Windows 走 Shell_NotifyIcon 的 balloon（系统 toast），
    调用返回即表示 balloon 已交给 shell。重启/退出场景紧接着 stop 图标，
    已投递的 balloon 一般仍会显示数秒（Windows 不主动撤回）。失败静默不影响主流程。"""
    if icon is None:
        return
    try:
        icon.notify(message, title)
        time.sleep(0.15)   # 给底层消息循环一点时间把 balloon 投出去，再被 stop 撤下
    except Exception as e:
        print('[Tray] 通知失败:', e)


def _graceful_stop_exit(icon):
    """【防幽灵图标 2026-11】stop 是异步的（向消息循环投 WM_STOP），随后立刻
    os._exit(0) 会抢在 Shell_NotifyIcon(NIM_DELETE) 注销完成之前把进程杀掉，
    留下一个死图标——右下角出现两个图标，点一下才被 explorer 清掉。
    修复：stop 后给消息循环 0.6 秒完成图标注销，再退出。"""
    try:
        icon.remove_notification()  # 【2026-12-07】撤掉屏上残留气泡（如重启提示），退出后不再滞留数秒
    except Exception:
        pass
    try:
        icon.stop()
    except Exception:
        pass
    # 【加长 2026-11-13】0.6s 在低配机/资源紧张时仍偶有残留（用户实报"托盘出现两个
    # 图标、鼠标划过才消一个"即此幽灵图标）。加长到 1.2s 给 NIM_DELETE 更多完成时间。
    time.sleep(1.2)
    os._exit(0)


def _find_family_pids():
    """【退出清扫 2026-12-07】只读枚举「项目同族」进程：可执行文件路径位于项目
    目录内的进程。本程序自带解释器（python\\朱峰智能体无限.exe / python\\python.exe），
    server 子进程、主界面窗口（webview_client）、快速提问托盘、全局热键监听等全部
    以项目内解释器运行——按 exe 路径前缀精确匹配，绝不误伤系统其他 python 进程。
    返回值不含「排除自身」过滤（由 _kill_family_processes 负责），只做发现不做杀。
    psutil 优先；不可用时退化 wmic 查询（Win11 移除 wmic 则跳过清扫，不影响主退出
    流程——端口强杀兜底已在 _on_quit 前面步骤完成）。"""
    root = os.path.normcase(os.path.normpath(_PROJECT_ROOT))
    pids = []

    def _match(exe, pid):
        try:
            if not exe:
                return
            if os.path.normcase(os.path.normpath(str(exe))).startswith(root):
                pids.append(int(pid))
        except (TypeError, ValueError):
            pass

    try:
        import psutil
        for p in psutil.process_iter(['pid', 'exe']):
            try:
                _match(p.info.get('exe'), p.info.get('pid'))
            except Exception:
                continue
        return pids
    except ImportError:
        pass
    except Exception as e:
        print('[Tray] psutil 枚举失败，退化 wmic:', e)
    try:
        import subprocess as _sp
        out = _sp.run(['wmic', 'process', 'get', 'ProcessId,ExecutablePath'],
                      capture_output=True, text=True, timeout=15,
                      creationflags=getattr(_sp, 'CREATE_NO_WINDOW', 0)).stdout
        for line in out.splitlines():
            parts = line.strip().rsplit(None, 1)
            if len(parts) == 2 and parts[1].isdigit():
                _match(parts[0], parts[1])
    except Exception as e:
        print('[Tray] 同族进程枚举不可用（跳过清扫）:', e)
    return pids


def _terminate_pid(pid):
    """TerminateProcess 精确结束进程（与 main._kill_pid 同逻辑，提为模块级便于测试复用）。"""
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        PROCESS_TERMINATE = 0x0001
        h = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
        if h:
            kernel32.TerminateProcess(h, 0)
            kernel32.CloseHandle(h)
            return True
    except Exception as e:
        print('[Tray] 结束进程 %s 失败:' % pid, e)
    return False


def _kill_family_processes():
    """【退出清扫 2026-12-07】结束项目内所有残留同族进程（用户实报：关闭程序后
    任务管理器仍有 朱峰智能体无限.exe 后台残留）。跳过托盘自身——退出流程最后由
    _graceful_stop_exit 的 os._exit 收尾。返回实际杀掉的 PID 列表。"""
    me = os.getpid()
    killed = []
    for pid in _find_family_pids():
        if pid == me:
            continue
        if _terminate_pid(pid):
            killed.append(pid)
            print('[Tray] 已清理残留同族进程 PID=%s' % pid)
    return killed


def _async(fn):
    """【右键无响应修复 2026-11】把菜单回调包装成异步执行。
    根因：pystray 的 Windows 菜单回调是同步调用——旧版 _on_open 里最长等 15 秒
    服务就绪、_on_quit 里最长等 12 秒端口释放、_confirm_box 是模态阻塞，
    这些都在 pystray 的消息循环线程里跑；期间用户再点左键/右键，托盘完全无响应，
    表现为"图标点了没反应、关不掉"。
    修复：回调立即返回，真正工作丢到独立 daemon 线程，菜单/图标永远秒响应。"""
    def wrapper(icon=None, item=None, *a, **kw):
        threading.Thread(target=fn, args=(icon, item) + a, kwargs=kw,
                         name='zf-tray-cb', daemon=True).start()
    return wrapper


# 【移除 _confirm_box 2026-12-04】用户要求托盘「关闭」免确认直接退出，
# 原自研 tkinter 二次确认框（135 行）随唯一调用点一并删除。git 历史可考。


def main():
    import pystray
    from pystray import Menu, MenuItem as Item

    # 【互斥修正 2026-11-21】旧版此处用 bind 58766 做"反向互斥"，结果旧托盘自己
    # 长期占用 58766，把新版主托盘挡在门外（启动即退出→只剩死图标）。已删除该段：
    # 主托盘只认自己的单实例锁 58600（见下），quick_ask 是否运行由其自身锁管理。

    # 【托盘单实例】抢锁失败说明已有托盘在跑（无论其处于托管还是附加模式），直接退出，
    # 不再进附加模式重复画图标。锁在进程存活期间一直持有，托盘退出即释放。
    global _tray_lock_sock
    _tray_lock_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        _tray_lock_sock.bind(('127.0.0.1', TRAY_LOCK_PORT))
    except OSError:
        # 【v44 接管式清旧 2026-12-09 echo】锁被占 = 有旧托盘在跑（多半是覆盖升级
        # 前的旧版本残留）。旧策略「本实例退出」会把托盘永久让给老代码（无 _async
        # 异步回调、退出无反馈窗），正是用户实报「点关闭特慢、要按好几次」的根源。
        # 新策略：确认占用者是本项目同族托盘后精确接管（终止旧托盘进程），
        # 旧托盘图标随进程死亡由 explorer 短暂残留后消失，本实例继续接管托盘。
        _taken_over = False
        try:
            import subprocess as _sp, ctypes as _ct
            _out = _sp.run(['netstat', '-ano', '-p', 'tcp'], capture_output=True,
                           text=True, timeout=10,
                           creationflags=getattr(_sp, 'CREATE_NO_WINDOW', 0)).stdout
            for _line in _out.splitlines():
                _parts = _line.split()
                if len(_parts) >= 5 and _parts[3].upper() == 'LISTENING' \
                        and _parts[1].endswith(':%d' % TRAY_LOCK_PORT):
                    try:
                        _old_pid = int(_parts[4])
                    except ValueError:
                        continue
                    if _old_pid == os.getpid():
                        continue
                    # 同族校验：进程可执行路径须含「朱峰智能体」字样（本产品各版本
                    # 安装目录均含此名），防止误杀无关程序
                    _exe = ''
                    try:
                        import ctypes.wintypes as _wt
                        _h = _ct.windll.kernel32.OpenProcess(0x0400, False, _old_pid)
                        if _h:
                            _buf = _ct.create_unicode_buffer(1024)
                            _sz = _wt.DWORD(1024)
                            if _ct.windll.psapi.GetModuleFileNameExW(_h, None, _buf, 1024):
                                _exe = _buf.value
                            _ct.windll.kernel32.CloseHandle(_h)
                    except Exception:
                        pass
                    if '朱峰智能体' not in _exe:
                        print('[Tray] 锁端口被非本族进程占用 PID=%s exe=%r，本实例退出'
                              % (_old_pid, _exe[:80]))
                        return
                    _h2 = _ct.windll.kernel32.OpenProcess(0x0001, False, _old_pid)
                    if _h2:
                        _ct.windll.kernel32.TerminateProcess(_h2, 0)
                        _ct.windll.kernel32.CloseHandle(_h2)
                        print('[Tray] 已接管：终止旧托盘 PID=%s' % _old_pid)
                        _taken_over = True
            if _taken_over:
                time.sleep(1.0)  # 等旧进程死透、锁释放
                _tray_lock_sock.close()
                _tray_lock_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                _tray_lock_sock.bind(('127.0.0.1', TRAY_LOCK_PORT))
            else:
                print('[Tray] 已有托盘实例在跑（锁端口 %d 被占），本实例退出' % TRAY_LOCK_PORT)
                return
        except Exception as _e:
            print('[Tray] 接管旧托盘失败，保守退出:', _e)
            return

    # 已有实例在跑则先等它退出（重启场景，最多等 10 秒）
    for _ in range(20):
        if not _port_open(PORT):
            break
        time.sleep(0.5)
    # 【附加模式】端口仍被占（服务由别的方式启动，如裸 server.py）：
    # 不再直接退出，而是仍创建托盘图标（不启动服务线程），保证图标常驻
    attach_mode = _port_open(PORT)
    # 【静默启动】托盘提示日志默认隐藏（用户要求启动不打印这些提示）；
    # 需要排查时设置环境变量 ZF_TRAY_VERBOSE=1 可恢复打印
    _verbose = os.environ.get('ZF_TRAY_VERBOSE') == '1'
    if attach_mode:
        if _verbose:
            print(f'[Tray] 端口 {PORT} 已有服务在运行，进入附加模式（仅托盘，不托管服务）')

    # 【空闲自动重启】每20分钟检查：暴击数==0 持续10秒 → 无感重启后台
    try:
        import idle_auto_restart
        idle_auto_restart.start_watcher()
    except Exception as e:
        print('[Tray] 空闲自动重启线程启动失败:', e)

    # 全局退出旗标：监督线程据此停止补拉（在 _on_quit 确认后置位）
    global _quit_flag
    _quit_flag = threading.Event()

    def _on_open(icon, item):
        # 等服务就绪再开页面
        for _ in range(50):
            if _port_open(PORT):
                break
            time.sleep(0.3)
        _open_ui()

    def _on_restart(icon, item):
        # 【根治双图标 2026-11-22】重启完全交给独立脚本 restart_server.py
        # （杀旧裸 server 子进程 → 拉新 → 健康检查），托盘进程全程不动。
        # 旧版流程是"托盘 icon.stop()+os._exit 交棒 → restart_server 再 relaunch_tray
        # 补图标"，交棒与补图之间全是竞态：旧图标常因 /api/app/quit 的 os._exit(0)
        # 被抢杀而留死图标，新图标跟着补上 → 右下角双图标。现在图标永不换进程，
        # 从结构上不可能再出现"死图标+新图标"。
        try:
            exe = sys.executable  # 沿用当前解释器（改名副本「朱峰智能体无限.exe」保持任务栏显示名）
            script = os.path.join(_HERE, 'restart_server.py')
            # cmd start /b 中转脱离本进程树（防 taskkill /T 连带），argv + shell=False 防注入
            cmd = ['cmd', '/c', 'start', '', '/b', exe, script]
            subprocess.Popen(cmd, shell=False, cwd=_PROJECT_ROOT,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            # 【C1 体验反馈】给一个气泡告知后台正在重启，避免用户误以为"被关掉了"。
            _notify(icon, '朱峰智能体', '正在重启后台，稍候界面会自动恢复…')
        except Exception as e:
            print('[Tray] 重启触发失败:', e)
            _notify(icon, '朱峰智能体', '重启触发失败：%s' % e)

    def _kill_ui_process():
        """退出时一并结束主界面窗口进程（webview_client）。"""
        try:
            import tempfile, ctypes
            lock = os.path.join(tempfile.gettempdir(), f'zf_webview_{PORT}.pid')
            if os.path.exists(lock):
                pid = int(open(lock).read().strip())
                kernel32 = ctypes.windll.kernel32
                PROCESS_TERMINATE = 0x0001
                h = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
                if h:
                    kernel32.TerminateProcess(h, 0)
                    kernel32.CloseHandle(h)
                try:
                    os.remove(lock)
                except OSError:
                    pass
        except Exception as e:
            print('[Tray] 关闭窗口进程失败:', e)

    def _find_port_pids(port):
        """找到监听指定端口的【所有】进程 PID（附加模式下用于彻底关闭外部服务进程）。
        Windows 允许多进程重复绑定同一端口（本次卡顿故障正是双进程同占 8521），
        必须收集全部 LISTENING PID 循环结束，只杀第一个会漏杀残留。"""
        pids = []
        try:
            import subprocess as _sp
            out = _sp.run(['netstat', '-ano', '-p', 'tcp'], capture_output=True,
                          text=True, timeout=10,
                          creationflags=getattr(_sp, 'CREATE_NO_WINDOW', 0)).stdout
            for line in out.splitlines():
                parts = line.split()
                # 形如 TCP  0.0.0.0:8555  0.0.0.0:0  LISTENING  1234
                if len(parts) >= 5 and parts[3].upper() == 'LISTENING' \
                        and parts[1].rsplit(':', 1)[-1] == str(port):
                    try:
                        pid = int(parts[4])
                    except ValueError:
                        continue
                    if pid not in pids:
                        pids.append(pid)
        except Exception as e:
            print('[Tray] 查找端口进程失败:', e)
        return pids

    def _kill_pid(pid):
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            PROCESS_TERMINATE = 0x0001
            h = kernel32.OpenProcess(PROCESS_TERMINATE, False, pid)
            if h:
                kernel32.TerminateProcess(h, 0)
                kernel32.CloseHandle(h)
                return True
        except Exception as e:
            print('[Tray] 结束进程 %s 失败:' % pid, e)
        return False

    def _on_quit(icon, item):
        # 【免确认直接退出 2026-12-04】用户要求：点「关闭」直接退出，不再弹确认框
        # （原 C2 二次确认框连同 _confirm_box 一并移除）。
        # 【统一退出流程 2026-11-22】不再区分附加/托管两套退出路径：
        # 先优雅停后台（/api/app/quit → 停热更新→记忆库git快照→shutdown→退出），
        # 等端口释放，残留才按端口精确强杀（永不碰托盘进程自身），
        # 最后注销图标 → os._exit。顺序保证：图标一定经 NIM_DELETE 注销，不留死图标。
        _quit_flag.set()  # 停监督补拉：防止退出过程中服务又被自动拉起
        # 【P1 退出×重启复活拦截 2026-11-23】落盘退出旗标（时间戳）：
        # idle_auto_restart / network_guard 等后台触发源会在退出后拉起 restart_server，
        # restart_server 见 120 秒内的旗标即放弃拉起并写 .restart_result.json，
        # 根治"用户明明点了关闭，几分钟后服务又自己复活"。失败不阻断退出主流程。
        try:
            _quit_flag_path = os.path.join(_PROJECT_ROOT, 'private', '.app_quit_flag')
            os.makedirs(os.path.dirname(_quit_flag_path), exist_ok=True)
            with open(_quit_flag_path, 'w', encoding='utf-8') as _f:
                _f.write(str(time.time()))
        except Exception as _e:
            print('[Tray] 写退出旗标失败(不影响退出):', _e)
        # 【v45 2026-12-09 用户反馈#3】删掉退出气泡（icon.notify）：v44 用户实测出现两个弹窗
        # （右下角气泡+中间 tkinter 进度窗），用户要求保留中间进度窗、去掉右下角气泡。
        # 即时反馈职责已由 tkinter 进度窗完全承担，勿扰模式吞气泡问题不复存在。
        # 【v44 退出进度窗 2026-12-09 echo】气泡通知会被 Windows 勿扰/焦点助手静默
        # 吞掉（用户实报「看不到对话框后特么慢才关闭」），改用 tkinter 置顶无边框
        # 小窗做退出反馈：不经过通知中心必显示；进程 os._exit 时随进程消失，
        # 另配 6 秒自毁兜底防僵留。非模态、不阻塞退出流程。
        def _quit_progress_window():
            try:
                import tkinter as _tk
                _w = _tk.Tk()
                _w.title('朱峰智能体')
                _w.attributes('-topmost', True)
                _w.overrideredirect(True)
                _sw = _w.winfo_screenwidth()
                _sh = _w.winfo_screenheight()
                _ww, _wh = 340, 96
                _w.geometry('%dx%d+%d+%d' % (_ww, _wh, (_sw-_ww)//2, (_sh-_wh)//2))
                _w.configure(bg='#1e2430')
                _tk.Label(_w, text='正在退出朱峰智能体…', fg='#ffffff', bg='#1e2430',
                          font=('Microsoft YaHei', 12, 'bold')).pack(pady=(18, 4))
                _tk.Label(_w, text='正在保存记忆库，窗口即将自动关闭', fg='#9aa4b5',
                          bg='#1e2430', font=('Microsoft YaHei', 9)).pack()
                _w.after(6000, _w.destroy)  # 兜底自毁
                _w.mainloop()
            except Exception:
                pass
        threading.Thread(target=_quit_progress_window, name='zf-quit-ui', daemon=True).start()
        # 1) 请求后台优雅关停（裸 server 进程的停机看门狗完成快照后自行退出）
        try:
            import urllib.request
            urllib.request.urlopen(urllib.request.Request(
                'http://127.0.0.1:%d/api/app/quit' % PORT, method='POST', data=b''), timeout=3)
        except Exception as e:
            print('[Tray] 优雅关停请求失败，稍后按端口强杀兜底:', e)
        # 2) 等端口释放（最多 15 秒，快照落盘通常数秒）；超时仍有监听 → 精确强杀
        for _ in range(30):
            if not _port_open(PORT):
                break
            time.sleep(0.5)
        me = os.getpid()
        for pid in _find_port_pids(PORT):
            if pid != me:
                _kill_pid(pid)
        # 3) 关掉主界面窗口进程 + 清扫项目内全部残留同族进程（朱峰智能体无限.exe/
        #    python.exe 后台残留，如快速提问托盘、全局热键监听等），
        #    图标注销完成后才允许进程退出
        _kill_ui_process()
        _kill_family_processes()
        _graceful_stop_exit(icon)

    if attach_mode:
        # 【附加值守】端口已被外部 server.py 占用（如 restart_server 拉起的新后台、
        # 用户手跑的裸 server）：不重复拉子进程，只补图标；监督线程继续值守，
        # 若该外部服务日后消亡且端口空出，会自动接管补拉子进程。
        pass
    else:
        # 【子进程托管 2026-11-22】不再线程内跑 server.main()——那会让监听 PID
        # 变成托盘进程自己，所有重启链路都会把托盘当成"旧后台"误杀留死图标。
        _spawn_child_server()
        # 监督守护线程：子进程崩溃自动补拉（自愈）
        threading.Thread(target=_supervise_server, name='zf-supervisor', daemon=True).start()
    # 【启动自动开窗】等服务就绪（最多 30 秒）再开窗；已开窗时 webview 单实例
    # 机制会聚焦已有窗口，不会重复开窗。
    def _auto_open():
        for _ in range(100):
            if _port_open(PORT):
                break
            time.sleep(0.3)
        _open_ui()
    threading.Thread(target=_auto_open, name='zf-autopen', daemon=True).start()
    if attach_mode:
        threading.Thread(target=_supervise_server, name='zf-supervisor', daemon=True).start()

    # 设置独立 AppUserModelID：让 Windows 把本进程当作独立应用（而非 pythonw.exe），
    # 任务栏/跳转列表归属朱峰应用，避免显示 Python 默认图标。
    # 【v2 2026-11-22】旧 AUMID「ZF.ZhuFengAgentInfinity」在 shell AppResolver 缓存里
    # 残留了 Python 蛇标的图标关联（任务管理器分组图标一直显示旧标志，清图标缓存/
    # 重启 Explorer 均无效），换新 AUMID 强制全新解析。
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('ZF.ZhuFengAgentInfinity.v2')
    except Exception:
        pass

    mode_tag = '(附加值守·端口占用)' if attach_mode else ''

    # 【左键弹菜单 2026-11】pystray Windows 后端的真实行为（实查 _win32._on_notify）：
    # 左键 WM_LBUTTONUP → self()（激活 default 项）；没有 default 项时左键什么都不做。
    # 只有右键 WM_RBUTTONUP 才弹菜单。所以"删掉 default 项左键就会弹菜单"不成立。
    # 修法：子类覆写 _on_notify，把左键点击改写成右键事件再交给父类 → 左键=右键同一菜单。
    class _TrayIcon(pystray.Icon):
        def _on_notify(self, wparam, lparam):
            WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
            if lparam in (0x0202, 0x0203):  # 左键单击/双击均转右键 → 弹菜单
                lparam = 0x0205
            return super()._on_notify(wparam, lparam)

    # 【菜单精简 2026-11】左键/右键弹出同一菜单，仅保留 3 项：显示主菜单/重启后台/彻底关闭。
    icon = _TrayIcon(
        name='zf_agent',
        icon=_make_icon_image(),
        title=f'朱峰智能体 v{VERSION} (端口 {PORT}) {mode_tag}',
        menu=Menu(
            Item('显示主界面', _async(_on_open)),
            Item('重启后台', _async(_on_restart)),
            Item('关闭', _async(_on_quit)),
        ),
    )
    # 【回调异步化】_async 包装：菜单回调立即返回，工作丢独立线程执行，避免托盘卡死
    if _verbose:
        print(f'[Tray] 托盘已启动（{"附加值守" if attach_mode else "子进程托管"}），服务端口 {PORT}，右键图标可操作')
    icon.run()


if __name__ == '__main__':
    main()
