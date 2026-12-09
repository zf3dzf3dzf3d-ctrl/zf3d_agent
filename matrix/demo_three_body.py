# -*- coding: utf-8 -*-
"""三体问题实战演示：母体编程域闭环（切片2 code_fix_loop）。

剧情（用户点播：三体）：
  R1 母体接到任务「计算三体系统引力演化」→ 纸上没有 → 升级 LLM（注入式模拟）
     → LLM 教了 RK4 数值积分 → verify_code 执行验证（拉格朗日等边解一圈回原位）
     → 上纸 + 底片留证
  R2 同任务再问 → 纸命中，0 LLM、微秒级（llm_spy 计数=1 证明只教过一次）
  R3 变体说法 + kw_index → 变体命中（技能层泛化）
  R4 幻觉插曲：LLM 犯懒给欧拉积分"快速版" → 执行验证拦截（拉格朗日测试跑不准）
     → 纸保持纯净、底片留证（拦了什么可审计）
  终 真算：把纸上代码 exec 出来真跑三体一圈 → 输出终点 + 能量漂移
     → 底片回放 + 账本

物理锚点：三体拉格朗日等边解——三等质量星位于边长 √3 的等边三角形顶点
（外接圆半径 1），初速度按刚体旋转配置 v = ω·(-y, x)。向心加速度 ω²·r
= 引力合力 1/√3（G=1, r=1）→ ω = 3^(-1/4) ≈ 0.75984，周期
T = 2π/ω = 2π·3^(1/4) ≈ 8.26914。跑满一圈必然回到初始位形（解析保证），
故期望值来自理论而非"跑一遍抄答案"。量化精度 1e-4 单位。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ifes import IFES
from code_paper import CodePaper
from code_fix_loop import repair

# ---------- LLM 教的教材实现（RK4） ----------
CODE_RK4 = '''
def func(bodies, dt, steps):
    # 三体引力数值模拟（RK4）。bodies: [[m, x, y, vx, vy], ...]
    # 返回各星最终状态 [[x*1e4, y*1e4, vx*1e4, vy*1e4]]（量化取整）
    G = 1.0
    n = len(bodies)
    mass = [float(b[0]) for b in bodies]
    pos = [[float(b[1]), float(b[2])] for b in bodies]
    vel = [[float(b[3]), float(b[4])] for b in bodies]

    def acc(p):
        a = [[0.0, 0.0] for _ in range(n)]
        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                dx = p[j][0] - p[i][0]
                dy = p[j][1] - p[i][1]
                r2 = dx * dx + dy * dy + 1e-12
                f = G * mass[j] / (r2 * r2 ** 0.5)
                a[i][0] += f * dx
                a[i][1] += f * dy
        return a

    for _ in range(steps):
        a1 = acc(pos)
        p2 = [[pos[i][0] + vel[i][0] * dt / 2, pos[i][1] + vel[i][1] * dt / 2] for i in range(n)]
        v2 = [[vel[i][0] + a1[i][0] * dt / 2, vel[i][1] + a1[i][1] * dt / 2] for i in range(n)]
        a2 = acc(p2)
        p3 = [[pos[i][0] + v2[i][0] * dt / 2, pos[i][1] + v2[i][1] * dt / 2] for i in range(n)]
        v3 = [[vel[i][0] + a2[i][0] * dt / 2, vel[i][1] + a2[i][1] * dt / 2] for i in range(n)]
        a3 = acc(p3)
        p4 = [[pos[i][0] + v3[i][0] * dt, pos[i][1] + v3[i][1] * dt] for i in range(n)]
        v4 = [[vel[i][0] + a3[i][0] * dt, vel[i][1] + a3[i][1] * dt] for i in range(n)]
        a4 = acc(p4)
        for i in range(n):
            pos[i][0] += (vel[i][0] + 2 * v2[i][0] + 2 * v3[i][0] + v4[i][0]) * dt / 6
            pos[i][1] += (vel[i][1] + 2 * v2[i][1] + 2 * v3[i][1] + v4[i][1]) * dt / 6
            vel[i][0] += (a1[i][0] + 2 * a2[i][0] + 2 * a3[i][0] + a4[i][0]) * dt / 6
            vel[i][1] += (a1[i][1] + 2 * a2[i][1] + 2 * a3[i][1] + a4[i][1]) * dt / 6
    return [[int(round(pos[i][0] * 1e4)), int(round(pos[i][1] * 1e4)),
             int(round(vel[i][0] * 1e4)), int(round(vel[i][1] * 1e4))] for i in range(n)]
'''

# ---------- 幻觉版（LLM 犯懒给的欧拉积分"快速版"） ----------
CODE_EULER = '''
def func(bodies, dt, steps):
    G = 1.0
    n = len(bodies)
    mass = [float(b[0]) for b in bodies]
    pos = [[float(b[1]), float(b[2])] for b in bodies]
    vel = [[float(b[3]), float(b[4])] for b in bodies]
    for _ in range(steps):
        a = [[0.0, 0.0] for _ in range(n)]
        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                dx = pos[j][0] - pos[i][0]
                dy = pos[j][1] - pos[i][1]
                r2 = dx * dx + dy * dy + 1e-12
                f = G * mass[j] / (r2 * r2 ** 0.5)
                a[i][0] += f * dx
                a[i][1] += f * dy
        for i in range(n):
            pos[i][0] += vel[i][0] * dt
            pos[i][1] += vel[i][1] * dt
            vel[i][0] += a[i][0] * dt
            vel[i][1] += a[i][1] * dt
    return [[int(round(pos[i][0] * 1e4)), int(round(pos[i][1] * 1e4)),
             int(round(vel[i][0] * 1e4)), int(round(vel[i][1] * 1e4))] for i in range(n)]
'''

# ---------- 拉格朗日等边解初值与理论期望 ----------
S3 = 3.0 ** 0.5
OMEGA = 3.0 ** -0.25           # ω²·r = 1/√3 (r=1) → ω = 3^(-1/4)
LAG_STEPS = 82691              # T = 2π/ω ≈ 8.26914, dt = 1e-4
LAG_EXPECT = [
    [10000, 0, 0, 7598],
    [-5000, 8660, -6580, -3799],
    [-5000, -8660, 6580, -3799],
]
LAG_BODIES = [
    [1.0, 1.0, 0.0, 0.0, OMEGA],                    # A: v=ω·(-y,x)=(0,0.7598)
    [1.0, -0.5, S3 / 2, -S3 / 2 * OMEGA, -0.5 * OMEGA],   # B: (-0.6580,-0.3799)
    [1.0, -0.5, -S3 / 2, S3 / 2 * OMEGA, -0.5 * OMEGA],   # C: (0.6580,-0.3799)
]
TESTS = [
    {"args": [[[7.0, 3.5, -2.5, 0.0, 0.0]], 0.01, 10],
     "expect": [[35000, -25000, 0, 0]]},          # 静止单星：不受力原地不动
    {"args": [LAG_BODIES, 0.0001, LAG_STEPS],
     "expect": LAG_EXPECT},                        # 拉格朗日解一圈回原位（理论锚定）
]

TASK = "计算三体系统的引力演化（给定质量/位置/速度，数值积分运动方程）"
TASK_EULER = "用欧拉法模拟三体演化（更快的粗略版本）"


def energy(bodies):
    """总机械能（动能+引力势能），用于守恒检查。bodies: [m,x,y,vx,vy]"""
    G, E = 1.0, 0.0
    n = len(bodies)
    for i in range(n):
        m, x, y, vx, vy = bodies[i]
        E += 0.5 * m * (vx * vx + vy * vy)
        for j in range(i + 1, n):
            dx = bodies[j][1] - x
            dy = bodies[j][2] - y
            E -= G * m * bodies[j][0] / ((dx * dx + dy * dy + 1e-12) ** 0.5)
    return E


def main():
    ts = time.strftime("%Y%m%d_%H%M%S")
    run_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "runs", "demo_three_body_" + ts)
    os.makedirs(run_dir, exist_ok=True)
    ifs = IFES(os.path.join(run_dir, "ifes.jsonl"))
    cp = CodePaper(os.path.join(run_dir, "paper.json"))
    lines = []

    def out(s=""):
        lines.append(s)
        print(s)

    out("=" * 64)
    out("【三体演示】母体编程域闭环（纸上记一生，再问零LLM，幻觉骗不过测试）")
    out("=" * 64)
    out("任务：「%s」" % TASK)

    # ---- R1：首问 → miss → LLM 教学 → 执行验证 → 上纸 ----
    calls = {"n": 0}

    def llm_teacher(query, context=None):
        calls["n"] += 1
        time.sleep(0.04)  # 模拟真实 LLM 延迟
        return (CODE_RK4, TESTS)

    t0 = time.perf_counter()
    r1 = repair(cp, TASK, llm_fn=llm_teacher, ifs=ifs)
    dt1 = (time.perf_counter() - t0) * 1000
    out("")
    out("【第1问】纸上没有 → 升级 LLM（第 %d 次调用）" % calls["n"])
    out("  LLM 教了：RK4 四阶龙格-库塔积分（耗时 %.0f ms）" % dt1)
    out("  执行验证：ok=%s（拉格朗日等边解跑一整圈，精确回原位才算过）"
        % r1["verify"]["ok"])
    out("  判定：layer=%s  上纸=%s  底片seq=%s" % (r1["layer"], r1["sinked"], r1["ev_seq"]))

    # ---- R2：同任务再问 → 纸命中，0 LLM ----
    t0 = time.perf_counter()
    r2 = repair(cp, TASK, llm_fn=llm_teacher, ifs=ifs)
    dt2 = (time.perf_counter() - t0) * 1000
    out("")
    out("【第2问】同样任务再来一遍")
    out("  判定：layer=%s（纸命中，LLM 调用总数仍=%d，耗时 %.4f ms）"
        % (r2["layer"], calls["n"], dt2))
    out("  —— LLM 教一次，纸上记一生。第一次 %.0fms，这一次 %.4fms，快 %d 倍"
        % (dt1, dt2, max(1, int(dt1 / max(dt2, 1e-9)))))

    # ---- R3：变体说法 → 关键词泛化命中 ----
    kw = {"三体": CodePaper.sig_of(TASK)}
    r3 = repair(cp, "帮我算一下三体问题星体轨道演化", llm_fn=llm_teacher,
                ifs=ifs, kw_index=kw)
    out("")
    out("【第3问】换了个说法：「帮我算一下三体问题星体轨道演化」")
    out("  判定：layer=%s  变体命中=%s（关键词泛化，仍 0 LLM）"
        % (r3["layer"], r3["variant"]))

    # ---- R4：幻觉插曲 → 执行验证拦截 ----
    def llm_lazy(query, context=None):
        calls["n"] += 1
        time.sleep(0.03)
        return (CODE_EULER, TESTS)  # 犯懒：拿欧拉积分冒充

    r4 = repair(cp, TASK_EULER, llm_fn=llm_lazy, ifs=ifs)
    out("")
    out("【第4问】新任务：「%s」" % TASK_EULER)
    out("  LLM 犯懒给了欧拉积分冒充（第 %d 次调用）" % calls["n"])
    out("  执行验证：ok=%s err=%s" % (r4["verify"]["ok"], r4["verify"]["err"]))
    out("  判定：layer=%s  上纸=%s  底片seq=%s  → 幻觉被拦截，纸保持纯净，"
        "证据已留底片可审计" % (r4["layer"], r4["sinked"], r4["ev_seq"]))

    # ---- 终：把纸上代码真跑一遍三体 ----
    out("")
    out("【真算】把纸上存的代码取出来，真跑三体拉格朗日解一圈：")
    rule_main = cp.rules.get(CodePaper.sig_of(TASK))
    if rule_main is None:
        out("  ✗ 纸上没有主任务规则（RK4 未过验证，见上方明细），无法真算")
        with open(os.path.join(run_dir, "report.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines))
        return 1
    ns = {}
    exec(compile(rule_main["code"], "<paper>", "exec"), ns)
    t0 = time.perf_counter()
    res = ns["func"](LAG_BODIES, 0.0001, LAG_STEPS)
    phys_ms = (time.perf_counter() - t0) * 1000
    e0 = energy(LAG_BODIES)
    end_bodies = [[1.0, res[i][0] / 1e4, res[i][1] / 1e4,
                   res[i][2] / 1e4, res[i][3] / 1e4] for i in range(3)]
    e1 = energy(end_bodies)
    drift = abs(e1 - e0) / abs(e0) * 100
    for name, got, exp in zip("ABC", res, LAG_EXPECT):
        ok = got == exp
        out("  星%s 终点=%s  理论=%s  %s" % (name, got, exp, "✓精确回位" if ok else "✗"))
    out("  物理校验：总能量漂移 %.2e%%（哈密顿系统，RK4 守恒极好）" % drift)
    out("  仿真耗时 %.0f ms / %d 步 —— 这段物理是纸上代码算的，没花一次 LLM 调用" % (phys_ms, LAG_STEPS))

    # ---- 底片回放 + 账本 ----
    out("")
    out("【底片】IFES 事件流：%s" % ifs.replay_brief())
    out("  底片账目：%s" % json.dumps(ifs.stats(), ensure_ascii=False))
    out("【纸账本】%s" % json.dumps(cp.stats, ensure_ascii=False))
    total, passed = cp.audit()
    out("【纸审计】纸上 %d 条规则，代码全部可执行 %d/%d" % (total, passed, total))
    ok_all = (r1["sinked"] and r2["layer"] == "code_paper" and calls["n"] == 2
              and r3["variant"] and not r4["sinked"] and passed == total)
    out("")
    out("=" * 64)
    out("演示结论：%s" % ("全链绿 ✓ LLM只教了1次、纸上记一生、再问微秒级命中、"
                          "幻觉被测试门禁拦下" if ok_all else "有环节未达预期，看上方明细"))
    out("=" * 64)

    with open(os.path.join(run_dir, "report.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return 0 if ok_all else 1


if __name__ == "__main__":
    code = main()
    print("EXIT_CODE=%d" % code)
    sys.exit(code)
