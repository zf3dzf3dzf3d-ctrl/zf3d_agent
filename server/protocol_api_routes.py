# -*- coding: utf-8 -*-
"""
protocol_api_routes.py — REST API 路由级 schema 声明式注册表（协议面 v2 扩展）
==============================================================================
【alpha 2026-12-06 · 协议与类型安全攻坚 / API 面】

使命：把「路由入参 schema」变成**声明式注册表**，由 routes/dispatcher.py
分发层统一拦截校验——对标 FastAPI/OpenAPI 的"路由即契约"实践：
  1. 单一真源：每条路由的 body schema 用 Pydantic v2 模型声明一次，
     JSON Schema 由 model_json_schema() 导出（与 protocol_schemas 同哲学，
     禁手写第二份防漂移）。本文件不 import 不修改 protocol_schemas.py，
     两文件通过「同一协议版本号读取」保持一致（bravo 席拥有该文件所有权）。
  2. 渐进收编：注册表未覆盖的路由一律放行（旧链行为零变化）；
     已注册路由按 mode 分级——strict=结构强校验（extra=forbid），
     lenient=只保证 body 是 JSON 对象（存量兼容路由用）。
  3. fail-open 边界：本模块任何异常（pydantic 缺失/模型 bug）只打 WARN
     并放行——schema 门是质量增强件，绝不能变成可用性单点。
     （对比：校验失败本身是 fail-closed——400 拒收，错误体带 loc 路径。）
  4. body 单读：入口 _drain_body 已把流读走并缓存在 handler，
     gate 经 handler._read_body() 取缓存（external_router.py 先例），
     绝不裸读 rfile（keep-alive 下会永久阻塞——2026-11-23 实锤事故）。
  5. 防回归：tests/test_protocol_api_routes.py 断言「关键写路由必须在册」，
     新增关键写路由不注册 = 测试红。
"""
import json
import logging
from typing import Any, Dict, List, Optional, Tuple

log = logging.getLogger("zf.protocol.api")

try:
    import pydantic
    from pydantic import BaseModel, ConfigDict, Field, StrictStr, ValidationError
    # 【2026-12-06 alpha 实测】本机 pydantic 必须显式 import type_adapter 子模块，
    # 属性访问 pydantic.type_adapter 会 AttributeError（protocol_schemas.py:59 同款）。
    from pydantic.type_adapter import TypeAdapter

    _HAS_PYDANTIC = True
except ImportError:  # pragma: no cover - 与 protocol_schemas 同款降级路径
    _HAS_PYDANTIC = False

# TypeAdapter 热路径缓存（对齐 protocol_schemas §3：实例化一次，校验 O(1)）
_TA_CACHE: Dict[type, Any] = {}


def _adapter(model_type: type):
    return _TA_CACHE.get(model_type) or _TA_CACHE.setdefault(
        model_type, TypeAdapter(model_type))

# ---------------------------------------------------------------------------
# 1. 路由 body 模型（Pydantic v2；strict=forbid 未知字段，lenient=ignore）
# ---------------------------------------------------------------------------

if _HAS_PYDANTIC:

    class _StrictBody(BaseModel):
        """strict 基类：未知字段拒绝（防拼写错误静默吞参）。"""

        model_config = ConfigDict(extra="forbid")

    class _LenientBody(BaseModel):
        """lenient 基类：只保证已知字段类型，未知字段放行（存量兼容）。"""

        model_config = ConfigDict(extra="ignore")

    class SessionCheckpointSnapshotBody(_StrictBody):
        """POST /api/session-checkpoint/snapshot（domain_session_checkpoint.py:83）。"""

        session_id: StrictStr = Field(min_length=1, max_length=128)
        reason: Optional[StrictStr] = Field(default=None, max_length=80)

    class ModelsRefreshBody(_LenientBody):
        """POST /api/models/refresh（domain_write_ops_post.py:19）。

        confirm 语义由 handler 自判（X-Confirm 头或 body truthy），schema 层
        只做 dict/字段类型约束，不改变确认门行为。
        """

        confirm: Optional[bool] = None

    class EscapeNewBody(_LenientBody):
        """POST /api/escape/new（domain_write_ops_post.py:98）。

        存量语义：body 任意字段转 str 塞进 query——字段开放，
        schema 只保证 body 是 JSON 对象。
        """

        difficulty: Optional[str] = None


