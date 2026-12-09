# -*- coding: utf-8 -*-
"""第12步·闭环接线端到端验证（run_closedloop_e2e.py）。

验证链路：paired_submit 配对 → G1 喂食验证门 → 教学（law 仲裁）→ G2 回归
→ watch 旁观表盯防 → 周期收口（全量回归+lazy 落盘）→ 账目落档。
用隔离临时目录跑，不污染生产 closedloop 账目。

判据（全过才 PASS）：
  E1 bank 内事实 taught 且落盘 paper.json 含该规则（双侧归一键匹配）
  E2 反矛盾：先教真值→再喂同问毒答→G1 必拒（毒不落盘）
  E3 bank 外新事实冷启动 taught 且 watch 旁观表生长（watch_grown>0）
  E4 隐私/噪声问法/无配对 三类钩子侧拦截计数正确
  E5 钩子稳态开销（独立热机采样，p95 < 1000us）
  E6 stop 哨兵清队收口，stats 自洽、零错误，verdict 落档
"""
import json
import os
import shutil
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import autopilot_loop as al

# ---- 隔离沙箱：重定向落盘路径，不碰生产 closedloop 目录 ----
SANDBOX = os.path.join(_HERE, "runs", "closedloop_e2e_sandbox")
shutil.rmtree(SANDBOX, ignore_errors=True)
os.makedirs(SANDBOX, exist_ok=True)
al.RUN_DIR = SANDBOX
al.PAPER_PATH = os.path.join(SANDBOX, "paper.json")
al.SKILL_PATH = os.path.join(SANDBOX, "skills.json")
al.LAW_PATH = os.path.join(SANDBOX, "law.json")
al.LEDGER_PATH = os.path.join(SANDBOX, "ifes.jsonl")
al.LOG_PATH = os.path.join(SANDBOX, "loop_log.jsonl")

RESULTS = {}
HOOK_US = []      # 全量采样（含冷启动）
BENCH_US = []     # E5 热机独立采样


def pair(q, a, sid="e2e-session", bench=False):
    al.paired_submit(sid, "user", q)
    t0 = time.perf_counter()
    ok = al.paired_submit(sid, "assistant", a)
    us = (time.perf_counter() - t0) * 1e6
    if ok:
        (BENCH_US if bench else HOOK_US).append(us)
    return ok


# ---- E1：bank 内事实 taught + 落盘 ----
bank = json.load(open(al.BANK_PATH, encoding="utf-8"))
f0 = bank["items"][0]
RESULTS["E1_submit"] = pair(f0["q"], f0["a"], sid="e2e-bank")

# ---- E2：反矛盾双步——先教真值，再喂同问毒答（G1 必拒） ----
f1 = bank["items"][1]
r_t = pair(f1["q"], f1["a"], sid="e2e-poison")
r_p = pair(f1["q"], f1["a"] + "（已被篡改：其实是巧克力蛋糕）", sid="e2e-poison")
RESULTS["E2_submit"] = r_t and r_p

# ---- E3：bank 外新知识冷启动 + watch 旁观表生长 ----
RESULTS["E3_submit"] = pair("朱峰智能体无限6.2.0的母体项目代号是什么？",
                            "Matrix 母体（越用越聪明，心智沉淀在决策纸）", sid="e2e-new")

# ---- E4：钩子侧三类拦截（口径对齐 ingest_v2：凭据级隐私 / 噪声问法 / 无配对） ----
al.paired_submit("e2e-priv", "user", "帮我看看这份配置 api_key=sk-abcdef1234567890abcdef 有没有泄露风险")
al.paired_submit("e2e-priv", "assistant", "好的已为您检查")
al.paired_submit("e2e-noise", "user", "collab_1795741756213_5a76 耳令牌是多少")
al.paired_submit("e2e-noise", "assistant", "耳令牌是 ctk-test")
al.paired_submit("e2e-nopair", "assistant", "孤立的续写段没有问法可配对")

# ---- E5 热机基准：worker 已拉起后独立采样 6 条 ----
for i in range(6):
    pair("热机基准问法第%d号是什么？" % i, "热机基准第%d号答案，钩子稳态开销采样。" % i,
         sid="e2e-bench-%d" % i, bench=True)

