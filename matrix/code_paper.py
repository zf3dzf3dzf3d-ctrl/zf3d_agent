# -*- coding: utf-8 -*-
"""编程纸 v2（北极星①·编程能力突破）：任务签名 → 代码（答案=代码，门禁=执行验证）。

== 撞车与统一记录（2026-11-27，charlie/bravo 无通信独立撞型）==
bravo 切片1：err_sig 错误签名→修法（v1，d6ac64d）；
bravo 切片2：测试先行升 v2「答案=代码，verify_code 硬门禁」（测试已提交，
实现写到一半）；charlie 同日独立实现同型设计（sig_of/learn_verified/
lookup(kw_index)/audit/verify_code），曾短暂覆盖本文件——已恢复 bravo
WIP 存档（code_paper_wip_bravo_20261127.py），现按 bravo v2 预注册 API
统一实现：err_sig 退场，sig_of/learn_verified/save 接管；test_code_paper.py
(v2) 是唯一验收口径，run_code_paper.py 实验跑同一共享模块。

哲学（与查询域纸同构升级）：
- 查询域纸：问法 → 文本答案（对错靠教师口径/置信度，自评甄别）
- 编程纸 v2：任务 → 代码答案（对错机械判定——跑测试，测试即真理）
- 蒸馏门禁从置信自评（conf==high）升级为执行验证硬门禁（learn_verified）：
  不过测试的代码绝不入纸——机械式回应真 LLM 幻觉（诚实边界①）。

命中通道两级：① 精确签名（sig_of 归一化）② 关键词实体检索（kw_index 变体
泛化，Voyager 式——「换种说法」由实体词接住）。
"""
import json
import os
import time


def verify_code(code, tests, entry="func"):
    """执行验证：隔离命名空间跑 tests，全过才 True。返回 (ok, err)。

    这是编程纸蒸馏门禁的机械判据，非 LLM 自评——测试即真理。
    边界（0==False 事件教训）：门禁强度=测试强度，弱断言可能放过错误代码。
    """
    ns = {"__name__": "verify_sandbox"}
    try:
        exec(compile(code, "<paper>", "exec"), ns)
    except Exception as e:
        return False, "exec:%r" % e
    fn = ns.get(entry)
    if fn is None:
        return False, "no_entry:%s" % entry
    for t in tests:
        try:
            got = fn(*t["args"])
        except Exception as e:
            return False, "run:%r" % e
        if got != t["expect"]:
            return False, "case:args=%r expect=%r got=%r" % (t["args"], t["expect"], got)
    return True, ""


class CodePaper:
    """编程纸 v2：sig_of/learn_verified/lookup/audit，与查询域 Paper 同哲学。"""

    def __init__(self, path):
        self.path = path
        self.rules = {}   # sig -> {"desc","code","tests","hits","learned_at"}
        self.stats = {"paper_hits": 0, "llm_calls": 0, "verify_fails": 0,
                      "paper_learns": 0, "variant_hits": 0}
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.rules = d.get("rules", {})
            self.stats = d.get("stats", self.stats)
        else:
            self.save()

    @staticmethod
    def sig_of(desc):
        """任务描述→归一化签名。

        v2.1 口径对齐 test T1c：None→哨兵串 "none"（区分「未给任务」与
        「给了空任务」）；空串/纯空白→""（空签名）。二者都过不了
        learn_verified 的守卫（v2.1 守卫查原始 desc，防 "none" 哨兵串
        进纸——12ba64c 修过的 bug 不得回潮）。
        """
        if desc is None:
            return "none"
        if not str(desc).strip():
            return ""
        return "".join(str(desc).lower().split())

    def lookup(self, desc, kw_index=None):
        """两级命中：①精确签名 ②关键词实体检索（变体泛化）。

        返回 (rule|None, is_variant)。命中时 rule["hits"] 自增并记 stats。
        """
        key = self.sig_of(desc)
        r = self.rules.get(key)
        if r is not None:
            r["hits"] += 1
            self.stats["paper_hits"] += 1
            return r, False
        if kw_index:
            for kw, sig in kw_index.items():
                if kw and kw in str(desc) and sig in self.rules and sig != key:
                    hit = self.rules[sig]
                    hit["hits"] += 1
                    self.stats["paper_hits"] += 1
                    self.stats["variant_hits"] += 1
                    return hit, True
        return None, False

    def learn_verified(self, desc, code, tests):
        """蒸馏硬门禁：verify 不过的代码绝不入纸。

        返回 {"ok":True,"action":"added"|"updated"} | {"ok":False,"err":...}。
        空签名拒收（skipped 语义由调用方归档）。
        """
        if not desc or not str(desc).strip():
            # v2.1：守卫查原始 desc（不是 sig）——None 的哨兵串 "none" 是
            # 真值，放行会让 "none" 成为纸上的键（12ba64c 修过的 bug）。
            self.stats["verify_fails"] += 1
            return {"ok": False, "err": "empty_sig"}
        ok, err = verify_code(code, tests)
        if not ok:
            self.stats["verify_fails"] += 1
            return {"ok": False, "err": err}
        key = self.sig_of(desc)
        existed = key in self.rules
        if existed:
            # v2.1 对齐 test T3a/T7a（唯一验收口径）：重学同签名=用新验证过
            # 的代码/测试替换内容（新代码过了同一套测试才走到这里，替换
            # 安全）；hits 累计保留，learned_at 刷新。旧「只记账不覆盖」
            # 与预注册测试冲突，按切片1撞车先例以 test 为准。
            self.rules[key].update({"desc": desc, "code": code, "tests": tests,
                                    "learned_at": time.time()})
        else:
            self.rules[key] = {"desc": desc, "code": code, "tests": tests,
                               "hits": 0, "learned_at": time.time()}
        self.stats["paper_learns"] += 1
        self.save()
        return {"ok": True, "action": "updated" if existed else "added"}

    def audit(self):
        """纸上全部代码重跑测试（答案可用性审计）。返回 (总数, 全过数)。"""
        total = passed = 0
        for r in self.rules.values():
            total += 1
            ok, _ = verify_code(r["code"], r["tests"])
            if ok:
                passed += 1
        return total, passed

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"rules": self.rules, "stats": self.stats},
                      f, ensure_ascii=False, indent=1)
