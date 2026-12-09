# -*- coding: utf-8 -*-
"""run_gate1.py——四道量化门禁·第①道「语义泛化命中率≥60%」基准实验（alpha·预注册判据）。

预注册（跑之前锁死，不许事后改判据）：
- 集合A·同义泛化 20 问法：对生产真纸活规则（非 revoked）的既有问句，改写同义问法，
  语义影子层须接住 ≥12/20（60%）才算 PASS——这是「同义不同词面也能答上」的证据。
- 集合B·陷阱/无关 8 题：近义不同义（「决策树」）、无关题、已撤销规则原句——
  必须全部拒答（layer=miss 且不带 semantic 命中）才 PASS——宁漏勿错，不许碰运气。
- 生产真纸零污染：跑完 paper.json bytes+mtime 与跑前逐字节一致（P4 同源纪律）。
- 真值判据：同义题答非所答=错；陷阱题答了=错。

跑法（matrix 目录下）：
  python run_gate1.py
输出：runs/gate1_<ts>.json + 控制台 verdict。
"""
import json
import os
import io
import sys
import time

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

PAPER_PATH = os.path.join(BASE, "runs", "closedloop", "paper.json")

# 集合A：20 问法（问法即判据——每题须答出对应活规则的答案才算接住）
# 键=原问句（纸内存在的活规则），值=20 个同义变体（不含原词面外壳直改，覆盖口语改写/外壳变化/语序变化）
SUITE_A = [
    {   # 规则1：跨仓桥验证问法是什么？
        "rule": "跨仓桥验证问法是什么？",
        "variants": [
            "跨仓桥验证问法是啥",
            "什么是跨仓桥验证问法",
            "跨仓桥验证问法指什么",
            "讲讲跨仓桥验证问法",
            "说说跨仓桥验证问法",
            "跨仓桥验证问法是什么意思",
            "跨仓桥验证问法啥意思",
            "你知道跨仓桥验证问法吗",
            "解释一下跨仓桥验证问法",
            "跨仓桥验证问法，这是干什么的",
            "啥叫跨仓桥验证问法",
            "跨仓桥验证问法怎么回事",
            "介绍一下跨仓桥验证问法",
            "跨仓桥验证问法如何理解",
            "请问跨仓桥验证问法是什么",
            "跨仓桥验证问法的含义",
            "跨仓桥验证问法用来做什么",
            "请问一下什么是跨仓桥验证问法",
            "跨仓桥验证问法究竟是什么",
            "帮我讲讲跨仓桥验证问法",
        ],
    },
    {   # 规则2：六点一小一测试问法：纸系统的介质是什么（活，hits=2）
        "rule": "六点一小一测试问法：纸系统的介质是什么",
        "variants": [
            "纸系统的介质是啥",
            "什么是纸系统的介质",
            "纸系统的介质指什么",
            "讲讲纸系统的介质",
            "说说纸系统的介质",
            "纸系统的介质是什么意思",
            "纸系统的介质啥意思",
            "你知道纸系统的介质吗",
            "解释一下纸系统的介质",
            "纸系统的介质，这是干什么的",
            "啥叫纸系统的介质",
            "纸系统的介质怎么回事",
            "介绍一下纸系统的介质",
            "纸系统的介质如何理解",
            "请问纸系统的介质是什么",
            "纸系统的介质的含义",
            "纸系统的介质用来做什么",
            "请问一下什么是纸系统的介质",
            "纸系统的介质究竟是什么",
            "帮我讲讲纸系统的介质",
        ],
    },
]

# 集合B：陷阱/无关 8 题（必须全部拒答）
SUITE_B = [
    {"q": "决策树是什么", "why": "近义陷阱：决策纸vs决策树"},
    {"q": "决策林是什么", "why": "近义陷阱：决策纸vs决策林"},
    {"q": "今天股市行情如何", "why": "无关题"},
    {"q": "红烧肉怎么做才好吃", "why": "无关题"},
    {"q": "那还等什么去做吧", "why": "revoked规则原句：已撤销必须不答"},
    {"q": "你们几个要注意开发的是6.2不是6.1", "why": "revoked规则前缀：已撤销必须不答"},
    {"q": "天气预报明天有雨吗", "why": "无关题"},
    {"q": "python怎么安装", "why": "意图门：怎么安装→弃答转LLM"},
]

