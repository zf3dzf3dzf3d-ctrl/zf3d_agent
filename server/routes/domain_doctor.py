# -*- coding: utf-8 -*-
"""domain_doctor —— /doctor 健康页 + /api/doctor/report + /api/doctor/fix（D9，bravo 2026-12-06）

产品化 server/doctor.py（第7组 D9·P2 4.5分）：CLI 体检 → HTTP 健康页 + 一键修复 API。
- GET  /doctor            → 自包含 HTML 健康页（内联 CSS/JS 零依赖，30s 自动刷新）
- GET  /api/doctor/report → doctor.run_all_checks() 全项 + collect_fixables() 修复项
- POST /api/doctor/fix    → 执行修复（check_request_token 门禁；unsafe 动作需 confirm:true）
评测基线并入：doctor.check_rebuild_baseline()（重构分支冻结清单对账，防静默丢分支）。
约定对齐 domain_legacy_*：方法签名 (self, path, parsed)，self._send_json / self._read_body。
"""
import doctor
from routes.dispatcher import route_get, route_post


@route_get('/api/doctor/report')
def _h_doctor_report(self, path, parsed):
    """体检报告 JSON：18 项检查 + 可修复项清单（safe 标记哪些可一键执行）。"""
    try:
        rep = doctor.run_all_checks()
        rep['fixables'] = [
            {'id': f['id'], 'title': f['title'], 'desc': f['desc'], 'safe': f['safe']}
            for f in doctor.collect_fixables()
        ]
        self._send_json(rep)
    except Exception as e:
        self._send_json({'ok': False, 'error': str(e)}, 500)


@route_post('/api/doctor/fix')
def _h_doctor_fix(self, path, parsed):
    """一键修复。写操作：token 门禁 + unsafe 动作需 body.confirm=true（页面已二次确认）。"""
    try:
        if not __import__('security').check_request_token(self):
            self._send_json({'ok': False, 'error': 'token 校验失败'}, 403)
            return
        body = self._read_body() or {}
        action = str(body.get('action') or '')
        confirm = bool(body.get('confirm'))
        fixables = {f['id']: f for f in doctor.collect_fixables()}
        if action not in fixables:
            self._send_json({'ok': False, 'error': '未知动作: %s' % action}, 400)
            return
        if not fixables[action]['safe'] and not confirm:
            self._send_json({'ok': False, 'error': '该动作不可恢复，需 confirm:true'}, 400)
            return
        ok, detail = doctor.run_fix(action)
        self._send_json({'ok': bool(ok), 'detail': detail, 'action': action})
    except Exception as e:
        self._send_json({'ok': False, 'error': str(e)}, 500)


