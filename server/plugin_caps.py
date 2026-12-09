# -*- coding: utf-8 -*-
"""
plugin_caps - 插件能力（capabilities）分级模型与强制闸门（2026-12-05 插件生态攻坚 bravo）

对标：Chrome MV3 permissions 分级授权（required_permissions 安装时授予 /
optional_permissions 运行时用户勾选）+ VS Code contributes 精细化声明。

三件事（森林的门在内核）：
1. validate_caps_manifest(m)  → manifest capabilities 结构校验（挂 kernel._validate_manifest）
   - spec 1：capabilities 必为已知能力名列表（未知名硬拒——防"拼错名静默无效"的纸面授权）
   - spec 2：requiredCaps（启用即授予）+ optionalCaps（运行时用户授权，管理器勾选）
     · optional 不得含 L3 特权能力（plugin.manage）——特权必须 manifest 硬声明，防诱导提权
     · required ∩ optional 必须为空；spec 2 不允许再带旧字段 capabilities
2. resolve_caps(manifest)     → ctx 装载时算出实际授予集 = required ∪ (optional ∩ 用户已授)
   用户授权真源：server/data/plugin_cap_grants.json {"grants": {id: [cap, ...]}}
3. cap_check(pid, cap, caps)  → 每次越闸审计（环缓冲 + jsonl 落盘，审计失败不影响主流程）
   L2+ 能力授予与全部拒绝都记档，越权可追溯。

分级（tier）：
  L1 basic      log.write / event.use           ——低敏感，声明即用
  L2 elevated   tool.register / schedule.every / store.rw / ui.mount / http.route
  L3 privileged plugin.manage                   ——特权，只能 required 硬声明

兼容承诺：存量 46 个 spec 1 manifest 的 capabilities 全部在 KNOWN_CAPS 内
（2026-12-05 全量普查 0 例外，探针 tmp/bravo-plugin-eco/caps_survey.py），
本模块上线路径零破坏。
"""
import collections
import json
import os
import threading
import time
import traceback

_DIR = os.path.dirname(os.path.abspath(__file__))
_GRANTS_PATH = os.path.join(_DIR, "data", "plugin_cap_grants.json")
_AUDIT_PATH = os.path.join(_DIR, "data", "plugin_cap_audit.jsonl")

# 已知能力全集（= kernel_ctx 各面板 _cap 实际执行的硬闸 + 声明性 log.write）
CAP_LOG_WRITE = "log.write"
CAP_EVENT_USE = "event.use"
CAP_TOOL_REGISTER = "tool.register"
CAP_SCHEDULE_EVERY = "schedule.every"
CAP_STORE_RW = "store.rw"
CAP_UI_MOUNT = "ui.mount"
CAP_HTTP_ROUTE = "http.route"
CAP_PLUGIN_MANAGE = "plugin.manage"
# 【2026-12-06 权限模型统一 alpha】+3 纯增量：MCP 面/Hooks 面/签名信任锚管理
CAP_MCP_INVOKE = "mcp.invoke"
CAP_HOOKS_USE = "hooks.use"
CAP_SIGNING_MANAGE = "signing.manage"

KNOWN_CAPS = {CAP_LOG_WRITE, CAP_EVENT_USE, CAP_TOOL_REGISTER, CAP_SCHEDULE_EVERY,
              CAP_STORE_RW, CAP_UI_MOUNT, CAP_HTTP_ROUTE, CAP_PLUGIN_MANAGE,
              CAP_MCP_INVOKE, CAP_HOOKS_USE, CAP_SIGNING_MANAGE}

TIER_L1 = {CAP_LOG_WRITE, CAP_EVENT_USE}
TIER_L2 = {CAP_TOOL_REGISTER, CAP_SCHEDULE_EVERY, CAP_STORE_RW, CAP_UI_MOUNT, CAP_HTTP_ROUTE,
           CAP_MCP_INVOKE, CAP_HOOKS_USE}
TIER_L3 = {CAP_PLUGIN_MANAGE, CAP_SIGNING_MANAGE}

# 危险组合（不拒载，产 risk 提示供管理器展示）
_RISK_COMBOS = [
    ({CAP_PLUGIN_MANAGE, CAP_TOOL_REGISTER},
     "capability-escalation-path: 同时持工具注册与管理面，存在自扩权路径"),
]

_grants_lock = threading.Lock()
_audit_buf = collections.deque(maxlen=200)
_audit_lock = threading.Lock()


