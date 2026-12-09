# -*- coding: utf-8 -*-
"""第6步·接真 alpha线：真实问题考古评测器（run_real.py）

水源：6.1 社区版本机真实对话库（用户本人与 AI 的 19,758 条真实对话）。
方法（考古评测，零 LLM 成本）：
  1) 从真实对话提取真人提问（role=user），清洗为样本池 real_questions.json；
  2) 用 Matrix 五步基线纸（paper.py 词面 + paper_semantic.py 语义兜底）
     对每个真人问题做 lookup，判定四态：exact/semantic/miss_too_new/miss_intent；
  3) 报告四态分布 + 延迟——首次量化「真实人类语言 vs 纸」的接得住比例。

诚实边界：本步只评估"纸对真人问题的召回形态分布"，不评判答案正确性
（规则是否答对属后续 live 接入时人工确认环）。样本含用户隐私，落盘目录
matrix/runs/real_*  进 .gitignore（既有 /private/ 之外的隐私面）。
"""
import json, os, re, sqlite3, sys, time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

CHAT_DB = r'E:\朱峰智能体无限\朱峰社区智能体无限_6.1.0\private\db\zf3d_chat.db'
RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'runs')

# ── 真人问题清洗规则 ────────────────────────────────────────────
MIN_LEN = 4          # 少于4字的「嗯」「好」不是知识查询
MAX_LEN = 120        # 超长多为粘贴文本/任务描述，不是问句
QUESTION_MARKERS = ('什么', '怎么', '如何', '为什么', '为啥', '哪', '吗', '？',
                    '?', '几', '多少', '谁', '何时', '啥')


def is_human_question(text):
    """启发式：真人知识型提问 = 问句形态 + 长度合理 + 排除指令问候语。"""
    t = (text or '').strip()
    if not (MIN_LEN <= len(t) <= MAX_LEN):
        return False
    # 纯指令/问候/确认（对纸评估是噪声）
    noise_heads = ('你好', '您好', 'hi', 'hello', '好的', '继续', '收到', '谢谢',
                   '请', '帮我', '帮我', '检查', '修复', '重启', '运行', '执行',
                   '打开', '关闭', '看看', '看一下', '试试', '测试')
    low = t.lower()
    if any(low.startswith(h) for h in noise_heads):
        return False
    return any(m in t for m in QUESTION_MARKERS)


def extract_real_questions(limit=200):
    """从真实对话库提取真人问题（在线+归档），按时间倒序取最近的。"""
    qs = []
    con = sqlite3.connect(CHAT_DB)
    cur = con.cursor()
    for table in ('chat_history', 'chat_history_archive'):
        try:
            cur.execute(
                f"SELECT content, created_at FROM {table} "
                f"WHERE role='user' ORDER BY id DESC LIMIT 30000")
            for content, ts in cur.fetchall():
                if is_human_question(content):
                    qs.append({'q': content.strip(), 'src': table, 'ts': ts})
        except sqlite3.OperationalError as e:
            print(f'[warn] {table}: {e}')
    con.close()
    # 去重（同问题多次问只算一次——真人重复问法本身就是纸该接住的证据，记频次）
    freq = {}
    for item in qs:
        key = item['q']
        if key in freq:
            freq[key]['freq'] += 1
        else:
            freq[key] = dict(item, freq=1)
    pool = sorted(freq.values(), key=lambda x: -x['freq'])
    return pool[:limit]


def load_papers():
    from paper import Paper
    from paper_semantic import SemanticPaper
    base = Paper(os.path.join(RUNS, '_real_baseline_paper.json'))
    sem = SemanticPaper(os.path.join(RUNS, '_real_semantic_paper.json'))
    return base, sem


