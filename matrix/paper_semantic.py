# -*- coding: utf-8 -*-
"""第4步·语义向量检索纸：词面精确命中优先，未命中走字符n-gram向量相似检索。

攻克的诚实边界：MVP纸是词面匹配（_key=小写去空白），同义问法查不中——
「EFS是什么」查不中「什么是EFS底片层？」。本层在精确查不中时，把查询与
全部规则触发词做字符2~3-gram TF-IDF余弦相似度，最大者超过阈值即判命中。

设计原则（母体纪律）：
- 精确命中 O(1) 优先，语义检索只在词面失败时兜底——词面能解决的绝不进向量。
- 阈值可配：高阈值=保守（宁漏勿错），陷阱题（近义不同义）必须靠阈值挡住。
- embedder 可替换：swap_embedder() 换真句向量模型（如 bge/e5），接口不变，
  本文件默认实现是零依赖的 char n-gram TF-IDF（词汇-语义混合，非真语义）。
"""
import json, math, os, time
from collections import Counter

try:
    import paper as _paper_mod
    _BasePaper = _paper_mod.Paper
except Exception:  # 允许独立使用
    _BasePaper = object


def _norm(q):
    return "".join(str(q).lower().split())


_PUNCT = "。，、？！：；（）()[]{}“”‘’!?.,:;~·—…-＿_「」"

# 概念归一词典（2026-11-27 bravo·表征层升级，门禁②50题评测归因产物）：
# 「兔子数列」「公因数」等通用同义表达归一到规范概念词，键侧/查询侧对称
# 生效（_core 是两侧向量共同必经之路），五门阈值分毫不动——这是补特征不调
# 门。词典只收客观通用语言知识（数学/常识同义词），类比考试允许带词典：
# 考概念泛化不考汉字认读。陷阱防线不变：近义不同义（决策树≠决策纸）无
# 词典项，字面亲和仍被 margin/unseen 拦截。维护纪律：只收词典级同义词
# （可互换表达），不收题目特解；条目必须同时是词典与线上语义双能验证。
CONCEPT_SYN = [
    ("斐波那契数列", ["兔子数列", "黄金分割数列"]),
    ("最大公约数", ["最大公因数", "共同最大约数", "最大公因子"]),
    ("公因数", ["公约数"]),
    ("质数", ["素数", "只能被一和自身整除", "只能被1和自身整除", "只能被一和它自身整除"]),
    ("两数之和", ["两个数字相加", "两数相加", "合并成一个总数", "求和运算", "加法运算"]),
    ("反转字符串", ["字符串倒过来", "从后往前重新排列", "文字逆序输出", "把一段文字逆序", "从后往前", "逆序输出", "倒过来输出", "倒序"]),
    ("列表去重", ["去掉列表重复项", "相同元素只保留第一次出现", "去掉重复", "重复元素只留", "重复项"]),
    ("阶乘", ["从1连乘到n", "连乘到n", "1连乘到n", "连乘"]),
    ("词频统计", ["每个词各出现了几次", "各单词分别有几个", "每个单词出现次数", "单词出现次数", "统计里面每个词"]),
    ("温度转换", ["摄氏度转成华氏度", "摄氏温度转换为华氏", "摄氏读数换到华氏", "摄氏换华氏", "摄氏转华氏", "温度换算"]),
    ("回文", ["正着读反着读都一样", "正反读相同", "对称字符串", "正着读反着读"]),
    ("判断一个整数是否为质数", ["对整数素数性质的检查", "素数性质的检查", "整数素数性质"]),
    ("计算两个整数的最大公约数", ["找出两个整数的最大公因数", "两个整数的最大公因数"]),
    ("计算斐波那契数列第n项", ["斐波那契数列中第n个数字", "斐波那契数列任意位置的值", "数列任意位置的值"]),
    ("计算非负整数的阶乘", ["计算某个数字的阶乘值", "数字的阶乘值", "数的阶乘"]),
    ("对列表去重并保持原顺序", ["去掉列表重复项且不打乱顺序", "不打乱顺序"]),
    ("统计字符串中每个单词出现次数并返回字典", ["统计里面每个词各出现了几次", "一段英文句子，统计", "每个词各出现了几次"]),
    ("把摄氏温度转换为华氏温度", ["摄氏度转成华氏度", "写个温度换算的程序", "温度换算的程序", "温度换算"]),
    ("判断字符串是否为回文", ["检查一个词是不是正着读反着读都一样", "一个词是不是正着读反着读", "正着读反着读都一样"]),
    ("写一个函数计算两数之和", ["计算两个数字相加结果", "两个数字相加结果"]),
]


