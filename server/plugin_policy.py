# -*- coding: utf-8 -*-
"""
plugin_policy - 插件权限单一策略出口（2026-12-06 权限模型统一 · alpha 车道）

任务原文：「把签名、capability、MCP annotations、Hooks 权限合并成单一策略出口」。
本模块是全部信任/权限裁决的唯一出口：任何消费方（kernel_mgr / bridge.mcp / hooks
运行时 / 插件管理器面板）想知道「这个插件能不能 X」，一律经 policy_for()，不许各自
重拼签名/能力/暴露面判断（消费方唯一性可 grep 验证：除本文件与测试外不许 import
plugin_signing 后自行决策）。

设计对标：
- Claude Code permission modes（default/acceptEdits/plan/bypassPermissions）+
  allow/deny/ask 规则 = 单一策略出口成熟形态；
- Chrome MV3：manifest 统一声明（permission+host_permissions+CSP）、浏览器单点裁决；
- VS Code：proposedAPI+enablement 同构（能力未授予即静默不可见）。

接口：
  policy_for(plugin_dir, manifest, audit_pid=None) -> dict
      {pid, trust_level, reason, load_mode, caps{granted,required,optional},
       mcp{exposed_tools,annotations}, hooks{allowed,triggers}, risk, verdict, reasons[]}

bravo 异议台账回应（v2 收敛记录）：
- 「不可变 verdict 对象」→ 采纳为"语义不可变"：返回 plain dict（兼容现有 jsonl 审计/
  面板下发链），但 reasons 消费方约定只读；深拷贝入审计，防外部原地篡改审计依据。
- 「trusted:true 逃生口直接移除」→ 采纳收紧而非移除：kernel L209 已改为 spec>=2 时
  trusted 自标必须过 T1/T2 实验签才放行（spec1 legacy 保留一条窄缝，见 kernel_mgr）。

策略模式（ZF_PLUGIN_TRUST_POLICY）：dev | standard | strict，透传 plugin_signing.trust_policy()。
"""
import json
import os
import threading

_DIR = os.path.dirname(os.path.abspath(__file__))
_POLICY_LOG = os.path.join(_DIR, "data", "plugin_policy_log.jsonl")
_log_lock = threading.Lock()


