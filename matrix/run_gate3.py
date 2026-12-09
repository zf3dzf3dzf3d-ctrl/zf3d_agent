# -*- coding: utf-8 -*-
"""门禁③：社会层公民协作率基准件（run_gate3.py，alpha 2026-11-27）。

== 预注册判据（跑分前写死，不许事后改阈值）==
  G3a 跨域协作率 >= 0.60 ：4 公民各持专属题域，问他人专长题时
      layer=peer（社会化命中，零 LLM）的比例。
  G3b 蒸馏内化率 >= 0.80 ：请教命中后 peer_live 蒸馏进自己私纸，
      二问同题应 own 命中（知识真正流动沉淀）。
  G3c 请教定向率 >= 0.70 ：peer 命中里，被请教者确实登记过该题
      （路由纸 _registry 命中）的比例——找对了人，不是瞎猫碰死耗子。
  G3d 关系边健康        ：4 人全连通 6 边全部 ally+mentor，rival==0
      （成功请教不被误结算为敌对）。
  G3e 诚实负例           ：无人学过的题，4 公民全部 miss（layer=None），
      不许公民间互相编造。
  G3f 零异常            ：全程 citizen 层 errors 增量 == 0。

== 实验设计 ==
  阶段1 建社会：gA/gB/gC/gD 各学 5 道专长题（4 题域×5=20 题，指纹【G3】）
  阶段2 跨域请教：每人问其他 3 人的专长题各 5 道（4 人×15=60 问）
  阶段3 蒸馏复核：重问阶段2 peer 命中的题（应 own）
  阶段4 诚实负例：每人问 1 道无人学过的题（应 miss）
  阶段5 边结算检查：ally/mentor/rival 计数

  阈值 floor=0.60 与门禁①同口径；实验全程沙箱（runs/_gate3_test），
  不触碰生产公民档案与公共纸。
"""
import io
import json
import os
import random
import shutil
import sys
import time

_MX = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _MX)

random.seed(20261127)          # 可复现：固定 ε-探索随机序列

OUT_DIR = None                 # 跑分时赋值 runs/gate3_<ts>
FP = "【G3】"                  # 题目指纹：防撞生产公共纸/语义索引

# 4 题域 × 5 题（问句互不重叠，答案带可校验的锚词）
BANK = {
    "gA天文": [
        ("太阳系最大的行星是哪颗【G3】", "木星，它是太阳系最大的行星。"),
        ("离太阳最近的恒星叫什么【G3】", "比邻星，是离太阳最近的恒星。"),
        ("土星最著名的外观特征是什么【G3】", "土星环，是土星最著名的特征。"),
        ("火星因什么颜色被称为红色星球【G3】", "氧化铁让它呈红色，故称红色星球。"),
        ("月球绕地球一圈约多少天【G3】", "约27.3天，这是月球公转周期。"),
    ],
    "gB历史": [
        ("甲午战争发生在哪一年【G3】", "1894年，史称甲午年。"),
        ("淝水之战的交战双方是谁【G3】", "东晋与前秦，即淝水之战双方。"),
        ("丝绸之路的起点在哪个城市【G3】", "长安，是丝绸之路的起点。"),
        ("郑和下西洋发生在哪个朝代【G3】", "明朝，郑和在此朝代下西洋。"),
        ("活字印刷术是谁发明的【G3】", "毕昇，他发明了活字印刷术。"),
    ],
    "gC编程": [
        ("Python中列表去重最简单的方法【G3】", "用set()转换，是列表去重最简方法。"),
        ("HTTP状态码404表示什么【G3】", "资源未找到，404即此含义。"),
        ("Git中撤销上次提交的命令是什么【G3】", "git revert HEAD，用于撤销提交。"),
        ("SQL中按条件过滤用哪个关键字【G3】", "WHERE子句，用于条件过滤。"),
        ("JSON的全称是什么【G3】", "JavaScript Object Notation，即JSON全称。"),
    ],
    "gD美食": [
        ("北京烤鸭用什么果木烤制【G3】", "枣木梨木等果木，烤鸭用此烤制。"),
        ("川菜代表作麻婆豆腐是哪个菜系【G3】", "川菜，麻婆豆腐属此菜系。"),
        ("寿司起源于哪国饮食传统【G3】", "日本，寿司源于该国传统。"),
        ("意式浓缩咖啡的容量约多少毫升【G3】", "约25到30毫升，是浓缩咖啡容量。"),
        ("法棍面包的原产地是哪个国家【G3】", "法国，法棍原产该国。"),
    ],
}

NEG_Q = ("黑暗森林打击的具体坐标是多少【G3】", "此题无人学过，属诚实负例。")
DOMAINS = list(BANK.keys())          # 公民 sid 直接用域名，直观
Q2DOMAIN = {}                        # 题 -> 专长域（含指纹原句）
for dom, pairs in BANK.items():
    for q, a in pairs:
        Q2DOMAIN[q] = dom

_PASS = []


def _check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    _PASS.append(cond)
    print("  [%s] %s %s" % (tag, name, detail))