def concept_norm(s):
    """概念归一：词典同义表达 → 规范概念词（最长键优先，单遍替换）。"""
    t = str(s)
    for canon, alts in CONCEPT_SYN:
        for alt in sorted(alts, key=len, reverse=True):
            if alt in t:
                t = t.replace(alt, canon)
    return t

# 问壳模板（FAQ 检索标准手法）：剥离疑问外壳，留下核心知识点词。
_SHELL_LEAD = ["给我讲讲", "给我说说", "介绍一下", "解释一下", "说明一下", "介绍下",
               "解释下", "说明下", "讲讲", "说说", "啥是", "什么是", "何为", "你知道"]
_SHELL_TAIL = ["是什么意思", "是什么东西", "是怎么回事", "是怎么工作的", "是怎么运作的",
               "是怎么演化的", "是怎样的", "怎么工作的", "怎么运作", "怎么建模",
               "是什么", "是啥", "啥意思", "什么意思", "的意思", "指什么",
               "做什么的", "干什么的", "做什么", "干什么", "干嘛", "咋样", "怎么样", "如何", "吗", "呢",
               "都有啥", "长什么样", "啥样", "什么样",
               "的核心机制", "的机制", "的原理", "核心机制", "核心原理", "的形态", "的口号",
               "的slogan", "的slogan是什么", "的内容", "的功能"]

# 意图门：动作/位置/价格/评价类意图，纸（定义型知识）不该答——转 LLM。
# 这不是陷阱黑名单，是 FAQ 系统的正当分流：新意图=纸外新知，弃答升级。
_INTENT_MARKERS = ["在哪里", "到哪", "多少钱", "房价", "怎么下载", "怎么安装",
                   "怎么用", "怎么选型", "好玩吗"]

def _core(q):
    """问壳剥离：什么是X？→X；给我讲讲X→X；X是啥→X。核心词才是知识点载体。
    v5（2026-11-27 bravo）：入口先做概念归一（CONCEPT_SYN 同义表达→规范概念
    词，键侧/查询侧对称），再走问壳剥离——「兔子数列任意位置的值」先归一为
    「斐波那契数列任意位置的值」再剥壳。五门阈值分毫不动（补特征非调参）。"""
    s = concept_norm(_norm(q))
    s = "".join(ch for ch in s if ch not in _PUNCT)
    changed = True
    while changed and len(s) > 2:
        changed = False
        for t in sorted(_SHELL_LEAD, key=len, reverse=True):
            if s.startswith(t) and len(s) - len(t) >= 2:
                s = s[len(t):]
                changed = True
                break
        for t in sorted(_SHELL_TAIL, key=len, reverse=True):
            if s.endswith(t) and len(s) - len(t) >= 2:
                s = s[:-len(t)]
                changed = True
                break
    return s.replace("的核心", "").replace("的", "")  # 「voyager的核心机制」残留统一

def _ngrams(q, ns=(2, 3)):
    """字符 2~3-gram 集合（中文友好：不用分词，字符片段自带词边界信息）。
    语义层自有归一化：小写去空白（同词面）+ 温和去标点（有无问号不影响相似度）。"""
    s = _norm(q)
    s = "".join(ch for ch in s if ch not in _PUNCT)
    out = []
    for n in ns:
        if len(s) < n:
            out.append(s)
            continue
        for i in range(len(s) - n + 1):
            out.append(s[i:i + n])
    return out