# ---------------------------------------------------------------------------
# 2. 声明式注册表：(METHOD, path) -> 条目
# ---------------------------------------------------------------------------

class APIRouteSchema:
    """一条路由的 schema 契约。"""

    __slots__ = ("method", "path", "kind", "mode", "model", "description")

    def __init__(self, method: str, path: str, kind: str,
                 mode: str = "strict", model: Any = None,
                 description: str = ""):
        self.method = method.upper()
        self.path = path
        self.kind = kind
        self.mode = mode  # strict / lenient
        self.model = model
        self.description = description


if _HAS_PYDANTIC:
    API_ROUTE_SCHEMAS: Dict[Tuple[str, str], APIRouteSchema] = {
        ("POST", "/api/session-checkpoint/snapshot"): APIRouteSchema(
            "POST", "/api/session-checkpoint/snapshot",
            kind="session_checkpoint_snapshot", mode="strict",
            model=SessionCheckpointSnapshotBody,
            description="会话检查点快照：session_id 必填，reason 可选<=80字"),
        ("POST", "/api/models/refresh"): APIRouteSchema(
            "POST", "/api/models/refresh",
            kind="models_refresh", mode="lenient",
            model=ModelsRefreshBody,
            description="模型配置同步触发：body 可选 {confirm:bool}"),
        ("POST", "/api/escape/new"): APIRouteSchema(
            "POST", "/api/escape/new",
            kind="escape_new", mode="lenient",
            model=EscapeNewBody,
            description="开新局：body 字段开放（转 query 兼容层），须为 JSON 对象"),
    }
else:  # pragma: no cover - 降级：无 pydantic 时注册表保持空，门全放行
    API_ROUTE_SCHEMAS = {}

# 关键写路由清单：必须在册（防回归审计锚，测试断言用）
REQUIRED_WRITE_ROUTES = [
    ("POST", "/api/session-checkpoint/snapshot"),
]


# ---------------------------------------------------------------------------
# 3. 校验门（dispatcher 接线入口）
# ---------------------------------------------------------------------------

def _extract_errors(e: "ValidationError") -> List[Dict[str, Any]]:
    """Pydantic 错误 → 可 JSON 化的 loc/type/msg 列表（对齐
    protocol_schemas._pyd_errors 形态；input 截断防报错炸弹）。"""
    out = []
    for err in e.errors():
        loc = ".".join(str(x) for x in err.get("loc", ()))
        out.append({
            "loc": loc or "<root>",
            "type": err.get("type", ""),
            "msg": err.get("msg", ""),
            "input": repr(err.get("input"))[:80],
        })
    return out


def _gate_read_body(handler) -> Any:
    """gate 专用 body 读取：只用已缓存的字节（_drain_body 已读过流并缓存于
    handler._cached_raw_body，_body_consumed=True），绝不裸读 rfile——
    keep-alive 下二次读流会永久阻塞（2026-11-23 external_router 实锤事故）。
    返回：dict/ list=已解析 body；None=无 body（CL<=0）；{}=坏 JSON
    （容错对齐 handler._read_body 语义，strict 路由会因缺必填字段被拒）。"""
    try:
        length = int(handler.headers.get('Content-Length', 0) or 0)
    except (TypeError, ValueError, AttributeError):
        length = 0
    if length <= 0:
        return None
    raw = getattr(handler, '_cached_raw_body', None)
    if isinstance(raw, bytes) and getattr(handler, '_body_consumed', False):
        try:
            return json.loads(raw.decode('utf-8', 'ignore'))
        except (ValueError, UnicodeDecodeError):
            return {}
    # 兜底：mixin 的 _read_body()（内部同样走缓存）
    fn = getattr(handler, '_read_body', None)
    if callable(fn):
        try:
            b = fn()
            if isinstance(b, dict):
                return b
        except Exception:
            pass
    return {}


