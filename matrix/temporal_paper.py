# -*- coding: utf-8 -*-
"""第三层新增纸形·时序纸（TemporalPaper）：回答「系统自身状态」类问题。

考古依据（alpha 第6步，runs/real_20261127_104803）：真人语言里
status_check「XX了吗」16% + what_now「现在该干什么」5% + counting 14%
+ location 1% ≈ 35% 是时序/意图型问题——它们的答案不在知识库里，
而在**系统自身运行状态**里。静态规则纸接不住（0%实证），因为：
  1) 同一问法不同时刻答案不同（「复制完成了吗」昨天=没有，今天=完成）；
  2) 答案是状态函数不是知识函数。

时序纸的三要素（全部确定性，零 LLM）：
  1) 意图模式表：正则形态学 → 意图（what_now/status_check/counting/location…）
  2) 槽位提取：从问句中挖「主语」（XX了吗 的 XX）→ 状态台账键
  3) 状态探针：意图 → 从运行时上下文 ctx（外部注入的真实状态源）取值成句

与静态纸的本质区别——答案带时效：每条状态记录带时间戳，lookup 时
按 stale 阈值诚实降级（「该状态为 N 分钟前记录」），绝不谎报新鲜。

接线约定：ctx 由宿主系统在每轮对话注入（真实接入点=任务清单/monitor/
schedule/文件系统探针）；本模块只定义协议，不伪造状态。

查找协议（与纸族一致）：lookup(q, ctx) → (answer, hit_bool)；
miss 时回落语义纸/LLM，绝不吞题。
"""
import json
import os
import re
import time


# ── 意图模式表（形态学，代码即纸）────────────────────────────────
INTENT_PATTERNS = [
    # 顺序即优先级：what_now 先于 status（「现在可以重启了吗」优先 what_now）
    ("what_now", re.compile(r"(现在|眼下|当前)[^。？?]{0,12}(干什么|做什么|该干嘛|咋办|怎么办|如何是好)")),
    ("what_now", re.compile(r"(下一步|接下来)[^。？?]{0,8}(干什么|做什么|干嘛|咋|怎么)")),
    ("what_now", re.compile(r"现在[^。？?]{0,6}(可以|能)[^。？?]{0,8}(重启|开始|继续|动手|动工|上线|发包)[^。？?]{0,4}吗")),
    ("status_check", re.compile(r"(了吗|了么|了没|好了吗|好了没|完成了|成功了|生效了|上传了|保存了|解决了|跑完了|打完了|装好了|搞定了|搞定没)")),
    ("status_check", re.compile(r"(还在(运行|跑|转)|有没有(完成|成功|生效))")),
    ("status_check", re.compile(r"((最新|更新|最新版|同步)[^。？?]{0,6}吗|是不是最新的)")),  # 确认型：是最新的吗
    ("counting", re.compile(r"(多少|几个|几条|几行|几个文件|几步|几轮|几条规则|数量|条数|总数)")),
    ("location", re.compile(r"(在哪|在哪里|路径是什么|给我路径|路径呢|位置在哪)")),
    ("feasibility", re.compile(r"(可行吗|可以吗|行不行|可不可以|会不会|靠谱吗|现实吗)")),
    ("why", re.compile(r"(为什么|为啥|什么原因|啥原因)")),
]

# 时序纸管辖的意图（其余识别但不拦截——交给知识线）
TEMPORAL_INTENTS = {"what_now", "status_check", "counting", "location"}

# 「XX了吗」主语提取：去尾部疑问助词，取剩余名词短语
_TAIL = re.compile(r"(了吗|了么|了没|好了吗|好了没|完成了|成功了|生效了|上传了|保存了|"
                   r"解决了|跑完了|打完了|装好了|搞定了|搞定没|还没|没有|吗|呢|？|\?|。|\s)+")


def _fmt_ts(ts):
    t = time.localtime(ts)
    return "%02d:%02d" % (t.tm_hour, t.tm_min)


def _lcs(a, b):
    """最长公共连续子串长度（通用模糊对齐，无词表定制）。"""
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ca = a[i - 1]
        for j in range(1, len(b) + 1):
            if ca == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


# 状态句疑问助词（用于切出主体短语：助词之前 = 主语）
_STATUS_PARTICLE = re.compile(r"(了吗|了没|好了吗|完成|成功|生效|上传|保存|解决|跑完|"
                              r"打完|装好|搞定|最新|同步|更新)")


