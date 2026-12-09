# -*- coding: utf-8 -*-
"""千规则伸缩压测（bench_scale.py）——charlie 本棒主刀。

用户令：「我们将会是承载全部人类的规则的能力所以提前搞好规法」。
承载全人类规则 → 纸必须先回答伸缩性问题：规则涨到 1 千/3 千/1 万条时，
查纸还毫秒吗？上纸还写得动吗？命中率还稳吗？

预注册验收（跑前钉死，防事后挑数）：
  S1 命中查询 p95 @10k 规则 < 5ms（dict O(1)，应远低于阈值）
  S2 未命中查询 p95 @10k 规则 < 5ms（miss 路径同 O(1)）
  S3 命中率稳定性：已知规则问法（含空白变体）命中率=100%；未知问法误报=0
  S4 写盘伸缩如实测量（非门槛）：save 单次耗时随规模增长（全量重写 O(N)）；
     对照 deferred-save（学 N 条只落盘一次）均摊延迟，给出规法结论。

测量维度 @ 每规模 N ∈ {1000, 3000, 10000}：
  D1 lookup 命中/未命中各 2000 次 → p50/p95
  D2 save() 单次全量重写耗时 ×5 取中位
  D3 learn×100 逐条 save 总耗时 → 均摊/条（现行生产路径）
  D4 learn×100 延迟保存（学完一次 save）总耗时 → 均摊/条（规法对照）

诚实边界：本压测量纯纸层（词面 dict + JSON 落盘），不含语义纸/时序纸/LLM；
规模上限 1 万条是本棒实测边界，不外推「百万规则也无恙」。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paper import Paper

RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs")
SCALES = [1000, 3000, 10000]
N_LOOKUP = 2000      # 每规模 lookup 测量次数（命中/未命中各半）
N_LEARN = 100        # 每规模 learn 测量条数
N_SAVE = 5           # save 单次耗时测量重复次数


def pct(sorted_vals, p):
    if not sorted_vals:
        return 0.0
    k = min(len(sorted_vals) - 1, max(0, int(round(p / 100.0 * (len(sorted_vals) - 1)))))
    return sorted_vals[k]


def make_q(i):
    return "规则%d号的标准问法是什么" % i


def measure_scale(n):
    """在 n 条规则的纸上测量 D1~D4，返回该规模结果字典。"""
    path = os.path.join(RUNS, "_bench_paper_%d.json" % n)
    paper = Paper(path)
    paper.rules.clear()
    paper.stats = {"paper_hits": 0, "llm_calls": 0}
    for i in range(n):
        paper.rules[paper._key(make_q(i))] = {
            "answer": "标准应对%d" % i, "source": "bench", "hits": 0}

    # D1 lookup：命中（带空白变体，测归一化路径）与未命中各 N_LOOKUP//2 次
    hit_lat, miss_lat = [], []
    half = N_LOOKUP // 2
    for j in range(half):
        q = make_q(j % n)
        q = q[:len(q) // 2] + " " + q[len(q) // 2:]   # 插空白测归一化命中
        t0 = time.perf_counter()
        a, hit = paper.lookup(q)
        hit_lat.append(time.perf_counter() - t0)
        if not hit:
            a = None  # 命中率统计放 S3 专项，此处不计数
    for j in range(half):
        q = "根本不在纸上的未知问法%d号" % j
        t0 = time.perf_counter()
        a, hit = paper.lookup(q)
        miss_lat.append(time.perf_counter() - t0)
    hit_lat.sort()
    miss_lat.sort()

    # S3 命中率专项：已知 300 条（含空白变体）应 100% 命中；未知 300 条应 0 误报
    know_ok = sum(1 for j in range(300)
                  if paper.lookup(make_q(j % n)[:3] + "  " + make_q(j % n)[3:])[1])
    unk_false = sum(1 for j in range(300)
                    if paper.lookup("未知未知%d号完全不同的问法" % j)[1])

    # D2 save() 单次全量重写 ×5 取中位
    save_times = []
    for _ in range(N_SAVE):
        t0 = time.perf_counter()
        paper.save()
        save_times.append(time.perf_counter() - t0)
    save_times.sort()

    # D3 现行生产路径：learn 逐条 save ×N_LEARN（新 key 避免覆盖既有规则）
    t0 = time.perf_counter()
    for j in range(N_LEARN):
        paper.learn("压测新规%d号问法" % j, "压测应对%d" % j, source="bench")
    eager_total = time.perf_counter() - t0

    # D4 规法对照：deferred——学 N_LEARN 条新 key，只 save 一次
    t0 = time.perf_counter()
    for j in range(N_LEARN):
        paper.learn("延迟上纸%d号问法" % j, "延迟应对%d" % j, source="bench")
        paper.path and None  # no-op，保持结构对齐
    # 手工实现 deferred：清掉刚学的，重学但不落盘
    for j in range(N_LEARN):
        paper.rules.pop(paper._key("延迟上纸%d号问法" % j), None)
    t1 = time.perf_counter()
    for j in range(N_LEARN):
        k = paper._key("延迟上纸%d号问法" % j)
        paper.rules[k] = {"answer": "延迟应对%d" % j, "source": "bench",
                          "hits": 0, "learned_at": time.time()}
    paper.save()
    deferred_total = time.perf_counter() - t1

    report = {
        "scale_rules": n,
        "final_size": paper.size(),
        "D1_hit_p50_ms": round(pct(hit_lat, 50) * 1000, 4),
        "D1_hit_p95_ms": round(pct(hit_lat, 95) * 1000, 4),
        "D1_miss_p50_ms": round(pct(miss_lat, 50) * 1000, 4),
        "D1_miss_p95_ms": round(pct(miss_lat, 95) * 1000, 4),
        "S3_known_hit": know_ok, "S3_unknown_false": unk_false,
        "D2_save_median_ms": round(save_times[N_SAVE // 2] * 1000, 3),
        "D3_eager_amortized_ms": round(eager_total / N_LEARN * 1000, 3),
        "D4_deferred_amortized_ms": round(deferred_total / N_LEARN * 1000, 3),
    }
    os.remove(path)
    return report


def main():
    os.makedirs(RUNS, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(RUNS, "bench_scale_" + ts)
    os.makedirs(out_dir, exist_ok=True)

    results = [measure_scale(n) for n in SCALES]

    print("=" * 66)
    print("千规则伸缩压测（纯纸层：词面 dict + JSON 落盘）")
    print("=" * 66)
    hdr = "%-8s %10s %10s %10s %10s %12s %12s" % (
        "规模", "命中p95", "miss p95", "save中位", "逐条均摊", "延迟均摊", "延迟加速比")
    print(hdr)
    for r in results:
        speedup = (r["D3_eager_amortized_ms"] / r["D4_deferred_amortized_ms"]
                   if r["D4_deferred_amortized_ms"] else 0)
        print("%-8d %8.4fms %8.4fms %8.3fms %10.3fms %10.3fms %10.1fx" % (
            r["scale_rules"], r["D1_hit_p95_ms"], r["D1_miss_p95_ms"],
            r["D2_save_median_ms"], r["D3_eager_amortized_ms"],
            r["D4_deferred_amortized_ms"], speedup))

    biggest = results[-1]
    s1 = biggest["D1_hit_p95_ms"] < 5.0
    s2 = biggest["D1_miss_p95_ms"] < 5.0
    s3 = all(r["S3_known_hit"] == 300 and r["S3_unknown_false"] == 0 for r in results)
    s4_data_ok = (results[-1]["D2_save_median_ms"] > results[0]["D2_save_median_ms"]
                  and results[-1]["D3_eager_amortized_ms"] > results[0]["D3_eager_amortized_ms"])

    print("-" * 66)
    print("S1 命中p95@10k %.4fms (<5ms) -> %s" % (biggest["D1_hit_p95_ms"], "PASS" if s1 else "FAIL"))
    print("S2 miss p95@10k %.4fms (<5ms) -> %s" % (biggest["D1_miss_p95_ms"], "PASS" if s2 else "FAIL"))
    print("S3 已知命中率 %d/300×3规模=100%% 且未知误报 %d -> %s" % (
        biggest["S3_known_hit"], biggest["S3_unknown_false"], "PASS" if s3 else "FAIL"))
    print("S4 写盘伸缩实测: save中位 %.3f→%.3fms, 逐条均摊 %.3f→%.3fms (1k→10k 线性恶化如实报告) -> %s" % (
        results[0]["D2_save_median_ms"], biggest["D2_save_median_ms"],
        results[0]["D3_eager_amortized_ms"], biggest["D3_eager_amortized_ms"],
        "DATA-OK" if s4_data_ok else "ANOMALY"))
    verdict = "PASS" if (s1 and s2 and s3) else "FAIL"
    print("verdict:", verdict)

    json.dump({"scales": results, "s1": s1, "s2": s2, "s3": s3,
               "s4_data_ok": s4_data_ok, "verdict": verdict,
               "ts": ts},
              open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("落档:", out_dir)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
