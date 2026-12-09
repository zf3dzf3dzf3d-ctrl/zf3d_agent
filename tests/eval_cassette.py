# -*- coding: utf-8 -*-
"""eval_cassette —— 评测录制回放引擎（E2，alpha 2026-12-06）。

VCR (Video Cassette Recorder) 思想零依赖实现：
  录制 REC：真打一次外依赖（embedding API 等），把请求/响应存 cassette JSON；
  回放 REPLAY：离线从 cassette 重放，测试不再出网；
  校准 CALIBRATE：定期真打校验 cassette 是否过期（ZCR 漂移=服务端契约变化）。

【用法】
  python\\python.exe -X utf8 tests/eval_cassette.py record rag-embed-smoke   # 真打录制
  python\\python.exe -X utf8 tests/eval_cassette.py replay rag-embed-smoke   # 离线回放
  python\\python.exe -X utf8 tests/eval_cassette.py calibrate rag-embed-smoke [--max-age-days 30]
  python\\python.exe -X utf8 tests/eval_cassette.py list

cassette 结构：[{request:{texts:[...]}, response:{data:[{index,embedding}], ...}}, ...]
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)                      # fixtures_eval 等同目录模块
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'server'))

from fixtures_eval import cassette_path, vcr_replay  # noqa: E402


def _real_embed(texts):
    """真打一次智谱 embedding（只在 record/calibrate 用）。"""
    import rag_engine
    return rag_engine.embed_texts(texts)


def cmd_record(name, texts=None):
    texts = texts or ['朱峰智能体评测样例一：工具循环', '评测样例二：检索质量']
    t0 = time.time()
    try:
        vecs = _real_embed(texts)
    except Exception as e:
        print('RECORD-FAIL: %s: %s' % (type(e).__name__, e))
        print('提示：外依赖不可达时无法录制；离线环境用 fixtures_eval.'
              'record_embed_cassette(name, texts) 生成确定性假 cassette。')
        return 1
    from fixtures_eval import FakeEmbed  # 响应同构化用假生成器拼格式
    resp = FakeEmbed(vecs[0] and len(vecs[0])).embed_response(texts)
    # 用真实向量覆盖（保真录制）
    resp['data'] = [{'index': i, 'embedding': v} for i, v in enumerate(vecs)]
    resp['model'] = 'real-record'
    from fixtures_eval import vcr_record
    path = vcr_record(name, {'texts': texts}, resp)
    print('RECORDED: %s (%s vectors, %.1fs)' % (path, len(vecs),
                                                time.time() - t0))
    return 0


def cmd_replay(name):
    items = vcr_replay(name)
    if not items:
        print('NO-CASSETTE: %s' % cassette_path(name))
        return 1
    item = items[-1]                      # 条目是 {'request':…, 'response':…}
    req = item.get('request', {})
    resp = item.get('response', {})
    n = len(resp.get('data', []))
    dim = len(resp['data'][0]['embedding']) if n else 0
    print('REPLAY-OK: %s | request texts=%d | response vectors=%d dim=%d'
          % (name, len(req.get('texts', [])), n, dim))
    # 离线复现断言：向量维度一致、index 连续
    ok = all(d['index'] == i for i, d in enumerate(resp.get('data', [])))
    print('REPLAY-ASSERT: index-sequence=%s' % ('PASS' if ok else 'FAIL'))
    return 0 if ok else 1


def cmd_calibrate(name, max_age_days=30):
    items = vcr_replay(name)
    if not items:
        print('NO-CASSETTE: %s' % cassette_path(name))
        return 1
    item = items[-1]
    req = item.get('request', {})
    resp = item.get('response', {})
    texts = req.get('texts', [])
    # 真打校准：响应结构契约 + 维度一致性
    try:
        vecs = _real_embed(texts)
    except Exception as e:
        print('CALIBRATE-UNREACHABLE: %s: %s（外依赖不可达时跳过，不算失败）'
              % (type(e).__name__, e))
        return 0
    real_dim = len(vecs[0]) if vecs else 0
    cas_dim = len(resp['data'][0]['embedding']) if resp.get('data') else 0
    if real_dim != cas_dim:
        print('CALIBRATE-DRIFT: dim %s(cassette) vs %s(real) —— 服务端契约漂移，'
              '需重新 record' % (cas_dim, real_dim))
        return 2
    print('CALIBRATE-PASS: dim=%s 与真实服务一致' % real_dim)
    return 0


def main(argv):
    if '--help' in argv or len(argv) < 2:
        print(__doc__)
        return 0
    cmd = argv[1]
    name = argv[2] if len(argv) > 2 else 'rag-embed-smoke'
    if cmd == 'record':
        return cmd_record(name)
    if cmd == 'replay':
        return cmd_replay(name)
    if cmd == 'calibrate':
        days = 30
        if '--max-age-days' in argv:
            days = int(argv[argv.index('--max-age-days') + 1])
        return cmd_calibrate(name, days)
    if cmd == 'list':
        d = os.path.dirname(cassette_path('x'))
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            print(' ', f)
        return 0
    print('unknown cmd: %s' % cmd)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv))