def classify(q, base, sem):
    """四态判定：exact(词面)/semantic(语义兜底)/miss_too_new(纸外新知)/miss_intent(意图分流)。
    接口真源：base.lookup→(answer, hit_bool)；sem.lookup→(answer|None, source∈exact|semantic|miss)。"""
    t0 = time.perf_counter()
    _a, hit = base.lookup(q)
    if hit:
        return 'exact', time.perf_counter() - t0, None
    t0 = time.perf_counter()
    _ans, src = sem.lookup(q)
    dt = time.perf_counter() - t0
    if src == 'semantic':
        return 'semantic', dt, getattr(sem, 'last_semantic', None)
    if src == 'exact':  # 词面精确命中（只可能因 _key 差异早于 base 命中）
        return 'exact', dt, getattr(sem, 'last_semantic', None)
    # miss 细分：意图门拦的算 miss_intent（正当分流），其余算纸外新知
    info = getattr(sem, 'last_semantic', None) or {}
    if info.get('block') == 'intent':
        return 'miss_intent', dt, info
    return 'miss_too_new', dt, info


def main():
    os.makedirs(RUNS, exist_ok=True)
    pool = extract_real_questions(limit=200)
    print(f'真人问题样本池：{len(pool)} 条（去重后，含频次）')

    base, sem = load_papers()
    # 基线纸先装上 Matrix 五步的全部现有知识（qa_bank 30题规则表）
    bank = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'qa_bank.json'), encoding='utf-8'))
    for it in bank['items']:
        base.learn(it['q'], it['a'])
        sem.learn(it['q'], it['a'])
    print(f'纸内已有规则：{len(base.rules)} 条（qa_bank 全量 30 题）')

    counts = Counter()
    lat = {'exact': [], 'semantic': []}
    details = []
    for item in pool:
        q = item['q']
        state, dt, info = classify(q, base, sem)
        counts[state] += 1
        if state in lat:
            lat[state].append(dt * 1000)
        details.append({'q': q, 'freq': item['freq'], 'src': item['src'],
                        'state': state, 'dt_ms': round(dt * 1000, 3),
                        'match': (info or {}).get('matched')})
        print(f"  [{state:>11}] {dt*1000:7.2f}ms  {q[:60]}")

    n = len(pool)
    report = {
        'meta': {
            'step': '第6步·接真 alpha线：真实问题考古评测',
            'source_db': CHAT_DB,
            'n_user_msgs_scanned': None,   # 由探针另行统计
            'sample_pool': n,
            'paper_rules': len(base.rules),
        },
        'distribution': dict(counts),
        'rates': {
            'paper_take_rate': round((counts['exact'] + counts['semantic']) / n, 4),
            'exact_rate': round(counts['exact'] / n, 4),
            'semantic_rate': round(counts['semantic'] / n, 4),
            'too_new_rate': round(counts['miss_too_new'] / n, 4),
            'intent_rate': round(counts['miss_intent'] / n, 4),
        },
        'latency_ms': {
            'exact_p50': round(sorted(lat['exact'])[len(lat['exact']) // 2], 4) if lat['exact'] else None,
            'semantic_p50': round(sorted(lat['semantic'])[len(lat['semantic']) // 2], 4) if lat['semantic'] else None,
        },
        'details': details,
    }
    from datetime import datetime
    run_id = datetime.now().strftime('real_%Y%m%d_%H%M%S')
    out = os.path.join(RUNS, run_id)
    os.makedirs(out, exist_ok=True)
    json.dump(report, open(os.path.join(out, 'report.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)
    json.dump(pool, open(os.path.join(out, 'pool.json'), 'w', encoding='utf-8'),
              ensure_ascii=False, indent=2)
    print(f"\n===== 第6步考古评测 {run_id} =====")
    print(f"接得住率(paper take rate)：{report['rates']['paper_take_rate']*100:.1f}%")
    for k, v in report['rates'].items():
        if k != 'paper_take_rate':
            print(f"  {k}: {v*100:.1f}%")
    print(f"落盘：{out}")


if __name__ == '__main__':
    main()
