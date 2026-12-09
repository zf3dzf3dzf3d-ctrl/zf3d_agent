# -*- coding: utf-8 -*-
"""
matrix/capability_map.py — 矩阵公民能力地图生成器（零 LLM，离线扫描）
=====================================================================
认领自 alpha 交接清单第 4 项（用户关心项）：把全体公民 paper.json 的知识
（rules=问答记忆）与 ifes.jsonl 经历流整理成一张可视化能力地图，
回答「矩阵里每个公民学到了什么、会了什么、何时学的」。

产出：
  public/项目记录/矩阵公民能力地图.html   （自包含单文件，无外部依赖）
  matrix/runs/capability_map/data.js     （数据副本，供程序读取）

用法：
  python matrix/capability_map.py                  # 生成到本库
  python matrix/capability_map.py --root <路径>    # 指定目标库根目录生成（双库同步用）
"""
import argparse
import glob
import json
import os
import re
import sys
import time
from collections import Counter, OrderedDict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CITIZENS = os.path.join(ROOT, 'matrix', 'runs', 'citizens')
OUT_HTML = os.path.join(ROOT, 'public', '项目记录', '矩阵公民能力地图.html')
OUT_DATA = os.path.join(ROOT, 'matrix', 'runs', 'capability_map', 'data.js')

# answer 中的工具调用模式 → 能力类别（用于技能标签归类）
TOOL_PATTERNS = [
    ('工具·文件读写', re.compile(r'(read_file|write_file|replace_text|read_lines|move_file|file_info|find_files|tree_dir|search_in_files)')),
    ('工具·运行代码', re.compile(r'(run_code|py_compile|python\.exe)', re.I)),
    ('工具·项目管理', re.compile(r'(project_record|task_list|long_plan|plan_batch|ram_cache|long_term_memory)')),
    ('工具·协作报话', re.compile(r'collab\s*\(\s*action', re.I)),
    ('工具·Git', re.compile(r'(git add|git commit|git log|git status|git blame)', re.I)),
    ('工具·网络', re.compile(r'(https?://|curl\s|net\b)', re.I)),
    ('工具·浏览器', re.compile(r'(browser_control|playwright)', re.I)),
]
# web_seed 定义句（知识性条目）识别：answer 较长且无工具调用痕迹
DEF_MIN_LEN = 40


def classify_answer(ans: str) -> str:
    """按 answer 内容把一条规则归到能力类别。"""
    for label, pat in TOOL_PATTERNS:
        if pat.search(ans):
            return label
    if len(ans) >= DEF_MIN_LEN:
        return '知识·定义句'
    return '经验·问答'


def load_citizens(citizens_dir=None):
    """扫描全体公民目录，返回摘要列表（按规则数降序）。空公民跳过。"""
    citizens_dir = citizens_dir or CITIZENS
    items = []
    for d in sorted(glob.glob(os.path.join(CITIZENS, '*'))):
        if not os.path.isdir(d):
            continue
        cid = os.path.basename(d)
        paper_path = os.path.join(d, 'paper.json')
        ifes_path = os.path.join(d, 'ifes.jsonl')
        rules, ev_count, ev_types = {}, 0, Counter()
        if os.path.exists(paper_path):
            try:
                paper = json.load(open(paper_path, encoding='utf-8'))
                rules = paper.get('rules', {}) or {}
            except Exception as e:
                print('[warn] %s paper.json parse err: %s' % (cid, e), file=sys.stderr)
        if os.path.exists(ifes_path):
            try:
                with open(ifes_path, encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            ev = json.loads(line)
                            ev_count += 1
                            ev_types[ev.get('type', '?')] += 1
                        except Exception:
                            pass
            except Exception:
                pass
        if not rules and ev_count == 0:
            continue  # 空公民（dbg/gate1/s1）不上图
        entries = []
        for q, v in rules.items():
            if not isinstance(v, dict):
                continue
            ans = str(v.get('answer', ''))
            entries.append({
                'q': q[:80],
                'ans': ans[:120],
                'cat': classify_answer(ans),
                'hits': int(v.get('hits', 0) or 0),
                'ts': float(v.get('learned_at', 0) or 0),
            })
        entries.sort(key=lambda x: x['ts'])
        first_ts = entries[0]['ts'] if entries else 0.0
        last_ts = entries[-1]['ts'] if entries else 0.0
        items.append({
            'cid': cid,
            'rules': len(entries),
            'cats': OrderedDict(Counter(e['cat'] for e in entries).most_common()),
            'first_ts': first_ts,
            'last_ts': last_ts,
            'events': ev_count,
            'ev_types': OrderedDict(ev_types.most_common()),
            'entries': entries,
        })
    items.sort(key=lambda x: (-x['rules'], x['cid']))
    return items


def build_html(items) -> str:
    gen_ts = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime())
    data_json = json.dumps(items, ensure_ascii=False)
    data_json = data_json.replace('</', '<\\/')  # 防止数据截断 script 标签
    html = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>矩阵公民能力地图</title>
