# -*- coding: utf-8 -*-
"""Matrix 进化指标聚合看板（bravo·路线图16步·分工C）
数据源（全部只读）:
  matrix/runs/closedloop/loop_log.jsonl  生产闭环实时账（worker_start/learn/cycle_close）
  matrix/runs/closedloop/ifes.jsonl      进化事件流（EFS 底片）
  matrix/runs/closedloop/{paper,skills,law}.json  母体当前状态
  matrix/runs/*/report.json              历史实验里程碑账
输出:
  stdout 人话摘要 + --json <path> 结构化落盘（供 table_memory 入库 / 定时流水线复用）
  --html 画布可视化页（零依赖内联 SVG，默认 public/canvas/matrix_board.html，用户浏览器直开）
  --snapshot 把本次 KPI 追加写入 runs/closedloop/snapshots.jsonl 时序档案（母体成长史）
"""
import json, os, io, sys, time, argparse
from collections import Counter

BASE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(BASE, "runs")
CL = os.path.join(RUNS, "closedloop")


def norm_ts(t):
    """兼容毫秒误写时间戳（loop_log 中出现过 1795763450647.0）"""
    if t and t > 1e12:
        t = t / 1000.0
    return t


def fmt_t(t):
    try:
        return time.strftime("%m-%d %H:%M:%S", time.localtime(norm_ts(t)))
    except Exception:
        return "?"


def load_jsonl(p):
    out = []
    if os.path.exists(p):
        for ln in io.open(p, encoding="utf-8", errors="replace"):
            ln = ln.strip()
            if ln:
                try:
                    out.append(json.loads(ln))
                except Exception:
                    pass
    return out


def load_json(p, default=None):
    try:
        return json.load(io.open(p, encoding="utf-8"))
    except Exception:
        return default


def paper_hit_stats(learns):
    hits = [e for e in learns if e.get("hits", 0) >= 1]
    rates = [e.get("rate", 0.0) for e in learns if isinstance(e.get("rate"), (int, float))]
    return len(hits), (sum(rates) / len(rates) if rates else 0.0)


def p50(vals):
    if not vals:
        return 0.0
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def collect_closedloop():
    loop = load_jsonl(os.path.join(CL, "loop_log.jsonl"))
    learns = [e for e in loop if e.get("event") == "learn"]
    closes = [e for e in loop if e.get("event") == "cycle_close"]
    starts = sum(1 for e in loop if e.get("event") == "worker_start")
    n_learn = len(learns)
    n_hit, mean_rate = paper_hit_stats(learns)
    taught = sum(1 for e in learns if e.get("verdict") == "taught")
    g2_rb = sum(int(e.get("acct", {}).get("g2_rollback", 0)) for e in closes)
    rollbacks = []
    for e in closes:
        for rb in e.get("rollback", []) or []:
            if isinstance(rb, (list, tuple)) and rb:
                rollbacks.append({"q": str(rb[0])[:60], "why": str(rb[1])[:80] if len(rb) > 1 else ""})
    hook_us = [e.get("hook_us") for e in learns if isinstance(e.get("hook_us"), (int, float))]
    trend = []
    for e in closes:
        a = e.get("acct", {})
        trend.append({
            "time": fmt_t(e.get("ts")),
            "paper_size": a.get("paper_size"),
            "skill_size": a.get("skill_size"),
            "regress_rate_mean": a.get("regress_rate_mean"),
            "g2_rollback": a.get("g2_rollback", 0),
            "fed": a.get("fed", 0),
        })
    latest = closes[-1].get("acct", {}) if closes else {}
    recent = [{"time": fmt_t(e.get("ts")), "event": e.get("event"),
               "brief": (e.get("q") or json.dumps(e.get("acct", {}), ensure_ascii=False))[:60]}
              for e in loop[-10:]]
    return {
        "worker_starts": starts, "learn_total": n_learn, "taught": taught,
        "paper_hits": n_hit, "paper_hit_rate_mean": round(mean_rate, 4),
        "g2_rollbacks": g2_rb, "rollback_samples": rollbacks[:5],
        "hook_p50_us": round(p50(hook_us), 1),
        "latest_paper_size": latest.get("paper_size"), "latest_skill_size": latest.get("skill_size"),
        "latest_regress_rate_mean": latest.get("regress_rate_mean"),
        "cycle_trend": trend, "recent_events": recent,
    }


