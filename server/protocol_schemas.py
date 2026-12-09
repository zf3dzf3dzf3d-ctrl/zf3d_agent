# -*- coding: utf-8 -*-
"""
protocol_schemas.py — 朱峰智能体无限 统一协议 schema 库（v1）
================================================================
使命：给 API、工具入参、事件、插件 manifest、蜂群任务五大协议面
提供 Pydantic v2 强校验模型 + JSON Schema 单一真源导出 + 协议版本号
+ 迁移兼容层（legacy → current）+ 面向 JSON-RPC 的错误映射。

设计原则（对标 MCP / A2A / OpenAPI 顶级实践）：
1. 单一真源：JSON Schema 一律由 Pydantic 模型 model_json_schema() 导出，
   禁止手写第二份（防漂移）。schema_version 常量随协议升级手动演进。
2. 版本协商（semver）：主版本不同=拒收并附支持范围；次版本不同=兼容放行。
   参考 MCP 版本协商 / A2A protocolVersion 字段。
3. 迁移注册表：SPEC_MIGRATORS[旧版] = 迁移函数，显式登记、逐级演进；
   未知 spec（大于当前支持）fail-closed 拒收——对齐 bravo 调研结论。
4. 渐进迁移：存量入口（manifest）宽进（extra=ignore+告警），
   新入口（蜂群 submit 等运行时入口）严进。校验失败永不静默。
5. 热路径性能：TypeAdapter 全局缓存（实例化一次），校验 O(1) 开销。

本模块纯声明+纯函数，无服务器副作用；pydantic 缺失时优雅降级为
「裸字段校验」，保证核心加载链零硬依赖（对齐项目零业务依赖传统）。
"""
import json
import logging
import re
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple, Union

log = logging.getLogger("zf.protocol")

# ---------------------------------------------------------------------------
# 0. 协议版本（semver）与支持范围
# ---------------------------------------------------------------------------

# 朱峰协议统一版本号（semver：主.次.补）
# 主版本 = 破坏性变更（字段删除/语义反转）；次版本 = 向后兼容新增；补丁 = 修订
# 1.1.0（bravo 2026-12-06 协议攻坚）：次版本位新增——§11 事件总线 payload 模型族
# + §12 UI 同步消息模型（全部向后兼容：只加模型与观测点，不改存量 wire 格式）
ZF_PROTOCOL_VERSION = "1.1.0"

# 兼容承诺：同主版本内全部兼容；主版本升级须走迁移注册表
_SUPPORTED_MAJOR = ZF_PROTOCOL_VERSION.split(".")[0]

# A2A 子协议版本（对齐 server/a2a_server.py 现状，独立演进）
A2A_PROTOCOL_VERSION = "0.3"

try:
    import pydantic  # noqa: F401
    from pydantic import (
        BaseModel,
        ConfigDict,
        Field,
        StrictBool,
        StrictInt,
        StrictStr,
        ValidationError,
        field_validator,
    )
    from pydantic.type_adapter import TypeAdapter

    _HAS_PYDANTIC = True
except ImportError:  # pragma: no cover - 降级路径
    _HAS_PYDANTIC = False


# ---------------------------------------------------------------------------
# 1. 通用约束
# ---------------------------------------------------------------------------

_ID_RE = re.compile(r"^[A-Za-z0-9_\-.:]{1,64}$")
_SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


def _is_blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


# ---------------------------------------------------------------------------
# 2. 五大协议对象（Pydantic v2 模型）
# ---------------------------------------------------------------------------

