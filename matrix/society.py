# -*- coding: utf-8 -*-
"""第三层·机器社会层：多代理小镇 MVP（落地路线第 2 步）。

设计文档：代理 N 个，关系边（生人/盟友/师徒/对手）随交互演化，
关系=调用语言与纸的调制参数；四扰动防收敛：
  ① 随机事件（夜间遗忘）② 新代理入社（携外部纸）
  ③ 环境漂移（题库逐日开放）④ 跨纸迁移（师徒授业+请教学习）。

请教机制（关系的调制作用）：social 代理纸未命中→先向最厚的盟友/师傅
请教，对方纸命中=零 LLM 的社会化算力脱离；lonely 对照代理从不请教
直接升 LLM。请教成功夜间蒸馏进自己纸（source=peer）——社会化学习。
"""
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import live
import oracle_teacher as teacher
from distill_conf import distill
from ifes import IFES
from paper import Paper

EXPLORE_EPS = 0.15   # 请教探索率：ε 概率随机换请教对象（多对象请教，防单点僵化）
RECONCILE_P = 0.4    # 对手和解率：每晚 rival 边概率复活（时间治愈，拓扑流动）


def distill_ask(efs, paper, since_seq=0):
    """请教轨迹蒸馏：同伴答案固化进自己的纸（source=peer）。

    since_seq：只扫该序号之后的增量（实时化后夜间兜底只补当天漏网，
    不重扫全量——被遗忘的旧规则不得在夜间悄悄复活，遗忘=靠未来对话重学）。"""
    for ev in efs.replay():
        if (ev["type"] == "ask_peer" and ev["data"].get("hit")
                and ev["seq"] > since_seq):
            d = ev["data"]
            paper.learn(d["q"], d["a"], source="peer")


class TownAgent:
    """小镇代理循环：先查纸→(social)请教盟友/师傅→升 LLM。全轨迹记自己底片。"""

    def __init__(self, name, personality, run_dir, bank):
        self.name = name
        self.personality = personality  # social | lonely
        self.bank = bank
        d = os.path.join(run_dir, name)
        os.makedirs(d, exist_ok=True)
        self.efs = IFES(os.path.join(d, "ifes.jsonl"))
        self.paper = Paper(os.path.join(d, "paper.json"))
        self.counts = {"q": 0, "paper": 0, "ask": 0, "llm": 0}

    def turn(self, q, society):
        """一轮交互：返回 (答案, 决策来源 paper|peer|llm)。命中后登记路由纸。"""
        self.efs.append("query", {"q": q})
        self.counts["q"] += 1
        ans, hit = self.paper.lookup(q)
        if hit:
            self.efs.append("paper_hit", {"q": q, "a": ans})
            self.counts["paper"] += 1
            society.remember(q, self.name)
            return ans, "paper"
        if self.personality == "social":
            peer, p_ans = society.ask(self, q)
            if p_ans is not None:
                self.efs.append("ask_peer",
                                {"q": q, "a": p_ans, "to": peer.name, "hit": True})
                self.counts["ask"] += 1
                # 实时蒸馏：同伴答案落底片的同一跳即进自己纸（社会化即时学习）
                live.learn_paper(self.paper, q, p_ans, source="peer_live")
                society.remember(q, self.name)
                return p_ans, "peer"
        # 无人可请教/请教不中 → 升级 LLM（MVP 口径：oracle 教师桩）
        a = teacher.llm_answer(self.bank, q)
        self.efs.append("llm_answer", {"q": q, "a": a})
        self.paper.stats["llm_calls"] += 1
        self.counts["llm"] += 1
        self.paper.save()
        # 实时蒸馏：应答落底片的同一跳即上纸（不等夜间，对话即生长）
        live.learn_paper(self.paper, q, a)
        society.remember(q, self.name)
        return a, "llm"

    def night(self):
        """夜间兜底巡检：只扫上次兜底以来的增量（实时化语义）。

        实时蒸馏已在应答瞬间上纸，兜底只补当天漏网；被 night_forget
        遗忘的规则不在此复活——遗忘=靠未来真实对话重新实时学回。
        返回夜间新增规则数——实时化生效时应为 0（审计证据）。"""
        since = getattr(self, "_nighted_seq", 0)
        before = self.paper.size()
        distill(self.efs, self.paper, since_seq=since)
        distill_ask(self.efs, self.paper, since_seq=since)
        self._nighted_seq = self.efs.size()
        self.paper.save()
        return self.paper.size() - before


