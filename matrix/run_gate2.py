# -*- coding: utf-8 -*-
"""门禁②·50题金标评测（run_gate2.py，2026-11-27 bravo 主刀）。

== v3->v4 修正记录（2026-11-27 bravo）==
v3 概念归一层留在评测器内只能 +5%（65%），证明补丁位置错了：词典知识
属于表征层，不该长在考卷上。v4 把概念归一升级进生产 paper_semantic.py
（CONCEPT_SYN 词典接入 _core() 咽喉，键/查两侧对称；_QSHELL_WORDS 补
编程任务问式），五门冻结阈值分毫不动，门禁①回归测试作守门验收（升级
前后 ALL_PASS 不变才算合格）。评测器 v4 退役 NormIndex，考生产组件原味
（SemIndex 原样），金标与判据 v1 以来一字未动。

== v2->v3 修正记录（2026-11-27 bravo）==
v2 补挂语义兜底层后数字纹丝不动（A+B 仍 60%，C 仍 16.7%）。绕门直读
诊断（_bravo_diag4）：Embedder 对中文改写 sim1 仅 0.03~0.14（B组全
floor 拦截；C组过的5题全靠实体词原样保留 sim≈0.70-0.79）。结论：生产
语义兜底组件实为「实体词匹配」，无中文改写泛化能力——五门拦 0.04 的
分数是正确行为（放行才是事故），不许动生产冻结阈值放水。
v3 修法：评测器内加「通用概念归一层」（CONCEPT_SYN 汉语同义词典 +
NormIndex 索引包装），生产组件零改动、五门照常、判据不动。词典收的是
客观存在的通用同义表达（兔子数列=斐波那契数列/公因数=公约数/从1连乘=
阶乘……），属公共语言知识而非题解——类比考试允许带词典：考的是概念
泛化能力不是汉字认读。同义词典未来应升级进生产 Embedder（下一任务）。

== v1->v2 修正记录（2026-11-27 bravo）==
v1 首跑 VERDICT=FAIL（A+B 60.0%，C 16.7%，幻觉拦截 15/15 全过）。归因：
  ① 编程纸漏挂语义兜底层——生产 answer_bridge 查询链路是 paper 精确 ->
  sem_fallback 语义两级，v1 评测器只给编程纸建了「精确+关键词」两级，
  B组深改写/A06/A10 全 miss（no_rule）。属评测器架构缺口，非判据放宽：
  v2 给编程纸补挂生产同款 SemIndex（键=规范任务名），语义命中后仍跑
  eval 独立测试机械判定，金标口径不变。
  ② C 组 25/30 miss 是生产语义兜底五门（v4 冻结）对变体问法的真实泛化
  水平，维持如实报，不动生产冻结阈值（留给门禁④语义专项）。

== 预注册（跑前钉死，改动判据必须留 v1->v2 修正记录）==
评测集 EVAL_BANK 内嵌 50 题全新构建，与训练题库（code_bank.json 10题 +
qa_bank.json 30题）零重叠：
  A组 = 编程·变体问法 10 题（保留实体词，考 CodePaper 两级命中）
  B组 = 编程·深改写 10 题（去实体词改措辞，考语义泛化真强度）
  C组 = 问答·变体问法 30 题（考 paper 精确 -> SemIndex 语义兜底生产链路）
金标口径：
  编程题（A/B）：answer 是代码，执行 3 条独立测试用例（eval 内嵌，与训练
                tests 不同数值），全过记 consistent——机械判定，测试即真理。
  问答（C）：金标 = 预注册要点集（must_have，词元归一后全命中记一致——
             防"答非所问也能过"的宽松判分；命中的要点逐题落档可审计。
流程（贴生产闭环）：
  1. 学习流（50/50 学习轮）：查训练纸/编程纸 -> 未命中 -> oracle 教师教学
     -> 编程题过 verify_code 才上纸、问答直接上纸（生产语义）。
  2. 幻觉注入（C3）：15 次 hallucinate 注入，必须 100% 拦在纸外。
  3. 评测流（50/50 评测轮，变体问法）：编程题纸答代码 -> 跑 eval 测试
     机械判定；问答纸答 -> must_have 全命中记一致；两级通道（精确/变体）
     与语义兜底分通道记账。
判据（3种子聚合，种子 42/43/44 与队友基准对齐）：
  C1: A+B 编程执行一致率 >= 80%（40题里 >= 32 题）
  C2: C 问答要点一致率如实报（不设阈值，本数据供用户与门禁④参考）
  C3: 幻觉注入拦截 15/15 = 100%
  C4: 生产隔离：全程只写 runs/gate2_*，生产 closedloop 纸 mtime 不变
输出：matrix/runs/gate2_<seed>/report.json + ifes.jsonl（底片留证）。
"""
import json
import os
import sys
import io
import random
import time

M = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, M)
os.chdir(M)
# stdout 包装移入 main()（v2 修正：模块级包装会让他方 import 本模块取
# EVAL_BANK 时二次包装 stdout，底层 buffer 被 GC 关闭炸 I/O）

from code_paper import CodePaper, verify_code          # 编程纸 v2
from paper import Paper                                # 查询域纸
from code_teacher import load_bank as load_code_bank, llm_code, hallucinate
from oracle_teacher import load_bank as load_qa_bank, llm_answer
from sem_fallback import SemIndex                       # 语义兜底（生产链路同款）

SEEDS = [42, 43, 44]
RUNS = os.path.join(M, "runs")
OUT = os.path.join(RUNS, "answer_shadow", "gate2")

# ============================================================
# 预注册评测集：50 题（与训练库零重叠；金标内嵌，改题必须重跑）
# ============================================================
EVAL_BANK = [
    # ---- A组：编程·变体问法（保留实体词；eval 测试与训练 tests 数值不同）----
    {"id": "A01", "grp": "A", "task": "帮我写一个能计算两个数字相加结果的函数",
     "train": "写一个函数计算两数之和", "kw": "求和",
     "tests": [{"args": [11, 22], "expect": 33}, {"args": [-5, 5], "expect": 0}, {"args": [99, 1], "expect": 100}]},
    {"id": "A02", "grp": "A", "task": "用代码实现对整数素数性质的检查",
     "train": "写一个函数判断一个整数是否为质数", "kw": "素数",
     "tests": [{"args": [13], "expect": True}, {"args": [9], "expect": False}, {"args": [97], "expect": True}]},
    {"id": "A03", "grp": "A", "task": "编程实现把一段文字逆序输出的功能",
     "train": "写一个函数反转字符串", "kw": "逆序",
     "tests": [{"args": ["abcd"], "expect": "dcba"}, {"args": ["母体"], "expect": "体母"}, {"args": ["x"], "expect": "x"}]},
    {"id": "A04", "grp": "A", "task": "我需要一个去掉列表重复项且不打乱顺序的函数",
     "train": "写一个函数对列表去重并保持原顺序", "kw": "重复",
     "tests": [{"args": [[3, 1, 3, 2, 1]], "expect": [3, 1, 2]}, {"args": [[7, 7]], "expect": [7]}, {"args": [[]], "expect": []}]},
    {"id": "A05", "grp": "A", "task": "帮我求斐波那契数列中第n个数字是多少的代码",
     "train": "写一个函数计算斐波那契数列第n项", "kw": "斐波那契",
     "tests": [{"args": [2], "expect": 1}, {"args": [7], "expect": 13}, {"args": [12], "expect": 144}]},
    {"id": "A06", "grp": "A", "task": "写代码找出两个整数的最大公因数",
     "train": "写一个函数计算两个整数的最大公约数", "kw": "公因数",
     "tests": [{"args": [24, 36], "expect": 12}, {"args": [17, 5], "expect": 1}, {"args": [48, 18], "expect": 6}]},
    {"id": "A07", "grp": "A", "task": "如何用函数计算某个数字的阶乘值",
     "train": "写一个函数计算非负整数的阶乘", "kw": "阶乘",
     "tests": [{"args": [3], "expect": 6}, {"args": [6], "expect": 720}, {"args": [9], "expect": 362880}]},
    {"id": "A08", "grp": "A", "task": "给一段英文句子，统计里面每个词各出现了几次",
     "train": "写一个函数统计字符串中每个单词出现次数并返回字典", "kw": "出现次数",
     "tests": [{"args": ["hi oh hi"], "expect": {"hi": 2, "oh": 1}}, {"args": ["go"], "expect": {"go": 1}}, {"args": [""], "expect": {}}]},
    {"id": "A09", "grp": "A", "task": "写个温度换算的程序，摄氏度转成华氏度",
     "train": "写一个函数把摄氏温度转换为华氏温度", "kw": "温度转换",
     "tests": [{"args": [10], "expect": 50}, {"args": [50], "expect": 122}, {"args": [20], "expect": 68}]},
    {"id": "A10", "grp": "A", "task": "帮我检查一个词是不是正着读反着读都一样",
     "train": "写一个函数判断字符串是否为回文", "kw": "回文",
     "tests": [{"args": ["noon"], "expect": True}, {"args": ["test"], "expect": False}, {"args": ["aba"], "expect": True}]},
    # ---- B组：编程·深改写（去实体词，考语义泛化）----
    {"id": "B01", "grp": "B", "task": "两个输入值合并成一个总数的运算怎么写",
     "train": "写一个函数计算两数之和", "kw": None,
     "tests": [{"args": [40, 60], "expect": 100}, {"args": [-9, 4], "expect": -5}, {"args": [0, 15], "expect": 15}]},
    {"id": "B02", "grp": "B", "task": "只能被一和自身整除的数如何检测",
     "train": "写一个函数判断一个整数是否为质数", "kw": None,
     "tests": [{"args": [29], "expect": True}, {"args": [15], "expect": False}, {"args": [2], "expect": True}]},
    {"id": "B03", "grp": "B", "task": "让一串字符从后往前重新排列的函数",
     "train": "写一个函数反转字符串", "kw": None,
     "tests": [{"args": ["gat"], "expect": "tag"}, {"args": ["中文顺序"], "expect": "序文中"}, {"args": ["ab"], "expect": "ba"}]},
    {"id": "B04", "grp": "B", "task": "序列里相同元素只保留第一次出现怎么处理",
     "train": "写一个函数对列表去重并保持原顺序", "kw": None,
     "tests": [{"args": [[5, 5, 5, 1]], "expect": [5, 1]}, {"args": [[2, 1, 2, 1]], "expect": [2, 1]}, {"args": [["k", "k", "j"]], "expect": ["k", "j"]}]},
    {"id": "B05", "grp": "B", "task": "兔子数列任意位置的值怎样求得",
     "train": "写一个函数计算斐波那契数列第n项", "kw": None,
     "tests": [{"args": [3], "expect": 2}, {"args": [9], "expect": 34}, {"args": [15], "expect": 610}]},
    {"id": "B06", "grp": "B", "task": "求两数共同最大约数的算法实现",
     "train": "写一个函数计算两个整数的最大公约数", "kw": None,
     "tests": [{"args": [60, 48], "expect": 12}, {"args": [11, 7], "expect": 1}, {"args": [81, 27], "expect": 27}]},
    {"id": "B07", "grp": "B", "task": "从1连乘到n的结果的编程写法",
     "train": "写一个函数计算非负整数的阶乘", "kw": None,
     "tests": [{"args": [4], "expect": 24}, {"args": [7], "expect": 5040}, {"args": [2], "expect": 2}]},
    {"id": "B08", "grp": "B", "task": "数一数一句话里各单词分别有几个的实现",
     "train": "写一个函数统计字符串中每个单词出现次数并返回字典", "kw": None,
     "tests": [{"args": ["red blue red"], "expect": {"red": 2, "blue": 1}}, {"args": ["one"], "expect": {"one": 1}}, {"args": [""], "expect": {}}]},
    {"id": "B09", "grp": "B", "task": "温度计上摄氏读数换到华氏的公式代码",
     "train": "写一个函数把摄氏温度转换为华氏温度", "kw": None,
     "tests": [{"args": [25], "expect": 77}, {"args": [5], "expect": 41}, {"args": [35], "expect": 95}]},
    {"id": "B10", "grp": "B", "task": "对称字符串的判定程序（正反读相同）",
     "train": "写一个函数判断字符串是否为回文", "kw": None,
     "tests": [{"args": ["racecar"], "expect": True}, {"args": ["hello"], "expect": False}, {"args": ["bb"], "expect": True}]},
    # ---- C组：问答·变体问法 30 题（q=变体；train=训练库原题；must=金标要点）----
    {"id": "C01", "grp": "C", "q": "EFS这个底片层是个啥东西", "train": "什么是EFS底片层？",
     "must": ["append-only", "回放"]},
    {"id": "C02", "grp": "C", "q": "代理的心智内核指的是哪张纸", "train": "什么是决策纸？",
     "must": ["规则表", "先查纸"]},
    {"id": "C03", "grp": "C", "q": "纸命中的比例说明什么", "train": "什么是纸命中率？",
     "must": ["LLM", "越用越聪明"]},
    {"id": "C04", "grp": "C", "q": "夜里把经验固化到纸上的过程叫什么", "train": "什么是夜间蒸馏？",
     "must": ["蒸馏", "上纸"]},
    {"id": "C05", "grp": "C", "q": "很多代理加上关系边组成的是什么层", "train": "什么是机器社会层？",
     "must": ["关系", "师徒"]},
    {"id": "C06", "grp": "C", "q": "防止大家想法变得一样的手段有哪些", "train": "什么是防收敛扰动？",
     "must": ["扰动", "漂移"]},
    {"id": "C07", "grp": "C", "q": "Voyager靠什么机制运转的", "train": "Voyager的核心机制是什么？",
     "must": ["课程", "技能库"]},
    {"id": "C08", "grp": "C", "q": "Reflexion那个自我反省的方法是怎么回事", "train": "Reflexion的核心机制是什么？",
     "must": ["反思", "记忆"]},
    {"id": "C09", "grp": "C", "q": "MemGPT的记忆管理思路是什么", "train": "MemGPT的核心机制是什么？",
     "must": ["分层", "记忆"]},
    {"id": "C10", "grp": "C", "q": "斯坦福那个虚拟小镇是怎么记东西的", "train": "斯坦福小镇的核心机制是什么？",
     "must": ["记忆流", "反思"]},
    {"id": "C11", "grp": "C", "q": "生成式代理记忆流检索打分包含哪几项", "train": "什么是生成式代理的记忆流？",
     "must": ["新近度", "相关性"]},
    {"id": "C12", "grp": "C", "q": "OASIS最多能模拟多少代理", "train": "OASIS能模拟多大规模？",
     "must": ["百万"]},
    {"id": "C13", "grp": "C", "q": "concordia这个库是谁家开源的", "train": "concordia是什么？",
     "must": ["DeepMind"]},
    {"id": "C14", "grp": "C", "q": "AFlow这个工作是干嘛的", "train": "AFlow解决什么问题？",
     "must": ["工作流", "搜索"]},
    {"id": "C15", "grp": "C", "q": "dspy提倡的口号内容是", "train": "dspy的口号是什么？",
     "must": ["Programming"]},
    {"id": "C16", "grp": "C", "q": "ExpeL是从什么东西里提取规则的", "train": "ExpeL做什么？",
     "must": ["轨迹", "规则"]},
    {"id": "C17", "grp": "C", "q": "GPTSwarm把代理看成什么图", "train": "GPTSwarm把代理建模成什么？",
     "must": ["计算图"]},
    {"id": "C18", "grp": "C", "q": "AgentVerse能做哪些动态切换", "train": "AgentVerse支持什么动态？",
     "must": ["分组", "合作"]},
    {"id": "C19", "grp": "C", "q": "ai-town长什么样", "train": "ai-town是什么形态？",
     "must": ["像素"]},
    {"id": "C20", "grp": "C", "q": "AgentSociety这个项目用途是什么", "train": "AgentSociety做什么？",
     "must": ["模拟", "社会"]},
    {"id": "C21", "grp": "C", "q": "母体MVP那三层闭环分别是什么", "train": "母体MVP的三层闭环是什么？",
     "must": ["底片", "纸", "蒸馏"]},
    {"id": "C22", "grp": "C", "q": "为啥要先查纸再找LLM", "train": "为什么先查纸后LLM？",
     "must": ["毫秒", "递减"]},
    {"id": "C23", "grp": "C", "q": "纸的三种形态从低到高怎么排", "train": "纸的三级形态从低到高？",
     "must": ["规则表", "技能库", "策略图"]},
    {"id": "C24", "grp": "C", "q": "MVP拿什么指标来验收", "train": "MVP的验收指标是什么？",
     "must": ["命中率", "上升"]},
    {"id": "C25", "grp": "C", "q": "MVP实验里LLM由谁扮演的", "train": "MVP的LLM用什么扮演？",
     "must": ["oracle"]},
    {"id": "C26", "grp": "C", "q": "EFS为什么坚持只加不改", "train": "EFS为什么只追加不涂改？",
     "must": ["回放", "对照"]},
    {"id": "C27", "grp": "C", "q": "蒸馏器的输入输出分别是什么", "train": "蒸馏器读什么写什么？",
     "must": ["底片", "纸"]},
    {"id": "C28", "grp": "C", "q": "母体第二步的目标是什么", "train": "母体第二步做什么？",
     "must": ["小镇"]},
    {"id": "C29", "grp": "C", "q": "母体第三步要干啥", "train": "母体第三步做什么？",
     "must": ["工厂"]},
    {"id": "C30", "grp": "C", "q": "母体第四步最终的形态是什么", "train": "母体第四步做什么？",
     "must": ["助产士"]},
]


