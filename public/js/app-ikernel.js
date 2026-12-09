/* ============================================================
 * app-ikernel.js - i内核 v0.5（协作师派单台；v0.5 增量：真后台完成全局轻提示）
 * 【2026-12-05 用户令】真后台完成无前台提示改版（用户原话「i内核,什么提示没有,不知道他们生成答案了没有」）：
 * ⑦ 全局轻提示：真后台派单后（含面板已关情形），前台全局 10s 看护器轮询 collect 接口，
 *    全员 done（all_done=true）即右上角弹「✅ 协作组全员完成」轻提示卡（含任务摘要+首条结论摘要），
 *    点击卡片打开 i内核面板查看全部结论；面板内主轮询收口同接该提示（幂等去重）。
 *    护栏：提示卡 12s 自动消失；全局看护 30 分钟超时自动注销（防孤儿计时器）。
 * 旧 v0.4：结论汇总渲染+feed空态提示（保留未删）。
 * 【2026-12-04 用户六条反馈改版·二轮】
 * ①②人头按钮→人数控制器：左键+1/右键-1，实时显示人数；点「派出」才派单（去回车派单）
 * ③批量面板：粘贴文字/图片→卡片+序号，逐卡片派单（参考 app-batch-questions 管线）
 * ④蜂群=真实协作师对话窗：派单走 /api/plugin/collab/dispatch 建组+user_say 投递
 *   （成员窗=真协作师，全工具循环，行为与协作师小组一致）
 * ⑤结果面板三要素：思维链(reasoning)+AI结果(done_text)+协作对话流(feed 流化)
 * ⑥专注模式协作对话流常驻左上（focus-collab.js 改，见该文件）
 * 旧蜂群引擎 /api/swarm/* 保留未删（兼容回退），本面板主路=协作师管线。
 * 端点（plugins/route.collab/main.py）：
 *   POST /api/plugin/collab/dispatch {task,n} → 建组/扩员 → {team_id,members}
 *   POST /api/plugin/collab/user_say  {team_id,text} → 投递任务到成员窗
 *   GET  /api/plugin/collab/groups    → 组状态（working/standby）
 *   GET  /api/plugin/collab/collect?team_id= → 全员结论汇总（⑤AI结果）
 *   GET  /api/plugin/collab/feed?team_id=&since_ts= → 消息流（⑤对话流/思维链）
 * 加载：index.html 挂载（app 位置，带 boot 重试）。
 * ============================================================ */
