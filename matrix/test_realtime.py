# -*- coding: utf-8 -*-
"""端到端实测：矩阵实时沉淀桥（事件驱动，非定时器）。"""
import io, sys, os, json, shutil, time
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

ROOT = r"E:\朱峰智能体无限\朱峰智能体无限_6.2.0"
MX = os.path.join(ROOT, "matrix")
sys.path.insert(0, MX)
import realtime as rt

# 独立测试沙箱（先改常量再触发 worker）
TMP = os.path.join(ROOT, "tmp", "realtime_test_sandbox")
shutil.rmtree(TMP, ignore_errors=True)
os.makedirs(TMP, exist_ok=True)
rt.RUN_DIR = TMP
rt.PAPER_PATH = os.path.join(TMP, "paper.json")
rt.SKILL_PATH = os.path.join(TMP, "skills.json")
rt.LEDGER_PATH = os.path.join(TMP, "ifes.jsonl")
rt.LOG_PATH = os.path.join(TMP, "realtime_log.jsonl")

ok_all = True
def check(name, cond, extra=""):
    global ok_all
    print(("PASS" if cond else "FAIL"), name, extra)
    if not cond:
        ok_all = False

# 1) 正常配对：user→assistant → 实时上纸
t0 = time.time()
check("user记忆返回True", rt.paired_submit("s1", "user", "矩阵母体的保存介质是什么？"))
check("assistant配对返回True", rt.paired_submit("s1", "assistant",
      "保存介质是文本文件 paper.json 与 skills.json，原子写防截断，底片账本兜底崩溃。"))
check("flush清空队列", rt.flush(timeout=10))

import json as _json
paper = _json.load(open(rt.PAPER_PATH, encoding="utf-8"))
rules = paper.get("rules", {})
hit = [k for k in rules if "保存介质" in k]
check("纸中已有该规则", len(hit) == 1, f"paper_size={len(rules)}")
if hit:
    check("答案可回查", "文本文件" in rules[hit[0]]["answer"])
skills = _json.load(open(rt.SKILL_PATH, encoding="utf-8"))
check("技能库实体已入", (skills.get("entity_index") and len(skills["entity_index"]) >= 1),
      f"entities={len(skills.get('entity_index', {}))}")

# 2) 同问法再来一次 → updated（幂等覆盖）
rt.paired_submit("s4", "user", "矩阵母体的保存介质是什么？")
rt.paired_submit("s4", "assistant", "保存介质是纯文本文件（paper/skills/ifes），人类可读懂、git 可版本化。")
rt.flush(timeout=10)
st = rt.stats()
check("重复问法走updated", st["learned_updated"] >= 1, str(st["learned_updated"]))

# 3) 质量门：密钥类内容不入纸
rt.paired_submit("s2", "user", "我的 api_key = sk-abcdefghijklmnop1234 是什么")
rt.paired_submit("s2", "assistant", "好的我记下了这个密钥。")
rt.flush(timeout=10)
st = rt.stats()
check("隐私门拦截", st["skipped_privacy"] >= 1, f"skip_privacy={st['skipped_privacy']}")
paper = _json.load(open(rt.PAPER_PATH, encoding="utf-8"))
check("密钥未入纸", not any("api_key" in k for k in paper["rules"]))

# 4) 质量门：协作协议噪声问法不入纸
rt.paired_submit("s3", "user", "【协作协议】你是协作小组成员，代号 charlie")
rt.paired_submit("s3", "assistant", "收到，我是 charlie。")
rt.flush(timeout=10)
st = rt.stats()
check("噪声门拦截(经问法门通道)", st["gate_skip_question"] + st["gate_skip_noise"] >= 1,
      f"qgate={st['gate_skip_question']} noise={st['gate_skip_noise']}")

# 5) 质量门：非问法不上纸
rt.paired_submit("s5", "user", "嗯")
rt.paired_submit("s5", "assistant", "好。")
rt.flush(timeout=10)
st = rt.stats()
check("非问法门拦截", st["gate_skip_question"] >= 1, f"qgate={st['gate_skip_question']}")

# 6) 无问法直接 assistant → 静默跳过
before = rt.stats()["enqueued"]
check("孤答跳过返回False", rt.paired_submit("s6", "assistant", "没有任何问法的孤答。") is False)
check("孤答未入队", rt.stats()["enqueued"] == before)

# 7) ifes 底片 + realtime_log 存在且可解析
check("ifes底片存在", os.path.exists(rt.LEDGER_PATH) and
      os.path.getsize(rt.LEDGER_PATH) > 0)
log_lines = [json.loads(l) for l in open(rt.LOG_PATH, encoding="utf-8")]
check("realtime_log可解析且含learn", any(e["event"] == "learn" for e in log_lines),
      f"events={len(log_lines)}")

# 8) 主流程零阻塞：submit 耗时
t1 = time.time()
for i in range(200):
    rt.paired_submit(f"bench{i}", "user", f"测试问法{i}是什么？")
    rt.paired_submit(f"bench{i}", "assistant", f"测试答案{i}的内容说明，用于压测入队耗时。")
dt = (time.time() - t1) / 400 * 1000
check("400次submit均耗<1ms", dt < 1.0, f"{dt:.3f}ms/次")
rt.stop(timeout=15)
st = rt.stats()
print("STATS:", json.dumps(st, ensure_ascii=False))
learned = st["learned_added"] + st["learned_updated"]
check("压测批也有上纸", learned > 2, f"learned={learned}")

# 清理测试沙箱
shutil.rmtree(TMP, ignore_errors=True)
print("RESULT:", "ALL_PASS" if ok_all else "HAS_FAIL")
sys.exit(0 if ok_all else 1)
