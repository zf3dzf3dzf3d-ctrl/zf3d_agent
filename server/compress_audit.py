# -*- coding: utf-8 -*-
"""
compress_audit.py - 上下文压缩审计台账（P0#4，2026-12-05 alpha，组 collab_1796465452768_a684）
ZF_COMPRESS_AUDIT 开关（默认开，置 0 关闭回退现状）。

对标：LangGraph checkpointer 的事件可观测 + 工业级数据管道「折叠/截断必须有账」纪律。
解决的总账痛点：信息丢失不可知——「哪条被折叠了/截掉了多少/何时/哪个引擎」历史上无处可查。

设计：
- 全部压缩事件落 server/logs/compress_audit.jsonl（只增不改，2MB 轮转 .old）；
- 埋点三处：① agent_loop._fold_history（轮次折叠）② codex_style._compact_messages（消息裁剪）
  ③ codex_style smart_clip（价值密度截断）；HPCD 压缩已由 run 事件流 + session_distill 覆盖；
- 降级纪律：写账失败静默吞掉，绝不影响压缩主路径（与 closure_gate 同款）。
- 查询：tail(n) 返回尾部 n 条（供审计/自检）。
"""
import os
import json
import time
import threading

_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                    'logs', 'compress_audit.jsonl')
_MAX_BYTES = 2 * 1024 * 1024  # 2MB 轮转，与 closure_gate_ledger/restart_ledger 同模式
_LOCK = threading.Lock()


def _enabled():
    v = os.environ.get('ZF_COMPRESS_AUDIT', '1').strip().lower()
    return v not in ('0', 'false', 'no', 'off')


def log_event(site, **fields):
    """记一条压缩事件。site=埋点名(fold_history/compact_trim/smart_clip/hpcd)。
    全程吞异常：台账写不进去也不能拖垮主循环。"""
    if not _enabled():
        return
    rec = {'ts': round(time.time(), 3), 'site': site}
    rec.update(fields)
    try:
        line = json.dumps(rec, ensure_ascii=False, default=str) + '\n'
        with _LOCK:
            if os.path.exists(_LOG) and os.path.getsize(_LOG) > _MAX_BYTES:
                old = _LOG + '.old'
                if os.path.exists(old):
                    try:
                        os.remove(old)
                    except Exception:
                        pass
                os.replace(_LOG, old)
            with open(_LOG, 'a', encoding='utf-8') as f:
                f.write(line)
    except Exception:
        pass


def tail(n=30):
    """读台账尾部 n 条（审计自检用）。失败返回 []。"""
    try:
        with open(_LOG, 'r', encoding='utf-8') as f:
            lines = f.readlines()
        out = []
        for ln in lines[-int(n):]:
            try:
                out.append(json.loads(ln))
            except Exception:
                continue
        return out
    except Exception:
        return []