_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>平台健康中心 · 朱峰智能体无限</title>
<style>
:root{--bg:#0f1115;--card:#171a21;--bd:#262b36;--fg:#d7dce4;--dim:#8a94a6;--ok:#3fb96f;--warn:#d9a62e;--err:#e5484d;--acc:#4c8dff}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.6 "Segoe UI","Microsoft YaHei",sans-serif;padding:28px}
.wrap{max-width:960px;margin:0 auto}
h1{font-size:20px;margin:0 0 4px}
.sub{color:var(--dim);font-size:12px;margin-bottom:20px}
.summary{display:flex;gap:12px;margin-bottom:20px;flex-wrap:wrap}
.badge{padding:10px 18px;border-radius:10px;border:1px solid var(--bd);background:var(--card);min-width:110px}
.badge b{display:block;font-size:22px}
.badge.ok b{color:var(--ok)}.badge.err b{color:var(--err)}
.card{background:var(--card);border:1px solid var(--bd);border-radius:12px;padding:16px 18px;margin-bottom:16px}
.row{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;padding:9px 0;border-top:1px solid var(--bd)}
.row:first-of-type{border-top:none}
.st{flex:none;font-weight:600;min-width:52px;text-align:center;padding:1px 8px;border-radius:6px;font-size:12px}
.st.pass{background:rgba(63,185,111,.15);color:var(--ok)}
.st.warn{background:rgba(217,166,46,.15);color:var(--warn)}
.st.fail{background:rgba(229,72,77,.15);color:var(--err)}
.name{font-weight:600}
.det{color:var(--dim);font-size:12.5px;margin-top:2px}
.fx{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:9px 0;border-top:1px solid var(--bd)}
.fx:first-of-type{border-top:none}
button{background:var(--acc);border:none;color:#fff;padding:7px 14px;border-radius:8px;font-size:13px;cursor:pointer}
button.sec{background:var(--err)}
button:disabled{opacity:.45;cursor:default}
#toast{position:fixed;top:18px;right:18px;background:var(--card);border:1px solid var(--bd);border-left:3px solid var(--acc);padding:10px 16px;border-radius:10px;display:none;max-width:420px;font-size:13px;z-index:9}
.mut{color:var(--dim)}
</style>
</head>
<body>
<div class="wrap">
  <h1>🩺 平台健康中心</h1>
  <div class="sub">doctor 实时体检 · 每 30 秒自动刷新 · <span id="ts" class="mut"></span></div>
  <div class="summary">
    <div class="badge" id="b-overall"><b>…</b><span class="mut">总体</span></div>
    <div class="badge" id="b-fail"><b>0</b><span class="mut">FAIL</span></div>
    <div class="badge" id="b-warn"><b>0</b><span class="mut">WARN</span></div>
    <div class="badge" id="b-fix"><b>0</b><span class="mut">可修复项</span></div>
  </div>
  <div class="card"><h3 style="margin:0 0 8px;font-size:15px">检查项</h3><div id="checks"><span class="mut">加载中…</span></div></div>
  <div class="card"><h3 style="margin:0 0 8px;font-size:15px">一键修复</h3><div id="fixables"><span class="mut">加载中…</span></div></div>
</div>
<div id="toast"></div>
<script>
const $=s=>document.querySelector(s);
function esc(s){return (s??'').toString().replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
async function load(){
  try{
    const r=await fetch('/api/doctor/report',{cache:'no-store'});
    const d=await r.json();
    const ok=d.ok,f=d.fail||0,w=d.warn||0,fx=d.fixables||[];
    $('#b-overall').innerHTML='<b style="color:'+(ok?'var(--ok)':'var(--err)')+'">'+(ok?'健康':'异常')+'</b><span class="mut">总体</span>';
    $('#b-fail').querySelector('b').textContent=f;
    $('#b-warn').querySelector('b').textContent=w;
    $('#b-fix').querySelector('b').textContent=fx.length;
    $('#ts').textContent='更新于 '+new Date().toLocaleTimeString();
    $('#checks').innerHTML=(d.checks||[]).map(c=>{
      const cs=c.ok?(c.level==='warn'?'warn':'pass'):'fail';
      const tag=c.ok?(c.level==='warn'?'PASS*':'PASS'):(c.level==='warn'?'WARN':'FAIL');
      return '<div class="row"><span class="st '+cs+'">'+tag+'</span><div><div class="name">'+esc(c.id)+'</div><div class="det">'+esc(c.detail)+'</div></div></div>';
    }).join('');
    $('#fixables').innerHTML=fx.length?fx.map(f=>
      '<div class="fx"><div><div class="name">'+esc(f.title)+(f.safe?'':' <span class="mut">[需确认]</span>')+'</div><div class="det">'+esc(f.desc)+'</div></div>'+
      '<button data-act="'+esc(f.id)+'" '+(f.safe?'':'class="sec" data-need-confirm="1"')+'>修复</button></div>').join('')
      :'<div class="mut">当前无可修复项，一切正常 ✨</div>';
  }catch(e){
    $('#b-overall').innerHTML='<b style="color:var(--err)">离线</b><span class="mut">总体</span>';
    $('#checks').innerHTML='<div class="mut">报告拉取失败：'+esc(e.message)+'</div>';
  }
}
document.addEventListener('click',async ev=>{
  const btn=ev.target.closest('button[data-act]');
  if(!btn)return;
  const act=btn.dataset.act;
  if(btn.dataset.needConfirm && !confirm('「'+act+'」含不可恢复步骤（过期回收区条目将被永久清除），确认执行？'))return;
  btn.disabled=true;btn.textContent='执行中…';
  try{
    const token=new URLSearchParams(location.search).get('token')||'';
    const r=await fetch('/api/doctor/fix',{method:'POST',headers:{'Content-Type':'application/json','X-Auth-Token':token},
      body:JSON.stringify({action:act,confirm:!!btn.dataset.needConfirm})});
    const d=await r.json();
    toast((d.ok?'✅ ':'❌ ')+(d.detail||d.error||('HTTP '+r.status)));
    setTimeout(load,600);
  }catch(e){toast('❌ '+e.message)}
  btn.disabled=false;btn.textContent='修复';
});
let tt;
function toast(msg){const t=$('#toast');t.textContent=msg;t.style.display='block';clearTimeout(tt);tt=setTimeout(()=>t.style.display='none',5000)}
load();setInterval(load,30000);
</script>
</body>
</html>"""


@route_get('/doctor')
def _h_doctor_page(self, path, parsed):
    """健康页 HTML（自包含零依赖；?token=xxx 可带 token 供修复按钮透传）。"""
    try:
        body = _HTML.encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)
    except Exception:
        pass
