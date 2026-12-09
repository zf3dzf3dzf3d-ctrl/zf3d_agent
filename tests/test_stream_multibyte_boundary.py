# -*- coding: utf-8 -*-
"""流式 SSE 多字节边界守卫（alpha 终审 2026-12-06，组 bb89）。

背景：charlie 车道原版 _sse_lines 逐 chunk decode('utf-8','replace')，
read(4096) 边界切开多字节汉字 → U+FFFD 污染 + 该行 JSON parse 静默失败
（正文大片丢失，实测 10939B 纯中文流丢 1198 字符）。
修复：字节级缓冲 + 行边界 decode（SSE 帧以 \\n 分行，UTF-8 多字节序列
不含 0x0A，按字节分割行永远是安全字符边界）。
本套件锁住：任意字节偏移下拼装零丢失零污染。
跑法：python\\python.exe -X utf8 tests\\test_stream_multibyte_boundary.py
"""
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'server'))
os.environ.setdefault('ZF_LOOP_S_STREAM', '1')

from stream_call import _sse_lines


class FakeResp:
    def __init__(self, data):
        self.bio = io.BytesIO(data)

    def read(self, n):
        return self.bio.read(n)


_PIECE = '你好世界测试' * 200  # 3600 汉字，UTF-8 共 10800 字节
_PAYLOAD = ('data: ' + '{"choices":[{"delta":{"content":"%s"}}]}\n\n' % _PIECE) * 3
_EXPECT_CHARS = len(_PIECE) * 3


def _assemble(raw):
    total = 0
    bad = 0
    frames = 0
    for dl in _sse_lines(FakeResp(raw)):
        obj = json.loads(dl)
        c = obj['choices'][0]['delta']['content']
        total += len(c)
        bad += c.count('\ufffd')
        frames += 1
    return total, bad, frames


def test_sse_aligned_boundary():
    """对齐边界（边界恰落在字符间隙）零丢失。"""
    total, bad, frames = _assemble(_PAYLOAD.encode('utf-8'))
    assert total == _EXPECT_CHARS and bad == 0 and frames == 3, \
        'aligned: chars=%d fffd=%d frames=%d' % (total, bad, frames)


def test_sse_off1_boundary_cuts_multibyte():
    """+1 字节偏移：4096 边界必切进汉字中间——修复点（原版在此丢 1198 字符）。"""
    raw = b'\n' + _PAYLOAD.encode('utf-8')
    total, bad, frames = _assemble(raw)
    assert total == _EXPECT_CHARS and bad == 0 and frames == 3, \
        'off1: chars=%d fffd=%d frames=%d' % (total, bad, frames)


def test_sse_off2_boundary_cuts_multibyte():
    """+2 字节偏移：另一种切字相位同样零丢失。"""
    raw = b'ab\n' + _PAYLOAD.encode('utf-8')
    total, bad, frames = _assemble(raw)
    assert total == _EXPECT_CHARS and bad == 0 and frames == 3, \
        'off2: chars=%d fffd=%d frames=%d' % (total, bad, frames)


def test_sse_tiny_reads():
    """极端小包 read(1)（每字节一读）也不丢字——缓冲逻辑完备性。"""
    raw = _PAYLOAD.encode('utf-8')
    total = 0
    bad = 0

    class TinyResp(FakeResp):
        def read(self, n):
            return super().read(1)

    for dl in _sse_lines(TinyResp(raw)):
        obj = json.loads(dl)
        c = obj['choices'][0]['delta']['content']
        total += len(c)
        bad += c.count('\ufffd')
    assert total == _EXPECT_CHARS and bad == 0, \
        'tiny: chars=%d fffd=%d' % (total, bad)


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('test_') and callable(v)]
    ok = 0
    for f in fns:
        try:
            f()
            print('PASS %s' % f.__name__)
            ok += 1
        except Exception as e:
            print('FAIL %s :: %s' % (f.__name__, e))
    print('TOTAL %d PASS %d FAIL %d' % (len(fns), ok, len(fns) - ok))
    sys.exit(0 if ok == len(fns) else 1)