<style>
:root{--bg:#0d1117;--panel:#161b22;--line:#21262d;--fg:#e6edf3;--dim:#8b949e;--acc:#58a6ff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.6 "Segoe UI","Microsoft YaHei",sans-serif}
header{padding:20px 28px 12px;border-bottom:1px solid var(--line)}
h1{margin:0;font-size:20px}h1 small{color:var(--dim);font-weight:normal;font-size:12px;margin-left:10px}
.kpis{display:flex;gap:14px;margin-top:10px;flex-wrap:wrap}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:8px;padding:8px 14px;min-width:110px}
.kpi b{display:block;font-size:22px;color:var(--acc)}
.kpi span{color:var(--dim);font-size:12px}
main{padding:18px 28px 40px}
.citizens{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:14px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px 16px}
.card h2{margin:0 0 6px;font-size:15px;color:var(--acc);word-break:break-all}
.card .meta{color:var(--dim);font-size:12px;margin-bottom:8px}
.bar-row{display:flex;align-items:center;gap:8px;margin:4px 0}
.bar-label{width:9em;flex:none;color:var(--dim);font-size:12px;text-align:right}
.bar-track{flex:1;height:12px;background:#0d1117;border:1px solid var(--line);border-radius:6px;overflow:hidden}
.bar-fill{height:100%;border-radius:6px}
.bar-num{width:2em;flex:none;font-size:12px;color:var(--fg)}
.tag{display:inline-block;border:1px solid var(--line);border-radius:10px;padding:0 8px;font-size:11px;margin:2px 3px 2px 0;color:var(--dim)}
details{margin-top:8px}
summary{cursor:pointer;color:var(--acc);font-size:12px}
.entry{border-top:1px dashed var(--line);padding:6px 0;font-size:12px}
.entry .q{color:var(--fg);word-break:break-all}
.entry .a{color:var(--dim);word-break:break-all;margin-left:1em}
.entry .t{color:var(--dim);font-size:11px;margin-left:6px}
.cempty{color:var(--dim);font-style:italic}
footer{padding:14px 28px;color:var(--dim);font-size:12px;border-top:1px solid var(--line)}
</style>
</head>
<body>
<header>
  <h1>🧠 矩阵公民能力地图 <small id="gentime">生成于 __GENTIME__</small></h1>
  <div class="kpis" id="kpis"></div>
</header>
<main>
  <div class="citizens" id="grid"></div>
</main>
<footer>
  数据源：matrix/runs/citizens/*/paper.json + ifes.jsonl（零 LLM 离线扫描）。
  生成器：matrix/capability_map.py · 重跑即刷新。
</footer>
<script id="zf-data" type="application/json">__DATA__</script>
<script>
const DATA = JSON.parse(document.getElementById('zf-data').textContent);
const CAT_COLORS = {
  '工具·文件读写':'#58a6ff','工具·运行代码':'#a371f7','工具·项目管理':'#3fb950',
  '工具·协作报话':'#d29922','工具·Git':'#f85149','工具·网络':'#39c5cf',
  '工具·浏览器':'#db61a2','知识·定义句':'#7ee787','经验·问答':'#e3b341'
};
function esc(s){return String(s).replace(/[&<>"]/g,function(c){return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c];});}
function fmt(ts){return ts>0?new Date(ts*1000).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'-';}
const totalRules = DATA.reduce(function(s,c){return s+c.rules;},0);
const totalEv = DATA.reduce(function(s,c){return s+c.events;},0);
const totalCats = new Set();
DATA.forEach(function(c){Object.keys(c.cats).forEach(function(k){totalCats.add(k);});});
document.getElementById('kpis').innerHTML =
  '<div class="kpi"><b>'+DATA.length+'</b><span>公民（空公民已排除）</span></div>'+
  '<div class="kpi"><b>'+totalRules+'</b><span>知识条目（paper rules）</span></div>'+
  '<div class="kpi"><b>'+totalEv+'</b><span>经历事件（ifes）</span></div>'+
  '<div class="kpi"><b>'+totalCats.size+'</b><span>能力类别</span></div>';
const grid = document.getElementById('grid');
DATA.forEach(function(c){
  const vals = Object.values(c.cats);
  const maxCat = Math.max.apply(null, vals);
  const catRows = Object.entries(c.cats).map(function(kv){
    const color = CAT_COLORS[kv[0]]||'#8b949e';
    return '<div class="bar-row"><div class="bar-label">'+esc(kv[0])+'</div>'+
      '<div class="bar-track"><div class="bar-fill" style="width:'+Math.round(kv[1]/maxCat*100)+'%;background:'+color+'"></div></div>'+
      '<div class="bar-num">'+kv[1]+'</div></div>';
  }).join('');
  const entries = c.entries.map(function(e){
    return '<div class="entry"><span class="t">'+fmt(e.ts)+'</span>'+
      '<div class="q">Q: '+esc(e.q)+'</div><div class="a">A: '+esc(e.ans)+'</div></div>';
  }).join('');
  const evTags = Object.entries(c.ev_types).map(function(kv){
    return '<span class="tag">'+esc(kv[0])+'×'+kv[1]+'</span>';
  }).join(' ');
  const card = document.createElement('div');
  card.className = 'card';
  card.innerHTML = '<h2>'+esc(c.cid)+'</h2>'+
    '<div class="meta">规则 '+c.rules+' 条 · 经历事件 '+c.events+' 个 · 活动窗口 '+fmt(c.first_ts)+' ~ '+fmt(c.last_ts)+'</div>'+
    '<div class="tags">'+evTags+'</div>'+ catRows +
    '<details><summary>展开全部 '+c.rules+' 条知识</summary>'+(entries||'<div class="cempty">（无规则条目）</div>')+'</details>';
  grid.appendChild(card);
});
</script>
</body>
</html>
"""
    html = html.replace('__DATA__', data_json).replace('__GENTIME__', gen_ts)
    return html


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', default=None,
                    help='目标库根目录（默认：本文件所在库）')
    args = ap.parse_args()
    root = os.path.abspath(args.root) if args.root else ROOT
    citizens_dir = os.path.join(root, 'matrix', 'runs', 'citizens')
    out_html = os.path.join(root, 'public', '项目记录', '矩阵公民能力地图.html')
    out_data = os.path.join(root, 'matrix', 'runs', 'capability_map', 'data.js')

    items = load_citizens(citizens_dir)
    html = build_html(items)
    os.makedirs(os.path.dirname(out_html), exist_ok=True)
    with open(out_html, 'w', encoding='utf-8') as f:
        f.write(html)
    os.makedirs(os.path.dirname(out_data), exist_ok=True)
    data_js = 'window.ZF_CAPABILITY_MAP = ' + json.dumps(items, ensure_ascii=False) + ';\n'
    with open(out_data, 'w', encoding='utf-8') as f:
        f.write(data_js)
    total = sum(i['rules'] for i in items)
    print('OK root=%s citizens=%d rules=%d html=%s (%dB) data=%s (%dB)' % (
        root, len(items), total, out_html, os.path.getsize(out_html),
        out_data, os.path.getsize(out_data)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
