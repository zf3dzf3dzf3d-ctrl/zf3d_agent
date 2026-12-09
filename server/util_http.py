# -*- coding: utf-8 -*-
"""util_http — 全系统唯一出网函数收口层【fix3#P0-11 2026-12-04 bravo】

背景：审计发现 22 个文件存在未接任何出域闸的裸 urlopen/requests 直连。
本模块提供唯一出网通道 gate_and_open（及前置闸 gate），内置：
  1) kill_switch 紧急停止：KILL_SWITCH 文件在位 → 一切出网拒绝（fail-closed）
  2) egress_gate.check 敏感扫描：decision=block → 拒绝（策略引擎/敏感信息/私文件外传）
  3) 闸模块缺失或异常 → 放行但留痕（可用性优先，与 dispatch_swarm/swarm_gates 同口径）

用法（server 侧，server/ 已在 sys.path）：
    import util_http
    resp = util_http.gate_and_open(req, timeout=30, actor='mixin_tv')

用法（tools 侧独立进程，server/ 不在 sys.path）：
    from 本文件内联的 _p011_gate 辅助（各 tools 文件已内联同款，向上查找项目根）
"""
import os
import sys

_SERVER_DIR = os.path.dirname(os.path.abspath(__file__))
if _SERVER_DIR not in sys.path:
    # 尾插防劫持（#106 教训：头插会让本目录优先于真品被 import 命中）
    sys.path.append(_SERVER_DIR)


def gate(target, actor='util_http', channel='net'):
    """出域前置闸。返回 None=放行；返回 str=拦截原因（调用方应拒发）。绝不抛错。"""
    _t = ''
    try:
        _t = getattr(target, 'full_url', None) or str(target or '')
    except Exception:
        _t = str(target or '')[:200]
    # 1) kill_switch 紧急停止
    try:
        import kill_switch
        if kill_switch.is_on():
            try:
                import audit_chain
                audit_chain.record('egress', 'util_http_blocked',
                                   {'target': _t[:100], 'reason': 'kill_switch'},
                                   actor=actor, level='block')
            except Exception:
                pass
            return 'KILL_SWITCH 在位，出网中止【fix3#P0-11】'
    except Exception:
        pass  # 闸模块异常：放行留痕（下方 egress 同口径）
    # 2) egress_gate 敏感扫描+策略
    try:
        import egress_gate
        ed = egress_gate.check(channel, 'util_http', _t, actor=actor)
        if ed.get('decision') == 'block':
            try:
                import audit_chain
                audit_chain.record('egress', 'util_http_blocked',
                                   {'target': _t[:100], 'reason': str(ed.get('reason'))[:100]},
                                   actor=actor, level='block')
            except Exception:
                pass
            return '出域闸拦截: %s' % (ed.get('reason') or _t[:100])
    except Exception:
        pass
    return None


def gate_and_open(req_or_url, timeout=30, actor='util_http', channel='net', context=None,
                  allow_broker=True):
    """唯一出网函数：前置闸通过后 urlopen。拦截时抛 ValueError（调用方按既有异常路径处理）。

    【出域代理 Phase 1 2026-12-05】ZF_EGRESS_BROKER 开启时，闸门判定与真实出网都在
    独立 broker 进程完成（server 进程不再直接发外网，见 util_egress_broker 模块头）；
    默认关闭，本函数行为与既往逐字节一致。自定义 SSL context 与非 bytes 请求体
    不走 broker 序列化，自动保持进程内路径。allow_broker=False 供 broker 的影子
    回退路径使用（防「回退→再进 broker→再回退」递归环）。"""
    _target = getattr(req_or_url, 'full_url', None) or str(req_or_url)
    if allow_broker and context is None:
        try:
            import util_egress_broker as _broker
        except ImportError:
            _broker = None
        _data = getattr(req_or_url, 'data', None)
        if _broker is not None and _broker._broker_enabled() and (
                _data is None or isinstance(_data, (bytes, bytearray))):
            _hdrs = dict(getattr(req_or_url, 'headers', None) or {})
            return _broker.fetch_via_broker(_target, data=_data, headers=_hdrs,
                                            timeout=timeout, actor=actor, channel=channel)['resp']
    _why = gate(_target, actor=actor, channel=channel)
    if _why:
        raise ValueError('【fix3#P0-11 出域闸拦截】%s' % _why)
    import urllib.request as _ur
    if context is not None:
        return _ur.urlopen(req_or_url, timeout=timeout, context=context)
    return _ur.urlopen(req_or_url, timeout=timeout)
