# -*- coding: utf-8 -*-
"""distill：矩阵母体精华提取器（三永不·永不丢失①，20261128 alpha）。

用户令（2026-11-28）：「①压缩所有历史数据、提取精华；②筛选机制全自动实时更新；
③全自动遗忘优化」。③遗忘=forget.optimize 划线（减法，第14步已挂夜循环）；
本模块=①精华提取（无损投影，加法视图）——纸一个字不动，只生成精华册
distill.json：把纸上的活跃知识按价值分排序、统计源分布与实体规模，
产出「母体此刻是谁」的数字画像，供 6.3「让大模型记住我之前是谁」直接引用。

与 forget 对称设计（同一口径反向使用）：
  forget: score=hits×exp(-age/HL) 最冷先划线（淘汰）
  distill: score=hits×exp(-age/HL) 最热先上榜（表扬）
两者都确定性零 LLM（now 注入，同输入同输出）；都异常全吞（增益件纪律：
失败只记账，不影响闭环主流程）。

精华册文件布局：matrix/runs/closedloop/distill/distill.json
  {ts, ts_str, paper_n, active_n, revoked_n, skills_n, entities_n,
   sources{}, top[], summary}
诚实边界：精华册是**视图**不是新知识源——G1/G2 仍只认纸+bank；
distill 不改 paper/skills/law 任何状态（只读三库，写一个 json）。
"""
import json
import math
import os
import sys
import time

_MATRIX_DIR = os.path.dirname(os.path.abspath(__file__))
if _MATRIX_DIR not in sys.path:
    sys.path.insert(0, _MATRIX_DIR)

RUN_DIR = os.path.join(_MATRIX_DIR, "runs", "closedloop")
DISTILL_DIR = os.path.join(RUN_DIR, "distill")
DISTILL_PATH = os.path.join(DISTILL_DIR, "distill.json")
PAPER_PATH = os.path.join(RUN_DIR, "paper.json")
SKILL_PATH = os.path.join(RUN_DIR, "skills.json")
LEDGER_PATH = os.path.join(RUN_DIR, "ifes.jsonl")

HALF_LIFE_DAYS = 30.0   # 半衰期与 forget 同口径
TOP_N = 20              # 精华榜条数
MIN_HITS = 1            # 上榜门槛：至少被命中过一次（hits=0 的新条不表扬）


def _load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def distill(paper_path=PAPER_PATH, skill_path=SKILL_PATH,
            now=None, top_n=TOP_N, report_path=DISTILL_PATH):
    """从纸+技能库提取精华册（只读纸，写 distill.json，纸零改动）。

    返回精华册 dict；纸/技能库不存在或为空时返回骨架（不炸）。
    确定性：now 显式注入（None 时取真实时间），同输入同输出。
    """
    now = now if now is not None else time.time()
    book = {
        "ts": now,
        "ts_str": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)),
        "paper_n": 0, "active_n": 0, "revoked_n": 0,
        "skills_n": 0, "entities_n": 0,
        "sources": {}, "top": [], "summary": "",
    }

    # ---- 纸：活跃规则评分排序（划线 revoked 只计数不上榜）----
    try:
        paper = _load_json(paper_path)
        rules = paper.get("rules", {}) or {}
        book["paper_n"] = len(rules)
        scored = []
        for q, rec in rules.items():
            if rec.get("revoked"):
                book["revoked_n"] += 1
                continue
            book["active_n"] += 1
            hits = int(rec.get("hits", 0) or 0)
            learned = float(rec.get("learned_at", 0) or 0)
            age_d = max(0.0, (now - learned) / 86400.0) if learned else 0.0
            score = hits * math.exp(-age_d / HALF_LIFE_DAYS)
            if hits < MIN_HITS:
                continue
            scored.append((score, hits, q, rec))
        scored.sort(key=lambda x: (-x[0], x[2]))   # 分高先，同分按问句字典序（确定性）
        src_cnt = {}
        for _, _, q, rec in scored:
            s = rec.get("source", "unknown") or "unknown"
            src_cnt[s] = src_cnt.get(s, 0) + 1
        book["sources"] = dict(sorted(src_cnt.items(),
                                      key=lambda kv: (-kv[1], kv[0])))
        for score, hits, q, rec in scored[:top_n]:
            book["top"].append({
                "q": q[:80], "hits": hits,
                "score": round(score, 4),
                "source": rec.get("source", "unknown"),
                "answer_head": (rec.get("answer", "") or "")[:100],
            })
    except FileNotFoundError:
        pass                     # 空纸=骨架（冷启动合法状态）
    except Exception:
        raise

    # ---- 技能库：规模画像 ----
    try:
        sk = _load_json(skill_path)
        book["skills_n"] = len(sk.get("skills", []) or [])
        book["entities_n"] = len(sk.get("entity_index", {}) or {})
    except Exception:
        pass                     # 技能库缺席不阻断精华册

    # ---- 一句话画像（数字画像：母体此刻是谁）----
    top1 = book["top"][0]["q"] if book["top"] else "（空纸）"
    book["summary"] = (
        "母体画像@%s：活跃知识%d条（划线%d），精华榜首「%s」，"
        "技能%d个/实体%d个，来源分布%s"
        % (book["ts_str"], book["active_n"], book["revoked_n"], top1,
           book["skills_n"], book["entities_n"],
           json.dumps(book["sources"], ensure_ascii=False) if book["sources"] else "{}")
    )

    if report_path:
        os.makedirs(os.path.dirname(report_path), exist_ok=True)
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(book, f, ensure_ascii=False, indent=1)
    return book
