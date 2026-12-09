# -*- coding: utf-8 -*-
# [收敛共识② 2026-12-03 bravo] 自 tmp/verify_zfrich_fetch.py 收编入回归套件（内容原样，相对路径按 cwd=项目根 设计）。
# 单跑：python\python.exe -X utf8 tests/test_verify_zfrich_fetch.py   （工作目录必须是项目根）
# 全套：python\python.exe -X utf8 tests/run_regression_all.py
"""domain_zfrich 端点功能实测·修订版（bravo 2026-12-03）
修订：①html 断言改按字符（不依赖转义） ②公网样例换国内站 example.com 在本机直连失败）
"""
import sys
sys.path.insert(0, 'server')
from urllib.parse import urlsplit
import routes.domain_zfrich as dz

class StubHandler:
    def __init__(self):
        self.resp = None
        self.code = None
    def _send_json(self, obj, code=200):
        self.resp = obj
        self.code = code

def call(url_qs):
    h = StubHandler()
    parsed = urlsplit('http://127.0.0.1:8630/api/zfrich_fetch' + (url_qs or ''))
    dz.handle_zfrich_fetch(h, '/api/zfrich_fetch', parsed)
    return h

ok = fail = 0
def T(name, cond, extra=''):
    global ok, fail
    if cond:
        ok += 1
        print('[PASS]', name)
    else:
        fail += 1
        print('[FAIL]', name, extra)

h = call('')
T('1 缺url返回400', h.code == 400 and not h.resp.get('ok'), str(h.resp))

h = call('?url=http://169.254.169.254/latest/meta-data')
T('2 内网SSRF拒(403)', h.code == 403, str(h.resp))

h = call('?url=http://127.0.0.1:8630/api/health')
T('3 回环地址拒(403)', h.code == 403, str(h.resp))

h = call('?url=https://www.baidu.com')
got = h.resp or {}
hml = got.get('html') or ''
T('4 公网真取文ok(百度)', h.code == 200 and got.get('ok') is True and len(hml) > 1000, 'code=%s keys=%s len=%d' % (h.code, list(got.keys()), len(hml)))
T('5 base回填最终URL(壳页跟随后)', (got.get('base') or '') in ('https://www.baidu.com', 'http://www.baidu.com'), got.get('base', ''))

h = call('?url=https://www.baidu.com/robots.txt')
T('6 非html拒', h.code == 200 and h.resp.get('ok') is False, str(h.resp)[:120])

print('==== RESULT: PASS=%d FAIL=%d ====' % (ok, fail))
sys.exit(2 if fail else 0)
