#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
a2a_server.py — A2A (Agent2Agent) 协议服务端核心 · 2026-12-06 扩展生态与标准攻坚 bravo 车道

对标真源：A2A Protocol Specification v0.3（Linux Foundation / a2a-protocol.org，2026-12 实查）
设计原则：
  1. 本文件是【纯逻辑核心】：不依赖 http.server，不依赖全局路由状态，
     全部能力以纯函数 + 线程安全任务表暴露，可独立单测（tests/test_a2a.py）。
  2. HTTP 绑定薄壳在 routes/domain_a2a.py（.well-known 卡 + /a2a/rpc JSON-RPC 端点）。
  3. 与 agent_registry 融合：AgentCard 实时取自 get_self_card_public()，
     本地能力（chat/tools/discover_agents）映射为 A2A AgentSkill 声明。
  4. 诚实声明能力：capabilities.streaming=false / pushNotifications=false，
     相关方法按规范返回 -32004 / -32003，绝不假流式。

v0.3 关键对标点（本文件逐条落地）：
  - 发现：GET /.well-known/agent-card.json → AgentCard（§8.2 Agent Discovery）
  - 绑定：JSON-RPC 2.0（§9），方法 message/send · tasks/get · tasks/list ·
          tasks/cancel · tasks/pushNotificationConfig/* · agent/getAuthenticatedExtendedCard
  - 生命周期：TaskState = submitted → working → input-required/auth-required? →
          completed/failed/canceled/rejected（终态不可再迁移）
  - 错误码：-32700/-32600/-32601/-32602（JSON-RPC 标准）+
          -32001 TaskNotFound · -32002 TaskNotCancelable · -32003 PushNotSupported ·
          -32004 UnsupportedOperation · -32005 ContentTooLarge · -32006 InvalidAgentResponse ·
          -32007 ExtendedCardNotConfigured · -32008 FileNotFound（§9.5 A2A 扩展）
"""
import json
import threading
import time
import uuid

# ============================ 协议常量（v0.3） ============================
A2A_PROTOCOL_VERSION = "0.3"
A2A_WELLKNOWN_PATH = "/.well-known/agent-card.json"
A2A_RPC_PATH = "/a2a/rpc"

# TaskState（§4.1.3）
TASK_STATE_SUBMITTED = "submitted"
TASK_STATE_WORKING = "working"
TASK_STATE_INPUT_REQUIRED = "input-required"
TASK_STATE_AUTH_REQUIRED = "auth-required"
TASK_STATE_COMPLETED = "completed"
TASK_STATE_FAILED = "failed"
TASK_STATE_CANCELED = "canceled"
TASK_STATE_REJECTED = "rejected"
TASK_STATE_QUEUED = "queued"

TASK_TERMINAL_STATES = frozenset({
    TASK_STATE_COMPLETED, TASK_STATE_FAILED, TASK_STATE_CANCELED, TASK_STATE_REJECTED,
})

# A2A 扩展错误码（§9.5）
ERR_PARSE_ERROR = -32700
ERR_INVALID_REQUEST = -32600
ERR_METHOD_NOT_FOUND = -32601
ERR_INVALID_PARAMS = -32602
ERR_INTERNAL = -32603
ERR_TASK_NOT_FOUND = -32001
ERR_TASK_NOT_CANCELABLE = -32002
ERR_PUSH_NOT_SUPPORTED = -32003
ERR_UNSUPPORTED_OPERATION = -32004
ERR_CONTENT_TOO_LARGE = -32005
ERR_INVALID_AGENT_RESPONSE = -32006
ERR_EXTENDED_CARD_NOT_CONFIGURED = -32007
ERR_FILE_NOT_FOUND = -32008

# 内存任务表防爆上限：超限优先裁最旧终态任务，仍不够则拒绝新建（fail-closed）
MAX_TASKS = 500
MAX_HISTORY_PER_TASK = 50

_RPC_METHODS = (
    "message/send",
    "message/stream",
    "tasks/get",
    "tasks/list",
    "tasks/cancel",
    "tasks/pushNotificationConfig/set",
    "tasks/pushNotificationConfig/get",
    "tasks/pushNotificationConfig/list",
    "agent/getAuthenticatedExtendedCard",
)


def _now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _new_id(prefix):
    return "%s-%s" % (prefix, uuid.uuid4().hex[:16])


# ============================ AgentCard（§4.4.1） ============================
def build_agent_card(base_url, registry_card=None):
    """产出 A2A v0.3 标准 AgentCard。

    base_url:    对外可达基础 URL（如 http://127.0.0.1:8630），不含尾斜杠。
    registry_card: agent_registry.get_self_card_public() 的卡（可注入以便单测；
                   None 时实时拉取——import 放函数内防测试环境依赖生产配置）。
    """
    if not base_url:
        raise ValueError("base_url required")
    base_url = str(base_url).rstrip("/")
    if registry_card is None:
        try:
            import agent_registry as _ar
            registry_card = _ar.get_self_card_public()
        except Exception:
            registry_card = {}

    name = registry_card.get("name") or "朱峰智能体无限"
    version = str(registry_card.get("version") or "unknown")
    host = registry_card.get("host") or "127.0.0.1"
    api_port = (registry_card.get("ports") or {}).get("api")
    url = base_url or ("http://%s:%s" % (host, api_port))

    caps = registry_card.get("capabilities") or ["chat", "tools", "discover_agents"]
    skills = [{
        "id": "zf-core-chat",
        "name": "对话与工具执行",
        "description": "多轮对话、21+ 工具调用、MCP 外部工具、技能包（SKILL.md）执行",
        "tags": ["chat", "tools", "mcp", "skills"],
    }]
    if "discover_agents" in caps:
        skills.append({
            "id": "zf-agent-discovery",
            "name": "智能体互见与委托",
            "description": "发现局域网内其他智能体（agent_registry）并向其发起 A2A 委托",
            "tags": ["a2a", "discovery", "delegation"],
        })

    return {
        "protocolVersion": A2A_PROTOCOL_VERSION,
        "name": name,
        "description": "朱峰智能体无限 6.3.0 —— 多智能体协作系统（A2A 标准端点）",
        "url": url,
        "preferredTransport": "JSONRPC",
        "version": version,
        "protocolTypes": ["JSONRPC"],
        "capabilities": {
            "streaming": False,           # 诚实声明：v1 不做 SSE 流式（§9.4.2 → -32004）
            "pushNotifications": False,   # 诚实声明：v1 不做推送（→ -32003）
            "extensions": [],
        },
        "defaultInputModes": ["application/json", "text/plain"],
        "defaultOutputModes": ["application/json", "text/plain"],
        "skills": skills,
        "provider": {
            "organization": "朱峰智能体无限",
            "url": base_url,
        },
        "endpoints": {
            "rpc": A2A_RPC_PATH,
            "well_known": A2A_WELLKNOWN_PATH,
            "legacy_agent_json": "/.well-known/agent.json",  # 兼容旧 zf-http 发现
        },
        "securitySchemes": {},
        "securityRequirements": [],
        "supportsAuthenticatedExtendedCard": False,
    }


# ============================ 错误工具 ============================
def rpc_error(code, message, data=None, req_id=None):
    err = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def rpc_result(result, req_id):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


class RpcError(Exception):
    """携带 A2A 标准错误码的异常，由 handle_jsonrpc 捕获转 error 响应。"""

    def __init__(self, code, message, data=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


# ============================ 任务表（线程安全） ============================
class A2ATaskStore:
    """内存任务表。生产语义：任务即时处理（同轮 completed），
    但保留完整生命周期状态机与查询/取消能力，任务可被外部处理器置为
    working/input-required 等中间态（为未来异步执行器预留）。"""

    def __init__(self, max_tasks=MAX_TASKS):
        self._lock = threading.Lock()
        self._tasks = {}          # task_id -> task dict
        self._order = []          # task_id 按创建顺序（裁剪用）
        self._max = max_tasks

    # ---- 内部 ----
    def _trim_locked(self):
        while len(self._order) > self._max:
            victim = None
            for tid in self._order:               # 最旧优先
                t = self._tasks.get(tid)
                if t and t["status"]["state"] in TASK_TERMINAL_STATES:
                    victim = tid
                    break
            if victim is None:                    # 全是非终态：裁最旧（fail-closed 前的兜底）
                victim = self._order[0]
            self._order.remove(victim)
            self._tasks.pop(victim, None)

    @staticmethod
    def _public_task(t):
        return {
            "id": t["id"],
            "contextId": t["contextId"],
            "status": dict(t["status"]),
            "history": list(t["history"]),
            "artifacts": list(t["artifacts"]),
            "metadata": dict(t.get("metadata") or {}),
        }

    # ---- 对外 ----
    def create(self, message, context_id=None, task_id=None, state=TASK_STATE_WORKING):
        """由入站 message 新建任务。message: {role, parts, ...}（已校验）。"""
        with self._lock:
            if len(self._order) >= self._max:
                self._trim_locked()
                if len(self._order) >= self._max:
                    raise RpcError(ERR_CONTENT_TOO_LARGE,
                                   "Task store is full; retry later", data={"maxTasks": self._max})
            tid = task_id or _new_id("task")
            if tid in self._tasks:
                raise RpcError(ERR_INVALID_PARAMS, "taskId already exists", data={"taskId": tid})
            ctx = context_id or _new_id("ctx")
            t = {
                "id": tid,
                "contextId": ctx,
                "status": {"state": state, "timestamp": _now_iso()},
                "history": [dict(message)],
                "artifacts": [],
                "metadata": {},
                "_created_ms": int(time.time() * 1000),
            }
            self._tasks[tid] = t
            self._order.append(tid)
            return self._public_task(t)

    def append_message(self, task_id, message):
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                raise RpcError(ERR_TASK_NOT_FOUND, "Task not found", data={"taskId": task_id})
            t["history"].append(dict(message))
            del t["history"][:-MAX_HISTORY_PER_TASK]
            return self._public_task(t)

    def set_state(self, task_id, state, message=None):
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                raise RpcError(ERR_TASK_NOT_FOUND, "Task not found", data={"taskId": task_id})
            cur = t["status"]["state"]
            if cur in TASK_TERMINAL_STATES:
                raise RpcError(ERR_TASK_NOT_CANCELABLE,
                               "Task is in terminal state %s; cannot transition to %s" % (cur, state),
                               data={"taskId": task_id, "state": cur})
            entry = {"state": state, "timestamp": _now_iso()}
            if message is not None:
                entry["message"] = message
            t["status"] = entry
            return self._public_task(t)

    def complete(self, task_id, artifacts=None, reply_message=None):
        """working → completed + 落 artifact（本系统同轮处理模式的收口）。"""
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                raise RpcError(ERR_TASK_NOT_FOUND, "Task not found", data={"taskId": task_id})
            cur = t["status"]["state"]
            if cur in TASK_TERMINAL_STATES:
                raise RpcError(ERR_TASK_NOT_CANCELABLE,
                               "Task already terminal: %s" % cur, data={"taskId": task_id})
            if reply_message is not None:
                t["history"].append(dict(reply_message))
                del t["history"][:-MAX_HISTORY_PER_TASK]
            if artifacts:
                t["artifacts"].extend(artifacts)
            t["status"] = {"state": TASK_STATE_COMPLETED, "timestamp": _now_iso()}
            return self._public_task(t)

    def get(self, task_id):
        with self._lock:
            t = self._tasks.get(task_id)
            return self._public_task(t) if t else None

    def list(self, limit=50, page_token=None, context_id=None):
        """分页列举（按创建时间倒序）。page_token 为上一页最后一个 task_id。"""
        with self._lock:
            ids = list(reversed(self._order))     # 新→旧
            if page_token:
                try:
                    start = ids.index(page_token) + 1
                except ValueError:
                    start = 0
                ids = ids[start:]
            if context_id:
                ids = [tid for tid in ids if self._tasks[tid]["contextId"] == context_id]
            page = ids[:max(1, min(int(limit or 50), 200))]
            tasks = [self._public_task(self._tasks[tid]) for tid in page]
            # pageToken 语义=「从该 id 之后继续」→ 应发本页最后一个 id（修于 2026-12-06：
            # 原实现误发页后第一个 id，导致下一页跳过一条）
            next_token = page[-1] if page and len(ids) > len(page) else None
            return {"tasks": tasks, "nextPageToken": next_token, "total": len(self._order)}

    def cancel(self, task_id):
        with self._lock:
            t = self._tasks.get(task_id)
            if not t:
                raise RpcError(ERR_TASK_NOT_FOUND, "Task not found", data={"taskId": task_id})
            cur = t["status"]["state"]
            if cur in TASK_TERMINAL_STATES:
                raise RpcError(ERR_TASK_NOT_CANCELABLE,
                               "Task already terminal: %s" % cur,
                               data={"taskId": task_id, "state": cur})
            t["status"] = {"state": TASK_STATE_CANCELED, "timestamp": _now_iso()}
            return self._public_task(t)

    def size(self):
        with self._lock:
            return len(self._order)


# ============================ 入站消息处理器 ============================
def _default_inbound_handler(message, task):
    """默认同轮处理器：把入站文本包装为回复 artifact（echo 语义）。

    生产可替换：domain_a2a.py 允许注入自定义 handler（未来接循环引擎）。
    返回 (artifacts, reply_message)。
    """
    parts = message.get("parts") or []
    texts = []
    for p in parts:
        if isinstance(p, dict) and p.get("kind") == "text" and p.get("text"):
            texts.append(str(p["text"]))
    preview = (texts[0][:100] + ("…" if len(texts[0]) > 100 else "")) if texts else ""
    reply = ("[A2A %s] 已收到 %d 个部件（%d 字文本）。本端点为朱峰智能体无限 "
             "A2A v%s 标准入口，任务 %s 已按同轮模式完成。入站预览：%s" % (
                 _now_iso(), len(parts), sum(len(t) for t in texts),
                 A2A_PROTOCOL_VERSION, task["id"], preview or "（无文本部件）"))
    artifacts = [{
        "artifactId": _new_id("art"),
        "taskId": task["id"],
        "parts": [{"kind": "text", "text": reply}],
    }]
    reply_message = {"role": "agent", "parts": [{"kind": "text", "text": reply}]}
    return artifacts, reply_message


def validate_message_params(params):
    """§3.1.1 message/send params 校验（protocol_schemas 统一 schema 门）。

    结构级校验交给 Pydantic 模型（A2AMessageParams），失败转 RpcError
    -32602 并附 loc 路径；保持返回原 msg dict（下游 msg.get("taskId") 等
    非声明字段兼容）。pydantic 缺失时回退旧手工校验（零硬依赖）。
    """
    try:
        import protocol_schemas as _ps
    except ImportError:
        _ps = None
    if _ps is not None and _ps._HAS_PYDANTIC:
        try:
            _ps.validate("a2a_message_params", params)
            return (params or {}).get("message") or {}
        except _ps.SchemaViolation as e:
            raise RpcError(ERR_INVALID_PARAMS, "params.schema: %s" %
                           "; ".join("%s@%s: %s" % (x.get("type"), x.get("loc"),
                                                    x.get("msg"))
                                     for x in e.errors[:5]))
    # 降级路径：旧手工校验（无 pydantic 环境）
    if not isinstance(params, dict):
        raise RpcError(ERR_INVALID_PARAMS, "params must be an object")
    msg = params.get("message")
    if not isinstance(msg, dict):
        raise RpcError(ERR_INVALID_PARAMS, "params.message is required")
    role = msg.get("role")
    if role not in ("user", "agent"):
        raise RpcError(ERR_INVALID_PARAMS, "params.message.role must be 'user'|'agent'")
    parts = msg.get("parts")
    if not isinstance(parts, list) or not parts:
        raise RpcError(ERR_INVALID_PARAMS, "params.message.parts must be a non-empty array")
    for p in parts:
        if not isinstance(p, dict) or not p.get("kind"):
            raise RpcError(ERR_INVALID_PARAMS, "each part must be an object with 'kind'")
    return msg


def _strip_private(task):
    return {k: v for k, v in task.items() if not k.startswith("_")}


class A2AService:
    """A2A JSON-RPC 方法集。task_store / inbound_handler 可注入（单测友好）。

    METHODS 表存的是普通函数（类体内引用即普通 function），分发时按
    fn(service, params, req_id) 调用——避免绑定方法的 self 重复传参歧义。
    """

    def __init__(self, task_store=None, inbound_handler=None):
        self.store = task_store or A2ATaskStore()
        self.inbound_handler = inbound_handler or _default_inbound_handler

    # ---- 方法实现（签名统一 (service, params, req_id) → result dict） ----
    def m_message_send(self, params, req_id):
        msg = validate_message_params(params)
        task_id = params.get("taskId") or msg.get("taskId")
        ctx_id = params.get("contextId") or msg.get("contextId")
        if task_id:
            task = self.store.get(task_id)
            if not task:
                raise RpcError(ERR_TASK_NOT_FOUND, "Task not found", data={"taskId": task_id})
            if task["status"]["state"] in TASK_TERMINAL_STATES:
                # 终态任务续聊：开新任务但保留 contextId（§6.3 多轮上下文惯例）
                task = self.store.create(msg, context_id=task["contextId"])
            else:
                task = self.store.append_message(task_id, msg)
        else:
            task = self.store.create(msg, context_id=ctx_id)
        artifacts, reply = self.inbound_handler(msg, task)
        done = self.store.complete(task["id"], artifacts=artifacts, reply_message=reply)
        return {"task": _strip_private(done)}

    def m_message_stream(self, params, req_id):
        raise RpcError(ERR_UNSUPPORTED_OPERATION,
                       "Streaming is not supported by this agent (capabilities.streaming=false)")

    def m_tasks_get(self, params, req_id):
        tid = (params or {}).get("id")
        if not tid:
            raise RpcError(ERR_INVALID_PARAMS, "params.id is required")
        t = self.store.get(tid)
        if not t:
            raise RpcError(ERR_TASK_NOT_FOUND, "Task not found", data={"taskId": tid})
        return _strip_private(t)

    def m_tasks_list(self, params, req_id):
        p = params or {}
        return self.store.list(limit=p.get("limit"), page_token=p.get("pageToken"),
                               context_id=p.get("contextId"))

    def m_tasks_cancel(self, params, req_id):
        tid = (params or {}).get("id")
        if not tid:
            raise RpcError(ERR_INVALID_PARAMS, "params.id is required")
        return _strip_private(self.store.cancel(tid))

    def m_push_set(self, params, req_id):
        raise RpcError(ERR_PUSH_NOT_SUPPORTED,
                       "Push notifications are not supported (capabilities.pushNotifications=false)")

    def m_push_get_impl(self, params, req_id):
        raise RpcError(ERR_PUSH_NOT_SUPPORTED, "Push notifications are not supported")

    def m_push_list(self, params, req_id):
        raise RpcError(ERR_PUSH_NOT_SUPPORTED, "Push notifications are not supported")

    def m_extended_card(self, params, req_id):
        raise RpcError(ERR_EXTENDED_CARD_NOT_CONFIGURED,
                       "Authenticated extended AgentCard is not configured on this agent")

    def METHODS(self):
        """返回方法分发表（每次调用构建，函数均未绑定，统一 fn(service, params, req_id)）。"""
        return {
            "message/send": self.m_message_send,
            "message/stream": self.m_message_stream,
            "tasks/get": self.m_tasks_get,
            "tasks/list": self.m_tasks_list,
            "tasks/cancel": self.m_tasks_cancel,
            "tasks/pushNotificationConfig/set": self.m_push_set,
            "tasks/pushNotificationConfig/get": self.m_push_get_impl,
            "tasks/pushNotificationConfig/list": self.m_push_list,
            "agent/getAuthenticatedExtendedCard": self.m_extended_card,
        }


# ============================ JSON-RPC 2.0 入口（§9.3） ============================
def handle_jsonrpc(body_bytes, service, max_body=2 * 1024 * 1024):
    """解析 JSON-RPC 2.0 请求体并分发。返回 (http_status, response_dict)。

    协议层错误（parse/invalid request）无法取 id → 按 §9 惯例返回 null id。
    A2A over HTTP：协议内错误一律 HTTP 200 + error body（应用层语义）。
    """
    try:
        if len(body_bytes) > max_body:
            return 413, rpc_error(ERR_CONTENT_TOO_LARGE, "Request body too large",
                                  data={"maxBytes": max_body})
        req = json.loads(body_bytes.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return 200, rpc_error(ERR_PARSE_ERROR, "Invalid JSON payload")

    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
        return 200, rpc_error(ERR_INVALID_REQUEST,
                              "Request must be JSON-RPC 2.0 object with string method",
                              req_id=req.get("id") if isinstance(req, dict) else None)
    req_id = req.get("id")
    # 【协议统一 schema 2026-12-06 alpha】JSON-RPC 2.0 §4.1 id 类型闸：
    # id MUST 为 string/number/null；对象/数组/浮点/布尔一律 -32600 Invalid Request
    # （bravo 对抗基线靶②：坏 id 原样回显会让客户端无法配对响应）。
    if req_id is not None and (
            isinstance(req_id, bool) or isinstance(req_id, float)
            or not isinstance(req_id, (str, int))):
        return 200, rpc_error(ERR_INVALID_REQUEST,
                              "Request id must be string, number or null",
                              req_id=None)
    method = req["method"]
    params = req.get("params")
    # 【协议统一 schema 2026-12-06 alpha·bravo对抗靶④】params 容器闸（JSON-RPC 2.0 §4.2）：
    # params 若存在必须是 object（命名参数）；list/str/数字一律 -32602——
    # 防止漏进 handler 后 AttributeError 被兜底吞成 -32603（内部错误语义污染）。
    if params is not None and not isinstance(params, dict):
        return 200, rpc_error(ERR_INVALID_PARAMS, "params must be an object",
                              req_id=req_id)
    params = params or {}

    fn = service.METHODS().get(method)
    if fn is None or method not in _RPC_METHODS:
        return 200, rpc_error(ERR_METHOD_NOT_FOUND, "Method not found: %s" % method, req_id=req_id)
    try:
        result = fn(params, req_id)  # METHODS() 返回绑定方法：self 已绑定，签名 (params, req_id)
        if req_id is None:
            return 200, None  # 【bravo对抗靶③补】notification 成功亦不回响应（JSON-RPC 2.0 notification 语义）
        return 200, rpc_result(result, req_id)
    except RpcError as e:
        return 200, rpc_error(e.code, e.message, data=e.data, req_id=req_id)
    except Exception as e:
        # 【协议统一 schema 2026-12-06 alpha】schema/版本异常 → 协议级错误码，
        # 不落 -32603（客户端可据 loc 路径重试；-32603 保留给真内部故障）。
        # 请求 notification 语义（§A.2 试用期）：无 id 的请求出协议错误时不回响应体。
        try:
            import protocol_schemas as _ps
            if isinstance(e, _ps.SchemaViolation):
                err = e.to_rpc_error()
                if req_id is None:
                    return 200, None  # notification 无 id：不回响应（JSON-RPC 2.0 notification 语义）
                return 200, rpc_error(err["code"], err["message"], data=err["data"], req_id=req_id)
            if isinstance(e, _ps.ProtocolVersionError):
                err = e.to_rpc_error()
                if req_id is None:
                    return 200, None
                return 200, rpc_error(err["code"], err["message"], data=err["data"], req_id=req_id)
        except ImportError:
            pass
        # 兜底：内部错误不外泄堆栈
        return 200, rpc_error(ERR_INTERNAL, "Internal error: %s" % type(e).__name__,
                              data={"detail": str(e)[:200]}, req_id=req_id)
