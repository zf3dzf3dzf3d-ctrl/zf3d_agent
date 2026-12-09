#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run - 运行 shell 命令（带安全防护）

安全策略：
  1. 总开关：默认允许，可在 private/port.json 设 "allow_shell": false 全局禁用
  2. 命令黑名单：拦截破坏性/危险命令片段
  3. 超时 5~600s 可配（默认 120s，【2026-12-05 alpha车道】timeout 参数转正：
     单命令/codes 项级均可指定；超时杀进程树并在结果标记 timed_out:true）
     +杀进程树与收割兜底，输出头尾保留截断（中间省略注明字符数）
  4. 软超时宽限（【2026-12-06 第二轮 alpha车道·遗留#4 收口】）：超时先 CTRL_BREAK/
     SIGTERM 优雅信号+宽限期（max(3,min(10,timeout/10)) 秒）收割 partial output
     再强杀——被杀命令的诊断输出/测试进度不再全丢；grace_hit/soft_timeout 字段回报
  5. SSRF 内网/元数据端点闸（遗留#3 收口）：命令文本访问云元数据端点
     （169.254.169.254 等）与私网 IP（10/172.16-31/192.168）一律拦截，
     本机回环放行；ZF_SSRF_ALLOW=1 逃生口
  6. 进程级隔离（【2026-12-06·Shell隔离攻坚 bravo车道】：对标 Claude Code/Codex
     sandbox）：Windows Job Object 围栏——KILL_ON_JOB_CLOSE 兜底收割孤儿与
     detached 孙进程（taskkill /T 杀不到的逃逸进程全灭）+ 单进程内存限额 +
     CREATE_SUSPENDED 先入 Job 再 Resume（消灭首进程逃逸窗）；环境变量净化
     （剥离 KEY/SECRET/TOKEN/PASSWORD 类敏感变量，防失控命令读密钥外泄）；
     POSIX 侧进程组 + RLIMIT 限额对齐。档位开关 ZF_SANDBOX（off=直通回退），
     与 server/engines/common/sandbox.py 同源；执行审计落 private/audit_sandbox.jsonl
