/* zf-app-web.js —— i网页（S1+S2 垂直切片，2026-11-11）
   书签导航 + proxy 阅读视图（三级渲染分派：可嵌站前端直开 iframe / 拒嵌站走 /api/webpage/fetch 净化阅读）
   契约：window.ZFWeb = { onOpen(body), onClose() }；Esc 不自绑，交 dock 通用兜底。
   安全：抓取一律走后端白名单接口，前端不直接出站。 */
(function () {
  'use strict';
  if (window.ZFWeb) return;

  var EMBED_WHITELIST = [ // S0 实测头部放行站：前端直开 iframe（零服务器成本增强）
    'wikipedia.org', 'example.com'
    /* 【2026-11-17 b 移除 bing】bing 搜索结果链接多为 target=_blank，跨域 iframe 无 allow-popups 时点击被静默拦截=「点了没反应」。
       改走 proxy srcdoc 路径，navHook 能拦截点击 → go() 内部导航+回填地址栏 */
  ];
  /* 【2026-11-XX 多搜索引擎】地址栏左侧可选引擎：纯文字搜索按所选引擎跳转 */
  var SEARCH_ENGINES = {
    bing:   { name: '必应', url: 'https://www.bing.com/search?q=' },
    baidu:  { name: '百度', url: 'https://www.baidu.com/s?wd=' },
    google: { name: '谷歌', url: 'https://www.google.com/search?q=' },
    yandex: { name: 'Yandex(俄罗斯)', url: 'https://yandex.com/search/?text=' },
    duckduckgo: { name: 'DuckDuckGo(乌克兰)', url: 'https://duckduckgo.com/?q=' },
    yahoojp: { name: 'Yahoo Japan(日本)', url: 'https://search.yahoo.co.jp/search?p=' },
    naver: { name: 'Naver(韩国)', url: 'https://search.naver.com/search.naver?query=' },
    parsijoo: { name: 'Parsijoo(伊朗)', url: 'https://parsijoo.ir/web?q=' },
    ecosia: { name: 'Ecosia(德国)', url: 'https://www.ecosia.org/search?q=' },
    qwant: { name: 'Qwant(法国)', url: 'https://www.qwant.com/?q=' }
  };
  var activeNav = null; /* 指向最新一次 render 的 {input, go}，message listener 只绑一次但始终用最新实例 */
  var activeStopLive = null; /* 真浏览模式轮询停止句柄（onClose 兜底清理，2026-11-30） */
  var state = { marks: [], current: null, mode: 'raw', lastData: null, tabs: [], active: -1, engine: 'bing' };

  function el(tag, cls, htmlText) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (htmlText != null) e.innerHTML = htmlText;
    return e;
  }

  function isEmbeddable(url) {
    try {
      var host = new URL(url).hostname;
      return EMBED_WHITELIST.some(function (d) { return host === d || host.endsWith('.' + d); });
    } catch (e) { return false; }
  }

  /* ==================== 真浏览模式（2026-11-30）====================
     复用引擎真实 Chromium 会话（与 AI 的 browser_control 同一会话）：CDP 截图流显示画面，
     鼠标/键盘/滚轮事件转发引擎动作坐标执行 → 视频站可播、登录态共享、点击 100% 真实。 */
  var liveState = { active: false, lastSig: '', url: '', title: '', timer: null, dom: null, scrollH: 0, view: null, input: null, tabsSeq: 0 };

  function callEngine(params, cb) {
    fetch('/api/browser', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(params)
    }).then(function (r) { return r.json(); }).then(function (d) { cb && cb(d || {}); }).catch(function () { cb && cb({ ok: false, error: '网络错误' }); });
  }

  function stopLive() {
    liveState.active = false;
    if (liveState.timer) { clearTimeout(liveState.timer); liveState.timer = null; }
    if (activeStopLive === stopLive) activeStopLive = null;
  }

  function ensureEngineDom(view, body, input) {
    if (liveState.dom && liveState.dom.isConnected) return liveState.dom;
    var wrap = el('div', 'zfw-live');
    wrap.style.cssText = 'flex:1;display:flex;flex-direction:column;overflow:hidden;background:#000;cursor:default;user-select:none;';
    var chips = el('div', 'zfw-live-tabs');
    chips.style.cssText = 'display:flex;gap:4px;padding:4px 8px;background:rgba(255,255,255,.04);border-bottom:1px solid rgba(255,255,255,.08);overflow-x:auto;flex:none;';
    var stage = el('div', 'zfw-live-stage');
    stage.style.cssText = 'flex:1;overflow:auto;display:flex;align-items:flex-start;justify-content:center;';
    var img = el('img', 'zfw-live-img');
    img.style.cssText = 'display:block;max-width:none;transform-origin:0 0;transform:scale(1);';
    img.alt = '正在连接引擎画面…';
    img.draggable = false;
    stage.appendChild(img);
    var foot = el('div', 'zfw-live-foot');
    foot.style.cssText = 'flex:none;display:flex;align-items:center;gap:10px;padding:4px 10px;border-top:1px solid rgba(255,255,255,.08);background:rgba(255,255,255,.04);color:#9aa0b4;font-size:11px;white-space:nowrap;';
    var zLbl = el('span', '', '缩放 100%');
    var fitBtn = el('button', '', '适应宽度');
    fitBtn.style.cssText = 'padding:2px 8px;border-radius:6px;border:1px solid rgba(255,255,255,.15);background:rgba(255,255,255,.08);color:#c8c8d2;cursor:pointer;font-size:11px;';
    var oneBtn = el('button', '', '1:1');
    oneBtn.style.cssText = fitBtn.style.cssText;
    var zoomIn = el('button', '', '＋');
    zoomIn.style.cssText = fitBtn.style.cssText;
    var zoomOut = el('button', '', '－');
    zoomOut.style.cssText = fitBtn.style.cssText;
    foot.appendChild(zLbl); foot.appendChild(zoomOut); foot.appendChild(zoomIn); foot.appendChild(fitBtn); foot.appendChild(oneBtn);
    wrap.appendChild(chips); wrap.appendChild(stage); wrap.appendChild(foot);
    view.appendChild(wrap);

    var zoom = 1;
    function applyZoom() {
      img.style.transform = 'scale(' + zoom + ')';
      zLbl.textContent = '缩放 ' + Math.round(zoom * 100) + '%';
    }
    fitBtn.onclick = function () {
      var w = stage.clientWidth;
      if (img.naturalWidth > 0 && w > 0) { zoom = w / img.naturalWidth; zoom = Math.min(4, Math.max(0.1, zoom)); applyZoom(); }
    };
    oneBtn.onclick = function () { zoom = 1; applyZoom(); };
    zoomIn.onclick = function () { zoom = Math.min(4, zoom * 1.25); applyZoom(); };
    zoomOut.onclick = function () { zoom = Math.max(0.1, zoom / 1.25); applyZoom(); };
    stage.addEventListener('wheel', function (ev) {
      if (ev.ctrlKey) { /* Ctrl+滚轮 = 缩放画面 */
        ev.preventDefault();
        zoom = Math.min(4, Math.max(0.1, zoom * (ev.deltaY > 0 ? 0.9 : 1.1)));
        applyZoom();
        return;
      }
      if (!liveState.active) return;
      ev.preventDefault(); /* 滚轮转发引擎，页面自身不滚 */
      var r = img.getBoundingClientRect();
      var sx = (ev.clientX - r.left) / (zoom || 1), sy = (ev.clientY - r.top) / (zoom || 1);
      callEngine({ action: 'wheel', x: sx, y: sy, deltaY: ev.deltaY, session: 'shared' }, null);
    }, { passive: false });

    /* 点击转发：屏幕坐标 → 引擎页面坐标（除以缩放）；双击双击；右键前进 */
    img.addEventListener('mousedown', function (ev) {
      if (ev.button === 1) { ev.preventDefault(); return; }
      ev.preventDefault();
      var r = img.getBoundingClientRect();
      var sx = (ev.clientX - r.left) / (zoom || 1), sy = (ev.clientY - r.top) / (zoom || 1);
      if (ev.button === 2) { callEngine({ action: 'forward', session: 'shared' }, function (d) { if (d && d.ok) liveState.lastSig = ''; }); return; }
      callEngine({ action: 'click', x: sx, y: sy, clickCount: ev.detail >= 2 ? 2 : 1, session: 'shared' }, function (d) {
        if (d && d.ok) { liveState.lastSig = ''; /* 点完立即拉新帧 */ }
      });
    });
    img.addEventListener('contextmenu', function (ev) { ev.preventDefault(); });

    /* 键盘转发：仅当焦点在 i网页窗口内（地址栏除外），避免打字串进画布其他输入框 */
    function onKey(ev) {
      if (!liveState.active) return;
      var root = liveState.dom;
      if (!root || !root.isConnected) return;
      if (document.activeElement && document.activeElement !== document.body && !root.contains(document.activeElement)) return;
      var handled = true;
      if (ev.key === 'Enter') callEngine({ action: 'press', key: 'Enter', session: 'shared' }, null);
      else if (ev.key === 'Backspace') callEngine({ action: 'key', key: 'Backspace', session: 'shared' }, null);
      else if (ev.key.length === 1 && !ev.ctrlKey && !ev.metaKey && !ev.altKey) callEngine({ action: 'key', text: ev.key, session: 'shared' }, null);
      else if (ev.ctrlKey || ev.metaKey) { /* Ctrl 组合键（刷新/关闭标签等）原样转发 */
        var k = (ev.ctrlKey ? 'Control+' : '') + (ev.shiftKey ? 'Shift+' : '') + (ev.key === ' ' ? 'Space' : ev.key);
        callEngine({ action: 'key', key: k, session: 'shared' }, function (d) {
          if (d && d.ok && k.toLowerCase().indexOf('r') >= 0) liveState.lastSig = '';
        });
      } else handled = false;
      if (handled) ev.preventDefault();
    }
    document.addEventListener('keydown', onKey);
    liveState.dom = wrap;
    liveState._chips = chips;
    liveState._img = img;
    liveState._stage = stage;
    liveState._zoomLbl = zLbl;
    liveState._onKey = onKey;
    liveState._input = input;
    return wrap;
  }

  function liveRenderChips(tabs, activeIdx) {
    var chips = liveState._chips;
    if (!chips) return;
    chips.innerHTML = '';
    (tabs || []).slice(0, 24).forEach(function (t) {
      var host = t.url || '';
      try { host = new URL(t.url).hostname.replace(/^www\./, ''); } catch (e) { /* keep */ }
      var chip = el('button', 'zfw-live-tab', esc((t.title || host || ('标签' + t.index)).slice(0, 14)) + (t.index === activeIdx ? ' ●' : ''));
      chip.title = (t.title || '') + '\n' + (t.url || '');
      chip.style.cssText = 'flex:none;max-width:150px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:2px 8px;border-radius:6px;border:1px solid ' +
        (t.index === activeIdx ? 'rgba(74,125,255,.6)' : 'rgba(255,255,255,.12)') + ';background:' +
        (t.index === activeIdx ? 'rgba(74,125,255,.2)' : 'rgba(255,255,255,.06)') + ';color:#d5d8e4;cursor:pointer;font-size:11px;';
      chip.onclick = function () { callEngine({ action: 'switchtab', index: t.index, session: 'shared' }, function () { liveState.lastSig = ''; }); };
      chips.appendChild(chip);
    });
    var plus = el('button', 'zfw-live-newtab', '＋');
    plus.title = '引擎新标签页';
    plus.style.cssText = 'flex:none;padding:2px 8px;border-radius:6px;border:1px solid rgba(255,255,255,.12);background:rgba(255,255,255,.06);color:#d5d8e4;cursor:pointer;font-size:11px;';
    plus.onclick = function () {
      var u = (liveState._input && liveState._input.value || '').trim();
      var p = { action: 'newtab', session: 'shared' };
      if (u) p.url = /^https?:/i.test(u) ? u : 'https://' + u.replace(/^\/+/, '');
      callEngine(p, function () { liveState.lastSig = ''; });
    };
    chips.appendChild(plus);
  }

  function paintLive(url) {
    var view = liveState.view, body = liveState._body, input = liveState._input;
    if (!view) return;
    if (url) liveState.url = url;
    var dom = ensureEngineDom(view, body, input);
    view.style.display = '';
    /* 隐藏阅读/网页模式的旧内容，引擎画面独占 */
    Array.prototype.forEach.call(view.children, function (n) { if (n !== dom) n.style.display = 'none'; });
    dom.style.display = '';
    var img = liveState._img;
    if (liveState.url) {
      callEngine({ action: 'goto', url: liveState.url, session: 'shared' }, function (d) {
        if (d && !d.ok && d.error) img.alt = '导航失败：' + String(d.error).slice(0, 120);
        liveState.lastSig = '';
      });
      liveState.url = ''; /* 只导航一次，轮询接管 */
    } else {
      liveState.lastSig = '';
    }
    if (!liveState.active) {
      liveState.active = true;
      activeStopLive = stopLive;
      liveness();
    }
  }

  function liveness() {
    if (!liveState.active) return;
    callEngine({ action: 'stream_poll', session: 'shared' }, function (d) {
      if (!liveState.active) return;
      if (d && d.ok) {
        if (liveState._img && d.sig && d.sig !== liveState.lastSig) {
          liveState.lastSig = d.sig;
          liveState._img.src = '/api/browser?action=shot&src=stream&session=shared&t=' + Date.now();
        }
        if (d.url && d.url !== liveState.url) {
          liveState.url = d.url;
          if (liveState._input) liveState._input.value = d.url;
        }
        liveRenderChips(d.tabs, d.active);
      }
      liveState.timer = setTimeout(liveness, 700);
    });
  }


  function render(body) {
    body.innerHTML = '';
    stopLive(); /* 重开窗口先停掉上一实例的引擎轮询，防双循环 */
    body.style.cssText += 'flex-direction:column;';

    /* 工具栏：地址栏 + 打开按钮 */
    var bar = el('div', 'zfw-bar');
    bar.style.cssText = 'display:flex;gap:6px;padding:8px;border-bottom:1px solid rgba(255,255,255,.08);align-items:center;';
    var input = el('input');
    input.placeholder = '输入网址，或直接输入文字搜索…';
    input.style.cssText = 'flex:1;padding:6px 10px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:#1f2027;color:#e8e8ee;font-size:13px;outline:none;';
    /* 【多搜索引擎】引擎选择下拉：必应/百度/谷歌/Yandex(俄罗斯)/DuckDuckGo(乌克兰) */
    var engSel = el('select');
    engSel.title = '选择搜索引擎（输入文字回车即用该引擎搜索）';
    engSel.style.cssText = 'flex:none;padding:6px 6px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:#1f2027;color:#e8e8ee;font-size:13px;outline:none;cursor:pointer;max-width:120px;';
    Object.keys(SEARCH_ENGINES).forEach(function (k) {
      var o = el('option', '', SEARCH_ENGINES[k].name);
      o.value = k;
      if (k === state.engine) o.selected = true;
      engSel.appendChild(o);
    });
    engSel.onchange = function () { state.engine = engSel.value; };
    var goBtn = el('button', '', '打开');
    goBtn.style.cssText = 'padding:6px 14px;border-radius:8px;border:none;background:#4a7dff;color:#fff;cursor:pointer;font-size:13px;';
    goBtn.onclick = function () { go(input.value.trim()); };
    input.addEventListener('keydown', function (ev) { if (ev.key === 'Enter') { ev.stopPropagation(); go(input.value.trim()); } });
    /* 三模式切换：📖 精排阅读 / 🌐 原样网页 / 🖥 真浏览（引擎实时画面，2026-11-30） */
    var readBtn = el('button', '', '📖');
    var rawBtn = el('button', '', '🌐');
    var liveBtn = el('button', '', '🖥');
    function paintModeBtns() {
      var off = 'background:rgba(255,255,255,.08);color:#c8c8d2;';
      var on = 'background:#4a7dff;color:#fff;';
      readBtn.style.cssText = 'padding:6px 10px;border-radius:8px;border:none;cursor:pointer;font-size:13px;' + (state.mode === 'read' ? on : off);
      readBtn.title = '阅读模式（净化精排版）';
      rawBtn.style.cssText = 'padding:6px 10px;border-radius:8px;border:none;cursor:pointer;font-size:13px;' + (state.mode === 'raw' ? on : off);
      rawBtn.title = '网页模式（原样渲染）';
      liveBtn.style.cssText = 'padding:6px 10px;border-radius:8px;border:none;cursor:pointer;font-size:13px;' + (state.mode === 'live' ? on : off);
      liveBtn.title = '真浏览模式（引擎真实 Chromium 画面：可点击/滚动/键盘输入，视频站可播）';
    }
    readBtn.onclick = function () { state.mode = 'read'; paintModeBtns(); rerender(); };
    rawBtn.onclick = function () { state.mode = 'raw'; paintModeBtns(); rerender(); };
    liveBtn.onclick = function () { state.mode = 'live'; paintModeBtns(); rerender(); };
    paintModeBtns();
    bar.appendChild(engSel); bar.appendChild(input); bar.appendChild(readBtn); bar.appendChild(rawBtn); bar.appendChild(liveBtn); bar.appendChild(goBtn);

    /* 书签条 */
    var marks = el('div', 'zfw-marks');
    marks.style.cssText = 'display:flex;gap:6px;padding:6px 8px;flex-wrap:wrap;border-bottom:1px solid rgba(255,255,255,.08);';

    /* 阅读区 */
    var view = el('div', 'zfw-view');
    view.style.cssText = 'flex:1;overflow:auto;padding:0;';
    /* 【2026-11-30 真浏览模式】挂引用：paintLive/live dom 需要 view/body/地址栏 */
    liveState.view = view; liveState._body = body; liveState._input = input;

    body.appendChild(bar); body.appendChild(marks); body.appendChild(view);

    /* 【2026-11-17d 多标签】标签栏：每标签独立 URL；切换=恢复该标签最后页面；"+"新建；"✕"关闭 */
    var tabBar = el('div', 'zfw-tabs');
    tabBar.style.cssText = 'display:flex;gap:4px;padding:6px 8px 0;border-bottom:1px solid rgba(255,255,255,.08);align-items:center;overflow-x:auto;';
    var tabPlus = el('button', '', '＋');
    tabPlus.title = '新建标签页';
    tabPlus.style.cssText = 'flex:none;padding:4px 10px;border-radius:8px 8px 0 0;border:1px solid rgba(255,255,255,.12);border-bottom:none;background:rgba(255,255,255,.05);color:#c8c8d2;cursor:pointer;font-size:13px;line-height:1;';
    tabPlus.onclick = function () { newTab(null); };
    function tabName(t) {
      if (!t.url) return '新标签页';
      try {
        var u = new URL(t.url);
        /* 【多搜索引擎】各引擎搜索页标签显示 🔍 关键词 */
        var engHosts = { 'www.bing.com': 'q', 'www.baidu.com': 'wd', 'www.google.com': 'q', 'yandex.com': 'text', 'duckduckgo.com': 'q', 'search.yahoo.co.jp': 'p', 'search.naver.com': 'query', 'parsijoo.ir': 'q', 'www.ecosia.org': 'q', 'www.qwant.com': 'q' };
        if (engHosts[u.hostname] && u.searchParams.get(engHosts[u.hostname])) return '🔍 ' + u.searchParams.get(engHosts[u.hostname]).slice(0, 16);
        return u.hostname.replace(/^www\./, '');
      } catch (e) { return '新标签页'; }
    }
    function renderTabs() {
      tabBar.querySelectorAll('.zfw-tab').forEach(function (n) { n.remove(); });
      state.tabs.forEach(function (t, i) {
        var tb = el('button', 'zfw-tab', esc(tabName(t)) + ' <span style="opacity:.5;font-size:11px;">✕</span>');
        tb.title = t.url || '新标签页';
        tb.style.cssText = 'flex:none;max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;padding:4px 10px;border-radius:8px 8px 0 0;border:1px solid ' +
          (i === state.active ? 'rgba(74,125,255,.6)' : 'rgba(255,255,255,.12)') + ';border-bottom:none;background:' +
          (i === state.active ? 'rgba(74,125,255,.18)' : 'rgba(255,255,255,.05)') + ';color:' +
          (i === state.active ? '#fff' : '#c8c8d2') + ';cursor:pointer;font-size:12px;line-height:1;';
        tb.querySelector('span').onclick = function (ev) { ev.stopPropagation(); closeTab(i); };
        tb.onclick = function () { switchTab(i); };
        tabBar.insertBefore(tb, tabPlus);
      });
    }
    function newTab(url) {
      /* 同 URL 已有标签 → 直接切过去，不重复开 */
      if (url) {
        var found = -1;
        state.tabs.forEach(function (t, i) { if (t.url === url) found = i; });
        if (found >= 0) return switchTab(found);
      }
      if (state.tabs.length >= 12) { view.innerHTML = '<div style="padding:24px;color:#e0b080;font-size:13px;">标签已达上限（12 个），请先关闭部分标签。</div>'; return; }
      state.tabs.push({ url: url || null });
      state.active = state.tabs.length - 1;
      renderTabs();
      if (url) go(url); else { input.value = ''; startPage(); }
    }
    function switchTab(i) {
      if (i === state.active) return;
      stopLive();
      state.active = i;
      renderTabs();
      var t = state.tabs[i];
      if (t.url) { input.value = t.url; go(t.url); }
      else { input.value = ''; startPage(); }
    }
    function closeTab(i) {
      stopLive();
      state.tabs.splice(i, 1);
      if (!state.tabs.length) { state.active = -1; renderTabs(); newTab(null); return; }
      var nb = Math.min(i, state.tabs.length - 1); /* 关谁就切到它右邻（没有则左邻） */
      state.active = -1; /* 强制走恢复流程 */
      renderTabs();
      var t = state.tabs[nb];
      state.active = nb;
      if (t.url) { input.value = t.url; go(t.url); }
      else { input.value = ''; startPage(); }
    }
    tabBar.appendChild(tabPlus);
    body.insertBefore(tabBar, marks);
    state.tabs.push({ url: null });
    state.active = 0;
    renderTabs();

    function renderMarks() {
      marks.innerHTML = '';
      state.marks.forEach(function (m) {
        var b = el('button', '', m.name);
        b.title = m.url;
        b.style.cssText = 'padding:4px 10px;border-radius:14px;border:1px solid rgba(255,255,255,.15);background:rgba(255,255,255,.06);color:#c8c8d2;cursor:pointer;font-size:12px;';
        b.onclick = function () { input.value = m.url; go(m.url); };
        marks.appendChild(b);
      });
    }

    function esc(s) {
      return String(s || '').replace(/[&<>"']/g, function (c) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
      });
    }

    /* 模板残留检测：Vue/Angular 花括号、Jinja/lnjia 块出现在渲染文本中 = 源站 JS 未跑成功 */
    function hasTemplateResidue(text) {
      if (!text) return false;
      return /\{\{\s*[\w$.[\]]+\s*\}\}/.test(text) || /\{%\s*(if|for|block)/.test(text);
    }

    /* 阅读模式渲染：用后端提取的纯文本做精排版（暗色卡片、标黄残留警告） */
    function renderReadMode(d, url) {
      var residue = hasTemplateResidue(d.text) && !d.html;
      var inner = '<div style="max-width:760px;margin:0 auto;padding:28px 20px 48px;color:#d8dae2;font-size:15px;line-height:1.85;letter-spacing:.2px;">' +
        '<h2 style="font-size:20px;margin:0 0 6px;color:#fff;line-height:1.4;">' + esc(d.title || '(无标题)') + '</h2>' +
        '<div style="color:#8a90a0;font-size:12px;margin-bottom:20px;padding-bottom:14px;border-bottom:1px solid rgba(255,255,255,.1);">' +
        esc(url) + ' · ' + (d.chars || 0) + ' 字符' + (d.cached ? ' · 缓存' : '') + '</div>';
      if (residue) {
        inner += '<div style="background:rgba(224,160,80,.12);border:1px solid rgba(224,160,80,.35);border-radius:10px;padding:10px 14px;margin-bottom:18px;font-size:13px;color:#e0b080;">' +
          '⚠ 该页面由前端脚本动态生成，代理抓不到渲染后的内容（含模板占位符）。建议 🌐 网页模式查看，或直接新标签页打开。</div>';
      }
      var paras = String(d.text || '').split('\n\n');
      inner += paras.map(function (p) {
        var t = esc(p.trim());
        if (!t) return '';
        if (/^#{1,3}\s/.test(p.trim())) return '<h3 style="font-size:16px;color:#e8e8ee;margin:22px 0 8px;">' + t.replace(/^#{1,3}\s/, '') + '</h3>';
        if (/^[-•*]\s/m.test(p) && p.trim().split('\n').length > 1) return '<ul style="margin:8px 0 8px 18px;padding:0;">' + p.trim().split('\n').map(function (li) { return '<li style="margin:4px 0;">' + esc(li.replace(/^[-•*]\s*/, '')) + '</li>'; }).join('') + '</ul>';
        return '<p style="margin:0 0 14px;">' + t.replace(/\n/g, '<br>') + '</p>';
      }).join('');
      inner += '</div>';
      view.innerHTML = '<div style="overflow:auto;height:100%;background:#1a1b22;">' + inner + '</div>';
    }

    /* 模式切换重渲染：阅读模式不需重新抓取直接复用数据；真浏览模式重挂引擎画面 */
    function rerender() {
      if (state.mode === 'live') { paintLive(state.current); return; }
      stopLive();
      view.style.display = '';
      if (!state.current || !state.lastData) return;
      if (state.mode === 'read') renderReadMode(state.lastData, state.current);
      else go(state.current);
    }

    /* 原样渲染后检测模板残留 → 顶部提示条建议切阅读模式 */
    function residueBanner(url) {
      var b = document.createElement('div');
      b.style.cssText = 'position:sticky;top:0;z-index:5;display:flex;gap:10px;align-items:center;padding:8px 14px;background:rgba(224,160,80,.14);border-bottom:1px solid rgba(224,160,80,.3);color:#e0b080;font-size:12px;';
      b.innerHTML = '<span>⚠ 页面含未渲染的模板占位符（站点脚本在沙箱内未执行成功）</span>' +
        '<button style="padding:3px 10px;border-radius:6px;border:none;background:#4a7dff;color:#fff;cursor:pointer;font-size:12px;">📖 切阅读模式</button>' +
        '<span style="flex:1;"></span><span style="cursor:pointer;color:#9aa0b0;">✕</span>';
      b.querySelector('button').onclick = function () { b.remove(); state.mode = 'read'; paintModeBtns(); if (state.lastData) renderReadMode(state.lastData, url); };
      b.querySelector('span:last-child').onclick = function () { b.remove(); };
      view.insertBefore(b, view.firstChild);
    }

    function go(url) {
      if (!url) return;
      /* 纯文字搜索：不像 URL（无点号/空格含中文等）→ 按所选搜索引擎跳转（多引擎，2026-11-XX） */
      var looksUrl = /^https?:\/\//.test(url) || /^[\w-]+(\.[\w-]+)+(\/|$|\?|:)/.test(url) || /^localhost(:\d+)?/.test(url);
      if (!looksUrl) {
        var eng = SEARCH_ENGINES[state.engine] || SEARCH_ENGINES.bing;
        url = eng.url + encodeURIComponent(url);
      }
      else if (!/^https?:\/\//.test(url)) url = 'https://' + url;
      input.value = url;
      state.current = url;
      /* 【2026-11-17d 多标签】导航同步记录到当前活动标签，切走再切回能恢复 */
      if (state.tabs[state.active]) state.tabs[state.active].url = url;
      /* 【2026-11-30 真浏览模式】引擎模式分派：导航进引擎真实 Chromium，视频流实时显示 */
      if (state.mode === 'live') { paintLive(url); return; }
      /* 【2026-11-17c 前端页面缓存】同会话内访问过的 proxy 页面秒开，不重复抓取 */
      if (!isEmbeddable(url) && state.pageCache && state.pageCache[url] && state.mode !== 'read') {
        paintFetch(state.pageCache[url], url, true);
        return;
      }
      /* 三级分派①：白名单可嵌站 → iframe 直开（零成本增强） */
      if (isEmbeddable(url)) {
        view.innerHTML = '<div style="padding:24px;color:#9aa0b0;font-size:13px;">⏳ 正在加载站点…</div>';
        var fr = el('iframe');
        fr.src = url;
        /* 【S-01 修复 2026-12-03】去掉 allow-same-origin（审计反模式：与 allow-scripts 同开时 sandbox 失效）：
           白名单站文档落入不透明源，脚本/表单仍可用，但摸不到自身存储与宿主源 */
        fr.setAttribute('sandbox', 'allow-scripts allow-forms');
        fr.style.cssText = 'width:100%;height:100%;border:none;background:#fff;display:none;';
        fr.setAttribute('referrerpolicy', 'no-referrer');
        var loaded = false; /* 修复闪烁：bing 等站重定向会触发多次 onload，仅首次处理，避免反复清空重建视图 */
        fr.onload = function () {
          if (loaded) return;
          loaded = true;
          fr.style.display = 'block';
          var ph = view.querySelector('div');
          if (ph && ph !== fr) ph.remove();
        };
        view.appendChild(fr);
        return;
      }
      /* 【2026-11-19 初始提速】网页模式不再等 /api/webpage/fetch 全量抓完才渲染——
         直接挂 /api/webproxy 流式 iframe，浏览器边收边画（省去双重抓取的白等时间）。
         阅读模式仍走全量抓取（需要正文提取）。 */
      if (state.mode !== 'read') {
        paintProxy(url, true);
        return;
      }
      view.innerHTML = '';
      var pbar = el('div');
      pbar.style.cssText = 'position:absolute;top:0;left:0;height:3px;width:0;background:linear-gradient(90deg,#4a7dff,#8a5cff);border-radius:0 2px 2px 0;transition:width .25s ease;z-index:9;box-shadow:0 0 6px rgba(74,125,255,.5);';
      var tip = el('div', '', '<span style="position:absolute;top:8px;left:12px;font-size:11px;color:#6b7180;">加载中…</span>');
      tip.style.cssText = 'position:relative;flex:0;height:0;';
      view.style.position = 'relative';
      view.appendChild(pbar);
      view.appendChild(tip);
      var t0 = Date.now();
      var pct = 0;
      var elapsedTimer = setInterval(function () {
        /* 渐进式假进度：前段快后段慢，最大 92%，真实完成由 done() 置 100 */
        /* 【2026-11-30 兜底】25 秒硬上限自停，防 done() 未达（请求悬挂）时 150ms 空转永续 */
        var elapsed = (Date.now() - t0) / 1000;
        if (elapsed > 25) { clearInterval(elapsedTimer); return; }
        pct = Math.min(92, pct + (pct < 30 ? 6 : pct < 70 ? 3 : 1) * Math.max(.3, 1 - elapsed / 15));
        pbar.style.width = pct + '%';
        tip.firstChild.textContent = '加载中… ' + elapsed.toFixed(1) + 's';
      }, 150);
      var done = function (ok) {
        clearInterval(elapsedTimer);
        pbar.style.width = '100%';
        setTimeout(function () { pbar.remove(); tip.remove(); }, ok ? 300 : 0);
      };
      fetch('/api/webpage/fetch?url=' + encodeURIComponent(url))
        .then(function (r) { return r.json(); })
        .then(function (d) {
          done(!!d.ok);
          /* 【2026-11-17c】若等待期间用户已跳到别的页面，丢弃过期结果防闪烁 */
          if (state.current !== url) return;
          if (!d.ok) {
            var hint = (String(d.err || '').indexOf('SSL') >= 0 || String(d.err || '').indexOf('handshake') >= 0)
              ? '<br><span style="font-size:12px;color:#9aa0b0;">该站点 HTTPS 握手失败（网络环境限制），建议新标签页直开。</span>' : '';
            view.innerHTML = '<div style="padding:24px;color:#e07b7b;font-size:13px;">❌ 抓取失败：' + esc(d.err) + hint +
              '<br><a href="' + esc(url) + '" target="_blank" style="color:#4a7dff;">↗ 在新标签页打开</a></div>';
            return;
          }
          paintFetch(d, url, false);
        })
        .catch(function () {
          done(false);
          view.innerHTML = '<div style="padding:24px;color:#e07b7b;font-size:13px;">❌ 网络错误，<a href="' + esc(url) + '" target="_blank" style="color:#4a7dff;">↗ 新标签页打开</a></div>';
        });
    }

    /* 【2026-11-19 初始提速】流式代理 iframe：跳过全量抓取，浏览器原生边收边画。
       progress=true 时带顶部细进度条（onload 后移除）。返回 paint 句柄供缓存命中复用。 */
    function paintProxy(url, withProgress) {
      view.innerHTML = '';
      var fr = el('iframe');
      fr.src = '/api/webproxy?url=' + encodeURIComponent(url);
      /* 【S-01 修复 2026-12-03】去掉 allow-same-origin：代理文档落入不透明源（后端 HTML 另有 CSP: sandbox 双保险），
         即使后端 CSP 缺口（如 SVG 文档未覆盖）也拿不到本服务源 */
      fr.setAttribute('sandbox', 'allow-scripts allow-forms');
      fr.setAttribute('referrerpolicy', 'no-referrer');
      fr.style.cssText = 'width:100%;height:100%;border:none;background:#fff;';
      view.appendChild(fr);
      if (!withProgress) return;
      var pbar = el('div');
      pbar.style.cssText = 'position:absolute;top:0;left:0;height:3px;width:0;background:linear-gradient(90deg,#4a7dff,#8a5cff);border-radius:0 2px 2px 0;transition:width .25s ease;z-index:9;box-shadow:0 0 6px rgba(74,125,255,.5);';
      view.style.position = 'relative';
      view.appendChild(pbar);
      var t0 = Date.now(), pct = 0;
      var timer = setInterval(function () {
        var s = (Date.now() - t0) / 1000;
        /* 【2026-11-30 兜底】25 秒硬上限自停，防代理流永不 onload 时 150ms 空转永续 */
        if (s > 25) { clearInterval(timer); return; }
        pct = Math.min(92, pct + (pct < 30 ? 6 : pct < 70 ? 3 : 1) * Math.max(.3, 1 - s / 15));
        pbar.style.width = pct + '%';
      }, 150);
      fr.onload = function () { clearInterval(timer); pbar.style.width = '100%'; setTimeout(function () { pbar.remove(); }, 300); };
    }

    /* 【2026-11-17c 抽取】抓取成功后的渲染逻辑（原 go() 内联），供缓存命中/预取复用 */
    function paintFetch(d, url, fromCache) {
      state.lastData = d;
      if (!state.pageCache) state.pageCache = {};
      if (d.html && d.html.length < 3000000) state.pageCache[url] = d; /* 上限约 3MB/页，防爆内存 */
      if (state.mode === 'read') { renderReadMode(d, url); return; }
      /* 【2026-11-18 流式加载】网页模式改为 iframe src 直连 /api/webproxy 代理：
         浏览器原生流式渲染——HTML 到一点画一点、CSS/JS 并行加载，不再等全量抓取
         结束才显示；代理回传完整文档，style/script 正常解析，不再裸露样式源码。
         页内链接已被后端 _rewrite_html 改写为代理路径，点击自然在 iframe 内部跳转。
         d.html 仍缓存供阅读模式秒切。 */
      view.innerHTML = '';
      var fr = el('iframe');
      fr.src = '/api/webproxy?url=' + encodeURIComponent(url);
      /* 【S-01 修复 2026-12-03】去掉 allow-same-origin（同 paintProxy：防代理文档借本服务源） */
      fr.setAttribute('sandbox', 'allow-scripts allow-forms');
      fr.setAttribute('referrerpolicy', 'no-referrer');
      fr.style.cssText = 'width:100%;height:100%;border:none;background:#fff;display:none;';
      var loaded = false;
      /* 【2026-11-18 空白兜底】部分站（如必应）自身 JS 在沙箱内跳转/清空文档 → iframe 空白。
         双保险：① 8s 未 onload → 降级阅读模式；② onload 后检测文档可见文本过短 → 同样降级。 */
      var fallback = function () {
        if (loaded) return; loaded = true;
        clearTimeout(guard);
        if (state.current !== url) return;
        /* 强制切阅读模式（更新按钮态），有缓存秒渲，无缓存重新抓取正文 */
        state.mode = 'read';
        if (typeof paintModeBtns === 'function') paintModeBtns();
        if (state.lastData && state.lastData.url === url) renderReadMode(state.lastData, url);
        else fetch('/api/webpage/fetch?url=' + encodeURIComponent(url))
          .then(function (r) { return r.json(); })
          .then(function (d) { if (state.current === url && d.ok) paintFetch(d, url, false); });
      };
      var guard = setTimeout(fallback, 8000);
      fr.onerror = fallback;
      fr.onload = function () {
        if (loaded) return;
        /* 【S-01 修复 2026-12-03】sandbox 后代理文档为不透明源：contentDocument 返回 null（不抛异常），
           必须区分「读不到=null=正常显示」与「读到且文本过短=空白页降级」，否则正常页全被误降级阅读模式 */
        try {
          var doc = fr.contentDocument;
          if (doc && doc.body) {
            var txt = (doc.body.innerText || '').trim();
            if (txt.length < 30) { setTimeout(fallback, 600); return; } /* 稍等 JS 渲染再判 */
          }
          /* doc=null（sandbox 不透明源读不到）→ 视为正常渲染直接显示；空白兜底仍有 8s guard */
        } catch (e) { /* 抛异常（个别浏览器行为）= 跨源不可读 → 视为正常渲染 */ }
        clearTimeout(guard);
        loaded = true;
        fr.style.display = 'block';
        if (state.current === url) input.value = url;
      };
      view.appendChild(fr);
    }

    function loadMarks() {
      fetch('/api/webmarks').then(function (r) { return r.json(); }).then(function (d) {
        if (d.ok) { state.marks = d.list || []; renderMarks(); }
      }).catch(function () {});
    }

    function addPrompt() {
      _dlgPrompt('书签 URL：', '').then(function (url) {
        if (!url) return;
        _dlgPrompt('书签名称：', url.replace(/^https?:\/\//, '').split('/')[0]).then(function (name) {
          if (!name) return;
          fetch('/api/webmarks', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'add', name: name, url: url })
          }).then(function (r) { return r.json(); }).then(function (d) {
            if (d.ok) { state.marks = d.list || []; renderMarks(); }
          });
        });
      });
    }

    var addBtn = el('button', '', '＋ 添加书签');
    addBtn.style.cssText = 'padding:4px 10px;border-radius:14px;border:1px dashed rgba(255,255,255,.25);background:transparent;color:#9aa0b0;cursor:pointer;font-size:12px;';
    addBtn.onclick = addPrompt;
    marks.appendChild(addBtn);

    /* 先用内置默认书签渲染骨架，秒开不等 API；API 回来后若不同再刷新 */
    if (!state.marks.length) {
      state.marks = [
        { id: 'baidu', name: '百度搜索', url: 'https://www.baidu.com' },
        { id: 'google', name: '谷歌搜索', url: 'https://www.google.com' },
        { id: 'bing', name: '必应搜索', url: 'https://www.bing.com' },
        { id: 'yandex', name: '俄罗斯搜索(Yandex)', url: 'https://yandex.com' },
        { id: 'ukr', name: '乌克兰搜索(meta.ua)', url: 'https://meta.ua/' },
        { id: 'yahoojp', name: '日本搜索(Yahoo Japan)', url: 'https://www.yahoo.co.jp/' },
        { id: 'naver', name: '韩国搜索(Naver)', url: 'https://www.naver.com/' },
        { id: 'parsijoo', name: '伊朗搜索(Parsijoo)', url: 'https://parsijoo.ir/' },
        { id: 'ecosia', name: '德国搜索(Ecosia)', url: 'https://www.ecosia.org/' },
        { id: 'qwant', name: '法国搜索(Qwant)', url: 'https://www.qwant.com/' },
        { id: 'gh-trending', name: 'GitHub Trending', url: 'https://github.com/trending' },
        { id: 'wiki', name: '维基百科', url: 'https://zh.wikipedia.org/wiki/Wikipedia:%E9%A6%96%E9%A1%B5' }
      ];
      renderMarks();
    }
    loadMarks();
    /* 【2026-11-17 b 内部跳转+地址栏回填】接收沙箱 iframe 内的链接点击 → 回填地址栏 → go() 内部导航。
       listener 只绑一次（防多次 render 重复绑定导致一个点击触发多次 go()），但通过 activeNav 始终路由到最新实例 */
    activeNav = { input: input, go: go };
    if (!window.__zfwNavBound) {
      window.__zfwNavBound = true;
      window.addEventListener('message', function (ev) {
        if (ev.origin !== location.origin) return; /* 【安全】只接受同源消息，防跨源 iframe 伪造导航指令 */
        var d = ev.data;
        if (d && d.zfwNav && typeof d.zfwNav === 'string' && activeNav) {
          activeNav.input.value = d.zfwNav; /* 地址栏同步显示当前页面 URL */
          activeNav.go(d.zfwNav);
        }
      });
    }
    /* 【2026-11-17c 初始秒开】打开窗口先渲染瞬时起始页（书签大按钮，0 网络等待），
       不再阻塞等首个外站书签抓取（GitHub 直抓 3~4s）。用户点书签/搜索才真正出网；
       同时后台静默预取首个书签，等用户点它时已走前端缓存秒开 */
    function startPage() {
      stopLive();
      view.style.display = '';
      view.innerHTML = '';
      var wrap = el('div', '', '');
      wrap.style.cssText = 'max-width:640px;margin:48px auto;padding:0 20px;';
      var h = el('div', '', '🚀 i网页');
      h.style.cssText = 'font-size:22px;color:#fff;margin-bottom:6px;';
      var tip = el('div', '', '输入网址或直接输入文字搜索，也可点击下方书签快速打开');
      tip.style.cssText = 'color:#8a90a0;font-size:13px;margin-bottom:24px;';
      wrap.appendChild(h); wrap.appendChild(tip);
      var grid = el('div', '', '');
      grid.style.cssText = 'display:flex;flex-wrap:wrap;gap:10px;';
      state.marks.forEach(function (m) {
        var b = el('button', '', m.name);
        b.style.cssText = 'padding:12px 18px;border-radius:12px;border:1px solid rgba(255,255,255,.12);background:rgba(255,255,255,.05);color:#d8dae2;cursor:pointer;font-size:14px;';
        b.onmouseenter = function () { b.style.background = 'rgba(74,125,255,.2)'; };
        b.onmouseleave = function () { b.style.background = 'rgba(255,255,255,.05)'; };
        b.onclick = function () { input.value = m.url; go(m.url); };
        grid.appendChild(b);
      });
      wrap.appendChild(grid);
      view.appendChild(wrap);
    }
    startPage();
    /* 【2026-11-19 去重】loadMarks 已在上方(396行)调用过，此处重复调用会双请求 API，已移除 */
  }

  window.ZFWeb = {
    onOpen: function (body) { render(body); },
    onClose: function () { if (activeStopLive) activeStopLive(); /* 真浏览轮询兜底清理（2026-11-30） */ }
  };
})();
