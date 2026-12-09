# -*- coding: utf-8 -*-
"""
test_protocol_api_routes.py — API 路由级 schema 门测试套件
【alpha 2026-12-06 · 协议与类型安全攻坚 / API 面】

覆盖：
  A. 注册表完整性：非空、关键写路由在册（防回归锚）、条目字段齐全、
     kind 唯一、strict/lenient 合法值、所有模型可实例化。
  B. api_gate strict 校验：合法通过、缺必填 400 拒、类型错拒、未知字段拒
     （extra=forbid）、session_id 超长拒。
  C. api_gate lenient：合法通过、未知字段放行（存量兼容）、空 body 放行。
  D. fail-open：不在册路径放行；注册表清空放行；门抛异常放行。
  E. _gate_read_body：缓存字节解析、坏 JSON 返回 {}、CL=0 返回 None、
     无缓存回退 _read_body()。
  F. 导出与审计：api_route_json_schemas() 每条含 Draft-2020 骨架关键字段、
     api_gate_audit() required_missing=[]。
  G. dispatcher 接线存在性：静态断言 dispatch_post/dispatch_get 源码含
     api_gate 调用（防未来误删接线）。
运行：python\python.exe tests\test_protocol_api_routes.py
"""
import io
import json
import os
import sys
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server'))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
PASS, FAIL = [], []


def ok(name, cond, extra=''):
    (PASS if cond else FAIL).append(name)
    print('%s %s%s' % ('PASS' if cond else 'FAIL', name,
                       (' | ' + str(extra)[:160]) if (extra and not cond) else ''))


import protocol_api_routes as par

# ---------- A. 注册表完整性 ----------
ok('A1 注册表非空', len(par.API_ROUTE_SCHEMAS) >= 3, len(par.API_ROUTE_SCHEMAS))
for r in par.REQUIRED_WRITE_ROUTES:
    ok('A2 关键写路由在册 %s %s' % r, r in par.API_ROUTE_SCHEMAS)
kinds = []
for (m, p), e in par.API_ROUTE_SCHEMAS.items():
    ok('A3 条目字段齐全 %s %s' % (m, p),
       e.method == m and e.path == p and e.kind and e.mode in ('strict', 'lenient')
       and e.model is not None and isinstance(e.description, str))
    kinds.append(e.kind)
ok('A4 kind 唯一', len(kinds) == len(set(kinds)), kinds)
ok('A5 模型可实例化(默认值)',
   all(e.model() is not None for _, e in
       [(k, v) for k, v in par.API_ROUTE_SCHEMAS.items() if v.mode == 'lenient']))

# ---------- B. strict 校验 ----------


class FakeHandler:
    """最小 handler 假体：缓存 body + _send_json 捕获。"""

    def __init__(self, body_bytes=None, cl=None, parsed_body=None):
        if body_bytes is not None:
            self._cached_raw_body = body_bytes
            self._body_consumed = True
        if cl is not None:
            self._cl = cl
        self._parsed = parsed_body
        self.sent = []

    def _read_body(self):
        if self._parsed is not None:
            return self._parsed
        return {}

    def _send_json(self, payload, code=200):
        self.sent.append((payload, code))

    def headers(self):
        return self

    # headers.get 模拟
    class _H:
        def __init__(self, cl):
            self._cl = cl

        def get(self, k, d=None):
            return str(self._cl) if k == 'Content-Length' and self._cl is not None else d

    def get_header_obj(self):
        return FakeHandler._H(getattr(self, '_cl', None))


def _hdr(h, cl):
    def get(k, d=None):
        return str(cl) if k == 'Content-Length' and cl is not None else d
    return type('H', (), {'get': staticmethod(get)})()


# 为了让 api_gate 读 Content-Length，给 FakeHandler 挂 headers 属性
def mk(body_bytes, cl):
    h = FakeHandler(body_bytes=body_bytes)
    h.headers = _hdr(h, cl)
    return h


good = json.dumps({'session_id': 'sess-1', 'reason': 'manual'}).encode()
h = mk(good, len(good))
ok('B1 strict 合法放行', par.api_gate(h, '/api/session-checkpoint/snapshot', 'POST') is True
   and not h.sent)

h = mk(json.dumps({'reason': 'x'}).encode(), 12)
r = par.api_gate(h, '/api/session-checkpoint/snapshot', 'POST')
ok('B2 缺必填拒 400', r is False and h.sent and h.sent[0][1] == 400
   and h.sent[0][0].get('code') == -32602, h.sent[:1])

