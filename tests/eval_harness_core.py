# -*- coding: utf-8 -*-
"""eval_harness —— 声明式智能体行为评测引擎（delta 2026-12-06 测试基建+eval 车道）。

【定位】对标 OpenAI evals / Anthropic evals 工作流：用声明式 JSON 用例库评测
「智能体行为本身」（工具真实行为、检索质量、性能预算），与单元测试互补——
单测护代码正确性，eval 护行为质量并可建基线做退化检测。

【用例格式】（server/eval_cases/*.json，数组或单对象）
{
  "id": "cron-validate-failclosed",       # 全局唯一
  "category": "tools",                    # 归类统计用
  "desc": "一句话说明",
  "steps": [                              # 顺序执行的小工作流
    {"name": "chk", "op": "call",         # call=模块函数 / call_method=构造类再调方法
     "module": "cron_expr", "func": "validate", "args": ["61 * * * *"],
     "save_as": "r1"}                     # save_as 可选，结果供 asserts/perf 引用
  ],
  "asserts": [                            # path = 步骤名/结果内部路径（.数字=下标 .键=字典键）
    {"path": "chk/$.0", "type": "equals", "value": false}
  ],
  "perf": {"step": "chk", "iterations": 200, "max_ms_per_op": 1.0}   # 可选性能预算
}
断言 type：equals / contains / regex / type / len_gte / len_lte / truthy / falsy

【用法】（工作目录=项目根）
  python\\python.exe -X utf8 server/eval_harness.py                    # 跑全部内置用例
  python\\python.exe -X utf8 server/eval_harness.py --cases <dir|file>  # 自定用例集
  python\\python.exe -X utf8 server/eval_harness.py --baseline          # 对比基线报退化
  python\\python.exe -X utf8 server/eval_harness.py --update-baseline   # 把当前成绩写成基线
  python\\python.exe -X utf8 server/eval_harness.py --json <out.json>   # 报告落盘

【退出码】全过=0；有失败=1；相对基线退化=2（CI 可分级处置）。
零依赖纯标准库；用例全部真跑真实模块（不打桩不 mock）。
"""
import glob
import json
import os
import re
import sys
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for p in (ROOT, os.path.join(ROOT, 'server'), os.path.join(ROOT, 'tools', 'coding', 'backend'),
          os.path.dirname(os.path.abspath(__file__))):  # tests/ 自身：自测用例引用 eval_harness_core
    if p not in sys.path:
        sys.path.insert(0, p)

CASES_DIR = os.path.join(ROOT, 'server', 'eval_cases')
BASELINE_PATH = os.path.join(ROOT, 'server', 'data', 'eval', 'eval-baseline.json')

ASSERT_TYPES = ('equals', 'contains', 'regex', 'type', 'len_gte', 'len_lte', 'truthy', 'falsy',
                'num_gte', 'num_lte',                      # 数字预算断言（成本/延迟门）
                'not_contains', 'any_of',                  # 台账需求#1/#4
                'tool_seq', 'tool_contains', 'tool_count',  # 轨迹断言（工具调用序列）
                'judge')                                    # LLM-as-judge（heuristic rubric 零依赖评分）


