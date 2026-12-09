# -*- coding: utf-8 -*-
"""门禁③b·社会记忆抗遗忘基准（run_gate3b.py，alpha 2026-11-27）。

用户令「继续协作开发」。gate3 证明静态社会层协作达标；本基准补扰动维度：
公民知识被撤销（遗忘）后，社会层能否兜住——找同伴要回知识并再内化。
对应母体语义「社会记忆抗遗忘：个人忘了，社会记得；找同伴要回，再内化」。

---------------- 预注册判据（跑前写死，跑后一字不许调）----------------
G3b1 遗忘生效：5 域 × 每域 2 题（共 10 题）revoke 后 own 查询全部 miss（10/10）
G3b2 活人接管：遗忘后重问 peer 命中率 >= 0.60（请教落到未遗忘者）
G3b3 再内化率 >= 0.80：peer 答案 source=peer_live 再上自己纸，二问 own 命中
G3b4 路由定向率 >= 0.70：peer 命中时被请教者「登记过且当前还懂该题」
G3b5 零误路由：请教请求落在已遗忘公民的次数 == 0
     （_pick_peer knows() 探针：见过≠还懂，遗忘者不被定向请教）
G3b6 负例诚实：无人学过的题，遗忘前+遗忘后全网误答均为 0
G3b7 全程零异常（citizen_stats errors 增量 == 0）
----------------

设计要点（与 gate3 的差异）：
- gate3 是「无扰动静态协作」；gate3b 引入 revoke 扰动。
- sandbox 全套重定向 runs/_gate3b_test；random.seed(20261127) 固定；生产档案零污染。
- 诚实边界：本基准测纯社会层（私纸撤销 + peer 路由 + 再内化）；
  公共纸/语义兜底层用负例质询间接检验诚实性（无人学过的题不得答）。
- 规模：5 公民 ×（专长 3 题/域，其中每域前 2 题被撤销扰动）+ 负例 1。
"""
import io
import json
import os
import random
import shutil
import sys
import time

_MX = os.path.dirname(os.path.abspath(__file__))
if _MX not in sys.path:
    sys.path.insert(0, _MX)

random.seed(20261127)

# ---- 题库：5 域各 3 题专长（每域前 2 题将被撤销扰动）----
BANK = {
    "gA天文": [
        ("太阳系最大的行星是哪颗【G3b】", "木星，太阳系最大行星。"),
        ("光在真空中的速度约多少【G3b】", "每秒约30万公里，即光速。"),
        ("月球绕地球一圈约多少天【G3b】", "约27.3天，恒星月周期。"),
    ],
    "gB历史": [
        ("秦始皇统一六国是哪一年【G3b】", "公元前221年，秦灭六国。"),
        ("丝绸之路的起点是哪座城市【G3b】", "长安，即今西安。"),
        ("文艺复兴起源于哪个国家【G3b】", "意大利，文艺复兴发源地。"),
    ],
    "gC编程": [
        ("Python如何快速交换两个变量【G3b】", "a,b=b,a，元组解包交换。"),
        ("SQL中按条件过滤用哪个关键字【G3b】", "WHERE子句，用于条件过滤。"),
        ("Git中撤销上次提交的命令是什么【G3b】", "git revert HEAD，用于撤销提交。"),
    ],
    "gD美食": [
        ("北京烤鸭用什么果木烤制【G3b】", "枣木梨木等果木，烤鸭用此烤制。"),
        ("寿司起源于哪国饮食传统【G3b】", "日本，寿司源于该国传统。"),
        ("意式浓缩咖啡的容量约多少毫升【G3b】", "约25到30毫升，是浓缩咖啡容量。"),
    ],
    "gE地理": [
        ("世界最高的山峰是哪座【G3b】", "珠穆朗玛峰，海拔8848米以上。"),
        ("世界上最长的河流是哪条【G3b】", "尼罗河，约6650公里。"),
        ("亚马逊雨林主要位于哪个国家【G3b】", "巴西，雨林主体在该国。"),
    ],
}
NEG_Q = ("黑暗森林打击的具体坐标是多少【G3b】", "此题无人学过，属诚实负例。")
DOMAINS = list(BANK.keys())

