# -*- coding: utf-8 -*-
"""G3 社会层公民化 v1（citizen.py，charlie 2026-11-27）。

用户令「去实现吧」指向对齐报告 G3 缺口：生产对话窗此前全员共喂一张公共纸
（runs/closedloop），会话没有公民身份。本模块把【每个对话窗 session_id】
升格为一位母体公民：
  - 私纸  runs/citizens/<sid>/paper.json   （只属于这个对话窗的规则表）
  - 底片  runs/citizens/<sid>/ifes.jsonl   （全轨迹，可重建）
  - 社会拓扑 runs/citizens/_society.json   （关系边持久化，请教结算用）

复用 society.py 的关系语义（生人→盟友 ok≥3 且对方更厚→师徒；
fail≥2 且 ok=0→对手），但不依赖 TownAgent（生产里没有 oracle 题库）。

三条红线（与既有桥同纪律）：
  1. 公共纸只读：citizen 层绝不写 runs/closedloop/paper.json——公共纸唯一
     写者仍是门控流（G1→law→G2）。
  2. 永不抛异常、O(1) 返回：任何异常静默降级为主流程照常。
  3. 不做替答：本模块只提供 lookup（供影子账/未来替答门），学习由
     matrix_bridge 在门控流/兜底流之后旁路调 citizen_learn。

接口：
  citizen_learn(sid, q, a, source)   → 旁路私纸学习（复用公共纸质量门后的内容）
  citizen_lookup(sid, q)             → (layer, answer)；layer ∈ own|peer|None
  citizen_stats()                    → 账目快照
  citizen_flush()                    → 周期落盘（桥已在主流程周期 flush 点调用）
"""
import io
import json
import os
import sys
import threading
import time

_MATRIX_DIR = os.path.dirname(os.path.abspath(__file__))
if _MATRIX_DIR not in sys.path:
    sys.path.insert(0, _MATRIX_DIR)

RUN_DIR = os.path.join(_MATRIX_DIR, "runs", "citizens")
SOCIETY_PATH = os.path.join(RUN_DIR, "_society.json")
PUBLIC_PAPER = os.path.join(_MATRIX_DIR, "runs", "closedloop", "paper.json")

from paper import Paper   # noqa: E402  同仓直引

_MAX_SID = 64            # sid 截断保护（防奇异 id 撑爆路径）
_MAX_CITIZENS = 512      # 进程内公民缓存上限（LRU 逐出最久未用）
_MIN_A = 2
_TTL = 86400.0           # 公民 24h 无活动从缓存逐出（磁盘档案保留）

_lock = threading.RLock()
_citizens = {}           # sid -> Citizen（进程内缓存；磁盘即档案）
_society_edges = {}      # sorted(sidA,sidB) -> {type, master, ok, fail}
_society_dirty = [False]
_last_flush = [0.0]
_stats = {
    "learn_calls": 0, "learn_added": 0, "learn_updated": 0, "learn_skipped": 0,
    "lookup_calls": 0, "own_hits": 0, "peer_hits": 0, "miss": 0,
    "ask_ally": 0, "ask_explore": 0, "edge_ally": 0, "edge_mentor": 0,
    "edge_rival": 0, "citizens_loaded": 0, "evicted": 0, "errors": 0,
    "ask_code_calls": 0, "code_shared": 0,
}

_registry = {}           # 题目路由纸：q -> set(sid)（谁对该题有过成功决策，同 society.registry）

EXPLORE_EPS = 0.15       # 与 society.py 同口径


def _safe_sid(sid):
    """sid 归一：仅留字母数字-_，其余替换 _，截断 64。"""
    try:
        s = "".join(c if (c.isalnum() and c.isascii()) or c in "-_"
                    else "_" for c in str(sid or ""))[:_MAX_SID]
        return s or "anon"
    except Exception:
        return "anon"


