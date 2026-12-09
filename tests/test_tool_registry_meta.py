#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test_tool_registry_meta.py — 统一工具元数据注册表单元测试（alpha 车道）

跑法：python\\python.exe -m pytest tests/test_tool_registry_meta.py -q
     或 python\\python.exe tests\\test_tool_registry_meta.py（自带 main 直跑）
覆盖：schema 校验 fail-loud / 缺省推导 / 锁自死锁回归（report→stats）/ query / mcp_annotations / bootstrap AST 扫描 / audit_gate
"""
import os
import sys
import threading

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server'))

from tool_registry_meta import (  # noqa: E402
    MetaError, ToolRegistry, validate_meta, normalize_meta,
    get_registry, bootstrap_from_backend, audit_gate,
    RISK_LEVELS, CAPABILITIES,
)

PASS = []
FAIL = []


def check(name, cond, detail=''):
    if cond:
        PASS.append(name)
        print(f'  PASS {name}')
    else:
        FAIL.append((name, detail))
        print(f'  FAIL {name} :: {detail}')


def t_validate():
    check('validate: 合法元数据通过',
          validate_meta('x', {'capability': ['fs'], 'risk': 'low', 'rw': 'w', 'idempotent': True}))
    for bad, desc in [
        ({'risk': 'low', 'rw': 'w', 'idempotent': True}, '缺 capability'),
        ({'capability': ['fs'], 'rw': 'w', 'idempotent': True}, '缺 risk'),
        ({'capability': ['fs'], 'risk': 'low', 'idempotent': True}, '缺 rw'),
        ({'capability': ['fs'], 'risk': 'low', 'rw': 'w'}, '缺 idempotent'),
        ({'capability': ['不存在的域'], 'risk': 'low', 'rw': 'w', 'idempotent': True}, '非法 capability'),
        ({'capability': ['fs'], 'risk': '核弹', 'rw': 'w', 'idempotent': True}, '非法 risk'),
        ({'capability': ['fs'], 'risk': 'low', 'rw': 'q', 'idempotent': True}, '非法 rw'),
        ({'capability': ['fs'], 'risk': 'low', 'rw': 'w', 'idempotent': 'yes'}, 'idempotent 非 bool'),
        ('not-a-dict', 'meta 非 dict'),
    ]:
        try:
            validate_meta('x', bad)
            check(f'validate: {desc} 应 raise', False, '未抛错')
        except MetaError:
            check(f'validate: {desc} raise MetaError', True)


def t_defaults():
    m = normalize_meta('y', None)
    check('default: derived=True', m.get('derived') is True)
    check('default: 保守 risk=medium', m.get('risk') == 'medium')
    m2 = normalize_meta('y', {'capability': 'fs', 'risk': 'safe', 'rw': 'r', 'idempotent': True})
    check('normalize: str capability 转 list', m2['capability'] == ['fs'])
    check('normalize: declared derived=False', m2.get('derived') is False)


def t_registry_basic():
    r = ToolRegistry()
    r.register('a', {'capability': ['fs'], 'risk': 'low', 'rw': 'w', 'idempotent': True})
    r.register('b', None)
    check('registry: get 命中', r.get('a')['risk'] == 'low')
    check('registry: get 缺失 None', r.get('zzz') is None)
    check('registry: names 排序', r.names() == ['a', 'b'])
    check('registry: derived 计数', r.stats()['derived_default'] == 1 and r.stats()['total'] == 2)


def t_no_deadlock():
    """回归：report() 持锁调 stats() 曾自死锁（2026-12-06 实测 10s 超时定罪）。"""
    r = ToolRegistry()
    r.register('a', {'capability': ['fs'], 'risk': 'low', 'rw': 'w', 'idempotent': True})
    done = threading.Event()

    def worker():
        try:
            r.report()
            r.stats()
        finally:
            done.set()

    th = threading.Thread(target=worker, daemon=True)
    th.start()
    ok = done.wait(timeout=5.0)
    check('deadlock-regression: report/stats 5s 内返回不自死锁', ok)


def t_query_and_export():
    r = ToolRegistry()
    r.register('read_only', {'capability': ['fs'], 'risk': 'safe', 'rw': 'r', 'idempotent': True})
    r.register('net_post', {'capability': ['network'], 'risk': 'high', 'rw': 'w', 'idempotent': False})
    r.register('browser_go', {'capability': ['browser', 'network'], 'risk': 'medium', 'rw': 'rw', 'idempotent': False})
    check('query: 按 capability 交集', set(r.query(capability=['network'])) == {'net_post', 'browser_go'})
    check('query: 按 risk', r.query(risk='high') == ['net_post'])
    check('query: 按 idempotent', r.query(idempotent=True) == ['read_only'])
    mcp = r.mcp_annotations('read_only')
    check('mcp: readonlyHint', mcp['readonlyHint'] is True and mcp['destructiveHint'] is False)
    mcp2 = r.mcp_annotations('net_post')
    check('mcp: destructive+openWorld', mcp2['destructiveHint'] is True and mcp2['openWorldHint'] is True)
    check('mcp: 未知工具 None', r.mcp_annotations('zzz') is None)
    rep = r.report()
    check('report: 全量快照', rep['stats']['total'] == 3 and 'read_only' in rep['tools'])


def t_frontend_conflict_priority():
    """后端真源优先：前端重复登记不覆盖后端声明。"""
    r = ToolRegistry()
    r.register('a', {'capability': ['fs'], 'risk': 'low', 'rw': 'w', 'idempotent': True}, source='backend')
    r.register('a', {'capability': ['shell'], 'risk': 'critical', 'rw': 'x', 'idempotent': False}, source='frontend')
    m = r.get('a')
    check('priority: 后端真源不被前端覆盖', m['risk'] == 'low' and m.get('frontend_seen') is True)


def t_bootstrap_real():
    """真实仓库扫描：155 个 handler 全量登记 + 试点工具声明被识别。"""
    reg = bootstrap_from_backend()
    st = reg.stats()
    check('bootstrap: 全量>=150 工具登记', st['total'] >= 150, f"total={st['total']}")
    check('bootstrap: 缺省兜底=total-声明数（不变量）',
          st['derived_default'] == st['total'] - st['declared'],
          f"derived={st['derived_default']} total={st['total']} declared={st['declared']}")
    tl = reg.get('task_list')
    check('bootstrap: task_list TOOL_META 被识别（非 derived）',
          tl is not None and tl.get('derived') is False and tl['risk'] == 'low',
          f"meta={tl}")
    run_m = reg.get('run')
    check('bootstrap: run TOOL_META high 风险被识别',
          run_m is not None and run_m['risk'] == 'high' and 'shell' in run_m['capability'],
          f"meta={run_m}")
    # 门禁：声明率>0 即可（试点阶段）；后续逐步拉高
    g = audit_gate(min_declared_ratio=0.01)
    check('audit_gate: 门禁可运行且有产出', g['ok'] is True and g['stats']['total'] >= 150)


def t_singleton():
    check('singleton: get_registry 幂等', get_registry() is get_registry())


if __name__ == '__main__':
    print('=== tool_registry_meta 单元测试 ===')
    for fn in (t_validate, t_defaults, t_registry_basic, t_no_deadlock,
               t_query_and_export, t_frontend_conflict_priority, t_bootstrap_real, t_singleton):
        print(f'-- {fn.__name__} --')
        fn()
    print(f'\n===== 结果: PASS={len(PASS)} FAIL={len(FAIL)} =====')
    if FAIL:
        for n, d in FAIL:
            print(f'  FAILED: {n} :: {d}')
        sys.exit(1)
    print('ALL_GREEN')
