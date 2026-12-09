# -*- coding: utf-8 -*-
"""
race_merge.py - race 模式竞速合并（P2 ParaThinker，2026-12-05 alpha，组 collab_1796465452768_a684）
ZF_RACE_N 竞速路数（默认 3）；ZF_RACE_TIMEOUT 单路超时秒（默认 60）。

对标：ParaThinker（论文：同题多路并行采样+择优，利用率>吞吐）；Solomonoff 式多假设并测。
设计：
- race(prompt, n)：同一 goal 并发 N 路独立采样（线程池，各自 _call_llm 全新上下文）；
- judge(answers)：LLM 裁判对 N 份答案排序/合并（失败回退：取最长非空答案）；
- 返回 {merged, answers:[{idx, len, head}], judge_mode}；全部失败返回 None（降级安全）。
"""
import os
import threading

def _cfg(key, dflt):
    try:
        return int(os.environ.get(key, str(dflt)))
    except Exception:
        return dflt


def _one(prompt, out, idx, timeout):
    try:
        from zf3d_commands import _call_llm
        out[idx] = str(_call_llm(prompt, timeout=timeout, max_attempts=1) or '').strip()
    except Exception as e:
        out[idx] = ''
        out['err_%d' % idx] = str(e)[:80]


def judge(prompt, answers):
    """LLM 裁判：合并/择优。失败回退最长答案。"""
    heads = '\n\n'.join('[答案%d]\n%s' % (i + 1, a[:1500]) for i, a in enumerate(answers) if a)
    try:
        from zf3d_commands import _call_llm
        merged = _call_llm(
            '你是裁判。以下是同一问题的 %d 份独立答案。请吸收各份精华，输出一份最终答案'
            '（不要逐份复述，直接给融合后的最佳答案）：\n\n%s' % (len(answers), heads),
            timeout=_cfg('ZF_RACE_TIMEOUT', 60), max_attempts=1)
        if merged and str(merged).strip():
            return str(merged).strip(), 'llm_judge'
    except Exception:
        pass
    best = max(answers, key=len) if answers else ''
    return (best or ''), 'fallback_longest'


def race(prompt, n=None, merge=True):
    """竞速主入口。返回 {merged, answers, judge_mode} 或 None（全败）。"""
    n = n or _cfg('ZF_RACE_N', 3)
    n = max(1, min(n, 6))
    timeout = _cfg('ZF_RACE_TIMEOUT', 60)
    out = {}
    ths = [threading.Thread(target=_one, args=(prompt, out, i, timeout), daemon=True)
           for i in range(n)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(timeout + 10)
    answers = [out.get(i, '') for i in range(n)]
    ok = [a for a in answers if a]
    if not ok:
        return None
    if not merge:
        return {'answers': answers, 'judge_mode': 'no_merge'}
    merged, mode = judge(prompt, ok)
    return {'merged': merged, 'answers': [{'idx': i, 'len': len(a),
            'head': a[:80]} for i, a in enumerate(answers)], 'judge_mode': mode}