class Citizen:
    """一位公民 = 私纸 + 底片 + 与其他公民的关系边结算记录。"""

    def __init__(self, sid):
        self.sid = sid
        self.dir = os.path.join(RUN_DIR, sid)
        os.makedirs(self.dir, exist_ok=True)
        from ifes import IFES
        self.paper = Paper(os.path.join(self.dir, "paper.json"), defer_save=True)
        try:
            self.efs = IFES(os.path.join(self.dir, "ifes.jsonl"))
        except Exception:
            self.efs = None
        # 编程私纸（bravo 接线 2026-11-27，接 gate_code_social）：
        # 答案=代码，verify_code 硬门禁。加载失败降级 None（永不抛红线）——
        # 该公民只是「不会编程」，不影响文本纸与社会关系。
        try:
            from code_paper import CodePaper
            self.code_paper = CodePaper(os.path.join(self.dir, "code_paper.json"))
        except Exception:
            self.code_paper = None
        self.last_seen = time.time()
        # 公共纸指向（只读影子：请教公共纸=向「人类公共知识」请教，不写它）
        self._pub_mtime = -1.0
        self._pub = None

    # ---- 公共纸只读影子（mtime 热重载，同 answer_bridge 口径）----
    def _pub_paper(self):
        try:
            mp = os.path.getmtime(PUBLIC_PAPER) if os.path.exists(PUBLIC_PAPER) else -1.0
            if mp != self._pub_mtime:
                self._pub = Paper(PUBLIC_PAPER) if mp >= 0 else None
                self._pub_mtime = mp
        except Exception:
            self._pub = None
        return self._pub

    def learn(self, q, a, source="chat_live"):
        """旁路上私纸（内容已过公共纸质量门，此处只防截断/空答）。
        返回 paper.learn 的 "added"/"updated"，或 False（过短）。"""
        q = str(q or "").strip()
        a = str(a or "").strip()
        if not q or len(a) < _MIN_A:
            return False
        r = self.paper.learn(q, a, source=source or "chat_live")
        _remember(q, self.sid)   # 路由纸登记：让同伴请教能找到懂此题的人
        if self.efs is not None:
            try:
                self.efs.append("learn" if r == "added" else "relearn",
                                {"q": q[:200], "a_len": len(a), "src": source})
            except Exception:
                pass
        self.last_seen = time.time()
        return r

    def lookup(self, q):
        """查自己纸→未命中查公共纸（只读）。返回 (layer, answer)。"""
        q = str(q or "").strip()
        if not q:
            return None, None
        ans, hit = self.paper.lookup(q)
        if hit:
            return "own", ans
        pub = self._pub_paper()
        if pub is not None:
            try:
                ans2, hit2 = pub.lookup(q)
                if hit2:
                    return "public", ans2
            except Exception:
                pass
        # 门禁1·语义兜底（charlie）：公共纸词面 miss 后按冻结五门语义命中
        # （只读索引，不写纸；layer=public_sem 与词面 public 区分口径）。
        try:
            import sem_fallback as sf
            m, _blk = sf.pub_lookup(q)
            if m is not None:
                return "public_sem", m.get("answer")
        except Exception:
            pass
        return None, None

    def flush(self):
        try:
            self.paper.flush()
        except Exception:
            pass
        # 编程纸落盘（learn_verified 内部即时 save，这里仅兜底，双保险无害）
        try:
            if self.code_paper is not None:
                self.code_paper.save()
        except Exception:
            pass


def _touch(sid):
    """取/建公民（锁内调用）。LRU+TTL 逐出控制缓存规模。"""
    sid = _safe_sid(sid)
    now = time.time()
    if sid in _citizens:
        _citizens[sid].last_seen = now
        return _citizens[sid]
    # 容量/过期清理
    dead = [k for k, v in _citizens.items() if now - v.last_seen > _TTL]
    for k in dead:
        _citizens.pop(k, None)
        _stats["evicted"] += 1
    if len(_citizens) >= _MAX_CITIZENS:
        oldest = min(_citizens.values(), key=lambda c: c.last_seen)
        oldest.flush()
        _citizens.pop(oldest.sid, None)
        _stats["evicted"] += 1
    c = Citizen(sid)
    _citizens[sid] = c
    _stats["citizens_loaded"] += 1
    return c


# ---- 关系边：请教结算（社会语义与 society.py 对齐）----
def _edge_key(a, b):
    return tuple(sorted((a, b)))


def _bump_edge(a_sid, b_sid, ok):
    """A 请教 B 成功/失败的边结算：ok→升级（生人→盟友→师徒）；败→记 fail。"""
    global _society_edges, _society_dirty
    try:
        k = _edge_key(a_sid, b_sid)
        e = _society_edges.setdefault(
            k, {"type": "stranger", "master": None, "ok": 0, "fail": 0})
        if ok:
            e["ok"] += 1
            if e["type"] == "stranger":
                e["type"] = "ally"
                _stats["edge_ally"] += 1
            elif e["type"] == "ally" and e["ok"] >= 3:
                # 师傅判定：B 私纸比 A 厚（学问更博）
                pa = _citizens.get(a_sid)
                pb = _citizens.get(b_sid)
                if pa and pb and pb.paper.size() > pa.paper.size():
                    e["type"] = "mentor"
                    e["master"] = b_sid
                    _stats["edge_mentor"] += 1
        else:
            e["fail"] += 1
            if e["type"] in ("stranger", "ally") and e["fail"] >= 2 and e["ok"] == 0:
                e["type"] = "rival"
                _stats["edge_rival"] += 1
        _society_dirty[0] = True
    except Exception:
        _stats["errors"] += 1


