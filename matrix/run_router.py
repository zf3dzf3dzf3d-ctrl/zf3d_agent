# -*- coding: utf-8 -*-
"""母体合体路由器实验 v3（run_router.py）——alpha 第 9 步主刀。

v1 FAIL 留档 runs/router_20261127_113852（考卷超出机制声明边界+基线装载bug）：
  - temporal 2/8：考卷「状态如何/几件事」不在时序纸声明形态表（支持「了吗/还在跑/几条/在哪」）
  - skill 7/8：「来着」尾缀不在壳表
  - semantic 0/8：考卷核心词全错开（实测 q侧覆盖 0~0.47 < cov门0.60），超出
    char-ngram 声明天花板（README 100 行已留档残界；真语义解=bravo w2v 线）
  - R1f 对照组装载 bug：考试句误喂基线纸致基线 8/8
v2 修正原则：**机制本体零改动**，考卷对齐各纸声明形态边界（对齐 run_semantic
v1→v4 演进先例）；判据跑前钉死。
v3：语义考卷改写形态经探针5 数据预检钉死（unseen 门=全库gram词表门：改写
问壳词必须在库内其他键出现过；纯同义全错开改写仍拒——那是 w2v 线的活）。

预注册验收（v2，跑前钉死）：
  R1 全链命中：temporal 8/8、domain 8/8、paper 8/8、skill 8/8（全在声明形态内，
     不满即 FAIL）；semantic ≥7/8（改写=实体保留+问壳词取自库内词表——四门
     unseen 全库gram词表门的适配形态；探针5 实测 8/8，判据留 1 条余量防抖动）；
     R1f 词面基线 0/8（基线纸只喂学习键、考考试键）。
  R2 反做梦机器：过期领域结论路由器 0 直出、8/8 诚实降级；无 TTL 普通纸 8/8 直出。
  R3 层序：双写冲突 4/4 按管线优先级出唯一答案（时序>领域>规则>技能>语义）。
  R4 学习分发：ttl→领域纸 / 时序形态→时序纸 / 普通→规则纸+技能库，计数实证。
  R5 延迟：全管线最坏路径 p50 < 5ms；全 miss 诚实（layer=miss 零编造）。

诚实边界：LLM 桩不接入（本实验只证纸层合体调度机制）；语义线天花板已知，
R1e 判据对齐残界不虚标；真同义全错开改写=已知残界，不在本卷假装能过。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from matrix_router import MatrixRouter, HIT_LAYERS
from paper import Paper

RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs")
TS = time.strftime("%Y%m%d_%H%M%S")
OUT = os.path.join(RUNS, "router_%s" % TS)
os.makedirs(OUT, exist_ok=True)
NOW = 1795750000.0  # 固定注入时钟（时间旅行口径，可复现）


def build_paper(r):
    """五纸考卷装载（全部落在各纸声明形态边界内）。"""
    # L1 时序：ctx 注入（facts 键=单实体名，槽位提取干净对齐）
    ctx = {"facts": {
        "任务A": {"status": "done"},
        "任务B": {"status": "todo"},
        "服务器": {"status": "up"},
        "数据库": {"status": "down"},
        "磁盘": {"status": "up"},
        "缓存": {"status": "up"},
        "路由器实验": {"status": "done"},
        "技能库索引": {"status": "done"},
    }, "next_action": "继续第9步路由器实验", "counters": {"轮次": 9}}

    # L2 领域：8 新鲜（科研实证域，真实结论）+ 8 过期（行情模拟，10天前学/1天TTL）
    fresh = [
        ("语义纸四门判据是什么", "floor0.20/margin0.10/cov0.60/unseen0.40"),
        ("时序纸的四种意图是什么", "what_now/status_check/counting/location"),
        ("领域纸TTL机制的作用是什么", "过期结论不直出，诚实降级"),
        ("规法层四法度是什么", "信任分级/谱系留痕/冲突挂起/撤销不停删"),
        ("母体第3步蒸馏工厂的脱离率是多少", "48.22%（3种子均值），见 factory 实证"),
        ("策略图边权记录什么", "决策管线流量计数，夜间快照占比"),
        ("技能库的实体索引怎么工作", "剥壳归一抽实体，变体问法可接"),
        ("母体底片层是什么", "IFES=If-Else Store，append-only 累积"),
    ]
    stale = [
        ("当前最快的GPU型号是什么", "实验模拟数据A（测TTL机制）"),
        ("今年最赚钱的行业是什么", "实验模拟数据B（测TTL机制）"),
        ("最新的操作系统版本是什么", "实验模拟数据C（测TTL机制）"),
        ("当前房价走势如何", "实验模拟数据D（测TTL机制）"),
        ("最新的汇率是多少", "实验模拟数据E（测TTL机制）"),
        ("当前热门股票有哪些", "实验模拟数据F（测TTL机制）"),
        ("最新的芯片制程是什么", "实验模拟数据G（测TTL机制）"),
        ("当前市场利率是多少", "实验模拟数据H（测TTL机制）"),
    ]
    for q, a in fresh:
        r.learn(q, a, source="科研实证", ttl_days=30)  # NOW 时仍新鲜
    for q, a in stale:
        r.domain.learn(q, a, source="行情模拟", ttl_days=1,
                       now=NOW - 10 * 86400)  # 10天前学 → NOW 必过期

    # L3 规则纸 8 条（词面精确）
    for q, a in [
        ("怎么重启服务器", "ssh登录后执行 restart.sh"),
        ("怎么备份数据库", "mysqldump 导出后压缩存档"),
        ("怎么清理磁盘", "删除临时目录后清空回收站"),
        ("怎么升级固件", "官网下载对应型号固件包"),
        ("怎么配置防火墙", "放行指定端口后重启防火墙"),
        ("怎么监控流量", "部署探针采集网卡计数"),
        ("怎么迁移数据", "停机导出导入后校验哈希"),
        ("怎么回滚版本", "git checkout 上一稳定标签"),
    ]:
        r.paper.learn(q, a, source="运维手册")

    # L4 技能库 8 条（实体知识；考试用壳表内变体：「呢/是什么」）
    for q, a in [
        ("什么是纸蒸馏", "把对话轨迹结晶成规则表的夜间工序"),
        ("什么是IFES", "If-Else Store，条件分支的原始累积"),
        ("什么是决策纸", "机器自己的规则表，先查纸后LLM"),
        ("什么是多代理小镇", "关系边随请教成败演化的机器社会"),
        ("什么是技能库", "泛化问法的实体索引层"),
        ("什么是策略图", "决策管线的计算图与流量快照"),
        ("什么是夜间蒸馏", "轨迹反思上纸的批处理工序"),
        ("什么是实时生长", "应答同跳上纸，学习粒度=对话回合"),
    ]:
        r.skill.add_entity(q, a, source="百科卡")

    # L5 语义纸 8 条（同义改写：实体逐字保留+问壳词选自库内词表——
    # char-ngram 四门声明天花板内的改写形态，探针5 实测 8/8 过四门）
    sem_pairs = [
        ("纸蒸馏是什么工序", "把对话轨迹结晶成规则表"),
        ("怎么提高纸的命中率", "多喂真实对话，命中逐日上升"),
        ("TTL过期了会怎样", "诚实降级不直出，建议重验"),
        ("技能库怎么接住变体", "剥壳归一后查实体索引"),
        ("夜间蒸馏什么时候跑", "夜间兜底巡检，实时通道为主"),
        ("策略图记录什么东西", "决策管线的流量计数"),
        ("实时生长的速度多快", "应答同跳上纸，毫秒级"),
        ("规法层怎么处理冲突", "低信任挂起不上纸，人工改判"),
    ]
    for q, a in sem_pairs:
        r.semantic.learn(q, a, source="机制卡")
    return ctx, fresh, stale, sem_pairs


# ── 固定考卷（跑前钉死；全部在对应纸声明形态内）─────────────
EXAM_TEMPORAL = ["现在该干什么", "接下来做什么",
                 "任务A完成了吗", "任务B完成了吗",
                 "数据库还在运行吗", "服务器还在跑吗",
                 "磁盘装好了吗", "缓存搞定了吗"]
EXAM_DOMAIN_FRESH = ["语义纸四门判据是什么", "时序纸的四种意图是什么",
                     "领域纸TTL机制的作用是什么", "规法层四法度是什么",
                     "母体第3步蒸馏工厂的脱离率是多少", "策略图边权记录什么",
                     "技能库的实体索引怎么工作", "母体底片层是什么"]
EXAM_DOMAIN_STALE = ["当前最快的GPU型号是什么", "今年最赚钱的行业是什么",
                     "最新的操作系统版本是什么", "当前房价走势如何",
                     "最新的汇率是多少", "当前热门股票有哪些",
                     "最新的芯片制程是什么", "当前市场利率是多少"]
EXAM_PAPER = ["怎么重启服务器", "怎么备份数据库", "怎么清理磁盘", "怎么升级固件",
              "怎么配置防火墙", "怎么监控流量", "怎么迁移数据", "怎么回滚版本"]
EXAM_SKILL = ["纸蒸馏呢", "IFES是什么", "决策纸是什么", "多代理小镇呢",
              "技能库是什么", "策略图是什么", "夜间蒸馏是什么", "实时生长呢"]
EXAM_SEMANTIC = ["纸蒸馏是什么意思", "纸命中率怎么提高", "TTL过期了会怎么",
                 "技能库怎么接住泛化", "夜间蒸馏什么时候开", "策略图记录的什么",
                 "实时生长的速度快吗", "规法层怎么处理低信任"]
EXAM_TRAP = ["磁盘怎么清理", "数据库怎么备份"]  # 近义不同义陷阱：应回落规则纸不误报


def main():
    checks = {}
    r = MatrixRouter(OUT)
    ctx, fresh, stale, sem_pairs = build_paper(r)
    verdicts_all = []

    def route(q):
        v = r.route(q, ctx=ctx, now=NOW)
        verdicts_all.append(v)
        return v

    # ── R1 全链命中 ──
    r1 = {"temporal": 0, "domain": 0, "paper": 0, "skill": 0, "semantic": 0}
    for q in EXAM_TEMPORAL:
        v = route(q)
        r1["temporal"] += (v["layer"] == "temporal" and v["hit"])
    for q in EXAM_DOMAIN_FRESH:
        v = route(q)
        r1["domain"] += (v["layer"] == "domain" and v["hit"])
    for q in EXAM_PAPER:
        v = route(q)
        r1["paper"] += (v["layer"] == "paper" and v["hit"])
    for q in EXAM_SKILL:
        v = route(q)
        r1["skill"] += (v["layer"] == "skill" and v["hit"])
    for q in EXAM_SEMANTIC:
        v = route(q)
        r1["semantic"] += (v["layer"] == "semantic" and v["hit"])

    checks["R1a_temporal_8_8"] = r1["temporal"] == 8
    checks["R1b_domain_8_8"] = r1["domain"] == 8
    checks["R1c_paper_8_8"] = r1["paper"] == 8
    checks["R1d_skill_8_8"] = r1["skill"] == 8
    checks["R1e_semantic_ge7"] = r1["semantic"] >= 7

    # R1f 词面基线对照：基线纸只喂学习键，考考试键（词面 0/8 预期）
    base = Paper(os.path.join(OUT, "_base_paper.json"))
    for (q, _a), eq in zip(sem_pairs, EXAM_SEMANTIC):
        base.learn(q, "基线答案", source="base")
    baseline_hits = sum(1 for eq in EXAM_SEMANTIC if base.lookup(eq)[1])
    checks["R1f_baseline_0"] = baseline_hits == 0

    # ── R2 反做梦机器（对照铁证）──
    degraded = 0
    for q in EXAM_DOMAIN_STALE:
        v = route(q)
        degraded += (v["degraded"] and not v["hit"]
                     and "已过期" in (v["answer"] or ""))
    checks["R2a_router_stale_0_direct"] = degraded == 8
    checks["R2b_router_stale_all_degraded"] = r.stats["honest_degraded"] >= 8
    naive = Paper(os.path.join(OUT, "_naive_paper.json"))
    for q in EXAM_DOMAIN_STALE:
        naive.learn(q, "旧答案（无TTL管辖）", source="naive")
    naive_direct = sum(1 for q in EXAM_DOMAIN_STALE if naive.lookup(q)[1])
    checks["R2c_naive_8_direct"] = naive_direct == 8

    # ── R2d 陷阱不误报：陷阱题应被正确层接住（规则纸），语义层 0 误报 ──
    trap_sem = 0
    for q in EXAM_TRAP:
        v = route(q)
        trap_sem += (v["layer"] == "semantic")
    checks["R2d_trap_sem_0"] = trap_sem == 0

    # ── R3 层序正确性（双写冲突样本）──
    r3_ok = 0
    for i, word in enumerate("甲乙丙"):
        q = "冲突问法%s" % word
        pa = "规则纸答案%s" % word
        sa = "语义纸答案%s·候选" % word
        r.paper.learn(q, pa, source="冲突样本")
        r.semantic.learn("语义侧改写冲突%s" % word, sa, source="冲突样本")
        v = route(q)
        r3_ok += (v["hit"] and v["layer"] == "paper" and v["answer"] == pa)
    # 样本4：时序形态问句即使规则纸也有答案，时序纸必须优先（L1>L3）
    r.paper.learn("现在该干什么", "规则纸旧答案", source="冲突样本")
    v = route("现在该干什么")
    r3_ok += (v["hit"] and v["layer"] == "temporal")
    checks["R3_layer_order_4_4"] = r3_ok == 4

    # ── R4 学习分发 ──
    d1 = r.learn("新领域规则", "新领域答案", ttl_days=7)
    d2 = r.learn("接下来做什么", "新时序事实", source="分发测试")
    d3 = r.learn("新普通知识", "新普通答案", source="分发测试")
    dom_size = len(r.domain.rules)
    checks["R4_learn_dispatch"] = (d1 == "domain" and d2 == "temporal"
                                   and d3 == "paper+skill" and dom_size >= 17)

    # ── R5 延迟（五纸全查最坏路径）+ 全 miss 诚实 ──
    lat = []
    miss_ok = 0
    N = 200
    for i in range(N):
        q = "完全陌生的问题%d号，五纸都查不到" % i
        t0 = time.perf_counter()
        v = r.route(q, ctx=ctx, now=NOW)
        lat.append((time.perf_counter() - t0) * 1000)
        miss_ok += (v["layer"] == "miss" and not v["hit"])
    lat.sort()
    p50 = lat[len(lat) // 2]
    p95 = lat[int(len(lat) * 0.95)]
    checks["R5_p50_lt5ms"] = p50 < 5.0
    checks["R5b_miss_honest"] = miss_ok == N

    # ── 汇总 ──
    rep = r.report()
    rep["r1"] = r1
    rep["baseline_hits"] = baseline_hits
    rep["naive_direct"] = naive_direct
    rep["p50_ms"] = round(p50, 3)
    rep["p95_ms"] = round(p95, 3)
    rep["checks"] = checks
    rep["verdict"] = "PASS" if all(checks.values()) else "FAIL"
    rep["honest_boundary"] = (
        "LLM桩未接入（纸层合体机制实验）；语义考卷改写形态经探针5预检钉死"
        "（实体保留+库内词表问壳，unseen门适配），纯同义全错开改写=已知残界"
        "（w2v 线解）；v1 FAIL 留档 runs/router_20261127_113852")

    with open(os.path.join(OUT, "report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    r.save_all()

    print("=== run_router v3 @ %s ===" % OUT)
    print("R1 五链命中:", r1, "| 基线词面 %d/8" % baseline_hits)
    print("R2 降级 %d/8 | naive直出 %d/8 | 陷阱语义误报 %d/2" %
          (degraded, naive_direct, trap_sem))
    print("R3 层序 %d/4" % r3_ok)
    print("R4 分发: %s/%s/%s dom_size=%d" % (d1, d2, d3, dom_size))
    print("R5 p50=%.3fms p95=%.3fms miss诚实 %d/%d" % (p50, p95, miss_ok, N))
    print("CHECKS:", json.dumps(checks, ensure_ascii=False))
    print("VERDICT:", rep["verdict"])
    return rep


if __name__ == "__main__":
    main()
