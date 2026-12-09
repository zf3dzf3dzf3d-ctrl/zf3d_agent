# -*- coding: utf-8 -*-
"""loopback_exempt.py - AppContainer 回环豁免管理器（OS沙箱攻坚 alpha 车道，2026-12-06）。

背景（M1.0 选型）：AppContainer 默认断外网（WFP）；同时默认连 127.0.0.1 回环也收不到——
「network isolation exempts loopback」例外必须显式授权，沙箱子进程才能把出网流量
送给本机 broker（util_egress_broker）。这就是「网络走强制代理」的 Windows 原生通路：
AC 断外网 + 仅放行回环 + 代理 env 强制指向 broker = 所有流量必经闸门，无旁路。

用法（需管理员；非管理员时 CheckNetIsolation 返回非零，本模块如实回报不提权重试）：
    py loopback_exempt.py allow            # 给 ZF.Sandbox.Run 授权回环
    py loopback_exempt.py list             # 列当前全部豁免
    py loopback_exempt.py revoke           # 撤销豁免（收紧）
    py loopback_exempt.py check            # 列表里是否含本容器（grep 容器名）

安全语义：
- allow 只放行「到本机回环」的流量，外网仍被 WFP 拒绝——不等于放开互联网
- 撤销（revoke）后 AC 内进程连 broker 都够不着 = 完全断网（fail-closed 安全侧）
- 宿主进程写 ZF_AC_BROKER_PORT 进沙箱 env（sandbox_ac.ac_env_patch 消费）
"""
import os
import subprocess
import sys

CONTAINER_NAME = os.environ.get('ZF_SANDBOX_AC_NAME', 'ZF.Sandbox.Run')
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000) if os.name == 'nt' else 0


def _checkni(*args):
    """跑 CheckNetIsolation.exe，返回 (rc, combined_output)。永不抛异常。"""
    try:
        r = subprocess.run(['CheckNetIsolation.exe'] + list(args),
                           capture_output=True, timeout=15,
                           creationflags=_NO_WINDOW)
        out = (r.stdout or b'')
        try:
            text = out.decode('utf-8', 'replace')
        except Exception:
            text = str(out)
        return r.returncode, text.strip()
    except Exception as e:
        return -1, repr(e)


def allow(name=CONTAINER_NAME):
    """授权容器回环豁免。返回 (ok, output)。"""
    return _checkni('LoopbackExempt', '-a', '-n=' + name)


def revoke(name=CONTAINER_NAME):
    """撤销容器回环豁免。返回 (ok, output)。"""
    return _checkni('LoopbackExempt', '-d', '-n=' + name)


def list_all():
    """列全部豁免（容器名/SID 列表）。返回 (ok, output)。"""
    return _checkni('LoopbackExempt', '-s')


def is_exempt(name=CONTAINER_NAME):
    """容器名是否在豁免清单里。check 子命令用。"""
    rc, out = list_all()
    if rc != 0:
        return False, out
    return (name in out), out


def status():
    """沙箱设置面板用汇总。永不抛异常。"""
    if os.name != 'nt':
        return {'available': False, 'reason': 'non-windows'}
    ok, out = is_exempt()
    return {'available': True, 'container': CONTAINER_NAME,
            'loopback_exempt': bool(ok), 'raw': out[:400]}


def main():
    op = sys.argv[1] if len(sys.argv) > 1 else 'check'
    if op == 'allow':
        rc, out = allow()
    elif op == 'revoke':
        rc, out = revoke()
    elif op == 'list':
        rc, out = list_all()
    else:
        ok, out = is_exempt()
        rc = 0 if ok else 1
        out = ('EXEMPT: ' + out[:200]) if ok else ('NOT-EXEMPT: ' + out[:200])
    print(out)
    sys.exit(0 if rc == 0 else 1)


if __name__ == '__main__':
    main()
