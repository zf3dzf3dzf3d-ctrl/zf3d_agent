# -*- coding: utf-8 -*-
"""第二层·决策纸层·第二级形态：技能库（Voyager 式「可执行技能」）。

设计文档：纸三级形态 规则表 < 技能库(代码) < 策略图(计算图)。
第 1 步 MVP 已实现规则表（精确触发词→标准应对）。
本模块实现技能库：把「问法模式→实体→答案检索」编译成可执行技能，
命中规则表答不了的【变体问法】——泛化知识，比单条规则覆盖面广。

诚实边界：真 Voyager 是 LLM 现场写代码入库；此处技能=蒸馏工厂在夜间
用「模式抽取器+实体索引」编译固化（oracle 口径），泛化逻辑本身是
可执行的确定性代码，换真 LLM 只影响实体抽取质量，不影响机制成立性。
"""
import json
import os
import time


class SkillLib:
    """技能库：模式技能注册表 + 实体索引。match() 即技能执行入口。"""

    # 实体抽取器：尾部疑问后缀（长优先）与头部疑问前缀。
    SUFFIXES = ["的核心机制是什么", "能模拟多大规模", "把代理建模成什么",
                "支持什么动态", "是什么形态", "的口号是什么", "解决什么问题",
                "用什么扮演", "读什么写什么", "从低到高", "是什么", "指什么",
                "做什么", "呢", "吗"]
    PREFIXES = ["什么是", "为什么"]

    # 模式技能注册表（编译期固化的可执行策略；match 按序试跑）
    SKILLS = [
        {"name": "what_is",   "desc": "「什么是X / X是什么 / X指什么」→ 实体定义应答"},
        {"name": "mechanism", "desc": "「X的核心机制是什么」→ 实体机制应答"},
        {"name": "tone_probe","desc": "语气词变体（呢/吗）归一后复用上述技能"},
    ]

    def __init__(self, path):
        self.path = path
        self.entity_index = {}   # norm_entity -> {"answer":..., "source":...}
        if os.path.exists(path):
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
            self.entity_index = d.get("entity_index", {})
        else:
            self.save()

    @classmethod
    def _norm(cls, q):
        s = "".join(str(q).lower().split())
        while s and s[-1] in "？?。！!，,；;":   # 全角/半角句末标点一律剥除
            s = s[:-1]
        changed = True
        while changed:                      # 循环剥壳：先尾后头
            changed = False
            for suf in cls.SUFFIXES:
                if s.endswith(suf) and len(s) > len(suf):
                    s = s[:-len(suf)]
                    changed = True
                    break
            for pre in cls.PREFIXES:
                if s.startswith(pre) and len(s) > len(pre):
                    s = s[len(pre):]
                    changed = True
                    break
        return s

    def entity_of(self, q):
        """问题→实体 norm；抽不出（空壳）返回 None——技能诚实弃权。"""
        e = self._norm(q)
        return e or None

    def match(self, q):
        """技能执行：模式抽取实体→查实体索引。命中→(answer, skill_name)。"""
        e = self.entity_of(q)
        if e is None:
            return None, None
        hit = self.entity_index.get(e)
        if hit is not None:
            return hit["answer"], "what_is/mechanism"
        return None, None

    def add_entity(self, q, answer, source="factory"):
        """夜间蒸馏：把 (q,a) 抽实体入索引。新实体才入账，旧实体不覆盖。"""
        e = self.entity_of(q)
        if e is None or e in self.entity_index:
            return False
        self.entity_index[e] = {"answer": answer, "source": source}
        return True

    def size(self):
        return len(self.entity_index)

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"skills": self.SKILLS,
                       "entity_index": self.entity_index},
                      f, ensure_ascii=False, indent=1)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass
        for i in range(5):                # Windows 占用重试（2026-11-27 v2_feed_c 0字节事故复盘）
            try:
                os.replace(tmp, self.path)  # 原子替换：永无截断窗口
                break
            except OSError:
                if i == 4:
                    raise
                time.sleep(0.05 * (i + 1))