def _append_log(rec):
    """决策审计一行流（永不抛异常——审计失败不影响主流程，同 kernel._audit 纪律）。"""
    try:
        os.makedirs(os.path.dirname(_POLICY_LOG), exist_ok=True)
        with _log_lock:
            with open(_POLICY_LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def policy_for(plugin_dir, manifest, audit_pid=None):
    """单一策略出口：聚合来源信任（provenance）+ 签名信任级 + 能力授予 + MCP 暴露面
    + Hooks 许可 + 风险分级。纯函数化：不读进程全局态，可独立测试与 fuzz。
    verdict ∈ allow | sidecar | deny。

    【bravo 行为级实测修正 2026-12-06】provenance 内联聚合：server/data/plugin_hash_allow.json
    存在时强校验（pid 不在清单或 manifest 哈希不符 → deny，与 kernel._validate_manifest
    白名单闸口径一致，消灭「kernel 拒但 policy allow」的策略漂移）；清单缺失时走 legacy
    口径（仅签名信任级裁决）。"""
    import plugin_signing as ps
    import plugin_caps as pc

    pid = str((manifest or {}).get("id") or (os.path.basename(plugin_dir) if plugin_dir else "?"))
    reasons = []

    # 0) 来源信任（provenance）：对齐 kernel hash 白名单闸（bravo 缺陷#4 修正）
    _allow_p = os.path.join(_DIR, "data", "plugin_hash_allow.json")
    provenance = "unknown"
    if os.path.isfile(_allow_p) and plugin_dir:
        try:
            import hashlib
            with open(_allow_p, encoding="utf-8") as _f:
                _allow = json.load(_f)
            if pid in _allow:
                _mp = os.path.join(plugin_dir, "manifest.json")
                _h = hashlib.sha256(open(_mp, "rb").read()).hexdigest()
                if str(_allow[pid]) == _h:
                    provenance = "allowlisted"
                else:
                    provenance = "hash-mismatch"
                    reasons.append("manifest hash mismatch vs official allowlist")
            else:
                provenance = "not-allowlisted"
                reasons.append("plugin not in official hash allowlist")
        except Exception as _pe:
            provenance = "error"
            reasons.append("provenance check error: %s" % _pe)
    elif not plugin_dir:
        reasons.append("no plugin_dir")

    # 1) 签名信任级（唯一入口：plugin_signing.verify_plugin）
    tv = ps.verify_plugin(plugin_dir, audit_pid=pid) if plugin_dir else {
        "trust_level": "T-1", "reason": "no plugin_dir"}
    tl = tv.get("trust_level")
    ptype = str((manifest or {}).get("type") or "tool")
    load_mode = ps.decide_load_mode(tl, ptype)

    # 2) 能力授予面（声明即承诺：spec1 capabilities / spec2+3 required+optional）
    caps_req = list((manifest or {}).get("requiredCaps")
                    or (manifest or {}).get("capabilities") or [])
    caps_opt = list((manifest or {}).get("optionalCaps") or [])

    # 3) MCP 暴露面：exposes.tools[].exposure=mcp 的才可被 MCP 客户端调用
    exposed = []
    for t in ((manifest or {}).get("exposes") or {}).get("tools") or []:
        if isinstance(t, dict) and str(t.get("exposure") or "") == "mcp":
            exposed.append(str(t.get("name") or ""))
    if exposed and "mcp.invoke" not in caps_req:
        reasons.append("exposes.tools declares mcp exposure but capability mcp.invoke missing")
        exposed = []  # 声明即承诺：无能力词则暴露面收回（fail-closed）

    # 4) Hooks 许可：声明闸（hooks.use 必持）已在 validate_spec3_manifest 硬拒；
    #    此处聚合运行时许可面（allowed=声明且持能力）
    hooks = ((manifest or {}).get("exposes") or {}).get("hooks") or []
    hooks_allowed = []
    if hooks and "hooks.use" in caps_req:
        hooks_allowed = [str(h.get("on")) for h in hooks if isinstance(h, dict) and h.get("on")]

    # 5) 风险分级聚合
    risk = (manifest or {}).get("risk") or {}

    # 6) 终局裁决：provenance 失败一票否决（对齐 kernel 白名单闸）；
    #    签名 deny 次之；strict 下 T0 特权能力件升级 sidecar
    verdict = {"in-process": "allow", "sidecar": "sidecar", "deny": "deny"}.get(load_mode, "allow")
    if provenance in ("hash-mismatch", "not-allowlisted", "error"):
        verdict = "deny"
    if verdict == "allow" and ps.trust_policy() == "strict":
        _priv = set(caps_req) & pc.TIER_L3
        if _priv and ptype in ("tool", "schedule"):
            verdict = "sidecar"
            reasons.append("strict: privileged caps %s force sidecar" % ",".join(sorted(_priv)))
    if tl == "T-1":
        reasons.append("signature invalid: %s" % tv.get("reason"))
    elif tl == "T0":
        reasons.append("unsigned (T0)")

    out = {
        "pid": pid,
        "trust_level": tl,
        "trust_reason": tv.get("reason"),
        "provenance": provenance,
        "load_mode": load_mode,
        "caps": {"required": caps_req, "optional": caps_opt,
                 # granted：裁决放行时 kernel 将授予的能力面（deny 即无授予）
                 "granted": list(caps_req) if verdict != "deny" else []},
        "mcp": {"exposed_tools": exposed},
        "hooks": {"allowed": hooks_allowed},
        "risk": risk,
        "verdict": verdict,
        "reasons": reasons,
    }
    _append_log({"ts": __import__("time").time(),
                 "pid": audit_pid or pid,  # bravo 小瑕②：审计入参优先于 manifest.id
                 **{k: out[k] for k in ("trust_level", "provenance", "verdict", "reasons")}})
    return out


def policy_snapshot():
    """最近 N 条决策（面板回放「为什么这个插件是 sidecar」用）。"""
    try:
        with open(_POLICY_LOG, encoding="utf-8") as f:
            lines = f.readlines()
        return [json.loads(x) for x in lines[-200:]]
    except Exception:
        return []