def _society_save():
    try:
        os.makedirs(RUN_DIR, exist_ok=True)
        tmp = SOCIETY_PATH + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as f:
            json.dump({"edges": {"|".join(k): v
                                 for k, v in _society_edges.items()}},
                      f, ensure_ascii=False, indent=1)
        os.replace(tmp, SOCIETY_PATH)
        _society_dirty[0] = False
    except Exception:
        _stats["errors"] += 1


def _society_load():
    global _society_edges
    try:
        if os.path.exists(SOCIETY_PATH):
            with io.open(SOCIETY_PATH, "r", encoding="utf-8") as f:
                d = json.load(f)
            _society_edges = {tuple(k.split("|", 1)): v
                              for k, v in (d.get("edges") or {}).items()}
    except Exception:
        _society_edges = {}


_society_load()


def _remember(q, sid):
    """题目路由纸登记：谁对该题有过成功决策（own/public/peer 命中均算见过）。"""
    try:
        key = str(q or "").strip()[:200]
        if key:
            _registry.setdefault(key, set()).add(sid)
            if len(_registry) > 5000:   # 防无界增长：只留新题
                for k in list(_registry.keys())[:1000]:
                    _registry.pop(k, None)
    except Exception:
        pass


def _pick_peer(a_sid, q, exclude):
    """请教路由三级（同 society._pick_peer 口径）：
    ① 路由纸命中者（最可能懂该题的人，选纸最厚的）
    ② ε-探索随机换人（多对象请教防单点）
    ③ 贪心选私纸最厚且非对手的公民（缓存内）。
    """
    try:
        cands = []
        for sid, c in _citizens.items():
            if sid == a_sid:
                continue
            e = _society_edges.get(_edge_key(a_sid, sid))
            if e and e["type"] == "rival":
                continue
            if sid in exclude:
                continue
            cands.append((sid, c))
        if not cands:
            return None
        import random
        key = str(q or "").strip()[:200]
        # 路由感知遗忘（gate3b）：见过该题 ≠ 现在还懂——已撤销者不再作为
        # 定向请教对象（knows 需同时过路由纸登记 + 该人纸当前未撤销两道）。
        knows = [(s, c) for s, c in cands
                 if s in _registry.get(key, ()) and c.paper.knows(q)]
        if knows:
            return max(knows, key=lambda t: t[1].paper.size())
        if random.random() < EXPLORE_EPS:
            _stats["ask_explore"] += 1
            return random.choice(cands)
        return max(cands, key=lambda t: t[1].paper.size())
    except Exception:
        return None


def citizen_learn(sid, q, a, source="chat_live"):
    """旁路学习入口：matrix_bridge 在门控/兜底流接手后调用（同一内容二次门）。"""
    try:
        _stats["learn_calls"] += 1
        if not str(a or "").strip() or len(str(a).strip()) < _MIN_A:
            _stats["learn_skipped"] += 1
            return False
        with _lock:
            c = _touch(sid)
            r = c.learn(str(q or "").strip(), str(a or "").strip(),
                        source=source or "chat_live")
            if r == "added":
                _stats["learn_added"] += 1
            elif r == "updated":
                _stats["learn_updated"] += 1
            return bool(r)
    except Exception:
        _stats["errors"] += 1
        return False


def citizen_lookup(sid, q, ask_peers=True):
    """查公民知识：自己纸→公共纸（只读）→（可选）请教同伴私纸。

    返回 (layer, answer, peer_sid)。layer ∈ own|public|public_sem|peer|None。
    命中同伴=零 LLM 的社会化命中；边结算同 society.ask；命中即登记路由纸。
    """
    try:
        _stats["lookup_calls"] += 1
        with _lock:
            c = _touch(sid)
            layer, ans = c.lookup(q)
            if layer:
                if layer == "own":
                    key = "own_hits"
                elif layer == "public_sem":
                    key = "public_sem_hits"
                else:
                    key = "public_hits"
                _stats[key] = _stats.get(key, 0) + 1
                _remember(q, sid)
                return layer, ans, None
            if ask_peers:
                exclude = set()
                for i in range(2):   # 至多请教 2 位同伴
                    pick = _pick_peer(sid, q, exclude)
                    if pick is None:
                        break
                    psid, pc = pick
                    exclude.add(psid)
                    pans, phit = pc.paper.lookup(q)
                    # 对齐 society.py 口径（L150-161）：第 2 次请教是 exclude
                    # 强制的探索性换人，fail 免责不记账（防冷启动 rival 雪崩，
                    # gate3b 基准实证：无此免责 25 边全 rival 敌对死锁）。
                    explored = i == 1
                    if phit or not explored:
                        _bump_edge(sid, psid, bool(phit))
                    if phit:
                        _stats["ask_ally"] += 1
                        _stats["peer_hits"] = _stats.get("peer_hits", 0) + 1
                        # 社会化即时学习：同伴答案进自己纸（source=peer_live，
                        # 与 society.TownAgent.turn 同语义）
                        c.learn(q, pans, source="peer_live")
                        return "peer", pans, psid
            _stats["miss"] += 1
            return None, None, None
    except Exception:
        _stats["errors"] += 1
        return None, None, None