def collect_ifes(limit=20):
    evs = load_jsonl(os.path.join(CL, "ifes.jsonl"))
    cnt = Counter(e.get("type", "?") for e in evs)
    recent = [{"time": fmt_t(e.get("ts")), "type": e.get("type"),
               "q": str((e.get("data") or {}).get("q", ""))[:50],
               "source": (e.get("data") or {}).get("source", "")}
              for e in evs[-limit:]]
    return {"total": len(evs), "by_type": dict(cnt), "recent": recent}


# 【修复 2026-12-05】各账本文件有意义的计数字段优先级。原来只认 list 类型的
# items/entries/rules/table，而真身里 rules/entity_index/judgments 都是 dict，
# 全部落到 len(顶层dict)=2——看板"纸2条/技能2/法则2"即此案。
_STATE_COUNT_KEYS = {
    "paper.json": ("paper", ("rules",)),
    "skills.json": ("skills", ("entity_index", "skills")),
    "law.json": ("law", ("judgments", "pending")),
}


def collect_state():
    st = {}
    for name, (key, prefs) in _STATE_COUNT_KEYS.items():
        d = load_json(os.path.join(CL, name))
        if isinstance(d, dict):
            for k in prefs:
                v = d.get(k)
                if isinstance(v, (list, dict)):
                    st[key] = len(v)
                    break
            else:
                st[key] = len(d)
    qb = load_json(os.path.join(BASE, "qa_bank.json"), {})
    st["qa_bank"] = len(qb.get("items", [])) if isinstance(qb, dict) else 0
    return st


SHADOW_LEDGER = os.path.join(RUNS, "answer_shadow", "shadow_ledger.jsonl")


def collect_shadow():
    """影子查纸账（answer_bridge 第17步·只记账不替答）：统计 will_hit 分布。

    【修复 2026-12-05 新增】原来看板"纸命中"读 loop_log 里 learn 事件学习时刻
    的 hits 字段（必然为 0），真实命中数据在 paper.json stats 与本影子账里。
    """
    recs = load_jsonl(SHADOW_LEDGER)
    by_layer = {}
    will = 0
    for r in recs:
        layer = r.get("layer")
        if layer:
            by_layer[layer] = by_layer.get(layer, 0) + 1
        if r.get("will_hit"):
            will += 1
    n = len(recs)
    return {"queries": n, "will_hit": will,
            "hit_rate": round(will / n, 4) if n else 0.0,
            "by_layer": by_layer,
            "last_query": fmt_t(recs[-1].get("ts")) if recs else ""}


KEY_HINTS = ("hit", "rate", "offload", "verdict", "pass", "ok", "correct", "escape",
             "net", "p50", "regress", "escape_rate", "llm", "paper", "seed", "s11", "s22", "s33")


def flatten(o, prefix=""):
    out = []
    if isinstance(o, dict):
        for k, v in o.items():
            out.extend(flatten(v, prefix + str(k) + "."))
    elif isinstance(o, list):
        for i, v in enumerate(o[:6]):
            out.extend(flatten(v, prefix + str(i) + "."))
    else:
        out.append((prefix.rstrip("."), o))
    return out


def summarize_report(rp):
    pairs = flatten(rp)
    keys, verdict = {}, None
    for k, v in pairs:
        kl = k.lower()
        if isinstance(v, bool):
            keys[k] = v
        elif isinstance(v, (int, float)):
            if any(h in kl for h in KEY_HINTS):
                keys[k] = v
        elif isinstance(v, str) and len(v) <= 60:
            if "verdict" in kl or ("pass" in kl and "pass" in v.lower()):
                verdict = v if verdict is None else verdict
    if verdict is None:
        vp = [v for k, v in pairs if isinstance(v, str) and v.upper() in ("PASS", "FAIL")]
        verdict = vp[0] if vp else ""
    return verdict, dict(list(keys.items())[:8])


def collect_experiments():
    groups = {}
    for name in sorted(os.listdir(RUNS)):
        p = os.path.join(RUNS, name)
        if not os.path.isdir(p) or name == "closedloop":
            continue
        rp = os.path.join(p, "report.json")
        if not os.path.exists(rp):
            continue
        grp = name.split("_")[0]
        mtime = os.path.getmtime(rp)
        verdict, keys = summarize_report(load_json(rp, {}))
        if grp not in groups or mtime > groups[grp]["mtime"]:
            groups[grp] = {"run": name, "mtime": mtime,
                           "time": time.strftime("%m-%d %H:%M", time.localtime(mtime)),
                           "verdict": verdict, "metrics": keys}
    return [dict(v, group=g) for g, v in sorted(groups.items())]


