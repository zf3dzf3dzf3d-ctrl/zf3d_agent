# -*- coding: utf-8 -*-
"""board_api.py —— Matrix 进化看板 HTTP 端点层（charlie·看板实时化 2026-11-27）。

职责：把 metrics_board.py 的只读聚合（collect_*）包装成两类实时输出：
  JSON  → GET /api/matrix/board           前端/脚本消费，实时聚合不落盘
  HTML  → GET /api/matrix/board?view=html 自包含看板页，内嵌 JS 每 10s 拉新

挂载方式：6.1.0 server routes/api_dispatch_get.py 薄钩子（sys.path 注入跨版本
import，同第12步 matrix_bridge 钩子模式；门禁 R1 禁 6.1.0 server 新增 .py，
故逻辑全在 6.2.0/matrix/ 本文件迭代，6.1.0 侧只留 10 行调用）。

设计纪律（与 matrix_bridge.py 同款）：
  1. 全链只读，绝不写任何账目/底片/纸；
  2. 永不抛异常：任何错误进返回体的 error 字段，HTTP 层永远 200 交付可解析体；
  3. 数据实时：每次请求现场读 loop_log/ifes/paper/skills/law，无陈旧缓存；
  4. HTML 全量 html.escape，账目文本（问法/错误串）再脏也不构成注入面。
"""
import html
import io
import json
import os
import sys
import time

_BOARD_DIR = os.path.dirname(os.path.abspath(__file__))
if _BOARD_DIR not in sys.path:
    sys.path.insert(0, _BOARD_DIR)

_REFRESH_SEC = 10


def _collect():
    """复用 metrics_board 的聚合函数（同目录模块，已注入 sys.path）。"""
    import metrics_board as mb
    return {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "closedloop": mb.collect_closedloop(),
        "ifes": mb.collect_ifes(),
        "state": mb.collect_state(),
        "shadow": mb.collect_shadow(),
        "experiments": mb.collect_experiments(),
    }


def json_payload():
    """JSON 返回体（dict）。永不抛异常。"""
    try:
        d = _collect()
        d["ok"] = True
        return d
    except Exception as e:
        return {
            "ok": False,
            "error": "%s: %s" % (type(e).__name__, e),
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }


# ---------------------------------------------------------------- HTML 看板页

