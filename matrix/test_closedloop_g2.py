# -*- coding: utf-8 -*-
"""G2 旁观表回归 + 撤销账本闭环 回归测试（2026-12-05 修复钉死）。

钉死两案（均为线上实证过的事故）：
  案1 autopilot_loop._cycle_close 曾把 {nq:(q,a)} 的 items() 当 [(q,a)] 传给
      autopilot.regress——a 拿到二元组与纸答案比较恒不等，纸答对也被判退化
      划线（生产纸 10 条冤案）。修复后：答对的旁观规则必须活过收口；
      真退化（纸答被换错）仍须被划线（门不能修成摆设）。
  案2 rule_law.revoke/restore 曾直改规则绕过纸底片 + rebuild_from_ledger
      重放 learn 丢 revoked——纸损坏重建会复活已划线规则。修复后：撤销/复活
      必须落 paper_revoke/paper_restore 账本事件，重建后状态不丢。

跑法：py matrix/test_closedloop_g2.py   （退出码 0=过）
全程沙箱临时目录，不触碰 runs/closedloop 生产数据。
"""
import json
import os
import shutil
import sys
import tempfile

_DIR = os.path.dirname(os.path.abspath(__file__))
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)

import autopilot_loop as al
import metrics_board as mb
from autopilot import Autopilot
from paper import Paper
from rule_law import RuleLaw

_FAILS = []


def check(name, ok, detail=""):
    tag = "PASS" if ok else "FAIL"
    print("[%s] %s%s" % (tag, name, (" | " + str(detail)) if detail else ""))
    if not ok:
        _Fails_append(name)


def _Fails_append(name):
    _FAILS.append(name)


def _sandbox():
    d = tempfile.mkdtemp(prefix="zf_g2_test_")
    return d


def _mk_engine(sb):
    """沙箱内造一套门控引擎，并把 autopilot_loop 全局指到沙箱。"""
    paper = Paper(os.path.join(sb, "paper.json"), ledger=os.path.join(sb, "ifes.jsonl"),
                  defer_save=True)
    from skill_lib import SkillLib
    skill = SkillLib(os.path.join(sb, "skills.json"))
    law = RuleLaw(os.path.join(sb, "law.json"))
    ap = Autopilot(paper, skill, law, os.path.join(_DIR, "qa_bank.json"),
                   name="test", lazy_save=True)
    al._auto = ap
    al._install_fact_growth()          # 挂 _watch 旁观表（与生产同一路径）
    al.LOG_PATH = os.path.join(sb, "loop_log.jsonl")
    al.BACKUP_DIR = os.path.join(sb, "backup")
    al.FORGET_REPORT_DIR = os.path.join(sb, "forget")
    return ap


def case1_correct_answer_survives_cycle_close():
    """案1 主判据：答对的旁观规则必须活过周期收口（旧 bug 在此划线）。"""
    sb = _sandbox()
    try:
        ap = _mk_engine(sb)
        q, a = "测试问句甲，母体修复验证用", "这是标准应对答案甲。"
        r = al._feed_one(q, a, "sb1", 0.0, "chat_live")
        check("C1 feed taught", r.get("verdict") == "taught", r)
        nq = al._normq(q)
        check("C1 进旁观表", nq in ap._watch)
        rep = al._cycle_close()            # 修复点：values() 而非 items()
        rv = ap.paper.rules.get(ap.paper._key(q), {}).get("revoked")
        check("C1 收口后未被划线", rv is None, rv)
        ans, hit = ap.paper.lookup(q)
        check("C1 纸仍正常供答", hit and ans == a)
        check("C1 无回滚记录", rep is not None and rep.get("cycle_end_regress") == [])
    finally:
        shutil.rmtree(sb, ignore_errors=True)


def case2_real_regression_still_rolled_back():
    """案2 反向判据：纸答被换错后，收口必须真划线（门不能修成摆设）。"""
    sb = _sandbox()
    try:
        ap = _mk_engine(sb)
        q, a = "测试问句乙，回滚门验证用", "标准答案乙。"
        al._feed_one(q, a, "sb2", 0.0, "chat_live")
        rep1 = al._cycle_close()
        check("C2 第一轮不划线",
              ap.paper.rules.get(ap.paper._key(q), {}).get("revoked") is None)
        # 模拟知识被换错：同一问法被改写为矛盾答案（eager 已恢复，直接 learn）
        ap.paper.learn(q, "被污染的错误答案乙。", source="chat_live")
        rep2 = al._cycle_close(force=True)
        rv = ap.paper.rules.get(ap.paper._key(q), {}).get("revoked")
        check("C2 真退化被划线", rv is not None and "autopilot_regress" in str(rv.get("reason")))
        check("C2 划线原因不再是元组repr", str(rv.get("reason", "")).startswith("expect='")
              or "expect='" in str(rv.get("reason", "")), rv.get("reason", "")[:60])
        check("C2 旁观对已移出", al._normq(q) not in ap._watch)
    finally:
        shutil.rmtree(sb, ignore_errors=True)


