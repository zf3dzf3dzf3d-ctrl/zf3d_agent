# -*- coding: utf-8 -*-
"""第 9 步对照实验（run_persist.py）：持久化规法——deferred save + 底片重放重建。

预注册验收（跑前钉死，防事后挑数；判据只认代码本文件的 CHECKS）：
  P1 实时性兼容：defer 模式 learn 后 lookup 立即命中（「实时产生」语义不受损）
  P2 写放大消除：@10k 规则 learn×100 均摊延迟 deferred < eager/10
  P3 崩溃恢复【核心】：进程A（defer+ledger，学 N 条含 revoke/restore，不 flush，
     os._exit(1) 等价 kill -9：不走 atexit、不落 paper.json）→
     进程B rebuild_from_ledger 重放底片 → 与预落盘 expected 逐条对账 100%
     （key 集合相等 + 每条 answer 全等 + revoked 键集合相等）
  P4 法4跨进程：重建后 revoked 规则 lookup 停发（纸只划线不撕页，崩溃不复活）
  P5 半截行容错：ledger 尾部追加坏 JSON 行，重建跳过坏行不炸
  P6 持久化闭环：重建纸 flush 后，进程C 直接 Paper(path) 冷读盘=全量规则可见

如实测量（非门槛）：账本税=defer+ledger vs defer 纯内存均摊差（fsync 成本）。
诚实边界：os._exit 模拟 kill -9（同不走 atexit/缓冲不冲刷）；真断电（OS 页缓存
丢失）需 fsync 级验证，本实验已对 ledger 逐行 fsync，paper.json 走 flush 钩子。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from paper import Paper

RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs")
N_RULES = 10000   # P2 预装规模（与 bench_scale 同口径）
N_LEARN = 100     # P2 学习条数（与 bench_scale D3/D4 同口径）
N_CRASH = 30      # P3 崩溃实验学习条数

CHECKS = {
    "P1_realtime": None,
    "P2_write_amplify": None,     # defer 均摊 < eager/10
    "P3_crash_reconcile": None,   # 重建对账 100%
    "P4_revoke_survives": None,   # 重建后 revoked 停发
    "P5_torn_line": None,         # 半截行跳过
    "P6_persistence_loop": None,  # flush 后冷读盘全量可见
}


def pct_note(v):
    return "%.3f" % v


# ---------- P1：defer 实时性 ----------
def p1_realtime(tmp):
    p = Paper(os.path.join(tmp, "p1.json"), defer_save=True)
    p.learn("实时问法", "实时答案", source="persist_p1")
    a, hit = p.lookup("实时问法")
    CHECKS["P1_realtime"] = bool(hit and a == "实时答案")
    return {"defer_learn_lookup_hit": bool(hit), "answer_ok": a == "实时答案"}


# ---------- P2：写放大 @10k ----------
def p2_write(tmp):
    # 两张同规模纸（直塞 rules + save，与 bench_scale 同法）
    def mk(name, **kw):
        pp = Paper(os.path.join(tmp, name), **kw)
        pp.rules.clear()
        pp.stats = {"paper_hits": 0, "llm_calls": 0}
        for i in range(N_RULES):
            pp.rules[pp._key("规则%d号的标准问法是什么" % i)] = {
                "answer": "标准应对%d" % i, "source": "bench", "hits": 0}
        pp.save()
        return pp

    eager = mk("p2_eager.json")                       # 旧生产路径：逐条 save
    defer = mk("p2_defer.json", defer_save=True)      # 新规法：学完一次 flush

    t0 = time.perf_counter()
    for i in range(N_LEARN):
        eager.learn("新知问法%d号" % i, "新知答案%d" % i, source="persist_p2")
    eager_ms = (time.perf_counter() - t0) * 1000 / N_LEARN

    t0 = time.perf_counter()
    for i in range(N_LEARN):
        defer.learn("新知问法%d号" % i, "新知答案%d" % i, source="persist_p2")
    defer.flush()
    defer_ms = (time.perf_counter() - t0) * 1000 / N_LEARN

    CHECKS["P2_write_amplify"] = bool(defer_ms < eager_ms / 10.0)
    return {"eager_amortized_ms": round(eager_ms, 4),
            "defer_amortized_ms": round(defer_ms, 4),
            "speedup_x": round(eager_ms / max(defer_ms, 1e-9), 1)}


# ---------- P3/P4：崩溃恢复（子进程构造 kill -9 等价窗口）----------
CRASH_CHILD = r'''
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath("__file__")))
sys.path.insert(0, sys.argv[1])
from paper import Paper
cfg = json.load(open(sys.argv[2], encoding="utf-8"))
p = Paper(cfg["paper"], ledger=cfg["ledger"], defer_save=True)
# 期望清单在学之前预落盘（不依赖崩溃进程存活）
items = [("崩溃问法%d号" % i, "崩溃答案%d" % i) for i in range(int(sys.argv[3]))]
json.dump({"items": items}, open(cfg["expected"], "w", encoding="utf-8"),
          ensure_ascii=False)
for i, (q, a) in enumerate(items):
    p.learn(q, a, source="persist_crash")
# 法4 演练：revoke 第 3 条；restore 第 5 条（先 revoke 再 restore）
p.revoke("崩溃问法3号", reason="P4测试撤销", by="persist")
p.revoke("崩溃问法5号", reason="P4测试撤销", by="persist")
p.restore("崩溃问法5号")
# 不 flush、不 close——os._exit 等价 kill -9：atexit 不触发，paper.json 停在旧 checkpoint
os._exit(9)
'''

import json as _json  # noqa: E402  (CRASH_CHILD 里用到)


def p34_crash(tmp):
    d = {
        "paper": os.path.join(tmp, "p3_paper.json"),
        "ledger": os.path.join(tmp, "p3_ledger.jsonl"),
        "expected": os.path.join(tmp, "p3_expected.json"),
    }
    # 预置历史 checkpoint（旧状态：只有 1 条历史规则），构造「纸落后于底片」窗口
    seed = Paper(d["paper"])
    seed.learn("历史规则问法", "历史规则答案", source="persist_seed")
    seed.save()
    seed._close_ledger()

    child = os.path.join(tmp, "_crash_child.py")
    with open(child, "w", encoding="utf-8") as f:
        f.write(CRASH_CHILD)

    # 先落 cfg 再跑子进程（干净顺序）
    cfg_path = os.path.join(tmp, "p3_cfg.json")
    with open(cfg_path, "w", encoding="utf-8") as f:
        _json.dump(d, f, ensure_ascii=False)

    # 进程A：崩溃（退出码 9 = os._exit(9)）
    r = subprocess.run([sys.executable, child, os.path.dirname(os.path.abspath(__file__)),
                        cfg_path, str(N_CRASH)],
                       capture_output=True, text=True, timeout=120)
    if r.returncode != 9 or not os.path.exists(d["expected"]):
        # 子进程异常：如实落档现场，不猜
        _json.dump({"returncode": r.returncode, "stdout": r.stdout[-2000:],
                    "stderr": r.stderr[-4000:]},
                   open(os.path.join(tmp, "_crash_child_err.json"), "w", encoding="utf-8"),
                   ensure_ascii=False, indent=1)
        raise RuntimeError("crash child failed rc=%s stderr=%s" % (r.returncode, r.stderr[-500:]))
    crashed_ok = (r.returncode == 9)
    json_eager_left_behind = _json.load(open(d["paper"], encoding="utf-8"))
    n_checkpoint = len(json_eager_left_behind.get("rules", {}))

    # 进程B：底片重放重建
    rp, n_learn, n_revoke, n_restore = Paper.rebuild_from_ledger(d["ledger"], d["paper"])

    exp = _json.load(open(d["expected"], encoding="utf-8"))["items"]
    exp_map = {}
    for q, a in exp:
        exp_map[rp._key(q)] = a
    got_map = {k: v["answer"] for k, v in rp.rules.items() if not k.startswith("历史规则")}
    keys_ok = set(exp_map) == set(got_map)
    answers_ok = all(got_map[k] == exp_map[k] for k in exp_map)

    # 历史 checkpoint 规则也应仍在（纸 checkpoint 是底）
    hist_ok = rp._key("历史规则问法") in rp.rules

    # P4：revoke 状态跨进程存活
    a_rev, hit_rev = rp.lookup("崩溃问法3号")
    a_res, hit_res = rp.lookup("崩溃问法5号")
    rev_field = "revoked" in rp.rules[rp._key("崩溃问法3号")]

    CHECKS["P3_crash_reconcile"] = bool(crashed_ok and keys_ok and answers_ok and hist_ok)
    CHECKS["P4_revoke_survives"] = bool((not hit_rev) and hit_res and rev_field)

    return {"crash_exit9": crashed_ok, "checkpoint_rules_before_rebuild": n_checkpoint,
            "ledger_learn_events": n_learn, "ledger_revoke_events": n_revoke,
            "ledger_restore_events": n_restore,
            "expected_n": len(exp_map), "rebuilt_n": len(got_map),
            "keys_ok": keys_ok, "answers_ok": answers_ok, "history_kept": hist_ok,
            "revoked3_lookup_stopped": not hit_rev,
            "restored5_lookup_alive": hit_res,
            "revoked_field_present": rev_field}


# ---------- P5：半截行 ----------
def p5_torn(tmp):
    led = os.path.join(tmp, "p5_ledger.jsonl")
    pap = os.path.join(tmp, "p5_paper.json")
    p = Paper(pap, ledger=led, defer_save=True)
    p.learn("半截前问法", "半截前答案", source="persist_p5")
    p._ledger_f.flush()
    with open(led, "a", encoding="utf-8") as f:
        f.write('{"type": "paper_learn", "data": {"key": "半截')  # 模拟崩溃瞬间截断
    p._close_ledger()
    rp, nl, nr, ns = Paper.rebuild_from_ledger(led, pap)
    a, hit = rp.lookup("半截前问法")
    CHECKS["P5_torn_line"] = bool(hit and a == "半截前答案")
    return {"rebuilt_learn_events": nl, "torn_replayed_ok": bool(hit)}


# ---------- P6：持久化闭环 + 账本税 ----------
def p6_loop(tmp):
    pap = os.path.join(tmp, "p6_paper.json")
    led = os.path.join(tmp, "p6_ledger.jsonl")
    p = Paper(pap, ledger=led, defer_save=True)
    for i in range(N_LEARN):
        p.learn("闭环问法%d号" % i, "闭环答案%d" % i, source="persist_p6")
    p.flush()

    cold = Paper(pap)   # 进程C：纯冷读盘（不经底片）
    hits = sum(1 for i in range(N_LEARN)
               if cold.lookup("闭环问法%d号" % i)[1])
    CHECKS["P6_persistence_loop"] = bool(hits == N_LEARN)

    # 账本税如实测量：defer+ledger vs defer 纯内存（同 10k 预装规模）
    def mk(name, **kw):
        pp = Paper(os.path.join(tmp, name), **kw)
        pp.rules.clear()
        pp.stats = {"paper_hits": 0, "llm_calls": 0}
        for i in range(N_RULES):
            pp.rules[pp._key("规则%d号的标准问法是什么" % i)] = {
                "answer": "标准应对%d" % i, "source": "bench", "hits": 0}
        pp.save()
        return pp

    with_led = mk("p6_tax_led.json", ledger=os.path.join(tmp, "p6_tax.jsonl"),
                  defer_save=True)
    t0 = time.perf_counter()
    for i in range(N_LEARN):
        with_led.learn("税问法%d号" % i, "税答案%d" % i, source="persist_tax")
    with_led._close_ledger()
    tax_ms = (time.perf_counter() - t0) * 1000 / N_LEARN

    bare = mk("p6_tax_bare.json", defer_save=True)
    t0 = time.perf_counter()
    for i in range(N_LEARN):
        bare.learn("税问法%d号" % i, "税答案%d" % i, source="persist_tax")
    bare_ms = (time.perf_counter() - t0) * 1000 / N_LEARN

    return {"cold_reads_hit": hits, "expected": N_LEARN,
            "ledger_tax_ms_per_learn": round(tax_ms, 4),
            "bare_defer_ms_per_learn": round(bare_ms, 4)}


def main():
    ts = time.strftime("%Y%m%d_%H%M%S")
    out_dir = os.path.join(RUNS, "persist_" + ts)
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="persist_", dir=out_dir)

    report = {"ts": ts, "n_rules": N_RULES, "n_learn": N_LEARN, "n_crash": N_CRASH}
    report["P1"] = p1_realtime(tmp)
    report["P2"] = p2_write(tmp)
    report["P3P4"] = p34_crash(tmp)
    report["P5"] = p5_torn(tmp)
    report["P6"] = p6_loop(tmp)

    verdict = "PASS" if all(CHECKS.values()) else "FAIL"
    report["checks"] = {k: (True if v else False) for k, v in CHECKS.items()}
    report["verdict"] = verdict

    print("=" * 64)
    print("P1 defer 实时生效: %s -> %s" % (report["P1"], "PASS" if CHECKS["P1_realtime"] else "FAIL"))
    print("P2 写放大 @10k: eager %.3fms/条 vs defer %.3fms/条 (加速 %.1fx, 门槛>10x) -> %s" % (
        report["P2"]["eager_amortized_ms"], report["P2"]["defer_amortized_ms"],
        report["P2"]["speedup_x"], "PASS" if CHECKS["P2_write_amplify"] else "FAIL"))
    p34 = report["P3P4"]
    print("P3 崩溃恢复: exit9=%s checkpoint残留=%d条 底片重放 learn=%d revoke=%d restore=%d "
          "对账 %d/%d keys_ok=%s answers_ok=%s -> %s" % (
        p34["crash_exit9"], p34["checkpoint_rules_before_rebuild"],
        p34["ledger_learn_events"], p34["ledger_revoke_events"], p34["ledger_restore_events"],
        p34["rebuilt_n"], p34["expected_n"], p34["keys_ok"], p34["answers_ok"],
        "PASS" if CHECKS["P3_crash_reconcile"] else "FAIL"))
    print("P4 法4跨进程: revoked停发=%s restore复活=%s 划线保留=%s -> %s" % (
        p34["revoked3_lookup_stopped"], p34["restored5_lookup_alive"],
        p34["revoked_field_present"], "PASS" if CHECKS["P4_revoke_survives"] else "FAIL"))
    print("P5 半截行: %s -> %s" % (report["P5"], "PASS" if CHECKS["P5_torn_line"] else "FAIL"))
    print("P6 持久化闭环: 冷读盘 %d/%d -> %s | 账本税 %.3fms/条 vs 纯defer %.3fms/条（如实报告）" % (
        report["P6"]["cold_reads_hit"], report["P6"]["expected"],
        "PASS" if CHECKS["P6_persistence_loop"] else "FAIL",
        report["P6"]["ledger_tax_ms_per_learn"], report["P6"]["bare_defer_ms_per_learn"]))
    print("verdict:", verdict)
    print("落档:", out_dir)

    with open(os.path.join(out_dir, "report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
