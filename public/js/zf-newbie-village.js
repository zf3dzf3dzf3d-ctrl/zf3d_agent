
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
