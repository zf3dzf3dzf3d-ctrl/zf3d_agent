# -*- coding: utf-8 -*-
"""eval 用例夹具：构造真 HTTPError（fp 参数需 BytesIO，JSON 无法表达，经此工厂绕开）。
delta 2026-12-06，配套 server/eval_cases/cases-model_fallback.json。"""
import io
import urllib.error


class MakeErr:
    """无状态工厂：harness construct 一次，call_method 多次产错误实例。"""

    def http_error(self, code, msg, headers):
        return urllib.error.HTTPError(
            'http://eval.local', code, msg, headers or {}, io.BytesIO(b''))

    def url_error(self, reason):
        return urllib.error.URLError(reason)

    def value_error(self, msg):
        return ValueError(msg)
