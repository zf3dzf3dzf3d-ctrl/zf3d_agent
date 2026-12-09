# -*- coding: utf-8 -*-
"""
plugin_contrib - 扩展点多订阅机制（2026-12-05 插件生态攻坚 bravo）

对标：VS Code contributes.* 声明式贡献点 / IntelliJ extension points——
同一扩展点允许多插件同时贡献，内核按点聚合，消费方按点取用。
现有 provides/resolve 是"单赢家替换"（一处实现），contributions 是
"多点贡献"（一处聚合），两者互补构成完整扩展模型。

设计（声明式，注册面零代码）：
manifest.contributions = { "<point>": [contribution, ...] }
  - point 命名建议 "域.点位"（如 ui.dock-item / agent.system-prompt / tool.pre-call-hook）
  - contribution 结构任意 JSON（由消费方解释），内核只聚合不解释
内核侧：
  - Kernel.__init__：self.contributions = {}（point -> [{plugin, value}]）
  - _enable_locked：插件启用成功后按 manifest 聚合登记
  - _cleanup_registrations：插件停用/失败回滚时按 pid 注销
查询面：
  - contributions(point) -> 该点全部贡献（含 plugin 归属）
  - contribution_points() -> 现有全部点位及贡献计数
PluginContext 侧（需 capabilities 含 contribute）：
  - ctx.contribute(point, value) -> 运行时贡献（动态场景）；contributions 结构校验已含静态路径
权限：新增能力名 "contribute"（L2 级，受 KNOWN_CAPS 白名单管辖）；
静态 manifest.contributions 在 _validate_manifest 校验时同样要求声明了
contribute 或 capabilities 含该点所需的既有能力（保守：静态声明必须含
contribute 能力，与运行时一致）。
"""
import json
import threading

_lock = threading.RLock()

# 运行时贡献能力名（与 plugin_caps.KNOWN_CAPS 联动注册）
CAP_CONTRIBUTE = "contribute"


def register_known_caps():
    """把 contribute 注册进 plugin_caps 能力全集（L2 级）。幂等。"""
    try:
        import plugin_caps
        plugin_caps.KNOWN_CAPS.add(CAP_CONTRIBUTE)
        plugin_caps.TIER_L2.add(CAP_CONTRIBUTE)
    except Exception:
        pass


register_known_caps()


def validate_contributions(m):
    """manifest.contributions 结构校验，返回 errs 列表。
    静态贡献要求插件同时声明 contribute 能力（spec1 capabilities / spec2 requiredCaps）。"""
    errs = []
    contribs = m.get("contributions")
    if contribs is None:
        return errs
    if not isinstance(contribs, dict):
        return ["contributions must be object {point: [values]}"]
    caps_declared = set(m.get("capabilities", [])) | set(m.get("requiredCaps", []))
    if CAP_CONTRIBUTE not in caps_declared:
        errs.append("contributions requires capability 'contribute' in declared caps")
    for point, values in contribs.items():
        if not isinstance(point, str) or not point or "." not in point:
            errs.append("bad contribution point name: %r (expect 'domain.point')" % (point,))
            continue
        if not isinstance(values, list):
            errs.append("contribution %r must be list" % point)
    return errs


class ContributionRegistry:
    """内核侧聚合注册表（point -> [{plugin, value}]）。线程安全。"""

    def __init__(self):
        self._points = {}   # point -> list[{"plugin": pid, "value": v}]
        self._lock = threading.RLock()

    def add_manifest(self, pid, manifest):
        """启用成功后按 manifest.contributions 静态登记。返回登记条数。"""
        contribs = (manifest or {}).get("contributions") or {}
        n = 0
        with self._lock:
            for point, values in contribs.items():
                if not isinstance(values, list):
                    continue
                for v in values:
                    self._points.setdefault(point, []).append({"plugin": pid, "value": v})
                    n += 1
        return n

    def add_runtime(self, pid, point, value):
        """运行时单条贡献（ctx.contribute 用）。"""
        with self._lock:
            self._points.setdefault(point, []).append({"plugin": pid, "value": value})

    def remove_plugin(self, pid):
        """停用/回滚时注销该插件全部贡献。返回移除条数。"""
        n = 0
        with self._lock:
            for point in list(self._points):
                kept = [c for c in self._points[point] if c.get("plugin") != pid]
                n += len(self._points[point]) - len(kept)
                if kept:
                    self._points[point] = kept
                else:
                    self._points.pop(point, None)
        return n

    def get(self, point):
        with self._lock:
            return [dict(c) for c in self._points.get(point, [])]

    def points(self):
        with self._lock:
            return {p: len(v) for p, v in sorted(self._points.items())}