# ---------- 画布可视化（零依赖内联 SVG）+ KPI 时序快照 ----------

_C = {"paper": "#4fc3f7", "skill": "#ffd54f", "regress": "#ef5350",
      "grid": "#1e2a3a", "fg": "#c9d6e3"}


def _esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _polyline(vals, w, h, pad, vmax, color):
    pts = [v if isinstance(v, (int, float)) else 0 for v in vals]
    n = len(pts)
    vmax = vmax if vmax > 0 else 1
    if n == 0:
        return ""
    if n == 1:
        x, y = pad + w / 2.0, pad + h - pts[0] / vmax * h
        return '<circle cx="%.1f" cy="%.1f" r="4" fill="%s"><title>%s</title></circle>' % (x, y, color, pts[0])
    step = w / (n - 1)
    segs, dots = [], []
    for i, v in enumerate(pts):
        x, y = pad + i * step, pad + h - (v / vmax) * h
        segs.append("%.1f,%.1f" % (x, y))
        dots.append('<circle cx="%.1f" cy="%.1f" r="3" fill="%s"><title>%s</title></circle>' % (x, y, color, v))
    return '<polyline points="%s" fill="none" stroke="%s" stroke-width="2"/>%s' % (
        " ".join(segs), color, "".join(dots))


def _svg_chart(series, labels, title, h=220):
    """series=[(名称,[值],颜色)]，labels=x轴逐点标签；峰值统一刻度。"""
    w, pad = 860, 40
    n = max([len(s[1]) for s in series] + [0])
    vmax = max([v for _, vs, _ in series for v in vs if isinstance(v, (int, float))] + [1])
    parts = ['<svg viewBox="0 0 %d %d" style="width:100%%;background:#0d141d;border:1px solid %s;border-radius:8px">'
             % (w + pad * 2, h + 90, _C["grid"])]
    parts.append('<text x="%d" y="22" fill="%s" font-size="14">%s（刻度上限 %.4g）</text>'
                 % (pad, _C["fg"], _esc(title), vmax))
    for gy in range(5):
        y = 40 + gy * h / 4.0
        parts.append('<line x1="%d" y1="%.0f" x2="%d" y2="%.0f" stroke="%s" stroke-width="1"/>'
                     % (pad, y, pad + w, y, _C["grid"]))
    for _, vs, color in series:
        parts.append(_polyline(vs, w, h, 40, vmax, color))
    step = w / (n - 1) if n > 1 else 0
    for i, lb in enumerate(labels[:n]):
        parts.append('<text x="%.1f" y="%d" fill="#6b7a8d" font-size="10" text-anchor="middle">%s</text>'
                     % (pad + i * step, h + 52, _esc(lb)))
    legend = " · ".join('■%s %s' % (color, _esc(nm)) for nm, _, color in series)
    parts.append('<text x="%d" y="%d" font-size="12" fill="#8fb4d9">%s</text>' % (pad, h + 78, legend))
    parts.append("</svg>")
    return "".join(parts)


def snapshot_row(board):
    """单行 KPI 时序记录：母体成长史的一个采样点。"""
    cl, st = board["closedloop"], board["state"]
    trend = cl["cycle_trend"]
    last = trend[-1] if trend else {}
    return {"ts": board["generated_at"],
            "paper_rules": st.get("paper"), "skills": st.get("skills"), "law": st.get("law"),
            "learn_total": cl["learn_total"], "taught": cl["taught"],
            "paper_hits": cl["paper_hits"], "paper_hit_rate_mean": cl["paper_hit_rate_mean"],
            "g2_rollbacks": cl["g2_rollbacks"], "hook_p50_us": cl["hook_p50_us"],
            "worker_starts": cl["worker_starts"],
            "latest_regress_rate_mean": last.get("regress_rate_mean")}


