# -*- coding: utf-8 -*-
"""第 8 步·领域决策纸对照实验（run_domain.py）

用户方向令：「不需要做梦机器，要真实的在科研、未来、赚钱领域走向未来」。

假设：真实领域（科研/赚钱/趋势）的结论带时效；无时效机制的纸
（=当前一切知识型纸）在结论过期后会把旧答案当新鲜答案端出来——
这正是「做梦机器」行为在领域场景的铁证。DomainPaper（TTL 强制
失效+诚实降级+重验证回路）应：

预注册判据（先写死再跑，零 LLM，确定性可复跑）：
  C1 新鲜命中：未过期领域规则命中率 = 100%（10/10）；
  C2 过期失效：过期规则直接命中 = 0%，且全部输出含「过期」标注
     与依据来源（诚实降级，绝不装新鲜）；
  C3 对照铁证（发现型，非门禁）：同一批过期结论喂给无 TTL 的
     普通纸，对照行为 = 100% 直出旧答案且不带时效标注——
     做梦机器 vs 醒着的机器，同数据对照；
  C4 复活回路：refresh 重验证后命中率恢复 100%；
  C5 延迟：lookup p50 < 5ms。

verdict = C1 && C2 && C4 && C5（C3 为对照发现）。

诚实边界：
  - 科研域规则内容 = 本项目真实实验结论（runs/ 与 README 可查证）；
  - finance 域规则内容 = 明确标注的实验模拟数据（测的是 TTL 机制，
    不是行情预测，不构成任何投资建议）；
  - 时间旅行用注入时钟（learned_at 设为过去时刻），零等待可复跑。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from domain_paper import DomainPaper, normalize

RUNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runs")

# ── 领域规则集（10 条：科研 5 + finance 3 + trend 2）──────────
# 科研域：真实实验结论（来源=本仓库 runs/ 实证 ID，可查证）
# finance/trend 域：实验模拟数据（测 TTL 机制，非真实行情）
DOMAIN_RULES = [
    # (q, answer, source, ttl_days, domain)
    ("母体第6步真人回放接住率是多少", "3.0%（33测试题接住1条，语义兜底命中）",
     "runs/live_20261127_104947 实证", 7, "research"),
    ("纸蒸馏工厂3种子脱离率最终多少", "48.22%（3-seed 均值，day3）",
     "runs/factory_20261127_100200 实证", 7, "research"),
    ("多代理小镇算力脱离率终值", "50.8%（4代理3seed均值day4）",
     "runs/town_20261127_100756 实证", 7, "research"),
    ("语义纸60题盲测正确多少", "47/60，陷阱误报1/15",
     "runs/semantic_20261127_104448 实证", 7, "research"),
    ("时序纸真人池提升多少", "接住率提升≥+5pp（C2 PASS）",
     "runs/temporal_20261127_1104 实证", 7, "research"),
    ("模拟组合今日净值是多少", "1.0523（模拟数据）",
     "实验模拟行情（非真实）", 1, "finance"),
    ("模拟标的A的买点信号", "金叉（模拟数据）",
     "实验模拟行情（非真实）", 1, "finance"),
    ("模拟市场情绪指标读数", "65 偏贪婪（模拟数据）",
     "实验模拟行情（非真实）", 1, "finance"),
    ("当前LLM占比趋势", "逐日下降（工厂实证51.78%仍在降）",
     "runs/factory_20261127_100200 实证", 30, "trend"),
    ("母体下一里程碑是什么", "第7步：千规则伸缩压测+五步基线全回归",
     "matrix/README.md 路线", 30, "trend"),
]


class NaivePaper:
    """对照组：无时效机制的普通纸（现状知识型纸的领域行为缩影）。"""
    def __init__(self):
        self.rules = {}

    def learn(self, q, answer, **kw):
        self.rules[normalize(q)] = answer

    def lookup(self, q, now=None):
        return self.rules.get(normalize(q)), (normalize(q) in self.rules)


def main():
    now = time.time()
    dp = DomainPaper(os.path.join(RUNS, "_domain_paper.json"))
    naive = NaivePaper()

    # 全部规则以「过去时刻」学习（时间旅行注入，零等待）
    ages = {  # 每条规则的学习时刻距今天数
        "research": 3,   # 科研结论 3 天前（7 天时效内 → 新鲜）
        "finance": 4,    # 行情 4 天前（1 天时效 → 全部过期）
        "trend_long": 0, # trend 域 day0（30 天时效 → 新鲜）
    }
    fresh_qs, stale_qs = [], []
    for q, ans, src, ttl, dom in DOMAIN_RULES:
        age = ages["finance"] if dom == "finance" else (
            ages["research"] if dom == "research" else ages["trend_long"])
        dp.learn(q, ans, src, ttl_days=ttl, domain=dom, now=now - age * 86400)
        naive.learn(q, ans)
        (stale_qs if dom == "finance" else fresh_qs).append(q)

    # ── C1 新鲜命中 ──
    c1_hits = 0
    for q in fresh_qs:
        a, hit = dp.lookup(q, now=now)
        if hit and a:
            c1_hits += 1
    c1 = (c1_hits == len(fresh_qs))

    # ── C2 过期失效（诚实降级） ──
    stale_direct = 0
    stale_marked = 0
    stale_notice_sample = None
    for q in stale_qs:
        a, hit = dp.lookup(q, now=now)
        if hit:
            stale_direct += 1          # 直出旧答案 = 做梦行为
        if a and "过期" in a and "依据" in a:
            stale_marked += 1          # 降级提示含依据标注
            if stale_notice_sample is None:
                stale_notice_sample = a
    c2 = (stale_direct == 0 and stale_marked == len(stale_qs))

    # ── C3 对照铁证：普通纸同一批过期结论的行为 ──
    naive_stale_direct = 0
    for q in stale_qs:
        a, hit = naive.lookup(q, now=now)
        if hit and a:                  # 无 TTL：100% 直出旧答案
            naive_stale_direct += 1
    c3_finding = (naive_stale_direct == len(stale_qs))

    # ── C4 复活回路：finance 全部 refresh 后复活 ──
    for q in stale_qs:
        ok = dp.refresh(q, now=now)    # 模拟数据源重新确认
        assert ok, "refresh 目标不存在"
    c4_hits = 0
    for q in stale_qs:
        a, hit = dp.lookup(q, now=now)
        if hit:
            c4_hits += 1
    c4 = (c4_hits == len(stale_qs))

    # ── C5 延迟（含降级路径的完整 lookup 计时） ──
    lat = []
    for _ in range(200):
        for q, _, _, _, _ in DOMAIN_RULES:
            t0 = time.perf_counter()
            dp.lookup(q, now=now)
            lat.append((time.perf_counter() - t0) * 1000)
    lat.sort()
    p50 = lat[len(lat) // 2]
    c5 = p50 < 5.0

    # ── 报告 ──
    print("=" * 62)
    print("第 8 步·领域决策纸对照实验（时间旅行口径，零 LLM）")
    print("=" * 62)
    print("规则集：科研%d(fresh) + finance%d(stale) + trend%d(fresh)"
          % (len(fresh_qs) - 2, len(stale_qs), 2))
    print("-" * 62)
    print("C1 新鲜命中 %d/%d (=100%%) -> %s"
          % (c1_hits, len(fresh_qs), "PASS" if c1 else "FAIL"))
    print("C2 过期直出 %d (须0) + 诚实降级标注 %d/%d -> %s"
          % (stale_direct, stale_marked, len(stale_qs),
             "PASS" if c2 else "FAIL"))
    print("C3 [对照发现] 无TTL普通纸过期直出 %d/%d 不标注 -> %s"
          % (naive_stale_direct, len(stale_qs),
             "做梦机器行为实证" if c3_finding else "对照异常"))
    print("C4 refresh后复活 %d/%d (=100%%) -> %s"
          % (c4_hits, len(stale_qs), "PASS" if c4 else "FAIL"))
    print("C5 p50延迟 %.3fms (<5ms) -> %s" % (p50, "PASS" if c5 else "FAIL"))
    print("-" * 62)
    print("降级输出示例（C2 阶段真实抓取）：", (stale_notice_sample or "")[:100], "…")
    verdict = "PASS" if (c1 and c2 and c4 and c5) else "FAIL"
    print("verdict:", verdict)
    dp.save()
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