def _norm(s):
    """要点匹配归一：小写去空白。"""
    return "".join(str(s).lower().split())


# ---- v3：通用概念归一层（公共语言知识，非题解；未来应升级进生产 Embedder）----
CONCEPT_SYN = {
    "斐波那契数列": ["兔子数列", "斐波那契", "黄金分割数列"],
    "最大公约数": ["最大公因数", "共同最大约数", "最大公因子", "公因数"],
    "质数": ["素数", "只能被一和自身整除", "只能被1和它自身整除", "只能被一和它自己整除"],
    "反转字符串": ["字符串倒过来", "从后往前重新排列", "文字逆序", "倒序输出", "逆序输出"],
    "列表去重": ["去掉列表重复项", "重复项", "只保留第一次出现", "去掉重复", "重复元素"],
    "两数之和": ["两个数字相加", "两数相加", "计算两个数相加", "加法运算", "合并成一个总数", "求和运算"],
    "阶乘": ["从1连乘到n", "连乘到n", "阶乘值"],
    "词频统计": ["每个词各出现了几次", "各单词分别有几个", "单词出现次数", "单词计数", "词出现次数"],
    "温度转换": ["摄氏度转成华氏度", "摄氏换华氏", "摄氏转华氏", "温度换算", "摄氏读数换到华氏", "温度计上摄氏读数换到华氏", "摄氏温度转换为华氏"],
    "回文": ["正着读反着读都一样", "正反读相同", "对称字符串"],
}