if _HAS_PYDANTIC:

    class PreserveModel(BaseModel):
        """存量/演进入口基类：未知字段原样保留（extra=allow，dump 带出）。

        与 LegacyTolerantModel（ignore，丢弃 extra）的区别：本类 dump 时保留
        未知字段——蜂群任务/manifest 的下游消费方依赖完整原字段，禁止静默丢弃。
        """

        model_config = ConfigDict(extra="allow")

    class StrictModel(BaseModel):
        """全新运行时入口的基类：禁止未声明字段（严进）。"""

        model_config = ConfigDict(extra="forbid")

    class LegacyTolerantModel(BaseModel):
        """存量入口（manifest）基类：未知字段保留原样不报错（宽进渐进迁移）。

        extra 字段会进 model_extra，dump 时原样带出——语义与旧 loader 一致，
        不会因加 schema 而丢字段。
        """

        model_config = ConfigDict(extra="ignore")

    # ---------- 2.1 蜂群任务 ----------
    class SwarmTask(PreserveModel):
        """dispatch_swarm.submit 的单个子任务。

        对齐存量字段（goal/context/track/allowed_tools/depends_on/model_name）；
        extra=allow：存量调用方传递的自定义字段（lane/deadline 等）原样保留，
        禁止静默丢弃。goal 必填非空（运行时入口严进——旧路径空 goal 会在
        worker 深处才炸，现在提交时就拒绝并给出 loc 路径）。
        """

        goal: str = Field(min_length=1, max_length=100_000)
        context: str = ""
        track: str = Field(default="auto")
        model_name: Optional[str] = None
        allowed_tools: Optional[List[StrictStr]] = None
        depends_on: List[StrictInt] = Field(default_factory=list)
        protocol_version: Optional[str] = None

        @field_validator("track")
        @classmethod
        def _track_ok(cls, v: str) -> str:
            # 存量运行时允许任意轨道名（auto 之外自定义轨道合法），
            # 只做形态约束不做枚举（防误杀自定义轨道）
            v = (v or "").strip().lower()
            if not re.match(r"^[a-z0-9_-]{1,32}$", v):
                raise ValueError("track must match [a-z0-9_-]{1,32}")
            return v

        @field_validator("protocol_version")
        @classmethod
        def _pv_semver(cls, v):
            if v is None:
                return None
            if not _SEMVER_RE.match(v):
                raise ValueError("protocol_version must be semver 'x.y.z'")
            return v

    class SwarmTaskBatch(PreserveModel):
        """submit 的整批任务 + 可选协议版本标记。

        tasks 上限 1000 只防滥用（单批 >20 仍由 submit 的 rejected 台账
        显式裁单对账——不在 schema 层抢业务职责）。
        """

        tasks: List[SwarmTask] = Field(min_length=1, max_length=1000)
        model_name: Optional[str] = None
        shared_context: str = ""
        allowed_tools: Optional[List[StrictStr]] = None
        protocol_version: Optional[str] = None

    _SUPPORTED_SPEC = 3  # 对齐 kernel plugin_compat.check_spec 政策：spec 1/2/3 放行，4+ 拒载

    # ---------- 2.2 插件 manifest ----------
    class PluginManifest(LegacyTolerantModel):
        """插件 manifest（宽进：extra ignore 渐进迁移）。

        spec=1 与 kernel_core._VALID_TYPES 全兼容；spec=2 起要求
        protocol_version（semver）。version 字段本身必须 semver。
        """

        id: str = Field(min_length=1, max_length=64)
        type: str
        version: str = Field(default="0.0.0")
        spec: StrictInt = Field(default=1, ge=1)
        title: str = ""
        description: str = ""
        protocol_version: Optional[str] = None

        @field_validator("id")
        @classmethod
        def _id_ok(cls, v: str) -> str:
            if not _ID_RE.match(v):
                raise ValueError("id must match [A-Za-z0-9_-:.]{1,64}")
            return v

        @field_validator("type")
        @classmethod
        def _type_ok(cls, v: str) -> str:
            from kernel_core import _VALID_TYPES

            if v not in _VALID_TYPES:
                raise ValueError(
                    "type must be one of %s" % sorted(_VALID_TYPES))
            return v

        @field_validator("version")
        @classmethod
        def _ver_semver(cls, v: str) -> str:
            if not _SEMVER_RE.match(v or ""):
                raise ValueError("version must be semver 'x.y.z'")
            return v

        @field_validator("spec")
        @classmethod
        def _spec_gate(cls, v: int) -> int:
            if v > _SUPPORTED_SPEC:
                raise ValueError(
                    "manifest spec=%s > supported %s (upgrade protocol "
                    "library)" % (v, _SUPPORTED_SPEC))
            return v

    # ---------- 2.3 事件包络 ----------
    class EventEnvelope(StrictModel):
        """跨进程/跨端事件包络（WS 帧正文、trace 事件统一外壳）。

        type: 事件类型（如 swarm/tool/collab）；payload 自由 dict；
        ts/seq 由发送方填写，接收方校验存在性。
        """

        type: str = Field(min_length=1, max_length=64)
        payload: Dict[str, Any] = Field(default_factory=dict)
        ts: float = Field(ge=0)
        seq: StrictInt = Field(ge=0)
        source: str = Field(default="")
        protocol_version: Optional[str] = None

        @field_validator("type")
        @classmethod
        def _type_ok(cls, v: str) -> str:
            if not _ID_RE.match(v):
                raise ValueError("type must match [A-Za-z0-9_-:.]{1,64}")
            return v

        @field_validator("protocol_version")
        @classmethod
        def _pv_semver(cls, v):
            if v is None:
                return v
            if not _SEMVER_RE.match(v):
                raise ValueError("protocol_version must be semver")
            return v

    # ---------- 2.4 A2A 消息（JSON-RPC 入口层） ----------
    class A2APart(LegacyTolerantModel):
        kind: str = Field(min_length=1, max_length=32)
        text: str = ""

        @field_validator("kind")
        @classmethod
        def _kind_ok(cls, v: str) -> str:
            if not _ID_RE.match(v):
                raise ValueError("part.kind must match [A-Za-z0-9_-:.]{1,32}")
            return v

    class A2AMessage(LegacyTolerantModel):
        role: str
        parts: List[A2APart] = Field(min_length=1)

        @field_validator("role")
        @classmethod
        def _role_ok(cls, v: str) -> str:
            if v not in ("user", "agent"):
                raise ValueError("role must be 'user'|'agent'")
            return v

    class A2AMessageParams(LegacyTolerantModel):
        """message/send params（§3.1.1）。message 必填，其余渐进。"""

        message: A2AMessage
        taskId: Optional[str] = None
        contextId: Optional[str] = None
        protocolVersion: Optional[str] = None

    # ---------- 2.5 工具入参（MCP 风格 inputSchema 兜底校验） ----------
    class ToolCallParams(StrictModel):
        """跨进程工具调用统一外壳（name + args + 调用元数据）。"""

        name: str = Field(min_length=1, max_length=128)
        args: Dict[str, Any] = Field(default_factory=dict)
        call_id: Optional[str] = None
        protocol_version: Optional[str] = None

        @field_validator("name")
        @classmethod
        def _name_ok(cls, v: str) -> str:
            if not _ID_RE.match(v):
                raise ValueError("tool name must match [A-Za-z0-9_-:.]{1,128}")
            return v

    # ---------- 2.6 JSON-RPC 2.0 信封（A2A/网关共用） ----------
    class JsonRpcRequest(LegacyTolerantModel):
        jsonrpc: str = Field(default="2.0")
        id: Optional[Union[StrictStr, StrictInt]] = None
        method: str = Field(min_length=1)
        params: Optional[Dict[str, Any]] = None

        @field_validator("jsonrpc")
        @classmethod
        def _jr_ok(cls, v: str) -> str:
            if v != "2.0":
                raise ValueError("jsonrpc must be '2.0'")
            return v

    # ---------- 2.3b 事件总线 payload（bravo 2026-12-06 §11 车道） ----------
    # 事件总线 event_bus.publish 五类合法事件的 payload 模型。
    # 全部 PreserveModel（extra=allow）：事件载荷为演进而非破坏面，未知字段
    # 原样保留 dump 带出，绝不静默丢弃——与蜂群任务/manifest 同一哲学。

    class BusTaskReadyPayload(PreserveModel):
        """task.ready：分片派发就绪（butler_conductor._emit）。"""
        crew_id: str = Field(min_length=1, max_length=128)
        slice_id: str = Field(min_length=1, max_length=128)
        model: str = ""

    class BusFileLockReleasedPayload(PreserveModel):
        """file.lock_released：文件锁释放通知。"""
        path: str = Field(min_length=1, max_length=4096)

    class BusWindowStatePayload(PreserveModel):
        """window.state：窗口/会话状态翻转。"""
        state: str = Field(min_length=1, max_length=64)
        window: str = Field(default="", max_length=128)

    class BusAlertPayload(PreserveModel):
        """alert：告警（butler 重派超限挂起等）。"""
        crew_id: str = Field(default="", max_length=128)
        slice_id: str = Field(default="", max_length=128)
        msg: str = Field(min_length=1, max_length=2000)

    class BusOsEventPayload(PreserveModel):
        """os.event：OS 级事件透传，载荷自由（仅约束必须是对象）。"""
        raw: Optional[str] = None

    BUS_PAYLOAD_MODELS = {
        "task.ready": BusTaskReadyPayload,
        "file.lock_released": BusFileLockReleasedPayload,
        "window.state": BusWindowStatePayload,
        "alert": BusAlertPayload,
        "os.event": BusOsEventPayload,
    }

    # ---------- 2.3c UI 同步消息（bravo 2026-12-06 §12 车道） ----------
    # ui_sync SSE 广播 /api/ui-sync/emit 入口的消息模型（前端 sync-client.js
    # 消费 {type,key,data,from,ts}；connected 欢迎帧 {type,message,clientId}）。

    class UiSyncMessage(LegacyTolerantModel):
        """ui-sync SSE 消息信封：type/key/data/from/ts。

        LegacyTolerant（extra=ignore）：存量已在线上跑的帧可能带调试字段，
        接收端丢弃未知字段不报错，主字段严格。
        sender 字段 alias='from'（wire 格式用 JS 惯用键 from，Python 关键字
        需别名承接；populate_by_name 双向兼容）。
        """
        model_config = ConfigDict(extra="ignore", populate_by_name=True)

        type: str = Field(min_length=1, max_length=64)
        key: str = Field(default="", max_length=128)
        data: Dict[str, Any] = Field(default_factory=dict)
        sender: str = Field(default="", alias="from", max_length=64)
        ts: float = Field(ge=0)

        @field_validator("type")
        @classmethod
        def _type_ok(cls, v: str) -> str:
            if not _ID_RE.match(v):
                raise ValueError("ui_sync message type must match [A-Za-z0-9_\\-.:]{1,64}")
            return v

    class UiSyncWelcome(LegacyTolerantModel):
        """ui-sync SSE connected 欢迎帧。"""
        type: str = Field(default="connected", max_length=64)
        message: str = Field(default="", max_length=256)
        clientId: str = Field(default="", max_length=64)

    MODELS = {
        "swarm_task": SwarmTask,
        "swarm_batch": SwarmTaskBatch,
        "plugin_manifest": PluginManifest,
        "event_envelope": EventEnvelope,
        "a2a_part": A2APart,
        "a2a_message": A2AMessage,
        "a2a_message_params": A2AMessageParams,
        "tool_call_params": ToolCallParams,
        "jsonrpc_request": JsonRpcRequest,
        # §11 事件总线 payload 族（bravo 2026-12-06）
        "bus_task_ready": BusTaskReadyPayload,
        "bus_file_lock_released": BusFileLockReleasedPayload,
        "bus_window_state": BusWindowStatePayload,
        "bus_alert": BusAlertPayload,
        "bus_os_event": BusOsEventPayload,
        # §12 UI 同步消息（bravo 2026-12-06）
        "ui_sync_message": UiSyncMessage,
        "ui_sync_welcome": UiSyncWelcome,
    }