h = mk(json.dumps({'session_id': 123}).encode(), 15)
r = par.api_gate(h, '/api/session-checkpoint/snapshot', 'POST')
ok('B3 类型错拒(session_id=int)', r is False and h.sent and h.sent[0][1] == 400)

h = mk(json.dumps({'session_id': 's', 'evil': 1}).encode(), 24)
r = par.api_gate(h, '/api/session-checkpoint/snapshot', 'POST')
ok('B4 未知字段拒(extra=forbid)', r is False and h.sent)

h = mk(json.dumps({'session_id': 'x' * 200}).encode(), 210)
r = par.api_gate(h, '/api/session-checkpoint/snapshot', 'POST')
ok('B5 超长 session_id 拒', r is False and h.sent)

# ---------- C. lenient ----------
h = mk(json.dumps({'confirm': True, 'anything': 'goes'}).encode(), 32)
ok('C1 lenient 未知字段放行', par.api_gate(h, '/api/models/refresh', 'POST') is True)
h = mk(None, None)  # 无 body
ok('C2 lenient 空 body 放行', par.api_gate(h, '/api/models/refresh', 'POST') is True)
h = mk(b'not-json{', 9)
r = par.api_gate(h, '/api/models/refresh', 'POST')
ok('C3 lenient 坏 JSON 仍放行(空体容错语义)', r is True,
   'lenient 对 {} 放行，坏 JSON 解析为 {} 同语义')

# ---------- D. fail-open ----------
h = mk(good, len(good))
ok('D1 不在册路径放行', par.api_gate(h, '/api/whatever/else', 'POST') is True
   and not h.sent)
ok('D2 GET 方法放行(注册表无 GET 条目)', par.api_gate(h, '/api/session-checkpoint/snapshot', 'GET') is True)
_orig = dict(par.API_ROUTE_SCHEMAS)
par.API_ROUTE_SCHEMAS = {}
ok('D3 注册表清空放行', par.api_gate(h, '/api/session-checkpoint/snapshot', 'POST') is True)
par.API_ROUTE_SCHEMAS = _orig


class BoomHandler:
    headers = None

    def _send_json(self, *a):
        raise RuntimeError('boom')


h = mk(good, len(good))
h._send_json = lambda *a: (_ for _ in ()).throw(RuntimeError('boom'))
ok('D4 门内部异常 fail-open 放行', par.api_gate(h, '/api/session-checkpoint/snapshot', 'POST') is True)

# ---------- E. _gate_read_body ----------
h = mk(good, len(good))
ok('E1 缓存字节解析 dict', par._gate_read_body(h) == {'session_id': 'sess-1', 'reason': 'manual'})
h = mk(b'not-json', 8)
ok('E2 坏 JSON 返回 {}', par._gate_read_body(h) == {})
h = mk(None, None)
ok('E3 CL=0 返回 None', par._gate_read_body(h) is None)
h2 = FakeHandler(parsed_body={'k': 1})
h2.headers = _hdr(h2, 7)
ok('E4 无缓存回退 _read_body', par._gate_read_body(h2) == {'k': 1})

# ---------- F. 导出与审计 ----------
ex = par.api_route_json_schemas()
ok('F1 导出条目数=注册表', len(ex) == len(par.API_ROUTE_SCHEMAS), list(ex))
k0 = 'POST /api/session-checkpoint/snapshot'
sch = ex.get(k0, {}).get('schema', {})
ok('F2 JSON Schema 骨架(type/properties/$schema)',
   bool(sch) and sch.get('type') == 'object'
   and 'session_id' in sch.get('properties', {})
   and str(sch.get('$schema', '')).find('2020-12') >= 0, sch)
aud = par.api_gate_audit()
ok('F3 审计 required_missing 空', aud['required_missing'] == [] and aud['enabled'] is True, aud)

# ---------- G. dispatcher 接线存在性（防误删） ----------
disp = open('server/routes/dispatcher.py', encoding='utf-8').read()
ok('G1 dispatch_post 接 api_gate', 'api_gate(handler, path, \'POST\')' in disp)
ok('G2 dispatch_get 接 api_gate', 'api_gate(handler, path, \'GET\')' in disp)

print()
print('ALL: %d PASS / %d FAIL' % (len(PASS), len(FAIL)))
sys.exit(1 if FAIL else 0)
