# -*- coding: utf-8 -*-
"""eval_history 纯函数探针桥（E5 自测用例引用；alpha 2026-12-06）。

harness 用例里不便直接操作 tests/eval_history.py 的默认落盘路径
（server/data/eval/ 是生产数据区），这里提供注入式纯函数包装：
输入合成 runs 序列，输出检测/趋势结果，零副作用。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import eval_history  # noqa: E402


def make_flaky_runs(status_seq, case_id='flaky-case'):
    """把一串状态合成成 harness run 序列（每轮只含该用例）。"""
    runs = []
    for i, st in enumerate(status_seq):
        runs.append({'run_id': 'r%d' % i, 'ts': 't%d' % i,
                     'summary': {'cases': 1},
                     'results': {case_id: {'status': st, 'ms': 1}}})
    return runs


def detect_flaky_on(runs, window=8, threshold=3):
    return eval_history.detect_flaky(runs, window=window, threshold=threshold)


def trend_on(runs, last=10):
    return eval_history.trend(runs, last=last)
