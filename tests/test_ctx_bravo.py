# -*- coding: utf-8 -*-
"""test_ctx_bravo.py - bravo 增量车道测试（P0-1 token 估算 + P0-2 上下文体检），2026-12-06。
跑法：python\python.exe tests\test_ctx_bravo.py  （全 assert 通过打印 ALL_PASS）
"""
import os
import sys
import json
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'server'))

from util_ctx_token import (estimate_text_tokens, estimate_message_tokens,
                            estimate_messages_tokens, chars_to_tokens_ratio, is_enabled)
import util_ctx_health as ctx_health


def t1_pure_chinese():
    # 100 个汉字 ≈ 155 token（±20% 容差）
    s = '上下文管理' * 20
    v = estimate_text_tokens(s)
    assert 120 <= v <= 190, 'chinese est %s' % v


def t2_pure_english():
    # 400 个 ASCII 字母 ≈ 100 token（±20%）
    s = ('context engineering ' * 20)  # 含空格
    v = estimate_text_tokens(s)
    assert 70 <= v <= 130, 'english est %s' % v


def t3_json_struct():
    # JSON 结构字符高度可压缩，估算应明显小于字符数
    s = json.dumps({'key_%d' % i: 'value%d' % i for i in range(50)})
    v = estimate_text_tokens(s)
    assert v < len(s), 'json est %s vs chars %s' % (v, len(s))


def t4_empty_and_types():
    assert estimate_text_tokens('') == 0
    assert estimate_text_tokens(None) == 0
    assert estimate_message_tokens(None) == 0
    assert estimate_message_tokens('not-a-dict') == 0


def t5_message_shapes():
    m1 = {'role': 'user', 'content': '你好，帮我压缩这段上下文'}
    m2 = {'role': 'assistant', 'content': None,
          'tool_calls': [{'function': {'name': 'read_file', 'arguments': '{"path":"a.txt"}'}}]}
    m3 = {'role': 'tool', 'content': [{'type': 'text', 'text': 'tool result 中文返回'}]}
    m4 = {'role': 'user'}  # 无 content
    total = estimate_messages_tokens([m1, m2, m3, m4])
    assert total > 0, 'total %s' % total
    # 分级估算语义校验：中文每字≈1.55 token（token估>字符数→ratio<1）；英文≈4字符/token（ratio>3）
    r_cn = chars_to_tokens_ratio([m1])
    assert r_cn < 1.0, '中文重内容 ratio=%s 应<1（每汉字≈1.55 token）' % r_cn
    m_en = {'role': 'user', 'content': 'plain ascii words ' * 30}
    r_en = chars_to_tokens_ratio([m_en])
    assert r_en > 3.0, '英文重内容 ratio=%s 应>3（每token≈4字符）' % r_en


def t6_switch_semantics():
    # 默认关
    os.environ.pop('ZF_CTX_TOKEN_EST', None)
    assert is_enabled() is False
    os.environ['ZF_CTX_TOKEN_EST'] = '1'
    assert is_enabled() is True
    os.environ.pop('ZF_CTX_TOKEN_EST', None)


def t7_health_record_and_summarize():
    os.environ['ZF_CTX_HEALTH'] = '1'
    tmpdir = tempfile.mkdtemp()
    p = os.path.join(tmpdir, 'h.jsonl')
    # monkeypatch 落盘路径到 tmp，防污染真实 server/logs/
    real_path = ctx_health._health_path
    ctx_health._health_path = lambda: p
    try:
        ok1 = ctx_health.record_event('compress', 10000, 4000, 'L2_summary', 0, 't7')
        ok2 = ctx_health.record_event('fold', 8000, 6500, 'L1_tool', 0)
        ok3 = ctx_health.record_event('recall', 4000, 4300, '', 3)
        assert ok1 and ok2 and ok3, 'record_event 应在启用时全部落盘'
        s = ctx_health.summarize(path=p)
        assert s['ok'] and s['events'] == 3, 'summarize events=%s' % s.get('events')
        assert s['by_type'] == {'compress': 1, 'fold': 1, 'recall': 1}
        assert s['recalled_total'] == 3
        assert s['reclaimed_tokens'] == (10000 + 8000 + 4000) - (4000 + 6500 + 4300)
        assert s['by_dropped_level'].get('L2_summary') == 1
    finally:
        ctx_health._health_path = real_path
        os.environ.pop('ZF_CTX_HEALTH', None)


def t8_health_disabled_no_write():
    os.environ.pop('ZF_CTX_HEALTH', None)
    assert ctx_health.is_enabled() is False
    assert ctx_health.record_event('compress', 1, 1) is False  # 关闭时不落盘


def t9_health_empty():
    s = ctx_health.summarize(path=os.path.join(tempfile.mkdtemp(), 'none.jsonl'))
    assert s['ok'] is False and s['events'] == 0


def t10_rotate_guard():
    # 轮转守卫：小文件不轮转，超大假文件触发 .old（用 monkey 路径）
    tmpdir = tempfile.mkdtemp()
    p = os.path.join(tmpdir, 'r.jsonl')
    with open(p, 'w', encoding='utf-8') as f:
        f.write('x' * 10)
    ctx_health._rotate_if_needed(p, max_bytes=1024 * 1024)
    assert os.path.exists(p) and not os.path.exists(p + '.old')
    with open(p, 'w', encoding='utf-8') as f:
        f.write('x' * (2 * 1024 * 1024 + 1))
    ctx_health._rotate_if_needed(p, max_bytes=2 * 1024 * 1024)
    # os.replace 语义：旧文件整体挪到 .old，新路径在下次 append 时重建（compress_audit 同范式）
    assert os.path.exists(p + '.old') and os.path.getsize(p + '.old') == 2 * 1024 * 1024 + 1
    assert not os.path.exists(p)
    with open(p, 'a', encoding='utf-8') as f:
        f.write('next')  # 模拟下一次追加，文件重建
    assert os.path.exists(p) and os.path.getsize(p) == 4


if __name__ == '__main__':
    fns = [v for k, v in sorted(globals().items()) if k.startswith('t') and callable(v)]
    for fn in fns:
        fn()
        print('PASS %s' % fn.__name__)
    print('ALL_PASS %d tests' % len(fns))