(function () {
  'use strict';

  var APP_ID = 'ikernel-app';
  var CAP_API = '/api/plugin/collab/';
  var _win = null;         // 主窗 DOM
  var _log = null;         // 结果流容器
  var _cards = [];         // ③任务卡片 [{id,no,type:'text'|'image',text,img,ts}]
  var _cardSeq = 0;
  var _workers = 3;        // ①②人数控制器（2~8，dispatch 上限=代号池长度）
  var _team = { id: '', size: 0 };   // 当前派出组
  var _pollTimer = null;
  var _feedWater = 0;      // feed 增量水位
  var _feedSeen = {};      // 消息去重

  /* ---------- 【v0.5 ⑦全局轻提示 bravo 2026-12-05】真后台完成前台不再静默 ----------
     痛点：真后台派单（桌面不开窗）后，协作师 say/done 只写组档案，前台零提示，
     用户不知道「他们生成答案了没有」。方案（纯前端，零 server 改动，复用现成 collect 接口）：
     1) 派单成功时 registerDoneWatch(team_id, task) 登记看护；
     2) 全局单例看护器每 10s 轮询 collect，all_done=true → 弹右上角轻提示卡（12s 自动消失）；
     3) 面板内主轮询（pollOnce collect 分支）收口同接弹提示，两路共用 notifyDone 幂等去重（_doneNotified）；
     4) 护栏：看护 30 分钟超时自动注销；页面多组并行各自独立看护；ES5 语法（与全文件口径一致）。 */
  var _doneWatches = [];       // [{team, task, ts}] 全局看护清单
  var _doneWatchTimer = null;
  var _doneNotified = {};      // team_id -> 1 已弹提示（幂等）
  var _doneToastEl = null;     // 当前提示卡 DOM（单卡复用，新完成顶旧卡）

  function notifyDone(team, doneCount, firstConclusion) {
    if (!team || _doneNotified[team]) return;
    _doneNotified[team] = 1;
    /* 从看护清单摘除该组 */
    _doneWatches = _doneWatches.filter(function (w) { return w.team !== team; });
    try {
      var t = document.createElement('div');
      t.style.cssText = 'position:fixed;top:64px;right:18px;z-index:99999;max-width:360px;'
        + 'background:linear-gradient(135deg,#1d9a6c,#12855c);color:#fff;padding:12px 16px;'
        + 'border-radius:10px;box-shadow:0 6px 24px rgba(0,0,0,.35);cursor:pointer;'
        + 'font-size:13px;line-height:1.55;animation:zfFadeIn .25s ease;';
/* 【innerHTML豁免】doneCount/firstConclusion 经 esc() 双重消毒（String+esc） */
      t.innerHTML = '<div style="font-weight:600;margin-bottom:4px;">✅ 协作组全员完成（'
        + esc(String(doneCount || '?')) + ' 人已交卷）</div>'
        + '<div style="opacity:.92;">' + esc(String(firstConclusion || '').slice(0, 80)) + (String(firstConclusion || '').length > 80 ? '…' : '') + '</div>'
        + '<div style="opacity:.65;margin-top:4px;font-size:11px;">点击查看全部结论 · 12s 后自动消失</div>';
      t.addEventListener('click', function () {
        if (window.ZFDock && typeof window.ZFDock.focusApp === 'function') {
          try { window.ZFDock.focusApp(APP_ID); } catch (e2) { try { window.ZFDock.open(APP_ID); } catch (e3) {} }
        }
        if (t.parentNode) t.parentNode.removeChild(t);
      });
      t.addEventListener('mouseenter', function () { clearTimeout(t._kill); });
      t.addEventListener('mouseleave', function () { t._kill = setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 4000); });
      if (_doneToastEl && _doneToastEl.parentNode) _doneToastEl.parentNode.removeChild(_doneToastEl);
      document.body.appendChild(t);
      _doneToastEl = t;
      t._kill = setTimeout(function () { if (t.parentNode) t.parentNode.removeChild(t); }, 12000);
    } catch (e) { /* 提示失败不影响主流程 */ }
    /* 同时在结果流里补一条醒目结论（面板若开着直接可见） */
    logLine('ok', '✅ 协作组全员完成：' + String(doneCount || '?') + ' 人已交卷' + (firstConclusion ? ' · 首条结论：' + String(firstConclusion).slice(0, 60) : ''));
  }

  function doneWatchTick() {
    if (!_doneWatches.length) { _doneWatchTimer = null; return; }   // 空清单收表
    var now = Date.now();
    _doneWatches = _doneWatches.filter(function (w) { return (now - w.ts) < 30 * 60 * 1000; }); // 30min 超时护栏
    _doneWatches.forEach(function (w) {
      api(CAP_API + 'collect?team_id=' + encodeURIComponent(w.team), null, function (j) {
        if (!j || !j.ok) return;
        /* collect 实测结构（v0.4 curl 采样）：{ok,all_done,done_count,member_count,summary:字符串}，
           无 results/answers 数组——副标题取 summary 首个非空行（【代号·状态】行），有则展示 */
        var firstC = '';
        try {
          var lines = String(j.summary || '').split(/\r?\n/).filter(function (ln) { return ln.trim(); });
          firstC = lines[0] || '';
        } catch (e0) {}
        if (j.all_done) notifyDone(w.team, String(j.done_count || '?') + '/' + String(j.member_count || '?'), firstC);
      });
    });
    _doneWatchTimer = setTimeout(doneWatchTick, 10000);
  }

  function registerDoneWatch(team, task) {
    if (!team) return;
    /* 已登记/已完成过的组不重复登记 */
    for (var i = 0; i < _doneWatches.length; i++) { if (_doneWatches[i].team === team) return; }
    if (_doneNotified[team]) return;
    _doneWatches.push({ team: String(team), task: String(task || ''), ts: Date.now() });
    if (!_doneWatchTimer) _doneWatchTimer = setTimeout(doneWatchTick, 10000);
  }
  /* ---------- v0.5 全局轻提示 段落结束 ---------- */

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  /* ---------- API ---------- */
  function api(path, body, cb) {
    try {
      fetch(path, {
        method: body ? 'POST' : 'GET',
        headers: body ? { 'Content-Type': 'application/json' } : undefined,
        body: body ? JSON.stringify(body) : undefined
      }).then(function (r) { return r.json(); })
        .then(function (j) { cb && cb(j, null); })
        .catch(function (e) { cb && cb(null, e); });
    } catch (e) { cb && cb(null, e); }
  }

  /* ---------- 结果流（⑤三要素：思维链/AI结果/协作对话流） ---------- */
  function logLine(kind, text) {
    if (!_log) return;
    var d = document.createElement('div');
    d.style.cssText = 'margin:6px 0;line-height:1.5;word-break:break-all;';
    var colors = { user: '#7ab8ff', sys: '#9aa4b2', ok: '#6fd08c', err: '#ff7a7a', run: '#ffd166', think: '#b08cff', flow: '#7ad0c8' };
    d.style.color = colors[kind] || '#ddd';
    var tag = { user: '▶', sys: '●', ok: '✔', err: '✖', run: '⏳', think: '💭', flow: '💬' }[kind] || '●';
/* 【innerHTML豁免】固定字符表 tag + esc(text) 消毒 */
    d.innerHTML = '<b style="margin-right:6px;">' + tag + '</b>' + esc(text);
    _log.appendChild(d);
    _log.scrollTop = _log.scrollHeight;
  }

  /* ---------- ③任务卡片：粘贴/输入 → 卡片+序号 ---------- */
  function addCard(type, payload) {
    _cardSeq += 1;
    var c = { id: 'c' + Date.now() + '_' + _cardSeq, no: _cardSeq, type: type, ts: Date.now() };
    if (type === 'text') c.text = String(payload || '').slice(0, 4000);
    else c.img = payload;   // {name, b64}
    _cards.push(c);
    renderCards();
    return c;
  }

  function removeCard(cid) {
    _cards = _cards.filter(function (c) { return c.id !== cid; });
    renderCards();
  }

  function renderCards() {
    var box = document.getElementById('ikernel-cards');
    if (!box) return;
/* 【innerHTML豁免】纯静态空态提示 */
    if (!_cards.length) { box.innerHTML = '<div style="color:#5b6a80;font-size:11px;padding:6px 2px;">粘贴或输入任务 → 生成卡片（带序号），点「派出」统一派单</div>'; return; }
/* 【innerHTML豁免】卡片模板全部 esc() 消毒（text/img.name/id） */
    box.innerHTML = _cards.map(function (c) {
      var body = c.type === 'text'
        ? '<span style="color:#dce3ec;">' + esc(c.text.slice(0, 120)) + (c.text.length > 120 ? '…' : '') + '</span>'
        : '<span style="color:#7ad0c8;">🖼 [图片] ' + esc((c.img && c.img.name) || 'image') + '</span>';
      return '<div data-cid="' + esc(c.id) + '" style="display:flex;align-items:center;gap:8px;background:#111b2b;border:1px solid #24344d;border-radius:8px;padding:6px 8px;margin:4px 0;font-size:12px;">' +
        '<b style="color:#7ab8ff;flex:none;">#' + c.no + '</b>' +
        '<span style="flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + body + '</span>' +
        '<button data-del="' + esc(c.id) + '" title="移除" style="flex:none;cursor:pointer;background:none;border:none;color:#8899aa;">✕</button>' +
        '</div>';
    }).join('');
    box.querySelectorAll('[data-del]').forEach(function (btn) {
      btn.addEventListener('click', function () { removeCard(btn.getAttribute('data-del')); });
    });
  }

  /* 输入框：Enter=换行成卡（不再触发派单）；「+卡片」按钮手动成卡 */
  function inputToCard() {
    var input = document.getElementById('ikernel-input');
    if (!input) return;
    var raw = (input.value || '').trim();
    if (!raw) return;
    /* 多行粘贴拆卡：每行一张（空行滤掉）；单行一张 */
    var lines = raw.split('\n').map(function (s) { return s.trim(); }).filter(Boolean);
    lines.forEach(function (g) { addCard('text', g); });
    input.value = '';
  }

  /* 粘贴监听：图片→图片卡；文字→文本卡（多行拆卡） */
  function bindPaste() {
    var input = document.getElementById('ikernel-input');
    if (!input) return;
    input.addEventListener('paste', function (ev) {
      var items = (ev.clipboardData || {}).items || [];
      var gotImg = false;
      for (var i = 0; i < items.length; i++) {
        if (items[i].type && items[i].type.indexOf('image') === 0) {
          var f = items[i].getAsFile();
          if (!f) continue;
          gotImg = true;
          ev.preventDefault();
          (function (file) {
            var rd = new FileReader();
            rd.onload = function () {
              var b64 = String(rd.result || '');
              b64 = b64.replace(/^data:[^;]*;base64,/, '');   // user_say 收纯 base64 或 data: 前缀均可
              addCard('image', { name: file.name || 'paste.png', b64: b64 });
            };
            rd.readAsDataURL(file);
          })(f);
        }
      }
      if (gotImg) return;   // 图片已处理，文字逻辑跳过
      /* 纯文字粘贴：延迟到值落框后整体成卡 */
      setTimeout(function () {
        var v = (input.value || '').trim();
        if (!v) return;
        input.value = '';
        var lines = v.split('\n').map(function (s) { return s.trim(); }).filter(Boolean);
        lines.forEach(function (g) { addCard('text', g); });
      }, 30);
    });
  }
/* ---------- ④派单=真实协作师对话窗：dispatch 建组 + user_say 投卡片 ---------- */
  /* 返回 {team_id, members:[{codename}]}；n=人数控制器值 */
  function capDispatch(task, n, cb) {
    api(CAP_API + 'dispatch', { task: task, n: n, host: 'ikernel' }, function (j, e) {
      if (e || !j || !j.ok) { cb(null, (j && j.error) || (e && e.message) || '网络异常'); return; }
      cb(j, null);
    });
  }

  function capSay(teamId, text, images, cb) {
    var body = { team_id: teamId, text: String(text || '').slice(0, 2000), images: images || [] };
    api(CAP_API + 'user_say', body, function (j, e) {
      if (e || !j || !j.ok) { cb(null, (j && j.error) || (e && e.message) || '网络异常'); return; }
      cb(j, null);
    });
  }

  /* ---------- 「派出」主流程：卡片逐张投真实协作师窗 ---------- */
  function dispatchCards() {
    if (!_cards.length) inputToCard(); /* 兜底：输入框有文字未成卡，先成卡再派（修「点派出没反应」主诉） */
    if (!_cards.length) {
      logLine('err', '没有任务卡片：请先在上方粘贴或输入任务（回车生成卡片）');
      var inp0 = document.getElementById('ikernel-input');
      if (inp0) { inp0.focus(); inp0.style.borderColor = '#e05656'; setTimeout(function () { inp0.style.borderColor = ''; }, 1500); }
      return;
    }
    var task = _cards[0].type === 'text' ? _cards[0].text : '（含图片任务）';
    logLine('user', '派出 ' + _cards.length + ' 张卡片 · ' + _workers + ' 位协作师');
    var btn = document.getElementById('ikernel-send');
    if (btn) { btn.disabled = true; btn.textContent = '⏳'; }
    capDispatch(task, _workers, function (j, err) {
      if (err) {
        if (btn) { btn.disabled = false; btn.textContent = '派出'; }
        logLine('err', '建组失败：' + err);
        return;
      }
      _team = { id: j.team_id, size: (j.members || []).length };
      registerDoneWatch(j.team_id, task);   /* 【v0.5 ⑦】派单即登记全局看护（面板关了也会弹完成提示） */
      logLine('sys', '协作组 ' + j.team_id + ' 就绪（' + _team.size + ' 人）· 开始投递卡片');
      /* 【v0.4 #4 修复·bravo 2026-12-04】capDispatch 只建组不开窗=幽灵组（没人开成员窗、
         协议头没人注入 → 无 AI 跑模型循环，user_say 投进无人收的队列，产出恒空）。
         借 ZFCollab.openWindowsForTeam 开真协作师窗（协议头首条触发模型轮+bind 回绑）；
         ZFCollab 未加载时降级为纯投递并明示，不炸流程。 */
      /* 【真后台·阶段一 bravo 2026-12-05】host:'ikernel' 派单 → server 端 headless_workers
         起无头协作师页（页内跑同一前端 agent loop，桌面零新窗）。前台不再 openWindowsForTeam。
         headless.ok=false（如无头组页达上限 3）时降级回旧前台开窗链，行为兜底不炸。 */
      if (j.headless && j.headless.ok) {
        logLine('sys', '真后台模式：' + _team.size + ' 位协作师在 server 无头页开工（桌面不开窗）· ' + (j.headless.detail || ''));
      } else {
        try {
          if (window.ZFCollab && typeof window.ZFCollab.openWindowsForTeam === 'function') {
            var _opened = (window.ZFCollab.openWindowsForTeam(j.members || [], j.team_id, task) || []).length;
            logLine(_opened ? 'ok' : 'err', _opened
              ? ('无头不可用，已降级前台开 ' + _opened + ' 个协作师真窗（全工具循环，任务已注入开工）')
              : '协作师窗创建失败（窗口数量上限？），仅投递卡片');
          } else {
            logLine('err', 'ZFCollab 未加载：本页未引入协作师前端（collab.js），成员窗不开、产出可能为空');
          }
        } catch (eW) { logLine('err', '开窗异常：' + ((eW && eW.message) || eW)); }
      }
      var seq = [];
      for (var i = 0; i < _cards.length; i++) seq.push(_cards[i]);
      var idx = 0;
      function next() {
        if (idx >= seq.length) {
          _cards = [];
          renderCards();
          if (btn) { btn.disabled = false; btn.textContent = '派出'; }
          logLine('sys', '投递完毕，全员开工中…（下方实时回显对话流/思维链/结果）');
          startPoll();
          return;
        }
        var c = seq[idx++];
        var text = c.type === 'text'
          ? '【任务 #' + c.no + '】' + c.text
          : '【任务 #' + c.no + '】请查看用户上传的图片并按图处理（图片已随本消息上传）。';
        var imgs = c.type === 'image' ? [c.img] : [];
        capSay(_team.id, text, imgs, function (sj, serr) {
          if (serr) logLine('err', '#' + c.no + ' 投递失败：' + serr);
          else logLine('ok', '#' + c.no + ' 已投递' + (c.type === 'image' ? '（含图片）' : ''));
          setTimeout(next, 150);
        });
      }   // close next
    });   // close capDispatch 回调
  }       // close dispatchCards

  /* ---------- ⑤轮询：groups 状态 + collect 结果 + feed 对话流/思维链 ---------- */
  function startPoll() {
    if (_pollTimer) return;
    _pollTimer = setInterval(pollTick, 3000);
  }
  function stopPoll() {
    if (_pollTimer) { clearInterval(_pollTimer); _pollTimer = null; }
  }

  function pollTick() {
    if (!_team.id) { stopPoll(); return; }
    /* feed：协作对话流 + 思维链（says/injects 流化增量） */
    api(CAP_API + 'feed?team=' + encodeURIComponent(_team.id) + '&since=' + _feedWater, null, function (j) {
      if (!j || !j.ok) return;
      var n = (j.says || []).length + (j.injects || []).length;
      if (n > 0) { applyFeed(j); _feedEmptyTicks = 0; }
      else {
        _feedEmptyTicks++;
        /* 【v0.4 alpha·可见性】组在跑但暂无新消息：给空态提示，防用户误判卡死 */
        if (_feedEmptyTicks === 3 || _feedEmptyTicks % 20 === 0) logLine('sys', '⏳ 协作师在思考/干活中，暂无新协作消息…');
      }
    });
    /* groups：成员工作状态 */
    api(CAP_API + 'groups', null, function (j) {
      if (!j || !j.ok) return;
      var g = (j.groups || []).find(function (x) { return x.team_id === _team.id; });
      if (g) {
        var working = 0, total = 0;
        Object.keys(g.members || {}).forEach(function (k) { total++; if (g.members[k] && g.members[k].status === 'working') working++; });
        logLine('flow', '👥 ' + working + '/' + total + ' 在岗');
      }
    });
    /* collect：全员结论（AI 结果要素；未完成时后端给缺员占位不报错） */
    api(CAP_API + 'collect?team_id=' + encodeURIComponent(_team.id), null, function (j) {
      if (!j || !j.ok) return;
      renderCollectSummary(j);   /* 【v0.4 alpha·可见性】结论汇总变化即渲染，不必等全员收口 */
      if (j.all_done && !_polled) { _polled = true; stopPoll(); }
      if (j.all_done) {
        /* 【v0.5 ⑦】面板内收口同接全局轻提示：notifyDone 幂等（_doneNotified 去重），
           与全局看护器双路共用，谁先命中谁弹，另一路静默 */
        var _fc = '';
        try {
          var _ls = String(j.summary || '').split(/\r?\n/).filter(function (ln) { return ln.trim(); });
          _fc = _ls[0] || '';
        } catch (e0) {}
        notifyDone(_team.id, String(j.done_count || '?') + '/' + String(j.member_count || '?'), _fc);
        logLine('ok', '✅ 全员收口：' + String(j.done_count || '?') + ' 人已交卷');
        stopPoll();
      }
    });
  }

  var _polled = false;
  /* feed 增量渲染：say=协作对话流；says 文本内嵌思考段=思维链 */
  function applyFeed(j) {
    var arr = [];
    (j.says || []).forEach(function (m) {
      if ((m.codename || '') === '_user') return;
      arr.push({ ts: m.ts, kind: 'say', m: m });
    });
    (j.injects || []).forEach(function (m) { arr.push({ ts: m.ts, kind: 'inject', m: m }); });
    arr.sort(function (a, b) { return (a.ts || 0) - (b.ts || 0); });
    arr.forEach(function (it) {
      var key = it.kind + ':' + (it.m.ts || '') + ':' + (it.m.codename || '') + ':' + String(it.m.text || '').slice(0, 24);
      if (_feedSeen[key]) return;
      _feedSeen[key] = 1;
      var who = it.m.codename || '?';
      var txt = String(it.m.text || '').slice(0, 300);
      var isThink = /思考|思维链|reasoning|\[思考\]/i.test(String(it.m.text || '').slice(0, 60));
      logLine(isThink ? 'think' : 'flow', who + ': ' + txt + (String(it.m.text || '').length > 300 ? '…' : ''));
    });
    if (arr.length) {
      var last = arr[arr.length - 1];
      _feedWater = Math.max(_feedWater, last.ts || 0);
    }
  }

  /* 【v0.4 alpha·可见性面板】collect 结论汇总增量渲染：内容变化才刷新，防 3s 轮询刷屏。
     实测结构（2026-12-05 真组 e9ac curl 采样）：collect 返回 {ok,all_done,done_count,member_count,
     summary:字符串（【代号·状态】行+钉/便签行）}，无 members 数组——按行渲染 summary 即可。 */
  var _lastCollectHash = '';
  var _feedEmptyTicks = 0;
  function renderCollectSummary(j) {
    var s = String(j.summary || '');
    if (!s) return;
    var h = s.length + '|' + s.slice(-120);
    if (h === _lastCollectHash) return;
    _lastCollectHash = h;
    logLine('sys', '📋 结论汇总（' + String(j.done_count == null ? 0 : j.done_count) + '/' + String(j.member_count || '?') + ' 人已交卷）：');
    s.split(/\r?\n/).forEach(function (ln) {
      if (!ln.trim()) return;
      logLine(/⚠|工作中/.test(ln) ? 'run' : 'ok', ln.slice(0, 220) + (ln.length > 220 ? '…' : ''));
    });
  }

  /* ---------- ①②人数控制器（左键+1/右键-1）+ 派出按钮 ---------- */
  function renderWorkers() {
    var el = document.getElementById('ikernel-n');
    if (el) el.textContent = String(_workers);
  }
  function bindWorkers() {
    var p = document.getElementById('ikernel-people');
    if (!p) return;
    p.addEventListener('click', function (ev) { ev.preventDefault(); _workers = Math.min(8, _workers + 1); renderWorkers(); });
    p.addEventListener('contextmenu', function (ev) { ev.preventDefault(); _workers = Math.max(2, _workers - 1); renderWorkers(); });
  }

  /* ---------- 主窗 ---------- */
  /* ---------- 窗口位置/尺寸记忆（用户令 2026-12-04：拖拽缩放+记住） ---------- */
  var LS_RECT = 'zf.ikernel.rect';
  function clampRect(r) {
    var vw = window.innerWidth || 1200, vh = window.innerHeight || 800;
    r.w = Math.max(380, Math.min(r.w, vw - 16));
    r.h = Math.max(240, Math.min(r.h, vh - 16));
    r.x = Math.max(80 - r.w, Math.min(r.x, vw - 80));  // 至少留 80px 标题栏可抓
    r.y = Math.max(0, Math.min(r.y, vh - 80));
    return r;
  }
  function loadRect() {
    try {
      var raw = localStorage.getItem(LS_RECT);
      if (!raw) return null;
      var r = clampRect(JSON.parse(raw));
      return { css: 'left:' + r.x + 'px;top:' + r.y + 'px;width:' + r.w + 'px;height:' + r.h + 'px;max-width:none;transform:none;' };
    } catch (e) { return null; }
  }
  function saveRect() {
    if (!_win) return;
    try {
      var g = _win.getBoundingClientRect();
      var r = clampRect({ x: Math.round(g.left), y: Math.round(g.top), w: Math.round(g.width), h: Math.round(g.height) });
      _win.style.left = r.x + 'px'; _win.style.top = r.y + 'px';
      _win.style.width = r.w + 'px'; _win.style.height = r.h + 'px';
      localStorage.setItem(LS_RECT, JSON.stringify(r));
    } catch (e) {}
  }
  function resetRect() {
    try { localStorage.removeItem(LS_RECT); } catch (e) {}
    if (_win && _win.parentNode) _win.parentNode.removeChild(_win);
    _win = null; _log = null;
    openKernel();
  }

  function openKernel() {
    if (_win) { _win.style.display = _win.style.display === 'none' ? '' : 'none'; return; }
    _win = document.createElement('div');
    _win.id = 'ikernel-win';
    var saved = loadRect();
    _win.style.cssText = 'position:fixed;' + (saved ? saved.css : 'left:50%;top:12%;transform:translateX(-50%);width:560px;max-width:92vw;') +
      'display:flex;flex-direction:column;background:#0d1420;border:1px solid #24344d;border-radius:12px;box-shadow:0 12px 48px rgba(0,0,0,.6);' +
      'z-index:99999;color:#dce3ec;font-size:13px;overflow:hidden;';
/* 【innerHTML豁免】纯静态窗口骨架，零插值（i内核浮动窗标题/输入区模板） */
    _win.innerHTML =
      '<div id="ikernel-head" title="拖动=移动窗口 · 双击=复位位置尺寸" style="display:flex;align-items:center;gap:8px;padding:10px 14px;background:#111b2b;cursor:move;user-select:none;flex:none;">' +
      '  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/></svg>' +
      '  <b>i内核</b>' +
      '  <span id="ikernel-team" style="color:#7ad0c8;font-size:11px;"></span>' +
      '  <span style="flex:1"></span>' +
      '  <button id="ikernel-close" style="cursor:pointer;background:none;border:none;color:#8899aa;font-size:16px;">✕</button>' +
      '</div>' +
      '<div style="padding:12px 14px;display:flex;flex-direction:column;flex:1;min-height:0;">' +
      '  <input id="ikernel-input" placeholder="输入任务直接回车派出（多行粘贴后点派出）…" style="width:100%;box-sizing:border-box;background:#111b2b;border:1px solid #24344d;border-radius:8px;color:#dce3ec;padding:8px 10px;font-size:13px;outline:none;" />' +
      '  <div style="display:flex;gap:8px;margin-top:8px;align-items:center;">' +
      '    <div id="ikernel-cards" style="flex:1;max-height:120px;overflow-y:auto;"></div>' +
      '  </div>' +
      '  <div style="display:flex;gap:8px;margin-top:8px;align-items:center;">' +
      '    <button id="ikernel-people" title="左键 +1 人 / 右键 -1 人" style="flex:none;min-width:64px;height:34px;border-radius:17px;cursor:pointer;user-select:none;' +
      '      background:#1f2937;color:#dce3ec;border:1px solid #334155;display:flex;align-items:center;justify-content:center;gap:6px;font-size:12px;">' +
      '      <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><circle cx="12" cy="8" r="3.6"/><path d="M5.5 19.5a6.5 6.5 0 0 1 13 0"/></svg>' +
      '      <b id="ikernel-n">3</b>' +
      '    </button>' +
      '    <button id="ikernel-send" style="flex:none;height:34px;padding:0 18px;border-radius:17px;cursor:pointer;' +
      '      background:#2563eb;color:#fff;border:1px solid #3b82f6;font-size:13px;">派出</button>' +
      '    <span style="flex:1"></span>' +
      '  </div>' +
      '  <div id="ikernel-log" style="margin-top:8px;flex:1;min-height:120px;overflow-y:auto;"></div>' +
      '</div>' +
      '<div id="ikernel-resize" title="拖动右下角调整大小" style="position:absolute;right:0;bottom:0;width:20px;height:20px;cursor:nwse-resize;flex:none;">' +
      '  <svg viewBox="0 0 16 16" width="14" height="14" style="position:absolute;right:2px;bottom:2px;opacity:.5;"><path d="M14 6L6 14M14 10.5l-3.5 3.5" stroke="#9aa4b2" stroke-width="1.5" stroke-linecap="round"/></svg>' +
      '</div>';
    document.body.appendChild(_win);
    _log = document.getElementById('ikernel-log');
    renderCards();
    renderWorkers();

    document.getElementById('ikernel-close').addEventListener('click', function () { _win.style.display = 'none'; });
    document.getElementById('ikernel-send').addEventListener('click', dispatchCards);
    bindWorkers();
    bindPaste();
    /* 【v0.4 #3 修复·bravo 2026-12-04】直接说话可派（用户令）：Enter=把输入内容立即派出
       （内部先成卡再 dispatchCards，与点「派出」按钮完全同链路）；粘贴多行时先整体成卡列表，
       第二次 Enter 才派——批量场景仍走卡片列表+按钮，行为不变。 */
    document.getElementById('ikernel-input').addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' && !ev.shiftKey) {
        ev.preventDefault();
        var _had = _cards.length > 0;
        inputToCard();
        if (!_had) dispatchCards();           /* 首次输入+Enter：直接派出 */
        /* _had=true（多行粘贴后）不自动派，等用户点「派出」——批量确认后再发 */
      }
    });

    /* 拖拽移动（结束落点存档）+ 双击标题栏复位 */
    (function () {
      var head = document.getElementById('ikernel-head');
      var sx = 0, sy = 0, ox = 0, oy = 0, dragging = false;
      head.addEventListener('mousedown', function (e) {
        if (e.target.tagName === 'BUTTON') return;
        dragging = true; sx = e.clientX; sy = e.clientY;
        var r = _win.getBoundingClientRect(); ox = r.left; oy = r.top;
        e.preventDefault();
      });
      document.addEventListener('mousemove', function (e) {
        if (!dragging) return;
        _win.style.left = (ox + e.clientX - sx) + 'px';
        _win.style.top = (oy + e.clientY - sy) + 'px';
        _win.style.transform = 'none';
      });
      document.addEventListener('mouseup', function () {
        if (!dragging) return;
        dragging = false; saveRect();
      });
      head.addEventListener('dblclick', function (e) {
        if (e.target.tagName === 'BUTTON') return;
        resetRect();
      });
    })();

    /* 右下角缩放手柄（结束尺寸存档，min 380x240） */
    (function () {
      var h = document.getElementById('ikernel-resize');
      var sx = 0, sy = 0, sw = 0, sh = 0, sizing = false;
      h.addEventListener('mousedown', function (e) {
        sizing = true; sx = e.clientX; sy = e.clientY;
        var r = _win.getBoundingClientRect(); sw = r.width; sh = r.height;
        e.preventDefault(); e.stopPropagation();
      });
      document.addEventListener('mousemove', function (e) {
        if (!sizing) return;
        _win.style.width = Math.max(380, sw + e.clientX - sx) + 'px';
        _win.style.height = Math.max(240, sh + e.clientY - sy) + 'px';
      });
      document.addEventListener('mouseup', function () {
        if (!sizing) return;
        sizing = false; saveRect();
      });
    })();
  }

  /* ---------- Dock 注册（图标 currentColor 跟随主题风格切换） ---------- */
  function boot() {
    if (!window.ZFDock || typeof window.ZFDock.register !== 'function') { setTimeout(boot, 300); return; }
    window.ZFDock.register({
      id: APP_ID,
      name: 'i内核',
      icon: '<svg viewBox="0 0 24 24" width="34" height="34" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round"><rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9.5" y="9.5" width="5" height="5" rx="1" fill="currentColor" stroke="none" opacity="0.45"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/></svg>',
      onClick: openKernel
    });
    if (window.ZFDock.render) { try { window.ZFDock.render(); } catch (e) {} }
  }
  boot();
})();