def _is_spec2(m):
    return m.get("spec", 1) == 2 or "requiredCaps" in m or "optionalCaps" in m


def validate_caps_manifest(m):
    """manifest capabilities 结构校验，返回 errs 列表（空=通过）。挂 kernel._validate_manifest。"""
    errs = []
    if _is_spec2(m):
        req = m.get("requiredCaps", [])
        opt = m.get("optionalCaps", [])
        if not isinstance(req, list) or not all(isinstance(c, str) for c in req):
            errs.append("requiredCaps must be list of strings")
            req = []
        if not isinstance(opt, list) or not all(isinstance(c, str) for c in opt):
            errs.append("optionalCaps must be list of strings")
            opt = []
        for c in req:
            if c not in KNOWN_CAPS:
                errs.append("unknown capability: %r" % c)
        for c in opt:
            if c not in KNOWN_CAPS:
                errs.append("unknown optional capability: %r" % c)
        overlap = set(req) & set(opt)
        if overlap:
            errs.append("required/optional overlap: %s" % ",".join(sorted(overlap)))
        l3_opt = set(opt) & TIER_L3
        if l3_opt:
            errs.append("privileged caps cannot be optional: %s" % ",".join(sorted(l3_opt)))
        if "capabilities" in m:
            errs.append("spec 2 must not carry legacy 'capabilities' (use requiredCaps/optionalCaps)")
    else:
        caps = m.get("capabilities", [])
        if not isinstance(caps, list):
            errs.append("capabilities must be list")
        else:
            for c in caps:
                if not isinstance(c, str):
                    errs.append("capability must be string: %r" % (c,))
                elif c not in KNOWN_CAPS:
                    errs.append("unknown capability: %r" % c)
    return errs


def risk_flags(m):
    """危险组合探测（管理器展示用，不拒载）。"""
    if _is_spec2(m):
        caps = set(m.get("requiredCaps", [])) | set(m.get("optionalCaps", []))
    else:
        caps = set(m.get("capabilities", []))
    return [why for combo, why in _RISK_COMBOS if combo <= caps]