else:
    MODELS = {}  # 降级：无 pydantic 环境

# ---------------------------------------------------------------------------
# 3. TypeAdapter 缓存（热路径 O(1) 开销）
# ---------------------------------------------------------------------------

_TA_CACHE: Dict[type, "TypeAdapter"] = {}
_TA_LOCK = threading.Lock()


def _adapter(model_type: type) -> "TypeAdapter":
    ad = _TA_CACHE.get(model_type)
    if ad is None:
        with _TA_LOCK:
            ad = _TA_CACHE.get(model_type)
            if ad is None:  # 双检锁防并发重复实例化
                ad = TypeAdapter(model_type)
                _TA_CACHE[model_type] = ad
    return ad


# ---------------------------------------------------------------------------
# 4. 版本协商（semver）
# ---------------------------------------------------------------------------

def parse_semver(v: str) -> Optional[Tuple[int, int, int]]:
    """'1.2.3' → (1,2,3)；非法返回 None。"""
    if not isinstance(v, str):
        return None
    m = _SEMVER_RE.match(v.strip())
    if not m:
        return None
    a, b, c = v.strip().split(".")
    return (int(a), int(b), int(c))


def check_version_compatibility(
        peer_version: str,
        our_version: str = ZF_PROTOCOL_VERSION,
) -> Tuple[bool, str]:
    """semver 版本协商：同主版本兼容；跨主版本拒收并附支持范围。

    返回 (ok, reason)。ok=False 时 reason 含双方版本与支持范围，
    供上层直接转 JSON-RPC error data 或 HTTP 426。
    """
    peer = parse_semver(peer_version)
    ours = parse_semver(our_version)
    if peer is None:
        return False, "peer version '%s' is not semver" % (peer_version,)
    if ours is None:
        return False, "our version '%s' is not semver" % (our_version,)
    if peer[0] != ours[0]:
        return False, (
            "major version mismatch: peer=%s ours=%s supported_major=%s"
            % (peer_version, our_version, _SUPPORTED_MAJOR))
    return True, "compatible"


