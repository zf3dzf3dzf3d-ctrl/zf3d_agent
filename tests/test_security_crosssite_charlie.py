# -*- coding: utf-8 -*-
"""charlie 锐评 P3 修复：server/security.py 跨站检测与 Host 校验最小单测。
跑法：python\python.exe -X utf8 -m pytest tests/test_security_crosssite_charlie.py -q
覆盖（锐评攻击面回归）：
1. _is_loopback_request：回环 IP 放行 / 非回环拒绝（防伪造）
2. _is_cross_site_browser_request：evil Origin→True（锐评实测 403 的判定源头）、
   same-site/cross-site SFS→True、纯命令行无头→False、本机同源 Origin→False
3. check_request_token：evil Host→False 且 403（bravo·V2 DNS rebinding 加固回归）、
   localhost Host→True
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server'))

import security  # noqa: E402


class FakeHeaders:
    def __init__(self, d):
        self._d = {k.lower(): v for k, v in d.items()}

    def get(self, k, default=None):
        return self._d.get(k.lower(), default)


class FakeHandler:
    def __init__(self, ip='127.0.0.1', headers=None):
        self.client_address = (ip, 12345)
        self.headers = FakeHeaders(headers or {})
        self.sent = []

    def _send_json(self, obj, code):
        self.sent.append((obj, code))


# ---------- 1. 回环判定 ----------
def test_loopback_ip_pass():
    assert security._is_loopback_request(FakeHandler('127.0.0.1'))
    assert security._is_loopback_request(FakeHandler('::1'))


def test_nonloopback_ip_rejected():
    assert not security._is_loopback_request(FakeHandler('192.168.1.7'))


# ---------- 2. 跨站浏览器请求判定 ----------
def test_evil_origin_detected():
    h = FakeHandler(headers={'Origin': 'https://evil.example', 'Host': '127.0.0.1:8630'})
    assert security._is_cross_site_browser_request(h) is True


def test_samesite_sfs_detected():
    h = FakeHandler(headers={'Sec-Fetch-Site': 'same-site'})
    assert security._is_cross_site_browser_request(h) is True


def test_crososite_sfs_detected():
    h = FakeHandler(headers={'Sec-Fetch-Site': 'cross-site'})
    assert security._is_cross_site_browser_request(h) is True


def test_plain_cli_request_pass():
    # 命令行工具（curl/requests）：无 Origin、无 SFS → 非跨站浏览器请求
    h = FakeHandler(headers={'Host': '127.0.0.1:8630'})
    assert security._is_cross_site_browser_request(h) is False


def test_local_origin_pass():
    h = FakeHandler(headers={'Origin': 'http://127.0.0.1:8630', 'Host': '127.0.0.1:8630'})
    assert security._is_cross_site_browser_request(h) is False


# ---------- 3. check_request_token 总闸 ----------
def test_evil_host_rejected_403():
    """锐评攻击面回归：DNS rebinding——evil Host 打回环端口必须 403。"""
    security.AUTH_TOKEN = 'tok_test_123'
    h = FakeHandler('127.0.0.1', {'Host': 'evil.example', 'X-Auth-Token': 'tok_test_123'})
    assert security.check_request_token(h) is False
    assert h.sent and h.sent[0][1] == 403


def test_localhost_host_pass():
    security.AUTH_TOKEN = 'tok_test_123'
    h = FakeHandler('127.0.0.1', {'Host': 'localhost:8630'})
    assert security.check_request_token(h) is True


def test_nonloopback_needs_token():
    security.AUTH_TOKEN = 'tok_test_123'
    h = FakeHandler('192.168.1.7', {'Host': '192.168.1.7:8630'})
    assert security.check_request_token(h) is False          # 无 token → 拒
    h2 = FakeHandler('192.168.1.7', {'Host': '192.168.1.7:8630',
                                     'X-Auth-Token': 'tok_test_123'})
    assert security.check_request_token(h2) is True          # 对 token → 放行


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_')]
    bad = 0
    for fn in fns:
        try:
            fn()
            print('PASS %s' % fn.__name__)
        except AssertionError as e:
            bad += 1
            print('FAIL %s  %s' % (fn.__name__, e))
    print('==== %d/%d passed ====' % (len(fns) - bad, len(fns)))
    sys.exit(1 if bad else 0)
