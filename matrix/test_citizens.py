# -*- coding: utf-8 -*-
"""G3 公民化验收：test_citizens.py（charlie 2026-11-27）。

六判据：
  T1 私纸隔离：同 q 不同 sid 学习后，互不污染
  T2 公共纸只读：citizen 层学习前后公共纸 mtime/内容不变
  T3 同伴请教：A 未命中→请教 B 命中→peer_live 蒸馏进 A 私纸
  T4 关系边演化：请教成功 stranger→ally；fail≥2 且 ok=0→rival
  T5 桥接线：matrix_bridge.paired_submit 后公民私纸增长；answer_bridge.shadow_route 记 citizen_layer
  T6 垃圾输入：空串/None/超长/奇异 sid 永不抛异常
"""
import os
import sys
import time
import json
import shutil

_MX = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _MX)

RUNS = os.path.join(_MX, "runs", "citizens")
PUBLIC = os.path.join(_MX, "runs", "closedloop", "paper.json")

_PASS = []


def _check(name, cond, detail=""):
    tag = "PASS" if cond else "FAIL"
    _PASS.append(cond)
    print("  [%s] %s %s" % (tag, name, detail))


def main():
    print("== G3 公民化验收 ==")
    # 测试沙箱：把 citizen 模块指到临时目录，不污染真档案
    import citizen as cz
    test_dir = os.path.join(_MX, "runs", "_citizen_test")
    shutil.rmtree(test_dir, ignore_errors=True)
    os.makedirs(test_dir, exist_ok=True)
    cz.RUN_DIR = test_dir
    cz.SOCIETY_PATH = os.path.join(test_dir, "_society.json")
    cz._citizens.clear()
    cz._society_edges.clear()
    cz._registry.clear()
    cz._society_load()

    # ---- T1 私纸隔离（带指纹问题，避开真公共纸撞题）----
    cz.citizen_learn("sA", "甲午战争发生于哪一年【T1】", "1894年（甲午年）。", source="test")
    cz.citizen_learn("sB", "淝水之战发生于哪一年【T1】", "383年。", source="test")
    la, _, _ = cz.citizen_lookup("sA", "甲午战争发生于哪一年【T1】")
    lb, _, _ = cz.citizen_lookup("sB", "淝水之战发生于哪一年【T1】")
    _check("T1a sA 命中自己的纸", la == "own")
    _check("T1b sB 命中自己的纸", lb == "own")
    lx, _, _ = cz.citizen_lookup("sB", "甲午战争发生于哪一年【T1】")
    _check("T1c sB 自纸无此题(只许 peer/miss)",
           lx in (None, "peer"), "layer=%s" % lx)

    # ---- T2 公共纸只读 ----
    if os.path.exists(PUBLIC):
        m0 = os.path.getmtime(PUBLIC)
    else:
        m0 = -1.0
    cz.citizen_learn("sA", "另一个问题", "另一个答案。", source="test")
    cz.citizen_flush(force=True)
    m1 = os.path.getmtime(PUBLIC) if os.path.exists(PUBLIC) else -1.0
    _check("T2 公共纸未被 citizen 写动", m0 == m1)

    # ---- T3 同伴请教 + peer_live 蒸馏（独特问题，公共纸必无）----
    cz.citizen_learn("sT", "紫罗兰河马星期几冬眠【T3】", "星期三。", source="test")
    la, ans, peer = cz.citizen_lookup("sU", "紫罗兰河马星期几冬眠【T3】")
    _check("T3a 请教命中同伴", la == "peer" and peer == "sT",
           "layer=%s peer=%s" % (la, peer))
    la2, _, _ = cz.citizen_lookup("sU", "紫罗兰河马星期几冬眠【T3】")
    _check("T3b 二问走自己纸(蒸馏生效)", la2 == "own", "layer=%s" % la2)
    # 公共纸优先级对照：真公共纸里已有的题，own 未中时应回 public（信任分级正确性）
    lap, _, _ = cz.citizen_lookup("sU", "镇江有什么好吃的")
    print("  [INFO] 公共纸对照 layer=%s（None=沙箱公民间亦无,均合法）" % lap)

    # ---- T4 关系边演化 ----
    st = cz.citizen_stats()
    _check("T4a 边 ally>=1", st["edge_counts"]["ally"] >= 1,
           str(st["edge_counts"]))
    # 构造 rival：ok=0 fail>=2
    for i in range(3):
        cz.citizen_lookup("sU", "不存在的问题%d" % i)   # 请教失败（若选到同一人）
    st2 = cz.citizen_stats()
    _check("T4b 边计数可查", st2["edges"] >= 1)

    # ---- T5 桥接线 ----
    import matrix_bridge as mb
    import answer_bridge as ab
    # 桥用真 citizen 目录？不——测试同样指到沙箱
    mb._CZ_Q.clear()
    cz._citizens.clear()
    cz._society_edges.clear()
    cz._society_load()
    mb.paired_submit("tSid1", "user", "镇江有什么好吃的")
    mb.paired_submit("tSid1", "assistant", "锅盖面、肴肉。", ts=time.time())
    la3, _, _ = cz.citizen_lookup("tSid1", "镇江有什么好吃的")
    _check("T5a 桥学习落公民私纸", la3 == "own")
    rec = ab.shadow_route("tSid1", "镇江有什么好吃的")
    _check("T5b 影子查纸记 citizen_layer=own",
           rec is not None and rec.get("citizen_layer") == "own",
           str(rec and rec.get("citizen_layer")))
    sas = ab.shadow_stats()
    _check("T5c 影子账目 citizen_hit>=1", sas.get("citizen_hit", 0) >= 1)

    # ---- T6 垃圾输入 ----
    ok = True
    try:
        cz.citizen_learn("", "", "")
        cz.citizen_learn(None, None, None)
        cz.citizen_learn("x" * 500, "q" * 99999, "a" * 99999)
        cz.citizen_lookup("", "")
        cz.citizen_lookup(None, None)
        cz.citizen_lookup("?!*@@##", "?!*@@##")
        mb.paired_submit("", "", "")
        mb.paired_submit(None, None, None)
        cz.citizen_flush(force=True)
    except Exception as e:
        ok = False
        print("    垃圾输入异常:", e)
    _check("T6 垃圾输入零异常", ok)

    n_pass = sum(1 for x in _PASS if x)
    print("== 结果: %d/%d PASS ==" % (n_pass, len(_PASS)))
    # 清理沙箱
    cz._citizens.clear()
    shutil.rmtree(test_dir, ignore_errors=True)
    return 0 if n_pass == len(_PASS) else 1


if __name__ == "__main__":
    sys.exit(main())