HTML_PAGE = """<!DOCTYPE html>
<html lang="zh">
<head><meta charset="utf-8"><title>Matrix 母体进化看板</title>
<style>
body{background:#0a1018;color:#c9d6e3;font-family:Consolas,'Microsoft YaHei',monospace;margin:24px;}
h1{font-size:20px;margin:0 0 4px;} .sub{color:#6b7a8d;font-size:12px;margin-bottom:18px;}
.cards{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:18px;}
.card{background:#101a26;border:1px solid #1e2a3a;border-radius:8px;padding:10px 16px;min-width:110px;}
.card b{display:block;color:#6b7a8d;font-size:11px;font-weight:normal;}
.card span{font-size:22px;color:#4fc3f7;}
h2{font-size:14px;margin:22px 0 8px;color:#8fb4d9;}
table{border-collapse:collapse;width:100%%;font-size:12px;}
td,th{border:1px solid #1e2a3a;padding:4px 8px;text-align:left;}
td.ok{color:#7dcf7d;} td.na{color:#6b7a8d;}
code{color:#9fb8d0;font-size:11px;}
ul{list-style:none;padding:0;font-size:12px;} li{padding:2px 0;border-bottom:1px dashed #16202c;}
li i{color:#6b7a8d;font-style:normal;margin-right:8px;} li em{color:#8fb4d9;font-style:normal;} li span{color:#4a5a6d;margin-left:8px;}
.empty{color:#6b7a8d;}
</style></head>
<body>
<h1>🧠 Matrix 母体进化看板</h1>
<div class="sub">生成于 %(generated_at)s · 当前纸 %(paper)s 条 / 技能 %(skills)s 条 / 法则 %(law)s 条 / 题库 %(qa)s 题 · 数据源 matrix/runs/closedloop（只读）</div>
<div class="cards">%(cards)s</div>
<h2>📈 纸与技能库生长曲线</h2>%(ch1)s
<h2>📉 G2 回归率走势</h2>%(ch2)s
<h2>🧪 实验里程碑（每类最新）</h2>
<table><tr><th>类别</th><th>时间</th><th>run</th><th>verdict</th><th>关键指标</th></tr>%(exp_rows)s</table>
<h2>🫀 生产闭环最近事件</h2><ul>%(ev_rows)s</ul>
<h2>🎞 纸账本流（paper_learn/revoke/restore 最近 8 条）</h2><ul>%(ifes_rows)s</ul>
</body></html>"""


