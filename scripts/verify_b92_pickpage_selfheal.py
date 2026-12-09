# -*- coding: utf-8 -*-
"""bravo 20261203: 课题池L92修复验证——_pick_page 回收后(_ctx=None)自愈重建。
不启动真浏览器：构造假 ctx/page， monkeypatch _ensure，断言三场景。"""
import sys, os, importlib.util, inspect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))

spec = importlib.util.spec_from_file_location(
    'bpe', os.path.join(ROOT, 'server', 'browser_plugin', 'engine.py'))
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

cls = None
for n in dir(m):
    o = getattr(m, n)
    if inspect.isclass(o) and '_pick_page' in vars(o):
        cls = o
        break
assert cls, 'BrowserSession class not found'
print('[1] class found:', cls.__name__)

class FakePage:
    def __init__(self, url='https://example.com/a'):
        self.url = url
    def is_closed(self):
        return False

class FakeCtx:
    def __init__(self):
        self.pages = [FakePage('https://example.com/p0')]

def make():
    s = object.__new__(cls)
    s._ctx = None
    s.active = None
    s._ensure_calls = []
    def _ensure():
        s._ensure_calls.append(1)
        s._ctx = FakeCtx()
        return s._ctx, s._ctx.pages[0]
    s._ensure = _ensure
    return s

# 场景A：回收后 _ctx=None → 必须自愈调 _ensure 并返回新页（修复前此处崩 NoneType.pages）
s = make()
p = s._pick_page(None)
assert s._ensure_calls == [1], 'A: ensure not called'
assert p is s._ctx.pages[0], 'A: wrong page'
print('[2] A 回收自愈 PASS')

# 场景B：_ctx 已活 → 不额外调 _ensure（零打扰）
s2 = make()
s2._ctx = FakeCtx()
p2 = s2._pick_page(None)
assert s2._ensure_calls == [], 'B: ensure wrongly called'
assert p2 is s2._ctx.pages[0], 'B: wrong page'
print('[3] B 活会话零打扰 PASS')

# 场景C：带有效 index → 精确取页
s3 = make()
p3 = s3._pick_page(0)
assert p3 is s3._ctx.pages[0], 'C: wrong index page'
print('[4] C index取页 PASS')

print('ALL_CHECKS_PASSED')
