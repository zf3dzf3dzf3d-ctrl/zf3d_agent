# -*- coding: utf-8 -*-
"""test_watchdog_bridge.py —— 第9步闭环接线 e2e 测试（charlie 2026-11-27）。

测三件事：
  A. matrix_bridge：门控流接手 / 隐私业务拒绝 / 熔断→降级 realtime / 恢复半开
  B. watchdog.check_round：worker 死→复活 / 纸损坏→底片回放修复 / skill/law 损坏→隔离
  C. 全程 patch 到临时沙箱，绝不触碰真实 runs/closedloop（alpha e2e 可能正在跑）

跑法：6.1.0 python test_watchdog_bridge.py  （在 matrix 目录）
"""
import json
import os
import sys
import tempfile
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROUTES_DIR = r"E:\朱峰智能体无限\朱峰社区智能体无限_6.1.0\server\routes"
sys.path.insert(0, ROUTES_DIR)

TMP = tempfile.mkdtemp(prefix="wd_bridge_test_")
CL_DIR = os.path.join(TMP, "closedloop")
os.makedirs(CL_DIR, exist_ok=True)

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name +
          (("  | " + str(detail)[:160]) if detail else ""))


# ============================================================
print("== 准备：patch autopilot_loop 到临时沙箱 ==")
import autopilot_loop as al
al.RUN_DIR = CL_DIR
al.PAPER_PATH = os.path.join(CL_DIR, "paper.json")
al.SKILL_PATH = os.path.join(CL_DIR, "skills.json")
al.LAW_PATH = os.path.join(CL_DIR, "law.json")
al.LEDGER_PATH = os.path.join(CL_DIR, "ifes.jsonl")
al.LOG_PATH = os.path.join(CL_DIR, "loop_log.jsonl")

print("== 准备：patch watchdog 到同一临时沙箱 ==")
import watchdog as wd
wd.PAPER_PATH = al.PAPER_PATH
wd.SKILL_PATH = al.SKILL_PATH
wd.LAW_PATH = al.LAW_PATH
wd.LEDGER_PATH = al.LEDGER_PATH
wd.RUN_DIR = os.path.join(TMP, "watchdog")
wd.HEARTBEAT_PATH = os.path.join(wd.RUN_DIR, "heartbeat.jsonl")
wd.HEARTBEAT_JSON = os.path.join(wd.RUN_DIR, "heartbeat.json")

print("== 准备：import bridge（其内部 sys.path 已含 matrix 目录）==")
import matrix_bridge as mb

# ============================================================
print("\n== A1: bridge 门控流接手（真实入队，QA 对配对）==")
mb._stats.clear() if False else None
sid = "t-session-1"
ok_u = mb.paired_submit(sid, "user", "什么是纸系统？")
ok_a = mb.paired_submit(sid, "assistant", "纸系统是以文本文件保存规则的母体结构。")
st = mb.stats()
check("A1-user入队", ok_u is True, st)
check("A1-assistant配对入队", ok_a is True, st)
check("A1-gated计数", st.get("enqueued_gated", 0) >= 1, st)
check("A1-未降级", st.get("enqueued_fallback", 0) == 0, st)
# 队列里应有一条 QA（等 worker 消化或直接看队列深度）
qdepth = al._q.qsize()
check("A1-队列有货", qdepth >= 1, qdepth)

print("\n== A2: 隐私消息 → 门控流业务拒绝（闭环接手，不降级）==")
def wait_for(cond_fn, timeout=8.0, step=0.1):
    end = time.time() + timeout
    while time.time() < end:
        if cond_fn():
            return True
        time.sleep(step)
    return False