def render_html(board):
    cl, st, ifx = board["closedloop"], board["state"], board["ifes"]
    sh = board.get("shadow", {})
    trend = cl["cycle_trend"]
    labels = [t["time"][6:] for t in trend]
    # 【修复 2026-12-05】"纸命中"改用影子查纸真值（原 read learn 时刻 hits 恒 0）；
    # G2 回滚保留展示，但注明含历史误判（2026-12-05 冤案已平反）
    kpi = [("喂食学习", cl["learn_total"]), ("taught 教学", cl["taught"]),
           ("影子查询", sh.get("queries", 0)),
           ("影子will_hit %", round(100 * sh.get("hit_rate", 0.0), 1)),
           ("纸命中(影子层分布)", (sh.get("by_layer") or {}).get("paper", 0)),
           ("G2 回滚(含冤案)", cl["g2_rollbacks"]), ("钩子p50 μs", cl["hook_p50_us"]),
           ("worker 启动", cl["worker_starts"])]
    cards = "".join('<div class="card"><b>%s</b><span>%s</span></div>' % (k, _esc(v)) for k, v in kpi)
    if trend:
        ch1 = _svg_chart([("纸规则", [t["paper_size"] or 0 for t in trend], _C["paper"]),
                          ("技能", [t["skill_size"] or 0 for t in trend], _C["skill"])],
                         labels, "纸与技能库生长曲线（收口点）")
        ch2 = _svg_chart([("G2回归率", [t["regress_rate_mean"] if isinstance(t["regress_rate_mean"], (int, float)) else 0 for t in trend], _C["regress"])],
                         labels, "G2 回归率（接近1=学的新规则没打坏旧能力）")
    else:
        ch1 = ch2 = '<p class="empty">暂无收口点，等待生产闭环喂食</p>'
    exp_rows = "".join(
        '<tr><td>%s</td><td>%s</td><td>%s</td><td class="%s">%s</td><td><code>%s</code></td></tr>' % (
            _esc(x["group"]), x["time"], _esc(x["run"]),
            "ok" if str(x["verdict"]).upper().startswith("PASS") else "na",
            _esc(str(x["verdict"])[:10] or "-"),
            _esc(json.dumps(x["metrics"], ensure_ascii=False)[:100]))
        for x in board["experiments"])
    ev_rows = "".join('<li><i>%s</i> %s <em>%s</em></li>' % (e["time"], _esc(e["event"]), _esc(e["brief"]))
                      for e in cl["recent_events"])
    ifes_rows = "".join('<li><i>%s</i> %s <em>%s</em> <span>%s</span></li>'
                        % (e["time"], e["type"], _esc(e["q"]), _esc(e["source"]))
                        for e in ifx["recent"][-8:])
    return HTML_PAGE % {"generated_at": board["generated_at"],
                        "paper": st.get("paper", "?"), "skills": st.get("skills", "?"),
                        "law": st.get("law", "?"), "qa": st.get("qa_bank", "?"),
                        "cards": cards, "ch1": ch1, "ch2": ch2,
                        "exp_rows": exp_rows, "ev_rows": ev_rows, "ifes_rows": ifes_rows}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", dest="json_out", default=None, help="结构化结果落盘路径")
    ap.add_argument("--html", dest="html_out", default=None,
                    help="画布可视化 HTML 输出路径（默认 public/canvas/matrix_board.html）")
    ap.add_argument("--snapshot", dest="snapshot", action="store_true",
                    help="把本次 KPI 追加写入 runs/closedloop/snapshots.jsonl 时序档案")
    args = ap.parse_args()

    board = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "closedloop": collect_closedloop(),
        "ifes": collect_ifes(),
        "state": collect_state(),
        "shadow": collect_shadow(),
        "experiments": collect_experiments(),
    }

    cl = board["closedloop"]
    sh = board["shadow"]
    print("=" * 62)
    print("Matrix 母体进化看板  @%s" % board["generated_at"])
    print("=" * 62)
    print("[当前状态] 纸 %s 条 | 技能库 %s 条 | 法则 %s 条 | 题库 %s 题" % (
        board["state"].get("paper", "?"), board["state"].get("skills", "?"),
        board["state"].get("law", "?"), board["state"].get("qa_bank", "?")))
    print("[生产闭环] worker启动 %d | 喂食学习 %d (taught %d) | G1抽考命中 %d（教学时刻口径） | G2回滚 %d | 钩子p50 %.1fus"
          % (cl["worker_starts"], cl["learn_total"], cl["taught"], cl["paper_hits"],
             cl["g2_rollbacks"], cl["hook_p50_us"]))
    print("[影子查纸] 查询 %d 次 | will_hit %d（%.1f%%）| 层分布 %s | 最近 %s"
          % (sh["queries"], sh["will_hit"], 100 * sh["hit_rate"],
             sh["by_layer"], sh["last_query"] or "-"))
    print("[周期趋势] 共 %d 个收口点，最近3个：" % len(cl["cycle_trend"]))
    for t in cl["cycle_trend"][-3:]:
        print("  %s paper=%s skill=%s regress=%.2f rb=%s fed=%s"
              % (t["time"], t["paper_size"], t["skill_size"],
                 t["regress_rate_mean"] if isinstance(t["regress_rate_mean"], float) else -1,
                 t["g2_rollback"], t["fed"]))
    if cl["rollback_samples"]:
        print("[G2看门狗回滚样例]")
        for r in cl["rollback_samples"]:
            print("  - %s ← %s" % (r["q"], r["why"]))
    print("[进化事件流] 总 %d %s，最近5条：" % (board["ifes"]["total"], board["ifes"]["by_type"]))
    for e in board["ifes"]["recent"][-5:]:
        print("  %s %s %s (%s)" % (e["time"], e["type"], e["q"], e["source"]))
    print("[实验里程碑] 每类最新：")
    for x in board["experiments"]:
        print("  %-10s %s %s %s %s" % (x["group"], x["time"], x["run"],
                                       x["verdict"][:20], json.dumps(x["metrics"], ensure_ascii=False)[:90]))
    if args.json_out:
        d = os.path.dirname(os.path.abspath(args.json_out))
        if d:
            os.makedirs(d, exist_ok=True)
        io.open(args.json_out, "w", encoding="utf-8").write(
            json.dumps(board, ensure_ascii=False, indent=1))
        print("[落盘] %s" % args.json_out)
    html_path = os.path.abspath(args.html_out or os.path.join(
        BASE, "..", "public", "canvas", "matrix_board.html"))
    os.makedirs(os.path.dirname(html_path), exist_ok=True)
    io.open(html_path, "w", encoding="utf-8").write(render_html(board))
    print("[画布] %s" % html_path)
    if args.snapshot:
        row = snapshot_row(board)
        with io.open(os.path.join(CL, "snapshots.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        print("[时序] %s" % row["ts"])


if __name__ == "__main__":
    main()
