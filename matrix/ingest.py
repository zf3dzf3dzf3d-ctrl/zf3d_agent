# -*- coding: utf-8 -*-
"""粮仓喂食器（ingest）：历史版本数据库 → 母体纸+技能库 批量回填。

用户令（2026-11-27）：「之前的数据库文件对母体有用吗/还有6.2之前的每一个版本」。
普查结论（见 project_record「Matrix数据库粮仓普查」）：三旧仓合计约 30 万条
消息、9000 万+ 字符，是母体「创世即成年」的初始经验粮仓。

设计规约（与用户已定的两条母体法则同源）：
1. 实时优先：母体的知识以「实时蒸馏 live.learn_full」为主通道（对话每一刻产生）；
   本喂食器是**历史回填通道**——把实时通道诞生之前的历史对话补灌进母体，
   两者共用同一 learn_full 出口，回填后与实时知识无差别地上纸+入技能库。
2. 只读源库：sqlite URI mode=ro 打开，绝不写源数据库。
3. 质量门（喂前过滤，全部 deterministic 零 LLM）：
   - 只取 role IN (user, assistant) 配成问答对（tool_call/system 整体剔除）；
   - 问句须像问题（疑问词启发式 + 长度 4~300）；
   - 答句长度 10~1500，剔除「✅ 任务完成」类收尾噪声；
   - 隐私硬门：answer 或 question 命中 apikey/token/password/sk-/Bearer/URL凭据
     等正则 → 整对丢弃并计数，绝不入纸；
   - 去重：paper._key 归一化问句，已上纸的跳过（重复快照/重跑幂等）。
4. 沙箱落档：纸/技能/底片/report 全部落 matrix/runs/ingest_<ts>/，
   不触碰任何主档；喂食账目可审计（added/updated/entity/skip_* 逐项计数）。

用法：
  python ingest.py --db <历史库路径> [--table 表名] [--limit 200] [--source 6.1.0]
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ifes import IFES
from paper import Paper
from skill_lib import SkillLib
import live

RUN_BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs")

# ---- 隐私硬门（命中即整对丢弃）----
PRIVACY_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|apikey|secret|passwd|password|token)\s*[:=]\s*\S"),
    re.compile(r"(?i)bearer\s+[a-z0-9._\-]{10,}"),
    re.compile(r"\bsk-[a-zA-Z0-9]{16,}"),
    re.compile(r"https?://\S+:\S+@"),          # URL 内嵌凭据 user:pass@host
]

# ---- 问句启发式 ----
QUESTION_HINTS = ["？", "?", "什么", "怎么", "为什么", "如何", "吗", "呢",
                  "是什么", "哪", "多少", "能不能", "有没有", "怎样", "几"]
Q_NOISE = ["collab_", "【协作协议", "【本对话最早", "（协作派单", "耳令牌"]


def looks_like_question(q, lo=4, hi=300):
    q = (q or "").strip()
    if not (lo <= len(q) <= hi):
        return False
    if any(x in q for x in Q_NOISE):
        return False
    return any(h in q for h in QUESTION_HINTS)


def clean_answer(a, lo=10, hi=1500):
    a = (a or "").strip()
    if not (lo <= len(a) <= hi):
        return None
    if a.startswith("✅"):          # 收尾汇报噪声，非知识
        return None
    head = a[:16]
    digits = sum(ch.isdigit() for ch in head)
    if digits >= 10:                # 纯状态播报（1.4/54.9M 91/88% 26/598次）非知识
        return None
    return a


def privacy_hit(text):
    return any(p.search(text) for p in PRIVACY_PATTERNS)


def find_table(conn, prefer=None):
    """自动探测含 role+content 列的表；archive 表优先。"""
    names = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    cand = []
    for n in names:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % n)]
        if "role" in cols and "content" in cols:
            cand.append(n)
    if prefer and prefer in cand:
        return prefer
    cand.sort(key=lambda n: (0 if "archive" in n.lower() else 1, n))
    return cand[0] if cand else None


def iter_pairs(conn, table):
    """按 id 顺序扫描，user→pending，assistant 消费 pending 配成对。"""
    pending = None
    for rid, role, content, ts in conn.execute(
            "SELECT id, role, content, created_at FROM %s ORDER BY id" % table):
        if role == "user":
            pending = ((content or "").strip(), ts)
        elif role == "assistant" and pending is not None:
            q, qts = pending
            pending = None
            yield q, (content or "").strip(), qts


def main():
    ap = argparse.ArgumentParser(description="历史粮仓 → 母体纸+技能库 回填")
    ap.add_argument("--db", required=True, help="源 sqlite 路径（只读打开）")
    ap.add_argument("--table", default=None, help="消息表名（默认自动探测）")
    ap.add_argument("--limit", type=int, default=200, help="最多上纸问答对数")
    ap.add_argument("--source", default="ingest_hist", help="知识来源标记")
    ap.add_argument("--run", default=None,
                    help="续喂已有沙箱 runs/ingest_<run>（幂等重跑验证用）")
    args = ap.parse_args()

    run = (os.path.join(RUN_BASE, "ingest_" + args.run) if args.run else
           os.path.join(RUN_BASE, "ingest_" + time.strftime("%Y%m%d_%H%M%S")))
    os.makedirs(run, exist_ok=True)
    ifes = IFES(os.path.join(run, "ifes.jsonl"))
    paper = Paper(os.path.join(run, "paper.json"))
    skill = SkillLib(os.path.join(run, "skills.json"))

    conn = sqlite3.connect("file:%s?mode=ro" % args.db.replace("\\", "/"), uri=True)
    table = args.table or find_table(conn)
    if table is None:
        print("FAIL: 源库未找到含 role+content 的消息表")
        sys.exit(2)

    acct = {"db": args.db, "table": table, "source": args.source,
            "scanned": 0, "pairs": 0, "fed": 0,
            "rule_added": 0, "rule_updated": 0, "entity_new": 0,
            "skip_not_question": 0, "skip_bad_answer": 0,
            "skip_privacy": 0, "skip_already_on_paper": 0}
    fed_samples = []
    idem_samples = []               # 纸上已有的样本（幂等重跑时作回查探针）

    for q, a, ts in iter_pairs(conn, table):
        acct["scanned"] += 1
        if not looks_like_question(q):
            acct["skip_not_question"] += 1
            continue
        a2 = clean_answer(a)
        if a2 is None:
            acct["skip_bad_answer"] += 1
            continue
        if privacy_hit(q) or privacy_hit(a2):
            acct["skip_privacy"] += 1
            continue
        key = paper._key(q)
        if key in paper.rules:              # 幂等：已上纸跳过（重跑/重复快照安全）
            acct["skip_already_on_paper"] += 1
            if len(idem_samples) < 10:
                idem_samples.append(q)
            continue
        r = live.learn_full(paper, skill, q, a2, source=args.source)
        acct["pairs"] += 1
        acct["fed"] += 1
        if r["rule"] == "added":
            acct["rule_added"] += 1
        elif r["rule"] == "updated":
            acct["rule_updated"] += 1
        if r["entity"]:
            acct["entity_new"] += 1
        if len(fed_samples) < 10:
            fed_samples.append((q, a2[:80]))
        ifes.append("ingest_feed", {"q": q, "rule": r["rule"], "entity": r["entity"]})
        if acct["fed"] % 25 == 0:
            print("  ...已喂 %d 条（扫描 %d）" % (acct["fed"], acct["scanned"]))
        if acct["fed"] >= args.limit:
            break
    conn.close()

    # ---- 验证探针：本次喂过的样本回查纸应命中；幂等重跑时用已上纸样本回查 ----
    probe_qs = fed_samples if fed_samples else [(q, "") for q in idem_samples]
    probes = []
    hits = 0
    for q, abbr in probe_qs:
        ans, hit = paper.lookup(q)
        hits += 1 if hit else 0
        probes.append({"q": q, "hit": hit})

    acct["probes"] = probes
    acct["probe_hits"] = hits
    acct["paper_rules"] = paper.size()
    acct["skill_entities"] = skill.size()
    acct["ifes_events"] = ifes.size()
    verdict = ("PASS" if (acct["fed"] > 0 and hits == len(probes)) else
               "PASS_IDEMPOTENT" if (acct["fed"] == 0 and len(probes) > 0
                                     and hits == len(probes)) else
               "FAIL")
    acct["verdict"] = verdict
    acct["run"] = run

    with open(os.path.join(run, "report.json"), "w", encoding="utf-8") as f:
        json.dump(acct, f, ensure_ascii=False, indent=1)
    ifes.append("ingest_report", {k: acct[k] for k in
                                  ("fed", "rule_added", "entity_new", "verdict")})

    print("=" * 60)
    print("粮仓回填 ingest  %s  表=%s" % (args.db, table))
    print("=" * 60)
    print("扫描 %d 行 | 配对尝试 %d | 上纸 %d 条（新增规则 %d / 覆盖 %d / 技能实体 %d）"
          % (acct["scanned"], acct["pairs"], acct["fed"],
             acct["rule_added"], acct["rule_updated"], acct["entity_new"]))
    print("跳过: 非问句 %d | 答句不合格 %d | 隐私 %d | 纸上已有 %d"
          % (acct["skip_not_question"], acct["skip_bad_answer"],
             acct["skip_privacy"], acct["skip_already_on_paper"]))
    print("探针回查: %d/%d 命中 | 纸规则 %d | 技能实体 %d"
          % (hits, len(probes), paper.size(), skill.size()))
    print("verdict:", verdict, "| run:", run)


if __name__ == "__main__":
    main()