# ────────────────────────── 结果路径挖掘 ──────────────────────────
def dig(saved, path):
    """'step_name/$.0.text' → saved['step_name'][0]['text']；$ 即结果本身。
    agent 产物嵌套访问（v6.2 扩展）：'agent/usage' 起头即穿透 saved['agent']
    内部命名空间（usage/results/tools/final/turns），如
    'agent/usage/total_tokens'、'agent/results/ctx.compact/$.ok'。"""
    step, _, rest = path.partition('/')
    if step == 'agent':
        # agent 产物嵌套命名空间（run_agent_case 产出）
        ag = saved.get('agent')
        if isinstance(ag, dict):
            inner, _, tail = rest.partition('/')
            if inner == 'results':
                # results 键含点（工具名 fs.read），再 partition 会切碎 → 手动切
                tool, _, tail2 = tail.partition('/')
                cur = ag['results'][tool]
                rest2 = tail2.lstrip('$.')
                if not rest2:
                    return cur
                for tok in rest2.split('.'):
                    cur = _dig_tok(cur, tok)
                return cur
            cur = ag.get(inner)
            if cur is None:
                raise KeyError('agent.%s not found' % inner)
            rest = tail.lstrip('$.')
            if not rest:
                return cur
            for tok in rest.split('.'):
                cur = _dig_tok(cur, tok)
            return cur
    if step not in saved:
        raise KeyError('path step not found: %s' % path)
    cur = saved[step]
    rest = rest.lstrip('$.')
    if not rest:
        return cur
    for tok in rest.split('.'):
        cur = _dig_tok(cur, tok)
    return cur


def _dig_tok(cur, tok):
    """dig 单 token 下钻（list 下标 / dict 键 / 数字键）。"""
    if isinstance(cur, (list, tuple)):
        return cur[int(tok)]
    if isinstance(cur, dict):
        if tok in cur:
            return cur[tok]
        if tok.isdigit() and int(tok) in cur:
            return cur[int(tok)]  # dict 以 int 为键（如 BM25 行号评分表）
        raise KeyError(tok)
    raise KeyError('cannot dig into %r at %s' % (type(cur).__name__, tok))


def check_assert(saved, a):
    """返回 (ok, detail)。断言失败/路径错误/类型不支持均算 fail，fail-closed。"""
    t = a.get('type')
    if t not in ASSERT_TYPES:
        return False, 'unknown assert type: %r' % t
    try:
        v = dig(saved, a['path'])
    except Exception as e:
        return False, 'path error: %s' % e
    want = a.get('value')
    if t == 'equals':
        return v == want, '%r vs %r' % (v, want)
    if t == 'contains':
        if isinstance(v, str):
            return want in v, '%r in %r?' % (want, v[:80])
        if isinstance(v, (list, dict)):
            return want in v, 'membership'
        return False, 'contains on %s unsupported' % type(v).__name__
    if t == 'not_contains':
        # 台账需求#1：字符串/列表均不支持成员命中
        if isinstance(v, str):
            return str(want) not in v, '%r not in %r?' % (want, v[:80])
        if isinstance(v, (list, dict)):
            return want not in v, 'not-membership'
        return False, 'not_contains on %s unsupported' % type(v).__name__
    if t == 'any_of':
        # 台账需求#4：v ∈ value 列表（枚举合法性）
        allowed = want if isinstance(want, (list, tuple)) else [want]
        return v in allowed, '%r in %s?' % (v, list(allowed))
    if t == 'regex':
        return bool(re.search(str(want), str(v))), '%s ~ %s' % (str(v)[:60], want)
    if t == 'type':
        return type(v).__name__ == want, '%s vs %s' % (type(v).__name__, want)
    if t == 'len_gte':
        try:
            return len(v) >= want, 'len=%s' % len(v)
        except TypeError:
            return False, 'no len'
    if t == 'len_lte':
        try:
            return len(v) <= want, 'len=%s' % len(v)
        except TypeError:
            return False, 'no len'
    if t == 'truthy':
        return bool(v), repr(v)[:60]
    if t == 'falsy':
        return not v, repr(v)[:60]
    if t == 'num_gte':
        try:
            return float(v) >= float(want), '%s >= %s?' % (v, want)
        except (TypeError, ValueError):
            return False, 'not numeric: %r' % (v,)
    if t == 'num_lte':
        try:
            return float(v) <= float(want), '%s <= %s?' % (v, want)
        except (TypeError, ValueError):
            return False, 'not numeric: %r' % (v,)
    if t in ('tool_seq', 'tool_contains'):
        # 轨迹断言：v = agent 步产出的工具调用名序列（list[str]）
        seq = [str(x) for x in (v if isinstance(v, (list, tuple)) else [v])]
        want_seq = [str(x) for x in (want if isinstance(want, (list, tuple)) else [want])]
        if t == 'tool_contains':
            return all(w in seq for w in want_seq), 'seq=%s want⊆=%s' % (seq, want_seq)
        return seq == want_seq, 'seq=%s vs %s' % (seq, want_seq)
    if t == 'tool_count':
        # value=工具名, want=最少出现次数；省略 value 则统计总步数
        seq = [str(x) for x in (v if isinstance(v, (list, tuple)) else [v])]
        n = seq.count(str(want)) if want is not None else len(seq)
        return n >= int(a.get('min', 1)), 'count(%s)=%d' % (want, n)
    if t == 'judge':
        # LLM-as-judge：零依赖启发式 rubric 评分（对标 OpenAI evals graders 的模型弱化版）
        ok, score, detail = judge_rubric(v, a.get('rubric') or {}, a.get('threshold', 0.7))
        return ok, 'judge score=%.2f %s' % (score, detail)
    return False, 'unreachable'


