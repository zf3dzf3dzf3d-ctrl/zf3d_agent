# -*- coding: utf-8 -*-
"""C盘 v2 粮仓喂食适配器（ingest_v2）：中文表结构历史库 → 母体三路回填。

背景：C:\Users\<user>\\Desktop\\zf3d_Agent\\ 下 v2 时代三库
（普查记录见 project_record「Matrix数据库粮仓普查-C盘篇」）。其表结构为
中文列名，与 ingest.py（英文 role/content 消息表）不兼容，故独立适配：

模式 exp    任务经验419 → 决策纸规则（任务描述=触发词，有效/无效/建议=标准应对）
            —— 这是决策纸的「直系前生」，v2 当年就在做同样的 if-else 结晶。
模式 dialog 对话记录3498（用户2050/助手1191/系统254）→ 按对话ID分组配对
            → live.learn_full 同跳上纸+入技能库，与实时通道同出口。
模式 intent 大脑.db意图知识库3912（用户表达→意图标签→命中次数）→ oracle
            题库扩充 qa_hist.json（q=真实历史问法，a=历史意图标签口径），
            供纸命中率实验用真实问法出卷，不覆盖 MVP 原有30题。

继承母体法则：只读源库(mode=ro)；隐私硬门先于一切；沙箱落档 runs/，
不触碰主档；账目逐项计数可审计；重跑幂等（paper._key 去重）。

用法：
  python ingest_v2.py --mode exp    --run <沙箱名>
  python ingest_v2.py --mode dialog --run <沙箱名>
  python ingest_v2.py --mode intent --run <沙箱名>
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

# 【D8 盘符债】v2 历史库为跨项目数据源（旧 zf3d_Agent 项目），支持环境变量覆盖实现可迁移：
#   ZF_MATRIX_DB_MAIN / ZF_MATRIX_DB_BRAIN / ZF_MATRIX_DB_COPY / ZF_MATRIX_DB_PLAY
DB_MAIN = os.environ.get('ZF_MATRIX_DB_MAIN', r"C:\Users\<user>\Desktop\zf3d_Agent\新系统_v2_开发版\隐私区\我的数据\智能体.db")
DB_BRAIN = os.environ.get('ZF_MATRIX_DB_BRAIN', r"C:\Users\<user>\Desktop\zf3d_Agent\新系统_v2_开发版\神经元对话实验\数据\大脑.db")
DB_COPY = os.environ.get('ZF_MATRIX_DB_COPY', r"C:\Users\<user>\Desktop\zf3d_Agent\新系统_v2_开发版 - 副本\隐私区\我的数据\智能体.db")
DB_PLAY = os.environ.get('ZF_MATRIX_DB_PLAY', r"C:\Users\<user>\Desktop\zf3d_Agent\朱峰社区智能体_v2_瞎玩版本\隐私区\我的数据\智能体.db")

# ---- 隐私硬门（与 ingest.py 同源，命中即丢弃）----
PRIVACY_PATTERNS = [
    re.compile(r"(?i)(api[_-]?key|apikey|secret|passwd|password|token)\s*[:=]\s*\S"),
    re.compile(r"(?i)bearer\s+[a-z0-9._\-]{10,}"),
    re.compile(r"(?<![a-zA-Z0-9])sk-[a-zA-Z0-9]{16,}"),   # 2026-11-27 charlie 修：\b 在中文后不成立（汉字属\w），"是sk-xxx"漏检；改负向断言只排字母数字前缀
    re.compile(r"https?://\S+:\S+@"),
]

QUESTION_HINTS = ["？", "?", "什么", "怎么", "为什么", "如何", "吗", "呢",
                  "是什么", "哪", "多少", "能不能", "有没有", "怎样", "几"]
Q_NOISE = ["collab_", "【协作协议", "【本对话最早", "（协作派单", "耳令牌"]


def privacy_hit(text):
    return any(p.search(text) for p in PRIVACY_PATTERNS)


def looks_like_question(q, lo=2, hi=300):
    q = (q or "").strip()
    if not (lo <= len(q) <= hi):
        return False
    if any(x in q for x in Q_NOISE):
        return False
    return any(h in q for h in QUESTION_HINTS)


def clean_answer(a, lo=6, hi=1500):
    a = (a or "").strip()
    if not (lo <= len(a) <= hi):
        return None
    if a.startswith("✅") or a.startswith("【"):   # 收尾/协作噪声非知识
        return None
    head = a[:16]
    if sum(ch.isdigit() for ch in head) >= 10:    # 纯状态播报非知识
        return None
    return a


def ro_connect(db):
    conn = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True)
    return conn


# ============ 模式 exp：任务经验 → 决策纸 ============
def mode_exp(run_dir, acct):
    paper = Paper(os.path.join(run_dir, "paper.json"))
    skill = SkillLib(os.path.join(run_dir, "skills.json"))
    ifes = IFES(os.path.join(run_dir, "ifes.jsonl"))
    conn = ro_connect(DB_MAIN)
    for rid, desc, ttype, ok_way, bad_way, tip, ok, steps in conn.execute(
            'SELECT id,任务描述,任务类型,有效方法,无效方法,下次建议,成功,步数 '
            'FROM 任务经验 ORDER BY id'):
        acct["scanned"] += 1
        q = (desc or "").strip()
        if not (4 <= len(q) <= 200):
            acct["skip_not_question"] += 1
            continue
        if privacy_hit(q):
            acct["skip_privacy"] += 1
            continue
        # 噪声门：行内自述「测试」且无有效内容（v2 自检行，非知识）
        if ("测试" in q and len((ok_way or "").strip()) <= 8):
            acct["skip_noise"] += 1
            continue
        parts = []
        if (ok_way or "").strip():
            parts.append("有效方法：" + ok_way.strip())
        if (bad_way or "").strip() and (bad_way or "").strip() != "无":
            parts.append("不要这样做：" + bad_way.strip())
        if (tip or "").strip() and (tip or "").strip() != "无":
            parts.append("下次建议：" + tip.strip())
        if not parts:
            acct["skip_bad_answer"] += 1
            continue
        a = "；".join(parts) + "（历史成功=%s，步数%s，类型%s）" % (ok, steps, ttype)
        a = clean_answer(a)
        if a is None:
            acct["skip_bad_answer"] += 1
            continue
        if privacy_hit(a):
            acct["skip_privacy"] += 1
            continue
        key = paper._key(q)
        if key in paper.rules:
            acct["skip_already_on_paper"] += 1
            continue
        r = live.learn_full(paper, skill, q, a, source="v2_exp_c")
        acct["pairs"] += 1
        acct["fed"] += 1
        if r["rule"] == "added":
            acct["rule_added"] += 1
        elif r["rule"] == "updated":
            acct["rule_updated"] += 1
        if r["entity"]:
            acct["entity_new"] += 1
        if len(acct["samples"]) < 10:
            acct["samples"].append([q, a[:90]])
        ifes.append("ingest_v2_exp", {"q": q, "rule": r["rule"]})
    conn.close()


# ============ 模式 dialog：对话记录 → 纸+底片 ============
def mode_dialog(run_dir, acct):
    paper = Paper(os.path.join(run_dir, "paper.json"))
    skill = SkillLib(os.path.join(run_dir, "skills.json"))
    ifes = IFES(os.path.join(run_dir, "ifes.jsonl"))
    conn = ro_connect(DB_MAIN)
    # 按对话ID分组，组内按行id顺序：用户→pending，助手→消费配对
    ROLE_MAP = {"用户": "user", "user": "user", "助手": "assistant"}
    rows = conn.execute(
        'SELECT id,对话ID,角色,内容 FROM 对话记录 ORDER BY 对话ID, id').fetchall()
    conn.close()
    pending = None
    cur_dialog = None
    for rid, dialog, role, content in rows:
        acct["scanned"] += 1
        r = ROLE_MAP.get(role)
        if r == "user":
            if cur_dialog != dialog:          # 换对话即丢弃未消费的 pending
                pending = None
                cur_dialog = dialog
            pending = (content or "").strip()
        elif r == "assistant" and pending is not None:
            q, a = pending, (content or "").strip()
            pending = None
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
            if key in paper.rules:
                acct["skip_already_on_paper"] += 1
                continue
            rr = live.learn_full(paper, skill, q, a2, source="v2_dialog_c")
            acct["pairs"] += 1
            acct["fed"] += 1
            if rr["rule"] == "added":
                acct["rule_added"] += 1
            elif rr["rule"] == "updated":
                acct["rule_updated"] += 1
            if rr["entity"]:
                acct["entity_new"] += 1
            if len(acct["samples"]) < 10:
                acct["samples"].append([q[:60], a2[:80]])
            ifes.append("ingest_v2_dialog", {"q": q[:120], "rule": rr["rule"]})


# ============ 模式 intent：意图知识库 → oracle 题库扩充 ============
def mode_intent(run_dir, acct):
    conn = ro_connect(DB_BRAIN)
    items = []
    seen = set()
    for rid, expr, label, hits in conn.execute(
            'SELECT id,用户表达,意图标签,命中次数 FROM 意图知识库 ORDER BY id'):
        acct["scanned"] += 1
        q = (expr or "").strip()
        if not (2 <= len(q) <= 300) or any(x in q for x in Q_NOISE):
            acct["skip_not_question"] += 1
            continue
        if privacy_hit(q):
            acct["skip_privacy"] += 1
            continue
        key = "".join(q.lower().split())
        if key in seen:                        # 同表达重复行去重（保留先入=高命中）
            acct["skip_already_on_paper"] += 1
            continue
        seen.add(key)
        items.append({"q": q, "a": "历史意图=%s（命中%d次）" % (label, hits)})
        acct["fed"] += 1
    conn.close()
    with open(os.path.join(run_dir, "qa_hist.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": "C盘大脑.db意图知识库3912条真实历史问法→oracle题库扩充"
                   "（a=历史意图标签口径；供纸命中率实验出卷，不覆盖MVP原30题）",
                   "count": len(items), "items": items}, f, ensure_ascii=False, indent=1)
    if len(acct["samples"]) < 10:
        acct["samples"].extend([it["q"][:40] for it in items[:10]])


# ============ 模式 bug：Bug库 → 纸（免疫卡式素材） ============
def mode_bug(run_dir, acct):
    paper = Paper(os.path.join(run_dir, "paper.json"))
    skill = SkillLib(os.path.join(run_dir, "skills.json"))
    ifes = IFES(os.path.join(run_dir, "ifes.jsonl"))
    conn = ro_connect(DB_MAIN)
    for rid, fpath, line, prob, fix in conn.execute(
            'SELECT id,文件路径,行号,问题描述,修复说明 FROM Bug库 ORDER BY id'):
        acct["scanned"] += 1
        q = (prob or "").strip()
        if not (4 <= len(q) <= 200):
            acct["skip_not_question"] += 1
            continue
        if privacy_hit(q) :
            acct["skip_privacy"] += 1
            continue
        fix = (fix or "").strip()
        if not fix or fix == "无":
            acct["skip_bad_answer"] += 1
            continue
        a = "修复方法：%s（出处：Bug库 #%s %s:%s行）" % (fix, rid, fpath, line)
        if privacy_hit(a):
            acct["skip_privacy"] += 1
            continue
        key = paper._key(q)
        if key in paper.rules:
            acct["skip_already_on_paper"] += 1
            continue
        r = live.learn_full(paper, skill, q, a, source="v2_bug_c")
        acct["pairs"] += 1
        acct["fed"] += 1
        if r["rule"] == "added":
            acct["rule_added"] += 1
        elif r["rule"] == "updated":
            acct["rule_updated"] += 1
        if r["entity"]:
            acct["entity_new"] += 1
        if len(acct["samples"]) < 10:
            acct["samples"].append([q[:80], a[:90]])
        ifes.append("ingest_v2_bug", {"q": q[:120], "rule": r["rule"]})
    # 绕路记录：If-Else 原型（触发关键词→失败操作→绕路方案）；id=2 探针证实为测试行
    for rid, kw, badop, why, detour, n in conn.execute(
            'SELECT id,触发关键词,失败操作,失败原因,绕路方案,出现次数 FROM 绕路记录 ORDER BY id'):
        acct["scanned"] += 1
        q = (kw or "").strip()
        if "测试" in q:
            acct["skip_noise"] += 1
            continue
        if not q or privacy_hit(q):
            acct["skip_privacy"] += 1
            continue
        a = "遇到[%s]时不要执行%s（%s），绕路方案：%s（历史命中%d次）" % (
            kw, badop, (why or "").strip(), (detour or "").strip(), n)
        if privacy_hit(a):
            acct["skip_privacy"] += 1
            continue
        key = paper._key(q)
        if key in paper.rules:
            acct["skip_already_on_paper"] += 1
            continue
        r = live.learn_full(paper, skill, q, a, source="v2_detour_c")
        acct["pairs"] += 1
        acct["fed"] += 1
        if r["rule"] == "added":
            acct["rule_added"] += 1
        elif r["rule"] == "updated":
            acct["rule_updated"] += 1
        if r["entity"]:
            acct["entity_new"] += 1
    conn.close()


# ============ 模式 dialog2：副本库对话+大脑.db对话表 → 纸+底片 ============
def mode_dialog2(run_dir, acct):
    paper = Paper(os.path.join(run_dir, "paper.json"))
    skill = SkillLib(os.path.join(run_dir, "skills.json"))
    ifes = IFES(os.path.join(run_dir, "ifes.jsonl"))

    def feed_pairs(pairs, src_tag):
        pending = None
        cur_dialog = None
        for dialog, role, content in pairs:
            acct["scanned"] += 1
            if role == "user":
                if cur_dialog != dialog:      # 换对话丢弃未消费 pending，防跨对话串对
                    pending = None
                    cur_dialog = dialog
                pending = (content or "").strip()
            elif role == "assistant" and pending is not None:
                q, a = pending, (content or "").strip()
                pending = None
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
                if key in paper.rules:
                    acct["skip_already_on_paper"] += 1
                    continue
                rr = live.learn_full(paper, skill, q, a2, source=src_tag)
                acct["pairs"] += 1
                acct["fed"] += 1
                if rr["rule"] == "added":
                    acct["rule_added"] += 1
                elif rr["rule"] == "updated":
                    acct["rule_updated"] += 1
                if rr["entity"]:
                    acct["entity_new"] += 1
                if len(acct["samples"]) < 10:
                    acct["samples"].append([q[:60], a2[:80]])
                ifes.append(src_tag, {"q": q[:120], "rule": rr["rule"]})

    # 路1：副本库（中文角色映射）
    conn = ro_connect(DB_COPY)
    rows_copy = conn.execute('SELECT 对话ID,角色,内容 FROM 对话记录 ORDER BY 对话ID, id').fetchall()
    conn.close()
    RM = {"用户": "user", "user": "user", "助手": "assistant"}
    feed_pairs([(d, RM.get(r), c) for d, r, c in rows_copy], "v2_dialog_copy")
    # 路2：大脑.db对话表（英文角色，6515行）
    conn = ro_connect(DB_BRAIN)
    rows_brain = conn.execute('SELECT 对话ID,角色,内容 FROM 对话表 ORDER BY 对话ID, id').fetchall()
    conn.close()
    feed_pairs(rows_brain, "v2_brain_dialog")

    # oracle 题库扩充：大脑对话表真实 user 问法并入 qa_hist.json（零 LLM）
    qa_path = os.path.join(run_dir, "qa_hist.json")
    items, seen = [], set()
    if os.path.exists(qa_path):
        with open(qa_path, encoding="utf-8") as f:
            items = json.load(f).get("items", [])
            for it in items:
                seen.add("".join(it["q"].lower().split()))
    base = len(items)
    for dialog, role, content in rows_brain:
        if role != "user":
            continue
        q = (content or "").strip()
        if not (2 <= len(q) <= 300) or any(x in q for x in Q_NOISE):
            continue
        key = "".join(q.lower().split())
        if key in seen:
            continue
        seen.add(key)
        items.append({"q": q, "a": "(大脑对话表历史问法，供纸命中率实验出卷)"})
    with open(qa_path, "w", encoding="utf-8") as f:
        json.dump({"meta": "C盘大脑.db意图库+对话表真实历史问法→oracle题库（不覆盖MVP原30题）",
                   "count": len(items), "items": items}, f, ensure_ascii=False, indent=1)
    acct["qa_before"] = base
    acct["qa_total"] = len(items)


# ============ 模式 mem：大脑.db记忆表 → 纸（标题=触发词，内容=应对） ============
def mode_mem(run_dir, acct):
    paper = Paper(os.path.join(run_dir, "paper.json"))
    skill = SkillLib(os.path.join(run_dir, "skills.json"))
    ifes = IFES(os.path.join(run_dir, "ifes.jsonl"))
    conn = ro_connect(DB_BRAIN)
    for title, body in conn.execute('SELECT 标题,内容 FROM 记忆表 ORDER BY rowid'):
        acct["scanned"] += 1
        q = (title or "").strip()
        if not (2 <= len(q) <= 100):
            acct["skip_not_question"] += 1
            continue
        if privacy_hit(q):
            acct["skip_privacy"] += 1
            continue
        a = (body or "").strip()
        if not (6 <= len(a) <= 1500):
            acct["skip_bad_answer"] += 1
            continue
        if privacy_hit(a):
            acct["skip_privacy"] += 1
            continue
        key = paper._key(q)
        if key in paper.rules:
            acct["skip_already_on_paper"] += 1
            continue
        r = live.learn_full(paper, skill, q, a, source="v2_mem_c")
        acct["pairs"] += 1
        acct["fed"] += 1
        if r["rule"] == "added":
            acct["rule_added"] += 1
        elif r["rule"] == "updated":
            acct["rule_updated"] += 1
        if r["entity"]:
            acct["entity_new"] += 1
        if len(acct["samples"]) < 10:
            acct["samples"].append([q, a[:90]])
        ifes.append("ingest_v2_mem", {"q": q, "rule": r["rule"]})
    conn.close()


# ============ 模式 llm：瞎玩版LLM调用日志 → 纸（body.messages 末条user 配回复） ============
def mode_llm(run_dir, acct):
    paper = Paper(os.path.join(run_dir, "paper.json"))
    skill = SkillLib(os.path.join(run_dir, "skills.json"))
    ifes = IFES(os.path.join(run_dir, "ifes.jsonl"))
    conn = ro_connect(DB_PLAY)
    for rid, raw, reply in conn.execute(
            'SELECT id,原始请求,回复内容 FROM "LLM调用日志" WHERE 成功=1 ORDER BY id'):
        acct["scanned"] += 1
        q = None
        try:
            obj = json.loads(raw)
            msgs = obj["body"]["messages"]
            user_msgs = [m for m in msgs if m.get("role") == "user"]
            if user_msgs:
                q = str(user_msgs[-1].get("content") or "").strip()
        except Exception:
            acct["skip_bad_answer"] += 1
            continue
        if not q:
            acct["skip_bad_answer"] += 1
            continue
        # 内部摘要调用不是知识：系统词含"摘要专家"或 user 文本是摘要指令
        if ("摘要专家" in q) or q.startswith("请对以下对话生成摘要"):
            acct["skip_noise"] += 1
            continue
        if not (4 <= len(q) <= 300) or any(x in q for x in Q_NOISE):
            acct["skip_not_question"] += 1
            continue
        a2 = clean_answer(reply)
        if a2 is None:
            acct["skip_bad_answer"] += 1
            continue
        if privacy_hit(q) or privacy_hit(a2):
            acct["skip_privacy"] += 1
            continue
        key = paper._key(q)
        if key in paper.rules:
            acct["skip_already_on_paper"] += 1
            continue
        r = live.learn_full(paper, skill, q, a2, source="v2_llm_play")
        acct["pairs"] += 1
        acct["fed"] += 1
        if r["rule"] == "added":
            acct["rule_added"] += 1
        elif r["rule"] == "updated":
            acct["rule_updated"] += 1
        if r["entity"]:
            acct["entity_new"] += 1
        if len(acct["samples"]) < 10:
            acct["samples"].append([q[:60], a2[:80]])
        ifes.append("ingest_v2_llm", {"q": q[:120], "rule": r["rule"]})
    conn.close()


MODE_DB = {"exp": DB_MAIN, "dialog": DB_MAIN, "intent": DB_BRAIN, "bug": DB_MAIN,
           "dialog2": DB_COPY + " + " + DB_BRAIN, "mem": DB_BRAIN, "llm": DB_PLAY}
MODES = {"exp": mode_exp, "dialog": mode_dialog, "intent": mode_intent,
         "bug": mode_bug, "dialog2": mode_dialog2, "mem": mode_mem, "llm": mode_llm}


def main():
    ap = argparse.ArgumentParser(description="C盘 v2 中文表粮仓 → 母体回填")
    ap.add_argument("--mode", required=True, choices=MODES.keys())
    ap.add_argument("--run", required=True, help="沙箱目录名（runs/<名>/）")
    args = ap.parse_args()

    run_dir = os.path.join(RUN_BASE, args.run)
    os.makedirs(run_dir, exist_ok=True)
    acct = {"mode": args.mode, "db": MODE_DB.get(args.mode, DB_MAIN),
            "scanned": 0, "pairs": 0, "fed": 0, "rule_added": 0, "rule_updated": 0,
            "entity_new": 0, "skip_not_question": 0, "skip_bad_answer": 0,
            "skip_privacy": 0, "skip_already_on_paper": 0, "skip_noise": 0,
            "samples": [], "ts": time.strftime("%Y-%m-%d %H:%M:%S")}
    MODES[args.mode](run_dir, acct)
    if os.path.exists(os.path.join(run_dir, "paper.json")):
        p = Paper(os.path.join(run_dir, "paper.json"))
        acct["paper_rules_final"] = p.size()
    with open(os.path.join(run_dir, "report_v2_%s.json" % args.mode), "w",
              encoding="utf-8") as f:
        json.dump(acct, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in acct.items() if k != "samples"},
                     ensure_ascii=False))
    for s in acct["samples"][:5]:
        print("sample:", json.dumps(s, ensure_ascii=False)[:160])


if __name__ == "__main__":
    main()
