#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
git_async - git 子进程调用统一封装（防卡死）
=============================================
背景：tools/coding/backend 下多个 git 工具直接 subprocess.run 同步阻塞且无超时，
git push / 网络慢 / index.lock 等情况会把 HTTP 请求线程挂住几十秒，表现为
"git 操作时其他功能全部卡死"。

方案：
1. 所有调用强制带 timeout（本地操作 30s，含 push/fetch 的网络操作 120s）。
2. 提供 run_in_thread：把整段耗时 git 流程丢到子线程执行，不阻塞调用方线程；
   调用方等待结果时带上限超时，超时返回友好错误而不是永久挂起。
3. 进程级互斥锁 _git_lock：同一仓库同时只跑一条 git 写命令，避免 index.lock 互踩。
"""
import subprocess
import threading
import re
import os
import time
import tempfile  # shquote/build_commit 依赖（2026-12-03 Windows 引号修复引入）

_CREATE_FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

# 本地操作（add/commit/status/log）默认超时
LOCAL_TIMEOUT = 30
# 网络操作（push/fetch/pull）默认超时
NET_TIMEOUT = 120

# 进程级互斥：git 写操作串行化，防止并发 index.lock 冲突
_git_lock = threading.Lock()


def _kill_tree(proc):
    """强杀进程树（shell=True 时 TimeoutExpired 只杀 shell 不杀 git.exe 子进程，
    必须按 PID 杀整棵树，参考 run.py 同款修复）"""
    try:
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)],
                       capture_output=True, timeout=10,
                       creationflags=_CREATE_FLAGS)
    except (OSError, subprocess.SubprocessError):
        try:
            proc.kill()
        except OSError:
            pass


def _decode(b):
    """git 输出字节流解码：UTF-8 优先（与原 encoding='utf-8' 行为一致），坏字节替换"""
    if isinstance(b, str):
        return b
    try:
        return b.decode('utf-8', errors='replace')
    except Exception:
        return ''


# cmd 参数敏感字符：空白/引号/重定向管道/转义/分隔符（cmd 与 MSVCRT 都会据此拆词）
_NEEDS_QUOTE = re.compile(r'[\s"^&|<>=;,!%]')


def shquote(s):
    r"""Windows cmd 风格参数引号包裹（shlex.quote 的正确替代品，本模块专用）。

    【为什么不用 shlex.quote】run() 经 Popen(shell=True) 在 Windows 走 cmd.exe，
    shlex.quote 输出 POSIX 单引号 'x'，cmd 不解析单引号 → 字面单引号混进参数，
    git 报 "pathspec ''中文' did not match any files"（charlie 2026-12-03
    沙箱对照实测定罪：单引号对一切含中文/含空格路径必死，commit 中文消息被拆词）。

    【规则（tmp/argv_probe.py 探针在 Popen(shell=True) 真实环境逐例定案）】
    - 无敏感字符 → 原样返回；空串 → ""；
    - 否则双引号包裹；内部 " 存为 \"（cmd 与 MSVCRT 两层均正确还原，
      含结尾引号位置，实测 F 案例通过）；
    - 已知边界：双引号内 %VAR%（完整已知环境变量名）仍会被 cmd 展开，
      shell 引号层无法阻止（实测 D 案例定罪）。commit 场景由 build_commit()
      对含 % 的 message 改走 -F 文件彻底规避；文件路径/author 含 %VAR%
      模式概率极低，接受此边界；
    - 不要用 %% 转义 %：cmd 命令行（非批处理文件）不折叠 %%，
      会把内容原样改坏（实测 C 案例定罪）。
    """
    s = '' if s is None else str(s)
    if not s:
        return '""'
    if not _NEEDS_QUOTE.search(s):
        return s
    return '"' + s.replace('"', '\\"') + '"'


def build_commit(message, cwd=None):
    """构造 git commit 命令（git_save/git_save_step/step_save 共用）。

    message 含 % 时 cmd 会对双引号内 %VAR% 做环境变量展开（shquote 挡不住，
    实测 "a %PATH% b" 被塞进整条 PATH），改走 -F 临时文件彻底绕开 shell 转义层。
    返回 (cmd, cleanup_path_or_None)：cleanup 非 None 时调用方执行完 run()
    必须删除该临时文件。
    """
    message = 'auto: git save @ ' + time.strftime('%Y-%m-%d %H:%M:%S') if not message else message
    if '%' in message:
        fd, fmsg = tempfile.mkstemp(prefix='zf_commit_msg_', suffix='.txt')
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            fh.write(message)
        return 'git commit -F ' + shquote(fmsg), fmsg
    return 'git commit -m ' + shquote(message), None


def run(cmd, cwd=None, timeout=LOCAL_TIMEOUT, net=False, env=None):
    """同步执行 shell 命令，带超时 + 写锁（net=True 走网络用长超时）。
    返回 subprocess.CompletedProcess 或超时时的伪结果对象。

    env=None（默认）继承父进程环境；传 dict 则【叠加】到父进程环境上
    （2026-12-04 #98 补强：保护性快照提交携带 ZF_SNAPSHOT_COMMIT=nonce，
    钩子按 private/snapshot_nonce.txt 对账放行。注意 Popen env 原生是完全
    替换语义，直接传纯 dict 会丢 PATH/SYSTEMROOT 导致 git 起不来，故本函数
    统一做叠加，调用方只管传增量键）。见 tools/hooks/pre_commit_gate.py。

    【2026-11-30 卡死修复】原 subprocess.run(shell=True, timeout=N) 超时后只 kill
    shell（cmd.exe），git.exe 子进程存活并占住 stdout/stderr 管道，run 内部的
    communicate() 被拖到子进程自然死亡才返回（实测 ping 2s 超时阻塞 29.3s），
    期间 _git_lock 一直被持有 → 其余全部 git 工具排队挂死（历史"git 操作卡死全家"）。
    改 Popen + 超时 taskkill /F /T 杀树 + 短超时收割（拿不到输出就丢弃）。
    """
    if net:
        timeout = NET_TIMEOUT
    if env:
        env = {**os.environ, **env}  # 【#98】叠加语义：保留父进程 PATH/SYSTEMROOT 等，只覆盖增量键
    with _git_lock:
        try:
            proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, cwd=cwd, env=env,
                                    creationflags=_CREATE_FLAGS)
        except Exception as e:
            return _FakeResult(-1, '', str(e))
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _kill_tree(proc)  # 超时必须杀整棵进程树，否则 git 子进程占住管道拖死锁
            try:
                out, err = proc.communicate(timeout=5)
            except Exception:
                out, err = b'', b''
            return _FakeResult(-9, _decode(out),
                               'git 命令超时(%ds)，已终止: %s' % (timeout, cmd))
        except Exception as e:
            _kill_tree(proc)
            return _FakeResult(-1, '', str(e))
        code = proc.returncode if proc.returncode is not None else -1
        result = _FakeResult(code, _decode(out), _decode(err))
        # 【alpha 2026-12-05 index.lock 自愈】外部 git 进程崩溃/被强杀会留下 .git/index.lock
        # 僵尸锁，此后该仓库所有写命令永久报 "Unable to create ... index.lock: File exists"。
        # 检测到该错误且锁文件滞留超过 3 秒（排除并发中的活锁）→ 删除残留锁并重试一次。
        # 边界：锁文件按 cwd/.git 定位，仅当 cwd 即仓库根时有效（本项目全部 git 工具均传仓库根）。
        if (code != 0 and cwd
                and 'index.lock' in (result.stderr or '')
                and 'exists' in (result.stderr or '').lower()):
            lock_path = os.path.join(cwd, '.git', 'index.lock')
            try:
                if os.path.isfile(lock_path) and (time.time() - os.path.getmtime(lock_path)) > 3:
                    os.remove(lock_path)
                else:
                    return result  # 锁不存在（可能刚被清）或滞留不足 3s：返回原始错误
            except OSError:
                return result  # 锁删不掉（权限等）：返回原始错误，不掩盖
            # 重试一次（仍在 _git_lock 内，串行安全）
            try:
                proc2 = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, cwd=cwd, env=env,
                                         creationflags=_CREATE_FLAGS)
            except Exception as e:
                return _FakeResult(-1, '', str(e) + '\n[index.lock 残留已清除但重试启动失败]')
            try:
                out2, err2 = proc2.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill_tree(proc2)
                try:
                    out2, err2 = proc2.communicate(timeout=5)
                except (OSError, subprocess.SubprocessError, ValueError):
                    out2, err2 = b'', b''
                return _FakeResult(-9, _decode(out2),
                                   'git 命令超时(%ds)（index.lock 残留已自动清除后重试）: %s' % (timeout, cmd))
            except (OSError, subprocess.SubprocessError) as e:
                _kill_tree(proc2)
                return _FakeResult(-1, '', str(e))
            code2 = proc2.returncode if proc2.returncode is not None else -1
            return _FakeResult(code2, _decode(out2),
                               _decode(err2) + '\n[index.lock 残留已自动清除并重试]')
        return result


class _FakeResult(object):
    def __init__(self, code, out, err):
        self.returncode = code
        self.stdout = out
        self.stderr = err


def run_in_thread(fn, args=(), kwargs=None, wait_timeout=NET_TIMEOUT + 30):
    """把耗时函数 fn 放到子线程执行，当前线程最多等 wait_timeout 秒。
    返回 (ok, result_or_error_str)。超时后子线程继续跑完（结果丢弃），
    但调用方立即拿到错误返回，不再阻塞。"""
    kwargs = kwargs or {}
    box = {}

    def _worker():
        try:
            box['r'] = fn(*args, **kwargs)
        except Exception as e:
            box['e'] = str(e)

    t = threading.Thread(target=_worker, daemon=True, name='git-async-worker')
    t.start()
    t.join(wait_timeout)
    if t.is_alive():
        return False, 'git 操作超时(%ds)，已转为后台执行，请稍后查看结果' % wait_timeout
    if 'e' in box:
        return False, box['e']
    return True, box.get('r')
