# -*- coding: utf-8 -*-
"""第6步·接真 alpha线第二刀：真实对话流回放实验（run_live.py）

水源升级：不只取真人问题，还取 AI 当时的真实回答——构成真实 QA 对。
（6.1 库 chat_history+archive：role=user 提问 + 紧随的 role=assistant 回答）

实验设计（预注册，数字不重来）：
  1) 提取真实 QA 对，按 id 时间序切两半：前半=学习期，后半=测试期；
  2) 学习期：每个 QA 对蒸馏上纸（trigger=真人问题, answer=真实回答首句）——
     模拟「白天 LLM 答过、夜间蒸馏上纸」的母体闭环，零 LLM 成本（真值取自库）；
  3) 测试期：后半真人问题逐条查纸，报四态分布；
  4) 对照：空纸基线（第1天）vs 蒸馏纸（学习后）。

判据（PASS 全真才过，任何 FAIL 留档不许重跑改数字）：
  C1 蒸馏后规则数>0；
  C2 测试期接得住率(蒸馏) > 0%（空纸基线必然 0%）；
  C3 真人重复问题接住率 100%：测试期问题若词面=学习期某问题（去重归一后相同），
     必须 exact 命中——真人同一句话问两遍，纸必须第二遍零 LLM；
  C4 语义兜底不误报：semantic 命中的样本，其 top 匹配规则与问题共享核心词
     （cov≥0.5 才算"合理近似"，否则计入可疑误报，上限 2 条全记录）。

诚实边界：answer 取真实回答首句是"蒸馏近似"，不代表完整回答质量；
本实验测的是「检索接得住」不是「答得好」。
"""
import json, os, sqlite3, sys, time
from collections import OrderedDict
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from run_real import is_human_question, CHAT_DB, RUNS
from paper import Paper
from paper_semantic import SemanticPaper

MAX_ANS = 120          # 规则应对截断长度（首句近似）
LEARN_SPLIT = 0.5      # 前一半学习 / 后一半测试


def extract_qa_pairs(max_pairs=600):
    """提取真实 QA 对：user 问题 + 同 session 内紧随的 assistant 回答。"""
    pairs = []
    con = sqlite3.connect(CHAT_DB)
    cur = con.cursor()
    for table in ('chat_history', 'chat_history_archive'):
        try:
            cur.execute(
                f"SELECT id, session_id, role, content FROM {table} "
                f"WHERE role IN ('user','assistant') ORDER BY id ASC LIMIT 60000")
            rows = cur.fetchall()
        except sqlite3.OperationalError as e:
            print(f'[warn] {table}: {e}')
            continue
        pending_q = None   # (id, question)
        for rid, sid, role, content in rows:
            c = (content or '').strip()
            if not c:
                continue
            if role == 'user':
                if is_human_question(c):
                    pending_q = (rid, c)
                else:
                    pending_q = None
            else:  # assistant
                if pending_q is not None:
                    qid, q = pending_q
                    first_line = next((ln.strip() for ln in c.splitlines() if ln.strip()), '')
                    ans = first_line[:MAX_ANS]
                    if ans:
                        pairs.append({'qid': qid, 'q': q, 'a': ans, 'src': table})
                    pending_q = None
    con.close()
    # 按 qid 全局排序后切学习/测试期
    pairs.sort(key=lambda x: x['qid'])
    # 去重问题（保留首个回答）：真人重复问在学习期算一次蒸馏，测试期重复=天然回归集
    seen = OrderedDict()
    for p in pairs:
        seen.setdefault(p['q'], p)
    uniq = list(seen.values())
    split = int(len(uniq) * LEARN_SPLIT)
    learn, test = uniq[:split], uniq[split:]
    return learn, test, uniq


def first_line_of(s):
    return next((ln.strip() for ln in (s or '').splitlines() if ln.strip()), '')