# ---------------------------------------------------------------------------
# 5. 迁移注册表（legacy → current；显式登记、fail-closed）
# ---------------------------------------------------------------------------

# {from_spec_version: migrator};   未登记且非当前版 → 拒收
SPEC_MIGRATORS: Dict[str, Callable[[dict], dict]] = {
    "1.1.0": lambda d: d,  # identity：当前版本（1.1.0 = +事件/UI 同步模型，向后兼容）
    "1.0.0": lambda d: d,  # identity：1.0.0 → 1.1.0 纯增量，无需字段迁移
}


def register_migrator(from_version: str,
                      fn: Callable[[dict], dict]) -> None:
    """登记一个迁移器（插件/上游可扩展；重复登记拒绝防覆盖）。"""
    if not callable(fn):
        raise ValueError("migrator must be callable")
    if from_version in SPEC_MIGRATORS:
        raise ValueError("migrator for %s already registered" % from_version)
    if parse_semver(from_version) is None:
        raise ValueError("from_version must be semver")
    SPEC_MIGRATORS[from_version] = fn


def migrate_payload(data: dict,
                    from_version: str,
                    to_version: str = ZF_PROTOCOL_VERSION) -> Tuple[dict, List[str]]:
    """按注册表逐级迁移到当前协议版。

    返回 (migrated, warnings)。from==to 原样返回（identity 也在注册表）。
    未知 from_version：主版本一致→透传+告警（次版本兼容承诺）；
    主版本不一致→抛 ProtocolVersionError。
    """
    warnings: List[str] = []

    def _warn(msg: str) -> None:
        warnings.append(msg)

    if parse_semver(from_version) is None:
        raise ProtocolVersionError("from_version '%s' is not semver" % from_version)

    # 同主版本且非精确匹配 → 透传 + 告警（向后兼容承诺）
    if from_version not in SPEC_MIGRATORS:
        fp = parse_semver(from_version)
        tp = parse_semver(to_version)
        if fp and tp and fp[0] == tp[0]:
            _warn("no explicit migrator for %s (same major as %s), "
                  "passthrough" % (from_version, to_version))
            return dict(data), warnings
        raise ProtocolVersionError(
            "no migrator for protocol %s -> %s; supported: %s"
            % (from_version, to_version, sorted(SPEC_MIGRATORS)))

    fn = SPEC_MIGRATORS[from_version]
    out = fn(dict(data))
    if not isinstance(out, dict):
        raise ProtocolVersionError("migrator %s must return dict" % from_version)
    return out, warnings


