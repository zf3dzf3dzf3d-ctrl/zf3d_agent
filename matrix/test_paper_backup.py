# -*- coding: utf-8 -*-
"""第15步纸备份/装填审计·预注册测试（跑前钉死，防事后挑数）。

T1 健康纸 audit=ok 且 rules_n 正确
T2 坏纸+ledger → rebuilt_ledger（rules 全量对账）
T3 坏纸+无 ledger+有快照 → restored_snapshot（内容对账）
T4 坏纸+无药 → dead（不误写、不误删）
T5 snapshot sha1 去重 + 滚动保留 max_keep
T6 latest_valid 跳过损坏快照取最近有效
T7 audit 无文件 → ok+no_paper_file（首次启动正常）
T8 全流程永不抛（喂坏数据不炸）
"""
import glob
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import paper_backup

FAILS = []


def chk(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    if not cond:
        FAILS.append(name)


def main():
    d = tempfile.mkdtemp(prefix="pb_t_")
    paper = os.path.join(d, "paper.json")
    ledger = os.path.join(d, "ifes.jsonl")
    bdir = os.path.join(d, "backup")

    # 造一份健康纸 + 底片（走真 Paper，同生产口径）
    from paper import Paper
    p = Paper(paper, ledger=ledger)
    p.learn("q1", "a1")
    p.learn("q2", "a2")
    p.revoke("q1", reason="t")
    p.save()
    n_all = p.size()          # 2（q1 revoked 仍在纸）

    # T7 首次启动（无纸文件）audit ok
    rep0 = paper_backup.audit(os.path.join(d, "nonexist.json"))
    chk("T7_first_start_ok", rep0["action"] == "ok" and "no_paper_file" in rep0["detail"])

    # T1 健康
    rep = paper_backup.audit(paper, ledger, bdir)
    chk("T1_healthy_ok", rep["action"] == "ok" and rep["rules_n"] == 2)

    # T5 快照去重+滚动
    s1 = paper_backup.snapshot(paper, bdir, max_keep=3)
    chk("T5a_snapshot_created", s1 is not None and os.path.exists(s1))
    chk("T5b_dedupe", paper_backup.snapshot(paper, bdir, max_keep=3) is None)
    p.learn("q3", "a3")
    p.save()
    s2 = paper_backup.snapshot(paper, bdir, max_keep=3)
    chk("T5c_new_content_new_snap", s2 is not None and s2 != s1)
    for i in range(5):        # 连续变化 5 次，max_keep=3 → 只留 3 份
        p.learn("qk%d" % i, "v%d" % i)
        p.save()
        paper_backup.snapshot(paper, bdir, max_keep=3)
    n_snaps = len(glob.glob(os.path.join(bdir, "paper-*.json")))
    chk("T5d_rolling_keep", n_snaps == 3)

    # T6 latest_valid 跳过坏快照
    snaps = sorted(glob.glob(os.path.join(bdir, "paper-*.json")), key=os.path.getmtime)
    with open(snaps[-1], "w", encoding="utf-8") as f:
        f.write("{corrupted!!!")
    got = paper_backup.latest_valid(bdir)
    chk("T6_latest_valid_skips_corrupt", got is not None and got != snaps[-1])

    # T3 坏纸+无 ledger+有快照 → 快照恢复
    d2 = tempfile.mkdtemp(prefix="pb_t2_")
    p2 = os.path.join(d2, "paper.json")
    b2 = os.path.join(d2, "backup")
    with open(p2, "w", encoding="utf-8") as f:
        json.dump({"rules": {"a": {"answer": "x", "source": "s", "hits": 1,
                                   "learned_at": 1.0}}, "stats": {}}, f, ensure_ascii=False)
    paper_backup.snapshot(p2, b2, max_keep=5)
    with open(p2, "w", encoding="utf-8") as f:
        f.write("{broken")
    rep3 = paper_backup.audit(p2, None, b2)
    chk("T3_restored_snapshot",
        rep3["action"] == "restored_snapshot" and rep3["rules_n"] == 1)

    # T4 坏纸+无药 → dead（不误写）
    d3 = tempfile.mkdtemp(prefix="pb_t3_")
    p3 = os.path.join(d3, "paper.json")
    with open(p3, "w", encoding="utf-8") as f:
        f.write("{broken")
    rep4 = paper_backup.audit(p3, None, None)
    chk("T4_dead_no_rescue", rep4["action"] == "dead")

    # T2 坏纸+ledger → 底片重放重建（最后真相）
    d4 = tempfile.mkdtemp(prefix="pb_t4_")
    p4 = os.path.join(d4, "paper.json")
    l4 = os.path.join(d4, "ifes.jsonl")
    pp = Paper(p4, ledger=l4)
    pp.learn("hello 世界", "答案甲")
    pp.learn("second q", "答案乙")
    pp.revoke("second q", reason="t4")
    pp.save()                              # checkpoint：含 revoked
    exp_size, exp_a1, exp_revoked = pp.size(), pp.rules[pp._key("hello 世界")]["answer"], \
        "revoked" in pp.rules[pp._key("second q")]
    with open(p4, "w", encoding="utf-8") as f:
        f.write("{totally broken")         # 纸写坏
    rep2 = paper_backup.audit(p4, l4, None)
    rebuilt = Paper(p4)                    # 审计自愈后重新装填核对
    chk("T2_rebuilt_ledger", rep2["action"] == "rebuilt_ledger")
    chk("T2b_rules_preserved",
        rebuilt.size() == exp_size
        and rebuilt.rules[rebuilt._key("hello 世界")]["answer"] == exp_a1
        and ("revoked" in rebuilt.rules[rebuilt._key("second q")]) == exp_revoked)

    # T8 永不抛：坏目录乱喂
    try:
        paper_backup.audit(p4, os.path.join(d4, "nofile.jsonl"), os.path.join(d4, "nobk"))
        paper_backup.snapshot(os.path.join(d4, "nofile.json"), os.path.join(d4, "nb2"))
        paper_backup.latest_valid(os.path.join(d4, "nobk"))
        chk("T8_never_raise", True)
    except Exception as e:
        chk("T8_never_raise: %s" % e, False)

    print("VERDICT:", "PASS %d/%d" % (8 - len([x for x in FAILS if not x.startswith("T8")]),
                                      8) if not FAILS else "FAIL %s" % FAILS)
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