_HTML_HEAD = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Matrix 母体进化看板</title>
<style>
:root{--bg:#0d1117;--card:#161b22;--line:#21262d;--fg:#e6edf3;--dim:#8b949e;
--green:#3fb950;--blue:#58a6ff;--gold:#d29922;--red:#f85149;}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--fg);font:14px/1.6 "Consolas","Microsoft YaHei",monospace;padding:18px}
h1{font-size:20px;margin-bottom:4px}
.sub{color:var(--dim);font-size:12px;margin-bottom:16px}
.cards{display:flex;flex-wrap:wrap;gap:10px;margin-bottom:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 16px;min-width:130px}
.card .v{font-size:24px;font-weight:700;color:var(--blue)}
.card .k{color:var(--dim);font-size:12px}
.card.g .v{color:var(--green)}.card.o .v{color:var(--gold)}.card.r .v{color:var(--red)}
h2{font-size:15px;margin:16px 0 6px;color:var(--gold)}
table{width:100%;border-collapse:collapse;background:var(--card);border:1px solid var(--line);border-radius:6px;overflow:hidden}
th,td{padding:5px 10px;text-align:left;border-bottom:1px solid var(--line);font-size:13px}
th{color:var(--dim);font-weight:600;background:#1c2129}
td.num{text-align:right}
.err{color:var(--red);padding:20px;border:1px solid var(--red);border-radius:8px}
.foot{color:var(--dim);font-size:11px;margin-top:18px}
.badge{display:inline-block;padding:0 8px;border-radius:10px;font-size:12px;border:1px solid var(--line)}
.badge.pass{color:var(--green);border-color:var(--green)}
.badge.fail{color:var(--red);border-color:var(--red)}
</style></head><body>
<h1> Matrix 母体进化看板</h1>
<div class="sub">实时聚合于 <span id="gen">…</span> ｜ 每 __REFRESH__ 秒自动刷新 ｜ 数据源：matrix/runs/closedloop（只读）</div>
<div id="root"><div class="err">加载中…</div></div>
<div class="foot">charlie·看板实时化 ｜ 端点：GET /api/matrix/board（JSON）· ?view=html（本页）</div>
<script>
const E = s => { const d = document.createElement('div'); d.textContent = (s === null || s === undefined) ? '' : String(s); return d.innerHTML; };
async function pull(){
  try{
    const r = await fetch('/api/matrix/board', {headers:{'Accept':'application/json'}});
    const b = await r.json();
    if(!b.ok){ document.getElementById('root').innerHTML = '<div class="err">聚合失败: '+E(b.error)+'</div>'; return; }
    render(b);
  }catch(e){ document.getElementById('root').innerHTML = '<div class="err">请求失败: '+E(e.message||e)+'</div>'; }
}
function render(b){
  document.getElementById('gen').textContent = b.generated_at;
  const st = b.state||{}, cl = b.closedloop||{}, ife = b.ifes||{}, sh = b.shadow||{};
  let h = '<div class="cards">'
    + card(st.paper!=null?st.paper:'?', '纸规则', '')
    + card(st.skills!=null?st.skills:'?', '技能实体', '')
    + card(st.law!=null?st.law:'?', '法则判决', 'g')
    + card(st.qa_bank!=null?st.qa_bank:'?', '题库', 'o')
    + card(ife.total!=null?ife.total:0, '纸账本事件', 'g')
    + '</div>';
  h += '<h2>生产闭环（门控进化）</h2><div class="cards">'
    + card(cl.worker_starts!=null?cl.worker_starts:0, 'worker启动', '')
    + card(cl.learn_total!=null?cl.learn_total:0, '喂食学习', '')
    + card(cl.taught!=null?cl.taught:0, 'taught 入纸', 'g')
    + card(sh.queries!=null?sh.queries:0, '影子查纸次数', 'o')
    + card(sh.will_hit!=null?sh.will_hit:0, '影子will_hit', 'o')
    + card(fmt(sh.hit_rate!=null?sh.hit_rate:0), '影子命中率', '')
    + card(cl.g2_rollbacks!=null?cl.g2_rollbacks:0, 'G2回滚(含冤案)', cl.g2_rollbacks?'r':'')
    + card(fmt(cl.hook_p50_us)+'us', '钩子p50', '')
    + '</div>';
  const tr = cl.cycle_trend||[];
  h += '<h2>周期收口趋势（收口点）</h2><table><tr><th>时间</th><th class="num">纸</th><th class="num">技能</th><th class="num">回归均值率</th><th class="num">G2回滚</th><th class="num">喂食</th></tr>';
  tr.slice(-8).forEach(t=>{ h += '<tr><td>'+E(t.time)+'</td><td class="num">'+E(t.paper_size)+'</td><td class="num">'+E(t.skill_size)+'</td><td class="num">'+E(t.regress_rate_mean)+'</td><td class="num">'+E(t.g2_rollback)+'</td><td class="num">'+E(t.fed)+'</td></tr>'; });
  if(!tr.length) h += '<tr><td colspan="6" style="color:var(--dim)">暂无收口点</td></tr>';
  h += '</table>';
  const ev = cl.recent_events||[];
  h += '<h2>闭环实时账（最近 10 条）</h2><table><tr><th>时间</th><th>事件</th><th>摘要</th></tr>';
  ev.slice().reverse().forEach(e=>{ h += '<tr><td>'+E(e.time)+'</td><td>'+E(e.event)+'</td><td>'+E(e.brief)+'</td></tr>'; });
  if(!ev.length) h += '<tr><td colspan="3" style="color:var(--dim)">暂无事件</td></tr>';
  h += '</table>';
  const ie = ife.recent||[];
  h += '<h2>纸账本流（paper_learn/revoke/restore，最近 20 条）</h2><table><tr><th>时间</th><th>类型</th><th>问法</th><th>来源</th></tr>';
  ie.slice().reverse().forEach(e=>{ h += '<tr><td>'+E(e.time)+'</td><td>'+E(e.type)+'</td><td>'+E(e.q)+'</td><td>'+E(e.source)+'</td></tr>'; });
  if(!ie.length) h += '<tr><td colspan="4" style="color:var(--dim)">暂无账本事件</td></tr>';
  h += '</table>';
  const ex = b.experiments||[];
  h += '<h2>历史实验里程碑</h2><table><tr><th>组</th><th>最新run</th><th>时间</th><th>判定</th><th>关键指标</th></tr>';
  ex.forEach(e=>{ const v=String(e.verdict||'').toUpperCase(); const cls=v.indexOf('PASS')>=0?'pass':(v.indexOf('FAIL')>=0?'fail':'');
    h += '<tr><td>'+E(e.group)+'</td><td>'+E(e.run)+'</td><td>'+E(e.time)+'</td><td>'+(cls?'<span class="badge '+cls+'">'+E(e.verdict)+'</span>':E(e.verdict))+'</td><td>'+E(JSON.stringify(e.metrics))+'</td></tr>'; });
  if(!ex.length) h += '<tr><td colspan="5" style="color:var(--dim)">暂无 report.json</td></tr>';
  h += '</table>';
  document.getElementById('root').innerHTML = h;
}
function card(v,k,cls){ return '<div class="card '+cls+'"><div class="v">'+E(v)+'</div><div class="k">'+E(k)+'</div></div>'; }
function fmt(x){ return (x===null||x===undefined||x==='')?'-':((typeof x==='number')?(Math.round(x*1000)/1000):x); }
pull(); setInterval(pull, __REFRESH__);
</script></body></html>
"""


def render_html():
    """自包含 HTML 看板页（无外部依赖，内嵌 JS 拉 JSON 刷新）。永不抛异常。"""
    try:
        return _HTML_HEAD.replace("__REFRESH__", str(_REFRESH_SEC))
    except Exception as e:
        return "<html><body><h1>board render error: %s</h1></body></html>" % html.escape(str(e))
