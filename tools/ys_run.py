# -*- coding: utf-8 -*-
"""从文本文件读取远程 PowerShell 命令并经 i_server_alicloud 下发（用于含特殊字符/被本地关键词闸误拦的长命令）
用法: python tools/ys_run.py <服务器id> <命令文件路径>

【fix3#新-A】2026-12-04 alpha 补三闸（修复复验清单"新引入-新-A"）：
  ①egress 危险模式扫描——命令文本命中远程下载/执行/网络写模式即触发②确认门
  ②桌面真人确认（server/util_desktop_confirm.require_desktop_confirm，弹窗拒绝/超时=不放行）
  ③审计留痕——server/logs/ys_run_audit.log 追加（时间/服务器/命令摘要/三闸结论）
docstring 原自述"绕本地关键词闸"仅指绕【误拦的长命令】场景；黑名单/白名单仍生效（cmd_run 内），本闸不解除。
"""
import os, sys, re, hashlib, importlib.util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDIT_LOG = os.path.join(ROOT, "server", "logs", "ys_run_audit.log")

def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

A = _load("A", os.path.join(ROOT, "tools", "i_server_alicloud.py"))

# ①egress 危险模式（远程下载/执行/网络写/凭据外送；命中即走②真人确认，不静默放行）
_EGRESS_PATTERNS = [
    r"invoke-expression", r"iex\s", r"invoke-command", r"downloadstring",
    r"downloadfile", r"invoke-webrequest", r"iwr\s", r"wget\s", r"curl\s",
    r"start-bitstransfer", r"net\.webclient", r"httpclient",
    r"https?://", r"\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}",
    r"set-executionpolicy", r"bypass\s+-noprofile|-nop\s+-w\s+hidden",
    r"-encodedcommand", r"frombase64string",
]

def egress_scan(cmd):
    low = cmd.lower()
    hits = [p for p in _EGRESS_PATTERNS if re.search(p, low)]
    return hits

def confirm_gate(cmd, hits, sid):
    """②桌面真人确认：有 egress 命中必弹窗；无命中也做轻确认（远端执行本身高危）。"""
    try:
        C = _load("C", os.path.join(ROOT, "server", "util_desktop_confirm.py"))
    except Exception as e:
        print("CONFIRM_MODULE_ERROR: 确认模块加载失败，fail-closed 拒绝执行: %s" % e)
        return False
    if hits:
        msg = ("ys_run 远端命令含 %d 处网络/执行危险模式: %s\n目标服务器: %s\n命令前 200 字: %s"
               % (len(hits), ",".join(hits[:5]), sid, cmd[:200]))
    else:
        msg = ("ys_run 将向远端服务器下发 PowerShell 命令\n目标服务器: %s\n命令前 200 字: %s"
               % (sid, cmd[:200]))
    return bool(C.require_desktop_confirm(msg, endpoint="ys_run"))

def audit(action, sid, cmd, extra=""):
    """③审计留痕（追加，失败不影响主流程——审计尽力而为，闸门不依赖它放行）"""
    try:
        os.makedirs(os.path.dirname(AUDIT_LOG), exist_ok=True)
        h = hashlib.sha256(cmd.encode("utf-8", "ignore")).hexdigest()[:12]
        with open(AUDIT_LOG, "a", encoding="utf-8") as f:
            import time
            f.write("%s | %s | sid=%s | cmd_sha=%s | len=%d | %s | head=%r\n"
                    % (time.strftime("%Y-%m-%d %H:%M:%S"), action, sid, h,
                       len(cmd), extra, cmd[:120]))
    except Exception:
        pass

def main():
    if len(sys.argv) < 3:
        print("用法: python tools/ys_run.py <服务器id> <命令文件路径>")
        sys.exit(1)
    sid, path = sys.argv[1], sys.argv[2]
    with open(path, "r", encoding="utf-8") as f:
        cmd = f.read().strip()
    # ①egress 扫描
    hits = egress_scan(cmd)
    audit("scan", sid, cmd, extra="egress_hits=%s" % (",".join(hits) or "none"))
    # ②桌面真人确认（拒绝/超时=拒绝）
    if not confirm_gate(cmd, hits, sid):
        audit("blocked_confirm", sid, cmd)
        print("BLOCKED_CONFIRM: 桌面确认未通过（拒绝/超时/模块异常），未下发")
        sys.exit(6)
    audit("confirm_ok", sid, cmd)
    ak_id, ak_secret = A.load_ak()
    cid = A.cmd_run(ak_id, ak_secret, sid, cmd)  # 内部仍保留黑名单+白名单双闸
    audit("invoked", sid, cmd, extra="invoke_id=%s" % cid)
    sys.exit(0)

if __name__ == "__main__":
    main()