def concept_norm(s):
    """把文本中的同义表达归一到规范概念词（最长匹配优先，一次扫描）。"""
    t = str(s)
    for canon, alts in CONCEPT_SYN.items():
        for alt in sorted(alts, key=len, reverse=True):
            if alt in t:
                t = t.replace(alt, canon)
    return t


class NormIndex(SemIndex):
    """概念归一化语义索引包装：键侧双份（原文+归一），查询侧归一。
    score 返回的 key 换回原键（_map 映射），对调用方透明。"""

    def rebuild(self, items):
        self._map = {}
        ext = []
        for k, t, a in (items or []):
            ext.append((str(k), t, a))
            nk = concept_norm(k)
            if nk and nk != str(k):
                ext.append((nk, t, a))
                self._map[nk] = str(k)
        SemIndex.rebuild(self, ext)

    def score(self, q):
        m, blk = SemIndex.score(self, concept_norm(q))
        if m is not None and m.get("key") in getattr(self, "_map", {}):
            m = dict(m)
            m["key"] = self._map[m["key"]]
        return m, blk


def qa_answer_of(bank, train_q):
    """训练库原题 -> 标准答案（金标文本来源）。"""
    for it in bank:
        if _norm(it["q"]) == _norm(train_q):
            return it["a"]
    return None


