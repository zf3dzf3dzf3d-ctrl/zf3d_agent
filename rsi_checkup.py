# -*- coding: utf-8 -*-
"""RSI 体检官 P1a：扫日志报错 Top10 + 免疫卡-001 双副本漂移核查"""
import json, os, glob, hashlib, datetime

from util_log import get_logger

log = get_logger('rsi_checkup')
ROOT = os.path.dirname(os.path.abspath(__file__))
LOGS = os.path.join(ROOT, "server", "logs")
MEM  = os.path.join(ROOT, "private", "记忆")
OUT  = os.path.join(MEM, "RSI", "体检")
today = datetime.date.today().isoformat()

# 1) 日志报错 Top10（tool_audit 流式读）
err_count = {}
total, bad_lines = 0, 0
for jf in glob.glob(os.path.join(LOGS, "tool_audit-*.jsonl")):
    with open(jf, encoding="utf-8", errors="replace") as f:
        for line in f:
            total += 1
            try:
                o = json.loads(line)
            except Exception:
                bad_lines += 1
                continue
            if not o.get("ok", True):
                t = o.get("tool", "?")
                err_count[t] = err_count.get(t, 0) + 1
top10 = sorted(err_count.items(), key=lambda x: -x[1])[:10]

# 2) 免疫卡-001 双副本漂移核查
card_report = {}
for p in glob.glob(os.path.join(MEM, "**", "*免疫卡*"), recursive=True) + \
         glob.glob(os.path.join(ROOT, "public", "**", "*免疫卡*"), recursive=True):
    if os.path.isfile(p):
        h = hashlib.md5(open(p, "rb").read()).hexdigest()
        card_report.setdefault("paths", []).append({"path": os.path.relpath(p, ROOT), "md5": h, "size": os.path.getsize(p)})
if "paths" in card_report:
    hashes = {x["md5"] for x in card_report["paths"]}
    card_report["status"] = "DRIFT" if len(hashes) > 1 else "OK"

report = {
    "date": today,
    "log_lines_total": total,
    "log_unparsable": bad_lines,
    "err_top10": top10,
    "immunecard_001": card_report,
    "verdict": "ATTENTION" if card_report.get("status") != "OK" else "HEALTHY",
}
os.makedirs(OUT, exist_ok=True)
outp = os.path.join(OUT, f"体检报告-{today}.json")
with open(outp, "w", encoding="utf-8") as f:
    json.dump(report, f, ensure_ascii=False, indent=2)
log.info(json.dumps(report, ensure_ascii=False))
log.info('%s %s', "SAVED:", os.path.relpath(outp, ROOT))
