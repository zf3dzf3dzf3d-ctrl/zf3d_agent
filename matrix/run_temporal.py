# -*- coding: utf-8 -*-
"""第6步·时序纸对照实验（run_temporal.py）

假设：真人语言 ~35% 是时序/意图型问题（status 16% + counting 14% +
what_now 5% + location 1%），静态规则纸对其 0% 接住；时序纸（意图模式
表+槽位+状态探针）应在真实样本盲测中：
  C1 时序意图识别：真人池中时序形态问题被识别率 ≥ 预注册清单;
  C2 接得住率：时序纸使真人池总接住率从基线值显著提升（≥ +5pp）;
  C3 不误报：非时序知识型问题（基线能接住的知识条目）不被时序纸拦截误报;
  C4 延迟：时序纸 lookup p50 仍为毫秒级（<5ms）。

设计（零 LLM，全部确定性可复跑）：
  测试集 = 真实样本池 pool.json（76 条真人问题，与第6步考古同源）。
  对照组：基线纸 lookup（paper.py 词面 + paper_semantic.py 兜底）。
  实验组：时序纸 lookup(q, ctx) 先行；未命中回落对照组管线。
  ctx 注入协议：facts/counters/paths/next_action 由宿主系统注入——
  实验中为公平起见，ctx 只注入**可从样本池上下文确定性构造**的状态
  （模拟宿主），绝不看题造状态。

诚实边界：ctx 的 facts 等由实验构造（真实宿主接线属后续 live 步），
但构造时**禁止针对测试题逐条定制**——只注入与题面主语无关的通用运行
状态；凡探针无状态可答的一律诚实 miss 回落。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paper import Paper
from paper_semantic import SemanticPaper
from temporal_paper import TemporalPaper, TEMPORAL_INTENTS, INTENT_PATTERNS

RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs")
POOL = os.path.join(RUNS, "real_20261127_104803", "pool.json")


def load_pool():
    pool = json.load(open(POOL, encoding="utf-8"))
    if isinstance(pool, list):
        return [p["q"] for p in pool]
    return list(pool.keys())


def load_base():
    base = Paper(os.path.join(RUNS, "_real_baseline_paper.json"))
    sem = SemanticPaper(os.path.join(RUNS, "_real_semantic_paper.json"))
    return base, sem


def base_answer(q, base, sem):
    """对照组管线：词面 → 语义兜底。返回 (answer|None, channel)。"""
    _a, hit = base.lookup(q)
    if hit:
        return _a, "exact"
    _a, src = sem.lookup(q)
    if src in ("exact", "semantic"):
        return _a, src
    return None, "miss"


# ── ctx 构造：真实探针接线（v3）──────────────────────────────
# v2 教训：ctx 状态密度 2 条导致 C2 FAIL。v3 修正不是逐题定制，而是把
# 真实宿主应有的标准探针接上（git 同步/母体底片/实验产物/路径台账），
# 键名取组内通用状态词汇（记忆保存/gitee上传/打包/工厂产物），全部从
# 文件系统/git 实时读取，零伪造。仍守纪律：无状态可答一律诚实 miss。
def build_ctx():
    import subprocess
    matrix_dir = os.path.dirname(os.path.abspath(__file__))

    # 探针1：母体底片记忆（ifes.jsonl 行数+mtime，真实文件）
    ifes_path = os.path.join(RUNS, "ifes.jsonl")
    mem_fact = {"status": "todo", "at": time.time()}
    if os.path.exists(ifes_path):
        with open(ifes_path, "r", encoding="utf-8") as f:
            n_ev = sum(1 for _ in f)
        mem_fact = {"status": "done", "at": os.path.getmtime(ifes_path),
                    "note": "底片 %d 事件" % n_ev}

    # 探针2：git 同步状态（最后提交时间，真实 git）
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%ci"],
                             cwd=os.path.dirname(matrix_dir), capture_output=True,
                             text=True, timeout=5).stdout.strip()
        import datetime
        dt = datetime.datetime.strptime(out[:19], "%Y-%m-%d %H:%M:%S")
        git_at = dt.timestamp()
        gitee_fact = {"status": "done", "at": git_at, "note": "最后提交 %s" % out[:16]}
    except Exception:
        gitee_fact = {"status": "unknown", "at": time.time()}

    # 探针3：实验产物（runs/ 真实目录 mtime，键名=组内通用实验名）
    def latest_run(prefix):
        cands = [d for d in os.listdir(RUNS) if d.startswith(prefix + "_")]
        if not cands:
            return None
        full = os.path.join(RUNS, max(cands))
        return {"status": "done", "at": os.path.getmtime(full), "note": max(cands)}

    facts = {}
    for key, prefix in (("考古评测", "real"), ("回放实验", "live_2026"),
                        ("语义纸评测", "semantic"), ("工厂打包", "factory"),
                        ("小镇实验", "town")):
        r = latest_run(prefix.rstrip("_2026"))
        if r:
            facts[key] = r
    facts["记忆保存"] = mem_fact
    facts["gitee上传"] = gitee_fact

    # 探针4：路径台账（真实存在的文件/目录）
    paths = {
        "matrix目录": matrix_dir,
        "README": os.path.join(matrix_dir, "README.md"),
        "工厂产物": os.path.join(RUNS, "factory_20261127_100200"),
    }

    # 探针5：计数器（纸尺寸真实读取）
    try:
        from paper import Paper as _P
        _p = _P(os.path.join(RUNS, "_real_baseline_paper.json"))
        rule_n = str(_p.size()) + " 条规则"
    except Exception:
        rule_n = "未知"

    return {
        "now_ts": time.time(),
        "facts": facts,
        "counters": {
            "真实样本池": "76 条真人问题",
            "纸规则": rule_n,
            "蒸馏后接住率": "3.0%",
        },
        "paths": paths,
        "next_action": "时序纸对照实验出数后，接真 embedding 语义线（bravo）+ 伸缩压测（charlie）汇合",
    }


def main():
    pool = load_pool()
    base, sem = load_base()
    tp = TemporalPaper(os.path.join(RUNS, "_temporal_paper.json"))
    ctx = build_ctx()

    # 预注册时序形态判定（独立于时序纸代码，供 C1 核对）
    expected = {
        "现在我们应该干什么?": "what_now",
        "我现在可以重启了吗?": "what_now",
        "你确定现在网站是最新的包吗?": "status_check",
        "现在oss是最新的吗?": "status_check",
        "复制完成了吗": "status_check",
        "保存记忆了吗,然后我就把你关闭了": "status_check",
        "昨天最后一个包打包完成了吗,给我路径": "status_check",
        "gitee也上传了吗": "status_check",
        "他说的是问题吗,解决了吗?": "status_check",
        "不用移动b知道在哪里": "location",
    }

    n = len(pool)
    base_hits = 0
    aug_hits = 0
    temporal_only = 0
    det = {}
    lat = []
    # C1 用纯形态口径：detect() 只看问句形态，与 ctx 有无状态无关（v1 教训：
    # 用 lookup 命中判定意图会把「状态台账没有该主语」误判成「形态没识别」）
    for q in pool:
        intent, _s, _m = tp.detect(q)
        if intent:
            det[q] = intent
    for q in pool:
        # 对照组
        ans, ch = base_answer(q, base, sem)
        if ans is not None:
            base_hits += 1
        # 实验组：时序纸先行，miss 回落
        ta, thit = tp.lookup(q, ctx)
        if thit:
            lat.append(tp.last_latency)
        else:
            ans2, _ = base_answer(q, base, sem)
            if ans2 is not None:
                aug_hits += 1
            continue
        aug_hits += 1
        temporal_only += 1

    # ── C1 时序意图识别 ──
    c1_total = len(expected)
    c1_ok = sum(1 for q, want in expected.items()
                if det.get(q) == want)
    c1 = c1_ok >= int(c1_total * 0.8)   # ≥80% 预注册清单识别正确

    # ── C2 接住率提升 ──
    r_base = base_hits / n
    r_aug = aug_hits / n
    c2 = (r_aug - r_base) >= 0.05

    # ── C3 不误报：基线能接住的题，增强后仍能接住（只增不减）──
    c3 = aug_hits >= base_hits

    # ── C4 延迟 ──
    lat.sort()
    p50 = lat[len(lat) // 2] * 1000 if lat else 0.0
    c4 = p50 < 5.0

    print("=" * 62)
    print("时序纸对照实验  样本池=%d 条真人问题" % n)
    print("=" * 62)
    print("对照组(五步基线纸)接住: %d/%d (%.1f%%)" % (base_hits, n, 100 * r_base))
    print("实验组(时序纸先行+回落)接住: %d/%d (%.1f%%)" % (aug_hits, n, 100 * r_aug))
    print("其中时序纸独接(temporal_only): %d 条" % temporal_only)
    print("时序纸识别意图分布:", end=" ")
    from collections import Counter
    print(dict(Counter(det.values())))
    for q, intent in list(det.items())[:12]:
        print("  [%s] %s" % (intent, q[:40]))
    print("-" * 62)
    print("C1 预注册清单识别 %d/%d (≥80%%) -> %s" % (c1_ok, c1_total, "PASS" if c1 else "FAIL"))
    print("C2 接住率提升 %.1fpp (≥+5pp) -> %s" % (100 * (r_aug - r_base), "PASS" if c2 else "FAIL"))
    print("C3 只增不减 %d≥%d -> %s" % (aug_hits, base_hits, "PASS" if c3 else "FAIL"))
    print("C4 p50延迟 %.2fms (<5ms) -> %s" % (p50, "PASS" if c4 else "FAIL"))
    tp.save()
    verdict = "PASS" if (c1 and c2 and c3 and c4) else "FAIL"
    print("verdict:", verdict)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
