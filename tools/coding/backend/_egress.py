# 配套补丁②：tools/coding/backend/_egress.py 透传版全文（即贴即用）
# 状态：alpha 备产（READONLY，与 egress_gate.py 同批解锁后粘贴替换）
# 变更：check() 增加 meta 参数（默认 None，全部旧调用零破坏）；
#       闸门返回的 request_id/ask_available 在 decision=='block' 时追加进 reason 文本，
#       使 (decision, reason) 二元返回契约不变、AI 可见审批编号。
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
_egress.py - P2 接线桥：tools/coding/backend 各 handler 调用 server/egress_gate 的统一入口。

自动向上查找 server/egress_gate.py（兼容 tools 包从任意 cwd 加载）。
失败语义【fail-closed】：出域闸门属数据防泄漏的授权类检查——闸门不可用、
自身异常或返回值异常时一律拒绝。原实现为 fail-open（放行），意味着只要让
闸门出错（损坏 egress_gate.py / audit_chain.py 即可）就能绕过出域扫描，已更正。

【批②-v2.1 2026-12-05】新增 meta 透传（审批票据 _policy_ticket 通路）：
- meta 参数默认 None，所有既有调用不传即零变化；
- decision=='block' 且闸门带 request_id 时，rid 追加进 reason 尾部（二元契约不变）。
"""

import os
import sys

_cached = None
_searched = False


def _gate():
    global _cached, _searched
    if _searched:
        return _cached
    _searched = True
    here = os.path.dirname(os.path.abspath(__file__))
    seen = set()
    d = here
    for _ in range(8):
        cand = os.path.join(d, 'server', 'egress_gate.py')
        if cand not in seen and os.path.exists(cand):
            if d not in sys.path:
                # 【修复 2026-12-04·foxtrot车道 #106】append 而非 insert(0)：头插会把该目录置于
                # import 搜索最高优先级，留下同名单模块劫持面（如目录下伪造 util_log.py 将先于
                # server/ 真品被后续 import 命中）。egress_gate 名字专用，尾插即可加载。
                sys.path.append(d)
            try:
                import egress_gate
                _cached = egress_gate
            except Exception:
                _cached = None
            break
        seen.add(cand)
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return _cached


def check(channel, target, text='', actor='tool', meta=None):
    """返回 (decision, reason)。decision: 'allow' / 'block'。绝不抛错。

    fail-closed：闸门不可用 / 执行异常 / 返回值不是 allow|block，一律返回 block。
    只有闸门明确给出 allow 才放行。
    meta：透传给闸门（批②审批票据 _policy_ticket / session / call_id），
    不传或 None 时与旧版逐字节同行为。"""
    g = _gate()
    if g is None:
        return 'block', ('EGRESS_GATE_UNAVAILABLE: 出域闸门不可用，fail-closed 拒绝'
                         '（请检查 server/egress_gate.py 及其依赖 audit_chain 是否可导入）')
    try:
        r = g.check(channel, target, text=text, actor=actor, meta=meta)
        if not isinstance(r, dict) or r.get('decision') not in ('allow', 'block'):
            return 'block', 'EGRESS_GATE_MALFORMED: 闸门返回值异常，fail-closed 拒绝(%r)' % (r,)
        reason = str(r.get('reason', ''))
        if r.get('decision') == 'block' and r.get('request_id'):
            reason = reason.rstrip('。') + '。审批请求编号：%s' % r['request_id']
        return r['decision'], reason
    except Exception as e:
        return 'block', 'EGRESS_GATE_ERROR: 闸门执行异常，fail-closed 拒绝(%s)' % e