def case3_revoke_ledger_and_rebuild():
    """案3：撤销/复活落账本；重建（含 learn 重放）不丢划线状态。"""
    sb = _sandbox()
    try:
        p_path = os.path.join(sb, "p.json")
        l_path = os.path.join(sb, "l.jsonl")
        paper = Paper(p_path, ledger=l_path)
        law = RuleLaw(os.path.join(sb, "law.json"))
        paper.learn("问句丙", "答案丙。", source="chat_live")
        check("C3 law.revoke 走账本", law.revoke(paper, "问句丙", reason="r-test") is True)
        types = [json.loads(x).get("type") for x in open(l_path, encoding="utf-8") if x.strip()]
        check("C3 账本含 paper_revoke", "paper_revoke" in types, types)
        # 重建1：checkpoint(已划线) + 账本重放 → 仍划线
        p2, n_learn, n_revoke, _ = Paper.rebuild_from_ledger(l_path, p_path)
        check("C3 重建后仍划线", p2.rules[p2._key("问句丙")].get("revoked") is not None)
        # 重建2：划线后又来一条 learn 重放（历史脏数据场景）→ 仍须划线
        with open(l_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "paper_learn",
                                "data": {"key": p2._key("问句丙"), "q": "问句丙",
                                         "answer": "重放新答案", "source": "chat_live"},
                                "ts": 1.0}, ensure_ascii=False) + "\n")
        p3, _, _, _ = Paper.rebuild_from_ledger(l_path, p_path)
        check("C3 learn重放不复活划线规则",
              p3.rules[p3._key("问句丙")].get("revoked") is not None)
        # 复活走账本 → 重建后复活状态也成立
        check("C3 law.restore 走账本", law.restore(paper, "问句丙") is True)
        p4, _, _, _ = Paper.rebuild_from_ledger(l_path, p_path)
        check("C3 复活后重建不划线",
              p4.rules[p4._key("问句丙")].get("revoked") is None)
    finally:
        shutil.rmtree(sb, ignore_errors=True)


