# -*- coding: utf-8 -*-
"""distill 精华提取器预注册断言测试（零 LLM、沙箱 tmp）：跑前判据写死，不许事后调。"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import distill

PASS = []
FAIL = []


def check(name, cond):
    (PASS if cond else FAIL).append(name)
    print(("  ok  " if cond else "  FAIL") + " " + name)


def _mk(tmp, rules, name="paper.json"):
    p = os.path.join(tmp, name)
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"rules": rules, "stats": {}}, f, ensure_ascii=False)
    return p


def main():
    tmp = tempfile.mkdtemp(prefix="distill_test_")
    NOW = 1795836000.0   # 固定 now：确定性（同输入同输出）
    DAY = 86400.0

    # T1 空纸/缺文件 → 骨架不炸
    rep = distill.distill(paper_path=os.path.join(tmp, "nope.json"),
                          skill_path=os.path.join(tmp, "nope2.json"),
                          now=NOW, report_path=None)
    check("T1a 缺文件骨架", rep["paper_n"] == 0 and rep["active_n"] == 0)
    check("T1b summary非空", isinstance(rep["summary"], str) and len(rep["summary"]) > 0)

    # T2 造纸：热条(hits=10,今) / 温条(hits=3,30天前) / 冷条(hits=1,90天前) / 划线条
    rules = {
        "热条": {"answer": "a1", "hits": 10, "learned_at": NOW - DAY, "source": "web_seed:x"},
        "温条": {"answer": "a2", "hits": 3, "learned_at": NOW - 30 * DAY, "source": "chat_live"},
        "冷条": {"answer": "a3", "hits": 1, "learned_at": NOW - 90 * DAY, "source": "web_seed:x"},
        "划线条": {"answer": "a4", "hits": 99, "learned_at": NOW - DAY, "revoked": True, "source": "chat_live"},
    }
    pp = _mk(tmp, rules)
    skp = os.path.join(tmp, "skills.json")
    with open(skp, "w", encoding="utf-8") as f:
        json.dump({"skills": [{"name": "s1"}, {"name": "s2"}],
                   "entity_index": {"e1": {}, "e2": {}, "e3": {}}}, f)
    rep2 = distill.distill(paper_path=pp, skill_path=skp, now=NOW, report_path=None)
    check("T2a 计数正确", rep2["paper_n"] == 4 and rep2["active_n"] == 3 and rep2["revoked_n"] == 1)
    qs = [t["q"] for t in rep2["top"]]
    check("T2b 划线条绝不上榜", "划线条" not in qs)
    check("T2c 热条榜首", qs and qs[0] == "热条")
    check("T2d 排序热度降序", qs == ["热条", "温条", "冷条"])
    check("T2e 技能实体画像", rep2["skills_n"] == 2 and rep2["entities_n"] == 3)
    check("T2f 源分布", rep2["sources"].get("web_seed:x") == 2
          and rep2["sources"].get("chat_live") == 1)

    # T3 半衰期确定性：同 hits 同文本，新条分数 > 旧条分数
    rules2 = {"新条": {"answer": "a", "hits": 5, "learned_at": NOW, "source": "s"},
              "旧条": {"answer": "a", "hits": 5, "learned_at": NOW - 60 * DAY, "source": "s"}}
    rep3 = distill.distill(paper_path=_mk(tmp, rules2, "paper2.json"),
                           skill_path=os.path.join(tmp, "nope2.json"),
                           now=NOW, report_path=None)
    sc = {t["q"]: t["score"] for t in rep3["top"]}
    check("T3 半衰期新>旧", sc.get("新条", 0) > sc.get("旧条", 0))

    # T4 纸零改动：distill 前后字节级一致（只读纸纪律）
    pp3 = _mk(tmp, rules, "paper3.json")
    before = open(pp3, "rb").read()
    distill.distill(paper_path=pp3, skill_path=os.path.join(tmp, "nope2.json"),
                    now=NOW, report_path=None)
    after = open(pp3, "rb").read()
    check("T4 纸字节级未动", before == after)

    # T5 精华册落盘可读回 + top_n 截断
    rp = os.path.join(tmp, "distill.json")
    rep5 = distill.distill(paper_path=pp, skill_path=skp, now=NOW, top_n=1, report_path=rp)
    disk = json.load(open(rp, encoding="utf-8"))
    check("T5a 落盘读回一致", disk["summary"] == rep5["summary"]
          and disk["active_n"] == rep5["active_n"])
    check("T5b top_n截断", len(rep5["top"]) == 1)

    # T6 确定性：同输入两次全等（now 注入）
    r_a = distill.distill(paper_path=pp, skill_path=skp, now=NOW, report_path=None)
    r_b = distill.distill(paper_path=pp, skill_path=skp, now=NOW, report_path=None)
    check("T6 同输入同输出", json.dumps(r_a, sort_keys=True, ensure_ascii=False)
          == json.dumps(r_b, sort_keys=True, ensure_ascii=False))

    print("VERDICT=%s (%d/%d)" % ("PASS" if not FAIL else "FAIL", len(PASS), len(PASS) + len(FAIL)))
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