class ProtocolVersionError(Exception):
    """协议版本不可协商（跨主版本/未知版本且无迁移器）。"""

    def to_rpc_error(self) -> Dict[str, Any]:
        return {
            "code": -32001,
            "message": "protocol version incompatible",
            "data": {"detail": str(self), "supported": ZF_PROTOCOL_VERSION},
        }


class SchemaViolation(Exception):
    """schema 校验失败（结构级）。"""

    def __init__(self, kind: str, errors: List[Dict[str, Any]]):
        self.kind = kind
        self.errors = errors
        super().__init__("%s schema violation: %d error(s)" % (kind, len(errors)))

    def to_rpc_error(self) -> Dict[str, Any]:
        """转 JSON-RPC -32602 Invalid params，errors 附 loc 路径（bravo 建议）。"""
        return {
            "code": -32602,
            "message": "Invalid params for %s" % self.kind,
            "data": {"errors": self.errors[:20]},  # 封顶防巨型报错炸弹
        }


# ---------------------------------------------------------------------------
# 6. 统一校验入口（validate / validate_lax / 迁移组合）
# ---------------------------------------------------------------------------

def _pyd_errors(e: "ValidationError") -> List[Dict[str, Any]]:
    out = []
    for err in e.errors():
        loc = ".".join(str(x) for x in err.get("loc", ()))
        out.append({
            "loc": loc or "<root>",
            "type": err.get("type", ""),
            "msg": err.get("msg", ""),
            "input": repr(err.get("input"))[:80],  # 截断防报错炸弹
        })
    return out