class TemporalPaper:
    """时序纸：意图模式表 + 槽位台账 + 状态探针。"""

    def __init__(self, path, stale_sec=600):
        self.path = path
        self.stale_sec = stale_sec      # 超过此时长的状态在答案中诚实标注
        self.slots = {}                 # slot_key -> fact_key（学到的槽位映射，跨会话复用）
        self.stats = {"temporal_hits": 0, "temporal_miss": 0, "stale_warned": 0}
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                self.slots = d.get("slots", {})
                self.stats = d.get("stats", self.stats)
            except Exception:
                pass

    # ── 意图识别 ────────────────────────────────────────────
    def detect(self, q):
        """问句 → (intent, slot, matched_text)。intent=None 表示非时序形态。"""
        t = (q or "").strip()
        for intent, pat in INTENT_PATTERNS:
            m = pat.search(t)
            if m:
                slot = self._slot_of(t, intent)
                return intent, slot, m.group(0)
        return None, None, None

    def _slot_of(self, t, intent):
        if intent == "status_check":
            # 主体短语 = 第一个状态疑问助词之前的部分（「保存记忆了吗」→「保存记忆」）
            m = _STATUS_PARTICLE.search(t)
            head = t[:m.start()].strip(" ⚡,，。;；：:，") if m else t
            # 去掉前导寒暄/连接词
            head = re.sub(r"^(然后|那么|另外|还有|对了|请问|那个)+", "", head).strip()
            if not head:
                head = t.strip(" ⚡,，。;？?")
            return head[-16:] if head else ""
        if intent == "counting":
            m = re.search(r"([\u4e00-\u9fa5a-zA-Z0-9_]{1,12})[^。？?]{0,4}(多少|几个|几条|几行|几步|几轮)", t)
            return m.group(1) if m else ""
        if intent == "location":
            head = re.sub(r"(在哪|在哪里|路径是什么|给我路径|路径呢|位置在哪|？|\?|。|\s)+$", "", t).strip()
            return head[-16:] if head else ""
        return ""

    # ── 状态探针 ────────────────────────────────────────────
    def _match_fact(self, slot, facts):
        """槽位 → ctx.facts 键。三级对齐：精确 > 子串 > LCS≥2（通用 IR，无词表）。"""
        if not slot:
            return None
        if slot in facts:
            return slot
        for k in facts:
            if slot in k or k in slot:
                return k
        best_k, best_score = None, 0
        for k in facts:
            s = _lcs(slot, k)
            if s > best_score:
                best_k, best_score = k, s
        if best_score >= 2:
            return best_k
        # 学过的槽位映射优先兜底
        for pat, fk in self.slots.items():
            if pat in slot:
                return fk if fk in facts else None
        return None

    def _probe(self, intent, slot, ctx):
        """意图+槽位 → 答案串或 None。ctx 协议见模块头。None=不吞题，回落。"""
        facts = ctx.get("facts", {})
        now = ctx.get("now_ts", time.time())

        if intent == "what_now":
            na = ctx.get("next_action")
            if not na:
                return None
            done = sum(1 for f in facts.values() if f.get("status") == "done")
            total = len(facts)
            return "当前状态：%d/%d 项任务已完成；下一步：%s" % (done, total, na) if total \
                else "下一步：%s" % na

        if intent == "status_check":
            fk = self._match_fact(slot, facts)
            if fk is None:
                return None
            f = facts[fk]
            st = f.get("status", "unknown")
            label = {"done": "已完成 ✅", "doing": "进行中 ⏳", "fail": "失败 ❌",
                     "todo": "尚未开始"}.get(st, st)
            ans = "「%s」%s（%s 记录）" % (fk, label, _fmt_ts(f.get("at", now)))
            age = now - f.get("at", now)
            if age > self.stale_sec:
                self.stats["stale_warned"] += 1
                ans += "，注意：该状态为 %d 分钟前记录，可能已过期" % int(age // 60)
            return ans

        if intent == "counting":
            key = self._match_fact(slot, ctx.get("counters", {})) if ctx.get("counters") else None
            if key is None:
                return None
            v = ctx["counters"][key]
            return "「%s」当前计数：%s" % (key, v)

        if intent == "location":
            key = self._match_fact(slot, ctx.get("paths", {})) if ctx.get("paths") else None
            if key is None:
                return None
            return "「%s」路径：%s" % (key, ctx["paths"][key])

        return None

    # ── 查找（协议与 Paper/SemanticPaper 对齐）──────────────
    def lookup(self, q, ctx):
        """(answer, hit_bool)。hit=False 时调用方应回落语义纸/LLM。"""
        t0 = time.perf_counter()
        intent, slot, _m = self.detect(q)
        if intent not in TEMPORAL_INTENTS:
            self.stats["temporal_miss"] += 1
            return None, False
        ans = self._probe(intent, slot, ctx or {})
        dt = time.perf_counter() - t0
        self.last_latency = dt
        self.last_intent = intent
        if ans is None:
            self.stats["temporal_miss"] += 1
            return None, False
        self.stats["temporal_hits"] += 1
        return ans, True

    # ── 学习：槽位→台账键映射（形态不变，映射可积累）────────
    def learn_slot(self, slot, fact_key, source="live"):
        if slot and fact_key:
            self.slots[slot] = fact_key
            self.save()

    def save(self):
        d = os.path.dirname(self.path)
        if d:
            os.makedirs(d, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"slots": self.slots, "stats": self.stats},
                      f, ensure_ascii=False, indent=1)

    def size(self):
        return len(INTENT_PATTERNS)