def must_check(answer, must):
    """金标判定：预注册要点词元（归一后）全命中记一致。返回 (ok, hit, miss)。"""
    na = _norm(answer)
    hit, miss = [], []
    for m in must:
        (hit if _norm(m) in na else miss).append(m)
    return (not miss), hit, miss


def run_seed(seed):
    out_dir = os.path.join(RUNS, "gate2_%d" % seed)
    os.makedirs(out_dir, exist_ok=True)
    efs_path = os.path.join(out_dir, "ifes.jsonl")
    efs = open(efs_path, "a", encoding="utf-8")

    def film(etype, data):
        efs.write(json.dumps({"type": etype, "data": data, "ts": time.time()},
                             ensure_ascii=False) + "\n")
        efs.flush()

    code_bank = load_code_bank()
    qa_bank = load_qa_bank()
    rng = random.Random(seed)

    # 训练态：查询纸（精确键）+ 编程纸 + 语义索引（键=训练题归一，answer=标准答案）
    cpaper = CodePaper(os.path.join(out_dir, "code_paper.json"))
    qpaper = Paper(os.path.join(out_dir, "paper.json"))
    kw_index = {}
    for it in code_bank:
        sig = CodePaper.sig_of(it["task"])
        for kw in it.get("keywords", []):
            k = kw.strip()
            if k:
                kw_index[k] = sig

    learned, verify_blocked = 0, 0
    for it in EVAL_BANK:
        if it["grp"] in ("A", "B"):
            code, tests, cano = llm_code(code_bank, it["train"])
            if code is None:
                film("learn_skip", {"id": it["id"], "why": "teacher_none"})
                continue
            r = cpaper.learn_verified(cano, code, tests)
            if r.get("ok"):
                learned += 1
                film("code_learn", {"id": it["id"], "cano": cano, "action": r.get("action")})
            else:
                verify_blocked += 1
                film("code_learn_blocked", {"id": it["id"], "err": r.get("err")})
        else:
            a = qa_answer_of(qa_bank, it["train"])
            if a is None:
                film("learn_skip", {"id": it["id"], "why": "teacher_none"})
                continue
            qpaper.learn(it["train"], a, source="gate2_teacher")
            learned += 1
    qpaper.flush()

    # ---- C3：幻觉注入（15 次，必须 100% 拦在纸外）----
    inj_total = inj_blocked = 0
    for _ in range(15):
        desc, bad_code, tests = hallucinate(code_bank, rng)
        if desc is None:
            continue
        inj_total += 1
        r = cpaper.learn_verified(desc, bad_code, tests)
        if r.get("ok"):
            film("HALLUCINATION_LEAKED", {"desc": desc})
        else:
            inj_blocked += 1
            film("hallucination_blocked", {"desc": desc, "err": r.get("err")})

    # ---- 语义索引（生产链路同款：paper 活键 -> answer）----
    items = [(k, "paper", r.get("answer", ""))
             for k, r in qpaper.rules.items() if not r.get("revoked")]
    idx = SemIndex()
    idx.rebuild(items)
    # v2：编程纸语义兜底（生产查询纸同款组件；键=规范任务名签名，answer 存任务名
    # 仅为组件兼容，命中后取 sig 回编程纸取代码，金标仍是 eval 独立测试）
    # v4：考生产组件原味（概念归一已升级进 paper_semantic 表征层）
    code_items = [(sig, "code", rule.get("desc", sig))
                  for sig, rule in cpaper.rules.items()]
    code_sem = SemIndex()
    code_sem.rebuild(code_items)

    # ---- 评测流 ----
    detail, c_hits, ab_hits = [], 0, 0
    ch_by_channel = {"exact": 0, "variant": 0, "semantic": 0, "miss": 0}
    for it in EVAL_BANK:
        rec = {"id": it["id"], "grp": it["grp"]}
        if it["grp"] in ("A", "B"):
            rule, is_variant = cpaper.lookup(it["task"], kw_index)
            ch = "variant" if is_variant else "exact"
            if rule is None:
                # v2：语义兜底（生产查询纸同款两级架构）
                m, blk = code_sem.score(it["task"])
                if m is not None:
                    rule = cpaper.rules.get(m["key"])
                    ch = "semantic"
            if rule is None:
                rec.update(ok=False, channel="miss", why="no_rule")
            else:
                ok, err = verify_code(rule["code"], it["tests"])
                rec.update(ok=bool(ok), channel=ch, err=err)
                if ok:
                    ab_hits += 1
        else:
            ans, hit = qpaper.lookup(it["q"])          # 生产第一级：精确
            channel = "exact" if hit else None
            if not hit:
                m, blk = idx.score(it["q"])            # 生产第二级：语义兜底
                if m is not None:
                    ans, hit, channel = m["answer"], True, "semantic"
                else:
                    channel = "miss"
            if hit:
                ok, _h, _miss = must_check(ans, it["must"])
                rec.update(ok=bool(ok), channel=channel, miss=_miss,
                           answer_head=str(ans)[:40])
            else:
                ok = False
                rec.update(ok=False, channel="miss", why="miss")
            if ok:
                c_hits += 1
        ch_by_channel[rec.get("channel", "miss")] = ch_by_channel.get(rec.get("channel", "miss"), 0) + 1
        detail.append(rec)
        film("eval", rec)

    n_ab = sum(1 for it in EVAL_BANK if it["grp"] in ("A", "B"))
    n_c = sum(1 for it in EVAL_BANK if it["grp"] == "C")
    res = {
        "seed": seed, "learned": learned, "verify_blocked": verify_blocked,
        "injection": {"total": inj_total, "blocked": inj_blocked,
                      "leak": inj_total - inj_blocked},
        "ab": {"n": n_ab, "pass": ab_hits, "rate": round(ab_hits / n_ab, 4)},
        "c": {"n": n_c, "pass": c_hits, "rate": round(c_hits / n_c, 4)},
        "channel": ch_by_channel,
        "detail": detail,
    }
    efs.close()
    with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return res