class Society:
    """关系边拓扑 + 请教结算 + 四扰动。边型：生人/盟友/师徒/对手。"""

    def __init__(self):
        self.agents = []
        self.edges = {}   # sorted(nameA,nameB) -> {type, master, ok, fail}
        self.evo = {"ally": 0, "mentor": 0, "rival": 0,
                    "teach": 0, "forget": 0, "reconcile": 0}
        self.registry = {}  # 题目路由纸：q -> set(命中过该题的代理名)

    def add_agent(self, ag, prior_rules=0, bank_items=None):
        """代理入社；携 prior_rules 条预学纸=新代理扰动（外部经验注入）。"""
        self.agents.append(ag)
        for other in self.agents:
            if other.name != ag.name:
                self.edges.setdefault(
                    tuple(sorted((ag.name, other.name))),
                    {"type": "stranger", "master": None, "ok": 0, "fail": 0})
        if bank_items and prior_rules:
            for it in bank_items[:prior_rules]:
                ag.paper.learn(it["q"], it["a"], source="prior")
            ag.efs.append("newcomer", {"prior_rules": prior_rules})

    def _edge(self, a, b):
        return self.edges[tuple(sorted((a.name, b.name)))]

    def remember(self, q, name):
        """题目路由纸登记：谁对该题有过成功决策（paper/peer/llm 均算见过）。"""
        self.registry.setdefault(q, set()).add(name)

    def _pick_peer(self, a, q):
        """请教路由三级：① 路由纸命中者（最可能懂该题的人）→ ② ε-探索随机
        换人（多对象请教防单点）→ ③ 贪心选纸最厚。可请教池=盟友+师傅+生人。"""
        cands = self._askable(a)
        if not cands:
            return None
        knows = [c for c in cands
                 if c.name in self.registry.get(q, ())]
        if knows:
            return max(knows, key=lambda x: x.paper.size())
        if random.random() < EXPLORE_EPS:
            return random.choice(cands)
        return max(cands, key=lambda x: x.paper.size())

    def ask(self, a, q):
        """A 请教 B：B 只用自己的纸答（不级联 LLM）；命中=社会化零LLM。
        ε-探索时换人请教：探索失败不记 fail（零代价探索，不误伤好边）。"""
        peer = self._pick_peer(a, q)
        if peer is None:
            return None, None
        explored = (
            len(self._askable(a)) > 1
            and random.random() < EXPLORE_EPS
            and peer is not self._greedy_peer(a))
        ans, hit = peer.paper.lookup(q)
        if hit:
            peer.paper.save()
            self._bump(a, peer, True)
            return peer, ans
        if not explored:
            self._bump(a, peer, False)
        return peer, None

    def _askable(self, a):
        """可请教对象列表（盟友+师傅+生人；对手不可请教）。"""
        cands = []
        for other in self.agents:
            if other.name == a.name:
                continue
            e = self._edge(a, other)
            if e["type"] in ("ally", "stranger") or (
                    e["type"] == "mentor" and e["master"] == other.name):
                cands.append(other)
        return cands

    def _greedy_peer(self, a):
        return max(self._askable(a), key=lambda x: x.paper.size())

    def _bump(self, a, b, ok):
        """关系演化：请教成功→生人升盟友，盟友多次受教且师厚于徒→拜师；
        从未成功且连续失败→降对手（不再请教）。"""
        e = self._edge(a, b)
        if ok:
            e["ok"] += 1
            if e["type"] == "stranger":
                e["type"] = "ally"
                self.evo["ally"] += 1
            elif (e["type"] == "ally" and e["ok"] >= 3
                  and b.paper.size() > a.paper.size()):
                e["type"] = "mentor"
                e["master"] = b.name
                self.evo["mentor"] += 1
        else:
            e["fail"] += 1
            if e["type"] in ("stranger", "ally") and e["fail"] >= 2 and e["ok"] == 0:
                e["type"] = "rival"
                self.evo["rival"] += 1

    def edge_counts(self):
        c = {"stranger": 0, "ally": 0, "mentor": 0, "rival": 0}
        for e in self.edges.values():
            c[e["type"]] += 1
        return c

    def night_teach(self):
        """跨纸迁移④：师傅每晚向徒弟授业 3 条徒弟没有的最热规则。"""
        for key, e in self.edges.items():
            if e["type"] != "mentor":
                continue
            master = self._by_name(e["master"])
            apprentice = self._by_name(
                key[0] if key[1] == e["master"] else key[1])
            if master is None or apprentice is None:
                continue
            new_items = [(k, r) for k, r in master.paper.rules.items()
                         if k not in apprentice.paper.rules]
            new_items.sort(key=lambda kr: -kr[1].get("hits", 0))
            take = new_items[:3]
            for k, r in take:
                apprentice.paper.learn(k, r["answer"], source="master")
            if take:
                apprentice.efs.append("teach",
                                      {"from": master.name, "n": len(take)})
                self.evo["teach"] += len(take)
                apprentice.paper.save()

    def night_reconcile(self):
        """对手和解通路（修复社会图僵化）：rival 边每晚概率复活为生人。

        语义=时间治愈+共同知识增长：两个对手在遗忘/授业后纸重新互补，
        重新值得试请教。evo 记 reconcile 次数，拓扑保持流动。
        """
        for key, e in self.edges.items():
            if e["type"] != "rival":
                continue
            if random.random() < RECONCILE_P:
                e["type"] = "stranger"
                e["ok"] = 0
                e["fail"] = 0
                self.evo["reconcile"] += 1

    def night_forget(self):
        """随机扰动①：随机一名代理遗忘 20% 纸规则（防收敛+考验恢复力）。"""
        victim = random.choice(self.agents)
        keys = list(victim.paper.rules.keys())
        n = len(keys) // 5
        if n > 0 and len(keys) - n >= 5:
            for k in random.sample(keys, n):
                del victim.paper.rules[k]
            victim.efs.append("forget", {"n": n})
            self.evo["forget"] += 1
            victim.paper.save()
            return victim.name
        return None

    def _by_name(self, name):
        for ag in self.agents:
            if ag.name == name:
                return ag
        return None
