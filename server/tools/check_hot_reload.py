# -*- coding: utf-8 -*-
"""
check_hot_reload.py — server 热更一致性自检（锐评 P0 bravo#7 销案工具）

要解决的问题（课题池 bravo#7）：server 的 .py 改动提交后 ≠ 运行中的服务器已生效
（py 模块需重启加载；前端 js/css 才是热更）。历史上多次出现「改动已入库、完成消息
声称完成、实际运行进程还是旧代码」的静默分裂（如 v30 duties 无 watchdog 字段）。

原理：对比「运行中服务进程的启动时间」与「运行时代码文件（server/ 与 plugins/ 下的
.py）的 mtime」——晚于进程启动的 py 文件即「提交后未生效」嫌疑，逐个列出，
提醒改完 py 必须重启 server（或确认该文件确实支持热更）后再声称完成。

用法：
  python tools/check_hot_reload.py                 # 自动探测 8630 端口进程，对比实时状态
  python tools/check_hot_reload.py --since "2026-12-02 14:39:29"   # 离线模式：与给定时刻比
  python tools/check_hot_reload.py --root <目录>    # 指定扫描根（默认项目根；供夹具测试）
  python tools/check_hot_reload.py --json          # 机器可读输出
  python tools/check_hot_reload.py --port 8630     # 换端口探测

退出码契约：
  0 = 一致（无运行时 py 晚于进程启动/给定时刻）
  1 = 发现「改了但未生效」嫌疑文件（列出清单）
  2 = 无法探测服务进程（默认模式且端口无监听/探测失败）

接线说明：check_all.bat 以「非阻断」方式挂本工具——运行时陈旧状态不是静态代码缺陷，
提交本身无法修复它，硬阻断只会逼出假重启；价值在于每次护栏跑批时把 ⚠清单 打到
眼前，强制 AI 在完成消息里声明「需重启」（课题池 bravo#7 的原始诉求）。

扫描口径：
  含 server/ 全部 .py（豁免 data/logs/archive/tools/test/tests/scripts/static/
  browser_plugin/策划案/__pycache__ —— 均非运行时加载物）+ 项目根 plugins/ 全部 .py
  （route 插件是运行时加载物）。容差 2 秒（进程 StartTime 与首模块加载存在毫秒级时差）。

纪律说明（2026-12-02 值守轮 bravo）：纯只读扫描，零写操作、零 import server 模块
（天然过 check_layering/check_no_exec/check_bare_except 三护栏）。
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

GRACE_SEC = 2.0
DEFAULT_PORT = 8630
SERVER_EXCLUDE_DIRS = {
    "__pycache__", ".git", "node_modules", "data", "logs", "archive",
    "tools", "test", "tests", "scripts", "static", "browser_plugin",
    "策划案",
}
PLUGINS_EXCLUDE_DIRS = {"__pycache__", ".git", "node_modules", "data", "archive"}


def _out(s):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception as e:
        # 有痕处理（check_bare_except 口径：except 体全 pass 即拦，禁裸吞）
        print("[check_hot_reload] stdout 编码设置失败: %s" % e, file=sys.stderr)
    print(s)


def _decode(b):
    """子进程字节流解码：先 utf-8 后 gbk（中文 Windows 控制台 GBK，项目 python 是 utf-8 locale，
    text=True 会在线程里 UnicodeDecodeError 炸掉读线程——2026-12-02 实测教训）。"""
    if b is None:
        return ""
    for enc in ("utf-8", "gbk"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", errors="replace")


def probe_server_start(port):
    """探测监听 port 的进程启动时间。返回 (start_dt, pid, proc_name) 或 (None, None, err)。"""
    last_err = "探测失败（PowerShell 与 netstat/wmic 均未取到）"
    # 首选 PowerShell：Get-NetTCPConnection → OwningProcess → Get-Process StartTime
    ps = (
        "$c = Get-NetTCPConnection -LocalPort %d -State Listen -ErrorAction SilentlyContinue "
        "| Select-Object -First 1; if ($c) { $p = Get-Process -Id $c.OwningProcess; "
        "Write-Output ('PID=' + $p.Id + ' NAME=' + $p.ProcessName + ' START=' + "
        "$p.StartTime.ToString('yyyy-MM-dd HH:mm:ss')) } else { Write-Output 'NO_LISTEN' }" % port
    )
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True, timeout=30,
        )
        out = _decode(r.stdout)
        m = re.search(
            r"PID=(\d+)\s+NAME=(.*?)\s+START=(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2})",
            out,
        )
        if m:
            pid, name, ts = m.group(1), m.group(2), m.group(3)
            return datetime.datetime.strptime(ts, "%Y-%m-%d %H:%M:%S"), pid, name
        if "NO_LISTEN" in out:
            return None, None, "端口 %d 无监听进程（服务器未启动？）" % port
        last_err = "powershell 输出未匹配: %r" % out[:120]
    except Exception as e:
        last_err = "powershell 探测异常: %s" % e
    # 兜底：netstat 找 PID + wmic 拿创建时间
    try:
        r = subprocess.run(["netstat", "-ano"], capture_output=True, timeout=30)
        pid = None
        for line in _decode(r.stdout).splitlines():
            if (":%d " % port) in line and "LISTENING" in line:
                pid = line.split()[-1]
                break
        if not pid:
            return None, None, "netstat 未见端口 %d 监听" % port
        r2 = subprocess.run(
            ["wmic", "process", "where", "processid=%s" % pid, "get", "creationdate,name",
             "/format:list"],
            capture_output=True, timeout=30,
        )
        wout = _decode(r2.stdout)
        mts = re.search(r"CreationDate=(\d{4})(\d{2})(\d{2})(\d{2})(\d{2})(\d{2})", wout)
        mn = re.search(r"Name=(\S+)", wout)
        if mts:
            ts = "%s-%s-%s %s:%s:%s" % mts.groups()
            return datetime.datetime.strptime(ts, "%Y-%m-%d %H:%M:%S"), pid, (mn.group(1) if mn else "?")
        last_err = "wmic 输出未匹配: %r" % wout[:120]
    except Exception as e:
        last_err = "netstat/wmic 兜底异常: %s" % e
    return None, None, last_err


def collect_runtime_py(root):
    """收集运行时 .py：root/server 下（豁免非运行时目录）+ root/plugins 下全部 .py。"""
    files = []
    server_dir = os.path.join(root, "server")
    for base, excludes in ((server_dir, SERVER_EXCLUDE_DIRS),
                           (os.path.join(root, "plugins"), PLUGINS_EXCLUDE_DIRS)):
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in excludes]
            for f in filenames:
                if f.endswith(".py"):
                    files.append(os.path.join(dirpath, f))
    return sorted(files)


def compare(files, since_dt):
    """返回晚于 since_dt(+容差) 的嫌疑文件清单 [(path, mtime_str, age_sec)]。"""
    stale = []
    floor = since_dt.timestamp() + GRACE_SEC
    for p in files:
        try:
            mt = os.path.getmtime(p)
        except OSError:
            continue  # 文件恰好被删，跳过（有痕：不计入也不吞异常）
        if mt > floor:
            age = mt - since_dt.timestamp()
            stale.append((p, datetime.datetime.fromtimestamp(mt).strftime("%Y-%m-%d %H:%M:%S"), round(age, 1)))
    stale.sort(key=lambda x: -x[2])
    return stale


def main():
    ap = argparse.ArgumentParser(description="server 热更一致性自检")
    ap.add_argument("--since", default=None, help='离线基准时刻 "YYYY-MM-DD HH:MM:SS"（跳过进程探测）')
    ap.add_argument("--root", default=None, help="扫描根目录（默认本项目根）")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--json", action="store_true", help="JSON 输出")
    args = ap.parse_args()

    default_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    root = os.path.abspath(args.root) if args.root else default_root
    files = collect_runtime_py(root)

    if args.since:
        try:
            base_dt = datetime.datetime.strptime(args.since.strip(), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            try:
                base_dt = datetime.datetime.fromisoformat(args.since.strip())
            except ValueError:
                _out("[check_hot_reload] --since 格式应为 \"YYYY-MM-DD HH:MM:SS\"")
                return 2
        mode, start_str, pid = "offline-since", args.since.strip(), None
    else:
        start_dt, pid, name_or_err = probe_server_start(args.port)
        if start_dt is None:
            _out("[check_hot_reload] ⚠ 无法探测服务进程：%s（退出码 2；服务器未启动时属正常）" % name_or_err)
            if args.json:
                _out(json.dumps({"mode": "live", "verdict": "PROBE_FAIL", "detail": name_or_err},
                                ensure_ascii=False))
            return 2
        base_dt = start_dt
        start_str = start_dt.strftime("%Y-%m-%d %H:%M:%S")
        mode = "live(pid=%s,name=%s)" % (pid, name_or_err)

    stale = compare(files, base_dt)
    if args.json:
        _out(json.dumps({
            "mode": mode, "baseline": start_str, "scanned": len(files),
            "stale_count": len(stale),
            "stale": [{"path": os.path.relpath(p, root), "mtime": m, "age_sec": a} for p, m, a in stale],
            "verdict": "NEED_RESTART" if stale else "CONSISTENT",
        }, ensure_ascii=False))
    else:
        _out("[check_hot_reload] 基准=%s（%s）｜扫描运行时 .py %d 个" % (start_str, mode, len(files)))
        if stale:
            _out("[check_hot_reload] ⚠ NEED_RESTART：以下 %d 个运行时 .py 晚于基准被改，运行中的 server 可能仍是旧代码（改 py 需重启生效）：" % len(stale))
            for p, m, a in stale[:30]:
                _out("    %s  (mtime %s，晚 %ss)" % (os.path.relpath(p, root), m, a))
            if len(stale) > 30:
                _out("    …另有 %d 个未列出" % (len(stale) - 30))
            _out("[check_hot_reload] 处置：重启 server 使改动生效，或确认该文件支持热更后声明豁免。")
        else:
            _out("[check_hot_reload] ✓ 一致：无运行时 py 晚于基准，进程代码即磁盘代码。")
    return 1 if stale else 0


if __name__ == "__main__":
    sys.exit(main())
