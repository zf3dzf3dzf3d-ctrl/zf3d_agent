# -*- coding: utf-8 -*-
"""规法层（Rule Law）：纸的规则治理法度——为「承载全人类规则」预留的法度。

用户令（2026-11-27）：纸将承载全部人类的规则，须提前搞好规法。
四条法度（最小闭环，机制先于规模）：
  法1 信任分级：来源分等 prior(10) > review(9) > master(8) > peer_live(6)
      > llm_live(4) > factory(3)；新规则与旧规则答案冲突时不静默覆盖，
      按信任分仲裁（低信任遇高信任冲突→挂起待审不上纸）。
  法2 谱系留痕：每次覆盖都记 lineage（旧值、时间、来源），paper.json 里
      每条规则可回溯全部前世——纸上不留无主之墨。
  法3 冲突挂起区：仲裁不过的冲突进 pending 区（不丢、不污染、待审），
      人或更高信任者可改判——宁可空着不写错的；人工签字(review:*)=高信任。
  法4 撤销不停删：revoke 把规则标记 revoked（划线保留原文+缘由），
      Paper.lookup 立即停发；restore 可复活——纸只划线，不撕页。
诚实边界：本层是机制骨架；真「人类规模规法」需补语义冲突检测
（向量/逻辑等价判定）与多方共识签字，adjudicate() 即扩展点。
"""
import json
import os
import time

# 法1：信任分级表（数值越大越可信）
TRUST = {"prior": 10, "master": 8, "peer_live": 6, "peer": 6, "skill": 5,
         "llm_live": 4, "llm": 4, "factory": 3}


def trust_of(source):
    s = str(source)
    if s.startswith("review") or s == "human":
        return 9   # 人工签字=仅次于先验的高信任
    return TRUST.get(s, 1)


class RuleLaw:
    """规则治理器：挂在 live.learn_full 与 Paper.learn 之间。"""

    def __init__(self, path):
        self.path = path
        self.pending = []    # 法3：挂起待审冲突
        self.judgments = []  # 法2：裁决总账（审计日志）
        if os.path.exists(path):
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.pending = d.get("pending", [])
            self.judgments = d.get("judgments", [])
        else:
            self.save()

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"pending": self.pending, "judgments": self.judgments},
                      f, ensure_ascii=False, indent=1)

    def adjudicate(self, paper, q, new_answer, source):
        """法度入口：决定 (q,new_answer) 能否上纸。返回 verdict dict。

          fresh     ——新规则直接上纸
          accepted  ——同答案幂等确认（刷新 learned_at）
          supersede ——同分或更高信任覆盖，旧值入谱系（法2）
          pending   ——低信任挑战高信任，挂起未上纸（纸不被污染）
        """
        key = paper._key(q)
        old = paper.rules.get(key)
        rec = {"q": q, "new": new_answer, "source": source, "ts": time.time()}
        if old is None:
            paper.learn(q, new_answer, source=source)
            rec["verdict"] = "fresh"
            self.judgments.append(dict(rec))   # 法2：账本存副本，append-only 不可篡改
            self.save()
            return rec
        same = old["answer"] == new_answer
        t_old, t_new = trust_of(old.get("source")), trust_of(source)
        if same:
            rec["verdict"] = "accepted"
            paper.learn(q, new_answer, source=source)
        elif t_new >= t_old:
            # 法1：同分或更高信任才可覆盖；旧值先入谱系再覆盖（法2）
            lineage = old.setdefault("lineage", [])
            lineage.append({"answer": old["answer"], "source": old.get("source"),
                            "replaced_at": time.time(), "by": source})
            old_lineage = lineage
            paper.learn(q, new_answer, source=source)
            paper.rules[key]["lineage"] = old_lineage   # learn 整条覆盖会丢谱系，回接
            paper.save()
            rec.update({"verdict": "supersede",
                        "old_answer": old_lineage[-1]["answer"],
                        "old_source": old_lineage[-1]["source"]})
        else:
            # 法3：低信任不覆盖高信任，挂起待审（不上纸、不进技能库）
            self.pending.append(rec)
            rec["verdict"] = "pending"
        self.judgments.append(dict(rec))   # 法2：副本入账，改判不回写历史
        self.save()
        return rec

    def review_pending(self, paper, index, accept, reviewer="human"):
        """法3 改判：人工/高信任者审挂起冲突。accept=True 则以人工签字上纸。"""
        if not (0 <= index < len(self.pending)):
            return None
        rec = self.pending.pop(index)
        if accept:
            key = paper._key(rec["q"])
            old = paper.rules.get(key)
            lineage = []
            if old is not None:
                lineage = old.setdefault("lineage", [])
                lineage.append({"answer": old["answer"], "source": old.get("source"),
                                "replaced_at": time.time(),
                                "by": "review:%s" % reviewer})
            paper.learn(rec["q"], rec["new"], source="review:%s" % reviewer)
            if lineage:
                paper.rules[key]["lineage"] = lineage   # 回接谱系
                paper.save()
        rec.update({"verdict": "review_accepted" if accept else "review_rejected",
                    "reviewer": reviewer, "closed_at": time.time()})
        self.judgments.append(dict(rec))   # 法2：改判是新事件，另起新账
        self.save()
        return rec

    def revoke(self, paper, q, reason, by="human"):
        """法4：撤销不停删——划线保留，立即停发，缘由入档。

        【修复 2026-12-05】改经 paper.revoke 走底片账本（paper_revoke 事件）：
        原来直改规则 dict 绕过账本，纸损坏触发底片重建时撤销状态全部丢失，
        已划线规则会被复活重发（R4 在生产路径失效）。幂等：已划线再划返回 False。
        """
        ok = paper.revoke(q, reason=reason, by=by)
        if not ok:
            return False
        self.judgments.append({"q": q, "verdict": "revoked",
                               "reason": reason, "by": by, "ts": time.time()})
        self.save()
        return True

    def restore(self, paper, q):
        """法4 复活：摘除撤销标记。【修复 2026-12-05】同样走底片账本。"""
        ok = paper.restore(q)
        if not ok:
            return False
        self.judgments.append({"q": q, "verdict": "restored", "ts": time.time()})
        self.save()
        return True