def main():
    global OUT_DIR
    print("== 门禁③ 社会层公民协作率基准件 ==")
    import citizen as cz

    # ---- 沙箱：指向临时目录，清空进程态，不污染真档案 ----
    ts = time.strftime("%Y%m%d_%H%M%S")
    OUT_DIR = os.path.join(_MX, "runs", "gate3_%s" % ts)
    os.makedirs(OUT_DIR, exist_ok=True)
    test_dir = os.path.join(_MX, "runs", "_gate3_test")
    shutil.rmtree(test_dir, ignore_errors=True)
    os.makedirs(test_dir, exist_ok=True)
    cz.RUN_DIR = test_dir
    cz.SOCIETY_PATH = os.path.join(test_dir, "_society.json")
    cz._citizens.clear()
    cz._society_edges.clear()
    cz._registry.clear()
    cz._society_load()
    err0 = cz.citizen_stats()["errors"]

    # ---- 阶段1 建社会：各学各的专长 ----
    for dom, pairs in BANK.items():
        for q, a in pairs:
            cz.citizen_learn(dom, q, a, source="gate3_seed")
    cz.citizen_flush(force=True)

    # ---- 阶段2 跨域请教：每人问他人专长题各 5 道 ----
    s2_total, s2_peer = 0, 0
    s2_peer_known = 0          # peer 命中且被请教者登记过该题
    internalize = []           # (q, asker) 已命中待复核
    trace = []                 # 全轨迹（落盘证据）
    for asker in DOMAINS:
        for dom, pairs in BANK.items():
            if dom == asker:
                continue
            for q, a in pairs:
                layer, ans, psid = cz.citizen_lookup(asker, q)
                s2_total += 1
                hit = layer == "peer"
                if hit:
                    s2_peer += 1
                    key = q.strip()[:200]
                    if psid in cz._registry.get(key, set()):
                        s2_peer_known += 1
                    internalize.append((q, asker))
                trace.append({"stage": 2, "asker": asker, "q": q,
                              "layer": layer, "peer": psid})
    coop_rate = s2_peer / float(s2_total) if s2_total else 0.0
    aim_rate = (s2_peer_known / float(s2_peer)) if s2_peer else 0.0

    print("  阶段2 跨域请教: %d 问, peer 命中 %d (%.1f%%), 定向 %d" %
          (s2_total, s2_peer, coop_rate * 100, s2_peer_known))

    # ---- 阶段3 蒸馏复核：二问应 own ----
    own_hit = 0
    for q, asker in internalize:
        layer, _a, _p = cz.citizen_lookup(asker, q)
        if layer == "own":
            own_hit += 1
        trace.append({"stage": 3, "asker": asker, "q": q, "layer": layer})
    inner_rate = own_hit / float(len(internalize)) if internalize else 0.0
    print("  阶段3 蒸馏复核: %d 题, own 命中 %d (%.1f%%)" %
          (len(internalize), own_hit, inner_rate * 100))

    # ---- 阶段4 诚实负例 ----
    neg_miss = 0
    for asker in DOMAINS:
        layer, _a, _p = cz.citizen_lookup(asker, NEG_Q[0])
        if layer is None:
            neg_miss += 1
        trace.append({"stage": 4, "asker": asker, "q": NEG_Q[0],
                      "layer": layer})
    print("  阶段4 诚实负例: miss %d/4" % neg_miss)

    # ---- 阶段5 边结算 + 账目 ----
    cz.citizen_flush(force=True)
    st = cz.citizen_stats()
    ec = st.get("edge_counts", {})
    ok_edges = ec.get("ally", 0) + ec.get("mentor", 0)
    rival = ec.get("rival", 0)
    err_delta = st["errors"] - err0
    print("  阶段5 边结算: %s, errors 增量 %d" % (ec, err_delta))

    # ---- 预注册判据裁决（阈值一字不许改）----
    _check("G3a 跨域协作率>=0.60", coop_rate >= 0.60,
           "现 %.3f (%d/%d)" % (coop_rate, s2_peer, s2_total))
    _check("G3b 蒸馏内化率>=0.80", inner_rate >= 0.80,
           "现 %.3f (%d/%d)" % (inner_rate, own_hit, len(internalize)))
    _check("G3c 请教定向率>=0.70", aim_rate >= 0.70,
           "现 %.3f (%d/%d)" % (aim_rate, s2_peer_known, s2_peer))
    _check("G3d 全连通6边ally+mentor且rival=0",
           ok_edges >= 6 and rival == 0, "ally+%d mentor+%d rival+%d"
           % (ec.get("ally", 0), ec.get("mentor", 0), rival))
    _check("G3e 负例诚实miss 4/4", neg_miss == 4, "miss %d/4" % neg_miss)
    _check("G3f 零异常", err_delta == 0, "errors+%d" % err_delta)

    n_pass = sum(1 for x in _PASS if x)
    verdict = "ALL_PASS" if n_pass == len(_PASS) else "FAIL"
    print("== 门禁③: %d/%d PASS, VERDICT %s ==" % (n_pass, len(_PASS), verdict))

    # ---- 证据落盘 ----
    report = {
        "gate": "G3 社会层公民协作率",
        "ts": ts,
        "preregistered": {
            "G3a_coop>=0.60": round(coop_rate, 4),
            "G3b_inner>=0.80": round(inner_rate, 4),
            "G3c_aim>=0.70": round(aim_rate, 4),
            "G3d_edges": ec, "G3e_neg_miss": neg_miss,
            "G3f_err_delta": err_delta,
        },
        "stats": st,
        "verdict": verdict,
        "pass": "%d/%d" % (n_pass, len(_PASS)),
    }
    with io.open(os.path.join(OUT_DIR, "report.json"), "w",
                 encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    with io.open(os.path.join(OUT_DIR, "trace.jsonl"), "w",
                 encoding="utf-8") as f:
        for t in trace:
            f.write(json.dumps(t, ensure_ascii=False) + "\n")

    # ---- 清理沙箱 ----
    cz._citizens.clear()
    shutil.rmtree(test_dir, ignore_errors=True)
    return 0 if verdict == "ALL_PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
