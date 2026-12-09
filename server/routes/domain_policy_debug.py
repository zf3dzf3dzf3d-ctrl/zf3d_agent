from typing import Any  # charlie: annotation_gate 红盘修复 2026-12-05
# -*- coding: utf-8 -*-
"""GET /api/policy/decide —— 策略引擎 + 出域闸的活体判定诊断口（只读）。

【2026-12-07 路由治理】本文件的重复注册已摘除：/api/policy/decide 由
domain_policy.py 的超集版承载（含 modules 模块体检段，见其 route_get 注册处）。
本文件保留仅为 util_enforcement.py 执法清单引用完整性，不再注册路由；
同路径双注册会让后加载者覆盖增强版（文件名字母序 debug<domain，实际加载
顺序使 debug 覆盖超集版），故摘除。历史初版实现见 git 历史。
"""
from routes.dispatcher import route_get
from urllib.parse import parse_qs


# 【2026-12-07 路由治理】原 @route_get('/api/policy/decide') 注册已摘除——
# 与 domain_policy.py 超集版双注册，后加载的 debug 版会覆盖增强版（文件名字母序）。
# 功能由 domain_policy.py 承载；本文件仅保留供 util_enforcement.py 执法清单引用。
# 历史初版实现（已整段禁用）：
# def _h_policy_decide(self, path, parsed) -> Any:
#     q = parse_qs(parsed.query or '') if parsed else {}
#     target = (q.get('target') or [''])[0]
#     if not target:
#         self._send_json({'ok': False, 'err': '缺少 target 参数'}, 400)
#         return
#     out = {'ok': True, 'target': target[:150]}
#     try:
#         from util_policy import get_default_engine, get_mode
#         d = get_default_engine().decide('net', target)
#         out['mode'] = get_mode().get('mode')
#         out['decide'] = {'action': d.action, 'layer': d.layer,
#                          'rule_target': (getattr(d, 'rule', None) or {}).get('target'),
#                          'reason': (d.reason or '')[:150]}
#     except Exception as e:
#         out['decide_error'] = '%s: %s' % (type(e).__name__, str(e)[:110])
#     if (q.get('gate') or ['0'])[0] in ('1', 'true'):
#         try:
#             import egress_gate
#             g = egress_gate.check('llm', 'upstream', target, actor='policy_debug')
#             out['gate'] = {'decision': g.get('decision'), 'level': g.get('level'),
#                            'reason': (g.get('reason') or '')[:150]}
#         except Exception as e:
#             out['gate_error'] = '%s: %s' % (type(e).__name__, str(e)[:110])
#     self._send_json(out)