# ────────────────────────── 步骤执行 ──────────────────────────
def _resolve(v, saved):
    """args/kwargs 里的 {'$ref': 步骤名} 替换为该步骤的真实返回值（对象传递）；
    支持 '$ref': 'name.attr.sub' 点路径穿透（台账需求#3：$ref.attr）。"""
    if isinstance(v, dict) and '$ref' in v:
        spec = str(v['$ref'])
        step_name, _, rest = spec.partition('.')
        cur = saved[step_name]
        for attr in (rest.split('.') if rest else []):
            if isinstance(cur, dict):
                cur = cur[attr]
            else:
                cur = getattr(cur, attr)
        return cur
    return v


def _resolve_callable(mod, dotted):
    """module.func / module.Class.method 点路径逐段 getattr（台账需求#2：getattr op）。"""
    target = mod
    for part in str(dotted).split('.'):
        target = getattr(target, part)
    return target


def run_step(step, saved=None):
    """执行单个步骤。op=call → func(*args,**kwargs)，func 支持 dotted 路径；
    construct → Class(*args)；call_method → target($ref 已构造实例) 或
    class+init_args 构造后调方法（method 支持 dotted 路径如 'core.create_table'）。"""
    saved = saved if saved is not None else {}
    op = step.get('op', 'call')
    # call_method+target 分支不需要 module（对象来自 $ref），故 lazy 导入
    mod = __import__(step['module']) if 'module' in step else None
    args = [_resolve(a, saved) for a in step.get('args', [])]
    kwargs = {k: _resolve(v, saved) for k, v in step.get('kwargs', {}).items()}
    if op == 'call':
        return _resolve_callable(mod, step['func'])(*args, **kwargs)
    if op == 'construct':
        return _resolve_callable(mod, step['class'])(*args, **kwargs)
    if op == 'call_method':
        if 'target' in step:
            obj = saved[step['target']]
        else:
            obj = getattr(mod, step['class'])(*[_resolve(a, saved)
                                                for a in step.get('init_args', [])])
        target = obj
        for part in step['method'].split('.'):
            target = getattr(target, part)
        return target(*args, **kwargs)
    raise ValueError('unknown op: %r' % op)


def run_perf(saved, perf):
    """性能预算：重复执行指定步骤，返回 (ok, avg_ms_per_op, detail)。"""
    name = perf['step']
    step = next((s for s in perf.get('_steps', []) if s.get('name') == name), None)
    if step is None:
        return False, None, 'perf step %r not found' % name
    n = max(1, int(perf.get('iterations', 10)))
    t0 = time.time()
    for _ in range(n):
        run_step(step, saved)
    avg_ms = (time.time() - t0) * 1000.0 / n
    cap = float(perf.get('max_ms_per_op', 1e9))
    return avg_ms <= cap, round(avg_ms, 3), 'cap=%s' % cap