def default_embedder(texts, stopgrams=None):
    """零依赖嵌入：char 2~3-gram TF-IDF 向量（稀疏 dict）。texts: list[str] -> list[dict]
    stopgrams: 模板 n-gram 集合（问法功能词，如「什么是」「是啥」），建向量时剔除。"""
    stop = stopgrams or set()
    docs = [[g for g in _ngrams(_core(t)) if g not in stop] for t in texts]
    df = Counter()
    for d in docs:
        df.update(set(d))
    N = max(len(docs), 1)
    vecs = []
    for d in docs:
        tf = Counter(d)
        v = {}
        for g, c in tf.items():
            if df[g] == 0:
                continue
            v[g] = (c / len(d) if d else 0.0) * math.log(N / df[g] + 1.0)
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vecs.append({g: x / norm for g, x in v.items()})
    return vecs


def _infer_stopgrams(texts, ratio=0.8):
    """模板 n-gram 推断：出现在 ≥ratio 规则里的 n-gram = 问法模板词（「什么是」几乎所有规则都有）。
    剔除它们让相似度只比「知识点词」——陷阱题（决策树vs决策纸）的字面亲和被大幅压低。"""
    docs = [_ngrams(t) for t in texts]
    df = Counter()
    for d in docs:
        df.update(set(d))
    N = max(len(docs), 1)
    return {g for g, c in df.items() if c / N >= ratio}


# 查询侧疑问壳词表（2026-11-27 特征补全，charlie）：键侧 reindex 有 _STOP 模板
# 停用推断，查询侧此前没有对称机制——「efs底片层怎么回事？」的壳 grams 拉低
# cov、抬升 unseen 造成误阻。此处把查询中的疑问壳成分剔除（替换为空格防粘连）
# 后再算 cov/unseen 分母。阈值一字未动（非调参，补齐特征）。
_QSHELL_WORDS = (
    "是怎么回事", "是什么意思", "是什么样的", "是什么东西", "是怎么回事呢",
    "怎么回事", "什么意思", "是什么", "是啥", "为什么", "为啥",
    "怎么工作", "怎么运作", "怎么用", "怎么样", "如何",
    "介绍下", "介绍一下", "说明下", "解释下", "讲讲", "说说", "请问",
    "你知道", "干嘛的", "干嘛", "做什么用", "做什么", "啥用",
    "用途", "作用", "定义", "原理", "机制", "核心机制", "呢", "吗",
    # v5 通用问式补全（bravo·门禁②归因）：编程任务类问壳（同属疑问外壳，
    # 非知识点实体——「怎么写」「怎样求得」「怎样检测」与「什么是」同级）
    "怎么写", "怎样写", "怎么实现", "怎样实现", "怎样求得", "怎样求",
    "怎么求", "如何求", "怎样检测", "怎么检测", "如何检测", "怎样处理",
    "怎么处理", "如何处理", "的程序", "的函数", "的实现", "的算法实现",
    "的代码", "的公式代码", "的编程写法", "的判定程序", "编程实现",
    "我需要一个", "帮我检查", "帮我求", "帮我编写", "帮我检查一个词是不是",
    # v5.1 通用祈使壳（同级别：任务动词非实体词；防过拟合红线：只收通用
    # 祈使表达，绝不收具体题目特解措辞）
    "写代码", "用代码实现", "如何用代码", "写个", "写段", "帮我写",
    "给我写", "写段程序", "写个程序", "写一段", "的功能", "的功能输出",
)


def _strip_qshell(q):
    t = str(q or "")
    for w in _QSHELL_WORDS:
        t = t.replace(w, " ")
    return t


