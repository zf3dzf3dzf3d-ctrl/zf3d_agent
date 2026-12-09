# -*- coding: utf-8 -*-
"""P1 统一协议网关：call_upstream(ctx, payload, policy=None) 单入口。

- ctx:    {'target_url', 'headers', 'model_cfg', 'api_key', '_prev_response_id', ...}
- payload: OpenAI Chat Completions 形态请求体
- policy: 可选按调用覆盖 {'protocol': 'auto|chat|responses|anthropic',
                          'ctx_mode': 'full|truncate|minimal|mega|auto'}
          不传则回落 get_protocol_policy() 全局配置（兼容两参旧签名）。
- 返回 OpenAI CC 形态归一化响应（含 _reasoning_hint / _response_id 私有字段）。

引擎调用方（agent_loop / mega_task / mixin 线路）统一收敛到本入口，
通过 policy 参数实现按调用灰度切换，不再全局硬编码。

【P0#63 修复 2026-12-04（echo 车道，审计 #63）】
旧实现：全进程 _PERCALL_LOCK 包住整个 _dp.call_upstream（内含 120~300s 上游 HTTP），
所有上游 LLM 调用被强制串行——蜂群「并发」完全失效，一个慢请求卡死全部智能体。
新实现：per-call 覆盖存于 dual_protocol 的 threading.local（每线程独立），
同线程 set→调用→finally 恢复严格配对，跨线程零争用；_PERCALL_LOCK 彻底移除，
上游调用恢复完全并发。锁审计：本文件已无任何锁，无持锁重入风险。
"""
import common.dual_protocol as _dp


def call_upstream(ctx, payload, policy=None):
    policy = policy or {}
    if not (policy.get('protocol') or policy.get('ctx_mode')):
        # 无 per-call 覆盖：直通，不碰线程本地状态（绝大多数调用走此快速路径）
        return _dp.call_upstream(ctx, payload)
    # 有覆盖：换入（仅本线程可见）→ 调用 → finally 恢复
    prev = _dp.get_percall_override()
    _dp.set_percall_override({
        'protocol': policy.get('protocol') or (prev or {}).get('protocol') or 'auto',
        'ctx_mode': policy.get('ctx_mode') or (prev or {}).get('ctx_mode') or 'truncate',
    })
    try:
        return _dp.call_upstream(ctx, payload)
    finally:
        _dp.set_percall_override(prev)