# ────────────────────────── LLM-as-judge（零依赖 rubric 评分） ──────────────────────────
def judge_rubric(response, rubric, threshold=0.7):
    """对标 OpenAI evals model-graded / Anthropic rubric 评分的零依赖弱化版：
    用结构化 rubric（必须提及/禁止提及/长度区间/格式要求）对文本响应打分 0~1。
    rubric = {"must_mention": [..], "must_not_mention": [..],
              "min_chars": n, "max_chars": n, "require_json": bool}
    评分 = 满足的硬性项占比；must_not_mention 命中任一直接 0 分。"""
    text = str(response if response is not None else '')
    checks, score_sum, n_items = [], 0.0, 0
    banned = rubric.get('must_not_mention') or []
    for b in banned:
        n_items += 1
        if str(b).lower() in text.lower():
            checks.append('banned-hit:%s' % b)
            return 0.0, 0.0, 'BANNED %r in response' % b  # 一票否决（三元组与正常路径一致）
        score_sum += 1.0  # 未命中违禁词 = 该检查项满足（否则分母虚高，alpha 2026-12-06 修复）
    for kw in (rubric.get('must_mention') or []):
        n_items += 1
        hit = str(kw).lower() in text.lower()
        score_sum += 1.0 if hit else 0.0
        checks.append('%s:%s' % (kw, hit))
    if rubric.get('min_chars'):
        n_items += 1
        ok = len(text) >= int(rubric['min_chars'])
        score_sum += 1.0 if ok else 0.0
        checks.append('min_chars(%d<=%d):%s' % (len(text), rubric['min_chars'], ok))
    if rubric.get('max_chars'):
        n_items += 1
        ok = len(text) <= int(rubric['max_chars'])
        score_sum += 1.0 if ok else 0.0
        checks.append('max_chars(%d<=%d):%s' % (len(text), rubric['max_chars'], ok))
    if rubric.get('require_json'):
        n_items += 1
        try:
            json.loads(text)
            ok = True
        except Exception:
            ok = False
        score_sum += 1.0 if ok else 0.0
        checks.append('json:%s' % ok)
    score = (score_sum / n_items) if n_items else 1.0
    return score >= float(threshold), score, ' '.join(checks) or 'empty rubric->auto-pass'


# ────────────────────────── op=agent 假 LLM 回放轨迹 ──────────────────────────
EMPTY_USAGE = {'prompt_tokens': 0, 'completion_tokens': 0, 'total_tokens': 0, 'latency_ms': 0}

def _usage_add(acc, u):
    """usage 四元组累加（E4：agent 级用例强制记录）。"""
    for k in EMPTY_USAGE:
        acc[k] += int((u or {}).get(k, 0) or 0)

def run_agent_case(case):
    """回放式 agent 评测（对标 Anthropic 假 LLM 轨迹回放 / LangSmith replay）：
    case['agent'] = {"script": [ {"tool":名, "args":{...}, "result":{...} 或
                                   "execute":{step}, "usage":{四元组}} |
                                 {"final_answer":"...", "usage":{...}} ]}
    - result 模式：回放预录结果（零成本，测断言表达力/轨迹逻辑）
    - execute 模式：声明一个标准 step（call/call_method/construct），真跑真实模块
      ——工具真实行为 + 假 LLM 决策轨迹混合验证（不打桩真行为）
    产出 saved['agent'] = {"tools":[名序列], "results":{tool→最终result},
                           "final":末答, "usage":{四元组合计}, "turns":N}
    之后所有断言（含 judge/tool_seq/num_*）都挖 agent/… 路径。"""
    spec = case.get('agent') or {}
    script = spec.get('script') or []
    saved = {'agent': {'tools': [], 'results': {}, 'final': '', 'usage': dict(EMPTY_USAGE), 'turns': 0}}
    ag = saved['agent']
    for i, turn in enumerate(script):
        ag['turns'] = i + 1
        if 'final_answer' in turn:
            ag['final'] = turn['final_answer']
            _usage_add(ag['usage'], turn.get('usage'))
            continue
        tname = turn.get('tool', '?')
        ag['tools'].append(tname)
        if 'execute' in turn:            # 真执行真实模块（与 op=call 同一执行器，零 mock）
            res = run_step(dict(turn['execute'], name=tname), saved)
        else:                            # 回放预录结果
            res = turn.get('result')
        ag['results'][tname] = res
        saved[tname] = res               # 后续步骤可 $ref 引用
        _usage_add(ag['usage'], turn.get('usage'))
    return saved


