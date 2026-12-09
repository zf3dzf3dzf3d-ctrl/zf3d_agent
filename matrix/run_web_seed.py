# -*- coding: utf-8 -*-
"""web_seed 演示主控：真实网站抓取→知识条目→注入前 miss / 注入后命中 前后对照。

用法：python run_web_seed.py <url> [url2 ...]
产物：matrix/runs/web_seed_<ts>/{report.json, paper.json, skills.json, ifes.jsonl}
红线：只抓公开内容；节流 ≤5 页；不绕付费墙；零 LLM；零生产文件改动。
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ifes import IFES
from paper import Paper
from skill_lib import SkillLib
import web_seed

RUN_BASE = os.path.join(HERE, "runs")


def blank_acct():
    return {"scanned": 0, "pairs": 0, "fed": 0, "rule_added": 0, "rule_updated": 0,
            "entity_new": 0, "skip_not_question": 0, "skip_bad_answer": 0,
            "skip_privacy": 0, "skip_already_on_paper": 0,
            "fetch_ok": 0, "fetch_fail": 0,
            "probe_before": [], "probe_after": [], "samples": []}


def main():
    urls = [u for u in sys.argv[1:] if u.strip()]
    if not urls:
        print("用法: python run_web_seed.py <url> [url2 ...]")
        return 2
    ts = time.strftime("%Y%m%d_%H%M%S")
    run_dir = os.path.join(RUN_BASE, "web_seed_" + ts)
    os.makedirs(run_dir, exist_ok=True)
    acct = blank_acct()

    # 1) 抓取（节流+账目）
    pages = web_seed.crawl(urls)
    for url, text in pages:
        if text:
            acct["fetch_ok"] += 1
        else:
            acct["fetch_fail"] += 1

    # 2) 切条
    pairs = []
    for url, text in pages:
        if text:
            pairs.extend(web_seed.to_qa(text))

    # 3) 沙箱纸 + 注入前后探针对照（同口径问法直接回查，变体走技能库实体匹配）
    paper = Paper(os.path.join(run_dir, "paper.json"))
    skill = SkillLib(os.path.join(run_dir, "skills.json"))
    ifes = IFES(os.path.join(run_dir, "ifes.jsonl"))
    probes = pairs[:8]
    for q, _ in probes:
        acct["probe_before"].append([q, bool(paper.knows(q))])

    web_seed.feed_web(paper, skill, ifes, pairs, "web_seed:demo", acct)

    for q, _ in probes:
        hit_paper = bool(paper.knows(q))
        hit_skill = bool(skill.match(q))
        acct["probe_after"].append([q, hit_paper, hit_skill])

    # 4) 判据（预注册）：注入前全 miss + 注入后同题命中 + 技能实体命中，fetch 至少 1 页成功
    pb_ok = all(not r[1] for r in acct["probe_before"]) if acct["probe_before"] else True
    pa_paper = sum(1 for r in acct["probe_after"] if r[1])
    pa_skill = sum(1 for r in acct["probe_after"] if r[2])
    verdict = "PASS" if (pb_ok and acct["fetch_ok"] >= 1
                         and acct["fed"] > 0 and pa_paper > 0 and pa_skill > 0) else "FAIL"

    report = {"ts": ts, "urls": urls, "verdict": verdict, "acct": acct,
              "pairs_extracted": len(pairs)}
    with open(os.path.join(run_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    paper.flush() if hasattr(paper, "flush") else paper.save()
    skill.save()
    ifes.save() if hasattr(ifes, "save") else None

    print("== web_seed demo ==")
    print("run_dir :", run_dir)
    print("fetch   : ok=%d fail=%d" % (acct["fetch_ok"], acct["fetch_fail"]))
    print("extract : pairs=%d" % len(pairs))
    print("gates   : fed=%d not_q=%d bad_a=%d privacy=%d dup=%d"
          % (acct["fed"], acct["skip_not_question"], acct["skip_bad_answer"],
             acct["skip_privacy"], acct["skip_already_on_paper"]))
    print("probe   : before_miss=%d/%d after_paper=%d/%d after_skill=%d/%d"
          % (sum(1 for r in acct["probe_before"] if not r[1]), len(acct["probe_before"]),
             pa_paper, len(acct["probe_after"]), pa_skill, len(acct["probe_after"])))
    print("VERDICT :", verdict)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