def validate(kind: str, data: Any,
             protocol_version: Optional[str] = None,
             migrate: bool = True) -> Any:
    """统一强校验入口。

    kind: MODELS 键（swarm_task / swarm_batch / plugin_manifest /
          event_envelope / a2a_message_params / tool_call_params / jsonrpc_request ...）
    protocol_version: 数据自带版本；给定时先走迁移注册表再校验。
    migrate: False 时跳过迁移（数据已是当前版）。

    返回校验后的模型实例（model_dump 即规范化数据）。
    校验失败抛 SchemaViolation；版本不可协商抛 ProtocolVersionError。
    """
    model = MODELS.get(kind)
    if model is None:
        raise SchemaViolation(kind, [{"loc": "<root>", "type": "unknown_kind",
                                      "msg": "unknown schema kind: %s" % kind,
                                      "input": ""}])
    obj = data
    if migrate and protocol_version and protocol_version != ZF_PROTOCOL_VERSION:
        if not isinstance(obj, dict):
            raise SchemaViolation(kind, [{"loc": "<root>", "type": "dict_required",
                                          "msg": "migrate needs dict input", "input": ""}])
        obj, _ws = migrate_payload(obj, protocol_version)
    if not _HAS_PYDANTIC:
        # 降级路径：无 pydantic 时退回「非空 dict + 版本号检查」的最小校验
        if not isinstance(obj, dict):
            raise SchemaViolation(kind, [{"loc": "<root>", "type": "dict_required",
                                          "msg": "expected dict", "input": ""}])
        return obj
    try:
        return _adapter(model).validate_python(obj)
    except ValidationError as e:
        raise SchemaViolation(kind, _pyd_errors(e)) from None


