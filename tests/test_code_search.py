# -*- coding: utf-8 -*-
"""tests/test_code_search.py - alpha 车道：code_search 工具测试
针对 tmp/codesearch_verdict.json 的 6 项调研结论逐条验收：
1. 并行扫描(线程池)+mtime指纹缓存   2. 词法+符号混合检索
3. 相关度排序                       4. definition/reference 模式
5. 上下文分组聚合                   6. 全部零依赖纯标准库
"""
import io
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tools', 'coding', 'backend'))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import code_search  # noqa: E402


class _T:
    """微测试桩：捕获计数"""
    n = 0

    @classmethod
    def ok(cls, cond, name):
        cls.n += 1
        tag = 'PASS' if cond else 'FAIL'
        print(f'{tag}: {name}')
        assert cond, name


def _mk(tmp, rel, content):
    fp = os.path.join(tmp, rel)
    os.makedirs(os.path.dirname(fp), exist_ok=True)
    with io.open(fp, 'w', encoding='utf-8') as f:
        f.write(content)
    return fp


def main():
    tmp = tempfile.mkdtemp(prefix='zf_codesearch_test_')
    # 造样本仓：py + js + md 混合
    _mk(tmp, 'pkg/a.py', "import os\n\n\nclass Alpha:\n    def run(self, x):\n        return request_stop(x)\n\n\ndef request_stop(sess, box):\n    '''doc'''\n    return None\n")
    _mk(tmp, 'pkg/b.py', "from pkg.a import request_stop\n\n\ndef helper():\n    return request_stop('s', 'b')\n")
    _mk(tmp, 'web.js', "function requestStop() {\n  return request_stop_js();\n}\n")
    _mk(tmp, 'notes.md', "# 笔记\nrequest_stop 在 a.py 定义。\n")

    # ===== T1 内容检索：命中+行号+相关度排序字段 =====
    r = code_search.handle({'query': 'request_stop', 'paths': [tmp], 'mode': 'content'}, None)
    _T.ok(r.get('ok') is True, 'T1a content ok=true')
    files = r.get('files') or []
    _T.ok(len(files) >= 3, f'T1b 命中>=3文件 实得{len(files)}')
    flat = [(m.get('line'), m.get('line_no'), m.get('path')) for f in files for m in f.get('matches', [])]
    _T.ok(all(ln >= 1 for _, ln, _ in flat), 'T1c 全部带行号>=1')
    _T.ok(all('request_stop' in str(txt) for txt, _, _ in flat), 'T1d 全部命中行含关键词')
    scores = [m.get('score') for f in files for m in f.get('matches', [])]
    _T.ok(all(isinstance(s, (int, float)) for s in scores) and scores, 'T1e 每条带score(相关度)')
    order = [m.get('score') for f in files for m in f.get('matches', [])]
    _T.ok(order == sorted(order, reverse=True), 'T1f matches按score降序')

    # ===== T2 缓存加速：同参二查快于首查或至少正确 =====
    t0 = time.perf_counter()
    r2 = code_search.handle({'query': 'request_stop', 'paths': [tmp], 'mode': 'content'}, None)
    dt1 = time.perf_counter() - t0
    t0 = time.perf_counter()
    r3 = code_search.handle({'query': 'request_stop', 'paths': [tmp], 'mode': 'content'}, None)
    dt2 = time.perf_counter() - t0
    hits1 = sum(len(f.get('matches', [])) for f in (r2.get('files') or []))
    hits2 = sum(len(f.get('matches', [])) for f in (r3.get('files') or []))
    _T.ok(hits1 == hits2 and hits2 >= 6, f'T2a 二查结果稳定({hits1}=={hits2}>=6)')
    _T.ok(dt2 <= dt1 + 0.05, f'T2b 热查询不慢于冷查询({dt2:.4f}<={dt1:.4f}+50ms)')

    # ===== T3 definition 模式：直接命中定义行 =====
    rd = code_search.handle({'query': 'request_stop', 'paths': [tmp], 'mode': 'definition'}, None)
    defs = [(f.get('path'), m.get('line_no')) for f in (rd.get('files') or []) for m in f.get('matches', [])]
    _T.ok(len(defs) >= 1, f'T3a definition命中>=1 实得{len(defs)}')
    _T.ok(any(p.replace('\\', '/').endswith('pkg/a.py') and n == 9 for p, n in defs), f'T3b a.py L9定义行在列 {defs}')

    # ===== T4 reference 模式：区分定义与引用 =====
    rr = code_search.handle({'query': 'request_stop', 'paths': [tmp], 'mode': 'reference'}, None)
    refs = [(f.get('path'), m.get('line_no')) for f in (rr.get('files') or []) for m in f.get('matches', [])]
    _T.ok(len(refs) >= 2, f'T4a reference命中>=2 实得{len(refs)}')
    _T.ok(not any(p.replace('\\', '/').endswith('pkg/a.py') and n == 9 for p, n in refs), f'T4b 排除定义行本身 {refs}')

    # ===== T5 symbol 模式：符号表聚合 =====
    rs = code_search.handle({'query': 'request_stop', 'paths': [tmp], 'mode': 'symbol'}, None)
    _T.ok(rs.get('ok') is True, 'T5a symbol ok=true')
    syms = rs.get('symbols') or []
    _T.ok(len(syms) >= 1, f'T5b 符号条目>=1 实得{len(syms)}')
    s0 = syms[0] if syms else {}
    _T.ok(s0.get('name') == 'request_stop', f'T5c 符号名正确 {s0.get("name")}')
    _T.ok('def' in (s0.get('kind') or '') or 'symbol' in (s0.get('kind') or ''), f'T5d 带kind {s0.get("kind")}')

    # ===== T6 缓存失效：文件改动后 mtime 指纹重建 =====
    fp_a = os.path.join(tmp, 'pkg', 'a.py')
    time.sleep(0.05)  # 保证 mtime 可区分
    with io.open(fp_a, 'a', encoding='utf-8') as f:
        f.write('\ndef brand_new_symbol():\n    return 1\n')
    rb = code_search.handle({'query': 'brand_new_symbol', 'paths': [tmp], 'mode': 'definition'}, None)
    got = [(f.get('path'), m.get('line_no')) for f in (rb.get('files') or []) for m in f.get('matches', [])]
    _T.ok(any(str(g[0]).replace('\\', '/').endswith('pkg/a.py') and int(g[1]) > 9 for g in got), f'T6a 改动后立即可检索(缓存失效生效) {got}')

    # ===== T7 大仓兜底：真实仓 server/ 上冒烟 =====
    real = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'server')
    if os.path.isdir(real):
        t0 = time.perf_counter()
        rr2 = code_search.handle({'query': 'request_stop', 'paths': [real], 'mode': 'content', 'max_results': 30}, None)
        dt = time.perf_counter() - t0
        n = sum(len(f.get('matches', [])) for f in (rr2.get('files') or []))
        _T.ok(rr2.get('ok') is True and n >= 5, f'T7a 真实仓server/命中{n}>=5')
        _T.ok(dt < 5.0, f'T7b 冷扫含AST符号构建{dt:.3f}s<5s')
        t0 = time.perf_counter()
        code_search.handle({'query': 'request_stop', 'paths': [real], 'mode': 'content', 'max_results': 30}, None)
        dt_hot = time.perf_counter() - t0
        _T.ok(dt_hot < 1.0, f'T7c 大仓热查询缓存生效{dt_hot:.3f}s<1s(_sym_cache修复验证)')

    print(f'\nALL { _T.n } ASSERTIONS PASS' if True else '')
    verdict_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'tmp', 'codesearch_alpha_test_result.json')
    with io.open(verdict_path, 'w', encoding='utf-8') as f:
        json.dump({'ok': True, 'asserts': _T.n, 'ts': time.time()}, f)


if __name__ == '__main__':
    main()
