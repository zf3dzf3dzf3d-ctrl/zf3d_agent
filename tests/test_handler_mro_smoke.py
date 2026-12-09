# -*- coding: utf-8 -*-
"""P3 mixin MRO 冒烟测试（charlie 2026-12-04，评分卡 P3 落地项）。

背景：本服务运行时 handler 由 58 个 mixin 拼装（handler_routes.HandlerRoutes）
再与 handler_base.HandlerBase 二次组合成 server_runtime_shared.DBHandler，
hot_reload.py L662 还会用 type() 动态重组同名类。"日志报重载成功"不等于
"拼装生效"——本测试把拼装结果变成机器可判：

  1) MRO 快照对拍：运行时组装出的继承链必须与 tests/_handler_mro_snapshot.json
     完全一致。任何 mixin 的增/删/换位（含误删基类、hot_reload 换入漂移类）
     都会在此暴露。
  2) 分发方法唯一提供者：do_GET / do_POST / do_DELETE 的最终生效实现必须
     分别来自 routes.api_dispatch_get / api_dispatch_post / api_dispatch_delete
     这三个分发 mixin，且全链无第二个提供者（防止被其它 mixin 意外遮蔽）。
  3) 安全件在位：_check_origin / _drain_body / _read_body / _send_json 必须
     可解析且各有唯一提供者；hot_reload 安全校验点名的
     _load_loop_mode_system / _handle_proxy 必须存在（缺任一 = 半写残缺类
     上线，正是 hot_reload 自己防的场景，这里从静态侧再兜一道）。

用法：py tests/test_handler_mro_smoke.py   （退出码 0 = 全过；pytest 亦可收集）
"""
import os
import sys
import json

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, 'server')
for _p in (SERVER, ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

SNAPSHOT = os.path.join(ROOT, 'tests', '_handler_mro_snapshot.json')

# 与 hot_reload.py 半写防护同一份名单：拼装类必须具备的核心方法
_REQUIRED = ('_load_loop_mode_system', '_handle_proxy', '_read_body', '_send_json')
# 分发方法 -> 唯一提供者（module, class）
_DISPATCH_EXPECT = {
    'do_GET': ('routes.api_dispatch_get', 'MixinDispatchGet'),
    'do_POST': ('routes.api_dispatch_post', 'MixinDispatchPost'),
    'do_DELETE': ('routes.api_dispatch_delete', 'MixinDispatchDelete'),
}


def _probe_handler():
    """按 server_runtime_shared.DBHandler 同样方式组装探测类（不实例化，不触网）。"""
    import handler_routes
    import handler_base
    return type('ProbeHandler', (handler_routes.HandlerRoutes, handler_base.HandlerBase), {})


def _providers(cls, name):
    """MRO 中定义了 name 的类清单（去重保序）。"""
    return [c for c in cls.__mro__ if name in vars(c)]


def _check(name, cond, detail=''):
    print('[%s] %s %s' % ('PASS' if cond else 'FAIL', name, detail))
    return bool(cond)


def test_mro_snapshot_unchanged():
    cls = _probe_handler()
    # 【口径对齐 2026-12-04 charlie】快照 v3 只存拼装链（不含被探测类自身、不含 object），
    # 此处对比必须剔除探测类自身——否则探针项混入第 0 位结构性必败。
    current = [[c.__module__, c.__name__] for c in cls.__mro__ if c is not cls and c is not object]
    with open(SNAPSHOT, encoding='utf-8') as f:
        snap = json.load(f)
    assert current == snap['mro'], (
        'Handler MRO 与快照不一致：mixin 增/删/换位或 hot_reload 换入了漂移类。'
        '如属预期变更，请用 tests/_mro_dump_snapshot.py 重新生成快照并随改动一起提交。'
        '当前=%r 快照=%r' % (current[:6], snap['mro'][:6]))


def test_dispatch_methods_single_provider():
    cls = _probe_handler()
    for name, (mod, klass) in _DISPATCH_EXPECT.items():
        providers = _providers(cls, name)
        assert len(providers) == 1, '%s 有 %d 个提供者 %r，分发被遮蔽' % (name, len(providers), [c.__name__ for c in providers])
        fn = getattr(cls, name)
        assert callable(fn), '%s 不可调用' % name
        assert fn.__module__ == mod and getattr(fn, '__qualname__', '').startswith(klass + '.do'), (
            '%s 生效实现是 %s#%s，预期 %s#%s.do_*' % (name, fn.__module__, fn.__qualname__, klass, klass))


def test_security_methods_present():
    cls = _probe_handler()
    for name in ('_check_origin', '_drain_body', '_read_body', '_send_json') + _REQUIRED:
        fn = getattr(cls, name, None)
        assert callable(fn), '安全件 %s 在拼装后不可解析（半写残缺类风险）' % name
        providers = _providers(cls, name)
        assert len(providers) == 1, '%s 有 %d 个提供者 %r（遮蔽/重复实现）' % (
            name, len(providers), [c.__name__ for c in providers])


def test_runtime_dbhandler_matches_snapshot():
    """静态组装之外的旁证：server_runtime_shared.DBHandler 本体的 MRO 也要与快照一致
    （防 hot_reload 动态替换后模块属性漂移）。"""
    import server_runtime_shared
    # 【口径对齐 2026-12-04 charlie】剔除 DBHandler 自身与 object，与快照「只存拼装链」口径一致
    current = [[c.__module__, c.__name__] for c in server_runtime_shared.DBHandler.__mro__
               if c is not server_runtime_shared.DBHandler and c is not object]
    with open(SNAPSHOT, encoding='utf-8') as f:
        snap = json.load(f)
    assert current == snap['mro'], 'server_runtime_shared.DBHandler MRO 与快照不一致（疑 hot_reload 动态替换漂移）'


if __name__ == '__main__':
    _fails = []
    for _t in (test_mro_snapshot_unchanged, test_dispatch_methods_single_provider,
               test_security_methods_present, test_runtime_dbhandler_matches_snapshot):
        try:
            _t()
        except AssertionError as _e:
            print('[FAIL] %s: %s' % (_t.__name__, _e))
            _fails.append(_t.__name__)
        except Exception as _e:
            print('[FAIL] %s: 异常 %r' % (_t.__name__, _e))
            _fails.append(_t.__name__)
    print('----')
    print('SMOKE %s (%d failed)' % ('PASS' if not _fails else 'FAIL', len(_fails)))
    sys.exit(1 if _fails else 0)