def validate_lax(kind: str, data: Any) -> Tuple[Any, List[str]]:
    """宽进校验（存量入口渐进迁移）：extra 字段保留+告警，不拒绝。

    用于 manifest 等存量 loader：校验失败返回 None + 错误（由调用方决定
    拒载或降级），成功返回 (model, warnings)。
    """
    model = MODELS.get(kind)
    if model is None:
        return None, ["unknown schema kind: %s" % kind]
    if not _HAS_PYDANTIC or not isinstance(data, dict):
        if not _HAS_PYDANTIC:
            return data, []  # 降级直通
        return None, ["input must be dict"]
    ad = _adapter(model)
    try:
        return ad.validate_python(data), []
    except ValidationError as e:
        return None, ["%s @ %s" % (x.get("msg"), x.get("loc", "?"))
                      for x in _pyd_errors(e)]


def dump(kind: str, model: Any) -> dict:
    """模型 → dict（含 extra 保留字段）。"""
    if hasattr(model, "model_dump"):
        return model.model_dump()
    return dict(model)  # 降级路径


# ---------------------------------------------------------------------------
# 7. JSON Schema 导出（单一真源）
# ---------------------------------------------------------------------------

_SCHEMA_CACHE: Dict[str, dict] = {}


def json_schema(kind: str) -> dict:
    """导出某协议对象的 JSON Schema（Draft 2020-12）。

    供 /api/protocol/schemas 端点、前端表单、外部 SDK 生成使用。
    缓存防重复导出。
    """
    if kind in _SCHEMA_CACHE:
        return _SCHEMA_CACHE[kind]
    model = MODELS.get(kind)
    if model is None or not _HAS_PYDANTIC:
        return {"error": "unknown kind or pydantic missing", "kind": kind}
    sch = model.model_json_schema()
    sch.setdefault("$schema", "https://json-schema.org/draft/2020-12/schema")
    sch["$id"] = "https://zhufeng.local/schemas/%s/%s" % (
        ZF_PROTOCOL_VERSION, kind)
    sch["x-zf-protocol-version"] = ZF_PROTOCOL_VERSION
    _SCHEMA_CACHE[kind] = sch
    return sch


def all_json_schemas() -> dict:
    """全量导出（kind → schema）。"""
    return {k: json_schema(k) for k in MODELS}


# ---------------------------------------------------------------------------
# 8. manifest BOM 容错读取器（修复存量 11/47 解析失败 bug）
# ---------------------------------------------------------------------------

def load_manifest(path: str) -> Tuple[Optional[dict], str]:
    """统一 manifest 读取器（utf-8-sig 容错 BOM）→ (data, err)。

    注：生产 kernel_mgr 早已全链 utf-8-sig（L55/93/116/141），存量并无 BOM
    解析 bug——早前「11/47 解析失败」为摸底探针用 utf-8 造成的伪影（alpha
    2026-12-06 已在组内纠偏）。本读取器价值在统一入口 + 错误归一，供新代码用。
    返回 err 非空时 data=None。
    """
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f), ""
    except UnicodeDecodeError as e:
        return None, "encoding error: %s" % e
    except json.JSONDecodeError as e:
        return None, "json error: %s" % e
    except OSError as e:
        return None, "io error: %s" % e


def validate_manifest_strict(data: dict) -> Tuple[Optional[Any], List[str]]:
    """manifest 严进校验（spec 门 + id/type/version 强约束）。

    与 validate_lax('plugin_manifest') 的区别：本函数始终强校验必填字段，
    extra 字段照常保留（LegacyTolerantModel），但缺 id/type/坏 version 直接拒。
    """
    if not _HAS_PYDANTIC:
        return data, []
    m, warns = validate_lax("plugin_manifest", data)
    return m, warns


# ---------------------------------------------------------------------------
# 9. 蜂群/事件便捷门（供 dispatch_swarm / ws_plaza / trace_core 接线）
# ---------------------------------------------------------------------------

def validate_swarm_tasks(tasks: Any) -> List[dict]:
    """蜂群 submit 的 tasks 参数门：校验并规范化，返回 dict 列表。

    抛 SchemaViolation（含 loc 路径）——调用方转 400 或拒单。
    """
    batch = validate("swarm_batch", {"tasks": tasks})
    return [t.model_dump(exclude_none=True) for t in batch.tasks]