# ────────────────────────── 用例执行 ──────────────────────────
def run_case(case):
    """返回 {id, category, status: pass|fail|error, details:[...], ms}。"""
    t0 = time.time()
    rec = {'id': case.get('id', '?'), 'category': case.get('category', 'misc'),
           'status': 'pass', 'details': [], 'ms': 0}
    saved = {}
    steps = case.get('steps', [])
    try:
        if case.get('agent'):
            saved = run_agent_case(case)   # op=agent：假LLM回放轨迹 + 可选真执行
            steps = case.get('steps', [])
        for s in steps:
            saved[s.get('name', 'result')] = run_step(s, saved)
        for a in case.get('asserts', []):
            ok, detail = check_assert(saved, a)
            if not ok:
                rec['status'] = 'fail'
                rec['details'].append('ASSERT %s [%s]: %s'
                                      % (a.get('path'), a.get('type'), detail))
        perf = case.get('perf')
        if perf:
            perf['_steps'] = steps
            ok, avg, detail = run_perf(saved, perf)
            if not ok:
                rec['status'] = 'fail'
                rec['details'].append('PERF %s: avg=%sms > cap (%s)'
                                      % (perf.get('step'), avg, detail))
            else:
                rec['details'].append('perf ok: avg=%sms/op (%s)' % (avg, detail))
        # E4：agent 级用例强制记录 usage 四元组（成本四元组报表数据源）
        if case.get('agent'):
            rec['usage'] = dict(saved.get('agent', {}).get('usage') or EMPTY_USAGE)
            if rec['usage'].get('total_tokens', 0) <= 0:
                rec['status'] = 'fail'
                rec['details'].append('USAGE: agent case must record usage tuple')
    except Exception as e:
        rec['status'] = 'error'
        rec['details'].append('%s: %s | %s' % (type(e).__name__, e,
                                               traceback.format_exc(limit=2).splitlines()[-2]))
    rec['ms'] = round((time.time() - t0) * 1000, 1)
    return rec


def load_cases(src):
    """src=目录(取*.json)或单文件。返回 (cases, errors)。"""
    files = (sorted(glob.glob(os.path.join(src, '*.json')))
             if os.path.isdir(src) else [src])
    cases, errors = [], []
    for fp in files:
        try:
            with open(fp, 'r', encoding='utf-8-sig') as f:
                data = json.load(f)
            items = data if isinstance(data, list) else [data]
            for c in items:
                c['_file'] = os.path.relpath(fp, ROOT).replace('\\', '/')
            cases.extend(items)
        except Exception as e:
            errors.append('%s: %s' % (os.path.basename(fp), e))
    ids = [c.get('id') for c in cases]
    dup = {i for i in ids if ids.count(i) > 1}
    if dup:
        errors.append('duplicate case ids: %s' % sorted(dup))
    return cases, errors