def _load_grants():
    try:
        with open(_GRANTS_PATH, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        g = d.get("grants", {}) if isinstance(d, dict) else {}
        return g if isinstance(g, dict) else {}
    except Exception:
        return {}


def granted_optional(pid):
    """用户已授予该插件的 optional 能力集（真源 plugin_cap_grants.json）。"""
    with _grants_lock:
        g = _load_grants().get(pid, [])
    return set(g) if isinstance(g, list) else set()


def resolve_caps(manifest):
    """ctx 实际授予集 = required ∪ (optional ∩ granted)。spec 1 全量 = capabilities。"""
    if _is_spec2(manifest):
        req = manifest.get("requiredCaps", [])
        opt = manifest.get("optionalCaps", [])
        granted = granted_optional(manifest.get("id", ""))
        return set(req) | (set(opt) & granted)
    return set(manifest.get("capabilities", []))


def cap_check(pid, cap, caps, manifest=None):
    """ctx._cap 实现：无权 raise PermissionError；L2+ 授予与一切拒绝记审计。
    P2 车道D（2026-12-05 bravo）：manifest 传入时，spec 2 插件请求【未授 optional】
    能力 → PermissionError 附带 pending 提示，并登记待授权清单（待授权面板取用）。"""
    if cap in caps:
        tier = 3 if cap in TIER_L3 else (2 if cap in TIER_L2 else 1)
        if tier >= 2:
            _audit(pid, cap, True, "tier L%d granted" % tier)
        return
    # 纵深防御：调用方传入的授予集可能早于用户授权动作（快照陈旧），
    # 此时以 grants 真源复核一次，已授权即放行（2026-12-05 P2 车道D bravo）
    if manifest is not None and cap in set(manifest.get("optionalCaps", []) or []):
        if cap in granted_optional(pid):
            _audit(pid, cap, True, "tier granted via grants recheck (快照陈旧复核)")
            return
        _pending_add(pid, cap)
        _audit(pid, cap, False, "DENY optional-pending (待用户授权)")
        raise PermissionError(
            "plugin %s optional capability not granted yet: %s "
            "(请在插件面板授权，已登记待授权清单)" % (pid, cap))
    _audit(pid, cap, False, "DENY")
    raise PermissionError("plugin %s lacks capability: %s" % (pid, cap))


def check(pid, cap, caps=None, kernel=None):
    """便捷能力门（契约接口，2026-12-05 插件生态攻坚 bravo/alpha 定稿）：
    bus.call 等外部入口一行接线用。两种用法二选一：
      check(pid, cap, caps=授予集)          ——调用方已有授予集（ctx.caps）
      check(pid, cap, kernel=Kernel实例)    ——由 kernel 解析该插件当前授予集
    无权 raise PermissionError（与 cap_check 同语义，审计同路）。
    """
    if caps is None:
        if kernel is None:
            raise ValueError("check() needs caps= or kernel=")
        info = getattr(kernel, "plugins", {}).get(pid) or {}
        caps = resolve_caps(info.get("manifest") or {})
    cap_check(pid, cap, caps)


def _audit(pid, cap, ok, note, kind="cap"):
    """审计：环缓冲 + jsonl 追加落盘。永不抛异常（审计失败不影响主流程）。
    kind 五分类合流（2026-12-06 权限模型统一 alpha）：cap/mcp/hook/signing/compat 同一审计流。"""
    try:
        rec = {"ts": time.time(), "kind": kind, "plugin": pid, "cap": cap,
               "ok": bool(ok), "note": note}
        with _audit_lock:
            _audit_buf.append(rec)
            os.makedirs(os.path.dirname(_AUDIT_PATH), exist_ok=True)
            with open(_AUDIT_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        traceback.print_exc()


def audit_recent(limit=50, kind=None):
    """查询最近能力审计记录（管理端只读口用）。kind 给定则只回该分类。"""
    with _audit_lock:
        recs = list(_audit_buf)
    if kind:
        recs = [r for r in recs if r.get("kind") == kind]
    return recs[-limit:]


def audit(pid, cap, ok, note, kind="cap"):
    """公共审计口（2026-12-06 alpha）：signing/compat/mcp/hook 等权限模块合流入口。
    走同一环缓冲 + plugin_cap_audit.jsonl，与 cap 审计可统一 audit_recent(kind=) 查询。"""
    _audit(pid, cap, ok, note, kind=kind)


# ====================================================== spec3 五维声明校验（2026-12-06 alpha）
_HOOK_TRIGGERS = ("tool.before", "tool.after", "event.on", "schedule.tick", "session.compact", "session.end")
_EXPOSURES = ("internal", "mcp", "public")


def validate_spec3_manifest(m):
    """spec>=3 五维声明结构校验（resources/exposes/risk/signing）。
    返回 errs 列表（空=过）。规则：声明即承诺、默认拒绝、结构非法硬拒；
    spec1/2 manifest 直接跳过（对未知新字段宽容——bravo 回归计划#2）。
    hooks 声明闸：exposes.hooks 非空必须持 hooks.use 能力（验收标准#8）。"""
    errs = []
    try:
        spec = int(m.get("spec", 1))
    except (TypeError, ValueError):
        return errs
    if spec < 3:
        return errs
    pid = str(m.get("id") or "?")

    res = m.get("resources")
    if res is not None:
        if not isinstance(res, dict):
            errs.append("[%s] resources must be object" % pid)
        else:
            fs = res.get("fs")
            if fs is not None:
                if not isinstance(fs, dict):
                    errs.append("[%s] resources.fs must be object" % pid)
                else:
                    if str(fs.get("mode") or "") not in ("ro", "rw"):
                        errs.append("[%s] resources.fs.mode must be ro|rw" % pid)
                    ps = fs.get("paths")
                    if ps is not None and (not isinstance(ps, list)
                                           or not all(isinstance(x, str) for x in ps)):
                        errs.append("[%s] resources.fs.paths must be list[string]" % pid)
            net = res.get("net")
            if net is not None:
                if not isinstance(net, dict):
                    errs.append("[%s] resources.net must be object" % pid)
                else:
                    hs = net.get("hosts")
                    if hs is not None and (not isinstance(hs, list)
                                           or not all(isinstance(x, str) for x in hs)):
                        errs.append("[%s] resources.net.hosts must be list[string]" % pid)
            hi = res.get("host_introspect")
            if hi is not None and not isinstance(hi, bool):
                errs.append("[%s] resources.host_introspect must be bool" % pid)

    exp = m.get("exposes")
    if exp is not None:
        if not isinstance(exp, dict):
            errs.append("[%s] exposes must be object" % pid)
        else:
            tools = exp.get("tools")
            if tools is not None:
                if not isinstance(tools, list):
                    errs.append("[%s] exposes.tools must be list" % pid)
                else:
                    for t in tools:
                        if not isinstance(t, dict) or not str(t.get("name") or "").strip():
                            errs.append("[%s] exposes.tools[] needs name" % pid)
                        elif str(t.get("exposure") or "internal") not in _EXPOSURES:
                            errs.append("[%s] exposes.tools[].exposure must be internal|mcp|public" % pid)
            routes = exp.get("routes")
            if routes is not None:
                if not isinstance(routes, list) or not all(isinstance(x, str) for x in routes):
                    errs.append("[%s] exposes.routes must be list[string]" % pid)
                else:
                    for r in routes:
                        if not r.startswith("/"):
                            errs.append("[%s] exposes.routes[] must start with '/': %r" % (pid, r))
            hooks = exp.get("hooks")
            if hooks:
                if not isinstance(hooks, list):
                    errs.append("[%s] exposes.hooks must be list" % pid)
                else:
                    declared_caps = set(m.get("capabilities") or []) \
                        | set(m.get("requiredCaps") or []) \
                        | set(m.get("optionalCaps") or [])
                    if "hooks.use" not in declared_caps:
                        errs.append("[%s] exposes.hooks declared but capability hooks.use missing "
                                    "(声明 hooks 必须持 hooks.use)" % pid)
                    for h in hooks:
                        if not isinstance(h, dict) or str(h.get("on") or "") not in _HOOK_TRIGGERS:
                            errs.append("[%s] exposes.hooks[].on must be one of %s"
                                        % (pid, ",".join(_HOOK_TRIGGERS)))

    risk = m.get("risk")
    if risk is not None:
        if not isinstance(risk, dict):
            errs.append("[%s] risk must be object" % pid)
        else:
            if str(risk.get("level") or "") not in ("low", "medium", "high"):
                errs.append("[%s] risk.level must be low|medium|high" % pid)
            flags = risk.get("flags")
            if flags is not None and (not isinstance(flags, list)
                                      or not all(isinstance(x, str) for x in flags)):
                errs.append("[%s] risk.flags must be list[string]" % pid)

    signing = m.get("signing")
    if signing is not None and not isinstance(signing, dict):
        errs.append("[%s] signing must be object" % pid)
    return errs


# ====================================================== P2 车道D：渐进授权（MV3 optional pending）
_PENDING_PATH = os.path.join(_DIR, "data", "plugin_cap_pending.json")
_pending_lock = threading.Lock()


def _load_pending():
    try:
        with open(_PENDING_PATH, "r", encoding="utf-8-sig") as f:
            d = json.load(f)
        return d.get("pending", {}) if isinstance(d, dict) else {}
    except Exception:
        return {}


def _pending_add(pid, cap):
    """登记待授权（幂等）。"""
    try:
        with _pending_lock:
            p = _load_pending()
            lst = p.setdefault(pid, [])
            if cap not in lst:
                lst.append(cap)
            os.makedirs(os.path.dirname(_PENDING_PATH), exist_ok=True)
            with open(_PENDING_PATH, "w", encoding="utf-8") as f:
                json.dump({"pending": p}, f, ensure_ascii=False, indent=1)
    except Exception:
        traceback.print_exc()


def pending_list():
    """待授权清单 {pid: [cap,...]}（管理端展示「该插件想用XX能力，是否授权」）。"""
    with _pending_lock:
        return _load_pending()


def grant(pid, caps, revoke=False):
    """用户授权/撤销（管理端入口）。grant 时自动清 pending。"""
    caps = [str(c) for c in (caps or []) if str(c).strip()]
    with _grants_lock:
        g = _load_grants()
        cur = set(g.get(pid, []) or [])
        if revoke:
            cur -= set(caps)
        else:
            cur |= set(caps)
        g[pid] = sorted(cur)
        os.makedirs(os.path.dirname(_GRANTS_PATH), exist_ok=True)
        with open(_GRANTS_PATH, "w", encoding="utf-8") as f:
            json.dump({"grants": g}, f, ensure_ascii=False, indent=1)
    if not revoke:
        with _pending_lock:
            p = _load_pending()
            if pid in p:
                p[pid] = [c for c in p[pid] if c not in set(caps)]
                if not p[pid]:
                    p.pop(pid, None)
                os.makedirs(os.path.dirname(_PENDING_PATH), exist_ok=True)
                with open(_PENDING_PATH, "w", encoding="utf-8") as f:
                    json.dump({"pending": p}, f, ensure_ascii=False, indent=1)
    _audit(pid, ",".join(caps), not revoke, "user grant/revoke")
    return {"ok": True, "id": pid, "granted": sorted(cur)}
