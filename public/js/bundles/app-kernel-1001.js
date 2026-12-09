/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== zf-newbie-village.js ==== */

/* ============================================================
 * i新手村 · 引擎（zf-newbie-village.js）
 * 遮罩聚光 + 脉冲光环 + 弹跳引导箭头 + 课程气泡 + 村口选课面板
 * 数据源：public/data/village-courses.js → window.ZF_VILLAGE_COURSES / ZF_VILLAGE_ACTIONS
 * 暴露：window.ZFNewbieVillage = {open,start,next,prev,stop,skipAll,reset}
 * 本文件为分段落盘 A 段（样式与骨架），由 partA+partB+partC 拼接
 * ============================================================ */
(function () {
  'use strict';
  if (window.ZFNewbieVillage) return;
  var LS_KEY = 'zfNewbieVillageState.v1';
  function loadState() { try { return JSON.parse(localStorage.getItem(LS_KEY) || '{}') || {}; } catch (e) { return {}; } }
  function saveState(s) { try { localStorage.setItem(LS_KEY, JSON.stringify(s)); } catch (e) {} }

  var CSS = [
    '.zfv-gate{position:fixed;inset:0;z-index:100000;display:none;align-items:center;justify-content:center;background:rgba(8,10,18,.62);backdrop-filter:blur(6px)}',
    '.zfv-gate.show{display:flex;animation:zfvFade .35s ease}',
    '.zfv-gate-card{width:min(660px,92vw);max-height:84vh;overflow:auto;border-radius:18px;background:linear-gradient(160deg,#1b2340,#141a2e);border:1px solid rgba(120,160,255,.25);box-shadow:0 24px 80px rgba(0,0,0,.55);padding:22px 26px;color:#e8eeff;font:14px/1.65 "Microsoft YaHei",sans-serif;animation:zfvPop .45s cubic-bezier(.2,.9,.3,1.2)}',
    '.zfv-gate-card h2{margin:0 0 4px;font-size:21px;background:linear-gradient(90deg,#7ec8ff,#4da3ff);-webkit-background-clip:text;background-clip:text;color:transparent}',
    '.zfv-gate-sub{color:#9fb2d8;font-size:12.5px;margin-bottom:12px}',
    '.zfv-resume{display:flex;align-items:center;gap:10px;background:rgba(90,140,255,.12);border:1px solid rgba(120,170,255,.35);border-radius:12px;padding:9px 14px;margin-bottom:12px;font-size:13px}',
    '.zfv-lv{font-size:12px;color:#8fb0ff;margin:14px 0 6px;font-weight:700;letter-spacing:2px}',
    '.zfv-course{display:flex;gap:12px;align-items:flex-start;padding:10px 12px;border-radius:12px;border:1px solid rgba(255,255,255,.08);background:rgba(255,255,255,.04);margin-bottom:8px;cursor:pointer;transition:transform .2s,background .2s,border-color .2s}',
    '.zfv-course:hover{transform:translateX(5px);background:rgba(90,140,255,.14);border-color:rgba(120,170,255,.45)}',
    '.zfv-course .ico{font-size:20px;line-height:1.4}',
    '.zfv-course .t{font-weight:600;font-size:13.5px}',
    '.zfv-course .d{color:#9fb2d8;font-size:12px;margin-top:1px}',
    '.zfv-course .st{margin-left:auto;font-size:11px;padding:2px 9px;border-radius:99px;background:rgba(255,255,255,.08);white-space:nowrap;align-self:center}',
    '.zfv-course.done .st{background:rgba(80,220,130,.18);color:#7dffb0}',
    '.zfv-gate-ft{display:flex;gap:10px;margin-top:14px;align-items:center}',
    '.zfv-gate-ft .sp{flex:1}',
    '.zfv-root{position:fixed;inset:0;z-index:100010;display:none;pointer-events:none;font:14px/1.7 "Microsoft YaHei",sans-serif}',
    '.zfv-root.show{display:block}',
    '.zfv-spot{position:fixed;pointer-events:none;border-radius:14px;box-shadow:0 0 0 200vmax rgba(6,9,18,.58);border:2px solid rgba(120,180,255,.9);transition:all .38s cubic-bezier(.4,.1,.2,1);display:none}',
    '.zfv-ring{position:fixed;pointer-events:none;border-radius:50%;border:2.5px solid rgba(126,200,255,.85);display:none;animation:zfvPulse 1.6s ease-out infinite}',
    '.zfv-arrow{position:fixed;width:0;height:0;pointer-events:none;display:none;filter:drop-shadow(0 3px 8px rgba(0,0,0,.45));animation:zfvBob 1s ease-in-out infinite;z-index:100012}',
    '.zfv-arrow.up{border-left:13px solid transparent;border-right:13px solid transparent;border-bottom:20px solid #57b6ff}',
    '.zfv-arrow.down{border-left:13px solid transparent;border-right:13px solid transparent;border-top:20px solid #57b6ff}',
    '.zfv-arrow.left{border-top:13px solid transparent;border-bottom:13px solid transparent;border-right:20px solid #57b6ff}',
    '.zfv-arrow.right{border-top:13px solid transparent;border-bottom:13px solid transparent;border-left:20px solid #57b6ff}',
    '.zfv-bubble{position:fixed;width:min(360px,86vw);background:linear-gradient(165deg,rgba(24,32,58,.97),rgba(16,22,40,.97));border:1px solid rgba(120,160,255,.4);border-radius:16px;padding:15px 18px;color:#eaf1ff;box-shadow:0 18px 50px rgba(0,0,0,.5);display:none;z-index:100011;pointer-events:auto;animation:zfvPop .4s cubic-bezier(.2,.9,.3,1.15)}',
    '.zfv-bubble .hd{display:flex;align-items:center;gap:8px;margin-bottom:5px}',
    '.zfv-bubble .hd .ct{font-size:11px;color:#8fb0ff;background:rgba(120,160,255,.15);padding:1px 8px;border-radius:99px}',
    '.zfv-bubble .hd .x{margin-left:auto;cursor:pointer;color:#9fb2d8;font-size:15px;padding:0 4px;line-height:1}',
    '.zfv-bubble .hd .x:hover{color:#fff}',
    '.zfv-bubble .tt{font-size:15px;font-weight:700;margin-bottom:4px}',
    '.zfv-bubble .ct2{font-size:13px;color:#c6d4f2;word-break:break-all}',
    '.zfv-bubble .tip{margin-top:8px;font-size:12px;color:#ffd98a;background:rgba(255,200,90,.08);border-left:3px solid #ffc85a;padding:5px 9px;border-radius:0 8px 8px 0}',
    '.zfv-bubble .ft{display:flex;align-items:center;gap:8px;margin-top:12px}',
    '.zfv-dots{display:flex;gap:5px}',
    '.zfv-dots i{width:7px;height:7px;border-radius:50%;background:rgba(255,255,255,.22);transition:.25s}',
    '.zfv-dots i.on{background:#57b6ff;transform:scale(1.3)}',
    '.zfv-bubble .sp{flex:1}',
    '.zfv-btn{cursor:pointer;border:none;border-radius:9px;padding:6px 15px;font-size:13px;font-weight:600;color:#fff;background:linear-gradient(135deg,#4da3ff,#2f7fe8);transition:transform .18s,box-shadow .18s;pointer-events:auto}',
    '.zfv-btn:hover{transform:translateY(-1px);box-shadow:0 6px 16px rgba(77,163,255,.4)}',
    '.zfv-btn.ghost{background:rgba(255,255,255,.08);font-weight:400;color:#c6d4f2}',
    '.zfv-btn.finish{background:linear-gradient(135deg,#43d98a,#2bb673)}',
    '@keyframes zfvFade{from{opacity:0}to{opacity:1}}',
    '@keyframes zfvPop{from{opacity:0;transform:scale(.9) translateY(14px)}to{opacity:1;transform:none}}',
    '@keyframes zfvPulse{0%{opacity:.9;transform:scale(.6)}100%{opacity:0;transform:scale(1.8)}}',
    '@keyframes zfvBob{0%,100%{transform:translateY(0)}50%{transform:translateY(7px)}}'
  ].join('');

  var styleEl = document.createElement('style');
  styleEl.id = 'zfv-style';
  styleEl.textContent = CSS;
  document.head.appendChild(styleEl);

  /* ============================================================
   * B 段：引导步骤引擎（遮罩聚光/箭头/气泡）
   * ============================================================ */
  var root, spot, ring, arrow, bubble;
  function ensureDom() {
    if (root) return;
    root = document.createElement('div');
    root.className = 'zfv-root';
    root.innerHTML = '<div class="zfv-spot"></div><div class="zfv-ring"></div><div class="zfv-arrow"></div><div class="zfv-bubble"></div>';
    document.body.appendChild(root);
    spot = root.querySelector('.zfv-spot');
    ring = root.querySelector('.zfv-ring');
    arrow = root.querySelector('.zfv-arrow');
    bubble = root.querySelector('.zfv-bubble');
    bubble.addEventListener('click', function (ev) {
      var t = ev.target.closest ? ev.target.closest('[data-zfv-act]') : null;
      if (!t) return;
      var act = t.getAttribute('data-zfv-act');
      if (act === 'next') next();
      else if (act === 'prev') prev();
      else if (act === 'exit') stop(false, true);
      else if (act === 'finish') stop(true);
    });
  }

  var cur = null, curIdx = 0, courseDoneSet = {}, onExitCb = null;
  function setCourseDone(id) {
    courseDoneSet[id] = true;
    var st = loadState();
    st.done = Object.keys(courseDoneSet);
    saveState(st);
  }
  function markStarted(courseId) {
    var st = loadState();
    st.started = st.started || {};
    st.started[courseId] = Date.now();
    st.lastCourse = courseId;
    saveState(st);
  }
  function clearFx() {
    [spot, ring, arrow].forEach(function (el) { if (el) el.style.display = 'none'; });
  }

  function placeArrow(rect, dir) {
    if (!dir || dir === 'none') { arrow.style.display = 'none'; return; }
    if (dir === 'auto') dir = 'up';
    var m = 8, aw = 26, ah = 20, x, y;
    if (dir === 'up') { x = rect.left + rect.width / 2 - aw; y = rect.top - ah - m; }
    else if (dir === 'down') { x = rect.left + rect.width / 2 - aw; y = rect.bottom + m; }
    else if (dir === 'left') { x = rect.left - 20 - m; y = rect.top + rect.height / 2 - 13; }
    else { x = rect.right + m; y = rect.top + rect.height / 2 - 13; }
    x = Math.max(4, Math.min(x, window.innerWidth - 44));
    y = Math.max(4, Math.min(y, window.innerHeight - 32));
    arrow.className = 'zfv-arrow ' + dir;
    arrow.style.cssText = 'display:block;left:' + x + 'px;top:' + y + 'px;';
  }

  function renderStep() {
    ensureDom();
    var step = cur.steps[curIdx];
    if (!step) { finishCourse(); return; }
    root.classList.add('show');
    clearFx();
    if (step.action) {
      try { if (window.ZF_VILLAGE_ACTIONS) window.ZF_VILLAGE_ACTIONS.exec(step.action, { step: step, course: cur }); } catch (e) {}
    }
    var el = step.target ? document.querySelector(step.target) : null;
    var ok = el && el.getBoundingClientRect;
    if (ok) {
      var r = el.getBoundingClientRect();
      var pad = 8;
      var x = Math.max(6, r.left - pad), y = Math.max(6, r.top - pad);
      var w = Math.min(window.innerWidth - x - 6, r.width + pad * 2);
      var h = Math.min(window.innerHeight - y - 6, r.height + pad * 2);
      spot.style.cssText = 'display:block;left:' + x + 'px;top:' + y + 'px;width:' + w + 'px;height:' + h + 'px;';
      var cx = x + w / 2, cy = y + h / 2;
      var s = Math.max(r.width, 54) * 1.18;
      ring.style.cssText = 'display:block;left:' + (cx - s / 2) + 'px;top:' + (cy - s / 2) + 'px;width:' + s + 'px;height:' + s + 'px;';
      placeArrow(r, step.arrow);
      setTimeout(function () {
        var r2 = el.getBoundingClientRect();
        if (r2.left !== r.left || r2.top !== r.top) renderStep();
      }, 420);
    } else {
      spot.style.display = 'none'; ring.style.display = 'none'; arrow.style.display = 'none';
    }
    renderBubble(step, ok ? el.getBoundingClientRect() : null);
  }

  function renderBubble(step, rect) {
    var bw = Math.min(360, window.innerWidth * 0.86);
    var x, y;
    if (rect) {
      x = rect.right + 18;
      if (x + bw > window.innerWidth - 10) x = Math.max(10, rect.left - bw - 18);
      y = Math.min(Math.max(10, rect.top - 12), window.innerHeight - 230);
    } else { x = (window.innerWidth - bw) / 2; y = window.innerHeight * 0.3; }
    x = Math.max(8, Math.min(x, window.innerWidth - bw - 8));
    var n = cur.steps.length, last = curIdx >= n - 1;
    var dots = '';
    for (var i = 0; i < n; i++) dots += '<i class="' + (i === curIdx ? 'on' : '') + '"></i>';
    var isInput = step.advance === 'input';
    var mainLabel = last ? (isInput ? '我已完成 ✓' : '完成 ✓') : (isInput ? '我已发送，继续 →' : '下一步');
    bubble.innerHTML =
      '<div class="hd"><span class="ct">' + cur.title + '</span><span class="x" data-zfv-act="exit" title="退出教程（进度已保存）">✕</span></div>' +
      '<div class="tt">' + (cur.icon ? cur.icon + ' ' : '') + step.title + '</div>' +
      '<div class="ct2">' + step.content + '</div>' +
      (step.tip ? '<div class="tip">💡 ' + step.tip + '</div>' : '') +
      '<div class="ft"><span class="zfv-dots">' + dots + '</span><span class="sp"></span>' +
      (curIdx > 0 ? '<button class="zfv-btn ghost" data-zfv-act="prev">上一步</button>' : '') +
      '<button class="zfv-btn' + (last ? ' finish' : '') + '" data-zfv-act="' + (last ? 'finish' : 'next') + '">' + mainLabel + '</button></div>';
    bubble.style.cssText = 'display:block;left:' + x + 'px;top:' + y + 'px;width:' + bw + 'px;';
  }

  function next() { curIdx++; if (curIdx >= cur.steps.length) finishCourse(); else renderStep(); }
  function prev() { if (curIdx > 0) { curIdx--; renderStep(); } }
  function finishCourse() { stop(true); }
  function start(course, onExit) {
    if (!course || !course.steps || !course.steps.length) return;
    cur = course; curIdx = 0; onExitCb = onExit || null;
    markStarted(course.id);
    renderStep();
  }
  function stop(markDone, silent) {
    if (root) { root.classList.remove('show'); clearFx(); if (bubble) bubble.style.display = 'none'; }
    if (markDone && cur) setCourseDone(cur.id);
    cur = null;
    if (!silent && onExitCb) { var cb = onExitCb; onExitCb = null; cb(); }
  }

  /* ============================================================
   * C 段：村口选课面板 + dock 注册 + 首次自动弹出 + 启动
   * ============================================================ */
  function courseList() {
    var list = window.ZF_VILLAGE_COURSES || [];
    var st = loadState();
    (st.done || []).forEach(function (id) { courseDoneSet[id] = true; });
    return list;
  }

  function openGate() {
    ensureDom();
    var list = courseList();
    if (!list.length) return;
    var st = loadState();
    var basic = list.filter(function (c) { return c.level !== 'advanced'; });
    var adv = list.filter(function (c) { return c.level === 'advanced'; });
    function row(c) {
      var done = courseDoneSet[c.id];
      return '<div class="zfv-course' + (done ? ' done' : '') + '" data-zfv-course="' + c.id + '">' +
        '<span class="ico">' + (c.icon || '📘') + '</span>' +
        '<span><div class="t">' + c.title + '</div><div class="d">' + (c.desc || '') + '</div></span>' +
        '<span class="st">' + (done ? '已完成 ✓' : (st.started && st.started[c.id] ? '继续学 →' : '开始 →')) + '</span></div>';
    }
    var resumeHtml = '';
    var lastId = st.lastCourse;
    if (lastId && !courseDoneSet[lastId]) {
      var lc = null; list.forEach(function (c) { if (c.id === lastId) lc = c; });
      if (lc) resumeHtml = '<div class="zfv-resume">📌 上次学到 <b>' + lc.title + '</b>，随时继续。<button class="zfv-btn" style="margin-left:auto;padding:3px 12px" data-zfv-course="' + lc.id + '">继续学</button></div>';
    }
    var gate = document.createElement('div');
    gate.className = 'zfv-gate show';
    gate.innerHTML =
      '<div class="zfv-gate-card">' +
      '<h2>🏝️ 欢迎来到 i新手村</h2>' +
      '<div class="zfv-sub">10 节互动课带你玩转朱峰智能体 · 每课 1 分钟 · 进度自动保存 · 随时可退出</div>' +
      resumeHtml +
      '<div class="zfv-lv">—— 新手篇 · 7 课 ——</div>' + basic.map(row).join('') +
      '<div class="zfv-lv">—— 进阶篇 · 3 课 ——</div>' + adv.map(row).join('') +
      '<div class="zfv-gate-ft"><button class="zfv-btn finish" data-zfv-act="gate-start-first">🚀 从第一课开始</button>' +
      '<span class="sp"></span><button class="zfv-btn ghost" data-zfv-act="gate-close">暂时跳过，直接用</button></div></div>';
    document.body.appendChild(gate);
    gate.addEventListener('click', function (ev) {
      var t = ev.target.closest ? ev.target.closest('[data-zfv-act],[data-zfv-course]') : null;
      if (!t) return;
      var cid = t.getAttribute('data-zfv-course');
      var act = t.getAttribute('data-zfv-act');
      if (cid) {
        var pick = null; list.forEach(function (c) { if (c.id === cid) pick = c; });
        if (pick) { gate.remove(); start(pick, function () { setTimeout(openGate, 350); }); }
      } else if (act === 'gate-start-first') {
        gate.remove();
        var first = null; list.forEach(function (c) { if (!first && c.level !== 'advanced' && !courseDoneSet[c.id]) first = c; });
        if (!first) first = basic[0];
        start(first, function () { setTimeout(openGate, 350); });
      } else if (act === 'gate-close') {
        gate.remove();
        var stt = loadState(); stt.gateClosed = Date.now(); saveState(stt);
      }
    });
    var stc = loadState(); stc.gateOpened = Date.now(); stc.lastCourse = cur ? cur.id : st.lastCourse; saveState(stc);
  }

  /* ---------- 暴露 API ---------- */
  var ZFNewbieVillage = {
    open: openGate,
    start: function (courseId) {
      var list = courseList();
      var pick = null;
      list.forEach(function (c) { if (c.id === courseId || c.title === courseId) pick = c; });
      if (!pick && list.length) pick = list[0];
      if (pick) start(pick);
    },
    next: function () { next(); },
    prev: function () { prev(); },
    stop: function () { stop(true); },
    skipAll: function () {
      var list = courseList();
      list.forEach(function (c) { courseDoneSet[c.id] = true; });
      var st = loadState();
      st.done = Object.keys(courseDoneSet);
      st.skipped = Date.now();
      saveState(st);
      stop(false);
      document.querySelectorAll('.zfv-gate').forEach(function (g) { g.remove(); });
    },
    reset: function () { try { localStorage.removeItem(LS_KEY); } catch (e) {} courseDoneSet = {}; }
  };
  window.ZFNewbieVillage = ZFNewbieVillage;

  window.addEventListener('resize', function () { if (cur) renderStep(); });

  /* ---------- Esc 键随时退出（charlie 互审修复：课程=保存进度退出；村口=记 gateClosed 防打扰） ---------- */
  document.addEventListener('keydown', function (e) {
    if (e.key !== 'Escape' && e.keyCode !== 27) return;
    var g = document.querySelector('.zfv-gate');
    if (g) {
      g.remove();
      var stg = loadState(); stg.gateClosed = Date.now(); saveState(stg);
      return;
    }
    if (cur) stop(false, true);
  });

  /* ---------- i无限桌面注册 ---------- */
  function registerDock(retries) {
    if (window.ZFDockBridge && typeof window.ZFDockBridge.register === 'function') {
      try {
        window.ZFDockBridge.register({
          id: 'newbie-village',
          name: 'i新手村',
          icon: '<svg class="zf-svg" viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 4.2 4.6.5-3.4 3.1.9 4.5L12 13l-4 2.3.9-4.5L5.5 7.7l4.6-.5z"/><path d="M5 19.5c2.2 1.2 4.6 1.8 7 1.8s4.8-.6 7-1.8"/></svg>',
          title: 'i新手村：新手引导教程（随时可看、可跳过）',
          onClick: function () { ZFNewbieVillage.open(); }
        });
        return true;
      } catch (e) { console.warn('[i新手村] dock 注册失败', e); }
    }
    if ((retries || 0) < 60) setTimeout(function () { registerDock((retries || 0) + 1); }, 500);
    return false;
  }

  /* ---------- 不自动弹出（2026-12-08 用户令：新手村默认不出现，点 Dock「i新手村」图标才打开，防止阻挡） ---------- */
  function boot() {
    registerDock(0);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
;

/* ==== app-ikernel.js ==== */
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
;

/* ==== zf-app-trustee.js ==== */
/* ============================================================
 * zf-app-trustee.js - i托管（P2：Dock 图标 + 唯一开关 + 简报面板）
 * 依策划案 private/记忆/策划案-i托管-20261115.md v1.7 + P2 收口裁决：
 *  - 唯一开关哲学：开=AI 全自动；关=人类接手（关→开是熔断唯一解除路径）
 *  - 简报真源：GET /api/trustee/status（服务端内存态，trustee.json 为落盘镜像）
 *  - P2 收口铁律：工程进度≥95 且 审核>90 才可收口；否则 LLM 双分数分带
 *    （<60 重做 / 60-94 优化/验证）→ 宏命令库自动派小镇团队成员，失败转人工
 * 后端：server/routes/mixin_trustee.py + server/trustee_llm_review.py
 * ============================================================ */
(function () {
  'use strict';

  var API_STATUS = '/api/trustee/status';
  var API_CONFIG = '/api/trustee/config';

  var ICON = '<svg viewBox="0 0 24 24" width="34" height="34" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/><circle cx="12" cy="12" r="0.6" fill="currentColor"/></svg>';

  /* ---------- 面板 DOM ---------- */
  var panelEl = null;
  /* 打开期间 30s 轻量轮询（面板关了就只查可见性不 fetch，前台保持轻） */
  var pollTimer = null;

  function ensurePanel() {
    if (panelEl && document.body.contains(panelEl)) return panelEl;
    panelEl = document.createElement('div');
    panelEl.id = 'zfTrusteePanel';
    /* 用户要求：默认左侧中间（不挡右侧弹窗），且可拖拽（localStorage 持久化位置） */
    var saved = null;
    try { saved = JSON.parse(localStorage.getItem('zfTrusteePos') || 'null'); } catch (e) { saved = null; }
    var left = (saved && typeof saved.left === 'number') ? saved.left : 16;
    var top = (saved && typeof saved.top === 'number')
      ? saved.top : Math.max(12, Math.round(window.innerHeight * 0.5 - 180));
    var _tl = false;
    try { _tl = (document.documentElement.getAttribute('data-theme') === 'light'); } catch (e) {}
    panelEl.style.cssText = 'position:fixed;left:' + left + 'px;top:' + top + 'px;width:300px;max-height:60vh;' +
      (_tl
        ? 'overflow:auto;background:rgba(248,250,253,.98);color:#1f2430;border:1px solid #d8dfe9;'
        : 'overflow:auto;background:rgba(20,22,30,.96);color:#d8dce6;border:1px solid rgba(120,140,255,.35);') +
      'border-radius:4px;padding:12px 14px;font-size:13px;line-height:1.6;z-index:99999;' +
      'box-shadow:none;outline:none;display:none;font-family:inherit;';
    document.body.appendChild(panelEl);
    enableDrag(panelEl);
    return panelEl;
  }

  /* 拖拽：按住面板标题区（前 40px 高度内）移动；越界钳制；位置落 localStorage */
  function enableDrag(p) {
    p.addEventListener('mousedown', function (e) {
      if (p.style.display !== 'block') return;
      var rect = p.getBoundingClientRect();
      /* 只有标题条（面板顶部 40px）可拖，正文可正常选中复制 */
      if (e.clientY - rect.top > 40) return;
      if (e.target.tagName === 'BUTTON') return; /* 不干扰关闭/开关按钮 */
      var dx = e.clientX - rect.left, dy = e.clientY - rect.top;
      function onMove(ev) {
        var L = Math.max(0, Math.min(window.innerWidth - 60, ev.clientX - dx));
        var T = Math.max(0, Math.min(window.innerHeight - 40, ev.clientY - dy));
        p.style.left = L + 'px';
        p.style.top = T + 'px';
      }
      function onUp() {
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
        try {
          localStorage.setItem('zfTrusteePos', JSON.stringify(
            { left: parseInt(p.style.left, 10), top: parseInt(p.style.top, 10) }));
        } catch (err) { /* 隐私模式等存不了就算了 */ }
      }
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
      e.preventDefault();
    });
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  function fmtTime(ts) {
    if (!ts) return '-';
    var d = new Date(ts * 1000);
    function p(n) { return n < 10 ? '0' + n : n; }
    return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  function stateBadge(s) {
    var c = { running: '#6cf', streaming: '#6cf', tool_running: '#fa0', waiting_user: '#f80',
      queued: '#99f', waiting: '#99f', done: '#5c5', failed: '#f55', cancelled: '#888', stale: '#a6a' }[s] || '#888';
    var zh = { waiting: '排队中', queued: '排队中', running: '进行中', streaming: '输出中',
      tool_running: '工具执行中', waiting_user: '等待用户', done: '已完成', failed: '失败',
      cancelled: '已取消', stale: '已停·转人工' }[s] || (s || '?');
    return '<span style="color:' + c + ';font-weight:bold">' + esc(zh) + '</span>';
  }

  /* 双分数徽章（对照铁律门槛着色：进度≥95 达标；审核>90 达标——与后端铁律完全一致） */
  function scoreBadge(label, v, pass, gt) {
    if (v == null) return '<span style="color:#667" title="本轮审批未给出该分数">' + label + '?</span>';
    var ok = gt ? (v > pass) : (v >= pass);
    var c = ok ? '#5c5' : (v >= 60 ? '#f80' : '#f55');
    return '<span style="color:' + c + ';font-weight:bold" title="' + label +
      ' ' + v + '分（门槛：' + (gt ? '>' : '≥') + pass + '）">' + label + v + '</span>';
  }

  /* 简报折叠状态（面板关闭即重置为折叠，符合"打开先看摘要"习惯） */
  var briefOpen = false;
  /* 迷你条（最小化为一排）状态：localStorage 持久化，长期挂机友好 */
  function isMini() { try { return localStorage.getItem('zfTrusteeMini') === '1'; } catch (e) { return false; } }
  function setMini(v) { try { localStorage.setItem('zfTrusteeMini', v ? '1' : '0'); } catch (e) {} }

  function render(st) {
    var p = ensurePanel();
    var enabled = !!st.enabled, fused = !!st.fused;
    var pp = st.progress_pass || 95, rp = st.review_pass || 90;
    var switchTxt = enabled ? '关闭（人类接手）' : '开启（AI 全自动）';
    var swColor = enabled ? '#e55' : '#5b5';
    var html = '';
    /* ---- 迷你条模式：整面板只剩一条极窄状态行（用户要求：最小化更小、宽度不太宽）。
     * 图标语义（用户反馈"最小化/还原按钮反了"修复）：完整面板显示「—」=点了变小；
     * 迷你条显示「❐」=点了还原。「✕」=关面板（后台托管不受影响）。 ---- */
    if (isMini()) {
      var mStat = enabled
        ? '<span style="color:#5c5;font-weight:bold">● 托管中</span>'
        : '<span style="color:#889">○ 未托管</span>';
      if (fused) mStat = '<span style="color:#f55;font-weight:bold">■ 已熔断</span>';
      var mBits = [];
      if (st.pool_enabled === false) mBits.push('<span style="color:#f80">池关</span>');
      var mErr = (st.brief || []).filter(function (b) { return b.level === 'error' || b.level === 'warn'; }).length;
      if (mErr) mBits.push('<span style="color:#f80;font-weight:bold">报' + mErr + '</span>');
      if (st.team_today) mBits.push('派团<span style="color:#8cf;font-weight:bold">' + st.team_today + '</span>');
      mBits.push('巡查' + (st.poll_count || 0));
      html += '<div style="display:flex;align-items:center;gap:8px;font-size:12px;white-space:nowrap;cursor:move" id="zfTrusteeMiniBar" title="' +
        mStat.replace(/<[^>]+>/g, '') + '｜巡查' + (st.poll_count || 0) + '次｜最近' + fmtTime(st.last_poll_at) + '。点击「❐」还原面板">' +
        '<span id="zfTrusteeMiniState">' + mStat + '</span>' +
        '<span style="color:#667">' + mBits.join('·') + '</span>' +
        '<span style="flex:1"></span>' +
        '<button id="zfTrusteeMini" title="还原完整面板" style="border:none;background:transparent;color:#889;cursor:pointer;padding:2px;display:flex">' +
        '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><rect x="8" y="8" width="12" height="12" rx="1"/><path d="M16 4H5a1 1 0 0 0-1 1v11"/></svg></button>' +
        '<button id="zfTrusteeClose" title="关闭面板" style="border:none;background:transparent;color:#889;cursor:pointer;padding:2px;display:flex">' +
        '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button></div>';
    } else {
    /* 标题条：title(拖) + [最小化] [关闭]。 */
    html += '<div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px">' +
      '<b style="color:#aabfff;display:flex;align-items:center;gap:6px">' +
      '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l8 3v5c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V6z"/></svg>' +
      'i托管</b>' +
      '<span style="color:#556;font-size:10px;cursor:move" title="按住此处拖动面板">⠿ 拖动</span>' +
      '<span style="display:flex;align-items:center;gap:4px">' +
      '<button id="zfTrusteeMini" title="最小化为一排（长期挂机）" style="border:none;background:transparent;color:#889;cursor:pointer;padding:2px;display:flex">' +
      '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M5 12h14"/></svg>' +
      '</button>' +
      '<button id="zfTrusteeClose" title="关闭面板" style="border:none;background:transparent;color:#889;cursor:pointer;padding:2px;display:flex">' +
      '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M6 6l12 12M18 6L6 18"/></svg></button></span></div>';
    /* 唯一开关 */
    html += '<button id="zfTrusteeSwitch" style="width:100%;border:1px solid ' + swColor +
      ';background:transparent;color:' + swColor + ';border-radius:8px;padding:8px;cursor:pointer;' +
      'font-size:14px;font-weight:bold;display:flex;align-items:center;justify-content:center;gap:8px">' +
      (enabled
        ? '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M8 5v14M16 5v14"/></svg>'
        : '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="M7 4l13 8-13 8z"/></svg>') +
      switchTxt + '</button>';
    if (fused) {
      html += '<div style="margin-top:8px;padding:8px;color:#f55;border:1px solid rgba(255,120,120,.6);border-radius:2px">■ 已熔断转人工。关闭→重新开启开关即解除（唯一解除路径）</div>';
    }
    /* 铁律门槛行（P2 收口裁决） */
    html += '<div style="margin-top:8px;color:#99a;font-size:12px">收口门槛：进度 <b style="color:#aabfff">≥' + (pp) + '</b> 且 审核 <b style="color:#aabfff">&gt;' + (rp) + '</b>｜低于60 自动重做｜宏命令 ' +
      (st.macros || []).filter(function (m) { return m.enabled; }).length + '/' + (st.macros || []).length + ' 启用</div>';
    /* 状态行 */
    html += '<div style="margin-top:4px;color:#99a;font-size:12px">巡查 ' + (st.poll_count || 0) + ' 次｜最近 ' +
      fmtTime(st.last_poll_at) + '｜池开关 ' + (st.pool_enabled === true ? '开' : st.pool_enabled === false ? '<span style="color:#f80">关（降级只读）</span>' : '?') +
      '｜已见任务 ' + (st.seen_count || 0) +
      '｜重派 ' + ((st.redispatch_count || 0)) + ' 次｜派团 <b style="color:#8cf">' + (st.team_today || 0) +
      (st.team_daily_cap != null ? '/' + st.team_daily_cap : '') + '</b>' +
      (st.team_enabled === false ? '<span style="color:#f80">（派团已关）</span>' : '') + '</div>';
    if (st.pool_enabled === false) {
      html += '<div style="color:#f80;margin-top:4px">⚠ 对话池已关闭，托管降级只读对账模式（无告警失明防护已生效）</div>';
    }
    /* 在途任务（含最近一次审批双分数） */
    var recent = st.seen_recent || [];
    if (recent.length) {
      html += '<div style="margin-top:10px;color:#aabfff;font-weight:bold">在途 / 最近任务</div>';
      recent.forEach(function (t) {
        var sc = '';
        if (t.progress != null || t.review != null) {
          sc = '<span style="flex-shrink:0;font-size:11px">' +
            scoreBadge('进度', t.progress, pp, false) + ' ' + scoreBadge('审核', t.review, rp, true) + '</span>';
        }
        html += '<div style="display:flex;justify-content:space-between;gap:8px;border-bottom:1px dotted #334;padding:3px 0">' +
          '<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;cursor:help" title="标题原文：' + esc(t.title || t.turn_id) + '\n任务ID：' + esc(t.turn_id) + '">' +
          esc(t.title || t.turn_id) + '</span>' +
          '<span style="flex-shrink:0">' + sc + stateBadge(t.state) + '</span></div>';
      });
    }
    /* 派出团队（P2.2 宏命令自动派小镇成员工单台账，最近 5 条） */
    var jobs = st.team_jobs_recent || [];
    if (jobs.length) {
      html += '<div style="margin-top:10px;color:#aabfff;font-weight:bold">已派团队成员</div>';
      jobs.slice(0, 5).forEach(function (j) {
        var dzh = { adopt: '收口', dispatch_verify: '验证', dispatch_optimize: '优化', redo: '重做', escalate_human: '转人工' }[j.decision] || j.decision;
        html += '<div style="display:flex;justify-content:space-between;gap:8px;border-bottom:1px dotted #334;padding:3px 0;font-size:12px;cursor:help" title="工单 ' + esc(j.job_id) + '\n任务：' + esc(j.title) + '\n理由：' + esc(j.reason || '') + '">' +
          '<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap"><b style="color:#8cf">' + esc(j.role) + '</b>·' + esc(dzh) + ' ' + esc(j.title) + '</span>' +
          '<span style="flex-shrink:0;color:#667">' + fmtTime(j.ts) + '</span></div>';
      });
    }
    /* 简报（默认折叠，点击标题展开/收起；一键复制按钮方便贴给 AI） */
    var brief = st.brief || [];
    if (brief.length) {
      var briefLines = brief.slice(0, 20).map(function (b) {
        var lc = { warn: '#f80', error: '#f55' }[b.level] || '#aab';
        return '<div style="color:' + lc + '">' + fmtTime(b.ts) + ' ' + esc(b.line) + '</div>';
      }).join('');
      html += '<div style="margin-top:10px;display:flex;align-items:center;gap:10px">' +
        '<span id="zfTrusteeBriefToggle" style="color:#aabfff;font-weight:bold;cursor:pointer;user-select:none">' +
        (briefOpen ? '▾' : '▸') + ' 简报（' + brief.length + ' 条）</span>' +
        '<button id="zfTrusteeCopy" title="复制全部简报文本" style="border:1px solid #556;background:transparent;color:#99a;cursor:pointer;border-radius:4px;padding:1px 8px;font-size:11px;display:flex;align-items:center;gap:4px">' +
        '<svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"><rect x="9" y="9" width="11" height="11" rx="1"/><path d="M5 15V5a1 1 0 0 1 1-1h10"/></svg>复制</button></div>';
      if (briefOpen) html += '<div style="margin-top:4px">' + briefLines + '</div>';
    }
    /* 托管中：旋转动画指示器（一眼看出在巡查）；关闭则不转 */
    var style = document.getElementById('zfTrusteeStyle');
    if (!style) {
      style = document.createElement('style');
      style.id = 'zfTrusteeStyle';
      style.textContent =
        '@keyframes zfTrusteeSpin{to{transform:rotate(360deg)}}' +
        '.zfTrusteeSpin{animation:zfTrusteeSpin 1.2s linear infinite}';
      document.head.appendChild(style);
    }
    if (enabled) {
      html = html.replace('i托管</b>',
        '<svg class="zfTrusteeSpin" viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="#5c5" stroke-width="2.4" stroke-linecap="round"><path d="M12 3a9 9 0 1 0 9 9"/></svg> 托管巡查中</b>');
    }
    } /* end else（非迷你条模式） */
    /* 迷你条模式：压缩为极窄小条（用户要求：最小化的时候更小、宽度不太宽） */
    if (isMini()) {
      p.style.width = 'auto'; p.style.maxWidth = '280px'; p.style.maxHeight = 'none'; p.style.padding = '4px 10px'; p.style.overflow = 'visible'; p.style.fontSize = '12px';
    } else {
      p.style.width = '300px'; p.style.maxWidth = 'none'; p.style.maxHeight = '60vh'; p.style.padding = '12px 14px'; p.style.overflow = 'auto'; p.style.fontSize = '13px';
    }
    p.innerHTML = html;
    p.style.display = 'block';
    var closeBtn = p.querySelector('#zfTrusteeClose');
    if (closeBtn) closeBtn.addEventListener('click', function () { p.style.display = 'none'; });
    var miniBtn = p.querySelector('#zfTrusteeMini');
    function toggleMini() { setMini(!isMini()); refresh(true); }
    if (miniBtn) miniBtn.addEventListener('click', toggleMini);
    var sw = p.querySelector('#zfTrusteeSwitch');
    if (sw) sw.addEventListener('click', function () {
      /* 即时反馈：点击后立即禁用按钮+显示"切换中…"，避免后端响应慢时像卡死 */
      sw.disabled = true;
      sw.style.opacity = '0.5';
      sw.style.cursor = 'wait';
      sw.innerHTML = '<span>⏳ 切换中…（正在通知后台，请稍候 1~2 秒）</span>';
      toggleSwitch(!enabled, function () { refresh(true); });
    });
    var bt = p.querySelector('#zfTrusteeBriefToggle');
    if (bt) bt.addEventListener('click', function () { briefOpen = !briefOpen; refresh(); });
    var cp = p.querySelector('#zfTrusteeCopy');
    if (cp) cp.addEventListener('click', function () {
      var txt = (st.brief || []).map(function (b) {
        return fmtTime(b.ts) + ' ' + b.line;
      }).join('\n');
      function ok() { if (window.showToast) showToast('简报已复制到剪贴板', 'ok'); }
      try {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(txt).then(ok).catch(function () { fallbackCopy(txt); ok(); });
        } else { fallbackCopy(txt); ok(); }
      } catch (e) { fallbackCopy(txt); ok(); }
    });
  }

  function fallbackCopy(txt) {
    var ta = document.createElement('textarea');
    ta.value = txt;
    ta.style.cssText = 'position:fixed;left:-9999px;top:0';
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); } catch (e) { /* 忽略 */ }
    document.body.removeChild(ta);
  }

  function toggleSwitch(enabled, done) {
    try {
      fetch(API_CONFIG, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ enabled: enabled })
      }).then(function (r) { return r.json(); }).then(function (j) {
        if (window.showToast) showToast(j.ok ? (enabled ? 'i托管开启：AI 全自动接管' : 'i托管关闭：人类接手') : '操作失败', j.ok ? 'ok' : 'err');
        if (done) done();
      }).catch(function () {
        if (window.showToast) showToast('请求失败（后端未重启或不可达）', 'err');
      });
    } catch (e) {
      if (window.showToast) showToast('请求异常: ' + e.message, 'err');
    }
  }

  function refresh(force) {
    try {
      fetch(API_STATUS).then(function (r) { return r.json(); }).then(function (j) {
        if (j && j.ok) {
          /* 轮询护栏：面板已关就不 render（防止后台轮询把用户关掉的面板又顶开）；
             force=用户主动动作（点 Dock/切迷你）才强制渲染 */
          var vis = panelEl && panelEl.style.display === 'block';
          if (force || vis) render(j);
        }
        else if (force && window.showToast) showToast('i托管后端未就绪（需重启服务加载新模块）', 'warn');
      }).catch(function () {
        if (force && window.showToast) showToast('i托管后端未就绪（需重启服务加载新模块）', 'warn');
      });
    } catch (e) { /* 静默：面板未打开时不打扰 */ }
  }

  /* 打开期间 30s 轻量轮询：面板可见才 fetch；关了只做空可见性判断（前台保持轻） */
  function ensurePollTimer() {
    if (pollTimer) return;
    pollTimer = setInterval(function () {
      if (panelEl && panelEl.style.display === 'block') refresh();
    }, 30000);
  }

  /* ---------- Dock 注册 ---------- */
  function register() {
    if (!window.ZFDock || typeof window.ZFDock.register !== 'function') return false;
    ZFDock.register({
      id: 'zf-app-trustee', name: 'i托管', icon: ICON,
      onClick: function () {
        var p = ensurePanel();
        if (p.style.display === 'block') { p.style.display = 'none'; return; }
        ensurePollTimer();
        refresh(true);
      }
    });
    return true;
  }
  var tries = 0;
  (function tryReg() {
    tries++;
    if (register()) return;
    if (tries < 20) setTimeout(tryReg, 500);
  })();
})();
;

