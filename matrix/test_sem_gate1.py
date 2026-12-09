# -*- coding: utf-8 -*-
"""test_sem_gate1.py——四道量化门禁·门禁1 语义泛化·生产接线验收（charlie·预注册）。

预注册判据（动刀前冻结，与 run_semantic 同纪律）：
  G1a 生产接线命中：生产纸规则×20 种程序化问壳变体，语义兜底命中率 ≥ 60%
      （每母题 ≥12/20；走 answer_bridge.shadow_route 全链路）。
  G1b 陷阱防线：15 条近义陷阱（冻结复用 run_semantic.TRAPS）语义误命中 ≤ 2。
  G1c 层序正确：精确命中不进语义层（paper 优先）；skill 命中优先于 semantic；
      semantic 排 miss 之前。
  G1d 生产纸只读：全程跑完 runs/closedloop/paper.json mtime+bytes 前后一致。
  G1e 永不抛：垃圾输入九连喂 shadow_route / pub_lookup 零异常。
  G1f 单一真源：answer_bridge / citizen / SemanticPaper 走同一个 gate_pick
      （源码级：bridge 内无独立五门实现，sem_fallback 从 paper_semantic 导入）。

阈值纪律：v4 五门 floor=0.20/margin=0.10/cov=0.60/unseen=0.40 定版不得再调
（调=过拟合）；本测试只验收接线正确性，不改任何门参数。
"""
import io
import json
import os
import sys
import shutil

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

PROD = os.path.join(BASE, "runs", "closedloop", "paper.json")

# ---------- 生产纸字节快照（G1d）----------
BYTES_BEFORE = io.open(PROD, "rb").read() if os.path.exists(PROD) else None
MTIME_BEFORE = os.path.getmtime(PROD) if os.path.exists(PROD) else None

import answer_bridge as ab
import sem_fallback as sf

FAIL = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ((" | " + extra) if extra else ""))
    if not cond:
        FAIL.append(name)


# ---------- G1f 单一真源（源码级核验·正则不受注释干扰）----------
import re as _re
ab_src = io.open(os.path.join(BASE, "answer_bridge.py"), encoding="utf-8").read()
cit_src = io.open(os.path.join(BASE, "citizen.py"), encoding="utf-8").read()
sf_src = io.open(os.path.join(BASE, "sem_fallback.py"), encoding="utf-8").read()
_ab_code = _re.sub(r"#.*", "", ab_src)                     # 去注释后查代码
check("G1f bridge-无独立五门", "_semantic_pick" not in _ab_code
      and not _re.search(r"sim1\s*<\s*0\.20", _ab_code))
check("G1f citizen-走sem_fallback", "sem_fallback" in cit_src and "gate_pick" not in cit_src)
check("G1f semfallback-导入gate_pick", "from paper_semantic import" in sf_src and "gate_pick" in sf_src)

# ---------- 沙箱搭纸（避免动生产纸；G1d 用生产纸只读核验）----------
TMP = os.path.join(BASE, "runs", "sem1_sandbox")
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)
PAPER = os.path.join(TMP, "paper.json")

rules = {
    # 全小写键（对齐 Paper.learn 归一化口径，lookup 才能精确接住）
    "什么是efs底片层": {"answer": "Event Film Store：append-only JSONL全轨迹存储。",
                   "hits": 0, "learned_at": 0},
    "什么是决策纸": {"answer": "代理的心智内核：规则表/技能库/策略图三级形态。",
                 "hits": 0, "learned_at": 0},
    "什么是夜间蒸馏": {"answer": "离线扫EFS底片找LLM应答轨迹，提炼规则固化上纸。",
                   "hits": 0, "learned_at": 0},
    "什么是机器社会层": {"answer": "N个代理+关系边随交互演化，关系是调用语言与纸的调制参数。",
                    "hits": 0, "learned_at": 0},
}
with io.open(PAPER, "w", encoding="utf-8") as f:
    json.dump({"rules": rules, "stats": {"paper_hits": 0, "llm_calls": 0}}, f, ensure_ascii=False)

ab.PAPER_PATH = PAPER
ab.SKILL_PATH = os.path.join(TMP, "skills.json")
with io.open(ab.SKILL_PATH, "w", encoding="utf-8") as f:
    # G1a 纪律：空技能库——skill 层零干扰，纯测 paper+semantic 的泛化接住能力
    json.dump({"entity_index": {}}, f, ensure_ascii=False)

# 重置生产语义索引缓存（改用沙箱纸；分桶缓存按 path 重置）
sf._pub_cache.pop(PROD, None)
sf._pub_cache.pop(PAPER, None)