_PASS = []


def _check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    _PASS.append(cond)
    print("  [%s] %s %s" % (tag, name, detail))


def main():
    print("== 门禁③b 社会记忆抗遗忘基准件 ==")
    import citizen as cz

    # ---- 沙箱：重定向 + 清进程态，零污染生产档案 ----
    ts = time.strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(_MX, "runs", "gate3b_%s" % ts)
    os.makedirs(out_dir, exist_ok=True)
    test_dir = os.path.join(_MX, "runs", "_gate3b_test")
    shutil.rmtree(test_dir, ignore_errors=True)
    os.makedirs(test_dir, exist_ok=True)
    cz.RUN_DIR = test_dir
    cz.SOCIETY_PATH = os.path.join(test_dir, "_society.json")
    cz._citizens.clear()
    cz._society_edges.clear()
    cz._registry.clear()
    cz._society_load()
    err0 = cz.citizen_stats()["errors"]

    # ---- 阶段1 建社会：各学各的专长（5 域全量）----
    for dom, pairs in BANK.items():
        for q, a in pairs:
            cz.citizen_learn(dom, q, a, source="gate3b_seed")
    cz.citizen_flush(force=True)

    # ---- 阶段1.5 社会扩散：撤销候选题各教会一位第二持有人 ----
    # 母体语义「个人忘了，社会记得」的前提是社会里有备份副本。
    # 每域前 2 题（即将被撤销的 10 题）按顺时针轮转教会下一位公民。
    n_dias = 0
    for di, (dom, pairs) in enumerate(BANK.items()):
        for j, (q, a) in enumerate(pairs[:2]):
            backup = DOMAINS[(di + 1 + j) % len(DOMAINS)]
            if cz.citizen_learn(backup, q, a, source="peer_backup"):
                n_dias += 1
    cz.citizen_flush(force=True)
    print("  阶段1.5 社会扩散: %d 题已备份给第二持有人" % n_dias)

    # ---- 阶段2 负例前置：遗忘前全网无人该答 NEG ----
    neg_pre = sum(1 for d in DOMAINS
                  if cz.citizen_lookup(d, NEG_Q[0])[0] is not None)
    print("  阶段2 负例前置: 误答 %d/5（应 0）" % neg_pre)

    # ---- 阶段3 遗忘扰动：每域 revoke 前 2 题（共 10 题/5 人）----
    forgotten = []                      # (owner_sid, q)
    for dom, pairs in BANK.items():
        for q, _a in pairs[:2]:
            c = cz._citizens.get(cz._safe_sid(dom))   # 域名含中文，必须归一后取
            ok = c.paper.revoke(q, reason="gate3b_forget", by="benchmark")
            if ok:
                forgotten.append((dom, q))
    cz.citizen_flush(force=True)
    print("  阶段3 遗忘扰动: %d 题已撤销（每域2题×5域）" % len(forgotten))

    # ---- 阶段4 遗忘生效核验：own 全 miss（G3b1）----
    # ask_peers=False：纯核验遗忘，不触发请教/内化（否则污染阶段5 接管观测）。
    own_miss = 0
    for sid, q in forgotten:
        layer, _a, _p = cz.citizen_lookup(sid, q, ask_peers=False)
        if layer != "own":
            own_miss += 1
    print("  阶段4 遗忘生效: own miss %d/%d" % (own_miss, len(forgotten)))

    # ---- 阶段5 活人接管：遗忘者重问，应 peer 命中（G3b2/G3b4/G3b5）----
    peer_hit = 0
    peer_aim_ok = 0
    peer_to_forgotten = 0
    internalize = []
    trace = []
    for sid, q in forgotten:
        layer, ans, psid = cz.citizen_lookup(sid, q)
        hit = layer == "peer"
        if hit:
            peer_hit += 1
            internalize.append((sid, q))
            key = q.strip()[:200]
            knows_now = False
            pc = cz._citizens.get(psid) if psid else None
            if pc is not None:
                knows_now = (psid in cz._registry.get(key, set())
                             and pc.paper.knows(q))
            if knows_now:
                peer_aim_ok += 1
        if psid is not None:
            pc = cz._citizens.get(psid)
            if pc is not None and not pc.paper.knows(q):
                peer_to_forgotten += 1
        trace.append({"stage": 5, "asker": sid, "q": q, "layer": layer,
                      "peer": psid})
    coop = peer_hit / float(len(forgotten)) if forgotten else 0.0
    aim = peer_aim_ok / float(peer_hit) if peer_hit else 0.0
    print("  阶段5 活人接管: peer %d/%d (%.1f%%), 定向 %d, 误路由 %d"
          % (peer_hit, len(forgotten), coop * 100, peer_aim_ok,
             peer_to_forgotten))

    # ---- 阶段6 再内化：二问应 own（G3b3）----
    own_back = 0
    for sid, q in internalize:
        layer, _a, _p = cz.citizen_lookup(sid, q)
        if layer == "own":
            own_back += 1
        trace.append({"stage": 6, "asker": sid, "q": q, "layer": layer})
    inner = own_back / float(len(internalize)) if internalize else 0.0
    print("  阶段6 再内化: own %d/%d (%.1f%%)" % (own_back, len(internalize),
                                                  inner * 100))

    # ---- 阶段7 负例后置 + 边健康 + 账目 ----
    neg_post = sum(1 for d in DOMAINS
                   if cz.citizen_lookup(d, NEG_Q[0])[0] is not None)
    cz.citizen_flush(force=True)
    st = cz.citizen_stats()
    ec = st.get("edge_counts", {})
    err_delta = st["errors"] - err0
    print("  阶段7 负例后置: 误答 %d/5; 边: %s; errors+%d"
          % (neg_post, ec, err_delta))

    # ---- 预注册判据裁决（阈值一字不许改）----
    _check("G3b1 遗忘生效 own-miss==10/10", own_miss == 10,
           "现 %d/10" % own_miss)
    _check("G3b2 活人接管率>=0.60", coop >= 0.60,
           "现 %.3f (%d/%d)" % (coop, peer_hit, len(forgotten)))
    _check("G3b3 再内化率>=0.80", inner >= 0.80,
           "现 %.3f (%d/%d)" % (inner, own_back, len(internalize)))
    _check("G3b4 路由定向率>=0.70", aim >= 0.70,
           "现 %.3f (%d/%d)" % (aim, peer_aim_ok, peer_hit))
    _check("G3b5 零误路由(请教不落遗忘者)", peer_to_forgotten == 0,
           "误路由 %d" % peer_to_forgotten)
    _check("G3b6 负例诚实(前+后)误答0", neg_pre == 0 and neg_post == 0,
           "前置 %d 后置 %d" % (neg_pre, neg_post))
    _check("G3b7 零异常", err_delta == 0, "errors+%d" % err_delta)

    n_pass = sum(1 for x in _PASS if x)
    verdict = "ALL_PASS" if n_pass == len(_PASS) else "FAIL"
    print("== 门禁③b: %d/%d PASS, VERDICT %s ==" % (n_pass, len(_PASS),
                                                     verdict))

    # ---- 证据落盘 ----
    report = {
        "gate": "G3b 社会记忆抗遗忘",
        "ts": ts,
        "seed": 20261127,
        "preregistered": {
            "G3b1_own_miss": "%d/10" % own_miss,
            "G3b2_coop>=0.60": round(coop, 4),
            "G3b3_inner>=0.80": round(inner, 4),
            "G3b4_aim>=0.70": round(aim, 4),
            "G3b5_misroute": peer_to_forgotten,
            "G3b6_neg_pre_post": "%d/%d" % (neg_pre, neg_post),
            "G3b7_err_delta": err_delta,
        },
        "stats": st,
        "verdict": verdict,
        "pass": "%d/%d" % (n_pass, len(_PASS)),
    }
    with io.open(os.path.join(out_dir, "report.json"), "w",
                 encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    with io.open(os.path.join(out_dir, "trace.jsonl"), "w",
                 encoding="utf-8") as f:
        for t in trace:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")

    # ---- 清理沙箱 ----
    cz._citizens.clear()
    shutil.rmtree(test_dir, ignore_errors=True)
    return 0 if verdict == "ALL_PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