sid2 = "t-session-2"
mb.paired_submit(sid2, "user", "我的api_key是sk-abcdefghijklmnop1234请保存")
before_fb = mb.stats().get("enqueued_fallback", 0)
r = mb.paired_submit(sid2, "assistant", "好的我记下了sk-abcdefghijklmnop1234")
st2 = mb.stats()
check("A2-闭环接手不降级", st2.get("enqueued_fallback", 0) == before_fb, st2)
# 隐私门在 worker 线程异步执行，轮询等它消化（worker 初始化含 bank 加载）
got_priv = wait_for(lambda: al.stats().get("skipped_privacy", 0) >= 1)
check("A2-隐私被质量门拦", got_priv, al.stats())

print("\n== A3: 熔断器——门控流连续异常3次 → 熔断 → 降级 realtime ==")
# 用假 autopilot_loop 冒充爆炸源
class _Boom:
    def paired_submit(self, *a, **k):
        raise RuntimeError("boom-simulated")
_real_al = sys.modules.get("autopilot_loop")
sys.modules["autopilot_loop"] = _Boom()
mb._fuse_open = False
mb._fuse_streak = 0
mb._last_gate_errors[0] = 0
sid3 = "t-session-3"
mb.paired_submit(sid3, "user", "熔断测试问法一")
mb.paired_submit(sid3, "assistant", "熔断测试答案一")
mb.paired_submit(sid3, "user", "熔断测试问法二")
r3 = mb.paired_submit(sid3, "assistant", "熔断测试答案二")
st3 = mb.stats()
check("A3-熔断触发", st3.get("fuse_trips", 0) >= 1, st3)
check("A3-降级到realtime", st3.get("enqueued_fallback", 0) >= 1, st3)
# realtime 也在本进程 patch 过吗？realtime 用自己的 runs/realtime 目录——
# 测试里它会把 QA 写进真实 realtime 纸。为免污染，检查其 stats 而非文件。
check("A3-兜底不抛异常", r3 in (True, False), r3)
# 熔断期内继续走兜底
mb.paired_submit(sid3, "user", "熔断测试问法三")
mb.paired_submit(sid3, "assistant", "熔断测试答案三")
st3b = mb.stats()
check("A3-熔断期内仍降级", st3b.get("fuse_half_open", 0) == 0, st3b)
sys.modules["autopilot_loop"] = _real_al   # 还原

print("\n== A4: 冷却后半开重试 → 门控流恢复 ==")
time.sleep(0.1)
mb._fuse_opened_at = time.time() - mb.FUSE_COOLDOWN - 1   # 加速冷却
sid4 = "t-session-4"
mb.paired_submit(sid4, "user", "半开恢复问法")
r4 = mb.paired_submit(sid4, "assistant", "半开恢复答案")
st4 = mb.stats()
check("A4-半开重试发生", st4.get("fuse_half_open", 0) >= 1, st4)
check("A4-恢复门控流", st4.get("enqueued_gated", 0) > st3b.get("enqueued_gated", 0), st4)

print("\n== A5: bridge 桥账目落档 ==")
blog = os.path.join(r"E:\朱峰智能体无限\朱峰智能体无限_6.2.0\matrix",
                    "runs", "bridge", "bridge_log.jsonl")
# bridge 的 RUN_DIR 指向 6.2.0/matrix（bridge 文件在 6.1.0 routes，其相对路径
# 解析基于自身文件位置：routes/../.. = 6.1.0 根，再 /matrix —— 即 6.1.0/matrix！）
print("  (bridge 实际 RUN_DIR =", mb.RUN_DIR, ")")
check("A5-bridge账目文件存在", os.path.exists(mb.LOG_PATH), mb.LOG_PATH)

# ============================================================
print("\n== B1: watchdog 单轮巡检（空沙箱：全绿无动作）==")
r1 = wd.check_round()
check("B1-巡检完成无异常", r1["worker_alive"] in (True, False, "closedloop_missing"), r1)
check("B1-空纸不误报", r1["paper_ok"] is True, r1)

print("\n== B2: worker 死→看门狗复活 ==")
# 先让 worker 真实启动过一次（消化 A1 的队列）
al.flush()
t = getattr(al, "_thread", None)
al.stop(timeout=8.0)          # 停机哨兵：排空+落盘+退出
check("B2-stop后线程已死", getattr(al, "_thread", None) is None or
      not al._thread.is_alive() if al._thread else True, "stopped")