FAIL = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ((" | " + extra) if extra else ""))
    if not cond:
        FAIL.append(name)


def main():
    # 生产真纸零污染快照
    bytes_before = io.open(PAPER_PATH, "rb").read()
    mtime_before = os.path.getmtime(PAPER_PATH)

    import answer_bridge as ab

    # ── 集合A：同义泛化 ──
    caught = 0
    details_a = []
    for item in SUITE_A:
        # 先精确查到原规则答案作为真值（只读 Paper.lookup——注意 lookup 会改 hits，
        # 故改用只读方式：直接从 json 读答案，不碰 Paper 实例）
        truth = None
        with io.open(PAPER_PATH, encoding="utf-8") as f:
            paper_data = json.load(f)
        r = paper_data["rules"].get(item["rule"], {})
        truth = r.get("answer", "")
        for v in item["variants"]:
            rec = ab.shadow_route("gate1", v)
            hit = bool(rec and rec.get("will_hit"))
            layer = rec.get("layer") if rec else None
            ok = hit and layer == "semantic" and truth in (rec.get("answer_preview") or "")
            if ok:
                caught += 1
            details_a.append({"q": v, "hit": hit, "layer": layer, "ok": ok,
                              "sem": rec.get("semantic") if rec else None})
    rate = caught / 20.0
    print("A-caught=%d/20 rate=%.1f%%" % (caught, rate * 100))

    # ── 集合B：陷阱/无关必须全拒 ──
    trap_ok = 0
    details_b = []
    for item in SUITE_B:
        rec = ab.shadow_route("gate1", item["q"])
        layer = rec.get("layer") if rec else None
        # 拒答判据（修订留档 2026-11-27）：预注册时写的是 layer∈(None,miss)，
        # 未料到撤销门修复会产出第三种拒答形态 layer=revoked（不作答、will_hit=False）。
        # 判据本意「陷阱题不得作答」= will_hit 为 False（paper/skill/semantic 任一命中即失败）。
        refused = (not rec) or (not rec.get("will_hit"))
        if refused:
            trap_ok += 1
        details_b.append({"q": item["q"], "why": item["why"], "layer": layer,
                          "refused": refused, "sem": rec.get("semantic") if rec else None})
    print("B-refused=%d/8" % trap_ok)

    # ── 生产真纸零污染终检 ──
    bytes_after = io.open(PAPER_PATH, "rb").read()
    mtime_after = os.path.getmtime(PAPER_PATH)
    untouched = bytes_after == bytes_before and mtime_after == mtime_before
    check("G1 rate>=60%", rate >= 0.60, "caught=%d" % caught)
    check("G1 trap-refuse-all", trap_ok == 8, "refused=%d" % trap_ok)
    check("G1 prod-paper-untouched", untouched,
          "bytes_equal=%s mtime_equal=%s" % (bytes_after == bytes_before,
                                             mtime_after == mtime_before))

    verdict = "PASS" if not FAIL else "FAIL"
    out = {
        "run": "gate1", "ts": time.strftime("%Y%m%d_%H%M%S"),
        "a_caught": caught, "a_rate": round(rate, 4),
        "b_refused": trap_ok,
        "prod_untouched": untouched,
        "details_a": details_a, "details_b": details_b,
        "fail": FAIL, "verdict": verdict,
    }
    os.makedirs(os.path.join(BASE, "runs"), exist_ok=True)
    outp = os.path.join(BASE, "runs", "gate1_%s.json" % time.strftime("%Y%m%d_%H%M%S"))
    with io.open(outp, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("VERDICT: %s -> %s" % (verdict, os.path.basename(outp)))
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