def api_gate(handler, path: str, method: str) -> bool:
    """路由级 schema 门。返回 True=放行（校验通过或不在册），False=已拦截
    （本函数已向客户端发出 400 响应，dispatcher 须立即 return）。

    fail-open 边界：本函数内部任何未预期异常都放行并 WARN——门不能成为
    可用性单点；校验失败（数据问题）则 fail-closed 400。
    """
    if not _HAS_PYDANTIC or not API_ROUTE_SCHEMAS:
        return True  # 降级：无 pydantic 时门全放行（对齐 protocol_schemas 哲学）
    try:
        entry = API_ROUTE_SCHEMAS.get((method.upper(), path))
        if entry is None or entry.model is None:
            return True  # 渐进收编：不在册放行
        body = _gate_read_body(handler)
        # lenient：body 可选（空/None 放行，交由 handler 原语义处理）
        if body in (None, {}) and entry.mode == "lenient":
            return True
        if not isinstance(body, dict):
            _reject(handler, entry, [{"loc": "<root>", "type": "body_not_object",
                                      "msg": "request body must be a JSON object",
                                      "input": repr(body)[:80]}])
            return False
        adapter = _adapter(entry.model)
        try:
            adapter.validate_python(body)
        except ValidationError as e:
            _reject(handler, entry, _extract_errors(e))
            return False
        return True
    except Exception as e:  # fail-open：门自身故障不拦业务
        log.warning("[api-gate] 门内部异常放行 %s %s: %s", method, path, e)
        return True


def _reject(handler, entry: APIRouteSchema, errors: List[Dict[str, Any]]) -> None:
    """校验失败响应：-32602 风格 Invalid params（对齐 SchemaViolation.to_rpc_error
    形态），errors 封顶 20 条防报错炸弹。"""
    try:
        payload = {
            "ok": False,
            "code": -32602,
            "error": "Invalid params for %s" % entry.kind,
            "kind": entry.kind,
            "path": entry.path,
            "detail": errors[:20],
        }
        sender = getattr(handler, "_send_json", None)
        if callable(sender):
            sender(payload, 400)
        else:  # 极端环境（无响应通道）：只留痕，连接交由上层断开
            log.warning("[api-gate] %s 校验失败且无 _send_json 通道: %s",
                        entry.path, errors[:3])
    except Exception as e:
        log.warning("[api-gate] 拒绝响应发送失败 %s: %s", entry.path, e)


# ---------------------------------------------------------------------------
# 4. JSON Schema 导出（单一真源：Pydantic → JSON Schema，禁手写）
# ---------------------------------------------------------------------------

def api_route_json_schemas() -> Dict[str, Any]:
    """{(METHOD path): json_schema}。协议浏览器/导出端点消费。"""
    if not _HAS_PYDANTIC:
        return {}
    out = {}
    for (m, p), entry in API_ROUTE_SCHEMAS.items():
        try:
            sch = _adapter(entry.model).json_schema()
            # 显式声明 dialect（OpenAPI/JSON Schema 导出惯例），供 Lint/表单生成器识别
            sch.setdefault("$schema", "https://json-schema.org/draft/2020-12/schema")
            out["%s %s" % (m, p)] = {
                "kind": entry.kind,
                "mode": entry.mode,
                "description": entry.description,
                "schema": sch,
            }
        except Exception as e:
            log.warning("[api-gate] schema 导出失败 %s %s: %s", m, p, e)
    return out


def api_gate_audit() -> Dict[str, Any]:
    """门状态自检（供 doctor/审计）：注册表规模与关键路由在册情况。"""
    return {
        "enabled": bool(_HAS_PYDANTIC),
        "routes_total": len(API_ROUTE_SCHEMAS),
        "required_missing": [list(r) for r in REQUIRED_WRITE_ROUTES
                             if r not in API_ROUTE_SCHEMAS],
    }