# 模拟"死了但引用还在"（真实场景：线程崩了 _thread 残留死对象）
dead = threading.Thread(target=lambda: None)
dead.start(); dead.join()
al._thread = dead             # 死对象残留
r2 = wd.check_round()
check("B2-看门狗检出死亡", r2["worker_alive"] is False, r2)
check("B2-复活成功", r2["worker_revived"] is True, r2)
t2 = getattr(al, "_thread", None)
check("B2-新线程活着", t2 is not None and t2.is_alive(), t2)

print("\n== B3: 纸损坏→底片回放修复 ==")
# 先造健康底片：两 learn 事件 + 一 revoke 事件（R4 语义验证）
al.stop(timeout=8.0)
from paper import Paper
p0 = Paper(al.PAPER_PATH, ledger=al.LEDGER_PATH)   # eager：learn 即写底片
p0.learn("纸系统的介质是什么", "纯文本文件 paper.json/skills.json/law.json", source="factory")
p0.learn("看门狗测试问法", "看门狗测试答案（底片回放应找回我）", source="factory")
p0.revoke(p0._key("看门狗测试问法"), reason="test-r4", by="charlie")
p0._close_ledger()
n_rules_before = len(p0.rules)
# 现在把纸损坏（半截 JSON）
with open(al.PAPER_PATH, "w", encoding="utf-8") as f:
    f.write('{"rules": {"half": "tru')     # 截断
r3 = wd.check_round()
check("B3-检出纸损坏", r3["paper_ok"] is False, r3)
check("B3-底片回放修复", r3["paper_repaired"] is True, r3)
p1 = Paper(al.PAPER_PATH)      # 重开应能解析且规则找回
check("B3-规则数找回", len(p1.rules) == n_rules_before,
      (len(p1.rules), n_rules_before))
check("B3-R4语义:revoke保留", "revoked" in p1.rules.get(p1._key("看门狗测试问法"), {}), "r4")
check("B3-R4语义:正常规则在", p1.rules.get(p1._key("纸系统的介质是什么")) is not None, "r4b")

print("\n== B4: skills/law 损坏→隔离（不误伤健康文件）==")
with open(al.SKILL_PATH, "w", encoding="utf-8") as f:
    f.write("not-json{{{")
with open(al.LAW_PATH, "w", encoding="utf-8") as f:
    f.write('{"pending": [], "judgments": {}}')   # 健康 law
r4 = wd.check_round()
check("B4-坏skills被隔离", r4["quarantined"] >= 1, r4)
corrupts = [n for n in os.listdir(CL_DIR) if ".corrupt." in n]
check("B4-隔离文件留证", any("skills.json.corrupt" in n for n in corrupts), corrupts)
check("B4-健康law不误伤", not any("law.json.corrupt" in n for n in corrupts), corrupts)

print("\n== B5: 心跳账目 ==")
check("B5-heartbeat.jsonl存在", os.path.exists(wd.HEARTBEAT_PATH), wd.HEARTBEAT_PATH)
with open(wd.HEARTBEAT_PATH, "r", encoding="utf-8") as f:
    lines = [json.loads(x) for x in f if x.strip()]
check("B5-心跳含关键事件",
      any(l["event"] == "worker_revive" for l in lines) and
      any(l["event"] == "paper_repair" for l in lines), len(lines))

print("\n== C: 清理（停 worker，删临时沙箱）==")
al.stop(timeout=8.0)
try:
    import shutil
    shutil.rmtree(TMP, ignore_errors=True)
except Exception:
    pass

print("\n" + "=" * 50)
print("PASS=%d  FAIL=%d" % (len(PASS), len(FAIL)))
if FAIL:
    print("失败项:", FAIL)
    sys.exit(1)
print("ALL_PASS")