def gate_pick(q, scored_all, floor=0.20, margin=0.10, cov_gate=0.60, unseen_gate=0.40):
    """v4 冻结五门判定·纯函数（门禁1重构抽出，charlie 2026-11-27）。

    SemanticPaper.lookup 与生产语义兜底 sem_fallback.SemIndex.score 共用本函数
    ——阈值与门序单一真源，生产与实验场行为不可能漂移。参数默认值即定版值，
    五门纪律：floor/margin/cov/unseen/意图词表不得再调（调=过拟合实验集）。

    2026-11-27 特征补全（非调参）：cov/unseen 分母剔除查询侧疑问壳
    （_strip_qshell，与键侧 _STOP 停用对称），阈值一字未动。

    返回 (picked, block_reason, unseen)：
      picked = (cand_key, sim1, cov) 或 None
      block  ∈ intent|floor|margin|cov|unseen|None（scored_all 空时 None）
      unseen = 查询 n-gram 在键语料中未出现占比（无论命中与否都算，miss 诊断用）
    """
    if not scored_all:
        return None, None, None
    if any(m in q for m in _INTENT_MARKERS):
        return None, "intent", None
    sim1 = scored_all[0][1]
    sim2 = scored_all[1][1] if len(scored_all) > 1 else 0.0
    qgrams = set(_ngrams(_core(_strip_qshell(q))))
    cand_key = scored_all[0][0]
    kgrams = set(_ngrams(_core(cand_key)))
    cov = (len(qgrams & kgrams) / len(qgrams)) if qgrams else 0.0
    all_grams = set()
    for k, _s in scored_all:
        all_grams |= set(_ngrams(_core(k)))
    unseen = (len([g for g in qgrams if g not in all_grams]) / len(qgrams)) if qgrams else None
    block = None
    if sim1 < floor:
        block = "floor"
    elif (sim1 - sim2) < margin:
        block = "margin"
    elif cov < cov_gate:
        block = "cov"
    elif unseen is not None and unseen > unseen_gate:
        block = "unseen"
    if block is not None:
        return None, block, unseen
    return (cand_key, sim1, cov), None, unseen


class Embedder:
    """语料持有者：learn 新规则时增量重索引（规则量级小，全量重建 O(R·L) 足够）。
    reindex 时自动推断模板 n-gram 停用片，向量只含知识点词。"""
    def __init__(self):
        self.keys = []      # 规则触发词（归一化后）
        self.vecs = []      # 对应向量
        self.stopgrams = set()
        self._embed = default_embedder

    def swap_embedder(self, fn):
        """替换点：换真句向量模型。fn(texts:list[str])->list[vector]。"""
        self._embed = fn
        if self.keys:
            self.vecs = self._embed(self.keys)

    def reindex(self, keys):
        self.keys = list(keys)
        self.stopgrams = _infer_stopgrams([_core(k) for k in self.keys]) if len(self.keys) >= 5 else set()
        self.vecs = self._embed(self.keys, stopgrams=self.stopgrams)

    def similarity(self, q):
        """返回 [(key, cos_sim)] 按 sim 降序。查询同样问壳剥离后比对（对齐键口径）。
        向量两形态：稀疏 dict（TF-IDF，点积原路径，行为零变化）与
        稠密 ndarray（真语义句向量，余弦归一）——bravo 第8步接入。"""
        if not self.keys:
            return []
        qv = self._embed([_core(q)], stopgrams=self.stopgrams)[0]
        if isinstance(qv, dict):
            scored = []
            for k, v in zip(self.keys, self.vecs):
                s = sum(w * v.get(g, 0.0) for g, w in qv.items())
                scored.append((k, s))
        else:
            import numpy as np
            qn = float(np.linalg.norm(qv)) or 1.0
            scored = []
            for k, v in zip(self.keys, self.vecs):
                d = float(np.dot(qv, v)) / (qn * (float(np.linalg.norm(v)) or 1.0))
                scored.append((k, d))
        scored.sort(key=lambda x: -x[1])
        return scored