/* ==== zf-app-chess.js ==== */
/* zf-app-chess.js — i棋 三合一面板（五子棋/象棋/围棋）
   遵循「一切皆插件」：只 window.ZFDock.register，不改 zf-app-dock.js。
   双副本纪律/缓存号：index.html 引用带 ?v=1，改代码必须 bump。 */
(function () {
  'use strict';

  var ICON = '<svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="9" cy="9" r="4.2"/><circle cx="16.5" cy="16" r="4.2"/><path d="M12 3.2l1.2 2.4 2.6.3-1.9 1.8.5 2.6-2.4-1.3-2.3 1.3.4-2.6-1.9-1.8 2.7-.3z" stroke-width="1.1"/></svg>';

  /* ---------- 状态 ---------- */
  var GAMES = {
    gomoku: { name: '五子棋', rows: 15, cols: 15, colorMe: 1, colorAi: 2 },  // 1=黑(玩家) 2=白(AI)
    cchess: { name: '象棋', rows: 10, cols: 9, colorMe: 1, colorAi: 2 },
    go: { name: '围棋9路', rows: 9, cols: 9, colorMe: 1, colorAi: 2 }         // 1=黑(玩家) 2=白(AI)
  };
  var cur = 'gomoku';
  var board = null;          // 二维数组
  var moves = [];            // 历史
  var goCapturedLast = null; // 围棋上一手提子（劫判定）
  var koPoint = null;
  var busy = false;
  var sel = null;            // 象棋选子状态 {fx,fy}
  var lastMove = null;       // 上一手 {x,y,from?}——虚影高亮用
  var sndOn = true;          // 音效开关
  var ttsOn = false;         // 语音播报开关（默认关，避免吵）
  var panel = null, canvas = null, ctx = null;
  var CELL = 40, PAD = 30;

  /* ---------- 音效（WebAudio，无外部文件） ---------- */
  var AC = null;
  function beep(freq, dur, type, vol) {
    if (!sndOn) return;
    try {
      if (!AC) AC = new (window.AudioContext || window.webkitAudioContext)();
      if (AC.state === 'suspended') AC.resume();
      var o = AC.createOscillator(), gn = AC.createGain();
      o.type = type || 'sine'; o.frequency.value = freq;
      gn.gain.setValueAtTime(vol || 0.15, AC.currentTime);
      gn.gain.exponentialRampToValueAtTime(0.001, AC.currentTime + (dur || 0.12));
      o.connect(gn); gn.connect(AC.destination);
      o.start(); o.stop(AC.currentTime + (dur || 0.12));
    } catch (e) { /* 音频不可用静默 */ }
  }
  var SFX = {
    drop: function () { beep(520, 0.09, 'triangle', 0.2); setTimeout(function(){ beep(380, 0.12, 'sine', 0.15); }, 60); },  // 落子"嗒"
    capture: function () { beep(660, 0.08, 'square', 0.12); setTimeout(function(){ beep(240, 0.18, 'sawtooth', 0.1); }, 70); }, // 提子
    win: function () { [523,659,784,1047].forEach(function(f,i){ setTimeout(function(){ beep(f,0.18,'triangle',0.18); }, i*130); }); },
    lose: function () { [400,320,240].forEach(function(f,i){ setTimeout(function(){ beep(f,0.22,'sine',0.15); }, i*160); }); }
  };
  /* ---------- 语音播报 ---------- */
  function speak(txt) {
    if (!ttsOn) return;
    try {
      if (!window.speechSynthesis) return;
      speechSynthesis.cancel();
      var u = new SpeechSynthesisUtterance(txt);
      u.lang = 'zh-CN'; u.rate = 1.1;
      speechSynthesis.speak(u);
    } catch (e) { /* 静默 */ }
  }

  /* ---------- 棋盘初始化 ---------- */
  function newBoard(game) {
    var g = GAMES[game];
    var b = [];
    for (var y = 0; y < g.rows; y++) { var row = []; for (var x = 0; x < g.cols; x++) row.push(0); b.push(row); }
    if (game === 'cchess') b = null; // 象棋由后端初始盘返回? 无状态——前端自己摆
    return b;
  }

  var CC_INIT = [
    [21,22,23,22,21,22,23,22,21],
    [ 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [ 0,26, 0, 0, 0, 0, 0,26, 0],
    [27, 0,27, 0,27, 0,27, 0,27],
    [ 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [ 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [17, 0,17, 0,17, 0,17, 0,17],
    [ 0,16, 0, 0, 0, 0, 0,16, 0],
    [ 0, 0, 0, 0, 0, 0, 0, 0, 0],
    [11,12,13,12,11,12,13,12,11]
  ];
  /* 与后端 cchess.initial_board 一致: 车马象士帅士象马车
     但后端 bottom 是 [11,12,13,12,11,...]? 前端以 (row0=黑上, row9=红下) 一致即可 */

  var CC_NAME = { 11:'帅',12:'士',13:'相',14:'马',15:'车',16:'炮',17:'兵',21:'将',22:'士',23:'象',24:'马',25:'车',26:'炮',27:'卒' };

  function reset() {
    var g = GAMES[cur];
    if (cur === 'cchess') {
      board = [
        [25,24,23,22,21,22,23,24,25],
        [0,0,0,0,0,0,0,0,0],
        [0,26,0,0,0,0,0,26,0],
        [27,0,27,0,27,0,27,0,27],
        [0,0,0,0,0,0,0,0,0],
        [0,0,0,0,0,0,0,0,0],
        [17,0,17,0,17,0,17,0,17],
        [0,16,0,0,0,0,0,16,0],
        [0,0,0,0,0,0,0,0,0],
        [15,14,13,12,11,12,13,14,15]
      ];
      /* 注意: 后端红方编码 11..17（1帅2士3象4马5车6炮7兵），黑方 21..27
         底线应为 车马象士帅士象马车 = 15,14,13,12,11,12,13,14,15 */
    } else {
      board = [];
      for (var y = 0; y < g.rows; y++) {
        var row = [];
        for (var x = 0; x < g.cols; x++) row.push(0);
        board.push(row);
      }
    }
    moves = []; koPoint = null; goCapturedLast = null; busy = false; sel = null; lastMove = null;
    setStatus(cur === 'cchess' ? '你执红先行，先点自己的棋子再点目标位置' : '你执黑先行，点击棋盘落子');
    draw();
  }

  /* ---------- 渲染 ---------- */
  function setStatus(s) { var el = document.getElementById('zfch-status'); if (el) el.textContent = s; }

  function draw() {
    if (!ctx) return;
    var g = GAMES[cur];
    var W = PAD * 2 + CELL * (g.cols - 1), H = PAD * 2 + CELL * (g.rows - 1);
    canvas.width = W; canvas.height = H;
    ctx.fillStyle = '#e8c88f'; ctx.fillRect(0, 0, W, H);
    ctx.strokeStyle = '#7a5a2b'; ctx.lineWidth = 1;
    var i, p;
    for (i = 0; i < g.rows; i++) {
      ctx.beginPath(); ctx.moveTo(PAD, PAD + i * CELL); ctx.lineTo(PAD + (g.cols - 1) * CELL, PAD + i * CELL); ctx.stroke();
    }
    for (i = 0; i < g.cols; i++) {
      ctx.beginPath(); ctx.moveTo(PAD + i * CELL, PAD); ctx.lineTo(PAD + i * CELL, PAD + (g.rows - 1) * CELL); ctx.stroke();
    }
    // 星位
    var stars = cur === 'gomoku' ? [[7,7],[3,3],[11,11],[3,11],[11,3]] : (cur === 'go' ? [[2,2],[6,2],[2,6],[6,6],[4,4]] : []);
    ctx.fillStyle = '#7a5a2b';
    stars.forEach(function (s) { ctx.beginPath(); ctx.arc(PAD + s[0] * CELL, PAD + s[1] * CELL, 3, 0, 7); ctx.fill(); });

    // 棋子（象棋 11..17红 21..27黑；五子棋/围棋 1=黑 2=白）
    for (var y = 0; y < board.length; y++) {
      for (var x = 0; x < board[y].length; x++) {
        var v = board[y][x];
        if (!v) continue;
        if (cur === 'cchess') drawStone(x, y, v >= 21 ? '#111' : '#fff', v >= 21);
        else drawStone(x, y, v === 1 ? '#111' : '#fff', v === 1);
      }
    }
    // 象棋字
    if (cur === 'cchess') {
      var CH = { 11:'帥',12:'士',13:'相',14:'馬',15:'車',16:'炮',17:'兵',21:'將',22:'士',23:'象',24:'馬',25:'車',26:'炮',27:'卒' };
      ctx.font = 'bold 22px serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
      for (var yy = 0; yy < board.length; yy++) for (var xx = 0; xx < 9; xx++) {
        var p2 = board[yy][xx];
        if (!p2) continue;
        ctx.fillStyle = p2 >= 21 ? '#f2f2f2' : '#c03030';
        // 黑子浅字（底色#111）红子红字（底色白），保证可读
        ctx.fillText(CH[p2] || '?', PAD + xx * CELL, PAD + yy * CELL);
      }
    }
    // 上一手虚影高亮（AI/玩家最近一手，环形虚线圈 + 起点虚影框）
    if (lastMove) {
      ctx.save();
      ctx.strokeStyle = 'rgba(230,60,60,.85)'; ctx.lineWidth = 2; ctx.setLineDash([4, 3]);
      ctx.beginPath(); ctx.arc(PAD + lastMove.x * CELL, PAD + lastMove.y * CELL, CELL * 0.5, 0, 7); ctx.stroke();
      if (lastMove.from) { // 象棋：起点也画虚影框，看清从哪走到哪
        ctx.strokeStyle = 'rgba(230,60,60,.45)';
        ctx.beginPath(); ctx.arc(PAD + lastMove.from[0] * CELL, PAD + lastMove.from[1] * CELL, CELL * 0.3, 0, 7); ctx.stroke();
      }
      ctx.restore();
    }
  }

  function drawStone(x, y, fill, dark) {
    var cx = PAD + x * CELL, cy = PAD + y * CELL;
    ctx.beginPath(); ctx.arc(cx, cy, CELL * 0.42, 0, 7);
    ctx.fillStyle = fill; ctx.fill();
    ctx.strokeStyle = dark ? '#000' : '#888'; ctx.stroke();
  }

  /* ---------- 交互 ---------- */
  function onClick(ev) {
    if (busy) return;
    var rect = canvas.getBoundingClientRect();
    var mx = (ev.clientX - rect.left) * (canvas.width / rect.width);
    var my = (ev.clientY - rect.top) * (canvas.height / rect.height);
    var x = Math.round((mx - PAD) / CELL), y = Math.round((my - PAD) / CELL);
    var g = GAMES[cur];
    if (x < 0 || y < 0 || x >= g.cols || y >= g.rows) return;
    if (busy) { return; }

    if (cur === 'cchess') {
      // 象棋：两段交互——先选己方子，再点目标
      var v = board[y][x];
      var mine = v >= 1 && v <= 17; // 红方 11..17（兵17含）
      if (sel && !(x === sel.fx && y === sel.fy)) {
        var mv0 = [sel.fx, sel.fy, x, y];
        if (v >= 1 && v <= 17) { sel = { fx: x, fy: y }; draw(); setStatus('已选 ' + x + ',' + y + '，再点目标'); return; }
        moves.push(mv0);
        var from = board[sel.fy][sel.fx];
        var capturedC = board[y][x];
        board[sel.fy][sel.fx] = 0; board[y][x] = from;
        sel = null;
        lastMove = { x: x, y: y, from: [mv0[0], mv0[1]] };
        if (capturedC) { SFX.capture(); speak('吃' + (CC_NAME[capturedC] || '子')); } else { SFX.drop(); speak((CC_NAME[from] || '') + '，走'); }
        draw();
        aiGo();
        return;
      }
      if (mine) { sel = { fx: x, fy: y }; draw(); setStatus('已选 (' + x + ',' + y + ')，点目标位置走子'); }
      else { setStatus('请先点自己的红棋子'); }
      return;
    }
    if (board[y][x] !== 0) return;
    if (cur === 'go' && koPoint && x === koPoint[0] && y === koPoint[1]) { setStatus('劫争：此处暂不可立即回提'); return; }

    var myColor = g.colorMe;
    if (cur === 'go') {
      board[y][x] = myColor;
      moves.push({ x: x, y: y, color: myColor, captured: null });
      lastMove = { x: x, y: y };
      SFX.drop(); speak('围棋，我落在' + x + '列' + y + '行');
      draw();
      aiGo();
    } else {
      board[y][x] = myColor;
      moves.push([x, y, x, y]);
      lastMove = { x: x, y: y };
      SFX.drop();
      draw();
      if (gomokuWin(board, x, y, myColor)) { setStatus('你赢了！🎉 点「新对局」再来'); SFX.win(); speak('恭喜，你赢了'); return; }
      aiGo();
    }
  }

  function undoLast() {
    // 回滚最后一手（象棋 AI 拒绝着法时用）
    var lm = moves.pop();
    if (!lm || lm.length !== 4) return;
    var fx = lm[0], fy = lm[1], tx = lm[2], ty = lm[3];
    board[fy][fx] = board[ty][tx];
    board[ty][tx] = 0;
    draw();
  }

  function gomokuWin(b, x, y, s) {
    var dirs = [[1,0],[0,1],[1,1],[1,-1]];
    for (var d = 0; d < 4; d++) {
      var c = 1;
      for (var k = 1; k < 5; k++) { var nx = x + dirs[d][0]*k, ny = y + dirs[d][1]*k; if (nx<0||ny<0||nx>=15||ny>=15||b[ny][nx]!==s) break; c++; }
      for (k = 1; k < 5; k++) { nx = x - dirs[d][0]*k; ny = y - dirs[d][1]*k; if (nx<0||ny<0||nx>=15||ny>=15||b[ny][nx]!==s) break; c++; }
      if (c >= 5) return true;
    }
    return false;
  }

  function aiGo() {
    busy = true; setStatus('AI 思考中…');
    var payload = {
      game: cur, side: GAMES[cur].colorAi, difficulty: 2,
      board: board, moves: moves
    };
    fetch('/api/chess/move', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(function (r) { return r.json(); }).then(function (res) {
      busy = false;
      if (!res.ok) { setStatus('AI 出错: ' + (res.err || '?')); if (cur === 'cchess' && moves.length) { undoLast(); } return; }
      var m = res.move;
      if (!m) { setStatus(res.pass ? 'AI 停一手' : 'AI 无着可走，你赢了！🎉'); return; }
      if (cur === 'go') {
        // 前端本地提子渲染（后端 best_move 只回坐标）
        var gx = m[0], gy = m[1];
        board[gy][gx] = GAMES.go.colorAi;
        var captured = captureGo(gx, gy, GAMES.go.colorAi);
        moves.push({ x: gx, y: gy, color: GAMES.go.colorAi, captured: captured });
        koPoint = (captured && captured.length === 1) ? [captured[0][0], captured[0][1]] : null;
        lastMove = { x: gx, y: gy };
        if (captured && captured.length) { SFX.capture(); speak('围棋提子' + captured.length + '枚'); } else { SFX.drop(); speak('围棋，第' + (Math.ceil(moves.length / 2)) + '手'); }
        draw();
        setStatus('AI 已落子，请继续');
      } else if (cur === 'gomoku') {
        // 五子棋：move = [x, y]
        var px = m[0], py = m[1];
        board[py][px] = GAMES.gomoku.colorAi;
        moves.push([px, py, px, py]);
        lastMove = { x: px, y: py };
        SFX.drop(); speak('五子棋，AI落在' + px + '列' + py + '行');
        draw();
        if (gomokuWin(board, px, py, GAMES.gomoku.colorAi)) { setStatus('AI 五连，你输了。点「新对局」再战'); SFX.lose(); speak('AI五连，你输了'); return; }
        setStatus('AI 已落子，请继续');
      } else {
        // 象棋：move = [fx, fy, tx, ty]
        var fx = m[0], fy = m[1], tx = m[2], ty = m[3];
        if (fx == null || fy == null || tx == null || ty == null) { setStatus('AI 着法格式异常'); return; }
        var piece = board[fy][fx];
        board[fy][fx] = 0; board[ty][tx] = piece;
        moves.push([fx, fy, tx, ty]);
        lastMove = { x: tx, y: ty, from: [fx, fy] };
        if (board[ty][tx] && piece) { SFX.drop(); speak('象棋，AI走' + (CC_NAME[piece] || '子') + '，到' + tx + '列' + ty + '行'); }
        draw();
        setStatus('AI 已应招，请走子');
      }
    }).catch(function (e) {
      busy = false;
      setStatus('网络错误（断网也可单机玩，AI 应招需服务在线）: ' + e);
    });
  }

  function captureGo(x, y, color) {
    // 简化：落子后检查相邻敌群气数，为0则提
    var opp = 3 - color, captured = [];
    var dirs = [[1,0],[-1,0],[0,1],[0,-1]];
    dirs.forEach(function (d) {
      var nx = x + d[0], ny = y + d[1];
      if (nx < 0 || ny < 0 || nx >= 9 || ny >= 9 || board[ny][nx] !== opp) return;
      var seen = {}, stack = [[nx, ny]], libs = 0, grp = [];
      while (stack.length) {
        var c = stack.pop(), key = c[0] + ',' + c[1];
        if (seen[key]) continue;
        seen[key] = 1; grp.push(c);
        dirs.forEach(function (d2) {
          var ax = c[0] + d2[0], ay = c[1] + d2[1];
          if (ax < 0 || ay < 0 || ax >= 9 || ay >= 9) return;
          if (board[ay][ax] === 0) libs++;
          else if (board[ay][ax] === opp && !seen[ax + ',' + ay]) stack.push([ax, ay]);
        });
      }
      if (libs === 0) grp.forEach(function (p) { board[p[1]][p[0]] = 0; captured.push(p); });
    });
    return captured;
  }

  /* ---------- 面板 ---------- */
  function ensurePanel() {
    if (panel) return panel;
    panel = document.createElement('div');
    panel.id = 'zf-chess-panel';
    panel.style.cssText = 'position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);z-index:9999;background:#fdf6e3;border:2px solid #7a5a2b;border-radius:12px;box-shadow:0 12px 48px rgba(0,0,0,.45);padding:14px 16px;display:none;user-select:none;';
    panel.innerHTML =
      '<div style="display:flex;gap:8px;align-items:center;margin-bottom:10px;">' +
        '<b style="font-size:15px;">♟ i棋</b>' +
        ['gomoku', 'cchess', 'go'].map(function (k) {
          return '<button data-g="' + k + '" class="zfch-tab" style="padding:3px 10px;border-radius:6px;border:1px solid #7a5a2b;background:#fff;cursor:pointer;">' + GAMES[k].name + '</button>';
        }).join('') +
        '<span style="flex:1"></span>' +
        '<button id="zfch-new" style="padding:3px 10px;border-radius:6px;border:1px solid #7a5a2b;background:#fff;cursor:pointer;">新对局</button>' +
        '<button id="zfch-snd" title="落子音效开关" style="padding:3px 8px;border-radius:6px;border:1px solid #7a5a2b;background:#fff;cursor:pointer;">🔊</button>' +
        '<button id="zfch-tts" title="语音播报开关" style="padding:3px 8px;border-radius:6px;border:1px solid #7a5a2b;background:#fff;cursor:pointer;">📢</button>' +
        '<button id="zfch-close" style="padding:3px 10px;border-radius:6px;border:1px solid #999;background:#eee;cursor:pointer;">✕</button>' +
      '</div>' +
      '<canvas id="zfch-canvas" style="border-radius:6px;cursor:pointer;display:block;"></canvas>' +
      '<div id="zfch-status" style="margin-top:8px;font-size:13px;color:#55402a;"></div>';
    document.body.appendChild(panel);
    canvas = document.getElementById('zfch-canvas');
    ctx = canvas.getContext('2d');
    canvas.addEventListener('click', onClick);
    document.getElementById('zfch-close').onclick = function () { panel.style.display = 'none'; };
    document.getElementById('zfch-new').onclick = reset;
    var sndBtn = document.getElementById('zfch-snd'), ttsBtn = document.getElementById('zfch-tts');
    function refreshBtns() {
      sndBtn.textContent = sndOn ? '🔊' : '🔇';
      sndBtn.style.background = sndOn ? '#ffe9b8' : '#eee';
      ttsBtn.textContent = ttsOn ? '📢开' : '📢关';
      ttsBtn.style.background = ttsOn ? '#ffe9b8' : '#fff';
    }
    sndBtn.onclick = function () { sndOn = !sndOn; refreshBtns(); if (sndOn) SFX.drop(); };
    ttsBtn.onclick = function () { ttsOn = !ttsOn; refreshBtns(); if (ttsOn) speak('语音播报已开启'); };
    refreshBtns();
    Array.prototype.forEach.call(panel.querySelectorAll('.zfch-tab'), function (btn) {
      btn.onclick = function () { cur = btn.getAttribute('data-g'); reset(); };
    });
    return panel;
  }

  function open() {
    ensurePanel();
    if (panel.style.display !== 'block') { reset(); }
    panel.style.display = 'block';
  }

  /* ---------- Dock 注册（缺席重试） ---------- */
  function register() {
    if (!window.ZFDock || typeof window.ZFDock.register !== 'function') return false;
    ZFDock.register({ id: 'zf-app-chess', name: 'i棋', icon: ICON, onClick: open });
    return true;
  }
  if (!register()) {
    var tries = 0;
    var timer = setInterval(function () {
      tries++;
      if (register() || tries > 50) clearInterval(timer);
    }, 200);
  }
})();
;

/* ==== zf-app-script.js ==== */
/* ============================================================
 * zf-app-script.js - i剧本杀 前端插件（P1.5，2026-11-21）
 * 依策划案 v2.2（手写本单机局 MVP）实施：
 *  流程：选本 → 领角色 → 开场 → 搜证（线索归属制）→ 讨论（预写台词）
 *        → 投票 → 复盘（程序判凶，LLM 不当裁判）
 *  对接：GET /api/script/list、POST /api/script/start、
 *        POST /api/script/secret、POST /api/script/vote
 *  注册：window.ZFDock.register（一切皆插件，零改 zf-app-dock.js 冻结区）
 * ============================================================ */
(function () {
  'use strict';

  var ICON = '<svg viewBox="0 0 24 24" width="34" height="34" fill="none" stroke="#fff" stroke-width="1.1" stroke-linecap="round" stroke-linejoin="round"><path d="M4 4h13a3 3 0 0 1 3 3v13H7a3 3 0 0 1-3-3z"/><path d="M8 8h8M8 12h8M8 16h5"/></svg>';

  var api = function (url, body, cb) {
    // 【fix2#215 2026-12-04 charlie】写端点门禁配套：自动注入 confirm=true
    // （服务端 _local_confirm 门禁要求写端点必须带显式确认字段）
    if (body && typeof body === 'object') { body.confirm = true; }
    fetch(url, {
      method: body ? 'POST' : 'GET',
      headers: body ? { 'Content-Type': 'application/json' } : undefined,
      body: body ? JSON.stringify(body) : undefined
    }).then(function (r) { return r.json(); })
      .then(function (j) { cb(j); })
      .catch(function (e) { cb({ ok: false, err: String(e) }); });
  };
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }
  function toast(msg) { if (window.showToast) showToast(msg, 'warn'); }

  /* ---------- 全局局状态（单机局，内存即存档） ---------- */
  var sess = null;      // /api/script/start 返回的公开 session
  var bookId = null;
  var myChar = null;    // 我领的角色 id
  var mySecret = null;  // 我的隐藏剧本
  var foundClues = {};  // clueId -> {name, desc}
  var sayLog = [];      // 讨论记录 [{who, text}]
  var voted = false;

  function reset() {
    sess = null; bookId = null; myChar = null; mySecret = null;
    foundClues = {}; sayLog = []; voted = false;
  }

  function charName(id) {
    if (!sess) return id;
    var c = sess.characters.filter(function (x) { return x.id === id; })[0];
    return c ? c.name : id;
  }

  /* ---------- 视图渲染 ---------- */
  function render(el) {
    if (!sess) return viewList(el);
    if (voted) return viewResult(el);
    if (!myChar) return viewPick(el);
    return viewPlay(el);
  }

  /* —— ① 选本 —— */
  function viewList(el) {
    el.innerHTML = '<div style="flex:1;overflow:auto;padding:14px;color:#dde">'
      + '<div style="font-size:15px;font-weight:bold;color:#fff;margin-bottom:10px">🎭 i剧本杀 · 选一个本子</div>'
      + '<div id="zfScriptBooks" style="color:#99a">正在加载书架…</div>'
      + '<div style="margin-top:16px;border-top:1px dashed #3a4a66;padding-top:12px">'
      + '<div style="font-weight:bold;color:#fff;margin-bottom:6px">✨ AI 生成新本</div>'
      + '<div style="display:flex;gap:6px;flex-wrap:wrap">'
      + '<input id="zfAiTheme" placeholder="主题，如：雪山客栈、校园怪谈…" style="flex:1;min-width:180px;padding:8px;background:#12161f;color:#dde;border:1px solid #3a4a66;border-radius:6px"/>'
      + '<button id="zfAiGen" style="padding:8px 16px;background:#a63;border:none;border-radius:6px;color:#fff;cursor:pointer">生成本子</button></div>'
      + '<div id="zfAiMsg" style="font-size:12px;color:#897;margin-top:6px"></div></div></div>';
    api('/api/script/list', null, function (j) {
      var box = el.querySelector('#zfScriptBooks');
      if (!box) return;
      if (!j.ok || !j.books.length) {
        box.innerHTML = '<div style="color:#e88">书架空：' + esc(j.err || '无剧本') + '</div>';
        return;
      }
      box.innerHTML = j.books.map(function (b) {
        return '<div class="zf-script-book" data-id="' + esc(b.id) + '" style="border:1px solid #3a4a66;border-radius:10px;padding:12px;margin-bottom:10px;cursor:pointer;background:#1e2430">'
          + '<div style="font-weight:bold;color:#fff">' + esc(b.title) + '</div>'
          + '<div style="font-size:12px;color:#8fa;margin-top:4px">人数 ' + (b.player_count ? b.player_count.join('~') : '?') + ' 人</div>'
          + '</div>';
      }).join('');
      Array.prototype.forEach.call(box.querySelectorAll('.zf-script-book'), function (d) {
        d.onclick = function () { startBook(el, d.getAttribute('data-id')); };
      });
      var gbtn = el.querySelector('#zfAiGen');
      if (gbtn) gbtn.onclick = function () {
        var theme = (el.querySelector('#zfAiTheme').value || '').trim();
        var msg = el.querySelector('#zfAiMsg');
        if (!theme) { msg.textContent = '请先输入主题'; return; }
        gbtn.disabled = true; msg.style.color = '#8ad'; msg.textContent = 'AI 正在写本（含推凶链校验，约 10~30 秒）…';
        api('/api/script/gen', { theme: theme }, function (j) {
          gbtn.disabled = false;
          if (!j.ok) { msg.style.color = '#e88'; msg.textContent = '生成失败：' + (j.err || '?'); return; }
          if (j.source === 'template') msg.style.color = '#da8';
          else msg.style.color = '#8a8';
          msg.textContent = j.source === 'template'
            ? 'AI 本未过校验，已降级为模板拼装本《' + j.book.title + '》，可直接游玩'
            : 'AI 本《' + j.book.title + '》已生成并通过推凶链校验';
          // AI 本不落书架刷新，直接把 book 注入开局（AI 本走内存局）
          reset(); bookId = j.book.id; sess = j.book; myChar = null;
          render(el);
        });
      };
    });
  }

  function startBook(el, id) {
    api('/api/script/start', { book: id }, function (j) {
      if (!j.ok) { toast('开局失败：' + (j.err || '?')); return; }
      reset(); bookId = id; sess = j.session;
      render(el);
    });
  }

  /* —— ② 领角色（含查看自己的隐藏剧本） —— */
  function viewPick(el) {
    var chars = sess.characters.filter(function (c) { return !c.is_victim; });
    el.innerHTML = '<div style="flex:1;overflow:auto;padding:14px;color:#dde">'
      + '<div style="font-size:15px;font-weight:bold;color:#fff">🎭 ' + esc(sess.title) + '</div>'
      + '<div style="margin:10px 0;padding:10px;border:1px dashed #3a4a66;border-radius:8px;background:#181d28;font-size:13px;line-height:1.7;color:#bbc">'
      + '<b style="color:#fff">【案情】</b>' + esc(sess.intro)
      + '<br><b style="color:#fff">【背景】</b>' + esc(sess.background) + '</div>'
      + '<div style="font-weight:bold;margin-bottom:8px">选择你扮演的角色（每人只看自己的剧本）：</div>'
      + chars.map(function (c) {
        return '<div class="zf-script-pick" data-id="' + esc(c.id) + '" style="border:1px solid #3a4a66;border-radius:8px;padding:10px;margin-bottom:8px;cursor:pointer;background:#1e2430">'
          + '<b style="color:#fff">' + esc(c.name) + '</b>'
          + '<div style="font-size:12px;color:#9ab;margin-top:3px">' + esc(c.persona) + '</div></div>';
      }).join('')
      + '<div id="zfScriptSecret" style="margin-top:12px"></div>'
      + '<div style="margin-top:14px"><button id="zfScriptBegin" style="display:none;padding:8px 20px;background:#3a7;border:none;border-radius:8px;color:#fff;font-weight:bold;cursor:pointer">开始搜证 →</button></div>'
      + '</div>';
    Array.prototype.forEach.call(el.querySelectorAll('.zf-script-pick'), function (d) {
      d.onclick = function () {
        myChar = d.getAttribute('data-id');
        Array.prototype.forEach.call(el.querySelectorAll('.zf-script-pick'), function (x) {
          x.style.borderColor = '#3a4a66';
        });
        d.style.borderColor = '#3a7';
        var box = el.querySelector('#zfScriptSecret');
        api('/api/script/secret', { book: bookId, char: myChar }, function (j) {
          if (!j.ok) { box.innerHTML = '<span style="color:#e88">剧本加载失败</span>'; return; }
          mySecret = j;
          box.innerHTML = '<div style="border:1px solid #a63;border-radius:8px;padding:10px;background:#2a1e18;font-size:13px;line-height:1.7;color:#ecd">'
            + '<b style="color:#fa6">📖 你的剧本（' + esc(j.name) + '）' + (j.is_murderer ? ' ⚠️ 你是凶手' : '') + '</b>'
            + '<div style="margin-top:6px">' + esc(j.secret) + '</div>'
            + (j.prewritten && j.prewritten.length
              ? '<div style="margin-top:6px;color:#da8">讨论阶段可照读的台词：<br>'
                + j.prewritten.map(function (t, i) { return (i + 1) + '. ' + esc(t); }).join('<br>') + '</div>'
              : '')
            + '</div>';
          var btn = el.querySelector('#zfScriptBegin');
          if (btn) btn.style.display = 'inline-block';
        });
      };
    });
    var begin = el.querySelector('#zfScriptBegin');
    if (begin) begin.onclick = function () { render(el); };
  }

  /* —— ③ 搜证 + 讨论 —— */
  function viewPlay(el) {
    var sceneBtns = sess.scenes.map(function (sc) {
      var spotClues = sess.clues.filter(function (cl) {
        return sc.spots.indexOf(cl.spot) >= 0;
      });
      return '<div style="border:1px solid #3a4a66;border-radius:8px;padding:10px;margin-bottom:8px;background:#1e2430">'
        + '<b style="color:#fff">' + esc(sc.name) + '</b>'
        + '<div style="font-size:12px;color:#9ab;margin:4px 0">' + esc(sc.desc) + '</div>'
        + spotClues.map(function (cl) {
          var got = !!foundClues[cl.id];
          return '<button class="zf-script-clue" data-id="' + esc(cl.id) + '" style="margin:3px 4px 0 0;padding:4px 10px;'
            + (got ? 'background:#274;border-color:#3a7;color:#8f8' : 'background:#2a3242;color:#ccd')
            + ';border:1px solid #3a4a66;border-radius:6px;font-size:12px;cursor:pointer">'
            + (got ? '✓ ' : '🔍 ') + esc(cl.name) + '</button>';
        }).join('')
        + '</div>';
    }).join('');

    var myClues = Object.keys(foundClues).map(function (k) { return foundClues[k]; });
    var saysHtml = sayLog.map(function (s) {
      return '<div style="margin-bottom:4px"><b style="color:#fff">' + esc(s.who) + '：</b><span style="color:#ccd">' + esc(s.text) + '</span></div>';
    }).join('') || '<span style="color:#667">（还没有人发言）</span>';

    el.innerHTML = '<div style="flex:1;overflow:auto;padding:14px;color:#dde">'
      + '<div style="font-size:15px;font-weight:bold;color:#fff">🎭 ' + esc(sess.title)
      + ' · 我扮演 <span style="color:#3a7">' + esc(charName(myChar)) + '</span></div>'
      + '<div style="display:flex;gap:12px;margin-top:10px;flex-wrap:wrap">'
      + '<div style="flex:1;min-width:260px">'
      + '<div style="font-weight:bold;margin-bottom:6px">🔎 搜证</div>' + sceneBtns
      + '<div style="font-weight:bold;margin:10px 0 6px">🗂 我的线索（' + myClues.length + '）</div>'
      + (myClues.length
        ? '<div style="font-size:12px;color:#bcd;line-height:1.7">' + myClues.map(function (c) {
            return '• <b>' + esc(c.name) + '</b>：' + esc(c.desc);
          }).join('<br>') + '</div>'
        : '<div style="font-size:12px;color:#667">点击各场景的 🔍 按钮搜集线索</div>')
      + '</div>'
      + '<div style="flex:1;min-width:260px">'
      + '<div style="font-weight:bold;margin-bottom:6px">💬 讨论（逐个角色照读台词/自由发言）</div>'
      + '<div style="border:1px solid #3a4a66;border-radius:8px;padding:10px;background:#181d28;font-size:13px;max-height:180px;overflow:auto" id="zfScriptLog">' + saysHtml + '</div>'
      + '<div style="margin-top:8px;display:flex;gap:6px;flex-wrap:wrap">'
      + sess.characters.filter(function (c) { return !c.is_victim; }).map(function (c) {
        return '<button class="zf-script-say" data-id="' + esc(c.id) + '" style="padding:4px 10px;background:#2a3242;color:#ccd;border:1px solid #3a4a66;border-radius:6px;font-size:12px;cursor:pointer">' + esc(c.name.split('（')[0]) + '发言</button>';
      }).join('')
      + '</div>'
      + '<div style="margin-top:10px"><button id="zfScriptVote" style="padding:8px 18px;background:#c63;border:none;border-radius:8px;color:#fff;font-weight:bold;cursor:pointer">⚖️ 进入投票</button></div>'
      + '</div></div></div>';

    Array.prototype.forEach.call(el.querySelectorAll('.zf-script-clue'), function (b) {
      b.onclick = function () {
        var cid = b.getAttribute('data-id');
        var cl = sess.clues.filter(function (x) { return x.id === cid; })[0];
        if (cl && !foundClues[cid]) { foundClues[cid] = { name: cl.name, desc: cl.desc }; render(el); }
      };
    });
    Array.prototype.forEach.call(el.querySelectorAll('.zf-script-say'), function (b) {
      b.onclick = function () { viewAsk(el, b.getAttribute('data-id')); };
    });
    var vbtn = el.querySelector('#zfScriptVote');
    if (vbtn) vbtn.onclick = function () { viewVote(el); };
  }

  /* —— ③.5 AI 问 NPC（P2：每问独立裁剪，服务端防泄底） —— */
  function viewAsk(el, cid) {
    el.innerHTML = '<div style="flex:1;overflow:auto;padding:14px;color:#dde">'
      + '<div style="font-size:15px;font-weight:bold;color:#fff">💬 质询 ' + esc(charName(cid)) + '</div>'
      + '<div style="margin:10px 0;color:#9ab;font-size:12px">向这个角色提问（AI 扮演，不知道的会如实说不知道）'
      + '<button id="zfAskBack" style="float:right;padding:4px 12px;background:#2a3242;color:#ccd;border:1px solid #3a4a66;border-radius:6px;cursor:pointer;font-size:12px">← 返回</button></div>'
      + '<div id="zfAskLog" style="border:1px solid #3a4a66;border-radius:8px;padding:10px;background:#181d28;font-size:13px;max-height:220px;overflow:auto">（还没有问答）</div>'
      + '<div style="margin-top:10px;display:flex;gap:6px">'
      + '<input id="zfAskInput" placeholder="例如：案发时你在哪里？" style="flex:1;padding:8px;background:#12161f;color:#dde;border:1px solid #3a4a66;border-radius:6px"/>'
      + '<button id="zfAskGo" style="padding:8px 16px;background:#36c;border:none;border-radius:6px;color:#fff;cursor:pointer">问</button></div>'
      + '</div>';
    var log = [];
    var logEl = el.querySelector('#zfAskLog');
    function drawLog() {
      logEl.innerHTML = log.map(function (m) {
        return '<div style="margin-bottom:6px"><b style="color:'
          + (m.who === '我' ? '#3a7' : '#fff') + '">' + esc(m.who) + '：</b>'
          + '<span style="color:#ccd">' + esc(m.text) + '</span>'
          + (m.fb ? ' <span style="color:#877;font-size:11px">（降级台词）</span>' : '')
          + '</div>';
      }).join('') || '（还没有问答）';
      logEl.scrollTop = logEl.scrollHeight;
    }
    function ask() {
      var inp = el.querySelector('#zfAskInput');
      var q = (inp.value || '').trim();
      if (!q) return;
      inp.value = '';
      log.push({ who: '我', text: q });
      drawLog();
      log.push({ who: charName(cid), text: '……思考中……' });
      drawLog();
      api('/api/script/ask', { book: bookId, char: cid, question: q }, function (j) {
        log.pop();
        if (!j.ok) { log.push({ who: '系统', text: '质询失败：' + (j.err || '?') }); }
        else { log.push({ who: charName(cid), text: j.text, fb: j.mode === 'fallback' });
          sayLog.push({ who: charName(cid) + '（被质询）', text: j.text }); }
        drawLog();
      });
    }
    el.querySelector('#zfAskGo').onclick = ask;
    el.querySelector('#zfAskInput').onkeydown = function (e) { if (e.key === 'Enter') ask(); };
    el.querySelector('#zfAskBack').onclick = function () { render(el); };
  }

  /* —— ④ 投票 —— */
  function viewVote(el) {
    var cands = sess.characters.filter(function (c) { return !c.is_victim; });
    el.innerHTML = '<div style="flex:1;overflow:auto;padding:14px;color:#dde">'
      + '<div style="font-size:15px;font-weight:bold;color:#fff">⚖️ 指认凶手</div>'
      + '<div style="margin:8px 0;color:#9ab;font-size:13px">点击你认为是凶手的人物（单机局 1 票即过半）：'
      + '<button id="zfScriptBack" style="float:right;padding:4px 12px;background:#2a3242;color:#ccd;border:1px solid #3a4a66;border-radius:6px;cursor:pointer;font-size:12px">← 回到讨论</button></div>'
      + cands.map(function (c) {
        return '<div class="zf-script-vote" data-id="' + esc(c.id) + '" style="border:1px solid #3a4a66;border-radius:8px;padding:12px;margin-bottom:8px;cursor:pointer;background:#1e2430">'
          + '<b style="color:#fff">' + esc(c.name) + '</b>'
          + '<div style="font-size:12px;color:#9ab;margin-top:3px">' + esc(c.persona) + '</div></div>';
      }).join('') + '</div>';
    var back = el.querySelector('#zfScriptBack');
    if (back) back.onclick = function () { render(el); };
    Array.prototype.forEach.call(el.querySelectorAll('.zf-script-vote'), function (d) {
      d.onclick = function () {
        var vid = d.getAttribute('data-id');
        api('/api/script/vote', { book: bookId, votes: [vid] }, function (j) {
          if (!j.ok) { toast('投票失败：' + (j.err || '?')); return; }
          voted = true;
          sess._verdict = j;
          render(el);
        });
      };
    });
  }

  /* —— ⑤ 复盘 —— */
  function viewResult(el) {
    var v = sess._verdict;
    var murdererId = v.murderer;
    var fullChain = Object.keys(foundClues).length >= 4; /* 简化：线索≥4 视为链完整 */
    var quality = v.hit ? (fullChain ? '完整胜利 🏆' : '低质量胜利（0.5）：投中但复盘链不完整') : '';
    el.innerHTML = '<div style="flex:1;overflow:auto;padding:14px;color:#dde">'
      + '<div style="font-size:16px;font-weight:bold;color:' + (v.hit ? '#3d8' : '#e55') + '">'
      + (v.hit ? '🎉 投中！凶手正是 ' + esc(charName(murdererId)) : '😤 凶手逃脱——真凶是 ' + esc(charName(murdererId)))
      + '</div>'
      + (v.hit ? '<div style="margin:8px 0;color:#da8;font-size:13px">' + esc(quality) + '</div>' : '')
      + '<div style="margin-top:10px;font-weight:bold;color:#fff">📖 真相复盘</div>'
      + '<div style="margin-top:6px;border:1px solid #3a4a66;border-radius:8px;padding:10px;background:#181d28;font-size:13px;line-height:1.8">'
      + '<b style="color:#fa6">' + esc(charName(murdererId)) + '：</b>'
      + (mySecret && mySecret.is_murderer
        ? '你自己的隐藏剧本里有完整作案手法（见你的剧本）。'
        : '重新翻开凶手视角（本机单机局，复盘后可见）：')
      + '</div>'
      + '<div style="margin-top:10px"><b style="color:#fff">票型：</b>'
      + Object.keys(v.tally).map(function (k) {
        return esc(charName(k)) + ' × ' + v.tally[k];
      }).join('、') + '</div>'
      + '<div style="margin-top:14px"><button id="zfScriptAgain" style="padding:8px 20px;background:#3a7;border:none;border-radius:8px;color:#fff;font-weight:bold;cursor:pointer">再开一局</button></div>'
      + '</div>';
    var again = el.querySelector('#zfScriptAgain');
    if (again) again.onclick = function () { reset(); render(el); };
  }

  /* ---------- 窗口 + Dock 注册（一切皆插件） ---------- */
  var win = null;
  function openApp() {
    if (!win) {
      win = window.ZFDock.createAppWindow({
        id: 'zfScriptWin',
        title: 'i剧本杀',
        icon: ICON,
        bodyHtml: '<div id="zfScriptBody" style="flex:1;overflow:hidden;display:flex"></div>',
        onClose: function (w) { w.classList.remove('open'); }
      });
      document.body.appendChild(win);
    }
    win.classList.add('open');
    var body = win.querySelector('#zfScriptBody');
    if (body) render(body);
  }

  function tryReg() {
    if (!window.ZFDock || !window.ZFDock.register) { setTimeout(tryReg, 500); return; }
    window.ZFDock.register({
      id: 'script-app',
      name: 'i剧本杀',
      icon: ICON,
      onClick: function () {
        if (win && win.classList.contains('open')) win.classList.remove('open');
        else openApp();
      }
    });
  }
  tryReg();
})();
;