def main():
    learn, test, uniq = extract_qa_pairs()
    print(f'真实 QA 对：{len(uniq)} 条（去重） → 学习期 {len(learn)} / 测试期 {len(test)}')

    # ── 空纸基线（第1天：纸刚初始化，什么都不会）───────────────
    base0 = Paper(os.path.join(RUNS, '_live_base_day0.json'))
    sem0 = SemanticPaper(os.path.join(RUNS, '_live_sem_day0.json'))
    hit0 = 0
    for p in test:
        _, hit = base0.lookup(p['q'])
        if hit:
            hit0 += 1
    baseline_rate = hit0 / len(test) if test else 0.0

    # ── 学习期蒸馏上纸（模拟夜间工厂：真人问过+LLM答过 → 规则固化）──
    base = Paper(os.path.join(RUNS, '_live_base.json'))
    sem = SemanticPaper(os.path.join(RUNS, '_live_sem.json'))
    for p in learn:
        base.learn(p['q'], p['a'], source='distill_real')
        sem.learn(p['q'], p['a'], source='distill_real')
    c1 = base.size() > 0
    print(f'C1 蒸馏规则数：{base.size()} → {"PASS" if c1 else "FAIL"}')

    # ── 测试期：逐条查纸 ────────────────────────────────────────
    learn_norm = {''.join(str(p['q']).lower().split()) for p in learn}
    from collections import Counter
    counts = Counter()
    dup_hit, dup_total = 0, 0
    sem_hits_suspect = []
    sem_hits_ok = 0
    lat = []
    for p in test:
        norm = ''.join(str(p['q']).lower().split())
        repeated = norm in learn_norm
        if repeated:
            dup_total += 1
        t0 = time.perf_counter()
        _, hit = base.lookup(p['q'])
        if hit:
            counts['exact'] += 1
            lat.append((time.perf_counter() - t0) * 1000)
            if repeated:
                dup_hit += 1
            continue
        t0 = time.perf_counter()
        _ans, src = sem.lookup(p['q'])
        lat.append((time.perf_counter() - t0) * 1000)
        info = getattr(sem, 'last_semantic', None) or {}
        if src == 'semantic':
            counts['semantic'] += 1
            cov = info.get('cov') or 0.0
            if cov >= 0.5:
                sem_hits_ok += 1
            else:
                sem_hits_suspect.append({'q': p['q'], 'matched': info.get('matched'),
                                         'sim': info.get('sim'), 'cov': cov})
        elif src == 'exact':
            counts['exact'] += 1
            if repeated:
                dup_hit += 1
        else:
            block = info.get('block')
            counts['miss_intent' if block == 'intent' else 'miss_too_new'] += 1

    n_test = len(test)
    take = counts['exact'] + counts['semantic']
    take_rate = take / n_test if n_test else 0.0
    c2 = take_rate > 0.0
    dup_rate = dup_hit / dup_total if dup_total else None   # 无重复问题时此判据 vacuous=True
    c3 = (dup_rate == 1.0) if dup_total else True
    c4 = len(sem_hits_suspect) <= 2
    lat_sorted = sorted(lat)
    p50 = lat_sorted[len(lat_sorted) // 2] if lat_sorted else 0.0

    checks = {'C1_rules_gt0': c1, 'C2_take_rate_gt0': c2,
              'C3_repeat_100pct': c3, 'C4_sem_suspect_le2': c4}
    report = {
        'meta': {'step': '第6步·live回放实验：真实对话流×夜间蒸馏×接住率',
                 'source_db': CHAT_DB, 'qa_pairs_uniq': len(uniq),
                 'learn_n': len(learn), 'test_n': n_test,
                 'answer_approx': f'真实回答首句截断{MAX_ANS}字'},
        'baseline_day0_take_rate': round(baseline_rate, 4),
        'after_distill': {'distribution': dict(counts),
                          'take_rate': round(take_rate, 4),
                          'repeat_total': dup_total, 'repeat_hit': dup_hit,
                          'repeat_rate': round(dup_rate, 4) if dup_rate is not None else None,
                          'sem_ok': sem_hits_ok, 'sem_suspect': sem_hits_suspect,
                          'latency_p50_ms': round(p50, 3)},
        'checks': checks,
        'verdict': 'PASS' if all(checks.values()) else 'FAIL',
    }
    run_id = datetime.now().strftime('live_%Y%m%d_%H%M%S')
    out = os.path.join(RUNS, run_id)
    os.makedirs(out, exist_ok=True)
    json.dump(report, open(os.path.join(out, 'report.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)
    print(f"\n===== 第6步 live 回放 {run_id} =====")
    print(f"空纸基线接住率：{baseline_rate*100:.1f}%")
    print(f"蒸馏后接住率：{take_rate*100:.1f}%（exact {counts['exact']} / semantic {counts['semantic']}）")
    print(f"真人重复问题接住：{dup_hit}/{dup_total}" + (f" = {dup_rate*100:.0f}%" if dup_total else "（测试期无重复问题，判据空真）"))
    print(f"语义兜底合理近似 {sem_hits_ok} / 可疑 {len(sem_hits_suspect)}")
    print(f"延迟 p50：{p50:.2f}ms")
    for k, v in checks.items():
        print(f"  {k}: {'PASS' if v else 'FAIL'}")
    print(f"总判：{report['verdict']}  落盘：{out}")


if __name__ == '__main__':
    main()