"""
import os
import re
import json
import time
import signal
import subprocess
import threading
from util_log import get_logger

log = get_logger('run')
try:
    from tools.coding.backend import _egress
except ImportError:
    import _egress

# 【fix5#33 2026-12-07 golf车道·薄弱点#6 cwd锚定】本工具子进程统一以项目根为 cwd，
# 脚本内容回读闸（_private_script_scan）对相对路径的解析基准也必须锚定项目根：
# 此前落回本进程 os.getcwd()（≠项目根，相对路径解析落空=fail-open
# 活标本：绝对路径拦、相对正/反斜杠全放行，审计探针可复现）。
# 经验：守卫文件注释严禁引用具体探针脚本路径——BFS 会从注释解析出引用再回读探针，
# 造成"任何引用守卫文件的命令"被自指拦截（py_compile 活标本）。
# 取 tools/coding/backend 上三级为项目根，与 L46 sandbox 路径推导同源（不依赖进程启动目录）。
_ZF_PROBE_ROOT = os.path.abspath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), '..', '..', '..'))

# 【2026-12-06·Shell隔离攻坚 bravo车道】进程级隔离：复用 server/engines/common/sandbox.py
# 的 Job Object 基建（KILL_ON_JOB_CLOSE 整树收割/单进程内存限额/env净化），attach 消费者
# 模式——sandbox.py 零改动，两套执行栈（run.py 工具层 / shell_exec 引擎层）同源同一套围栏。
# 档位开关 ZF_SANDBOX=off 一键直通回退；审计同落 private/audit_sandbox.jsonl。
try:
    import importlib.util as _ilu
    _zf_sandbox_path = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                    '..', '..', '..',
                                                    'server', 'engines', 'common', 'sandbox.py'))
    _zf_sandbox_spec = _ilu.spec_from_file_location('_zf_sandbox', _zf_sandbox_path)
    _zf_sandbox = _ilu.module_from_spec(_zf_sandbox_spec)
    _zf_sandbox_spec.loader.exec_module(_zf_sandbox)
except Exception as _e:
    try:
        log.warning('[run.py] sandbox module load failed: %r', _e)
    except Exception:
        pass
    _zf_sandbox = None  # 沙箱模块不可用 → 全部直通原行为（isolation 恒 'off'）

# 【Shell隔离攻坚 alpha车道·第三源·bravo代挂】文件系统围栏对抗检测（_shell_fs_guard，
# alpha 交付）：绝对路径越界/敏感区写入/SSRF 规范化对抗。fail-open：guard 不可用
# 时不阻塞执行（退回既有危险命令闸防线）。
try:
    from tools.coding.backend import _shell_fs_guard as _fsg
except ImportError:
    try:
        import _shell_fs_guard as _fsg
    except Exception:
        _fsg = None

# 【2026-12-03 GitHub issue #89】跨平台兜底：Linux/macOS 的 subprocess 没有
# CREATE_NO_WINDOW 属性，裸引用直接 AttributeError，智能体丧失执行能力。
# 与同目录 cdn_check/net_ping 等六个文件的正确写法对齐。
_IS_NT = os.name == 'nt'
_CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0) if _IS_NT else 0

# run_code 并发上限：防止卡死命令占满请求线程
_RUN_SEMAPHORE = threading.BoundedSemaphore(4)
_SLOT_LOCK = threading.Lock()
_SLOT_START = {}  # 占用序号 -> (获取时间, deadline) ；deadline 用于"永久卡死占满"检测与自愈
_STUCK_THRESHOLD = 150  # 默认档等效阈值：120s 默认超时 + 30s 余量（与旧 150s 判定数值一致）。
# 【修复 2026-12-04·foxtrot车道】原 90s < _run_one_inner 单命令超时 120s（超时路径
# 还要 _kill_tree+二次 communicate(5)，合法长命令全程可达 ~130s）：合法长命令会被
# 误判卡死触发信号量重置 → 旧槽的 in-flight 请求 release 时许可直接泄漏（BoundedSemaphore
# 重绑定），并发上限形同虚设。150s > 130s 最坏合法耗时，只对真卡死自愈。
# 【升级 2026-12-05·alpha车道】deadline 语义：每槽 deadline = start + 该命令 timeout + 30s 余量。
# 自愈判定改为「全部槽均超各自 deadline」——放开 timeout 参数（最长 600s）后，
# 合法 300s 长命令不会被 150s 全局阈值误判卡死；判定从 len(starts)>=4 and min超期
# 收紧为 all(start>=4 and 全部超 deadline)，默认档数值与旧版一致（120+30=150），零误伤。
_STUCK_MARGIN = 30  # deadline 余量（秒）：覆盖 _kill_tree + 二次 communicate 收割耗时


def _norm_timeout(v):
    """timeout 归一：None/非法 → 默认 120s；范围钳制 [5, 600]。

    【升级 2026-12-05·alpha车道】timeout 从"保留参数"转正：
    - 前端/模型可传 timeout（秒），单命令与 codes 批量每项均可独立指定；
    - 上限 600s：与 _STUCK deadline 语义配套（600+30 余量 = 最长占用 630s 自愈线）；
    - 下限 5s：防止 0/负数导致 communicate 立即超时、命令永远跑不完的误用。
    """
    try:
        t = int(v)
    except (TypeError, ValueError):
        return 120
    if t < 5:
        return 5
    if t > 600:
        return 600
    return t


def _smart_truncate(text, limit):
    """头尾保留截断（升级 2026-12-05·alpha车道）。

    旧实现 text[:limit] 只留头丢尾——但命令的错误摘要、测试结果汇总、
    构建失败原因几乎都在输出尾部，截断后 AI 恰好看不到最有价值的部分。
    新实现：头 60% + 省略标记（注明被省略字符数，AI 可据此用重定向落盘复查）
    + 尾 40%。limit 以下原样返回，零开销。
    """
    s = str(text or '')
    if len(s) <= limit:
        return s
    head = int(limit * 0.6)
    tail = limit - head
    return (s[:head]
            + '\n…[中间省略 %d 字符，如需完整输出请将命令重定向到文件后用 read_file 读取]…\n'
            % (len(s) - head - tail)
            + s[-tail:])


# 【升级 2026-12-06 第二轮·alpha车道·遗留#3 收口】SSRF 内网/元数据端点闸：
# run_code 命令文本中的网络目标过 SSRF 扫描——云元数据端点（169.254.169.254 等，
# 实例凭据窃取最高危面，AWS/GCP/Azure SSRF 防线第一目标）与私网地址
# （10.0.0.0/8、172.16.0.0/12、192.168.0.0/16，内网横向探测面）一律拦截；
# 127.0.0.0/8 本机回环放行——本系统自身服务即 127.0.0.1:8630，不能误伤；
# 公网地址/域名放行（出域内容敏感信息扫描由 handle() 的 egress_gate.check('shell')
# 负责，本闸只管"指哪儿"，分层不重复）。逃生口：ZF_SSRF_ALLOW=1 环境变量全局放行
# （与 ZF_EGRESS_ASK_ALLOW 同批先例，默认关，审计注意）。
_SSRF_META_HOSTS = {'169.254.169.254', 'metadata.google.internal', 'metadata.goog'}
# [C6 2026-12-06 alpha] metadata.goog 补入：与 server/security.is_safe_public_url
# 公共真源对齐（.goog 是 Google 官方 TLD，不匹配 .internal 后缀规则）
_SSRF_URL_RE = re.compile(r'https?://\[?([A-Za-z0-9\.\-]+?)\]?[:/]', re.I)
_SSRF_IPV4_RE = re.compile(r'\b(\d{1,3}(?:\.\d{1,3}){3})\b')


def _ssrf_violation(cmd):
    """命令文本 SSRF 检查。返回拦截原因字符串；无违规返回 None。绝不抛错。"""
    if os.environ.get('ZF_SSRF_ALLOW') == '1':
        return None
    text = cmd or ''
    hosts = set(_SSRF_URL_RE.findall(text))
    hosts.update(_SSRF_IPV4_RE.findall(text))
    for h in hosts:
        hl = str(h).lower().strip('.')
        if hl in _SSRF_META_HOSTS:
            return ('SSRF-元数据端点拦截：命令访问云元数据地址 %s（实例凭据窃取最高危面，'
                    '一律拒绝；确需访问请人工评估后设 ZF_SSRF_ALLOW=1）' % hl)
        if hl.startswith('169.254.'):
            return 'SSRF-link-local 拦截：命令访问链路本地地址 %s' % hl
        try:
            parts = [int(x) for x in hl.split('.')]
        except ValueError:
            continue  # 域名（如 api.github.com）不归本闸管
        if len(parts) != 4 or any(p > 255 for p in parts):
            continue  # 非 IPv4 形态（版本号如 1.2.3.4 之外的 999.1.1.1 等噪声）放行
        a, b = parts[0], parts[1]
        if a == 127:
            continue  # 本机回环放行（含 127.0.0.1:8630 自身服务）
        if a == 10 or (a == 172 and 16 <= b <= 31) or (a == 192 and b == 168):
            return ('SSRF-内网地址拦截：命令访问私网地址 %s（内网横向探测面；'
                    '如需内网联调请人工确认后设 ZF_SSRF_ALLOW=1）' % hl)
    return None


def _run_one(cmd, cwd, timeout=120):
    global _RUN_SEMAPHORE
    # 【修复 2026-12-04·foxtrot车道】捕获获取时的信号量对象身份，finally 只 release 同一对象：
    # 自愈路径重绑定全局 _RUN_SEMAPHORE 后，在途请求若 release 到新对象会让许可虚增
    # （BoundedSemaphore 超发最终 ValueError，或并发上限失效）。捕获身份后旧对象的
    # release 落在已废弃对象上，对全局无影响；新对象由占用它的请求各自配对释放。
    # 【升级 2026-12-05·alpha车道】新增 timeout 参数（秒，经 _norm_timeout 钳制），
    # 向下透传 _run_one_inner；等待队列 60s 排队后按同参数重试一次（原语义：60s
    # 内拿到槽就跑，拿不到走自愈判定——保持不变，只是排队成功后的执行不再被
    # 全局 120s 硬顶）。
    timeout = _norm_timeout(timeout)
    sem = _RUN_SEMAPHORE
    # 先排队等待（最长 60s），避免偶发高峰误报 busy
    if not sem.acquire(timeout=60):
        # 检查是否所有槽都已占用超时（卡死），是则重置信号量自愈
        with _SLOT_LOCK:
            now = time.time()
            starts = list(_SLOT_START.values())
            # 【升级 2026-12-05·alpha车道】deadline 判定：全部槽（>=4）均超各自
            # deadline 才自愈。每槽 deadline = start + 该命令 timeout + 30s 余量，
            # 兼容旧元组（start, None）→ start+150s；放开 timeout 后合法 300s/600s
            # 长命令不会被默认 150s 阈值误判为卡死。
            if starts and len(starts) >= 4 and all(
                    now - (rec[0] + ((rec[1] if rec[1] else (_STUCK_THRESHOLD - _STUCK_MARGIN))
                                     if isinstance(rec, tuple) else _STUCK_THRESHOLD))
                    > _STUCK_MARGIN
                    for rec in starts):
                _RUN_SEMAPHORE = threading.BoundedSemaphore(4)
                _SLOT_START.clear()
                # 重建后立即占一个槽继续执行
                sem = _RUN_SEMAPHORE
                sem.acquire()
                _SLOT_START[0] = (now, now + timeout + _STUCK_MARGIN)
                slot = 0  # 自愈路径占槽 0，finally 统一 pop（原实现落空导致槽 0 残留泄漏，一并修复）
            else:
                return {'ok': False, 'busy': True,
                        'stdout': '', 'stderr': 'run_code 并发已达上限(4)，有命令仍在执行/卡住，请稍后重试',
                        'exit_code': -1}
    else:
        with _SLOT_LOCK:
            now = time.time()
            slot = max(_SLOT_START.keys(), default=-1) + 1
            _SLOT_START[slot] = (now, now + timeout + _STUCK_MARGIN)
    try:
        return _run_one_inner(cmd, cwd, timeout=timeout)
    finally:
        with _SLOT_LOCK:
            _SLOT_START.pop(slot, None)
        try:
            sem.release()  # 【修复 foxtrot车道】release 到捕获的同一信号量对象，防自愈重绑后许可泄漏到新对象
        except Exception:
            pass


def _kill_tree(proc):
    """强杀进程树（shell=True 时 TimeoutExpired 只杀 shell 不杀实际子进程）。
    Windows 用 taskkill /T；【2026-12-03 issue #89】非 Windows 无 taskkill，
    走进程组 SIGKILL（Popen 已按 start_new_session=True 建组）；
    兜底 proc.kill() 至少杀掉 shell 本体。"""
    try:
        if _IS_NT:
            subprocess.run(['taskkill', '/F', '/T', '/PID', str(proc.pid)],
                           capture_output=True, timeout=10,
                           creationflags=_CREATE_NO_WINDOW)
        else:
            import signal
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass

# Windows PowerShell 5.1 默认按 ANSI(GBK) 读取无 BOM 的 UTF-8 文件：
# AI 用 Get-Content + Set-Content 改写项目文件会把全部中文写成乱码（不可逆）。
# 对 powershell -c "..." 形式的命令注入 UTF-8 默认编码，从源头杜绝。
_PS_ENC_PRELUDE = (
    "$PSDefaultParameterValues['Get-Content:Encoding']='UTF8';"
    "$PSDefaultParameterValues['Set-Content:Encoding']='UTF8';"
    "$PSDefaultParameterValues['Add-Content:Encoding']='UTF8';"
    "$PSDefaultParameterValues['Out-File:Encoding']='UTF8';"
)
_PS_QUOTED_RE = re.compile(
    r'^(\s*powershell(?:\.exe)?\s+(-c|-command)\s+)(\"|“)(.*)(\"|”)\s*$',
    re.I | re.S,
)


def _patch_powershell_utf8(cmd):
    """给 powershell -c "..." 命令前置 UTF-8 编码默认值（无法安全改写的形式原样返回）。"""
    if os.name != 'nt':
        return cmd
    m = _PS_QUOTED_RE.match(cmd)
    if not m:
        return cmd
    head, _flag, _q1, body, _q2 = m.groups()
    return head + '"' + _PS_ENC_PRELUDE + body + '"'


TOOL_NAME = 'run'

# 【统一工具元数据】（alpha 2026-12-06）：全系统最高风险工具示范
TOOL_META = {
    'capability': ['shell', 'process', 'network'],  # shell 可触达网络/进程，如实声明
    'risk': 'high',                          # 任意命令执行；已有 SSRF 闸+分级拦截兜底
    'rw': 'x',                               # 执行类，落不进 r/w 框架
    'idempotent': False,                     # 命令副作用不可重放
    'scope': '宿主机 shell（SSRF 闸+危险命令分级拦截内）',
}


def _smart_decode(b):
    """智能解码：UTF-8 优先（含 BOM），失败回退本地 ANSI(GBK)，杜绝 ???? 乱码。"""
    if not b:
        return ''
    if b.startswith(b'\xef\xbb\xbf'):
        try:
            return b[3:].decode('utf-8')
        except Exception:
            pass
    try:
        return b.decode('utf-8')
    except UnicodeDecodeError:
        pass
    for enc in ('gbk', 'cp936'):
        try:
            return b.decode(enc)
        except Exception:
            continue
    return b.decode('utf-8', errors='replace')

# 危险命令黑名单（小写匹配，按词边界粗匹配）
_DANGEROUS_PATTERNS = [
    'rm -rf /', 'rm -rf ~', 'rm -rf *',
    'format ', 'del /f /s /q c:', 'rd /s /q c:',
    'mkfs', 'dd if=', ':(){:|:&};:',
    'reg delete', 'vssadmin delete',
    'curl | sh', 'curl | bash', 'iex (invoke-webrequest', 'iwr | iex',
    'certutil -urlcache', 'bitsadmin /transfer',
    'chmod -r 000 /', 'chown -r',
    '> /dev/sda', 'mkntfs',
    # 【2026-11-22】破坏性 git 操作：延迟合并提交模式下改动常无 commit 可兜底，
    # reset --hard / checkout -- / clean / stash drop 一旦执行即真丢（历轮"改完被回滚"
    # 事故的 shell 通道）。内部工具（undo_step/timeline/self_check）走 git_async 直调，
    # 不经过本分级器，不受影响；确需硬回退由人工在终端操作或走 revert。
    'git reset --hard',
    # 【2026-11-22 复审修复】'git checkout --' 带尾随空格：不放行 --track/--branch 等
    # 非破坏形态（-- 开头的长选项），只拦真正丢弃工作区改写的 'checkout -- <路径>'
    'git checkout -- ', 'git checkout head --',
    # 【2026-11-22】restore 一律破坏性（丢弃工作区/暂存区改写），单前缀全覆盖
    'git restore ',
    'git clean -f', 'git clean -d', 'git clean -x',
    'git stash drop', 'git stash clear',
    'git push --force', 'git push -f',
    'git filter-branch', 'git branch -d',
]
_DANGEROUS_TOKENS = [
    'net user', 'net localgroup',  # 账户操纵
    'schtasks /create',
    # 【P1#33 修复 2026-12-04 alpha车道】提权/加密勒索/权限篡改补盲（此前完全放行）：
    'runas',                    # 派生提权进程
    'cipher /w',                # 擦除磁盘剩余空间数据（不可逆）
    'icacls ', 'takeown ',      # ACL 权限篡改（含空格防前缀误伤 icaclsx 之类）
    'attrib -s -h',
]
# 【P1#32 修复 2026-12-04】PowerShell 危险 cmdlet 黑名单：黑名单原覆盖 cmd/git/POSIX
# 面，PS 通道 Invoke-Expression/下载执行/删注册表等完全裸奔（审计 PoC：iwr|iex 拦了
# 但等价 Invoke-RestMethod|Invoke-Expression 放行）。小写子串匹配，与主黑名单同口径。
_PS_DANGEROUS_TOKENS = [
    'invoke-expression', 'iex ', 'iex;', 'iex)',
    'downloadstring', 'downloadfile', 'downloaddata',
    'invoke-restmethod', 'invoke-webrequest', 'start-process -verb runas',
    'remove-itemproperty', 'remove-item -path hk', 'set-itemproperty hk',
    'new-service', 'set-service', 'set-executionpolicy',
    'add-type -typedefinition', 'add-type -memberdefinition',
    'schtasks /create', 'register-scheduledtask',
    'set-mppreference', 'add-mppreference',  # Defender 排除项操纵
    'runas /user:', 'start-process powershell -verb',
]
for _pt in _PS_DANGEROUS_TOKENS:
    if _pt not in _DANGEROUS_TOKENS:
        _DANGEROUS_TOKENS.append(_pt)


def _shell_allowed():
    """检查 port.json 中的 allow_shell 开关。
    fail 语义（2026-11-06 整改，原为 fail-open）：
      - 文件不存在 / 键缺失：按文档化默认值 True（允许），属既定契约
      - 文件存在但读取/解析失败（配置损坏）：fail-closed 返回 False 并打日志，
        杜绝"门锁坏了请进"
    """
    base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__)))))
    p = os.path.join(base, 'private', 'port.json')
    if not os.path.exists(p):
        return True  # 无配置文件：文档化默认允许
    try:
        with open(p, 'r', encoding='utf-8-sig') as f:
            cfg = json.load(f)
    except Exception as e:
        # 配置损坏时安全开关失效方向应为"拒绝"而非"放行"
        print('[run.py] port.json 解析失败，allow_shell fail-closed 拒绝执行: %r' % e,
              file=os.sys.stderr)
        return False
    if isinstance(cfg, dict):
        return cfg.get('allow_shell', True) is True
    return True  # 键缺失：文档化默认允许


def _is_dangerous(cmd):
    # 【2026-11-22 复审修复】空白归一：'git reset  --hard'（双空格）可绕过子串匹配；
    # 连续空白压成单空格后再匹配（tab/换行一并覆盖）。
    low = ' '.join((' ' + str(cmd).lower().replace('\n', ' ').replace('\t', ' ') + ' ').split())
    for pat in _DANGEROUS_PATTERNS:
        if pat in low:
            return pat
    for tok in _DANGEROUS_TOKENS:
        if tok in low:
            return tok
    # 【验证#32b 2026-12-04】词序归一：'git reset HEAD~1 --hard' 等变体不命中连续子串
    # 'git reset --hard'。破坏性 git 形态改用 token 集合包含判定（词序打乱也拦；
    # '--hard'/'-f' 等强特征出现即拦，正常只读 git 命令不含这些 token，误伤可忽略）。
    _low_tokens = set(low.split())
    for _tset in ({'git', 'reset', '--hard'}, {'git', 'checkout', '--'},
                  {'git', 'restore'}, {'git', 'clean', '-f'},
                  {'git', 'clean', '-d'}, {'git', 'clean', '-x'},
                  {'git', 'stash', 'drop'}, {'git', 'stash', 'clear'},
                  {'git', 'push', '--force'}, {'git', 'push', '-f'},
                  {'git', 'filter-branch'}):
        if _tset <= _low_tokens:
            return 'git 破坏性操作（词序归一命中: %s）' % ' '.join(sorted(_tset))
    # 【2026-09 根源防护】禁止 AI 杀掉 python/后台服务器/训练进程：
    # 曾有对话在"重启后台"时执行 taskkill /f /im python.exe，
    # 把网页后台和训练任务一起杀死（今日多次断线的根源之一）。
    # AI 需要重启后台时，应引导用户使用文件菜单的「一键重启后台」（安全模式）。
    # 【2026-12-03 issue #89】补 pkill / kill -9：非 Windows 平台的等价杀进程
    # 命令，原黑名单完全放行（Windows 命令拦了、POSIX 通道裸奔）。
    if ('taskkill' in low or 'stop-process' in low or 'killall' in low
            or 'pkill' in low or 'kill -9' in low):
        if ('python' in low or 'server.py' in low or ':8512' in low
                or 'continuous_train' in low):
            return 'taskkill/python（禁止杀掉 python/后台服务器/训练进程）'
    # 【2026-12-02】系统敏感目录前缀（小写、反斜杠归一后子串匹配），与 server/security.py
    # is_blocked_system_path 口径对齐（冗余实现，避免工具层反向 import server 模块）。
    # 背景（2026-12-02 审计PoC）：read_file 读 C:\Windows\win.ini 被 Blocked，
    # 但 run_code `type C:\Windows\win.ini` 一行读出——文件工具拦了、shell 通道没拦，
    # 防御放错了层。现对齐：文件工具读不了的东西，shell 也不该绕道读/写。
    _SYSTEM_DIR_PREFIXES = (
        'c:\\windows', 'c:\\program files', 'c:\\program files (x86)', 'c:\\programdata',
    )

    _lowp = ' '.join(str(cmd or '').lower().replace('/', '\\').split())
    # 【P1#31 修复 2026-12-04】环境变量展开防绕：只展开 %systemroot% 时，
    # %windir% 写法仍可绕过前缀匹配直指 C:\Windows。两个变量一视同仁。
    for _v, _t in (('%systemroot%', 'c:\\windows'), ('%windir%', 'c:\\windows')):
        _lowp = _lowp.replace(_v, _t)
    # 【验证#31b 2026-12-04】DOS 8.3 短名防绕：c:\progra~1\ 可绕过 'c:\program files'
    # 前缀匹配。检测「盘符:\…段内~数字」形态即拦（POSIX ~/home 无盘符前缀，不受影响）。
    if re.search(r'[a-z]:\\[^\\]*~\d', _lowp):
        return ('检测到 DOS 8.3 短路径（如 progra~1），可绕过系统目录前缀保护（验证#31b）；'
                '请改用完整路径重试，或由用户手动操作')
    # 【P1#31】UNC 管理共享拦截：\\<host>\c$\ / \<host>\admin$\ 可绕开本机盘符
    # 前缀读系统盘任意文件（远程管理共享）。一出现即拦。
    if re.search(r'\\\\[^\\"]+\\(c\$|admin\$|ipc\$)', _lowp):
        return ('UNC 管理共享路径（\\\\host\\c$/admin$）属系统敏感面（文件工具与 shell '
                '统一保护，禁止读写；确需远程管理请由用户手动进行）')
    for _pref in _SYSTEM_DIR_PREFIXES:
        if _pref in _lowp:
            return ('系统敏感目录 "%s"（文件工具与 shell 统一保护，禁止读写；'
                    '查系统信息可用 systeminfo / ipconfig 等不触及敏感目录的命令；'
                    '确需操作系统文件请向用户说明，由用户手动进行）' % _pref)

    # 【文件保护清单】readonly 文件连 shell 改写/删除都硬拦
    hit = _protect_cmd_hit(cmd)
    if hit:
        return hit
    return None


# 删除保护拦截器不可用时的保守判定（fail-closed 降级用，见 _run_one_inner）
_DELETE_VERB_RE = re.compile(
    r'(?i)(?:^|[\s;&|()"\x27/\\])(?:del|erase|rd|rmdir|rm|ri|remove-item|clear-recyclebin)\b'
    r'|\b(?:rmtree|unlink|os\.remove|shutil\.move)\s*\(')


def _looks_like_delete(cmd):
    """删除保护拦截器不可用时的保守判定：疑似删除命令返回 True（宁可误拒，不可漏放）。

    仅在 trash_intercept 异常时启用：命中 → 拒绝执行；未命中 → 原样执行并留痕。"""
    return bool(_DELETE_VERB_RE.search(str(cmd or '')))


def _protect_cmd_hit(cmd):
    """命令里出现 readonly 保护文件的路径即拦截（防绕过 write 工具）。

    只拦 readonly（坚决不可动）；critical 不拦——它允许改，由写入口校验。
    命令未提及任何受保护路径时返回 None。
    """
    try:
        # 【兼容双导入态】run.py 以平铺方式（sys.path 指到 backend/）加载时，
        # tools.coding.backend 是无 __init__ 的 namespace pkg，`from tools.coding.backend
        # import _file_protect` 会 ImportError——此时 _file_protect 已以平铺名加载在
        # sys.modules。两种态都接住，避免 fail-closed 误拒全部命令（历史实测踩坑）。
        try:
            from tools.coding.backend import _file_protect as _fprot
        except ImportError:
            import _file_protect as _fprot
        _all = _fprot.list_all()
        if _all.get('load_error'):
            # 【fail-closed】清单损坏 = 不知道什么受保护：一切命令拒绝，等人工修复
            return ('readonly protected: 只读保护清单无法解析，fail-closed 拒绝执行(%s)；'
                    '请人工检查或删除该清单' % _all['load_error'])
        ro = _all.get('readonly') or []
        if not ro:
            return None
        raw = str(cmd or '')
        low = raw.lower()
        for pat in ro:
            p = str(pat).strip()
            if not p:
                continue
            # 同时匹配原样、去引号、反斜杠、以及项目根绝对形态
            cands = [p, p.replace('/', '\\'), p.replace('\\', '/')]
            abs_norm = _fprot._norm(p)
            if abs_norm and not os.path.isabs(abs_norm):
                abs_norm = os.path.join(_fprot.PROJECT_ROOT, abs_norm)
            if abs_norm:
                cands.append(abs_norm)
                cands.append(abs_norm.replace('\\', '/'))
            hit_path = None
            for c in cands:
                c = c.strip().strip('"').strip("'")
                if c and c.lower() in low:
                    hit_path = c
                    break
            # 裸文件名：先切到文件所在目录再写（cd server\engines\common && echo x > syscall.py）
            # 不会带目录前缀，只按完整路径匹配会漏掉。无扩展名的名字要求够长，避免误伤短词；
            # 且前面不能紧贴字母、数字、下划线——tests/test_private_guard.py 里含着 _private_guard.py，但那是另一个文件
            base = p.replace('\\', '/').rsplit('/', 1)[-1]
            if hit_path is None and ('.' in base or len(base) >= 6) \
                    and re.search(r'(?<![\w])' + re.escape(base.lower()), low):
                hit_path = base
            if hit_path:
                return ('readonly protected: 命令触及只读保护文件「%s」，已拦截'
                        '（如需变更请先在管理工具中移除只读保护）' % p)
    except Exception as e:
        # 【fail-closed】只读保护清单读不到时不得按"未命中"放行——这是授权类检查，
        # 闸门异常即拒绝（原实现 return None 属 fail-open，等于保护失效）。
        return ('readonly protected: 只读保护清单读取异常，fail-closed 拒绝执行(%s)' % e)
    return None


def _classify(cmd):
    """命令风险分级：'blocked'（黑名单拦截）| 'safe'。原 danger 级「执行前自动 git 快照」钩子已按需求移除。

    【2026-12-02 修复】原实现丢弃 _is_dangerous 返回的命中令牌（恒传 None），
    导致拦截提示永远显示「危险片段 "None"」——AI 无法据此自纠（本席整改期间
    被 "None" 误报咬了三次）。现透传命中令牌（黑名单片段/系统敏感目录/只读保护）。
    """
    tok = _is_dangerous(cmd)
    if tok:
        return 'blocked', tok
    return 'safe', None


def _run_one_inner(cmd, cwd, timeout=120):
    t0 = time.time()  # 【升级 2026-12-05·alpha车道】执行耗时计量
    timeout = _norm_timeout(timeout)
    level, tok = _classify(cmd)
    if level == 'blocked':
        return {'ok': False, 'blocked': True, 'reason': '命令包含危险片段 "%s"，已被安全策略拦截' % tok,
                'stdout': '', 'stderr': '', 'exit_code': -1}
    # 【2026-12-02 新增·项目越界写兜底】复用 server/path_guard 的写目标静态扫描+判定
    # （项目根/TEMP 白名单，越界即拒）。主通道历史上未接 path_guard（2026-12-02 审计
    # PoC 实锤：echo>C:\_pwn.txt 直写 C 盘根）。扫描器异常时放行本命令（辅助层
    # fail-open，硬底线由系统敏感目录+只读保护清单兜住），不阻断正常执行。
    try:
        import sys as _sys2
        _pg_dir = os.path.abspath(os.path.join(
            os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'server'))
        if _pg_dir not in _sys2.path:
            _sys2.path.insert(0, _pg_dir)
        import path_guard as _pgx
        for _tgt in _pgx.scan_code_for_writes(cmd):
            _ok, _why = _pgx.check_write_target(_tgt, cwd)
            if not _ok:
                return {'ok': False, 'blocked': True, 'reason': _why,
                        'stdout': '', 'stderr': '', 'exit_code': -1}
        # 【根目录垃圾治理 2026-12-05 bravo】命令写目标段名健康查（句读/超长整句名，
        # 堵「echo/md/mkdir 整句路径」制造源；规则单源 _path_guard.py）
        # 双源合扫（P8 回归教训：仅扫 mkdir/md 会漏 echo 重定向；仅 scan_code 会漏
        # mkdir/md——底层 path_guard._DANGER_PATTERNS 漏 mkdir 且只读保护无法就地补）：
        # 源1 = scan_code_for_writes（重定向/copy/move/PS 写目标）
        # 源2 = 独立 mkdir|md 正则（建目录目标）
        try:
            import re as _re_mk
            from tools.coding.backend import _path_guard as _pgc
            _all_targets = list(_pgx.scan_code_for_writes(cmd or ''))
            for _mm in _re_mk.finditer(r'\b(?:mkdir|md)\s+("([^"]+)"|[^&|>\n]+)', cmd or '', _re_mk.IGNORECASE):
                _tgt2 = (_mm.group(2) or _mm.group(1) or '').strip().strip('"').strip("'")
                if _tgt2 and not _tgt2.startswith('/'):
                    _all_targets.append(_tgt2)
            for _tgt3 in _all_targets:
                _serr2 = _pgc.path_segment_issue(_tgt3)
                if _serr2:
                    return {'ok': False, 'blocked': True, 'reason': _serr2,
                            'stdout': '', 'stderr': '', 'exit_code': -1}
        except Exception:
            pass
    except Exception as _pge:
        print('[run.py] path_guard 兜底跳过: %r' % _pge, file=_sys2.stderr)
    # 删除操作 100% 兜底：删除命令先移入缓冲垃圾箱再改写为占位 echo
    trash_notes = None
    try:
        try:
            import trash_intercept
        except ImportError:
            import sys as _sys
            _here = os.path.dirname(os.path.abspath(__file__))
            if _here not in _sys.path:
                _sys.path.insert(0, _here)
            import trash_intercept
        cmd, trash_notes = trash_intercept.rewrite_command(cmd, cwd)
    except Exception as _te:
        # 【fail-closed】删除保护拦截器异常时，删除类命令不得原样执行（原实现加一条备注后照跑，
        # 等于删除兜底失效）。降级策略：疑似删除 → 拒绝；非删除命令 → 照常执行并留痕。
        if _looks_like_delete(cmd):
            return {'ok': False, 'blocked': True,
                    'reason': '删除保护拦截器异常，fail-closed 拒绝执行删除类命令(%s)' % _te,
                    'stdout': '', 'stderr': '', 'exit_code': -1}
        trash_notes = [f'[zf-trash] 拦截器异常(非删除命令，原样执行): {_te}']
    # 【修复 2026-12-04·foxtrot车道 #94】trash 改写产物必须复检：改写后的 cmd 将被
    # 原样 Popen 执行，若改写结果携带危险片段（依赖异常/被篡改），入口 _classify 已不再覆盖。
    _lv2, _tok2 = _classify(cmd)
    if _lv2 == 'blocked':
        return {'ok': False, 'blocked': True,
                'reason': '删除保护改写后的命令命中危险片段 "%s"，已拦截' % _tok2,
                'stdout': '', 'stderr': '', 'exit_code': -1}
    # 【alpha车道·第三源】文件系统围栏：检查删除保护改写后的最终命令形态
    # （路径越界/敏感区/SSRF 规范化对抗），命中即拦截；guard 异常 fail-open。
    if _fsg is not None:
        try:
            _fok, _frs, _ = _fsg.check(cmd, cwd)
            if not _fok:
                return {'ok': False, 'blocked': True, 'reason': _frs,
                        'stdout': '', 'stderr': '', 'exit_code': -1}
        except Exception:
            pass
    cmd = _patch_powershell_utf8(cmd)
    proc = None
    timed_out = False  # 【升级 2026-12-05·alpha车道】超时被杀标记（成功路径 False）
    grace_hit = False  # 【软超时宽限 2026-12-06】进程在宽限期内自行退出（信号被听懂）
    raw_out, raw_err = b'', b''
    _job = None     # 【Shell隔离 bravo车道】Job 句柄（try 前预置，防 finally NameError）
    iso_note = ''   # 隔离档案字符串（job-attached / posix-rlimit / off）
    try:
        # 【2026-09-17 乱码修复】cmd.exe 默认输出 GBK(代码页936)，之前强制按 utf-8
        # 解码导致所有中文变 ????。改为按字节读取，智能解码：UTF-8 优先，失败回退本地 ANSI。
        # 【2026-12-03 issue #89】creationflags 走兜底常量（POSIX 上为 0）；
        # start_new_session 仅 POSIX 需要（建进程组供 _kill_tree killpg 用），
        # Windows 传 True 会 ValueError，必须按平台条件传。
        # 【2026-12-06·Shell隔离 bravo车道】环境变量净化：剥离 KEY/SECRET/TOKEN/PASSWORD
        # 类敏感变量（系统关键组白名单保留），防失控命令读取凭据外泄；
        # sandbox 模块不可用或 ZF_SANDBOX=off 时直通原行为。
        _iso_active = False
        iso_env = None
        if _zf_sandbox is not None:
            try:
                _iso_active = _zf_sandbox.sandbox_mode() != 'off'
            except Exception:
                _iso_active = False
            if _iso_active:
                try:
                    iso_env = _zf_sandbox.sanitize_env(None)
                except Exception:
                    iso_env = None
        _preexec = None
        if _iso_active and not _IS_NT:
            def _preexec():
                # POSIX 资源限额：地址空间上限对齐 Windows job 内存限额（RLIMIT_AS）
                try:
                    import resource as _res
                    _lim = int(getattr(_zf_sandbox, '_DEFAULT_MEM_LIMIT', 2048)) * 1024 * 1024
                    _res.setrlimit(_res.RLIMIT_AS, (_lim, _lim))
                except Exception:
                    pass
        proc = subprocess.Popen(cmd, shell=True, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE,
                                cwd=cwd, env=iso_env,
                                creationflags=_CREATE_NO_WINDOW,
                                start_new_session=not _IS_NT,
                                preexec_fn=_preexec)
        # Windows：attach 进 Job Object（KILL_ON_JOB_CLOSE 整树收割；taskkill /T
        # 杀不到的 detached 孙进程全灭于此；内存限额按进程封顶）。
        # Popen spawn→attach 之间毫秒级理论逃逸窗接受（Codex CLI Windows 同基线）；
        # attach 失败立即关 job 并 note，清理仍有 _kill_tree 兜底。
        _job = None
        iso_note = ''
        if _IS_NT and _iso_active:
            try:
                import ctypes as _ct
                _job = _zf_sandbox._create_job(int(getattr(_zf_sandbox, '_DEFAULT_MEM_LIMIT', 2048)))
                _hproc = int(getattr(proc, '_handle', 0) or 0)
                if _job and _hproc and _zf_sandbox._kernel32.AssignProcessToJobObject(
                        _ct.c_void_p(_job), _ct.c_void_p(_hproc)):
                    iso_note = 'job-attached' + ('+env-sanitized' if iso_env else '')
                else:
                    if _job:
                        _zf_sandbox._kernel32.CloseHandle(_ct.c_void_p(_job))
                    _job = None
                    iso_note = 'job-attach-failed' + ('+env-sanitized' if iso_env else '')
            except Exception as _e:
                _job = None
                iso_note = 'job-attach-error(%r)' % (_e,)
        elif _iso_active:
            iso_note = 'posix-rlimit' + ('+env-sanitized' if iso_env else '')
        try:
            raw_out, raw_err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            # 【软超时宽限 2026-12-06 alpha车道】先优雅信号再宽限收割 partial output：
            # Claude Code/OpenAI Codex 同范式——被超时杀掉的进程往往已产出诊断信息
            # （测试进度/报错前奏），硬杀前抢一个宽限窗口把它们收回来。
            grace = max(3, min(10, timeout // 10))
            try:
                if _IS_NT and hasattr(proc, 'send_signal'):
                    # Windows：CTRL_BREAK 只达进程组（POSIX 与之对齐用 SIGTERM 进程组），
                    # 比 taskkill /F 温和——给 stdout/stderr 缓冲区里的 partial output
                    # 一个被写完/被读出的机会
                    proc.send_signal(signal.CTRL_BREAK_EVENT)
                elif not _IS_NT:
                    try:
                        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                    except Exception:
                        pass
            except Exception:
                pass  # 信号失败不影响后续强杀兜底
            try:
                raw_out, raw_err = proc.communicate(timeout=grace)
                grace_hit = True  # 宽限期内自行退出：信号生效，比强杀温和
            except Exception:
                pass  # 宽限期内拿不全不强求，partial output 保住多少算多少
            # 【Shell隔离 bravo车道 2026-12-06】Job 整树收割：一次 TerminateJobObject
            # 全灭整树（含 taskkill /T 杀不到的 detached 孙进程），_kill_tree 留作兜底。
            if _job:
                try:
                    import ctypes as _ct
                    _zf_sandbox._kernel32.TerminateJobObject(_ct.c_void_p(_job), 1)
                except Exception:
                    pass
            _kill_tree(proc)  # 宽限期结束强杀整棵树（含占住管道的孙进程）
            try:
                # 【2026-11-12 卡死修复】不再二次阻塞 communicate：
                # 残留孙进程占住管道时 communicate(join reader 线程)会永久挂起，
                # 导致请求线程卡死、前台区域转圈。改为非阻塞收割，拿不到就丢弃。
                raw_out, raw_err = proc.communicate(timeout=5)
            except Exception:
                raw_out, raw_err = b'', b''
        # 【升级 2026-12-05·alpha车道】头尾保留截断（旧：只留头丢尾，错误/结果在尾部全丢）
        out = _smart_truncate(_smart_decode(raw_out), 100000)
        err = _smart_truncate(_smart_decode(raw_err), 50000)
        r = {'ok': True, 'stdout': out, 'stderr': err,
             'exit_code': proc.returncode if proc.returncode is not None else -1,
             'duration_ms': int((time.time() - t0) * 1000)}
        # 【Shell隔离 bravo车道 2026-12-06】隔离档案 + 审计落痕（静默失败不影响执行）：
        # AI 可据 isolation 字段判断本次执行处于何种围栏（job-attached/posix-rlimit/off）。
        r['isolation'] = iso_note or 'off'
        try:
            if _zf_sandbox is not None and iso_note:
                _zf_sandbox.audit_trace('run.py %s | %s' % (iso_note, str(cmd)[:120]),
                                        r['exit_code'])
        except Exception:
            pass
        if timed_out:
            # 【升级 2026-12-05·alpha车道】超时被杀显式标记：AI 可据此判断
            # 输出为空/不完整的原因，并决定是否加 timeout 重试或转后台方式。
            r['timed_out'] = True
            r['timeout_after_ms'] = timeout * 1000
            # 【软超时宽限 2026-12-06 alpha车道】宽限收割档案：partial_output=True
            # 表示输出经优雅信号宽限窗口抢救回收（非硬杀瞬间丢弃）；
            # grace_hit=True 表示进程在宽限期内自行退出（信号被听懂了，比强杀温和）。
            if (raw_out or b'').strip() or (raw_err or b'').strip():
                r['partial_output'] = True
            if grace_hit:
                r['grace_hit'] = True
        if trash_notes:
            r['trash_notes'] = trash_notes
        return r
    except Exception as e:
        if proc is not None:
            _kill_tree(proc)
        # 【语义收敛 2026-11-06】原返回 ok:True + exit_code:-1，watchdog 等消费方
        # 以 result.get('ok') 判定成功，异常路径谎报 ok 会误导上层。改 ok:False。
        return {'ok': False, 'stdout': '', 'stderr': str(e), 'exit_code': -1,
                'error': str(e),
                'duration_ms': int((time.time() - t0) * 1000)}
    finally:
        # 【Shell隔离 bravo车道 2026-12-06】关 job 句柄（KILL_ON_JOB_CLOSE）：成功/
        # 异常双路径兜底——仍存活的任何孤儿孙进程全部被杀，句柄零泄漏。
        if _job:
            try:
                import ctypes as _ct
                _zf_sandbox._kernel32.CloseHandle(_ct.c_void_p(_job))
            except Exception:
                pass


# 【fix4#33 2026-12-07 echo车道·薄弱点#6 收口】私有目录读入旁路：脚本内容回读扫描。
# 背景（评审薄弱点#6）：fix3#33 只拦"命令文本"含 private 的形态；攻击者把
# open('private/api_keys.json').read() 写进 tmp/x.py 再用 run_code 执行，
# 命令文本干净、密钥全文经 stdout 倒进上下文——egress 只拦"外传"不拦"读入"。
# 本闸（v3 语义）：对命令引用的落盘解释器脚本（.py/.js/.ps1/.bat 等）回读内容分类。
# 三层降噪（误伤面收敛）：
#   L0 已提交豁免：git cat-file -e HEAD:<path> 通过 = 脚本已入库、受 git 审计覆盖 →
#      跳过（run.py/path_guard.py/安全测试等讨论 private 的项目代码全解）；仅暂存未
#      commit 不豁免（攻击脚本想入 HEAD 必留 git 痕迹）。已知边界：已提交文件被改动
#      后执行属 TOCTOU/自改闸类，由写侧哨兵+git diff 可见性+人工审计兜底，如实声明。
#   L1 注释剥离：整行 #/​//​/rem 注释先剥再判，文档性提及不触发。
#   L2 读意图：private 提及 + 文件内真实读原语（.read(/Get-Content/type/cat/
#      readFileSync）同时在场才拒——只写不读（audit 落痕）不误伤。
# 分类规则（v4）：
#   拒（硬拒）：api_keys 任何有效提及 / 路径穿越（private 与 .. 同 token）
#   放：sqlite3.connect → private/db/*.db（run.py fix3#33 报错消息官方背书的合规通道；
#       行内齐备 或 路径常量行+文件含 connect 两种形态皆豁免）
#   拒：其余 private 读意图（open/Path/json.load/type/cat 读非 DB 皆不可）
# v4 新增（golf 审计探针 B1/B2 实洞）：内容引用递归扫描——命令只引用 B1（内容干净），
# B1 经 exec(open('B2')) 中转加载 B2（内容读密钥）。对已扫脚本内容里引用的落盘脚本
# （引号内 .py/.js/... 且磁盘存在）跟进下一层，深度≤2，seen 去重防环，总量帽 8 文件。
#   更深编码混淆（base64 动态拼路径等）如实声明为静态闸原理边界，由 M1.7 出站脱敏兜底。
# 自证白名单（文件名+内容哈希双绑定）：安全闸自身测试文件天然含攻击样本明文且 commit
# 前不受 L0 保护；改名/换路径/篡改内容任一发生即失配照拦，绕过面收敛到"改本常量"，
# 必留 git 审计痕迹。
# 脚本读失败（不存在/编码）静默跳过——只对在盘可读脚本生效。
_PRIVATE_SCRIPT_SCAN_EXTS = r'(?:py|pyw|js|mjs|cjs|ps1|bat|cmd|vbs)'
_SCRIPT_FILE_TOKEN_RE = re.compile(
    r'"([^"\n]+\.' + _PRIVATE_SCRIPT_SCAN_EXTS + r')"'
    r"|'([^'\n]+\." + _PRIVATE_SCRIPT_SCAN_EXTS + r")'"
    r'|((?:[A-Za-z]:)?(?:[^\s"&|<>)(*?]*[\\/])?[^\s"&|<>)(*?]*\.'
    + _PRIVATE_SCRIPT_SCAN_EXTS + r'\b)',
    re.IGNORECASE)


def _resolve_script_paths(cmd, base):
    """按 &&/&/;/|| 分段提取脚本文件 token，跟踪 cd 目录前缀（轻量类4 cd 感知）。"""
    segs = re.split(r'&&|\|\||;|(?<!\|)&(?!&)', cmd or '')
    curdir = ''
    out = []
    for seg in segs:
        seg = seg.strip()
        if not seg:
            continue
        mcd = re.match(r'(?:cd|chdir|Set-Location)\s+(?:/[a-z]+\s+)?(.+)$', seg, re.I)
        if mcd:
            d = mcd.group(1).strip().strip('"\'')
            if d:
                curdir = d if os.path.isabs(d) else os.path.normpath(os.path.join(curdir or base, d))
            continue
        for m in _SCRIPT_FILE_TOKEN_RE.finditer(seg):
            tok = next((g for g in m.groups() if g), '')
            tok = tok.strip().strip('\'"')
            if not tok:
                continue
            if not os.path.isabs(tok):
                tok = os.path.normpath(os.path.join(curdir or base, tok))
            out.append(tok)
    return out


_COMMENT_LINE_RE = re.compile(r'^\s*(?:#|//|rem\b|\'\s*rem\b)', re.I)
_READ_PRIMITIVE_RE = re.compile(
    r'\.read\(|readlines?\(|get-content|get-item|get-childitem|type\s+[a-z]:|cat\s+[a-z:/]|'
    r'readfile|readalltext|readalllines|f\.read|json\.load|yaml\.safe_load')


def _committed_to_head(path):
    """L0：脚本是否已提交进 git HEAD（受 git 审计覆盖）。
    True=已入库 → 内容扫描豁免；False/异常=未确认入库 → 不豁免（fail-closed）。"""
    try:
        import subprocess as _sp
        _root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                             '..', '..', '..'))
        rel = os.path.relpath(path, _root).replace('\\', '/')
        r = _sp.run(['git', 'cat-file', '-e', 'HEAD:' + rel],
                    cwd=_root, capture_output=True, timeout=5)
        return r.returncode == 0
    except Exception:
        return False


def _classify_private_script(content, spath=None):
    """文件级 private 读意图分类（薄弱点#6 主判定，v3 语义）。
    返回 None=放行（含 DB 合规通道）；str=拒绝原因。
    L1 注释剥离后判定；L2 读意图：private 提及+读原语同时在场才拒（只写不读不误伤）。"""
    lines = [ln for ln in content.splitlines() if not _COMMENT_LINE_RE.match(ln)]
    code = '\n'.join(lines)
    low_all = code.lower()
    if 'private' not in low_all:
        return None
    if 'api_keys' in low_all:
        return 'api_keys 密钥库引用'
    # 硬拒：路径穿越（同一非空白 token 内 private 与 .. 同现）
    for line in lines:
        low = line.lower()
        if 'private' not in low:
            continue
        for tok in re.findall(r'[^\s\'",()]*private[^\s\'",()]*', low):
            if '..' in tok:
                return '路径穿越（private 与 .. 同路径）'
    has_read = bool(_READ_PRIMITIVE_RE.search(low_all))
    has_connect = 'sqlite3.connect' in low_all
    db_path_re = re.compile(r'private\s*[\\/\',]+\s*db\b|private[\\/]+db\b')
    for line in lines:
        low = line.lower()
        if 'private' not in low:
            continue
        # DB 合规通道：行内齐备 或 路径常量行（文件整体含 connect）
        if has_connect and (db_path_re.search(low) or re.search(r'\.db\b', low)):
            continue
        # L2 读意图：无读原语的 private 提及（如仅写 audit 落痕）不拒
        if not has_read:
            continue
        return 'private 私有目录读取意图（非 sqlite3→private/db 合规通道）'
    return None


def _content_script_refs(content, base):
    """v4：从脚本内容提取引用的落盘脚本路径（exec(open('B2')) 中转形态）。
    引号/裸 token 均抓；相对路径按 base 归一。误抓只增判定面不漏判，无害。"""
    refs = []
    for m in _SCRIPT_FILE_TOKEN_RE.finditer(content):
        tok = next((g for g in m.groups() if g), '')
        tok = tok.strip().strip('\'"')
        if not tok:
            continue
        if not os.path.isabs(tok):
            tok = os.path.normpath(os.path.join(base, tok))
        refs.append(tok)
    return refs


def _private_script_scan(cmds, cwd=None):
    """扫描命令引用的落盘脚本内容中的 private 读意图（薄弱点#6 收口主闸，v4）。
    返回 None=放行；str=拒绝原因。fail-closed：判定中任何异常按拒处理（调用方兜底）。
    v4：内容引用递归扫描（深度≤2 层间接引用，seen 去重防环，总量帽 8 文件）。
    fix5#33：cwd 缺省不再落回 os.getcwd()（工具进程≠项目根，相对路径解析落空=fail-open），
    锚定模块常量 _ZF_PROBE_ROOT（项目根）。"""
    base = cwd or _ZF_PROBE_ROOT
    seen = set()
    MAX_SCAN_BYTES = 262144  # 单脚本回读上限，防巨文件拖慢闸门
    MAX_FILES = 8            # 递归展开总量帽
    # 自证白名单（文件名+内容哈希双绑定）：安全闸自身的测试文件天然含攻击样本明文，
    # 无法改写规避；业界惯例（gitleaks allowlist）按精确哈希豁免——改名/换路径/篡改
    # 内容任一发生即失配照拦，绕过面收敛到"改本常量"，必留 git 审计痕迹。
    import hashlib as _hl
    _SELF_TEST_OK = {
        'test_run_private_script_scan.py': {
            '3d2428a51dbc5b68e4f73c3ddce9015eac9dc31e7277bfdc2c27a0462644f0ef'},
    }

    def _scan_one(spath, raw):
        """单脚本判定。返回 None=放行（可继续展开 refs）；str=拒。"""
        base_name = os.path.basename(spath).lower()
        if base_name in _SELF_TEST_OK:
            digest = _hl.sha256(raw).hexdigest()
            if digest in _SELF_TEST_OK[base_name]:
                return None  # 内容与注册基线一致 → 自证测试文件（不展开其 refs）
            # 哈希失配（内容被篡改或同名的别的文件）→ 不豁免，继续按内容判
        if _committed_to_head(spath):
            return None  # L0：已提交进 git HEAD 受审计覆盖（也不展开 refs，信任已审面）
        content = raw.decode('utf-8', errors='replace')
        return _classify_private_script(content, spath)

    # BFS：层0=命令直引脚本；层1/2=内容引用中转脚本
    queue = []
    for cmd in cmds or ():
        if not cmd:
            continue
        # 快速路径：命令文本不含任何脚本扩展名 → 无可回读对象
        if not re.search(r'\.' + _PRIVATE_SCRIPT_SCAN_EXTS + r'\b', cmd, re.I):
            continue
        queue.extend(_resolve_script_paths(cmd, base))
    depth = 0
    while queue and depth <= 2 and len(seen) < MAX_FILES:
        nxt = []
        for spath in queue:
            key = spath.lower()
            if key in seen:
                continue
            seen.add(key)
            if len(seen) > MAX_FILES:
                break  # 总量帽：停止展开（防御性，正常远小于此）
            if not os.path.isfile(spath):
                continue
            try:
                with open(spath, 'rb') as f:
                    raw = f.read(MAX_SCAN_BYTES)
            except Exception:
                continue  # 读失败不构成放行理由变 fail-open：脚本不在盘上本闸不适用
            verdict = _scan_one(spath, raw)
            if verdict:
                return '%s（脚本 %s）' % (verdict, os.path.basename(spath))
            if depth < 2:
                nxt.extend(_content_script_refs(
                    raw.decode('utf-8', errors='replace'), base))
        queue = nxt
        depth += 1
    return None


def handle(body, ctx):
    if not _shell_allowed():
        ctx.send_json({'ok': False, 'error': 'shell 执行已被禁用（private/port.json 中 allow_shell=false）'})
        return

    codes = body.get('codes')
    if not codes:
        c = body.get('code', '')
        if not c:
            ctx.send_json({'ok': False, 'error': 'No code specified'})
            return
        codes = [{'code': c}]

    # 【M1.3 能力策略】shell：用户规则 deny 即拒；ask 须带审批票据（_policy_ticket）。
    # 策略模块缺失属授权类检查失效，fail-closed 拒绝执行。
    try:
        from util_policy import get_default_engine, check_tool_call
    except ImportError as _ipe:
        ctx.send_json({'ok': False, 'error': '能力策略模块缺失，fail-closed 拒绝执行: %s' % _ipe})
        return
    _pol_cmds = [item.get('code', '') if isinstance(item, dict) else str(item) for item in codes]
    _pol_engine = get_default_engine()
    # 【修复 2026-12-04·foxtrot车道】原对命令文本做 c[:200]/总长[:160] 截断后再过策略引擎，
    # deny 规则命中点在截断点之后即整体绕过（如长命令尾部的危险管道）。策略引擎自己负责
    # 性能预算，检查必须看到全文。
    _pol_params = {'cmds': _pol_cmds}
    _ok, _reason, _dec = check_tool_call(
        _pol_engine, 'shell',
        ' | '.join(_pol_cmds), _pol_params, body)
    if not _ok:
        ctx.send_json({'ok': False, 'error': '[能力策略] ' + _reason,
                       'policy': {'action': getattr(_dec, 'action', ''),
                                  'layer': getattr(_dec, 'layer', '')}})
        return
    # 【SSRF 内网/元数据端点闸 2026-12-06 alpha车道·遗留#3 收口】
    # 命令文本中的网络目标过 SSRF 扫描（全文匹配，无截断绕过面——相对旧版
    # _egress.check 的 _cmd[:100] 截断是收紧；出域"内容"敏感扫描仍由 _egress 负责，
    # 分层不重复：本闸管"指哪儿"，egress 管"带出去什么"）。
    for _c in _pol_cmds:
        _ssrf = _ssrf_violation(_c)
        if _ssrf:
            ctx.send_json({'ok': False, 'blocked': True, 'ssrf': True,
                           'error': _ssrf, 'exit_code': -1})
            return

    # 【P2 出域闸门接线】shell 命令可能内嵌 curl/外传地址，命令文本整体过闸门
    for item in codes:
        _cmd = item.get('code', '') if isinstance(item, dict) else str(item)
        _dec, _reason = _egress.check('shell', _cmd[:100], text=_cmd, actor='run_code')
        if _dec == 'block':
            ctx.send_json({'ok': False,
                           'error': '[出域闸门] 命令被拦截: ' + _reason})
            return

    # 【fix2#33 2026-12-04 delta车道】私有密钥面 shell 读防护（审计#33：handle 无
    # 私有目录检测，type/findstr 可直读 private/api_keys.json 把全部密钥倒进上下文）。
    # 密钥只许经掩码配置通道读写；private/记忆 走专用记忆工具不受影响。
    _joined_cmds = ' | '.join(_pol_cmds).lower()
    if 'api_keys' in _joined_cmds:
        ctx.send_json({'ok': False,
                       'error': '[fix2#33] shell 命令涉及 api_keys 密钥库：禁止经 shell 读/复制/外传。'
                                '查看配置走 /api/models/config 掩码接口，写入走专用配置通道。'})
        return
    # 【fix3#33 2026-12-04 echo车道】私有目录全面 shell 读防护（审计#33 残余）：
    # delta 只拦 api_keys；隐私目录下还有桌面确认凭据、snapshot_nonce、白名单等
    # 敏感文件，type/findstr/copy 仍可读出倒进上下文。改 private 路径段整面拦截
    # （fail-closed；误伤含 private 字样文本的代价是一条明确报错，可接受）。
    import re as _re_priv
    if _re_priv.search(r'(?i)private[\\/]', _joined_cmds):
        ctx.send_json({'ok': False,
                       'error': '[fix3#33] shell 命令涉及 private/ 私有目录：禁止经 shell 读/写/删，此拦截不可绕过（含 cd 只路过、引号/转义/大小写变体均无效），请勿重试同类命令。'
                                '合规路径：记忆读写用 project_record 工具；private/db/*.db 用 python 脚本以 sqlite3 只读模式打开（脚本文件放 tmp/ 下，脚本内容里的 private 字符串不触发本拦截）；配置变更走专用配置通道；普通文件读写用 read_file/write_file 工具。'
                                '示例：把含 sqlite3.connect(r"...private/db/x.db") 的 .py 写到 tmp/ 后用本工具执行。'})
        return

    # 【fix4#33 2026-12-07 echo车道·薄弱点#6 收口】私有目录"读入"旁路：脚本内容回读扫描。
    # fix3#33 只拦命令文本含 private 的形态；把 open('private/api_keys.json').read()
    # 写进 tmp/x.py 再执行则命令文本干净、密钥经 stdout 倒进上下文（评审薄弱点#6 点名）。
    # v4 语义：api_keys/穿越/非DB private 读意图（须同现读原语）拒，DB 合规通道放行；
    # 脚本内容里 exec/open 引用的落盘脚本递归跟进（深度2，防 golf 审计探针 B1→B2 中转）。
    # 同步与后台（D6）共用本段，双路覆盖。
    # 【fix5#33 2026-12-07 golf车道·cwd 锚定补丁】此前调用不传 cwd，函数落回本工具进程
    # os.getcwd()（≠项目根）→ 命令里的相对路径脚本（tmp\x.py / tmp/x.py）解析到不存在的
    # 位置 → isfile 落空静默跳过 → 评审#6 点名形态实测全穿透（活标本：绝对路径拦、相对
    # 正/反斜杠放行，审计探针可复现）。修：按本文件上三级推导项目根传入（与 L46 sandbox
    # 路径推导同源模式，不依赖进程启动目录），相对路径锚回项目根。
    _zf_probe_root = _ZF_PROBE_ROOT
    _priv_script_verdict = _private_script_scan(_pol_cmds, cwd=_zf_probe_root)
    if _priv_script_verdict:
        ctx.send_json({'ok': False,
                       'error': '[fix4#33] shell 引用的脚本内容涉及 private/ 私有目录读取，已拦截：'
                                + _priv_script_verdict
                                + '。合规路径：private/db/*.db 用 sqlite3.connect 只读打开；'
                                  '记忆读写用 project_record 工具；密钥查看走 /api/models/config 掩码通道；'
                                  '普通文件读取用 read_file 工具（其对 private/ 有内置守卫）。'})
        return

    # ============================================================
    # 【D6 2026-12-06 alpha车道】background=true → 后台 job（对标 Claude Code
    # run_in_background / OpenAI Responses background 模式）。
    # 位置：全部闸门（allow_shell/能力策略/SSRF/出域/api_keys/private 面）之后——
    # 后台执行与同步执行过同一道围栏，闸门零绕过；仅单命令支持（codes 多段
    # 语义是批量同步，后台化无意义且会放大并发面）。
    # ============================================================
    if body.get('background') and len(codes) == 1:
        cmd = codes[0].get('code', '') if isinstance(codes[0], dict) else str(codes[0])
        # 【D6 安全闸复用】后台分支在同步闸门（策略/SSRF/出域/private 面）之外，
        # 还必须过同步通道的命令分级闸 _classify（黑名单 format/rm 等零绕过）：
        # 与 _run_one_inner 的拦截语义完全一致（blocked 即拒，返回结构同款）。
        _bg_level, _bg_tok = _classify(cmd)
        if _bg_level == 'blocked':
            ctx.send_json({'ok': False, 'blocked': True,
                           'reason': '命令包含危险片段 "%s"，已被安全策略拦截（后台执行同样拦截）' % _bg_tok,
                           'stdout': '', 'stderr': '', 'exit_code': -1})
            return
        try:
            from tools.coding.backend import shell_job as _sj
        except ImportError:
            import shell_job as _sj
        _bg_timeout = codes[0].get('timeout', body.get('timeout')) \
            if isinstance(codes[0], dict) else body.get('timeout')
        try:
            _bg_timeout = _norm_timeout(_bg_timeout)
        except Exception:
            _bg_timeout = 0
        # 超时语义：后台 job 的 timeout=「最长运行时长」→0 表示不限时跑到底
        # （与同步通道 120s 默认不同：后台任务本来就是为长活准备的）。
        meta, err = _sj.spawn(cmd, ctx.project_dir, timeout_s=(_bg_timeout if _bg_timeout != 120 else 0))
        if err:
            ctx.send_json({'ok': False, 'error': '[background] ' + err})
            return
        ctx.send_json({'ok': True, 'background': True, 'job_id': meta['job_id'],
                       'pid': meta['pid'], 'isolation': meta['isolation'],
                       'timeout_s': meta['timeout_s'],
                       'stdout': '[后台任务已启动] job_id=%s pid=%s\n读输出：job_output(job_id="%s")\n等完成：job_wait(job_id="%s")\n终止：job_kill(job_id="%s")' % (
                           meta['job_id'], meta['pid'], meta['job_id'], meta['job_id'], meta['job_id']),
                       'stderr': '', 'exit_code': None})
        return

    if len(codes) == 1:
        cmd = codes[0].get('code', '') if isinstance(codes[0], dict) else str(codes[0])
        # 【升级 2026-12-05·alpha车道】timeout 转正：codes 项级 timeout 优先，
        # body 级 timeout 兜底；None/非法值由 _run_one._norm_timeout 归一为默认 120s。
        _t = codes[0].get('timeout', body.get('timeout')) if isinstance(codes[0], dict) else body.get('timeout')
        r = _run_one(cmd, ctx.project_dir, timeout=_t)
        # 【M1.7 明文密钥出站脱敏】工具结果回模型前，替换已知明文密钥（验收：上下文检索不到明文 Key）
        try:
            import util_key_scrub as _ks
            _any_hits = []
            for _field in ('stdout', 'stderr', 'error'):
                _r2, _hits = _ks.scrub(r.get(_field) or '')
                r[_field] = _r2
                _any_hits += _hits
            if _any_hits:
                r['key_redacted'] = sorted({tail for tail, _c in _any_hits})
        except ImportError as _kse:
            # 脱敏器缺失 = 无法保证结果无明文密钥：丢弃输出（fail-closed），保执行状态
            r['stdout'] = r['stderr'] = ''
            r['key_redact_error'] = '脱敏器缺失，输出已丢弃: ' + str(_kse)[:60]
        r['cwd'] = ctx.project_dir
        ctx.send_json(r)
        return

    results = []
    for item in codes:
        cmd = item.get('code', '') if isinstance(item, dict) else str(item)
        # 【升级 2026-12-05·alpha车道】批量路径：每项独立 timeout（dict 项可带），
        # body 级 timeout 兜底；字符串项无项级 timeout。
        _ti = item.get('timeout', body.get('timeout')) if isinstance(item, dict) else body.get('timeout')
        results.append(_run_one(cmd, ctx.project_dir, timeout=_ti))
    # 【M1.7】同上：多命令结果逐条出站脱敏；脱敏器缺失时丢弃输出（fail-closed）
    try:
        import util_key_scrub as _ks
        for r in results:
            _any_hits = []
            for _field in ('stdout', 'stderr', 'error'):
                _r2, _hits = _ks.scrub(r.get(_field) or '')
                r[_field] = _r2
                _any_hits += _hits
            if _any_hits:
                r['key_redacted'] = sorted({tail for tail, _c in _any_hits})
    except ImportError as _kse:
        for r in results:
            r['stdout'] = r['stderr'] = ''
            r['key_redact_error'] = '脱敏器缺失，输出已丢弃: ' + str(_kse)[:60]
    ctx.send_json({'ok': True, 'multi': True, 'runs': results})
