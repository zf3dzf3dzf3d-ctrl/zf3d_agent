# -*- coding: utf-8 -*-
"""
plugin_compat - 插件版本兼容门（2026-12-06 插件权限模型攻坚 alpha 车道）

对标：VS Code engines（semver 范围 + engineStrict）/ npm semver 简集。
设计真源：public/项目记录/插件MCP-Hooks统一权限模型设计-2026-12-06.md §4

取代 kernel_mgr._check_version（旧实现仅支持 ">=x.y.z" 前缀，且解析异常时
except: return True 静默放行——fail-open 安全洞，本模块统一改 fail-closed）。

范围语法（纯标准库，零依赖）：
  比较子：">=a.b.c" ">a.b.c" "<=a.b.c" "<a.b.c" "=a.b.c"（精确）"a.b.c"（裸=精确）
  组合：  "||" = OR（任一满足即过）；空格 = AND（全部满足才过）
  例：">=6.0.0 <6.3.0"（AND 区间）/ ">=6.3.0 || <5.0.0"（OR）

spec 阶梯：
  spec 1/2/3 → 兼容装载（spec 3 新字段缺失=默认拒绝语义，见 plugin_caps.validate_spec3_manifest）
  spec 4+    → 拒载（内核过旧），错误信息明示
"""
import re

_VER_RE = re.compile(r"^\d+(\.\d+){0,2}$")
SUPPORTED_SPECS = (1, 2, 3)


def parse_version(s):
    """'6.3.0' / '6.2' / '6' → (6,2,0)。非法 → ValueError。"""
    s = str(s or '').strip()
    if not _VER_RE.match(s):
        raise ValueError("bad version: %r" % s)
    parts = tuple(int(x) for x in s.split("."))
    while len(parts) < 3:
        parts += (0,)
    return parts


def _one(ver, term):
    """单个比较子判定。解析失败向上抛 ValueError（调用方 fail-closed）。"""
    term = term.strip()
    if term.startswith(">="):
        return ver >= parse_version(term[2:])
    if term.startswith("<="):
        return ver <= parse_version(term[2:])
    if term.startswith(">"):
        return ver > parse_version(term[1:])
    if term.startswith("<"):
        return ver < parse_version(term[1:])
    if term.startswith("="):
        return ver == parse_version(term[1:])
    return ver == parse_version(term)


def _and_group(ver, group):
    terms = [t for t in group.split() if t]
    if not terms:
        raise ValueError("empty AND group")
    return all(_one(ver, t) for t in terms)


def satisfies(version, expr):
    """(6,2,0) 满足范围表达式吗。空表达式=True（无门槛）。"""
    expr = str(expr or '').strip()
    if not expr:
        return True
    ver = version if isinstance(version, tuple) else parse_version(version)
    for or_group in expr.split("||"):
        if _and_group(ver, or_group):
            return True
    return False


def check_zfversion(kernel_version, zf_range):
    """内核版本满足插件 zfVersion 要求吗。返回 (ok, detail)。
    fail-closed：范围非法（拼错/空段）→ (False, 原因)，不再像旧实现静默放行。"""
    zf = str(zf_range or '').strip()
    if not zf:
        return (True, "")
    try:
        kv = parse_version(kernel_version)
        ok = satisfies(kv, zf)
        return (ok, "" if ok else "kernel %s not in range %r" %
                (".".join(map(str, kv)), zf))
    except ValueError as e:
        return (False, "bad zfVersion range %r: %s (fail-closed)" % (zf_range, e))


def check_spec(spec):
    """spec 阶梯门。返回 (ok, detail)。spec 缺省按 1（存量兼容）。"""
    if spec is None:
        return (True, "")
    try:
        s = int(spec)
    except (TypeError, ValueError):
        return (False, "bad spec: %r" % (spec,))
    if s in SUPPORTED_SPECS:
        return (True, "")
    if s < 1:
        return (False, "bad spec: %r" % (spec,))
    return (False, "unsupported spec: %d (kernel supports spec %s, kernel too old — please upgrade)"
            % (s, "/".join(map(str, SUPPORTED_SPECS))))