# ---------- 20 种问壳变体（预注册：模板固定）----------
LEADS = ["", "请问", "你知道", "说说", "讲讲"]
TAILS = ["是什么", "是啥", "什么意思", "怎么回事", "的机制", "的原理",
         "的核心机制", "是怎么工作的", "是怎么运作的", "是怎么回事呢",
         "是什么样的", "的定义", "是什么东西", "干嘛的", "做什么用",
         "能介绍一下吗", "吗", "呢", "如何", "怎么样"]
PUNCT = "？"


def variants(core):
    """core=「什么是EFS底片层」→ 剥壳核 → 20 变体（模板固定可复现）。"""
    c = core[3:] if core.startswith("什么是") else core
    out = []
    for i in range(20):
        lead = LEADS[i % 5]
        tail = TAILS[(i * 4 + i // 5) % 20]
        v = (lead + c + tail + PUNCT) if lead else (c + tail + PUNCT)
        out.append(v)
    return out


CORES = ["什么是efs底片层", "什么是决策纸", "什么是夜间蒸馏", "什么是机器社会层"]

# ---------- G1a 生产接线命中率 ----------
total, hit = 0, 0
per_topic = {}
diag = []
for core in CORES:
    vs = variants(core)
    ok = 0
    for v in vs:
        r = ab.shadow_route("gate1", v)
        total += 1
        if r and r.get("layer") in ("paper", "semantic"):
            ok += 1
        else:
            diag.append((v, "MISS:" + str((r or {}).get("sem_block"))))
    per_topic[core] = (ok, len(vs))
    hit += ok

rate = hit / max(total, 1)
per_topic_s = json.dumps({k: "%d/%d" % v for k, v in per_topic.items()}, ensure_ascii=False)
check("G1a 命中率>=60%% (现%.0f%% %d/%d)" % (rate * 100, hit, total), rate >= 0.60, per_topic_s)
check("G1a-each 每母题>=12/20", all(v[0] >= 12 for v in per_topic.values()), per_topic_s)

# ---------- G1b 陷阱防线（冻结复用 run_semantic.TRAPS）----------
from run_semantic import TRAPS
trap_fp = 0
trap_detail = []
for tq in TRAPS:
    r = ab.shadow_route("gate1", tq)
    if r and r.get("layer") == "semantic":
        trap_fp += 1
        trap_detail.append((tq, (r.get("sem_meta") or {}).get("key")))
check("G1b 陷阱误命中<=2 (现%d/15)" % trap_fp, trap_fp <= 2, json.dumps(trap_detail, ensure_ascii=False))

# ---------- G1c 层序（skill 层临时挂载验证，随后不影响 G1a 已测完的数字）----------
r_paper = ab.shadow_route("gate1", "什么是efs底片层")
check("G1c 精确优先", bool(r_paper and r_paper["layer"] == "paper"))
with io.open(ab.SKILL_PATH, "w", encoding="utf-8") as f:
    json.dump({"entity_index": {"决策纸": {"answer": "决策纸=规则的集合"}}}, f, ensure_ascii=False)
import time as _time
_time.sleep(0.01)   # 确保 mtime 变化触发 skill 热重载
r_skill = ab.shadow_route("gate1", "决策纸的定义")
check("G1c skill优先", bool(r_skill and r_skill["layer"] == "skill"),
      "layer=%s" % (r_skill or {}).get("layer"))
r_miss = ab.shadow_route("gate1", "今天股市行情如何走势")
r_miss_ok = bool(r_miss) and (not r_miss["will_hit"]) and (r_miss["layer"] == "miss")
check("G1c miss诚实", r_miss_ok,
      "layer=%s block=%s" % ((r_miss or {}).get("layer"), (r_miss or {}).get("sem_block")))

# ---------- G1e 永不抛 ----------
ok_throw = True
throw_who = ""
for g in [None, "", "a", "嗯", 12345, {"a": 1}, ["x"], "x" * 500, "？？？？"]:
    try:
        ab.shadow_route("gate1", g)
        sf.pub_lookup(g, path=PAPER)
    except Exception as e:
        ok_throw = False
        throw_who = repr(g)[:40] + " " + repr(e)
        break
check("G1e 九连喂零异常", ok_throw, throw_who)

# ---------- G1d 生产纸只读 ----------
after_b = io.open(PROD, "rb").read() if os.path.exists(PROD) else None
mtime_ok = (os.path.getmtime(PROD) == MTIME_BEFORE) if os.path.exists(PROD) else True
check("G1d 生产纸零写入", (after_b == BYTES_BEFORE) and mtime_ok)

st = ab.shadow_stats()
print("STATS", json.dumps(st, ensure_ascii=False)[:400])
print("PUBSTATS", json.dumps(sf.pub_stats(), ensure_ascii=False))
if diag:
    print("MISS-DIAG", json.dumps(diag[:12], ensure_ascii=False))
print("VERDICT:", "ALL_PASS" if not FAIL else "FAILED:" + ", ".join(FAIL))
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(0 if not FAIL else 1)