# ────────────────────────── 基线对比 ──────────────────────────
def load_baseline():
    if not os.path.exists(BASELINE_PATH):
        return None
    try:
        with open(BASELINE_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return None


def compare_baseline(recs, baseline):
    """返回退化清单：基线 pass 的用例本轮 pass/fail。"""
    reg = []
    for r in recs:
        was = baseline.get('cases', {}).get(r['id'])
        if was is True and r['status'] != 'pass':
            reg.append('%s: pass→%s' % (r['id'], r['status']))
    return reg


def main(argv):
    t0 = time.time()
    cases_dir = CASES_DIR
    if '--cases' in argv:
        cases_dir = argv[argv.index('--cases') + 1]
    cases, load_errors = load_cases(cases_dir)
    recs = [run_case(c) for c in cases]

    npass = sum(1 for r in recs if r['status'] == 'pass')
    nfail = sum(1 for r in recs if r['status'] == 'fail')
    nerr = sum(1 for r in recs if r['status'] == 'error')
    for r in recs:
        mark = {'pass': 'PASS', 'fail': 'FAIL', 'error': 'ERROR'}[r['status']]
        print('[%s] %s (%s, %sms) %s' % (mark, r['id'], r['category'], r['ms'],
                                         '; '.join(r['details'])[:160]))
    for e in load_errors:
        print('[LOAD-ERR]', e)

    reg = []
    baseline = load_baseline()
    if '--baseline' in argv and baseline:
        reg = compare_baseline(recs, baseline)
        for x in reg:
            print('[REGRESSION]', x)

    # E4：成本回归门——agent 级用例总 token 比基线涨超 10% → 黄牌（标记退化）
    total_tokens = sum(int((r.get('usage') or {}).get('total_tokens', 0)) for r in recs)
    cost_regression = []
    if '--baseline' in argv and baseline and baseline.get('total_tokens'):
        bt = int(baseline['total_tokens'])
        if bt > 0 and total_tokens > bt * 1.10:
            cost_regression.append('total_tokens %d -> %d (+%.1f%% > 10%% yellow card)'
                                   % (bt, total_tokens, (total_tokens - bt) * 100.0 / bt))
            print('[COST-REGRESSION]', cost_regression[-1])

    rate = round(npass * 100.0 / len(recs), 1) if recs else 0.0
    print('=' * 60)
    print('EVAL RESULT: cases=%d pass=%d fail=%d error=%d  pass_rate=%s%%  tokens=%d  %s'
          % (len(recs), npass, nfail, nerr, rate, total_tokens,
             'elapsed=%ss' % round(time.time() - t0, 1)))

    # E4：按能力域分层总分卡看板（工具/上下文/恢复/…）
    cat_board = {}
    for r in recs:
        b = cat_board.setdefault(r['category'], {'pass': 0, 'total': 0})
        b['total'] += 1
        if r['status'] == 'pass':
            b['pass'] += 1
    if cat_board:
        print('SCOREBOARD:')
        for cat in sorted(cat_board):
            b = cat_board[cat]
            print('  %-12s %d/%d (%d%%)' % (cat, b['pass'], b['total'],
                                            round(b['pass'] * 100.0 / b['total'])))

    out = {'ts': time.strftime('%Y-%m-%d %H:%M:%S'),
           'summary': {'cases': len(recs), 'pass': npass, 'fail': nfail,
                       'error': nerr, 'pass_rate': rate},
           'total_tokens': total_tokens,
           'scoreboard': cat_board,
           'results': recs, 'load_errors': load_errors, 'regressions': reg,
           'cost_regressions': cost_regression}
    if '--json' in argv:
        jp = argv[argv.index('--json') + 1]
        parent = os.path.dirname(os.path.abspath(jp))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        with open(jp, 'w', encoding='utf-8') as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print('REPORT: %s' % jp)
    if '--update-baseline' in argv:
        parent = os.path.dirname(BASELINE_PATH)
        if not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        with open(BASELINE_PATH, 'w', encoding='utf-8') as f:
            json.dump({'ts': out['ts'],
                       'cases': {r['id']: r['status'] == 'pass' for r in recs},
                       'pass_rate': rate,
                       'total_tokens': total_tokens}, f, ensure_ascii=False, indent=1)
        print('BASELINE-UPDATED: %s' % BASELINE_PATH)

    sys.exit(2 if (reg or cost_regression) else (1 if (nfail or nerr or load_errors) else 0))


if __name__ == '__main__':
    main(sys.argv)