def case4_board_collect_state_dict_structures():
    """案4：看板计数认得 dict 结构（rules/entity_index/judgments）。"""
    sb = _sandbox()
    try:
        os.makedirs(os.path.join(sb, "closedloop"))
        cl = os.path.join(sb, "closedloop")
        _dump(os.path.join(cl, "paper.json"),
              {"rules": {("k%d" % i): {} for i in range(3)}, "stats": {}})
        _dump(os.path.join(cl, "skills.json"),
              {"skills": [{"name": "a"}, {"name": "b"}],
               "entity_index": {("e%d" % i): {} for i in range(5)}})
        _dump(os.path.join(cl, "law.json"), {"pending": [], "judgments": [{}] * 4})
        _dump(os.path.join(sb, "qa_bank.json"), {"items": [{"q": 1, "a": 2}]})
        with open(os.path.join(sb, "shadow_ledger.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"layer": "paper", "will_hit": True}, ensure_ascii=False) + "\n")
            f.write(json.dumps({"will_hit": False}, ensure_ascii=False) + "\n")
        old_cl, old_base, old_ledger = mb.CL, mb.BASE, mb.SHADOW_LEDGER
        mb.CL, mb.BASE = cl, sb
        mb.SHADOW_LEDGER = os.path.join(sb, "shadow_ledger.jsonl")
        try:
            st = mb.collect_state()
            sh = mb.collect_shadow()
        finally:
            mb.CL, mb.BASE, mb.SHADOW_LEDGER = old_cl, old_base, old_ledger
        check("C4 纸计数认 dict.rules", st.get("paper") == 3, st)
        check("C4 技能计数认 entity_index", st.get("skills") == 5, st)
        check("C4 法则计数认 judgments", st.get("law") == 4, st)
        check("C4 题库计数不变", st.get("qa_bank") == 1, st)
        check("C4 影子账统计", sh.get("queries") == 2 and sh.get("will_hit") == 1
              and sh.get("by_layer", {}).get("paper") == 1, sh)
    finally:
        shutil.rmtree(sb, ignore_errors=True)


def case5_chat_noise_gate():
    """案5：关窗告别/口头确认不上纸，真技术问法不受影响（2026-12-05 止损）。"""
    closers = ["全部完成了吗我要把你关闭了", "保存一个工作我要关闭了",
               "都做完了吗我要把你关闭了,保存记忆",
               "我需要关闭这个对话框你需要记录一下保存到记忆",
               "继续", "收到", "OK", "辛苦了"]
    real_qs = ["怎么保存文件后安全关闭程序", "服务怎么正常关闭不丢数据",
               "怎么关闭Windows防火墙", "继续开发矩阵系统",
               "全部完成了吗？接下来做什么", "我要如何备份数据库"]
    for q in closers:
        check("C5 拦截告别 %s" % q[:14], al._is_chat_noise(q) is True)
    for q in real_qs:
        check("C5 放行真问 %s" % q[:14], al._is_chat_noise(q) is False)
    # 配对链路集成：user 记问法后，assistant 应答走噪声门不入队、不拉 worker
    sb = _sandbox()
    try:
        al.LOG_PATH = os.path.join(sb, "loop_log.jsonl")
        before = al.stats().get("gate_skip_noise", 0)
        al.paired_submit("sb5", "user", "全部完成了吗我要把你关闭了")
        r = al.paired_submit("sb5", "assistant", "收尾应答文本")
        check("C5 配对被噪声门拒", r is False, r)
        check("C5 计数入账", al.stats().get("gate_skip_noise", 0) == before + 1)
        check("C5 未拉起 worker", al._thread is None)
        check("C5 队列未积压", al._q.qsize() == 0)
    finally:
        al._recent_q.pop("sb5", None)
        shutil.rmtree(sb, ignore_errors=True)


def case6_ledger_catchup_on_restart():
    """案6：教完即崩（lazy_save 周期内进程死亡）→ 重启装填时账本追平找回。

    实测丢案：镇江条 2026-12-05 05:48 taught 后进程重启，账本有 paper_learn
    事件（fsync 过）、纸里没有，原 audit 只在纸损坏时才回放——知识白学。
    """
    sb = _sandbox()
    try:
        p_path = os.path.join(sb, "p.json")
        l_path = os.path.join(sb, "l.jsonl")
        p0 = Paper(p_path, ledger=l_path, defer_save=True)   # 生产同款：defer save
        p0.learn("问句丁，追平验证用", "答案丁。", source="chat_live")
        # 模拟进程死亡：p0 直接丢弃（内存态没了），不 flush
        del p0
        import paper_backup
        rep = paper_backup.audit(p_path, l_path)
        check("C6 追平动作", rep.get("action") == "healthy_replayed", rep)
        p1 = Paper(p_path)
        ans, hit = p1.lookup("问句丁，追平验证用")
        check("C6 丢失知识找回", hit and ans == "答案丁。")
        # 幂等：再审计一次应无事可做
        rep2 = paper_backup.audit(p_path, l_path)
        check("C6 追平幂等", rep2.get("action") == "ok"
              and rep2.get("detail") == "healthy", rep2)
        # 追平不抹谱系：checkpoint 带 lineage 的规则重放后谱系仍在
        p2 = Paper(p_path, ledger=l_path)
        p2.learn("问句丁，追平验证用", "答案丁v2。", source="chat_live")
        p2.rules[p2._key("问句丁，追平验证用")]["lineage"] = [
            {"answer": "答案丁。", "source": "chat_live"}]
        p2.save()
        with open(l_path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"type": "paper_learn",
                                "data": {"key": p2._key("问句丁，追平验证用"),
                                         "q": "问句丁，追平验证用", "answer": "答案丁v2。",
                                         "source": "chat_live"}, "ts": 2.0},
                               ensure_ascii=False) + "\n")
        p3, _, _, _ = Paper.rebuild_from_ledger(l_path, p_path)
        check("C6 追平保留谱系",
              p3.rules[p3._key("问句丁，追平验证用")].get("lineage") is not None)
        check("C6 追平保留划线语义",
              "revoked" not in p3.rules[p3._key("问句丁，追平验证用")])
    finally:
        shutil.rmtree(sb, ignore_errors=True)


def _dump(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def main():
    case1_correct_answer_survives_cycle_close()
    case2_real_regression_still_rolled_back()
    case3_revoke_ledger_and_rebuild()
    case4_board_collect_state_dict_structures()
    case5_chat_noise_gate()
    case6_ledger_catchup_on_restart()
    print("=" * 60)
    if _FAILS:
        print("FAIL %d 项：%s" % (len(_FAILS), " / ".join(_FAILS)))
        sys.exit(1)
    print("ALL PASS (6 cases)")


if __name__ == "__main__":
    main()