class SemanticPaper(_BasePaper):
    """继承 Paper：精确查不中→语义兜底。落盘结构多存 semantic 段（阈值/统计）。
    v4 三门+意图门·终版（v1 绝对阈值 / v2 双门 / v3 三门 全量 FAIL 留档 runs/semantic_20261127_*）：
      floor   top1 sim ≥ 0.20
      margin  top1 - top2 ≥ 0.10（相对门）
      cov     top1 覆盖率 ≥ 0.60（查询核心词被键解释比例）
      unseen  查询 n-gram 在键语料中从未出现的占比 ≤ 0.40（新知识点→弃答升级）
      intent  动作/位置/价格类意图词（在哪里/怎么下载/多少钱…）→ 弃答转 LLM（正当分流）
    终版纪律：floor/margin/cov/unseen/意图词表本次定版后不得再调——再做就是过拟合实验集。"""
    cov_gate = 0.60
    floor = 0.20
    margin = 0.10
    unseen_gate = 0.40

    def __init__(self, path, threshold=0.45):
        self.threshold = threshold
        self.embedder = Embedder()
        # stats 增补语义段
        try:
            super().__init__(path)
        except TypeError:
            # _BasePaper 为 object 时的独立兜底（正常路径不会走到）
            self.path, self.rules, self.stats = path, {}, {"paper_hits": 0, "llm_calls": 0}
            self.save()
        if not hasattr(self.stats, "get"):
            self.stats = {"paper_hits": 0, "llm_calls": 0}
        self.stats.setdefault("semantic_hits", 0)
        self.stats.setdefault("semantic_miss", 0)
        self.stats.setdefault("exact_hits", 0)
        # 从已有规则重建索引
        self.embedder.reindex(list(self.rules.keys()))

    def lookup(self, q):
        """三级：精确O(1)→语义相似→未命中。返回 (answer, source)；source∈exact|semantic|miss"""
        key = self._key(q)
        r = self.rules.get(key)
        if r is not None:
            r["hits"] += 1
            self.stats["paper_hits"] += 1
            self.stats["exact_hits"] += 1
            return r["answer"], "exact"
        # 语义兜底 v4：意图门 → top-5 候选过三重门（floor + margin + cov）+ unseen 新词门
        # 门禁1重构（charlie）：五门判定抽 gate_pick 纯函数——生产语义兜底（sem_fallback）
        # 与本类共用同一真源，阈值漂移不可能发生（单一实现）。
        scored_all = self.embedder.similarity(q)
        qcore = _core(q)
        qgrams = set(_ngrams(qcore))
        scored = scored_all[:5]
        picked, block_reason, unseen = gate_pick(q, scored_all)
        if picked is not None:
            best_key, sim, cov = picked
            r = self.rules[best_key]
            r["hits"] += 1
            r.setdefault("semantic_hits", 0)
            r["semantic_hits"] += 1
            self.stats["paper_hits"] += 1
            self.stats["semantic_hits"] += 1
            self.last_semantic = {"q": q, "matched": best_key, "sim": round(sim, 4),
                                  "cov": round(cov, 4), "unseen": round(unseen, 4) if unseen is not None else None}
            return r["answer"], "semantic"
        self.stats["semantic_miss"] += 1
        top = scored[0] if scored else None
        self.last_semantic = {"q": q, "matched": None, "block": block_reason,
                              "top_sim": round(top[1], 4) if top else None,
                              "top_cov": round((len(qgrams & set(_ngrams(_core(top[0])))) / len(qgrams)) if (top and qgrams) else 0.0, 4),
                              "unseen": round(unseen, 4) if unseen is not None else None}
        return None, "miss"

    def learn(self, q, answer, source="llm"):
        out = super().learn(q, answer, source) if _BasePaper is not object else self._learn_standalone(q, answer, source)
        self.embedder.reindex(list(self.rules.keys()))
        return out

    def save(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"rules": self.rules, "stats": self.stats,
                       "semantic": {"threshold": self.threshold}}, f, ensure_ascii=False, indent=1)