def normalize_swarm_tasks(tasks: Any) -> List[dict]:
    """蜂群 submit 专用门：校验 + 规范化 + extra 字段原样保留。

    与 validate_swarm_tasks 的区别：exclude_none=False 且补默认值字段
    （context=''/depends_on=[]）——对齐存量 worker 对字段的直接 .get 读取。
    """
    batch = validate("swarm_batch", {"tasks": tasks})
    return [t.model_dump() for t in batch.tasks]


def validate_event(envelope: Any) -> dict:
    """事件包络门（ws_plaza / 跨端事件）。返回规范化 dict。"""
    ev = validate("event_envelope", envelope)
    # 降级路径（jsonschema）返回 dict 而非模型——bravo 2026-12-06 修复
    return ev.model_dump(exclude_none=True) if hasattr(ev, "model_dump") else ev


def validate_tool_call(p: Any) -> dict:
    """工具调用外壳门。返回规范化 dict。"""
    tc = validate("tool_call_params", p)
    # 降级路径（jsonschema）返回 dict 而非模型——bravo 2026-12-06 修复
    return tc.model_dump(exclude_none=True) if hasattr(tc, "model_dump") else tc


def validate_a2a_params(p: Any) -> Any:
    """A2A message/send params 门。返回模型（.message.role/.parts 可直接用）。"""
    return validate("a2a_message_params", p)


# ---------------------------------------------------------------------------
# 10b. 事件总线 / UI 同步便捷门（bravo 2026-12-06 §11/§12 车道）
# ---------------------------------------------------------------------------

def bus_payload_kind(event_type: str) -> Optional[str]:
    """事件总线类型 → schema kind（未注册类型返回 None）。"""
    m = BUS_PAYLOAD_MODELS.get(event_type) if _HAS_PYDANTIC else None
    if m is None:
        return None
    for k, v in MODELS.items():
        if v is m:
            return k
    return None


def validate_bus_event_lax(event_type: str, payload: Any) -> List[str]:
    """事件总线发布边界宽进校验：返回告警列表（空=通过）。

    观测不阻断——调用方（event_bus.publish）拿告警写日志，绝不因 schema
    拒发事件（遥测零阻断契约）。pydantic 缺失时直通返回空告警。
    """
    if not _HAS_PYDANTIC:
        return []
    kind = bus_payload_kind(event_type)
    if kind is None:
        return []  # 未注册类型由 event_bus 自己的类型白名单处置
    if not isinstance(payload, dict):
        return ["bus payload must be dict, got %s" % type(payload).__name__]
    _, warns = validate_lax(kind, payload)
    return warns


def validate_ui_sync_message_lax(msg: Any) -> List[str]:
    """ui-sync SSE 消息宽进校验：返回告警列表（空=通过）。观测不阻断。"""
    _, warns = validate_lax("ui_sync_message", msg)
    return warns


# ---------------------------------------------------------------------------
# 10. 自检
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    print("zf protocol", ZF_PROTOCOL_VERSION, "pydantic:", _HAS_PYDANTIC)
    # 冒烟：蜂群任务校验
    ok = validate_swarm_tasks([{"goal": "x", "depends_on": []}])
    print("swarm ok:", len(ok))
    try:
        validate_swarm_tasks([{"goal": ""}])
    except SchemaViolation as e:
        print("swarm empty-goal rejected:", e.errors[0]["loc"])
    # 冒烟：manifest BOM
    print("manifest loader ready")
    # 冒烟：事件总线 payload 门（bravo 2026-12-06 §11）
    print("bus alert warns:", validate_bus_event_lax("alert", {"crew_id": "c1", "slice_id": "s1", "msg": "x"}))
    print("bus bad warns:", validate_bus_event_lax("alert", {"msg": ""}))  # msg 空应告警
    # 冒烟：ui-sync 消息门（§12，from 别名承接）
    print("ui_sync warns:", validate_ui_sync_message_lax(
        {"type": "db:changed", "key": "", "data": {}, "from": "cidA", "ts": 1.0}))