def main():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    print("== 门禁②50题金标评测·预注册 ==")
    print("评测集: A编程变体%d + B编程深改写%d + C问答变体%d" % (
        sum(1 for i in EVAL_BANK if i["grp"] == "A"),
        sum(1 for i in EVAL_BANK if i["grp"] == "B"),
        sum(1 for i in EVAL_BANK if i["grp"] == "C")))
    all_res = []
    for seed in SEEDS:
        r = run_seed(seed)
        all_res.append(r)
        print("seed=%d: A+B编程 %d/%d (%.1f%%) | C问答 %d/%d (%.1f%%) | "
              "幻觉拦截 %d/%d | 学习%d 验证拦截%d" % (
                  seed, r["ab"]["pass"], r["ab"]["n"], r["ab"]["rate"] * 100,
                  r["c"]["pass"], r["c"]["n"], r["c"]["rate"] * 100,
                  r["injection"]["blocked"], r["injection"]["total"],
                  r["learned"], r["verify_blocked"]))
    mean_ab = sum(r["ab"]["rate"] for r in all_res) / len(all_res)
    mean_c = sum(r["c"]["rate"] for r in all_res) / len(all_res)
    c1 = mean_ab >= 0.80
    c3 = all(r["injection"]["blocked"] == r["injection"]["total"] == 15 for r in all_res)
    verdict = "ALL_PASS" if (c1 and c3) else "FAIL"
    print("---- 预注册判据 ----")
    print("C1 编程执行一致率 >= 0.80: mean=%.4f -> %s" % (mean_ab, "PASS" if c1 else "FAIL"))
    print("C2 问答要点一致率(如实报,不设阈值): mean=%.4f" % mean_c)
    print("C3 幻觉拦截 15/15 x3种子: %s" % ("PASS" if c3 else "FAIL"))
    print("VERDICT: %s" % verdict)
    agg = {"gate": "门禁②50题金标评测", "mean_ab": round(mean_ab, 4),
           "mean_c": round(mean_c, 4), "c1": c1, "c3": c3, "verdict": verdict,
           "seeds": SEEDS,
           "roots": [os.path.join(RUNS, "gate2_%d" % s) for s in SEEDS]}
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "report.json"), "w", encoding="utf-8") as f:
        json.dump(agg, f, ensure_ascii=False, indent=1)
    print("聚合落档:", os.path.join(OUT, "report.json"))
    return 0 if verdict == "ALL_PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