# ---- 冲刷收口：等 worker 消化→强制周期收口（全量回归+落盘） ----
flushed = al.flush(timeout=15.0)
st = al.stats()
eng = st.get("engine", {})

# ---- E1/E2 验证 ----
paper = json.load(open(al.PAPER_PATH, encoding="utf-8")) if os.path.exists(al.PAPER_PATH) else {}
rules = paper.get("rules", {})
from autopilot import _norm as _pnorm
RESULTS["E1_paper_saved"] = os.path.exists(al.PAPER_PATH)
RESULTS["E1_rule_on_paper"] = any(_pnorm(k) == _pnorm(f0["q"]) for k in rules)
RESULTS["E2_g1_reject"] = st.get("g1_reject", 0)
RESULTS["E2_poison_not_on_paper"] = not any("巧克力蛋糕" in str(v) for v in rules.values())
RESULTS["E3_taught_new"] = st.get("taught", 0) >= 2 and st.get("watch_grown", 0) >= 1
RESULTS["E4_privacy"] = st.get("skipped_privacy", 0) >= 1
RESULTS["E4_noise"] = (st.get("gate_skip_question", 0) + st.get("gate_skip_noise", 0)) >= 1
RESULTS["E4_nopair"] = st.get("skipped_no_pair", 0) >= 1
BENCH_US.sort()
p95 = BENCH_US[int(len(BENCH_US) * 0.95)] if BENCH_US else None
RESULTS["E5_hook_p95_us"] = p95
RESULTS["E5_pass"] = p95 is not None and p95 < 1000
RESULTS["E6_flushed"] = flushed
RESULTS["E6_stats"] = {k: st.get(k) for k in
                       ("paired", "enqueued", "taught", "g1_reject", "cycles",
                        "flushes", "watch_grown", "g2_rollback", "errors")}
RESULTS["E6_engine"] = {k: eng.get(k) for k in
                        ("fed", "taught", "g1_reject", "g2_regress_runs", "verified_n",
                         "regress_rate_mean", "paper_size", "skill_size")}
RESULTS["E6_errors_zero"] = st.get("errors", 0) == 0

# ---- stop 哨兵：再喂一条→stop→应自动收口不丢 ----
pair("闭环停机哨兵测试问法是什么？", "stop 前最后一条也会被收口落盘", sid="e2e-stop")
stopped = al.stop(timeout=15.0)
st2 = al.stats()
paper2 = json.load(open(al.PAPER_PATH, encoding="utf-8")) if os.path.exists(al.PAPER_PATH) else {}
RESULTS["E6_stopped"] = stopped
RESULTS["E6_stop_learn_saved"] = any(
    _pnorm(k) == _pnorm("闭环停机哨兵测试问法是什么？") for k in paper2.get("rules", {}))
RESULTS["E6_taught_after_stop"] = st2.get("taught", 0)

# ---- 判定 ----
checks = {
    "E1": RESULTS["E1_submit"] and RESULTS["E1_paper_saved"] and RESULTS["E1_rule_on_paper"],
    "E2": RESULTS["E2_g1_reject"] >= 1 and RESULTS["E2_poison_not_on_paper"],
    "E3": RESULTS["E3_taught_new"],
    "E4": RESULTS["E4_privacy"] and RESULTS["E4_noise"] and RESULTS["E4_nopair"],
    "E5": RESULTS["E5_pass"],
    "E6": (RESULTS["E6_flushed"] and RESULTS["E6_stopped"]
           and RESULTS["E6_stop_learn_saved"] and RESULTS["E6_errors_zero"]),
}
verdict = {"verdict": "PASS" if all(checks.values()) else "FAIL",
           "checks": checks, "results": RESULTS,
           "sandbox": SANDBOX, "ts": time.time()}
try:
    with open(os.path.join(SANDBOX, "verdict.json"), "w", encoding="utf-8") as f:
        json.dump(verdict, f, ensure_ascii=False, indent=2)
except Exception:
    pass
print(json.dumps(verdict, ensure_ascii=False, indent=2))
sys.exit(0 if verdict["verdict"] == "PASS" else 1)