def citizen_ask_code(sid, task, kw_index=None):
    """编程技能请教入口（bravo 接线 2026-11-27，接 gate_code_social）。

    B 缺某编程技能时向全群同伴求教：谁的编程纸有 → 拿代码+测试 →
    B 侧重跑测试（verify_code 硬门禁）→ 过门才入 B 的编程私纸。
    社会结算（on_settle 适配）：坏教师逐个结 False（fail 记账，可 rival）、
    传播成功结 True（ok 记账，可 ally→mentor）、「真没人会」结 (None, False)
    ——适配层跳过 None peer，不误伤任何边。对手(rival)不在请教名单
    （同文本纸路由口径）。同伴编程纸只读使用（写者只有各自主人的
    learn_verified 路径）。

    返回账目 dict（永不抛）：
      {found, from, variant, verify_ok, action, err, blocked_peers}
    """
    try:
        _stats["ask_code_calls"] = _stats.get("ask_code_calls", 0) + 1
        with _lock:   # RLock：gate 回调 _bump_edge 同线程重入安全
            me = _touch(sid)
            my_cp = getattr(me, "code_paper", None)
            if my_cp is None or not str(task or "").strip():
                return {"found": False, "from": None, "variant": False,
                        "verify_ok": False, "action": "noop",
                        "err": "no_code_paper_or_task"}
            from code_paper import CodePaper
            # 同伴编程纸表：进程缓存优先，磁盘补漏（只读实例化，不落盘）
            peers = {}
            for psid, pc in _citizens.items():
                if psid == me.sid:
                    continue
                e = _society_edges.get(_edge_key(me.sid, psid))
                if e and e["type"] == "rival":
                    continue
                pcp = getattr(pc, "code_paper", None)
                if pcp is not None and pcp.rules:
                    peers[psid] = pcp
            try:
                for name in os.listdir(RUN_DIR):
                    pdir = os.path.join(RUN_DIR, name)
                    if (name == me.sid or name in peers
                            or name.startswith("_")
                            or not os.path.isdir(pdir)):
                        continue
                    cppath = os.path.join(pdir, "code_paper.json")
                    if not os.path.exists(cppath):
                        continue
                    try:
                        pcp = CodePaper(cppath)
                        if pcp.rules:
                            peers[name] = pcp
                    except Exception:
                        pass
            except Exception:
                pass
            if not peers:
                return {"found": False, "from": None, "variant": False,
                        "verify_ok": False, "action": "miss",
                        "err": "no_peer_papers", "blocked_peers": []}

            def _settle(peer, ok):
                # 门禁回调适配（对齐 _bump_edge 签名）：peer=None 不结算
                if peer is not None:
                    _bump_edge(me.sid, peer, bool(ok))

            import gate_code_social as gcs
            r = gcs.peer_ask_code(my_cp, peers, str(task).strip(),
                                  kw_index=kw_index, ifs=me.efs,
                                  my_sid=me.sid, on_settle=_settle)
            if r.get("found") and r.get("from") not in (None, "self"):
                _stats["code_shared"] = _stats.get("code_shared", 0) + 1
            return r
    except Exception:
        _stats["errors"] += 1
        return {"found": False, "from": None, "variant": False,
                "verify_ok": False, "action": "error", "err": "citizen_ask_code"}


def citizen_stats():
    with _lock:
        d = dict(_stats)
        d["citizens_cached"] = len(_citizens)
        d["edges"] = len(_society_edges)
        ec = {"stranger": 0, "ally": 0, "mentor": 0, "rival": 0}
        for e in _society_edges.values():
            t = e.get("type")
            if t in ec:
                ec[t] += 1
        d["edge_counts"] = ec
        return d


def citizen_flush(force=False):
    """周期落盘：全部缓存公民私纸 flush + 社会拓扑 save。"""
    try:
        now = time.time()
        if not force and now - _last_flush[0] < 5.0:
            return True
        with _lock:
            for c in _citizens.values():
                c.flush()
            if _society_dirty[0]:
                _society_save()
        _last_flush[0] = now
        return True
    except Exception:
        _stats["errors"] += 1
        return False
