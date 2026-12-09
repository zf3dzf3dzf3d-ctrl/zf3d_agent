/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== app-canvas-engine-node.js ==== */
/* ============================================================
 * app-canvas-engine-node.js - 无限画布「游戏引擎节点」
 * 零侵入：不改动任何现有文件逻辑，只往画布上挂一个可拖拽的
 * iframe 节点，内嵌 /engine2d/（内置 2D 游戏引擎演示）。
 *
 * 用法：
 *   1. 画布空白处右键 → 弹出菜单点「🎮 游戏引擎」
 *   2. 或控制台：EngineNode.add() / EngineNode.add(url, x, y)
 *   3. 顶栏按钮（自动注入到设置齿轮旁）：点一次开一个节点
 *
 * 节点特性：标题栏拖拽移动 / 尺寸拉手 / 刷新 / 新窗口打开 / 关闭
 * 挂 window.EngineNode
 * ============================================================ */
(function () {
  'use strict';

  var Z = 9000;          // 引擎节点层
  var _seq = 0;
  var _nodes = [];
  var PREF_KEY = 'engineNodesState.v1';
  var _saveTimer = 0;

  /* ---------- 位置/尺寸持久化（统一走后端 JSON：/api/user-preferences） ---------- */
  function saveState() {
    try {
      var data = _nodes.map(function (n) {
        var el = n.el;
        return {
          url: n.url,
          x: parseInt(el.style.left, 10) || 0,
          y: parseInt(el.style.top, 10) || 0,
          w: el.offsetWidth, h: el.offsetHeight
        };
      });
      _postPrefs(data);
    } catch (e) {}
  }
  // 节流：拖拽/缩放频繁触发时合并请求（beforeunload 走 keepalive 不节流）
  function _postPrefs(data, keepalive) {
    try {
      var payload = JSON.stringify({ preferences: { engineNodes: data } });
      fetch('/api/user-preferences', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: payload,
        keepalive: !!keepalive
      }).catch(function () {});
    } catch (e) {}
  }
  function saveStateThrottled() {
    if (_saveTimer) return;
    _saveTimer = setTimeout(function () { _saveTimer = 0; saveState(); }, 300);
  }
  function saveStateNow() { if (_saveTimer) { clearTimeout(_saveTimer); _saveTimer = 0; } _postPrefs(_collect(), true); }
  function _collect() {
    return _nodes.map(function (n) {
      var el = n.el;
      return {
        url: n.url,
        x: parseInt(el.style.left, 10) || 0,
        y: parseInt(el.style.top, 10) || 0,
        w: el.offsetWidth, h: el.offsetHeight
      };
    });
  }
  // 异步从后端 JSON 读取（callback 形式，boot 时等待回调）
  function loadState(cb) {
    try {
      fetch('/api/user-preferences').then(function (r) { return r.json(); }).then(function (j) {
        var prefs = (j && j.preferences) || {};
        var arr = prefs[PREF_KEY] || prefs.engineNodes || [];
        cb(Array.isArray(arr) ? arr : []);
      }).catch(function () { cb([]); });
    } catch (e) { cb([]); }
  }

  function _canvas() { return document.getElementById('canvasArea'); }

  // 画布坐标系中的最小 y：保证节点标题栏不会被页面顶栏遮挡（永远可抓取拖拽）
  function _minY() {
    var canvas = _canvas();
    if (!canvas) return 0;
    var cr = canvas.getBoundingClientRect();
    var tb = document.querySelector('.topbar');
    var tbBottom = tb ? tb.getBoundingClientRect().bottom : 0;
    // 顶栏底部在画布内容坐标系中的 y（含滚动偏移），再留 2px 余量
    return Math.max(0, Math.round(tbBottom - cr.top + (canvas.scrollTop || 0)) + 2);
  }

  function toast(msg) {
    try { if (window.App && App._toast) return void App._toast(msg); } catch (e) {}
    try { console.log('[EngineNode]', msg); } catch (e2) {}
  }

  /* ---------- 创建节点 ---------- */
  function add(url, x, y, w, h) {
    var canvas = _canvas();
    if (!canvas) { toast('画布未就绪'); return null; }
    url = url || '/canvas/engine2d/index.html';

    // 缺省位置：画布视口中心附近，轻微错开
    if (x == null) {
      var r = canvas.getBoundingClientRect();
      x = Math.round(r.width / 2 - 300 + (_seq % 5) * 36 + (canvas.scrollLeft || 0));
      y = Math.round(r.height / 2 - 220 + (_seq % 5) * 30 + (canvas.scrollTop || 0));
    }
    w = w || 768; h = h || 432;   // 默认 16:9

    // 边界钳制：标题栏永远不被顶栏遮挡（minY 随画布滚动动态计算）
    y = Math.max(y, _minY());

    var id = 'engine-node-' + (++_seq);

    var el = document.createElement('div');
    el.className = 'engine-node';
    el.id = id;
    el.style.cssText =
      'position:absolute;left:' + x + 'px;top:' + y + 'px;width:' + w + 'px;height:' + h + 'px;' +
      'z-index:' + (Z + _seq) + ';background:#1a1f26;border:1px solid #3a4150;' +
      'border-radius:10px;box-shadow:0 8px 32px rgba(0,0,0,.5);' +
      'display:flex;flex-direction:column;overflow:hidden;min-width:320px;min-height:240px;';

    // ---- 标题栏 ----
    var bar = document.createElement('div');
    bar.style.cssText =
      'height:34px;flex:0 0 34px;display:flex;align-items:center;gap:6px;padding:0 8px;' +
      'background:#222833;' +
      'cursor:move;user-select:none;border-bottom:1px solid #2c3340;font:12px/1 sans-serif;color:#c8ceda;';
    bar.innerHTML =
      '<span style="font-size:14px">🎮</span>' +
      '<span style="flex:1;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;opacity:.9">游戏引擎 · engine2d</span>' +
      '<button data-act="reload" title="刷新" style="_btn">↻</button>' +
      '<button data-act="pop"   title="新窗口打开" style="_btn">↗</button>' +
      '<button data-act="max"   title="最大化（双击标题栏同样生效）" style="_btn"><svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" style="display:block;margin:auto"><rect x="3" y="3" width="10" height="10" rx="1.5"/></svg></button>' +
      '<button data-act="close" title="关闭" style="_btn"><svg width="12" height="12" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" style="display:block;margin:auto"><path d="M4 4l8 8M12 4l-8 8"/></svg></button>';
    bar.innerHTML = bar.innerHTML.replace(/_btn/g,
      'height:22px;min-width:22px;padding:0 4px;border:1px solid #3a4150;background:transparent;' +
      'color:#c8ceda;border-radius:5px;cursor:pointer;font-size:12px;line-height:1;');

    // ---- iframe ----
    var frame = document.createElement('iframe');
    frame.src = url;
    frame.style.cssText = 'flex:1;width:100%;border:0;background:#1a1f26;';
    frame.setAttribute('allow', 'autoplay; gamepad');

    // ---- 右下角尺寸拉手 ----
    var grip = document.createElement('div');
    grip.style.cssText =
      'position:absolute;right:0;bottom:0;width:16px;height:16px;cursor:nwse-resize;' +
      'background:linear-gradient(135deg,transparent 50%,rgba(200,206,218,.45) 50%);';

    // ---- 四边 + 四角缩放边条（覆盖在 iframe 上方，保证可拖） ----
    var edges = ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'];
    var edgeEls = {};
    var cur = {
      n:  ['top:0;left:0;right:0;height:6px;cursor:ns-resize;'],
      s:  ['bottom:0;left:0;right:0;height:6px;cursor:ns-resize;'],
      e:  ['right:0;top:0;bottom:0;width:6px;cursor:ew-resize;'],
      w:  ['left:0;top:0;bottom:0;width:6px;cursor:ew-resize;'],
      ne: ['right:0;top:0;width:14px;height:14px;cursor:nesw-resize;'],
      nw: ['left:0;top:0;width:14px;height:14px;cursor:nwse-resize;'],
      se: ['right:0;bottom:0;width:14px;height:14px;cursor:nwse-resize;'],
      sw: ['left:0;bottom:0;width:14px;height:14px;cursor:nesw-resize;']
    };
    edges.forEach(function (dir) {
      var d = document.createElement('div');
      d.setAttribute('data-edge', dir);
      d.style.cssText = 'position:absolute;z-index:5;' + cur[dir][0];
      edgeEls[dir] = d;
      el.appendChild(d);
    });

    el.appendChild(bar);
    el.appendChild(frame);
    el.appendChild(grip);
    canvas.appendChild(el);

    var node = { id: id, el: el, bar: bar, frame: frame, url: url };   // bar 补上：toggleMax 需要
    _nodes.push(node);
    try { if (window.CanvasNodeLock) CanvasNodeLock.register({ id: id, el: el }); } catch (e0) {}

    // ---- 拖拽移动（rAF 节流 + 拖拽期间屏蔽 iframe 抢事件/重绘） ----
    function startDragOverlay() {
      frame.style.pointerEvents = 'none';
      // 覆盖层：拖拽期间挡住 iframe 的合成渲染事件
      var ov = document.createElement('div');
      ov.style.cssText = 'position:absolute;inset:0;z-index:4;background:transparent;';
      el.appendChild(ov);
      // 关键优化：拖拽期间隐藏 iframe，彻底停止其合成层重绘（游戏内部状态不受影响）
      frame.style.visibility = 'hidden';
      el.style.willChange = 'left, top, width, height';
      return function () {
        frame.style.pointerEvents = '';
        frame.style.visibility = '';
        el.style.willChange = '';
        if (ov.parentNode) ov.remove();
      };
    }
    bar.addEventListener('pointerdown', function (ev) {
      if (ev.target.tagName === 'BUTTON') return;
      if (node._max) return;   // 最大化状态下禁用拖拽（由还原操作恢复）
      var sx = ev.clientX, sy = ev.clientY;
      var ox = parseInt(el.style.left, 10), oy = parseInt(el.style.top, 10);
      el.style.zIndex = ++Z;
      var endOverlay = startDragOverlay();
      var pending = null, raf = 0;
      function apply() {
        raf = 0;
        if (pending == null) return;
        var nx = ox + pending.x - sx, ny = oy + pending.y - sy;
        // 标题栏永远不被顶栏遮挡，其余方向自由（画布可滚动）
        ny = Math.max(ny, _minY());
        el.style.left = nx + 'px';
        el.style.top  = ny + 'px';
        pending = null;
      }
      function mv(e) {
        pending = { x: e.clientX, y: e.clientY };
        if (!raf) raf = requestAnimationFrame(apply);
      }
      function up() {
        document.removeEventListener('pointermove', mv);
        document.removeEventListener('pointerup', up);
        if (raf) { cancelAnimationFrame(raf); raf = 0; }
        try { document.body.style.userSelect = ''; } catch (e2) {}
        endOverlay();
        saveState();
      }
      document.addEventListener('pointermove', mv);
      document.addEventListener('pointerup', up);
      try { bar.setPointerCapture && bar.setPointerCapture(ev.pointerId); } catch (e2) {}
      try { document.body.style.userSelect = 'none'; } catch (e2) {}
      ev.preventDefault();
    });
    // 点击节点置顶
    el.addEventListener('mousedown', function () { el.style.zIndex = ++Z; }, true);

    // ---- 缩放（四边 + 四角，pointer capture） ----
    function startResize(dir, ev) {
      ev.stopPropagation(); ev.preventDefault();
      var sx = ev.clientX, sy = ev.clientY;
      var ol = parseInt(el.style.left, 10), ot = parseInt(el.style.top, 10);
      var ow = el.offsetWidth, oh = el.offsetHeight;
      var MINW = 320, MINH = 240;
      var endOverlay = startDragOverlay();
      var pending = null, raf = 0;
      function apply() {
        raf = 0;
        if (!pending) return;
        var dx = pending.x - sx, dy = pending.y - sy;
        if (dir.indexOf('e') >= 0) el.style.width  = Math.max(MINW, ow + dx) + 'px';
        if (dir.indexOf('s') >= 0) el.style.height = Math.max(MINH, oh + dy) + 'px';
        if (dir.indexOf('w') >= 0) {
          var nw = Math.max(MINW, ow - dx);
          el.style.left = (ol + (ow - nw)) + 'px';
          el.style.width = nw + 'px';
        }
        if (dir === 'n' || dir === 'ne' || dir === 'nw') {
          var nh = Math.max(MINH, oh - dy);
          el.style.top = (ot + (oh - nh)) + 'px';
          el.style.height = nh + 'px';
        }
        pending = null;
      }
      function mv(e) {
        pending = { x: e.clientX, y: e.clientY };
        if (!raf) raf = requestAnimationFrame(apply);
      }
      function up() {
        document.removeEventListener('pointermove', mv);
        document.removeEventListener('pointerup', up);
        if (raf) { cancelAnimationFrame(raf); raf = 0; }
        try { document.body.style.userSelect = ''; } catch (e2) {}
        endOverlay();
        saveState();
      }
      document.addEventListener('pointermove', mv);
      document.addEventListener('pointerup', up);
      try { document.body.style.userSelect = 'none'; } catch (e2) {}
    }
    edges.forEach(function (dir) {
      edgeEls[dir].addEventListener('pointerdown', function (ev) { startResize(dir, ev); });
    });

    // ---- 按钮动作 ----
    bar.addEventListener('click', function (ev) {
      var act = ev.target.getAttribute && ev.target.getAttribute('data-act');
      if (!act) return;
      if (act === 'close') remove(node);
      else if (act === 'reload') { frame.src = url; toast('引擎节点已刷新'); }
      else if (act === 'pop') window.open(url, '_blank');
      else if (act === 'max') { toggleMaxOf(node); }
    });

    // ---- 双击标题栏：最大化 / 还原 ----
    var _dblT = 0;
    bar.addEventListener('dblclick', function (ev) {
      if (ev.target.tagName === 'BUTTON') return;
      toggleMaxOf(node);   // 【修复】原调用 toggleMax(node) 读已废弃的 n.bar 导致崩溃
    });

    function toggleMax(n) {
      var e = n.el, b = bar, f = n.frame;
      if (!b) return; // 老状态节点无标题栏，跳过
      var btn = b.querySelector('[data-act="max"]');
      if (!n._max) {
        // 记录原位置尺寸，然后铺满画布视口
        n._restore = {
          left: e.style.left, top: e.style.top,
          w: e.style.width || e.offsetWidth + 'px',
          h: e.style.height || e.offsetHeight + 'px'
        };
        var cv = _canvas();
        var r = cv ? cv.getBoundingClientRect() : { width: window.innerWidth, height: window.innerHeight };
        e.style.left = (cv ? (cv.scrollLeft || 0) : 0) + 'px';
        e.style.top  = (cv ? (cv.scrollTop || 0) : 0) + 'px';
        e.style.width  = Math.round(r.width) + 'px';
        e.style.height = Math.round(r.height) + 'px';
        e.style.borderRadius = '0';
        e.style.zIndex = ++Z;
        if (btn) { btn.textContent = '❐'; btn.title = '还原大小'; }
        n._max = true;
        toast('引擎已最大化（双击标题栏或点 ❐ 还原）');
      } else {
        var rs = n._restore || {};
        e.style.left = rs.left || '0px';
        e.style.top  = rs.top  || '0px';
        e.style.width  = rs.w || '768px';
        e.style.height = rs.h || '432px';
        e.style.borderRadius = '10px';
        if (btn) { btn.textContent = '□'; btn.title = '最大化'; }
        n._max = false;
      }
      saveState();
    }
    node._toggleMax = function () { toggleMax(node); };
    // 暴露给内部统一调用
    function toggleMaxOf(n) { if (n && n._toggleMax) n._toggleMax(); }

    saveState();

    toast('🎮 游戏引擎节点已创建');
    return node;
  }

  /* ---------- 移除 ---------- */
  function remove(node) {
    if (!node) return;
    try { if (window.CanvasNodeLock) CanvasNodeLock.unregister({ id: node.id, el: node.el }); } catch (e0) {}
    var i = _nodes.indexOf(node);
    if (i >= 0) _nodes.splice(i, 1);
    if (node.el && node.el.parentNode) node.el.parentNode.removeChild(node.el);
    saveState();
  }
  function closeAll() { while (_nodes.length) remove(_nodes[0]); }

  /* ---------- 游戏内"退出"按钮支持 ----------
   * 游戏页面（engine2d/*.html）点「退出游戏」时 postMessage 过来，
   * 这里关闭对应的引擎节点（按事件源 iframe 匹配）。 */
  window.addEventListener('message', function (ev) {
    try {
      if (ev.origin !== location.origin) return; // 【P0安全】仅接受同源消息，防跨源伪造关闭指令
      var d = ev.data;
      if (!d || d.type !== 'engine-node:close') return;
      for (var i = _nodes.length - 1; i >= 0; i--) {
        var n = _nodes[i];
        if (n.frame && n.frame.contentWindow === ev.source) { remove(n); toast('游戏已退出，引擎节点已关闭'); }
      }
    } catch (e) {}
  });

  /* ---------- 顶栏按钮注入 ---------- */
  function injectToolbarButton() {
    // 已整合进「更多」下拉（app-canvas-more-menu.js），不再单独注入顶栏按钮
    return;
    if (document.getElementById('btnEngineNode')) return;
    var host = document.getElementById('btnSettings') || document.getElementById('settingsBtn');
    if (!host) {
      // 兜底：找顶栏任意容器
      host = document.querySelector('.topbar, .toolbar, header') || document.body;
    }
    var btn = document.createElement('button');
    btn.id = 'btnEngineNode';
    btn.title = '在画布上打开游戏引擎节点';
    btn.textContent = '🎮';
    btn.style.cssText =
      'margin-left:6px;height:28px;min-width:30px;padding:0 6px;border:none;' +
      'background:transparent;color:inherit;opacity:.65;border-radius:6px;cursor:pointer;font-size:14px;';
    btn.addEventListener('mouseenter', function () { btn.style.opacity = '1'; });
    btn.addEventListener('mouseleave', function () { btn.style.opacity = '.65'; });
    btn.addEventListener('click', function () {
      // 开关式：已打开 → 关闭；未打开 → 打开（同时只允许一个）
      if (_nodes.length) { closeAll(); toast('游戏引擎节点已关闭'); }
      else add();
    });
    if (host !== document.body && host.parentNode) host.parentNode.insertBefore(btn, host.nextSibling);
    else host.appendChild(btn);
  }

  /* ---------- 右键菜单注入（画布空白处） ---------- */
  function injectContextMenu() {
    // 已禁用：右键菜单不再出现「游戏引擎节点」入口（仍可通过更多菜单打开）
    return;
    var canvas = _canvas();
    if (!canvas) return;
    canvas.addEventListener('contextmenu', function (ev) {
      // 只在画布空白处生效（与系统右键创建条并存：延时插入，避免干扰原生菜单渲染）
      var t = ev.target;
      if (t !== canvas && !t.classList.contains('canvas-grid') && t.id !== 'canvasArea') return;
      setTimeout(function () {
        if (document.getElementById('ctx-engine-node')) return;
        var menu = document.createElement('div');
        menu.id = 'ctx-engine-node';
        menu.textContent = '🎮 游戏引擎节点';
        menu.style.cssText =
          'position:fixed;left:' + ev.clientX + 'px;top:' + ev.clientY + 'px;z-index:99999;' +
          'background:#222833;border:1px solid #3a4150;color:#c8ceda;border-radius:8px;' +
          'padding:8px 14px;font:13px/1.4 sans-serif;cursor:pointer;' +
          'box-shadow:0 6px 24px rgba(0,0,0,.5);user-select:none;';
        menu.addEventListener('mouseenter', function () { menu.style.background = 'rgba(61,220,132,.15)'; });
        menu.addEventListener('mouseleave', function () { menu.style.background = '#161b22'; });
        menu.addEventListener('click', function () { add(null, ev.clientX, ev.clientY - 40); menu.remove(); });
        document.body.appendChild(menu);
        var kill = function () { if (menu.parentNode) menu.remove(); document.removeEventListener('mousedown', kill, true); };
        setTimeout(function () { document.addEventListener('mousedown', kill, true); }, 50);
      }, 60);
    }, true);
  }

  /* ---------- 启动 ---------- */
  function boot(retries) {
    if (document.readyState === 'complete' || document.readyState === 'interactive') {
      injectToolbarButton(); injectContextMenu();
      // 恢复上次保存的引擎节点（位置/尺寸）
      // 注意：readyState=interactive 时 #canvasArea 可能尚未渲染，
      // 必须等画布真正可用再恢复，否则 add() 返回 null 导致保存的节点静默丢失
      var canvas = _canvas();
      if (!canvas) {
        if ((retries || 0) < 40) setTimeout(function () { boot((retries || 0) + 1); }, 500);
        return;
      }
      var saved = [];
      var restored = false;
      function afterLoad() {
        if (restored) return; restored = true;
        if (saved && saved.length) {
          saved.forEach(function (s) { add(s.url, s.x, s.y, s.w, s.h); });
          toast('已恢复 ' + saved.length + ' 个游戏引擎节点');
        }
        // 兜底：页面关闭/刷新前再存一次（keepalive 确保请求不被中断），确保最后状态不丢
        window.addEventListener('beforeunload', saveStateNow);
      }
      // 异步从后端 JSON 读取；超时 3 秒兜底放行，避免接口异常时节点无法添加
      var timedOut = false;
      var t = setTimeout(function () { timedOut = true; afterLoad(); }, 3000);
      loadState(function (arr) {
        if (timedOut) return;
        clearTimeout(t);
        saved = arr; afterLoad();
      });
      return;
    }
    if ((retries || 0) < 40) setTimeout(function () { boot((retries || 0) + 1); }, 500);
  }
  boot();

  window.EngineNode = { add: add, remove: remove, closeAll: closeAll, nodes: function () { return _nodes.slice(); } };
})();
;

/* ==== app-canvas-browser-node.js ==== */

/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

/* ============================================================
 * app-canvas-browser-node.js - 无限画布「内置浏览器节点」
 * 零侵入：往画布上挂一个可拖拽的浏览器节点。
 *
 * 显示层：<img> 轮询后端截图（Playwright headless 渲染）；
 * 交互层：点击/输入坐标转发给后端 page.mouse / keyboard。
 * 这样绕开了 iframe 无法嵌第三方网站的限制（X-Frame-Options）。
 *
 * 用法：
 *   1. 画布空白处右键 → 「🖥 浏览器节点」
 *   2. 控制台：BrowserNode.add() / BrowserNode.add('https://example.com')
 *   3. 顶栏按钮：🖥
 * 挂 window.BrowserNode
 * ============================================================ */
(function () {
  'use strict';

  var Z = 9500;
  var _seq = 0;
  var _nodes = [];
  var _pollMs = 300;
  var _focusedNode = null;   /* 当前聚焦的浏览器节点 el：只有点过它才转发键盘 */
  var _outsideBound = false;

  function _canvas() { return document.getElementById('canvasArea'); }
  function toast(msg) {
    try { if (window.App && App._toast) return void App._toast(msg); } catch (e) {}
    try { console.log('[BrowserNode]', msg); } catch (e2) {}
  }
  function api(action, params) {
    return fetch('/api/browser', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(Object.assign({ action: action }, params || {}))
    }).then(function (r) { return r.json(); });
  }

  /* ---- 引擎下载迷你进度卡：右下角悬浮，不阻挡画面 ---- */
  var _miniCard = null;
  function _showMiniProgress() {
    if (_miniCard && document.body.contains(_miniCard)) return;
    var card = document.createElement('div');
    card.style.cssText = 'position:fixed;right:18px;bottom:18px;z-index:99500;width:280px;' +
      'background:#1b212c;border:1px solid #3a4150;border-radius:10px;padding:12px 14px;' +
      'color:#dfe4ec;font:12.5px sans-serif;box-shadow:0 12px 36px rgba(0,0,0,.55);';
    card.innerHTML =
      '<div style="display:flex;align-items:center;gap:6px;margin-bottom:8px;">' +
      '<span style="font-size:15px;">\u2699\ufe0f</span>' +
      '<span style="flex:1;font-weight:600;">浏览器引擎下载中</span>' +
      '<span class="bn-mini-pct" style="opacity:.85;">0%</span>' +
      '<span class="bn-mini-hide" style="cursor:pointer;opacity:.6;padding:0 4px;" title="收起">\u2013</span></div>' +
      '<div style="height:5px;background:#2a3140;border-radius:3px;overflow:hidden;">' +
      '<div class="bn-mini-bar" style="height:100%;width:0;background:linear-gradient(90deg,#3b82f6,#60a5fa);' +
      'border-radius:3px;transition:width .4s ease;"></div></div>' +
      '<div class="bn-mini-msg" style="margin-top:7px;opacity:.72;font-size:11.5px;">正在准备…</div>';
    document.body.appendChild(card);
    _miniCard = card;
    card.querySelector('.bn-mini-hide').onclick = function () { card.style.display = 'none'; };
  }
  function _updateMiniProgress(prog) {
    if (!prog || !prog.running) return;
    _showMiniProgress();
    if (_miniCard) _miniCard.style.display = '';
    var pct = Math.max(0, Math.min(99, prog.pct | 0));
    _miniCard.querySelector('.bn-mini-pct').textContent = pct + '%';
    _miniCard.querySelector('.bn-mini-bar').style.width = pct + '%';
    _miniCard.querySelector('.bn-mini-msg').textContent = prog.msg || prog.phase || '下载中…';
  }
  function _finishMiniProgress(ok) {
    if (!_miniCard) return;
    var card = _miniCard; _miniCard = null;
    card.querySelector('.bn-mini-pct').textContent = ok ? '100%' : '!';
    card.querySelector('.bn-mini-bar').style.width = ok ? '100%' : '0';
    card.querySelector('.bn-mini-msg').textContent = ok ? '\u2714 安装完成，浏览器节点已就绪' : '安装失败，请到 设置 → 组件下载 查看';
    if (!ok) card.querySelector('.bn-mini-bar').style.background = '#ef4444';
    setTimeout(function () { card.remove(); }, ok ? 4000 : 10000);
  }
  /* 后台轮询进度（安装完成后自动提示） */
  function _pollInstallProgress(onDone) {
    fetch('/api/components/progress', { method: 'POST' })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        var p = d && d.ok ? d.progress : null;
        if (p && p.running) {
          _updateMiniProgress(p);
          setTimeout(function () { _pollInstallProgress(onDone); }, 1000);
        } else {
          fetch('/api/components/status', { method: 'POST' })
            .then(function (r) { return r.json(); })
            .then(function (s2) {
              var g2 = (s2 && s2.ok && s2.groups || []).filter(function (x) { return x.key === 'browser'; })[0];
              var ok = !!(g2 && g2.installed);
              _finishMiniProgress(ok);
              if (ok && typeof onDone === 'function') onDone();
            }).catch(function () { _finishMiniProgress(false); });
        }
      }).catch(function () { setTimeout(function () { _pollInstallProgress(onDone); }, 2000); });
  }

  /* ---- 未安装时的引导对话框：带醒目的「立即下载」按钮，下载中实时反馈 ---- */
  function _engineInstallDialog(onStarted) {
    return new Promise(function (resolve) {
      var mask = document.createElement('div');
      mask.style.cssText = 'position:fixed;inset:0;z-index:99000;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;';
      var box = document.createElement('div');
      box.style.cssText = 'width:380px;background:#1b212c;border:1px solid #3a4150;border-radius:12px;padding:22px;text-align:center;color:#dfe4ec;box-shadow:0 16px 48px rgba(0,0,0,.6);';
      box.innerHTML = '<div style="font-size:40px;line-height:1;">🌐</div>' +
        '<div style="font-size:16px;font-weight:600;margin:10px 0 6px;">内置浏览器引擎未安装</div>' +
        '<div class="bn-eng-desc" style="font-size:12.5px;opacity:.72;line-height:1.7;">首次使用需下载 Playwright + Chromium（约 150MB）。<br>下载在后台进行，完成后自动打开浏览器节点。</div>';
      var btn = document.createElement('button');
      btn.textContent = '⬇️ 立即下载';
      btn.style.cssText = 'margin-top:16px;width:100%;padding:10px 0;border:none;border-radius:8px;background:#3b82f6;color:#fff;font-size:14px;cursor:pointer;';
      var cancel = document.createElement('button');
      cancel.textContent = '暂不用';
      cancel.style.cssText = 'margin-top:8px;width:100%;padding:8px 0;border:none;border-radius:8px;background:transparent;color:#8b93a3;font-size:13px;cursor:pointer;';
      box.appendChild(btn); box.appendChild(cancel); mask.appendChild(box); document.body.appendChild(mask);
      function close(ok) { mask.remove(); resolve(ok); }
      cancel.onclick = function () { close(false); };
      btn.onclick = function () {
        /* fire-and-forget：请求发出即关弹窗放行页面，迷你进度卡接管（含失败提示）；
           装好由 _pollInstallProgress(onDone) 自动回调打开节点 */
        close(false);
        if (typeof onStarted === 'function') onStarted();
        _showMiniProgress();
        _miniCard.querySelector('.bn-mini-msg').textContent = '\u23f3 已发起，后台下载中…';
        fetch('/api/components/install', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ key: 'browser' })
        }).then(function (r) { return r.json(); }).then(function (d) {
          if (!d || !d.ok) {
            if (_miniCard) {
              _miniCard.querySelector('.bn-mini-msg').textContent = '\u26a0\ufe0f 下载发起失败：' + ((d && d.error) || '未知错误');
              _miniCard.querySelector('.bn-mini-bar').style.background = '#ef4444';
              var _c1 = _miniCard; _miniCard = null;
              setTimeout(function () { _c1.remove(); }, 10000);
            }
            return;
          }
          _pollInstallProgress();
        }).catch(function () {
          if (_miniCard) {
            _miniCard.querySelector('.bn-mini-msg').textContent = '\u26a0\ufe0f 网络错误，请重试';
            var _c2 = _miniCard; _miniCard = null;
            setTimeout(function () { _c2.remove(); }, 10000);
          }
        });
      };
    });
  }

  /* ---- 引擎依赖检查：未安装时引导用户一键后台下载，装好自动继续 ---- */
  /* 【修复】补全 url/x/y/w/h 形参：安装完成后自动补开节点需由 add() 透传（原引用未定义变量） */
  function ensureEngine(url, x, y, w, h) {
    return fetch('/api/components/status', { method: 'POST' })
      .then(function (r) { return r.json(); })
      .then(function (st) {
        var g = (st && st.ok && st.groups || []).filter(function (x) { return x.key === 'browser'; })[0];
        if (!g) return true;                     /* 状态接口异常时不拦路，交由后端报错 */
        if (g.installed) return true;
        /* 后台已有安装任务在跑：不拦路，显示迷你进度卡，装完自动提示 */
        return fetch('/api/components/progress', { method: 'POST' })
          .then(function (r2) { return r2.json(); })
          .then(function (pd) {
            var p2 = pd && pd.ok ? pd.progress : null;
            if (p2 && (p2.running || p2.running_flag)) {
              _pollInstallProgress();
              return true;
            }
            return _engineInstallDialog(function () {
              /* 已发起后台安装：装好后自动补开节点 */
              _pollInstallProgress(function () { _add(url, x, y, w, h); });
            });
          }).catch(function () { return _engineInstallDialog(); });
      })
      .catch(function () { return true; });
  }

  function add(url, x, y, w, h) {
    ensureEngine(url, x, y, w, h).then(function (ok) { if (ok) _add(url, x, y, w, h); });
    return null;
  }

  function _add(url, x, y, w, h) {
    var canvas = _canvas();
    if (!canvas) {
      /* 兜底：非画布视图（如首页/聊天页）也允许打开，挂一个全屏浮动层 */
      canvas = document.getElementById('canvasArea_fallback');
      if (!canvas) {
        canvas = document.createElement('div');
        canvas.id = 'canvasArea_fallback';
        canvas.style.cssText = 'position:fixed;inset:0;z-index:9000;pointer-events:none;';
        document.body.appendChild(canvas);
      }
    }
    if (x == null) {
      var r = canvas.getBoundingClientRect();
      x = Math.round(r.width / 2 - 340 + (_seq % 5) * 40 + (canvas.scrollLeft || 0));
      y = Math.round(r.height / 2 - 240 + (_seq % 5) * 34 + (canvas.scrollTop || 0));
    }
    w = w || 680; h = h || 520;

    var id = 'browser-node-' + (++_seq);
    var el = document.createElement('div');
    el.className = 'browser-node';
    el.id = id;
    el.style.cssText =
      'position:absolute;left:' + x + 'px;top:' + y + 'px;width:' + w + 'px;height:' + h + 'px;' +
      'z-index:' + (Z + _seq) + ';background:#14181f;border:1px solid #3a4150;' +
      'border-radius:10px;box-shadow:0 8px 32px rgba(0,0,0,.55);' +
      'display:flex;flex-direction:column;overflow:hidden;min-width:380px;min-height:280px;' +
      'box-shadow:0 12px 40px rgba(0,0,0,.6),0 0 0 1px rgba(255,255,255,.04) inset;';

    /* ---- 顶部加载进度条（Edge 风格细蓝条）---- */
    var progress = document.createElement('div');
    progress.style.cssText = 'position:absolute;top:0;left:0;height:2px;width:0;z-index:20;' +
      'background:linear-gradient(90deg,#3b82f6,#60a5fa);border-radius:2px;transition:width .3s ease,opacity .3s;opacity:0;';
    el.appendChild(progress);
    var progTimer = 0;
    function startProgress() {
      clearInterval(progTimer);
      var p = 0;
      progress.style.opacity = '1'; progress.style.width = '8%';
      progTimer = setInterval(function () {
        p = Math.min(p + Math.random() * 12, 88);
        progress.style.width = p + '%';
      }, 220);
    }
    function endProgress() {
      clearInterval(progTimer);
      progress.style.width = '100%';
      setTimeout(function () { progress.style.opacity = '0'; setTimeout(function () { progress.style.width = '0'; }, 300); }, 180);
    }

    /* ---- 标题栏 + 工具条 ---- */
    var bar = document.createElement('div');
    bar.style.cssText = 'flex:0 0 auto;display:flex;flex-direction:column;background:linear-gradient(180deg,#262d3a,#20262f);user-select:none;';

    var row1 = document.createElement('div');
    row1.style.cssText = 'height:34px;display:flex;align-items:center;gap:6px;padding:0 8px;color:#c8ceda;font:13px sans-serif;';
    var title = document.createElement('span');
    title.textContent = '🖥 内置浏览器';
    title.style.cssText = 'flex:1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;cursor:move;';
    /* 双击标题栏最大化/还原（Edge 窗口行为） */
    var _savedGeom = null;
    title.addEventListener('dblclick', function () {
      if (_savedGeom) {
        el.style.left = _savedGeom.l; el.style.top = _savedGeom.t;
        el.style.width = _savedGeom.w; el.style.height = _savedGeom.h;
        _savedGeom = null;
      } else {
        _savedGeom = { l: el.style.left, t: el.style.top, w: el.style.width, h: el.style.height };
        var cr = _canvas().getBoundingClientRect();
        el.style.left = (cr.scrollLeft || 0) + 'px'; el.style.top = (cr.scrollTop || 0) + 'px';
        el.style.width = cr.width + 'px'; el.style.height = cr.height + 'px';
      }
    });
    var btnStyle = 'border:none;background:transparent;color:#c8ceda;cursor:pointer;font-size:14px;padding:2px 6px;border-radius:5px;opacity:.75;';
    function mkBtn(txt, tip, fn) {
      var b = document.createElement('button');
      b.textContent = txt; b.title = tip; b.style.cssText = btnStyle;
      b.addEventListener('mouseenter', function () { b.style.opacity = '1'; b.style.background = '#2e3542'; });
      b.addEventListener('mouseleave', function () { b.style.opacity = '.75'; b.style.background = 'transparent'; });
      b.addEventListener('click', fn);
      return b;
    }

    /* ---- 地址栏行 ---- */
    var row2 = document.createElement('div');
    row2.style.cssText = 'display:flex;align-items:center;gap:4px;padding:0 8px 6px;';
    var urlBox = document.createElement('input');
    urlBox.placeholder = '输入网址，回车打开';
    var urlWrap = document.createElement('div');
    urlWrap.style.cssText = 'flex:1;display:flex;align-items:center;height:26px;background:#161b22;' +
      'border:1px solid #3a4150;border-radius:13px;overflow:hidden;transition:border-color .15s,box-shadow .15s;';
    urlWrap.addEventListener('mouseenter', function () { urlWrap.style.borderColor = '#4b5568'; });
    urlWrap.addEventListener('mouseleave', function () { urlWrap.style.borderColor = urlBox === document.activeElement ? '#3b82f6' : '#3a4150'; });
    var lock = document.createElement('span');
    lock.textContent = '🔒'; lock.title = '安全连接';
    lock.style.cssText = 'flex:0 0 auto;padding:0 2px 0 9px;font-size:11px;opacity:.8;';
    urlBox.style.cssText = 'flex:1;height:100%;background:transparent;border:none;color:#c8ceda;font:12px sans-serif;padding:0 6px;outline:none;';
    /* 修复：地址栏被画布全局捕获层抢焦点导致无法输入 —— 拦截事件冒泡并强制聚焦 */
    urlBox.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
    /* 捕获阶段也拦截，避免画布全局拖拽/置顶逻辑抢焦点 */
    urlWrap.addEventListener('pointerdown', function (e) { e.stopPropagation(); }, true);
    urlBox.addEventListener('keydown', function (e) { e.stopPropagation(); }, true);
    /* 标记：地址栏聚焦时，画布全局按键捕获层（keyHandler）不再转发按键到后端，
       避免 Enter 被两处消费导致"输入后回车无反应" */
    urlBox.dataset.zfLocalInput = '1';
    urlBox.addEventListener('focus', function () { urlWrap.style.borderColor = '#3b82f6'; urlWrap.style.boxShadow = '0 0 0 2px rgba(59,130,246,.25)'; });
    urlBox.addEventListener('blur', function () { urlWrap.style.borderColor = '#3a4150'; urlWrap.style.boxShadow = 'none'; });
    urlWrap.appendChild(lock); urlWrap.appendChild(urlBox);

    function smartNav(u) {
      if (!u) return;
      u = u.trim();
      /* Edge 风格：不像网址就当搜索词 */
      var isUrl = /^https?:\/\//i.test(u) || /^[\w-]+(\.[\w-]+)+(:\d+)?(\/|$|\?)/.test(u) || u.startsWith('localhost');
      nav(isUrl ? (/^https?:\/\//i.test(u) ? u : 'https://' + u) : 'https://www.bing.com/search?q=' + encodeURIComponent(u));
    }
    urlBox.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); smartNav(urlBox.value); }
      if (e.key === 'Escape') urlBox.blur();
    });
    var back = mkBtn('←', '后退', function () { api('back').then(function (r) { if (r && r.url) urlBox.value = r.url; refresh(); }); });
    var fwd = mkBtn('→', '前进', function () { api('forward').then(function (r) { if (r && r.url) urlBox.value = r.url; refresh(); }); });
    var rel = mkBtn('⟳', '刷新', function () { api('reload').then(function(){opBurst();refresh();}); });
    var star = mkBtn('☆', '收藏当前页面', function () {
      var u = urlBox.value;
      if (!u) { toast('当前没有页面'); return; }
      api('bookmarks_add', { url: u, title: title.textContent.replace(/^🖥 /, '') })
        .then(function (r) { if (r.ok) { toast(r.duplicate ? '已在收藏中' : '已收藏'); renderBookmarks(); } });
    });
    var home = mkBtn('⌂', '打开主页', function () { nav(_settings.homepage || 'https://www.zf3d.com'); });
    var gear = mkBtn('⚙', '浏览器设置', function () { toggleSettings(); });
    row2.appendChild(back); row2.appendChild(fwd); row2.appendChild(rel);
    row2.appendChild(urlWrap);
    row2.appendChild(star);
    row2.appendChild(bmWrap);

    /* 辅助按钮收纳：分隔线 + 🧰 弹出菜单，避免地址栏行过挤 */
    function mkAuxBtn(txt, tip, fn) {
      var b = mkBtn(txt, tip, fn);
      b.style.fontSize = '12px';
      return b;
    }
    var auxWrap = document.createElement('div');
    auxWrap.style.cssText = 'position:relative;flex:0 0 auto;';
    var auxBtn = mkAuxBtn('🧰', '更多工具：主页 / 设置 / 安全探测 / 截图 / 控制台 / 源代码', function () {
      auxMenu.style.display = auxMenu.style.display === 'none' ? 'block' : 'none';
    });
    var auxMenu = document.createElement('div');
    auxMenu.style.cssText = 'display:none;position:absolute;top:28px;right:0;z-index:99999;min-width:180px;background:#1b212c;' +
      'border:1px solid #3a4150;border-radius:8px;padding:4px;box-shadow:0 8px 24px rgba(0,0,0,.5);';
    function mkAuxItem(txt, fn) {
      var it = document.createElement('div');
      it.textContent = txt;
      it.style.cssText = 'color:#c8ceda;font:12px sans-serif;padding:6px 10px;border-radius:5px;cursor:pointer;white-space:nowrap;';
      it.addEventListener('mouseenter', function () { it.style.background = '#2e3542'; });
      it.addEventListener('mouseleave', function () { it.style.background = 'transparent'; });
      it.addEventListener('click', function (e) { e.stopPropagation(); auxMenu.style.display = 'none'; fn(e); });
      return it;
    }
    /* 点击其他区域收起菜单 */
    document.addEventListener('pointerdown', function (e) {
      if (auxMenu.style.display === 'block' && !auxWrap.contains(e.target)) auxMenu.style.display = 'none';
    });
    auxMenu.appendChild(mkAuxItem('⌂ 打开主页', function () { nav(_settings.homepage || 'https://www.zf3d.com'); }));
    auxMenu.appendChild(mkAuxItem('⚙ 浏览器设置', function () { toggleSettings(); }));
    auxMenu.appendChild(mkAuxItem('🛡 安全探测当前网址', function () { scoutAction(); }));
    auxMenu.appendChild(mkAuxItem('↗ 截图到画布', function () { shotToCanvas(); }));
    auxMenu.appendChild(mkAuxItem('🐞 控制台日志', function () {
      srcPanel.style.display = 'none';
      panel.style.display = panel.style.display === 'none' ? 'block' : 'none';
      if (panel.style.display === 'block') refreshConsole();
    }));
    auxMenu.appendChild(mkAuxItem('</> 查看源代码', function () {
      panel.style.display = 'none';
      srcPanel.style.display = srcPanel.style.display === 'none' ? 'block' : 'none';
      if (srcPanel.style.display === 'block') refreshSrc();
    }));
    auxWrap.appendChild(auxBtn); auxWrap.appendChild(auxMenu);
    row2.appendChild(auxWrap);

    /* ---- 🛡 安全探测：对当前网址调用 webrecon，弹窗展示体检卡 ---- */
    function scoutAction() {
      var u = (urlBox.value || '').trim();
      if (!u) { toast('请先打开一个网址'); return; }
      _dlgConfirm('对「' + u + '」执行安全探测？\n（仅限自有或已授权的站点，只探测不利用）').then(function (yes) {
        if (!yes) return;
        var body = u.match(/^https?:\/\//i) ? u : 'https://' + u;
        toast('🛡 正在探测，约 10 秒…');
        fetch('/api/webrecon', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url: body })
        }).then(function (r) { return r.json(); }).then(function (r) {
          if (!r.ok) { toast('探测失败：' + (r.error || '未知错误')); return; }
          _showScoutReport(body, r.report);
        }).catch(function (e) { toast('探测失败：' + e); });
      });
    }

    /* ---- 🛡 安全探测按钮逻辑已收纳至 🧰 菜单（scoutAction） ---- */

    /* 【修复】体检卡字段全部为服务端/目标站点可控文本，esc 后再拼 innerHTML */
    function escH(s) {
      return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
      });
    }
    function _sec(t, rows) {
      if (!rows || !rows.length) return '';
      return '<div style="margin-bottom:10px;"><div style="font-weight:bold;color:#7fb2ff;margin-bottom:4px;">' + t + '</div>' +
        rows.map(function (kv) {
          return '<div style="display:flex;gap:8px;"><span style="color:#8a94a6;flex:0 0 110px;">' + kv[0] + '</span><span style="word-break:break-all;">' + kv[1] + '</span></div>';
        }).join('') + '</div>';
    }
    function _listSec(t, items) {
      if (!items || !items.length) return '<div style="margin-bottom:10px;"><div style="font-weight:bold;color:#7fb2ff;">' + t + '</div><div style="color:#67c47f;">未发现</div></div>';
      return '<div style="margin-bottom:10px;"><div style="font-weight:bold;color:#e0a34a;">' + t + '</div>' +
        items.map(function (x) { return '<div style="word-break:break-all;">• ' + x + '</div>'; }).join('') + '</div>';
    }
    function _showScoutReport(url, rep) {
      var mask = document.createElement('div');
      mask.style.cssText = 'position:fixed;inset:0;z-index:99000;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;';
      mask.addEventListener('pointerdown', function (e) { e.stopPropagation(); }, true);
      var box = document.createElement('div');
      box.style.cssText = 'width:520px;max-height:80vh;overflow-y:auto;background:#1b212c;border:1px solid #3a4150;border-radius:12px;padding:18px;color:#dfe4ec;font:12px/1.7 sans-serif;box-shadow:0 16px 48px rgba(0,0,0,.6);';
      var b = rep.basic || {}, tls = rep.tls || {}, dns = rep.dns || {};
      var fp = (rep.fingerprints || []);
      var paths = (rep.sensitive_paths || rep.paths || []).map(function (x) {
        return escH((x.path || x)) + ' → ' + escH(x.status || x.status_code || '');
      });
      var redirs = (b.redirect_chain || []).map(function (r) { return escH(typeof r === 'string' ? r : r.url) + ' (' + escH(typeof r === 'string' ? '' : (r.status || '')) + ')'; }).join(' → ');
      box.innerHTML =
        '<div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">' +
        '<div style="font-size:15px;font-weight:bold;">🛡 网站体检卡</div>' +
        '<button style="border:none;background:#2e3542;color:#c8ceda;border-radius:5px;padding:3px 10px;cursor:pointer;">关闭</button></div>' +
        '<div style="color:#8a94a6;margin-bottom:12px;word-break:break-all;">' + escH(url) + '</div>' +
        _sec('基础信息', [
          ['状态码', escH(b.status_code || b.status || '-')],
          ['IP', escH((b.ip || '-')) + (dns && dns.A ? '　MX/NS 见报告' : '')],
          ['Server', escH(b.server || '-')],
          ['标题', escH(b.title || '-')],
          ['最终 URL', escH(b.final_url || '-')],
          ['重定向链', redirs ? escH(redirs) : '无']
        ]) +
        _sec('技术栈指纹', [(['识别', fp.length ? escH(fp.join('、')) : '未识别（可扩充指纹表）'])]) +
        _sec('TLS 证书', [
          ['状态', tls.warning ? '<span style="color:#e0a34a;">' + escH(tls.warning) + '</span>' : escH(tls.note || '')],
          ['签发者', escH(tls.issuer || '-')],
          ['有效期至', escH(tls.not_after || '-')],
          ['主体', escH(tls.subject || '-')]
        ]) +
        _sec('DNS', [['A', escH(dns.A || '-')], ['MX', escH((dns.MX || []).join(', ')) || '-'], ['NS', escH((dns.NS || []).join(', ')) || '-']]) +
        _listSec('敏感路径（仅探测）', paths) +
        '<div style="color:#6b7280;font-size:11px;margin-top:6px;">⚠️ 仅限授权目标的被动探测，未做任何利用。</div>';
      box.querySelector('button').addEventListener('click', function () { mask.remove(); });
      mask.addEventListener('click', function (e) { if (e.target === mask) mask.remove(); });
      mask.appendChild(box); document.body.appendChild(mask);
    }

    /* ---- 设置面板（主页等，存后端 data/settings.json，所有节点共享）---- */
    var _settings = { homepage: 'https://www.zf3d.com' };
    api('settings_get').then(function (r) {
      if (r && r.ok && r.settings) _settings = r.settings;
    });
    var setWrap = document.createElement('div');
    setWrap.style.cssText = 'position:relative;flex:0 0 auto;';
    var setMenu = document.createElement('div');
    setMenu.style.cssText = 'display:none;position:absolute;top:100%;right:0;margin-top:4px;width:300px;' +
      'background:#1d232d;border:1px solid #3a4150;border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,.5);' +
      'padding:10px;z-index:99999;font:12px sans-serif;color:#c8ceda;';
    setWrap.addEventListener('pointerdown', function (e) { e.stopPropagation(); }, true);
    var setHead = document.createElement('div');
    setHead.textContent = '浏览器设置';
    setHead.style.cssText = 'font-weight:bold;margin-bottom:8px;';
    setMenu.appendChild(setHead);
    var lbl = document.createElement('div');
    lbl.textContent = '主页（打开新节点 / 点 ⌂ 时加载）：';
    lbl.style.cssText = 'margin-bottom:4px;color:#8a94a6;';
    setMenu.appendChild(lbl);
    var homeInput = document.createElement('input');
    homeInput.value = _settings.homepage || '';
    homeInput.style.cssText = 'width:100%;box-sizing:border-box;height:26px;background:#161b22;border:1px solid #3a4150;' +
      'border-radius:5px;color:#c8ceda;font:12px sans-serif;padding:0 8px;outline:none;margin-bottom:8px;';
    homeInput.addEventListener('pointerdown', function (e) { e.stopPropagation(); });
    homeInput.addEventListener('keydown', function (e) { e.stopPropagation(); }, true);
    setMenu.appendChild(homeInput);
    var setBtns = document.createElement('div');
    setBtns.style.cssText = 'display:flex;gap:6px;justify-content:flex-end;';
    setBtns.appendChild(mkBtn('恢复默认', '恢复为朱峰智能体主页', function () {
      homeInput.value = 'https://www.zf3d.com';
    }));
    setBtns.appendChild(mkBtn('保存', '保存设置', function () {
      var hp = (homeInput.value || '').trim() || 'https://www.zf3d.com';
      api('settings_set', { settings: { homepage: hp } }).then(function (r) {
        if (r && r.ok) { _settings = r.settings; toast('设置已保存'); toggleSettings(false); }
        else toast('保存失败');
      });
    }));
    setMenu.appendChild(setBtns);
    setWrap.appendChild(setMenu);
    function toggleSettings(force) {
      var show = force != null ? force : setMenu.style.display === 'none';
      if (show) homeInput.value = _settings.homepage || '';
      setMenu.style.display = show ? 'block' : 'none';
    }
    document.addEventListener('pointerdown', function (e) {
      if (!setWrap.contains(e.target)) setMenu.style.display = 'none';
    });
    row2.appendChild(setWrap);

    /* ---- 收藏（下拉对话框，不再平铺）---- */
    var bmWrap = document.createElement('div');
    bmWrap.style.cssText = 'position:relative;flex:0 0 auto;';
    bmWrap.addEventListener('pointerdown', function (e) { e.stopPropagation(); }, true);
    var bmBtn = mkBtn('★ 收藏', '打开收藏列表', function () { toggleBmMenu(); });
    var bmMenu = document.createElement('div');
    bmMenu.style.cssText = 'display:none;position:absolute;top:100%;right:0;margin-top:4px;min-width:280px;max-width:380px;' +
      'max-height:300px;overflow-y:auto;background:#1d232d;border:1px solid #3a4150;border-radius:8px;' +
      'box-shadow:0 8px 24px rgba(0,0,0,.5);padding:4px;z-index:99999;scrollbar-width:thin;';
    var bmFooter = document.createElement('div');
    bmFooter.style.cssText = 'display:flex;gap:4px;padding:3px 4px;border-top:1px solid #3a4150;margin-top:4px;align-items:center;';
    var bmHint = document.createElement('span');
    bmHint.style.cssText = 'flex:1;color:#6b7686;font:11px sans-serif;';
    bmFooter.appendChild(bmHint);
    bmFooter.appendChild(mkBtn('⤓ 导入本机收藏', '导入 Chrome/Edge 收藏', function () {
      toast('正在导入收藏…');
      api('bookmarks_import_chrome', {}).then(function (r) {
        if (r.ok) { toast('导入完成：找到 ' + r.found + ' 条，新增 ' + r.added + ' 条'); renderBookmarks(); }
        else toast('导入失败: ' + (r.error || ''));
      });
    }));
    bmMenu.appendChild(bmFooter);
    bmWrap.appendChild(bmBtn); bmWrap.appendChild(bmMenu);

    function toggleBmMenu(force) {
      var show = force != null ? force : bmMenu.style.display === 'none';
      bmMenu.style.display = show ? 'block' : 'none';
      if (show) renderBookmarks();
    }
    document.addEventListener('pointerdown', function (e) {
      if (!bmWrap.contains(e.target)) bmMenu.style.display = 'none';
    });

    function renderBookmarks() {
      api('bookmarks_list').then(function (r) {
        // 清掉除 footer 外的旧项
        Array.prototype.slice.call(bmMenu.children).forEach(function (c) { if (c !== bmFooter) bmMenu.removeChild(c); });
        var items = (r && r.ok && r.bookmarks) || [];
        bmHint.textContent = items.length ? ('共 ' + items.length + ' 条收藏 · 左键打开 · 右键删除') : '（还没有收藏：点 ☆ 收藏当前页）';
        items.forEach(function (b) {
          var it = document.createElement('div');
          it.textContent = b.title || b.url;
          it.title = b.url + '\n左键打开 · 右键删除';
          it.style.cssText = 'color:#c8ceda;font:12px sans-serif;padding:5px 8px;border-radius:5px;cursor:pointer;' +
            'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
          it.addEventListener('mouseenter', function () { it.style.background = '#2e3542'; });
          it.addEventListener('mouseleave', function () { it.style.background = 'transparent'; });
          it.addEventListener('click', function () { nav(b.url); toggleBmMenu(false); });
          it.addEventListener('contextmenu', function (e) {
            e.preventDefault(); e.stopPropagation();
            if (!_dlgConfirmSync('删除书签「' + (b.title || b.url) + '」？')) return;
            api('bookmarks_del', { url: b.url }).then(function (r2) {
              if (r2.ok) { toast('已删除'); renderBookmarks(); }
            });
          });
          bmMenu.insertBefore(it, bmFooter);
        });
      });
    }
    renderBookmarks();
    row2.appendChild(bmWrap);

    row1.appendChild(title);
    /* ---- 📟 停靠跟随：吸附到主对话框左缘外 8px，rAF 实时跟随（复用随手标题范式） ---- */
    var _dock = null;            /* {chatId, dy} */
    var _dockRaf = 0;
    function _dockChatEl() {
      if (!_dock) return null;
      var c = document.getElementById('chatbox-' + _dock.chatId) ||
        (document.querySelector('.chatbox[data-chat-id="' + _dock.chatId + '"]'));
      return (c && document.body.contains(c)) ? c : null;
    }
    function _dockTick() {
      if (!_dock) { _dockRaf = 0; return; }
      var c = _dockChatEl();
      if (!c) { dockOff(); return; }       /* 主对话框被删/关 → 自动解除 */
      var host = el.offsetParent;
      if (host && c.offsetParent) {
        /* 对话框左缘(画布系) - 节点宽 - 8px 间隙；clamp >= 0 */
        var chatL = c.offsetLeft - (c.offsetParent.offsetLeft - host.offsetLeft) * 0; /* 同一 host 内直接用 offsetLeft */
        var nl = Math.max(0, c.offsetLeft - el.offsetWidth - 8);
        var nt = Math.max(0, c.offsetTop + _dock.dy);
        el.style.left = nl + 'px';
        el.style.top = nt + 'px';
      }
      _dockRaf = requestAnimationFrame(_dockTick);
    }
    function dockOff(silent) {
      _dock = null;
      if (_dockRaf) { cancelAnimationFrame(_dockRaf); _dockRaf = 0; }
      var b = document.getElementById('bn-dock-btn');
      if (b) { b.style.opacity = '.75'; b.title = '停靠到主对话框（跟随移动）'; }
      if (!silent) toast('已解除停靠');
    }
    var dockBtn = mkBtn('📟', '停靠到主对话框（跟随移动）', function () {
      if (_dock) { dockOff(); return; }
      /* 找最近可见主对话框（画布同一挂载层内，取面积最大的） */
      var best = null, bestA = 0;
      el.offsetParent && el.offsetParent.querySelectorAll('.chatbox').forEach(function (c) {
        var a = c.offsetWidth * c.offsetHeight;
        if (a > bestA) { bestA = a; best = c; }
      });
      if (!best) { toast('画布上没有可停靠的对话框'); return; }
      var chatId = best.dataset.chatId || (best.id || '').replace(/^chatbox-/, '');
      _dock = { chatId: chatId, dy: el.offsetTop - best.offsetTop };
      dockBtn.style.opacity = '1';
      dockBtn.title = '解除停靠（当前：' + chatId + '）';
      toast('已停靠到主对话框，移动/最小化都会跟随');
      if (!_dockRaf) _dockRaf = requestAnimationFrame(_dockTick);
    });
    dockBtn.id = 'bn-dock-btn';
    /* 手动拖动节点即解除停靠 */
    el.addEventListener('pointerdown', function (e) {
      if (_dock && e.target.closest && !e.target.closest('#bn-dock-btn')) {
        /* 延迟到确认是拖标题栏才解除，由 startDrag 内不感知停靠——这里简单：按住标题栏区拖动即解除 */
        if (e.target === title || (title.contains && title.contains(e.target))) dockOff(true);
      }
    });
    row1.appendChild(dockBtn);
    row1.appendChild(mkBtn('📌', '固定/取消固定（置顶）', function () {
      el.style.zIndex = el.style.zIndex === '99998' ? String(Z + _seq) : '99998';
    }));
    /* 截图/控制台/源代码等工具按钮已收纳至地址栏行 🧰 菜单，标题栏只留高频操作 */
    row1.appendChild(mkBtn('✕', '关闭', function () { stopPoll(); stopStream(); remove(node); }));

    bar.appendChild(row1); bar.appendChild(row2);

    /* ---- 控制台面板（F12 风格，停靠在右侧）---- */
    var panel = document.createElement('div');
    panel.style.cssText = 'flex:0 0 240px;display:none;flex-direction:column;background:#0b0e13;' +
      'border-left:1px solid #3a4150;font:12px/1.5 Consolas,monospace;color:#c8ceda;';
    var panelHead = document.createElement('div');
    panelHead.style.cssText = 'display:flex;align-items:center;gap:6px;padding:3px 8px;background:#161b22;font:11px sans-serif;color:#8a94a6;';
    var panelTitle = document.createElement('span');
    panelTitle.textContent = '控制台';
    panelTitle.style.cssText = 'flex:1;';
    var selLevel = document.createElement('select');
    selLevel.style.cssText = 'background:#161b22;color:#c8ceda;border:1px solid #3a4150;border-radius:4px;font:11px sans-serif;';
    ['all', 'error', 'warning', 'info', 'log'].forEach(function (lv) {
      var o = document.createElement('option'); o.value = lv;
      o.textContent = lv === 'all' ? '全部' : (lv === 'error' ? '错误' : lv);
      selLevel.appendChild(o);
    });
    var clearBtn = mkBtn('🗑', '清空日志', function () {
      api('console', { clear: true }).then(function () { refreshConsole(); });
    });
    var copyBtn = mkBtn('⧉', '复制全部日志（可粘贴给 AI）', function () {
      var txt = Array.prototype.map.call(panelBody.children, function (d) { return d.textContent; }).join('\n');
      if (!txt) { toast('没有日志可复制'); return; }
      try { navigator.clipboard.writeText(txt).then(function () { toast('已复制 ' + panelBody.children.length + ' 条日志'); }); }
      catch (e) { toast('复制失败，请手动选中复制'); }
    });
    var autoChk = document.createElement('label');
    autoChk.style.cssText = 'display:flex;align-items:center;gap:2px;cursor:pointer;';
    var autoBox = document.createElement('input');
    autoBox.type = 'checkbox'; autoBox.checked = true;
    autoChk.appendChild(autoBox);
    autoChk.appendChild(document.createTextNode('自动'));
    panelHead.appendChild(panelTitle);
    panelHead.appendChild(selLevel);
    panelHead.appendChild(clearBtn);
    panelHead.appendChild(copyBtn);
    panelHead.appendChild(autoChk);
    var panelBody = document.createElement('div');
    panelBody.style.cssText = 'flex:1;overflow-y:auto;padding:4px 8px;white-space:pre-wrap;word-break:break-all;scrollbar-width:thin;';
    panel.appendChild(panelHead); panel.appendChild(panelBody);

    var _lastErrCount = 0;
    function refreshConsole() {
      api('console', { limit: 300 }).then(function (r) {
        if (!r || !r.ok) return;
        var logs = r.logs || [];
        var lv = selLevel.value;
        var shown = lv === 'all' ? logs : logs.filter(function (x) { return x.level === lv; });
        panelBody.innerHTML = '';
        if (!shown.length) {
          var hint = document.createElement('div');
          hint.textContent = '（暂无日志）';
          hint.style.cssText = 'color:#5a6474;';
          panelBody.appendChild(hint);
        }
        shown.forEach(function (x) {
          var d = document.createElement('div');
          d.textContent = x.t + ' ' + x.text;
          var c = { error: '#ff6b6b', warning: '#e5c07b', info: '#61afef', log: '#c8ceda' }[x.level] || '#c8ceda';
          if (x.level === 'error') d.style.background = 'rgba(255,80,80,.08)';
          d.style.cssText += 'color:' + c + ';padding:1px 0;border-bottom:1px solid rgba(255,255,255,.03);';
          panelBody.appendChild(d);
        });
        panelBody.scrollTop = panelBody.scrollHeight;
        var errs = logs.filter(function (x) { return x.level === 'error'; }).length;
        if (errs > _lastErrCount && panel.style.display !== 'block') {
          toast('🐞 页面有 ' + errs + ' 条错误，点 🐞 查看');
        }
        _lastErrCount = errs;
      });
    }
    selLevel.addEventListener('change', refreshConsole);
    panel.addEventListener('pointerdown', function (e) { e.stopPropagation(); });

    /* ---- 源代码面板（停靠在右侧，与控制台互斥）---- */
    var srcPanel = document.createElement('div');
    srcPanel.style.cssText = 'flex:0 0 300px;display:none;flex-direction:column;background:#0b0e13;' +
      'border-left:1px solid #3a4150;font:12px/1.5 Consolas,monospace;color:#9fb0a8;';
    var srcHead = document.createElement('div');
    srcHead.style.cssText = 'display:flex;align-items:center;gap:6px;padding:3px 8px;background:#161b22;font:11px sans-serif;color:#8a94a6;';
    var srcTitle = document.createElement('span');
    srcTitle.textContent = '源代码';
    srcTitle.style.cssText = 'flex:1;';
    var srcCopyBtn = mkBtn('⧉', '一键复制源代码', function () {
      var txt = _srcTA().value || '';
      if (!txt) { toast('还没有源代码，请先点 🔄 加载'); return; }
      var done = function () { toast('✅ 已复制源代码（' + txt.length + ' 字符）'); };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(txt).then(done, function () { _srcCopyFallback(txt); });
      } else { _srcCopyFallback(txt); }
    });
    function _srcCopyFallback(txt) {
      try {
        var ta = document.createElement('textarea');
        ta.value = txt; ta.style.cssText = 'position:fixed;left:-9999px;';
        document.body.appendChild(ta); ta.select();
        document.execCommand('copy'); document.body.removeChild(ta);
        toast('✅ 已复制源代码（' + txt.length + ' 字符）');
      } catch (e) { toast('复制失败，请手动选中复制'); }
    }
    var srcRefreshBtn = mkBtn('🔄', '重新加载源代码', function () { refreshSrc(); });
    var _srcWrap = null; // 懒创建的 <textarea>
    function _srcTA() {
      if (!_srcWrap) {
        _srcWrap = document.createElement('textarea');
        _srcWrap.readOnly = true;
        _srcWrap.spellcheck = false;
        _srcWrap.wrap = 'off';
        _srcWrap.style.cssText = 'display:block;width:100%;height:100%;box-sizing:border-box;resize:none;background:#0b0e13;' +
          'border:none;outline:none;color:#9fb0a8;font:11px/1.45 Consolas,monospace;padding:6px 8px;' +
          'white-space:pre;overflow:auto;scrollbar-width:thin;';
        srcBody.appendChild(_srcWrap);
      }
      return _srcWrap;
    }
    function refreshSrc() {
      /* A5: 双 tab —— raw=服务器原始 HTML，dom=渲染后 DOM */
      api('viewsource', { mode: _srcMode }).then(function (r) {
        if (!r || !r.ok) { srcBody.textContent = '加载失败：' + ((r && r.error) || '未知错误'); return; }
        var html = r.html || '';
        _srcTA().value = html;
        srcBody.style.display = 'none';
        srcTitle.textContent = '源代码·' + (_srcMode === 'raw' ? '原始HTML' : '渲染DOM') + '（' + html.length + ' 字符）';
        if (!html) { srcBody.style.display = 'block'; srcBody.textContent = '（页面为空：请先在浏览器节点里打开一个网页）'; }
      });
    }
    var _srcMode = 'raw';
    var _srcTabRaw = document.createElement('span');
    var _srcTabDom = document.createElement('span');
    function _srcTabStyle() {
      var on = 'cursor:pointer;padding:1px 8px;border-radius:8px;background:#2d5af0;color:#fff;';
      var off = 'cursor:pointer;padding:1px 8px;border-radius:8px;color:#8a94a6;';
      _srcTabRaw.style.cssText = _srcMode === 'raw' ? on : off;
      _srcTabDom.style.cssText = _srcMode === 'dom' ? on : off;
    }
    _srcTabRaw.textContent = '原始HTML';
    _srcTabDom.textContent = '渲染DOM';
    _srcTabRaw.addEventListener('click', function () { _srcMode = 'raw'; _srcTabStyle(); refreshSrc(); });
    _srcTabDom.addEventListener('click', function () { _srcMode = 'dom'; _srcTabStyle(); refreshSrc(); });
    _srcTabStyle();
    srcHead.appendChild(srcTitle);
    srcHead.appendChild(_srcTabRaw);
    srcHead.appendChild(_srcTabDom);
    srcHead.appendChild(srcCopyBtn);
    srcHead.appendChild(srcRefreshBtn);
    var srcBody = document.createElement('div');
    srcBody.style.cssText = 'flex:1;overflow:auto;padding:4px 8px;white-space:pre-wrap;word-break:break-all;scrollbar-width:thin;color:#5a6474;';
    srcBody.textContent = '（点击 </> 按钮加载源代码）';
    srcPanel.appendChild(srcHead); srcPanel.appendChild(srcBody);
    srcPanel.addEventListener('pointerdown', function (e) { e.stopPropagation(); });

    /* ---- 显示区：<img> 截图 + 坐标交互 ---- */
    var view = document.createElement('div');
    view.style.cssText = 'flex:1;position:relative;background:#0d1117;overflow:hidden;cursor:crosshair;';
    var img = document.createElement('img');
    img.style.cssText = 'width:100%;height:100%;object-fit:contain;display:block;pointer-events:none;';
    img.src = '/api/browser?action=shot&t=' + Date.now();
    view.appendChild(img);

    /* ---- 直连模式：iframe 走同域代理，原生渲染、原生交互；失败自动降级截图流 ---- */
    var _proxyMode = false;   /* 当前节点是否处于直连模式；默认 false（同步流，AI 视口为主），仅状态栏手动切换 */
    var _proxyOk = null;
    var iframe = document.createElement('iframe');
    iframe.style.cssText = 'position:absolute;inset:0;width:100%;height:100%;border:0;display:none;background:#fff;';
    /* 【S-01 修复 2026-12-03】直连代理 iframe 加 sandbox（无 allow-same-origin，审计指出此前完全裸奔）：
       代理页落入不透明源，即使后端 CSP 有缺口也不致拿到本服务源。降级检测改 fetch 探测（见 _probeProxy）。 */
    iframe.setAttribute('sandbox', 'allow-scripts allow-forms');
    view.appendChild(iframe);
    function proxyUrl(u) { return '/api/webproxy?url=' + encodeURIComponent(u); }
    function setProxyMode(on, url) {
      _proxyMode = !!on && _proxyOk !== false;
      iframe.style.display = _proxyMode ? 'block' : 'none';
      img.style.visibility = _proxyMode ? 'hidden' : 'visible';
      if (_proxyMode && url) { _proxyOk = null; iframe.src = proxyUrl(url); _probeProxy(url); }
      if (!_proxyMode) { try { iframe.src = 'about:blank'; } catch (e) {} stopPoll(); if (url) startPoll(); }
    }
    /* 【S-01 修复 2026-12-03】sandbox 后代理文档为不透明源，contentDocument 恒不可读，
       代理失败检测（后端返回错误 JSON）改用 fetch 探测响应 Content-Type：json = 失败 → 降级截图流。
       画布节点为低频手动操作，探测双抓成本可接受；网络层失败由 iframe error 事件兜底。 */
    function _probeProxy(url) {
      fetch(proxyUrl(url)).then(function (r) {
        if (!_proxyMode) return;
        if ((r.headers.get('Content-Type') || '').indexOf('json') >= 0) { _proxyFail(); return; }
        _proxyOk = true;
      }).catch(function () { /* fetch 网络级失败静默：iframe error 兜底 */ });
    }
    function _proxyFail() {
      _proxyOk = false; _proxyMode = false;
      iframe.style.display = 'none'; img.style.visibility = 'visible';
      toast('该站点不支持直连，已降级截图流');
      startPoll();
    }
    iframe.addEventListener('error', _proxyFail);

    /* 视口尺寸（由后端 resize 动作同步，截图与显示区 1:1 同比例） */
    var vp = { w: 1280, h: 800 };          /* 后端已生效的视口 */
    var _target = { w: 1280, h: 800 };     /* 目标视口（乐观更新，坐标映射立即跟随） */
    var _rzTimer = 0, _rzBusy = false, _rzLast = null, _lastSent = 0;
    var RZ_MIN_GAP = 90;   /* 两次 resize 的最小间隔：拖拽中实时跟随又不刷爆后端 */

    /* 发送 resize 请求：串行节流（领先+兜底），拖拽过程中持续以最新尺寸跟随 */
    function _sendResize(force) {
      var gap = Date.now() - _lastSent;
      if (!force && gap < RZ_MIN_GAP) {
        if (!_rzTimer) _rzTimer = setTimeout(function () { _rzTimer = 0; _sendResize(true); }, RZ_MIN_GAP - gap);
        return;
      }
      _rzBusy = true;
      _lastSent = Date.now();
      api('resize', { width: _target.w, height: _target.h }).then(function () {
        _rzBusy = false;
        if (_rzLast) {                                /* 请求期间有更新：追发最新尺寸 */
          var p = _rzLast; _rzLast = null;
          _target.w = p.width; _target.h = p.height;
          _sendResize(true);
        } else {
          vp.w = _target.w; vp.h = _target.h;         /* 追平真实视口 */
        }
        refresh();
      }, function () { _rzBusy = false; refresh(); }); /* 失败也要复位在途标记，防止卡死 */
    }

    function syncViewport(immediate) {
      var vr = view.getBoundingClientRect();
      var nw = Math.round(vr.width), nh = Math.round(vr.height);
      if (nw < 320 || nh < 240 || (nw === _target.w && nh === _target.h)) return;
      _target.w = nw; _target.h = nh;   /* 乐观更新：坐标映射立即用新尺寸 */
      if (_rzTimer) { clearTimeout(_rzTimer); _rzTimer = 0; }
      if (_rzBusy) { _rzLast = { width: nw, height: nh }; return; }   /* 在途：排队最新值，响应回来立即补发 */
      _sendResize(!!immediate);
    }

    /* 缩放显示：截图 _target.w x _target.h → 实际显示尺寸（拖拽中随乐观值实时跟随） */
    function toPageXY(ev) {
      var vr = view.getBoundingClientRect();
      var scale = Math.min(vr.width / _target.w, vr.height / _target.h);
      var ox = (vr.width - _target.w * scale) / 2, oy = (vr.height - _target.h * scale) / 2;
      return {
        x: Math.round((ev.clientX - vr.left - ox) / scale),
        y: Math.round((ev.clientY - vr.top - oy) / scale)
      };
    }
    view.addEventListener('mousedown', function (ev) {
      var p = toPageXY(ev);
      var acts = { 0: 'click', 1: 'middleclick', 2: 'rightclick' };
      // 交出焦点输入框里的内容
      var typing = document.activeElement === urlBox;
      if (typing) return;
      api('touch_human', { note: '人在节点内点击/滚轮' }).catch(function () {}); /* 人机互斥：标记人活跃 */
      ev.preventDefault();
      var body = { x: p.x, y: p.y };
      if (ev.detail >= 2) body.clickCount = 2;
      api(acts[ev.button] || 'click', body).then(function (res) {
        if (res && res.url) urlBox.value = res.url;
        refresh();
      });
    });
    view.addEventListener('contextmenu', function (ev) { ev.preventDefault(); });
    view.addEventListener('wheel', function (ev) {
      var p = toPageXY(ev);
      ev.preventDefault();
      api('touch_human', { note: '人在节点内滚动页面' }); /* 人机互斥：标记人活跃 */
      /* 合并滚轮事件：60ms 内只发最后一次，减少截图流一卡一卡 + 白屏闪烁 */
      if (!view._wheelPend) view._wheelPend = { x: p.x, y: p.y, deltaY: 0, timer: 0 };
      var wp = view._wheelPend;
      wp.x = p.x; wp.y = p.y; wp.deltaY += ev.deltaY;
      if (wp.timer) clearTimeout(wp.timer);
      wp.timer = setTimeout(function () {
        wp.timer = 0;
        api('wheel', { x: wp.x, y: wp.y, deltaY: wp.deltaY }).then(function(){opBurst();refresh();});
      }, 60);
    }, { passive: false });

    /* ---- 中文 IME 桥：隐藏本地输入框，系统输入法在此正常打字，结束后整段转发 ---- */
    var _imeInput = document.createElement('textarea');
    _imeInput.style.cssText = 'position:absolute;left:0;top:0;width:2px;height:2px;opacity:0;border:0;padding:0;margin:0;resize:none;overflow:hidden;z-index:-1;pointer-events:none;';
    el.appendChild(_imeInput);
    _imeInput._composing = false;
    var _flushIme = function () {
      var v = _imeInput.value;
      _imeInput.value = '';
      if (!v) return;
      api('touch_human', { note: '人在节点内输入中文' });
      api('key', { text: v }).then(function () { opBurst(); refresh(); });
    };
    _imeInput.addEventListener('compositionstart', function () { _imeInput._composing = true; });
    _imeInput.addEventListener('compositionend', function () { _imeInput._composing = false; _flushIme(); });
    _imeInput.addEventListener('input', function (e) {
      if (e.isComposing || _imeInput._composing) return;
      _flushIme();
    });
    var _focusIme = function () {
      if (_focusedNode === el && document.activeElement !== urlBox && document.activeElement !== homeInput) {
        _imeInput.style.pointerEvents = 'none';
        _imeInput.focus({ preventScroll: true });
      }
    };

    /* ---- 键盘输入 ---- */
    var keyHandler = function (ev) {
      /* 只有点过浏览器节点（聚焦状态）才转发按键，其他情况一律还给工作台 */
      if (_focusedNode !== el) return;
      if (document.activeElement === urlBox) return;
      if (ev.target && (ev.target === urlBox || ev.target === homeInput)) return; /* 本地输入框不转发 */
      /* 焦点在其它可编辑元素（input/textarea/contentEditable，IME 桥除外）时不转发 */
      var ae = document.activeElement;
      if (ae && ae !== _imeInput) {
        var tag = (ae.tagName || '').toLowerCase();
        if (tag === 'input' || tag === 'textarea' || tag === 'select' || ae.isContentEditable) return;
      }
      /* IME 组合中的按键不转发（候选窗口按键），文字由 compositionend 整段发送 */
      if (ev.isComposing || ev.keyCode === 229) { ev.preventDefault(); return; }
      if (ev.ctrlKey || ev.metaKey || ev.altKey) return; /* 组合键（Ctrl+C/V/F 等）一律留给工作台，不转发 */
      if (['Enter', 'Backspace', 'Escape', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'].indexOf(ev.key) >= 0) {
        ev.preventDefault();
        api('touch_human', { note: '人正在节点内敲键盘' }); /* 人机互斥：标记人活跃 */
        api('key', { key: ev.key }).then(function(){opBurst();refresh();});
      } else if (ev.key && ev.key.length === 1) {
        /* 普通字符：交给 IME 桥输入框自行产生 input 事件整段转发，避免逐键打散 */
        ev.preventDefault();
        _imeInput.value += ev.key;
        _flushIme();
      }
    };
    document.addEventListener('keydown', keyHandler, true);
    /* 点击节点 = 聚焦（并接管 IME 桥）；点击节点外（含页面其他地方）= 失焦，键盘归还工作台 */
    el.addEventListener('mousedown', function () { _focusedNode = el; setTimeout(_focusIme, 0); }, true);
    if (!_outsideBound) {
      _outsideBound = true;
      document.addEventListener('mousedown', function (ev) {
        if (_focusedNode && !(ev.target && ev.target.closest && ev.target.closest('.browser-node'))) {
          _focusedNode = null;
        }
      }, true);
    }

    /* ---- 尺寸拉手 ---- */
    var grip = document.createElement('div');
    grip.style.cssText = 'position:absolute;right:0;bottom:0;width:16px;height:16px;cursor:nwse-resize;z-index:6;' +
      'background:linear-gradient(135deg,transparent 50%,rgba(200,206,218,.45) 50%);';

    var edges = ['n', 's', 'e', 'w', 'ne', 'nw', 'se', 'sw'];
    var edgeCss = {
      n: 'top:0;left:0;right:0;height:10px;cursor:ns-resize;',
      s: 'bottom:0;left:0;right:0;height:10px;cursor:ns-resize;',
      e: 'right:0;top:0;bottom:0;width:10px;cursor:ew-resize;',
      w: 'left:0;top:0;bottom:0;width:10px;cursor:ew-resize;',
      ne: 'right:0;top:0;width:22px;height:22px;cursor:nesw-resize;',
      nw: 'left:0;top:0;width:22px;height:22px;cursor:nwse-resize;',
      se: 'right:0;bottom:0;width:22px;height:22px;cursor:nwse-resize;',
      sw: 'left:0;bottom:0;width:22px;height:22px;cursor:nesw-resize;'
    };
    var _hl = document.createElement('div');
    _hl.style.cssText = 'position:absolute;pointer-events:none;display:none;z-index:7;background:#3b82f6;opacity:.85;border-radius:2px;';
    el.appendChild(_hl);
    edges.forEach(function (dir) {
      var d = document.createElement('div');
      d.style.cssText = 'position:absolute;z-index:5;' + edgeCss[dir];
      d.addEventListener('pointerdown', function (e) { startResize(e, dir); });
      d.addEventListener('mouseenter', function () {
        var vert = dir === 'n' || dir === 's';
        var horiz = dir === 'e' || dir === 'w';
        _hl.style.cssText = 'position:absolute;pointer-events:none;z-index:7;background:#3b82f6;opacity:.85;border-radius:2px;';
        if (vert) { _hl.style.left = '0'; _hl.style.right = '0'; _hl.style.height = '2px'; _hl.style[dir] = '0'; }
        else if (horiz) { _hl.style.top = '0'; _hl.style.bottom = '0'; _hl.style.width = '2px'; _hl.style[dir] = '0'; }
        else { var ne = dir.indexOf('n') >= 0, ee = dir.indexOf('e') >= 0; _hl.style.width = '22px'; _hl.style.height = '2px'; _hl.style[ne ? 'top' : 'bottom'] = '0'; _hl.style[ee ? 'right' : 'left'] = '0'; }
        _hl.style.display = 'block';
      });
      d.addEventListener('mouseleave', function () { _hl.style.display = 'none'; });
      el.appendChild(d);
    });
    grip.addEventListener('pointerdown', function (e) { startResize(e, 'se'); });

    function startResize(ev, dir) {
      ev.preventDefault(); ev.stopPropagation();
      var sx = ev.clientX, sy = ev.clientY, sw = el.offsetWidth, sh = el.offsetHeight;
      var mv = function (e2) {
        var dx = e2.clientX - sx, dy = e2.clientY - sy;
        var MINW = 380, MINH = 280;
        if (dir.indexOf('e') >= 0) el.style.width = Math.max(MINW, sw + dx) + 'px';
        if (dir.indexOf('s') >= 0) el.style.height = Math.max(MINH, sh + dy) + 'px';
        if (dir.indexOf('w') >= 0) {
          var nw2 = Math.max(MINW, sw - dx);
          el.style.width = nw2 + 'px';
          /* 回弹修复：先定新宽，再同步 left = 原left + (旧宽-新宽)，右边缘钉住不动 */
          el.style.left = ((parseInt(el.style.left, 10) || 0) + (sw - nw2)) + 'px';
        }
        if (dir.indexOf('n') >= 0) {
          var nh2 = Math.max(MINH, sh - dy);
          el.style.height = nh2 + 'px';
          el.style.top = ((parseInt(el.style.top, 10) || 0) + (sh - nh2)) + 'px';
        }
      };
      var up = function () {
        document.removeEventListener('pointermove', mv);
        document.removeEventListener('pointerup', up);
        document.removeEventListener('pointercancel', up);
        syncViewport(true);   /* 拖拽结束/中断：立即同步最终尺寸，避免残余节流延迟 */
      };
      document.addEventListener('pointermove', mv);
      document.addEventListener('pointerup', up);
      document.addEventListener('pointercancel', up);
    }

    /* ---- 尺寸观察：无论什么原因（手动拖拽/画布缩放/窗口改变）导致节点尺寸变化，都实时自适应 ---- */
    if (typeof ResizeObserver !== 'undefined') {
      var _ro = new ResizeObserver(function () { syncViewport(false); });
      _ro.observe(view);
    } else {
      window.addEventListener('resize', function () { syncViewport(false); });
    }

    /* ---- 拖拽移动 ---- */
    function startDrag(ev) {
      if (ev.target.tagName === 'BUTTON' || ev.target === urlBox) return;
      if (ev.button !== 0) return;
      ev.preventDefault();
      ev.stopPropagation();
      var sx = ev.clientX, sy = ev.clientY;
      var sl = parseInt(el.style.left, 10) || 0, st = parseInt(el.style.top, 10) || 0;
      var mv = function (e2) {
        var nl = sl + e2.clientX - sx;
        var nt = st + e2.clientY - sy;
        /* 限制：顶部不能拖出画布上方（最小 0），左右也不允许拖出左边界 */
        if (nt < 0) nt = 0;
        if (nl < 0) nl = 0;
        el.style.left = nl + 'px';
        el.style.top = nt + 'px';
      };
      var up = function () {
        document.removeEventListener('pointermove', mv);
        document.removeEventListener('pointerup', up);
        document.removeEventListener('pointercancel', up);
        try { document.body.style.userSelect = ''; } catch (e3) {}
      };
      document.addEventListener('pointermove', mv);
      document.addEventListener('pointerup', up);
      document.addEventListener('pointercancel', up);
      try { document.body.style.userSelect = 'none'; } catch (e3) {}
    }
    row1.addEventListener('pointerdown', startDrag);
    title.addEventListener('pointerdown', startDrag);
    el.addEventListener('pointerdown', function () {
      /* 置顶：点击任意位置把节点提到最前 */
      el.style.zIndex = ++Z;
    });

    /* ---- 实时流（CDP screencast 推帧：签名高频轮询，变了才拉 JPEG，接近实时） ---- */
    var timer = 0, seq = 0, _lastSig = '', _sigBusy = false;
    var _lastNavUrl = '', _lastNavTitle = '';   /* 标签跟随：上次同步过的 URL/标题 */
    /* 2026-10-19 用户反馈工作台滚动一卡一卡：提高截图流帧率。
       签名请求(stream_poll)极轻，缩短轮询间隔即提升跟手度。
       活跃(操作中)180→110ms（约 9fps 刷新窗口），空闲 400→260ms（省电降载）。
       注意：帧率受限于「后端截图耗时」，轮询间隔只是采样上限，调太小只增请求不增实际帧率。 */
    var POLL_ACTIVE = 110, POLL_IDLE = 260;   /* 流模式下统一高频（签名请求极轻） */
    var _lastOpTs = 0;
    var _streamStarted = false;
    function ensureStream() {
      if (_streamStarted) return;
      _streamStarted = true;
      node._streamOn = true;
      api('stream_start', { quality: 65 }).catch(function () { _streamStarted = false; });
    }
    function stopStream() {
      node._streamOn = false;
      if (_streamStarted) {
        _streamStarted = false;
        // 只有当没有其他节点还在推流时才真正关流（推流为全局共享会话）
        var anyOtherStreaming = _nodes.some(function (n) { return n !== node && n._streamOn; });
        if (!anyOtherStreaming) { try { api('stream_stop').catch(function () {}); } catch (e) {} }
      }
    }
    function refresh() {
      img.src = '/api/browser?action=shot&fmt=jpeg&t=' + (++seq);
      if (srcPanel.style.display === 'block') refreshSrc();
      api('status').then(function (s) {
        if (s && s.ok) {
          if (s.url && document.activeElement !== urlBox) { urlBox.value = s.url; lock.textContent = /^https:/i.test(s.url) ? '🔒' : '⚠'; lock.title = /^https:/i.test(s.url) ? '安全连接 (HTTPS)' : '非加密连接'; }
          title.textContent = '🖥 ' + (s.title || s.url || '内置浏览器');
          stLeft.textContent = s.url || '就绪';
        }
      });
    }
    function stopPoll() { if (timer) { clearInterval(timer); timer = 0; } }
    function startPoll() {
      stopPoll();
      timer = setInterval(function () {
        if (_sigBusy) return;
        _sigBusy = true;
        api('stream_poll').then(function (r) {
          var sig = r && r.ok ? r.sig : '';
          if (sig && sig !== _lastSig) { _lastSig = sig; img.src = '/api/browser?action=shot&src=stream&t=' + (++seq); }
          if (r && r.url && document.activeElement !== urlBox && r.url) {
            urlBox.value = r.url;
            lock.textContent = /^https:/i.test(r.url) ? '🔒' : '⚠';
          }
          /* 标签跟随：AI 操作导致 URL/标题变化时，标题栏与状态栏立即同步（不再停留在老页面） */
          var _nu = (r && r.url) || '', _nt = (r && r.title) || '';
          if (_nu && (_nu !== _lastNavUrl || _nt !== _lastNavTitle)) {
            _lastNavUrl = _nu; _lastNavTitle = _nt;
            title.textContent = '🖥 ' + (_nt || _nu);
            stLeft.textContent = _nu;
          }
          /* 人机感知：AI 侧轮询 stream_poll 时若人在操作，节点上显示"让行"气泡 */
          if (r && r.human_active) {
            showBadge('🖐 你操作中，AI 已让行' + (r.human_note ? ' · ' + r.human_note : ''));
          }
          /* AI 操作提示框：AI 正在操作浏览器时，节点顶部显示持续醒目横幅，结束自动消失 */
          if (r && typeof r.ai_active !== 'undefined') _aiBanner(!!(r && r.ai_active));
        }).catch(function () {}).finally(function () { _sigBusy = false; });
        if (panel.style.display === 'block' && autoBox.checked) refreshConsole();
        if (typeof _syncZoomTxt === 'function') _syncZoomTxt();
      }, (Date.now() - _lastOpTs < 8000) ? POLL_ACTIVE : POLL_IDLE);
      if (typeof _syncZoomTxt === 'function') _syncZoomTxt();
    }
    function opBurst() { _lastOpTs = Date.now(); startPoll(); if (typeof _syncZoomTxt === 'function') _syncZoomTxt(); }

    /* ---- 人机协作气泡：节点右上角浮层，3 秒淡出 ---- */
    var _badge = null, _badgeTimer = 0;
    function showBadge(text) {
      if (!_badge) {
        _badge = document.createElement('div');
        _badge.style.cssText = 'position:absolute;top:6px;right:8px;z-index:20;pointer-events:none;' +
          'background:rgba(59,130,246,.92);color:#fff;font:12px sans-serif;padding:4px 10px;' +
          'border-radius:12px;box-shadow:0 4px 14px rgba(0,0,0,.4);transition:opacity .6s;';
        el.style.position = el.style.position || 'relative';
        el.appendChild(_badge);
      }
      _badge.textContent = text;
      _badge.style.opacity = '1';
      if (_badgeTimer) clearTimeout(_badgeTimer);
      _badgeTimer = setTimeout(function () { if (_badge) _badge.style.opacity = '0'; }, 3000);
    }

    /* ---- AI 操作提示横幅：AI 操作中持续显示，结束后淡出 ---- */
    var _aiBannerEl = null, _aiOn = false;
    function _aiBanner(on) {
      if (on === _aiOn && _aiBannerEl) return;
      _aiOn = on;
      if (!_aiBannerEl) {
        _aiBannerEl = document.createElement('div');
        _aiBannerEl.style.cssText = 'position:absolute;top:0;left:0;right:0;z-index:30;pointer-events:none;' +
          'display:flex;align-items:center;justify-content:center;gap:6px;' +
          'background:linear-gradient(90deg,rgba(37,99,235,.95),rgba(99,102,241,.95));color:#fff;' +
          'font:bold 12px/1 sans-serif;padding:6px 0;letter-spacing:1px;transition:opacity .5s;';
        _aiBannerEl.innerHTML = '<span style="animation:pulse 1s infinite">🤖</span> AI 正在操作浏览器…';
        var st = document.createElement('style');
        st.textContent = '@keyframes pulse{0%,100%{opacity:1}50%{opacity:.4}}';
        document.head.appendChild(st);
        el.appendChild(_aiBannerEl);
      }
      _aiBannerEl.style.opacity = on ? '1' : '0';
    }

    function nav(u) {
      if (!u) return;
      opBurst();
      /* 默认同步流（AI 视口为主）：仅当用户在状态栏手动切到直连时才走 iframe 直连 */
      if (_proxyMode) { urlBox.value = u; iframe.src = proxyUrl(u); stLeft.textContent = '🔀直连模式（独立会话，与 AI 不同步）· ' + u; return; }
      startProgress(); stLeft.textContent = '正在加载 ' + u + ' …';
      api('goto', { url: u }).then(function (res) {
        endProgress();
        if (!res.ok) { toast('打开失败: ' + (res.error || '')); stLeft.textContent = '加载失败'; return; }
        urlBox.value = res.url; title.textContent = '🖥 ' + (res.title || res.url);
        stLeft.textContent = '完成 · ' + res.url;
        refresh();
      });
    }

    /* ---- 键盘快捷键（节点获得焦点时生效）---- */
    el.addEventListener('keydown', function (e) {
      if (e.key === 'F5') { e.preventDefault(); api('reload').then(function(){opBurst();refresh();}); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'l') { e.preventDefault(); urlBox.focus(); urlBox.select(); }
      else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'r') { e.preventDefault(); api('reload').then(function(){opBurst();refresh();}); }
      else if (e.altKey && e.key === 'ArrowLeft') { e.preventDefault(); api('back').then(function (r) { if (r && r.url) urlBox.value = r.url; refresh(); }); }
      else if (e.altKey && e.key === 'ArrowRight') { e.preventDefault(); api('forward').then(function (r) { if (r && r.url) urlBox.value = r.url; refresh(); }); }
    });

    /* 截图固定到画布（生成本地记录 img 节点） */
    function shotToCanvas() {
      var pic = document.createElement('img');
      pic.src = '/api/browser?action=shot&t=' + Date.now();
      pic.style.cssText = 'position:absolute;left:' + (parseInt(el.style.left) + w + 20) + 'px;top:' + el.style.top +
        ';width:420px;border:1px solid #3a4150;border-radius:8px;z-index:' + (Z - 100) + ';background:#fff;';
      pic.title = '浏览器截图 ' + new Date().toLocaleString();
      canvas.appendChild(pic);
      toast('截图已放到画布');
    }

    /* ---- 底部状态栏（Edge 风格）---- */
    var status = document.createElement('div');
    status.style.cssText = 'flex:0 0 auto;height:22px;display:flex;align-items:center;gap:12px;padding:0 10px;' +
      'background:#161b22;border-top:1px solid #2a313d;color:#6b7686;font:11px sans-serif;';
    var stLeft = document.createElement('span');
    stLeft.textContent = '就绪';
    stLeft.style.cssText = 'flex:1;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;';
    var stZoom = document.createElement('span');
    var _zoomTxt = function () { return '实时流 ' + ((Date.now() - _lastOpTs < 8000) ? POLL_ACTIVE : POLL_IDLE) + 'ms'; };
    var _syncZoomTxt = function () { if (timer) stZoom.textContent = _zoomTxt(); };
    stZoom.textContent = _zoomTxt(); stZoom.title = '点击暂停/继续轮询';
    stZoom.style.cssText = 'cursor:pointer;flex:0 0 auto;';
    stZoom.addEventListener('click', function () {
      if (timer) { stopPoll(); stZoom.textContent = '已暂停轮询'; }
      else { startPoll(); stZoom.textContent = _zoomTxt(); }
    });
    status.appendChild(stLeft); status.appendChild(stZoom);
    var proxyBtn = document.createElement('span');
    function _syncProxyBtn() {
      proxyBtn.textContent = _proxyMode ? '🔀独立会话' : '🔄同步流';
      proxyBtn.title = _proxyMode
        ? '当前为 iframe 直连模式：画面和登录态与 AI 的无头浏览器【不同步】。点击切回同步流即可同屏'
        : '当前为截图流模式：与后台 AI 无头浏览器实时同屏（browser_control 打开的页面会显示在这里）。点击切换直连模式';
      proxyBtn.style.cssText = 'cursor:pointer;flex:0 0 auto;color:' + (_proxyMode ? '#d29922' : '#3fb950') + ';font-weight:bold;';
    }
    proxyBtn.addEventListener('click', function () {
      var on = !_proxyMode;
      var u = (urlBox.value || '').trim();
      if (on && !/^https?:/i.test(u)) { toast('请先打开一个网址'); return; }
      setProxyMode(on, u); _syncProxyBtn();
      if (on) stopPoll(); else { startPoll(); toast('已切回同步流：与 AI 无头浏览器同屏，登录态互通'); }
    });
    _syncProxyBtn();
    status.appendChild(proxyBtn);

    var mainRow = document.createElement('div');
    mainRow.style.cssText = 'flex:1;display:flex;overflow:hidden;min-height:0;';
    mainRow.appendChild(view); mainRow.appendChild(panel); mainRow.appendChild(srcPanel);
    el.appendChild(bar); el.appendChild(mainRow); el.appendChild(status);; el.appendChild(grip);
    canvas.appendChild(el);

    var node = { id: id, el: el, img: img, urlBox: urlBox, refresh: refresh, stopPoll: stopPoll, syncViewport: syncViewport };
    _nodes.push(node);
    try { if (window.CanvasNodeLock) CanvasNodeLock.register({ id: id, el: el }); } catch (e0) {}
    startPoll();
    ensureStream();
    /* 节点刚插入 DOM，等一帧布局稳定后把显示区真实像素同步给后端视口 */
    setTimeout(syncViewport, 0);
    setTimeout(syncViewport, 400);

    if (url) nav(url);
    else api('settings_get').then(function (r) {
      var hp = (r && r.ok && r.settings && r.settings.homepage) || 'https://www.zf3d.com';
      nav(hp);
    });

    return node;
  }

  function remove(node) {
    try { if (window.CanvasNodeLock && node) CanvasNodeLock.unregister({ id: node.id, el: node.el }); } catch (e0) {}
    /* stream_stop 已统一由 stopStream() 判断发送（含其他节点推流检查），此处不再重复 */
    var i = _nodes.indexOf(node);
    if (i >= 0) _nodes.splice(i, 1);
    if (node && node.el && node.el.parentNode) node.el.parentNode.removeChild(node.el);
  }
  function closeAll() { while (_nodes.length) remove(_nodes[0]); }

  /* ---- 顶栏按钮 ---- */
  function injectToolbarButton() {
    // 已整合进「更多」下拉（app-canvas-more-menu.js），不再单独注入顶栏按钮
    return;
    if (document.getElementById('btnBrowserNode')) return;
    var host = document.getElementById('btnSettings') || document.getElementById('settingsBtn') ||
      document.querySelector('.topbar, .toolbar, header') || document.body;
    var btn = document.createElement('button');
    btn.id = 'btnBrowserNode';
    btn.title = '在画布上打开内置浏览器节点';
    btn.textContent = '🖥';
    btn.style.cssText = 'margin-left:6px;height:28px;min-width:30px;padding:0 6px;border:none;' +
      'background:transparent;color:inherit;opacity:.65;border-radius:6px;cursor:pointer;font-size:14px;';
    btn.addEventListener('mouseenter', function () { btn.style.opacity = '1'; });
    btn.addEventListener('mouseleave', function () { btn.style.opacity = '.65'; });
    btn.addEventListener('click', function () { add(); });
    if (host !== document.body && host.parentNode) host.parentNode.insertBefore(btn, host.nextSibling);
    else host.appendChild(btn);
  }

  /* ---- 右键菜单 ---- */
  function injectContextMenu() {
    // 已禁用：右键菜单不再出现「浏览器节点」入口（仍可通过更多菜单或 BrowserNode.add() 打开）
    return;
    var canvas = _canvas();
    if (!canvas) return;
    canvas.addEventListener('contextmenu', function (ev) {
      var t = ev.target;
      if (t !== canvas && !t.classList.contains('canvas-grid') && t.id !== 'canvasArea') return;
      setTimeout(function () {
        if (document.getElementById('ctx-browser-node')) return;
        var menu = document.createElement('div');
        menu.id = 'ctx-browser-node';
        menu.textContent = '🖥 浏览器节点';
        menu.style.cssText =
          'position:fixed;left:' + ev.clientX + 'px;top:' + ev.clientY + 'px;z-index:99999;' +
          'background:#222833;border:1px solid #3a4150;color:#c8ceda;border-radius:8px;' +
          'padding:8px 14px;font:13px/1.4 sans-serif;cursor:pointer;' +
          'box-shadow:0 6px 24px rgba(0,0,0,.5);user-select:none;';
        menu.addEventListener('mouseenter', function () { menu.style.background = 'rgba(80,160,255,.15)'; });
        menu.addEventListener('mouseleave', function () { menu.style.background = '#161b22'; });
        menu.addEventListener('click', function () { add(null, ev.clientX, ev.clientY - 40); menu.remove(); });
        document.body.appendChild(menu);
        var kill = function () { if (menu.parentNode) menu.remove(); document.removeEventListener('mousedown', kill, true); };
        setTimeout(function () { document.addEventListener('mousedown', kill, true); }, 50);
      }, 60);
    }, true);
  }

  function boot(retries) {
    if (document.readyState === 'complete' || document.readyState === 'interactive') {
      injectToolbarButton(); injectContextMenu();
      return;
    }
    if ((retries || 0) < 40) setTimeout(function () { boot((retries || 0) + 1); }, 500);
  }
  boot();

  window.BrowserNode = {
    add: add, remove: remove, closeAll: closeAll,
    nodes: function () { return _nodes.slice(); },
    api: api
  };
})();
;

/* ==== app-canvas-presentation-node.js ==== */
/* ============================================================
 * app-canvas-presentation-node.js - 无限画布「演示节点」
 * 零侵入：往画布上挂一个可拖拽的 HTML 演示播放器节点。
 * 显示层：iframe 内嵌 /演示/viewer.html（主服务同源，fetch 直达）。
 *
 * 用法：
 *   1. 画布空白处右键 → 「📽 演示节点」
 *   2. 控制台：PresNode.add() / PresNode.add('demo.pres.json')
 *   3. 顶栏按钮：📽
 * 挂 window.PresNode
 * ============================================================ */
(function () {
  'use strict';

  var Z = 9400;
  var _seq = 0;
  var _nodes = [];
  var _savedLayouts = [];   // 上次保存的节点布局（持久化在 user_preferences.json）
  var _saveT = 0;

  // 启动时拉取上次布局习惯
  try {
    fetch('/api/user-preferences').then(function (r) { return r.json(); }).then(function (d) {
      var l = d && d.preferences && d.preferences.presNodeLayouts;
      if (Array.isArray(l)) _savedLayouts = l;
    }).catch(function () {});
  } catch (e) {}

  // 防抖保存所有节点当前布局到用户习惯 json
  function _saveAll() {
    clearTimeout(_saveT);
    _saveT = setTimeout(function () {
      var layouts = _nodes.map(function (n) {
        return { x: n.el.offsetLeft, y: n.el.offsetTop, w: n.el.offsetWidth, h: n.el.offsetHeight };
      });
      try {
        fetch('/api/user-preferences', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ preferences: { presNodeLayouts: layouts } })
        }).catch(function () {});
      } catch (e2) {}
    }, 400);
  }

  function _canvas() { return document.getElementById('canvasArea'); }
  function toast(msg) {
    try { if (window.App && App._toast) return void App._toast(msg); } catch (e) {}
    try { console.log('[PresNode]', msg); } catch (e2) {}
  }

  function add(file, x, y, w, h) {
    var canvas = _canvas();
    if (!canvas) { toast('画布未就绪'); return null; }
    if (x == null) {
      /* 恢复用户上次保存的布局习惯（按节点序号对应） */
      var saved = _savedLayouts[_nodes.length];
      if (saved && saved.w > 0) { x = saved.x; y = saved.y; w = saved.w; h = saved.h; }
    }
    if (x == null) {
      var r = canvas.getBoundingClientRect();
      x = Math.round(r.width / 2 - 360 + (_seq % 5) * 40 + (canvas.scrollLeft || 0));
      y = Math.round(r.height / 2 - 250 + (_seq % 5) * 34 + (canvas.scrollTop || 0));
    }
    w = w || 760; h = h || 540;

    var id = 'pres-node-' + (++_seq);
    var el = document.createElement('div');
    el.className = 'pres-node';
    el.id = id;
    el.style.cssText =
      'position:absolute;left:' + x + 'px;top:' + y + 'px;width:' + w + 'px;height:' + h + 'px;' +
      'z-index:' + (Z + _seq) + ';background:#0d0f14;border:1px solid #3a4150;' +
      'border-radius:10px;box-shadow:0 8px 32px rgba(0,0,0,.55);' +
      'display:flex;flex-direction:column;overflow:hidden;min-width:420px;min-height:320px;';

    /* ---- 标题栏 ---- */
    var bar = document.createElement('div');
    bar.style.cssText = 'display:flex;align-items:center;gap:8px;padding:6px 10px;' +
      'background:#161b22;border-bottom:1px solid #2a3140;cursor:move;user-select:none;flex:0 0 auto;';
    var dot = document.createElement('span');
    dot.textContent = '📽';
    dot.style.cssText = 'font-size:14px;';
    var title = document.createElement('span');
    title.textContent = 'HTML 演示';
    title.style.cssText = 'flex:1;color:#c8ceda;font:12px/1.4 sans-serif;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;';
    var close = document.createElement('button');
    close.textContent = '✕';
    close.title = '关闭演示节点';
    close.style.cssText = 'background:none;border:none;color:#889;cursor:pointer;font-size:14px;padding:2px 6px;';
    close.addEventListener('click', function () { remove(node); });
    bar.appendChild(dot); bar.appendChild(title); bar.appendChild(close);

    /* ---- 类型选择（分类：PPT / Word / Excel / PDF）---- */
    var kindSel = document.createElement('select');
    kindSel.title = '选择文档类型';
    kindSel.style.cssText = 'flex:0 0 auto;max-width:130px;background:#1c2230;color:#c8ceda;border:1px solid #3a4150;' +
      'border-radius:6px;font:12px sans-serif;padding:3px 6px;outline:none;';
    kindSel.addEventListener('change', function () {
      _indexData && fillFiles(kindSel.value);
    });

    /* ---- 文件选择 ---- */
    var fileSel = document.createElement('select');
    fileSel.title = '选择文档';
    fileSel.style.cssText = 'flex:0 0 auto;max-width:160px;background:#1c2230;color:#c8ceda;border:1px solid #3a4150;' +
      'border-radius:6px;font:12px sans-serif;padding:3px 6px;outline:none;';
    fileSel.addEventListener('change', function () { navTo(fileSel.value); });

    /* ---- 播放区（iframe）---- */
    var view = document.createElement('iframe');
    view.style.cssText = 'flex:1;border:none;width:100%;background:#0d0f14;';
    view.setAttribute('allow', 'fullscreen');

    var iframeReady = false;
    view.addEventListener('load', function () { iframeReady = true; if (_curFile) navTo(_curFile); });

    bar.insertBefore(fileSel, title);
    bar.insertBefore(kindSel, fileSel);
    el.appendChild(bar);
    el.appendChild(view);
    canvas.appendChild(el);
    _clampPos(); // 初始位置也锁定在屏幕内

    /* ---- 拖拽（按画布缩放比例换算，且锁定在画布可视范围内） ---- */
    function _scale() {
      try {
        var t = getComputedStyle(canvas).transform;
        if (t && t !== 'none') { var m = t.match(/matrix\(([^,]+),/); if (m) return parseFloat(m[1]) || 1; }
      } catch (e) {}
      return 1;
    }
    function _clampPos() {
      var vw = canvas.clientWidth, vh = canvas.clientHeight;
      var w2 = el.offsetWidth, h2 = el.offsetHeight;
      x = Math.max(0, Math.min(x, Math.max(0, vw - w2)));
      y = Math.max(0, Math.min(y, Math.max(0, vh - h2)));
      el.style.left = x + 'px'; el.style.top = y + 'px';
    }
    (function () {
      var dragging = false, sx = 0, sy = 0, ox = 0, oy = 0;
      bar.addEventListener('mousedown', function (e) {
        var t = e.target;
        if (t === close || t === fileSel || t === kindSel || (t && t.tagName === 'SELECT' && bar.contains(t))) return;
        dragging = true; sx = e.clientX; sy = e.clientY; ox = x; oy = y; e.preventDefault(); e.stopPropagation();
      });
      document.addEventListener('mousemove', function (e) {
        if (!dragging) return;
        var s = _scale();
        x = ox + (e.clientX - sx) / s; y = oy + (e.clientY - sy) / s;
        _clampPos();
      });
      document.addEventListener('mouseup', function () {
        if (dragging) { dragging = false; _saveAll(); } // 拖完保存习惯
      });
    })();

    /* ---- 自定义缩放手柄（叠在 iframe 之上，否则被 iframe 挡住点不到） ---- */
    (function () {
      var grip = document.createElement('div');
      grip.title = '拖拽调整大小';
      grip.style.cssText = 'position:absolute;right:0;bottom:0;width:18px;height:18px;z-index:5;cursor:nwse-resize;' +
        'background:linear-gradient(135deg,transparent 50%,#5a6478 50%);border-bottom-right-radius:9px;user-select:none;';
      el.appendChild(grip);
      var rz = false, sx = 0, sy = 0, ow = 0, oh = 0;
      grip.addEventListener('mousedown', function (e) {
        rz = true; sx = e.clientX; sy = e.clientY; ow = el.offsetWidth; oh = el.offsetHeight;
        e.preventDefault(); e.stopPropagation();
      });
      document.addEventListener('mousemove', function (e) {
        if (!rz) return;
        var s = _scale();
        var vw = canvas.clientWidth, vh = canvas.clientHeight;
        var nw = Math.min(Math.max(420, ow + (e.clientX - sx) / s), Math.max(420, vw - x));
        var nh = Math.min(Math.max(320, oh + (e.clientY - sy) / s), Math.max(320, vh - y));
        el.style.width = nw + 'px'; el.style.height = nh + 'px';
      });
      document.addEventListener('mouseup', function () {
        if (rz) { rz = false; _saveAll(); }
      });
    })();
    bar.addEventListener('dblclick', function () {
      if (el.style.position === 'fixed') {
        el.style.position = 'absolute'; el.style.left = x + 'px'; el.style.top = y + 'px';
        el.style.width = w + 'px'; el.style.height = h + 'px'; el.style.zIndex = Z + _seq;
      } else {
        el.style.position = 'fixed'; el.style.left = '0'; el.style.top = '0';
        el.style.width = '100%'; el.style.height = '100%'; el.style.zIndex = 99990;
      }
    });

    /* ---- 加载清单（分门别类：ppt / doc / sheet / pdf）---- */
    var _indexData = null;
    var _curKind = 'ppt';

    function _kinds() {
      if (_indexData && Array.isArray(_indexData.categories)) return _indexData.categories;
      return [{ kind: 'ppt', label: '📽 演示稿 PPT', viewer: 'viewer.html', items: _indexData || [] }];
    }
    function _kindOf(file) {
      var flat = _indexData && Array.isArray(_indexData.flat) ? _indexData.flat : null;
      if (flat) { for (var i = 0; i < flat.length; i++) if (flat[i].file === file) return flat[i].kind || 'ppt'; }
      var ext = (file || '').toLowerCase();
      if (ext.endsWith('.doc.json')) return 'doc';
      if (ext.endsWith('.sheet.json')) return 'sheet';
      if (ext.endsWith('.pdf.json')) return 'pdf';
      return 'ppt';
    }
    function _viewerOf(kind) {
      var ks = _kinds();
      for (var i = 0; i < ks.length; i++) if (ks[i].kind === kind) return ks[i].viewer || 'viewer.html';
      return 'viewer.html';
    }

    function fillKinds() {
      kindSel.innerHTML = '';
      _kinds().forEach(function (k) {
        var opt = document.createElement('option');
        opt.value = k.kind;
        opt.textContent = k.label || k.kind;
        kindSel.appendChild(opt);
      });
      kindSel.value = _curKind;
    }
    function fillFiles(kind) {
      _curKind = kind;
      var ks = _kinds(), items = [];
      for (var i = 0; i < ks.length; i++) if (ks[i].kind === kind) items = ks[i].items || [];
      fileSel.innerHTML = '';
      items.forEach(function (item) {
        var opt = document.createElement('option');
        opt.value = item.file;
        opt.textContent = item.title || item.file;
        fileSel.appendChild(opt);
      });
      if (items.length) navTo(items[0].file);
    }

    function loadIndex() {
      fetch('/pres/index.json', { cache: 'no-store' })
        .then(function (r) { return r.json(); })
        .then(function (data) {
          _indexData = data;
          fillKinds();
          if (file) {
            var k = _kindOf(file);
            kindSel.value = k;
            fillFiles(k);
            fileSel.value = file;
            navTo(file);
          } else {
            fillFiles('ppt');
          }
        })
        .catch(function () { toast('演示清单加载失败'); });
    }

    /* ---- 切换文档：按类型路由到对应查看器页面 ---- */
    var _curFile = null;
    function navTo(f) {
      if (!f) return;
      _curFile = f;
      fileSel.value = f;
      var kind = _kindOf(f);
      var viewer = _viewerOf(kind);
      var icon = { ppt: '📽', doc: '📄', sheet: '📊', pdf: '📕' }[kind] || '📽';
      title.textContent = icon + ' ' + f.replace(/\.(pres|doc|sheet|pdf)\.json$/i, '');
      if (!iframeReady) return; // load 后会自动补发
      var cur = view.src || '';
      var wantUrl = '/pres/' + viewer + '?embed=1&file=' + encodeURIComponent(f);
      if (kind === 'ppt' && cur.indexOf(viewer) >= 0) {
        try { view.contentWindow.postMessage({ type: 'pres-load', file: f }, location.origin); } catch (e) {} /* 【安全加固 P0】同源查看器定向投递 */
      } else if (cur.indexOf('file=' + encodeURIComponent(f)) < 0) {
        /* 查看器页面或文件变了：重新加载 iframe */
        view.src = wantUrl;
      }
    }

    var node = { id: id, el: el, iframe: view, fileSel: fileSel, navTo: navTo };
    _nodes.push(node);
    try { if (window.CanvasNodeLock) CanvasNodeLock.register({ id: id, el: el }); } catch (e0) {}
    loadIndex();
    view.src = '/pres/viewer.html?embed=1' + (file ? '&file=' + encodeURIComponent(file) : '');
    /* 缩放（右下角拖拽 resize）结束后保存习惯 */
    try { if (window.ResizeObserver) new ResizeObserver(function () { _saveAll(); }).observe(el); } catch (e) {}
    return node;
  }

  function remove(node) {
    try { if (window.CanvasNodeLock && node) CanvasNodeLock.unregister({ id: node.id, el: node.el }); } catch (e0) {}
    var i = _nodes.indexOf(node);
    if (i >= 0) _nodes.splice(i, 1);
    if (node && node.el && node.el.parentNode) node.el.parentNode.removeChild(node.el);
  }
  function closeAll() { while (_nodes.length) remove(_nodes[0]); }

  /* ---- 顶栏按钮 ---- */
  function injectToolbarButton() {
    // 已整合进「更多」下拉（app-canvas-more-menu.js），不再单独注入顶栏按钮
    return;
    if (document.getElementById('btnPresNode')) return;
    var host = document.getElementById('btnBrowserNode') || document.getElementById('btnSettings') ||
      document.querySelector('.topbar, .toolbar, header') || document.body;
    var btn = document.createElement('button');
    btn.id = 'btnPresNode';
    btn.title = '在画布上打开 HTML 演示节点';
    btn.textContent = '📽';
    btn.style.cssText = 'margin-left:6px;height:28px;min-width:30px;padding:0 6px;border:none;' +
      'background:transparent;color:inherit;opacity:.65;border-radius:6px;cursor:pointer;font-size:14px;';
    btn.addEventListener('mouseenter', function () { btn.style.opacity = '1'; });
    btn.addEventListener('mouseleave', function () { btn.style.opacity = '.65'; });
    btn.addEventListener('click', function () { add(); });
    if (host !== document.body && host.parentNode) host.parentNode.insertBefore(btn, host.nextSibling);
    else host.appendChild(btn);
  }

  /* ---- 右键菜单 ---- */
  function injectContextMenu() {
    var canvas = _canvas();
    if (!canvas) return;
    canvas.addEventListener('contextmenu', function (ev) {
      var t = ev.target;
      if (t !== canvas && !t.classList.contains('canvas-grid') && t.id !== 'canvasArea') return;
      setTimeout(function () {
        if (document.getElementById('ctx-pres-node')) return;
        var menu = document.createElement('div');
        menu.id = 'ctx-pres-node';
        menu.textContent = '📽 演示节点';
        menu.style.cssText =
          'position:fixed;left:' + ev.clientX + 'px;top:' + ev.clientY + 'px;z-index:99999;' +
          'background:#222833;border:1px solid #3a4150;color:#c8ceda;border-radius:8px;' +
          'padding:8px 14px;font:13px/1.4 sans-serif;cursor:pointer;' +
          'box-shadow:0 6px 24px rgba(0,0,0,.5);user-select:none;';
        menu.addEventListener('mouseenter', function () { menu.style.background = 'rgba(80,160,255,.15)'; });
        menu.addEventListener('mouseleave', function () { menu.style.background = '#161b22'; });
        menu.addEventListener('click', function () { add(null, ev.clientX, ev.clientY - 40); menu.remove(); });
        document.body.appendChild(menu);
        var kill = function () { if (menu.parentNode) menu.remove(); document.removeEventListener('mousedown', kill, true); };
        setTimeout(function () { document.addEventListener('mousedown', kill, true); }, 50);
      }, 60);
    }, true);
  }

  function boot(retries) {
    if (document.readyState === 'complete' || document.readyState === 'interactive') {
      injectToolbarButton();
      return;
    }
    if ((retries || 0) < 40) setTimeout(function () { boot((retries || 0) + 1); }, 500);
  }
  boot();

  window.PresNode = {
    add: add, remove: remove, closeAll: closeAll,
    nodes: function () { return _nodes.slice(); }
  };
})();
;

/* ==== app-canvas-more-menu.js ==== */

/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

/* ============================================================
 * app-canvas-more-menu.js - 顶栏「更多」整合下拉按钮
 * 把游戏引擎 🎮 / 内置浏览器 🖥 / 演示 PPT 📽 三个顶栏入口
 * 收进一个「⋯ 更多」下拉菜单，节省顶栏宽度。
 * 右键菜单入口不受影响。挂 window.CanvasMoreMenu
 * ============================================================ */
(function () {
  'use strict';

  var ITEMS = [
    { icon: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M3 12h18"/><ellipse cx="12" cy="12" rx="4" ry="9"/></svg>', label: 'i朱峰社区', title: '访问朱峰社区网站', click: 'zf3dSiteBtn', sysReg: 1 },
    { icon: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="3"/><path d="M3 9h18"/><circle cx="6.5" cy="6.5" r="0.5"/><circle cx="9" cy="6.5" r="0.5"/><path d="M7 13l3 2.5-3 2.5"/><path d="M12 18h5"/></svg>', label: 'i指挥台', title: '打开智能体 OS 指挥台（宏面板 / Python 工作台，等同 ` 热键）', run: function () { var cp = window.CommandPalette; if (cp && cp.toggle) { cp.toggle(true); } else if (window.showToast) { showToast('指挥台模块尚未加载完成', 'warn'); } }, sysReg: 1 },
    { icon: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3a9 9 0 1 0 0 18c1.5 0 2-.8 2-1.7 0-1.4-1.3-1.6-1.3-2.8 0-1 .8-1.5 2-1.5H17a4 4 0 0 0 4-4c0-4.5-4-8-9-8z"/><circle cx="8" cy="10" r="0.8"/><circle cx="12" cy="7.5" r="0.8"/><circle cx="16" cy="10" r="0.8"/></svg>', label: 'i界面', title: '切换界面主题风格', click: 'themeBtn', sysReg: 1 },
    { icon: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M4 5h8M8 3v2M10.5 5c-.8 3.5-3 6.5-6.5 8.5M6 7.5c1.5 3 4 5.5 7 6.8"/><path d="M13.5 20l3.8-9 3.8 9M14.8 17.2h5"/></svg>', label: 'i语言', title: '循环切换界面语言（中/EN/日/韩/德）', click: 'languageToggle', toggle: 'lang', sysReg: 1 },
    { icon: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3.5l2.6 5.3 5.9.9-4.2 4.1 1 5.8L12 16.9l-5.3 2.7 1-5.8-4.2-4.1 5.9-.9z"/></svg>', label: 'i等级', title: '查看养成面板（等级·成就）', run: function () { var NS = window.__KiteNS; if (NS && NS.growthPanel) NS.growthPanel.open(); }, sysReg: 1 },
    { icon: '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M7 18a4.5 4.5 0 1 1 .6-8.96A6 6 0 0 1 19.3 10.5 4 4 0 0 1 18 18H7z"/></svg>', label: 'i管家', title: 'i管家：健康师/工作日志师/游戏导师/长期导师/理财专家，长期记忆随聊随记', run: function () {
      var bp = window.ButlerPanel; if (!bp || !bp.open) { window.showToast && showToast('管家团模块尚未加载完成', 'warn'); return; }
      bp.open(document.getElementById('topbarMoreBtn'));
    }, sysReg: 1 },
    /* 【2026-11-17】朗读助手/关于我们入口已移除：朗读默认开启；「关于」保留在设置面板内 */

  ];

  var _menu = null;

  /* 刷新菜单内开关型条目的状态徽标（语言：中文/EN）；tts 段已随入口移除清理 */
  function refreshStates() {
    if (!_menu) return;
    var langEl = _menu.querySelector('[data-state="lang"]');
    if (langEl) {
      var lg = 'zh';
      try { if (window.getLang) lg = getLang(); else lg = localStorage.getItem('appLang') || 'zh'; } catch (e) {}
      var LANG_NAMES = { zh: '中文', en: 'EN', ja: '日本語', ko: '한국어', de: 'Deutsch' };
      langEl.classList.toggle('on', lg !== 'zh');
      langEl.title = '当前语言：' + (LANG_NAMES[lg] || lg) + '（点击切换下一语言）';
    }
  }

  function closeMenu() {
    if (_menu && _menu.parentNode) _menu.parentNode.removeChild(_menu);
    _menu = null;
    document.removeEventListener('mousedown', _kill, true);
  }
  function _kill(ev) {
    if (_menu && _menu.contains(ev.target)) return;
    closeMenu();
  }

  function openMenu(anchor) {
    if (_menu) { closeMenu(); return; }
    var m = document.createElement('div');
    m.id = 'canvasMoreMenu';
    m.style.cssText =
      'position:fixed;z-index:12000;min-width:150px;background:#1c222b;border:1px solid #3a4150;' +
      'border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,.5);padding:4px;display:none;';
    ITEMS.forEach(function (it) {
      if (it.sep) {
        var sep = document.createElement('div');
        sep.style.cssText = 'height:1px;margin:4px 8px;background:#3a4150;';
        m.appendChild(sep);
        return;
      }
      var row = document.createElement('div');
      row.style.cssText =
        'display:flex;align-items:center;gap:8px;padding:8px 12px;border-radius:6px;cursor:pointer;' +
        'font-size:13px;color:#d7dde6;white-space:nowrap;';
      var stateSpan = '';
      if (it.toggle === 'lang') stateSpan = ' <span class="tk-dot" data-state="lang" style="margin-left:auto;"></span>';
      var _lbl = it.label; try { if (window.I18N && I18N.t && window.getLang && getLang() !== 'zh') _lbl = I18N.t(it.label); } catch (e) {}
      if (it.title) { try { if (window.I18N && I18N.t && window.getLang && getLang() !== 'zh') row.title = I18N.t(it.title); else row.title = it.title; } catch (e) { row.title = it.title; } }
      if (it.danger) row.style.color = '#ef4444';
      var _ic = it.icon || '';
      row.innerHTML = (_ic.indexOf('<svg') === 0
        ? '<span style="display:inline-flex;align-items:center;">' + _ic + '</span>'
        : '<span style="font-size:15px">' + _ic + '</span>') + '<span>' + _lbl + '</span>' + stateSpan;
      row.addEventListener('mouseenter', function () { row.style.background = '#2a323f'; });
      row.addEventListener('mouseleave', function () { row.style.background = 'transparent'; });
      row.addEventListener('click', function (ev) {
        ev.stopPropagation(); /* 防止冒泡触发 document 级全局关闭逻辑（如主题面板外部点击关闭） */
        if (it.click) {
          var el = document.getElementById(it.click);
          /* 语言切换：开关型，点击后菜单保持打开，实时刷新状态显示 */
          if (it.click === 'languageToggle') {
            /* 切换语言：弹出语种点选列表（列表来自 i18n.LANGS，点击即热切换） */
            var done2 = false;
            try {
              var i18n = window.I18N;
              if (i18n && i18n.setLang && i18n.getLang && i18n.LANGS) {
                closeMenu();
                showLangPicker(i18n, anchor); done2 = true;
              }
              else if (window.setLang && window.getLang) { setLang(getLang() === 'zh' ? 'en' : 'zh'); done2 = true; }
              else if (localStorage) { /* 兜底：直接写偏好并刷新，让 init 时按新语言渲染 */
                var cur = localStorage.getItem('appLang') || 'zh';
                localStorage.setItem('appLang', cur === 'zh' ? 'en' : 'zh');
                closeMenu(); location.reload(); return;
              }
            } catch (e) { console.error('[更多菜单] 语言切换失败:', e); }
            if (done2) { refreshStates(); return; }
            closeMenu();
            _dlgAlert('语言模块尚未加载完成，请刷新页面后重试（Ctrl+F5 强制刷新）');
          } else {
            closeMenu();
            if (el) el.click();
            else if (it.run) it.run();
          }
        } else {
          closeMenu();
          if (it.run) it.run();
        }
      });
      m.appendChild(row);
    });
    document.body.appendChild(m);
    var r = anchor.getBoundingClientRect();
    var top = r.bottom + 6;
    var left = Math.min(r.left, window.innerWidth - 170);
    m.style.top = top + 'px';
    m.style.left = left + 'px';
    m.style.display = 'block';
    _menu = m;
    refreshStates(); /* 打开菜单时显示当前开关状态 */
    setTimeout(function () { document.addEventListener('mousedown', _kill, true); }, 50);
  }

  /* ---------- 顶栏按钮 ---------- */
  function injectToolbarButton() {
    // 顶栏已有静态「⋯」按钮（topbarMoreBtn），直接绑定即可，不再动态注入
    var btn = document.getElementById('topbarMoreBtn') || document.getElementById('btnCanvasMore');
    if (!btn) return;
    if (btn.dataset.moreMenuBound) return;
    btn.dataset.moreMenuBound = '1';
    btn.addEventListener('click', function (ev) { ev.stopPropagation(); openMenu(btn); });
  }

  function boot(retries) {
    if (document.readyState === 'complete' || document.readyState === 'interactive') {
      injectToolbarButton();
      return;
    }
    if ((retries || 0) < 40) setTimeout(function () { boot((retries || 0) + 1); }, 500);
  }
  boot();

  window.CanvasMoreMenu = { open: openMenu, close: closeMenu,
    /* 2026-11-14 顶栏收编：暴露菜单项列表给 i无限面板 i功能 分区复用 */
    items: ITEMS,
    pickLang: function (anchorEl) { try { showLangPicker(window.I18N, anchorEl); } catch (e) { if (window.setLang && window.getLang) setLang(getLang() === 'zh' ? 'en' : 'zh'); } }
  };
})();


  /* ---------- 语言点选器：弹出 5 语种列表供直接选择 ---------- */
  function showLangPicker(i18n, anchor) {
    var old = document.getElementById('zfLangPicker');
    if (old) old.remove();
    var LANG_NAMES = { zh: '中文', zht: '繁體中文', en: 'English', ja: '日本語', ko: '한국어', de: 'Deutsch', ar: 'العربية', hi: 'हिन्दी', es: 'Español', fr: 'Français', ru: 'Русский' };
    var cur = i18n.getLang();
    var box = document.createElement('div');
    box.id = 'zfLangPicker';
    box.style.cssText = 'position:fixed;z-index:99999;background:#1e2230;border:1px solid #3a4157;border-radius:8px;box-shadow:0 8px 24px rgba(0,0,0,.5);padding:6px;min-width:160px;max-height:70vh;overflow:auto;';
    (i18n.LANGS || []).forEach(function (l) {
      var item = document.createElement('div');
      item.style.cssText = 'padding:8px 14px;border-radius:5px;cursor:pointer;font-size:13px;color:#dfe4f2;display:flex;justify-content:space-between;align-items:center;';
      /* 国旗用项目 CSS 手绘国旗（.i18n-flag f-<code>），避免 Windows 不渲染 emoji 国旗降级成 CN/US/JP 字母 */
      var flagHtml = '<i class="i18n-flag f-' + l.code + '" aria-hidden="true" style="margin-right:8px;"></i>';
      item.innerHTML = '<span style="display:inline-flex;align-items:center;">' + flagHtml + (l.label || LANG_NAMES[l.code] || l.code) + '</span>' + (l.code === cur ? '<span style="color:#5ee08a;">✓</span>' : '');
      item.onmouseenter = function () { item.style.background = '#2a3050'; };
      item.onmouseleave = function () { item.style.background = 'transparent'; };
      item.onclick = function () {
        i18n.setLang(l.code);
        box.remove();
        document.removeEventListener('click', onDoc, true);
      };
      box.appendChild(item);
    });
    document.body.appendChild(box);
    var btn = anchor || document.getElementById('topbarMoreBtn') || document.getElementById('btnCanvasMore');
    var r = btn ? btn.getBoundingClientRect() : { left: window.innerWidth / 2 - 75, bottom: 60 };
    /* 【2026-11-23 修复】锚点被隐藏（顶栏按钮 display:none → rect 全零）时不得钉在左上角：
       顶栏入口收编进 i桌面 后 topbarMoreBtn 常态隐藏，原逻辑把语种选择器弹到 (0,6) 屏幕角落。
       全零 rect 一律回退屏幕中上居中，保证选择器任何入口都可见。 */
    if (!r || (!r.width && !r.height && !r.left && !r.top)) {
      r = { left: window.innerWidth / 2 - 75, bottom: 60 };
    }
    box.style.left = Math.max(8, Math.min(r.left, window.innerWidth - 170)) + 'px';
    box.style.top = (r.bottom + 6) + 'px';
    function onDoc(e) { if (!box.contains(e.target)) { box.remove(); document.removeEventListener('click', onDoc, true); } }
    setTimeout(function () { document.addEventListener('click', onDoc, true); }, 0);
  }
;

/* ==== app-canvas-video-node.js ==== */
/* ============================================================
 * app-canvas-video-node.js - 无限画布「AI 视频剪辑」节点
 * 仿 PresNode：可拖拽浮动窗口，iframe 内嵌 /video-studio.html。
 * 入口：
 *   1. 顶栏「⋯ 更多」下拉 → 🎬 视频剪辑
 *   2. 控制台：VideoNode.add()
 * 挂 window.VideoNode
 * ============================================================ */
(function () {
  'use strict';

  var Z = 9400;
  var _seq = 0;
  var _nodes = [];

  function _canvas() { return document.getElementById('canvasArea'); }
  function toast(msg) {
    try { if (window.App && App._toast) return void App._toast(msg); } catch (e) {}
    try { console.log('[VideoNode]', msg); } catch (e2) {}
  }

  function add(x, y, w, h) {
    var canvas = _canvas();
    if (!canvas) { toast('画布未就绪'); return null; }
    if (x == null) {
      var r = canvas.getBoundingClientRect();
      x = Math.round(r.width / 2 - 330 + (_seq % 5) * 40 + (canvas.scrollLeft || 0));
      y = Math.round(r.height / 2 - 240 + (_seq % 5) * 34 + (canvas.scrollTop || 0));
    }
    w = w || 660; h = h || 600;

    var id = 'video-node-' + (++_seq);
    var el = document.createElement('div');
    el.className = 'video-node'; /* 供画布 _isCanvasBlankTarget 排除，防止画布平移/框选抢事件 */
    el.id = id;
    el.style.cssText = 'position:absolute;z-index:' + (Z + _seq) + ';left:' + x + 'px;top:' + y + 'px;' +
      'width:' + w + 'px;height:' + h + 'px;background:#0d0f14;' +
      'border:1px solid #3a4150;border-radius:10px;box-shadow:0 8px 32px rgba(0,0,0,.55);' +
      'display:flex;flex-direction:column;overflow:hidden;min-width:480px;min-height:380px;';

    /* ---- 标题栏 ---- */
    var bar = document.createElement('div');
    bar.style.cssText = 'display:flex;align-items:center;gap:8px;padding:6px 10px;' +
      'background:#161b22;border-bottom:1px solid #2a3140;cursor:move;user-select:none;flex:0 0 auto;';
    var dot = document.createElement('span');
    dot.textContent = '🎬';
    dot.style.cssText = 'font-size:14px;';
    var title = document.createElement('span');
    title.textContent = 'AI 视频剪辑';
    title.style.cssText = 'flex:1;color:#c8ceda;font-size:12px;';
    var btnPop = document.createElement('button');
    btnPop.textContent = '⤢ 独立窗口';
    btnPop.style.cssText = 'background:#2a3140;color:#c8ceda;border:none;border-radius:5px;padding:3px 8px;cursor:pointer;font-size:11px;';
    btnPop.addEventListener('click', function () { window.open('/video-studio.html', '_blank'); });
    var btnClose = document.createElement('button');
    btnClose.textContent = '✕';
    btnClose.style.cssText = 'background:#3a2530;color:#ff8a8a;border:none;border-radius:5px;padding:3px 9px;cursor:pointer;font-size:12px;';
    btnClose.addEventListener('click', function () {
      var i = _nodes.indexOf(el); if (i >= 0) _nodes.splice(i, 1);
      el.remove(); _saveLayouts();
    });
    bar.appendChild(dot); bar.appendChild(title); bar.appendChild(btnPop); bar.appendChild(btnClose);

    /* ---- 内容区（iframe）---- */
    var view = document.createElement('iframe');
    view.style.cssText = 'flex:1;border:none;width:100%;background:#0d0f14;';
    view.src = '/video-studio.html';

    el.appendChild(bar);
    el.appendChild(view);
    canvas.appendChild(el);
    _nodes.push(el);

    /* ---- 拖拽（按画布缩放比例换算，锁定在画布内） ---- */
    function _scale() {
      try {
        var t = getComputedStyle(canvas).transform;
        if (t && t !== 'none') { var m = t.match(/matrix\(([^,]+),/); if (m) return parseFloat(m[1]) || 1; }
      } catch (e) {}
      return 1;
    }
    function _clamp() {
      var vw = canvas.clientWidth, vh = canvas.clientHeight;
      x = Math.max(0, Math.min(x, Math.max(0, vw - el.offsetWidth)));
      y = Math.max(0, Math.min(y, Math.max(0, vh - el.offsetHeight)));
      el.style.left = x + 'px'; el.style.top = y + 'px';
    }
    (function () {
      var dragging = false, sx = 0, sy = 0, ox = 0, oy = 0;
      bar.addEventListener('mousedown', function (ev) {
        if (ev.target.tagName === 'BUTTON') return;
        dragging = true; sx = ev.clientX; sy = ev.clientY; ox = x; oy = y;
        ev.preventDefault();
      });
      document.addEventListener('mousemove', function (ev) {
        if (!dragging) return;
        var s = _scale();
        x = ox + (ev.clientX - sx) / s;
        y = oy + (ev.clientY - sy) / s;
        _clamp();
      });
      document.addEventListener('mouseup', function () { if (dragging) { dragging = false; _saveLayouts(); } });
    })();

    /* ---- 右下角缩放 ---- */
    var rz = document.createElement('div');
    rz.style.cssText = 'position:absolute;right:0;bottom:0;width:16px;height:16px;cursor:nwse-resize;';
    rz.addEventListener('mousedown', function (ev) {
      ev.preventDefault(); ev.stopPropagation();
      var sw = el.offsetWidth, sh = el.offsetHeight, sx2 = ev.clientX, sy2 = ev.clientY, s = _scale();
      function mv(e2) {
        w = Math.max(480, sw + (e2.clientX - sx2) / s);
        h = Math.max(380, sh + (e2.clientY - sy2) / s);
        el.style.width = w + 'px'; el.style.height = h + 'px';
      }
      function up() { document.removeEventListener('mousemove', mv); document.removeEventListener('mouseup', up); _saveLayouts(); }
      document.addEventListener('mousemove', mv);
      document.addEventListener('mouseup', up);
    });
    el.appendChild(rz);

    _saveLayouts();
    toast('🎬 视频剪辑节点已打开');
    return el;
  }

  function closeAll() {
    _nodes.forEach(function (n) { n.remove(); });
    _nodes = [];
    _saveLayouts();
  }

  /* ---- 布局持久化 ---- */
  var _layouts = [];
  try {
    fetch('/api/user-preferences').then(function (r) { return r.json(); }).then(function (d) {
      var l = d && d.preferences && d.preferences.videoNodeLayouts;
      if (Array.isArray(l)) _layouts = l;
    }).catch(function () {});
  } catch (e) {}
  var _saveT = 0;
  function _saveLayouts() {
    clearTimeout(_saveT);
    _saveT = setTimeout(function () {
      _layouts = _nodes.map(function (n) {
        return { x: n.offsetLeft, y: n.offsetTop, w: n.offsetWidth, h: n.offsetHeight };
      });
      try {
        fetch('/api/user-preferences', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ preferences: { videoNodeLayouts: _layouts } })
        }).catch(function () {});
      } catch (e2) {}
    }, 400);
  }

  function boot(retries) {
    if (document.readyState === 'complete' || document.readyState === 'interactive') {
      _restore();
      return;
    }
    if ((retries || 0) < 40) setTimeout(function () { boot((retries || 0) + 1); }, 500);
  }
  function _restore() {
    if (_layouts.length && _canvas()) {
      _layouts.forEach(function (l) { if (l && l.w > 0) add(l.x, l.y, l.w, l.h); });
    }
  }
  boot();

  window.VideoNode = { add: add, closeAll: closeAll, nodes: function () { return _nodes.slice(); } };
})();
;

/* ==== app-backup.js ==== */
// ========== app-backup.js - 备份管理面板（项目快照） ==========
// 【XSS 防护】文件名/时间等动态值必须经 _esc() 转义后再进 innerHTML（issue #7）
function _esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function(c) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
}
// 【XSS 防护】JS 字符串字面量上下文（onclick="fn('...')" 里的参数）：
// 先做 JS 层转义（\ 和 ' 用反斜杠），再 HTML 层转义 " 防止提前闭合属性
function _escJs(s) {
    return String(s == null ? '' : s)
        .replace(/\\/g, '\\\\')
        .replace(/'/g, "\\'")
        .replace(/"/g, '&quot;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
}
Object.assign(App, {

    // ===== 备份管理面板 =====
    _backupRefreshing: false,

    showBackupPanel: function() {
        var overlay = document.getElementById('settingsOverlay');
        if (!overlay) return;
        overlay.classList.add('show');
        this.switchSettingsTab('backup');
    },

    renderBackupList: function() {
        var self = this;
        var content = document.getElementById('backupContent');
        var footer = document.getElementById('backupFooter');
        if (!content || !footer) return;

        // 显示加载中
        content.innerHTML = '<div style="text-align:center;padding:40px 0;color:var(--text2);">🔄 加载中...</div>';

        this._apiGet('/api/backup/list').then(function(res) {
            if (!res.ok) {
                content.innerHTML = '<div style="text-align:center;padding:40px 0;color:#f44336;">❌ 加载失败: ' + _esc(res.error || '未知错误') + '</div>';
                return;
            }

            var backups = res.backups || [];
            var html = '';

            // 状态摘要
            html += '<div style="margin-bottom:12px;padding:10px 14px;background:var(--bg);border-radius:8px;border:1px solid var(--border);display:flex;align-items:center;justify-content:space-between;">';
            html += '<div style="font-size:13px;color:var(--text2);">';
            html += '📦 共 <b style="color:var(--text);">' + backups.length + '</b> 个快照';
            if (backups.length > 0) {
                var totalSize = backups.reduce(function(s, b) { return s + b.size; }, 0);
                html += ' · 总大小 <b style="color:var(--text);">' + self._formatSize(totalSize) + '</b>';
                var latest = backups[0];
                html += ' · 最新: ' + _esc(latest.display_time);
            }
            html += '</div>';
            html += '<div style="display:flex;gap:6px;align-items:center;">';
            html += '<button class="btn" style="font-size:12px;padding:6px 16px;" onclick="App.createBackup()" ' + (self._backupRefreshing ? 'disabled' : '') + '>📸 创建快照</button>';
            html += '<button class="btn ghost" style="font-size:12px;padding:6px 12px;" onclick="App.openBackupFolder()" title="在系统资源管理器中打开备份文件夹">📁 打开文件夹</button>';
            html += '<button class="btn ghost" style="font-size:12px;padding:6px 12px;" onclick="App.exportAllConfig()" title="导出模型+密钥+用户设置等全部配置为 JSON，可导入到其他机器">📤 导出配置</button>';
            html += '<button class="btn ghost" style="font-size:12px;padding:6px 12px;" onclick="App.importAllConfig()" title="从导出的配置 JSON 恢复（覆盖前自动备份）">📥 导入配置</button>';
            html += '</div>';
            html += '</div>';

            if (backups.length === 0) {
                html += '<div style="text-align:center;padding:60px 20px;color:var(--text2);">';
                html += '<div style="font-size:48px;margin-bottom:12px;opacity:0.3;">📸</div>';
                html += '<div style="font-size:14px;">暂无快照记录</div>';
                html += '<div style="font-size:12px;margin-top:4px;opacity:0.6;">点击「创建快照」保存当前项目状态</div>';
                html += '</div>';
            } else {
                // 卡片网格
                html += '<div class="backup-card-grid">';
                backups.forEach(function(b, idx) {
                    var isLatest = idx === 0;
                    var isSnapshot = b.type === 'snapshot';
                    var sizeColor = b.size > 50 * 1024 * 1024 ? '#ffc107' : '#28a745';
                    var icon = isLatest ? '🟢' : (isSnapshot ? '📦' : '💾');
                    var typeLabel = isSnapshot ? '项目快照' : '数据库备份';
                    var typeColor = isSnapshot ? '#4fc3f7' : '#ffc107';

                    html += '<div class="backup-card' + (isLatest ? ' backup-card-latest' : '') + '">';
                    // 卡片头部
                    html += '<div class="backup-card-header">';
                    html += '<span class="backup-card-icon">' + icon + '</span>';
                    html += '<span class="backup-card-time">' + _esc(b.display_time) + '</span>';
                    if (isLatest) {
                        html += '<span class="backup-card-badge">最新</span>';
                    }
                    html += '</div>';
                    // 卡片信息
                    html += '<div class="backup-card-body">';
                    html += '<div class="backup-card-info">';
                    html += '<span style="color:' + sizeColor + ';">' + (isSnapshot ? '🗜️ ' : '💾 ') + b.size_human + '</span>';
                    if (isSnapshot) {
                        html += '<span style="color:' + typeColor + ';font-size:10px;margin-left:6px;border:1px solid ' + typeColor + ';padding:1px 4px;border-radius:3px;">' + typeLabel + '</span>';
                    }
                    html += '<span style="color:var(--text2);font-size:10px;margin-left:8px;">#' + (backups.length - idx) + '</span>';
                    html += '</div>';
                    html += '<div class="backup-card-filename" title="' + _esc(b.filename) + '">' + _esc(b.filename) + '</div>';
                    html += '</div>';
                    // 卡片操作
                    html += '<div class="backup-card-actions">';
                    html += '<button class="btn ghost backup-btn-restore" onclick="App.restoreBackup(\'' + _escJs(b.filename) + '\')" title="恢复此快照">♻️ 恢复</button>';
                    html += '<button class="btn ghost backup-btn-delete" onclick="App.deleteBackup(\'' + _escJs(b.filename) + '\')" title="删除此快照">🗑️</button>';
                    html += '</div>';
                    html += '</div>';
                });
                html += '</div>';
            }

            content.innerHTML = html;

            // 底部按钮
            footer.innerHTML =
                '<button class="btn ghost" style="font-size:11px;padding:6px 12px;" onclick="App.renderBackupList()" title="刷新列表">🔄 刷新</button>' +
                '<button class="btn ghost" style="font-size:11px;padding:6px 12px;" onclick="App.openBackupFolder()" title="打开备份文件夹">📁 打开文件夹</button>' +
                '<span style="flex:1;"></span>' +
                '<button class="btn ghost" style="font-size:11px;padding:6px 12px;" onclick="document.getElementById(\'settingsOverlay\').classList.remove(\'show\')">关闭</button>';
        }).catch(function(err) {
            content.innerHTML = '<div style="text-align:center;padding:40px 0;color:#f44336;">❌ 加载失败: ' + err.message + '</div>';
        });
    },

    openBackupFolder: function() {
        var self = this;
        this._apiPost('/api/backup/open-folder', { confirm: true }).then(function(res) {
            if (res.ok) {
                self._toast('📁 已打开备份文件夹', 'ok');
            } else {
                self._toast('❌ 打开失败: ' + (res.error || '未知错误'), 'err');
            }
        }).catch(function(err) {
            self._toast('❌ 打开失败: ' + err.message, 'err');
        });
    },

    createBackup: function() {
        var self = this;
        var content = document.getElementById('backupContent');
        // 禁用按钮，显示进度
        var btns = content.querySelectorAll('button');
        btns.forEach(function(b) { b.disabled = true; });
        var statusDiv = document.createElement('div');
        statusDiv.className = 'backup-progress';
        statusDiv.innerHTML = '<div class="backup-progress-bar"><div class="backup-progress-fill"></div></div><div style="text-align:center;margin-top:8px;font-size:12px;color:var(--text2);">⏳ 正在创建项目快照...</div>';
        content.appendChild(statusDiv);

        this._apiPost('/api/backup/create', {}).then(function(res) {
            if (res.ok) {
                var msg = '✅ 快照创建成功: ' + res.filename + ' (' + res.size_human;
                if (res.file_count) msg += ', ' + res.file_count + ' 个文件';
                msg += ')';
                self._toast(msg, 'ok');
            } else {
                self._toast('❌ 快照创建失败: ' + (res.error || '未知错误'), 'err');
            }
        }).catch(function(err) {
            self._toast('❌ 快照创建失败: ' + err.message, 'err');
        }).finally(function() {
            if (statusDiv.parentNode) statusDiv.parentNode.removeChild(statusDiv);
            // 快照刚创建完服务器可能瞬时繁忙，列表加载失败时延迟重试一次
            self.renderBackupList();
            setTimeout(function() { self.renderBackupList(); }, 1500);
        });
    },

    // ===== 全部配置导出/导入 =====
    exportAllConfig: function() {
        // 直接触发浏览器下载（GET，后端返回 attachment）
        var a = document.createElement('a');
        a.href = '/api/config/export';
        a.download = '';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        this._toast('📤 已开始下载配置文件（不含 API 密钥）', 'ok');
    },

    importAllConfig: function() {
        var self = this;
        var input = document.createElement('input');
        input.type = 'file';
        input.accept = '.json,application/json';
        input.onchange = function() {
            var file = input.files && input.files[0];
            if (!file) return;
            var reader = new FileReader();
            reader.onload = function() {
                var text = String(reader.result || '');
                self._confirmDialog({
                    title: '导入配置',
                    html: '<p>将导入文件 <b>' + file.name + '</b> 中的全部设置（模型线路、用户设置等，不含 API 密钥）。</p><p style="color:#f57c00;">⚠️ 现有同名配置将被覆盖（覆盖前会自动备份到 backups/config_import_pre/）。</p>',
                    confirmText: '导入并覆盖',
                    danger: true,
                }).then(function(ok) {
                    if (!ok) return;
                    self._apiPost('/api/config/import', { data: text }).then(function(res) {
                        if (res.ok) {
                            self._toast('✅ ' + (res.message || '导入成功'), 'ok');
                            if (res.skipped && res.skipped.length) {
                                console.warn('[config/import] 跳过:', res.skipped);
                            }
                        } else {
                            self._toast('❌ 导入失败: ' + (res.error || '未知错误'), 'err');
                        }
                    }).catch(function(err) {
                        self._toast('❌ 导入失败: ' + err.message, 'err');
                    });
                });
            };
            reader.readAsText(file, 'utf-8');
        };
        input.click();
    },

    // ===== 通用危险操作确认弹窗（Promise 化，替代原生 confirm，不可被浏览器"禁止更多对话框"绕过） =====
    _confirmDialog: function(opts) {
        opts = opts || {};
        var title = opts.title || '确认操作';
        var bodyHtml = opts.html || '';
        var confirmText = opts.confirmText || '确认';
        var cancelText = (opts.cancelText === undefined) ? '取消' : String(opts.cancelText);
        var icon = opts.icon || '⚠️';

        return new Promise(function(resolve) {
            var old = document.getElementById('appConfirmModal');
            if (old && old.parentNode) old.parentNode.removeChild(old);

            var overlay = document.createElement('div');
            overlay.id = 'appConfirmModal';
            overlay.style.cssText = 'position:fixed;inset:0;background:rgba(0,0,0,.65);z-index:100000;display:flex;align-items:center;justify-content:center;padding:20px;';
            overlay.innerHTML =
                '<div style="max-width:440px;width:100%;background:#1e222d;border:1px solid rgba(255,255,255,.12);border-radius:12px;box-shadow:0 20px 60px rgba(0,0,0,.55);overflow:hidden;font-family:inherit;">' +
                    '<div style="padding:18px 20px 0 20px;display:flex;align-items:center;gap:10px;background:#1e222d;border:none;border-bottom:none;">' +
                        '<span style="font-size:22px;">' + icon + '</span>' +
                        '<span style="font-size:15px;font-weight:bold;color:#f0f0f0;">' + title + '</span>' +
                    '</div>' +
                    '<div style="padding:12px 20px 4px 20px;font-size:13px;color:#b8bcc8;line-height:1.7;background:#1e222d;border:none;border-bottom:none;">' + bodyHtml + '</div>' +
                    '<div style="display:flex;justify-content:flex-end;gap:10px;padding:16px 20px 18px 20px;background:#1e222d;border:none;border-top:none;">' +
                        '<button id="appConfirmCancel" style="padding:8px 20px;border-radius:8px;border:1px solid rgba(255,255,255,.15);background:transparent;color:#c8ccd8;font-size:13px;cursor:pointer;' + (cancelText ? '' : 'display:none;') + '">' + (cancelText || '取消') + '</button>' +
                        '<button id="appConfirmOk" style="padding:8px 20px;border-radius:8px;border:none;background:#e5484d;color:#fff;font-size:13px;font-weight:bold;cursor:pointer;">' + confirmText + '</button>' +
                    '</div>' +
                '</div>';

            document.body.appendChild(overlay);

            var done = false;
            function close(result) {
                if (done) return;
                done = true;
                document.removeEventListener('keydown', onKey);
                if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
                resolve(result);
            }
            function onKey(e) { if (e.key === 'Escape') close(false); }
            document.addEventListener('keydown', onKey);
            overlay.addEventListener('click', function(e) { if (e.target === overlay) close(false); });
            overlay.querySelector('#appConfirmCancel').addEventListener('click', function() { close(false); });
            overlay.querySelector('#appConfirmOk').addEventListener('click', function() { close(true); });
        });
    },

    // 恢复快照：必须先经过二次确认弹窗，未确认绝不下发恢复请求
    restoreBackup: function(filename) {
        var self = this;
        this._confirmDialog({
            title: '确定要从此快照恢复吗？',
            icon: '♻️',
            confirmText: '确认恢复',
            html:
                '<div style="background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.1);border-radius:8px;padding:8px 12px;margin-bottom:10px;">' +
                    '<div style="font-size:11px;color:#8b90a0;">快照文件</div>' +
                    '<div style="font-size:12px;color:#e8eaf0;font-family:monospace;word-break:break-all;">' + _esc(filename) + '</div>' +
                '</div>' +
                '<div style="color:#ffb84d;">⚠️ 注意：</div>' +
                '<ul style="margin:6px 0 0 18px;padding:0;color:#c8ccd8;">' +
                    '<li>项目<b>所有代码和数据库</b>将被替换为快照内容</li>' +
                    '<li>恢复前会自动创建当前状态的快照（可反悔）</li>' +
                    '<li>恢复完成后需要刷新页面</li>' +
                '</ul>'
        }).then(function(ok) {
            if (!ok) return;
            self._doRestoreBackup(filename);
        });
    },

    _doRestoreBackup: function(filename, force) {
        var self = this;
        var content = document.getElementById('backupContent');
        content.innerHTML = '<div style="text-align:center;padding:60px 20px;color:var(--text2);">' +
            '<div style="font-size:36px;margin-bottom:16px;">♻️</div>' +
            '<div style="font-size:14px;">正在从快照恢复项目...</div>' +
            '<div style="font-size:12px;margin-top:8px;opacity:0.6;">' + _esc(filename) + '</div>' +
            '<div class="backup-progress-bar" style="margin-top:16px;width:200px;margin-left:auto;margin-right:auto;"><div class="backup-progress-fill"></div></div>' +
            '<div style="font-size:11px;margin-top:8px;color:#ffc107;">⚠️ 请勿关闭页面，恢复后需刷新</div>' +
            '</div>';

        // 【P1 恢复保护】后端要求 force=yes 二次确认：首次不带 force，收到 need_force 后弹确认框带 force=yes 重发
        this._apiPost('/api/backup/restore', { filename: filename, force: (force === true) ? 'yes' : '' }).then(function(res) {
            if (res.ok) {
                content.innerHTML = '<div style="text-align:center;padding:40px 20px;">' +
                    '<div style="font-size:48px;margin-bottom:16px;">✅</div>' +
                    '<div style="font-size:16px;color:#28a745;font-weight:bold;">恢复成功！</div>' +
                    '<div style="font-size:12px;margin-top:8px;color:var(--text2);">' + _esc(res.message || '') + '</div>' +
                    (res.pre_restore_backup ? '<div style="font-size:11px;margin-top:4px;color:var(--text2);">恢复前快照: ' + _esc(res.pre_restore_backup) + '</div>' : '') +
                    '<button class="btn" style="margin-top:20px;" onclick="location.reload()">🔄 刷新页面</button>' +
                    '</div>';
            } else if (res.need_force) {
                // 后端判定恢复会覆盖运行中的程序/数据库，需前端二次确认（文案用后端返回的提示）
                self.renderBackupList();
                self._confirmDialog({
                    title: '恢复风险二次确认',
                    icon: '♻️',
                    confirmText: '已了解风险，强制恢复',
                    html: '<div style="color:#ffb84d;line-height:1.7;">' + _esc(res.error || '恢复会覆盖运行中的程序与数据库文件，确认继续吗？') + '</div>'
                }).then(function(ok) {
                    if (ok) {
                        self._doRestoreBackup(filename, true);
                    } else {
                        self._toast('已取消恢复', 'ok');
                    }
                });
            } else {
                self._toast('❌ 恢复失败: ' + (res.error || '未知错误'), 'err');
                self.renderBackupList();
            }
        }).catch(function(err) {
            self._toast('❌ 恢复失败: ' + err.message, 'err');
            self.renderBackupList();
        });
    },

    // 删除快照：同样必须经过确认弹窗（不可撤销操作）
    deleteBackup: function(filename) {
        var self = this;
        this._confirmDialog({
            title: '确定要删除此快照吗？',
            icon: '🗑️',
            confirmText: '确认删除',
            html:
                '<div style="background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.1);border-radius:8px;padding:8px 12px;margin-bottom:10px;">' +
                    '<div style="font-size:11px;color:#8b90a0;">快照文件</div>' +
                    '<div style="font-size:12px;color:#e8eaf0;font-family:monospace;word-break:break-all;">' + _esc(filename) + '</div>' +
                '</div>' +
                '<div style="color:#ff8a8a;">⚠️ 此操作不可撤销，删除后无法找回。</div>'
        }).then(function(ok) {
            if (!ok) return;
            self._doDeleteBackup(filename);
        });
    },

    _doDeleteBackup: function(filename) {
        var self = this;
        this._apiDelete('/api/backup/delete/' + encodeURIComponent(filename)).then(function(res) {
            if (res.ok) {
                self._toast('✅ 已删除: ' + filename, 'ok');
                self.renderBackupList();
            } else {
                self._toast('❌ 删除失败: ' + (res.error || '未知错误'), 'err');
            }
        }).catch(function(err) {
            self._toast('❌ 删除失败: ' + err.message, 'err');
        });
    },

    // ===== 辅助函数 =====
    _formatSize: function(bytes) {
        if (bytes === 0) return '0 B';
        var units = ['B', 'KB', 'MB', 'GB'];
        var i = Math.floor(Math.log(bytes) / Math.log(1024));
        return (bytes / Math.pow(1024, i)).toFixed(1) + ' ' + units[i];
    },

    // 解析响应：若服务器返回 HTML（错误页/代理页）而非 JSON，给出明确错误而非 "Unexpected token '<'"
    _parseJsonSafe: function(res) {
        var ct = (res.headers && res.headers.get && res.headers.get('content-type')) || '';
        return res.text().then(function(text) {
            try {
                return JSON.parse(text);
            } catch (e) {
                var snippet = String(text || '').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim().slice(0, 80);
                throw new Error('服务器返回非 JSON 响应 (HTTP ' + res.status + (snippet ? ': ' + snippet : '') + ')');
            }
        });
    },

    _apiGet: function(url) {
        return fetch(url).then(this._parseJsonSafe);
    },

    _apiPost: function(url, data) {
        return fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(data)
        }).then(this._parseJsonSafe);
    },

    _apiDelete: function(url) {
        return fetch(url, { method: 'DELETE' }).then(this._parseJsonSafe);
    },

    // ===== 备份面板初始化 =====
    setupBackupPanel: function() {
        // 在设置面板中添加备份管理按钮
        // 通过监听设置面板打开时动态添加
    }
});
;

/* ==== app-undo.js ==== */

/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

// ========== app-undo.js - 左上角画布菜单（保存/打开工作区 JSON + 撤销/重做） ==========
// 设计：按钮位于朱峰智能体 logo 右侧 30px，保存/打开收进下拉菜单。
// 后端：/api/workspace/save、/api/workspace/list、/api/workspace/load（JSON 文件存于 private/workspace/）。
(function () {
    'use strict';

    // ===== 撤销/重做历史栈 =====
    var undoStack = [];
    var redoStack = [];
    var MAX_HISTORY = 20;
    var _undoing = false; // 撤销/重做执行期间禁止再记录，防循环

    var CanvasMenu = {
        // ===== 初始化：注入左上角按钮 + 快捷键 =====
        init: function () {
            var self = this;
            // 等待 topbar 出现（bootScreen 之后）
            function tryInject(attempts) {
                var title = document.querySelector('.topbar-title');
                if (!title) {
                    if (attempts > 40) return;
                    setTimeout(function () { tryInject(attempts + 1); }, 250);
                    return;
                }
                self._injectBtn(title);
            }
            tryInject(0);

            // 快捷键：Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y
            document.addEventListener('keydown', function (e) {
                if (!(e.ctrlKey || e.metaKey)) return;
                var k = (e.key || '').toLowerCase();
                var inInput = /INPUT|TEXTAREA/.test((document.activeElement || {}).tagName || '') ||
                    ((document.activeElement || {}).isContentEditable === true);
                if (inInput) return;
                if (k === 'z' && !e.shiftKey) { e.preventDefault(); self.undo(); }
                else if ((k === 'z' && e.shiftKey) || k === 'y') { e.preventDefault(); self.redo(); }
                else if (k === 's') { e.preventDefault(); self.saveWorkspace(self._lastWsName); }
            });

            // 点击其他区域关闭菜单
            document.addEventListener('mousedown', function (e) {
                var menu = document.getElementById('canvasMenuDropdown');
                var btn = document.getElementById('canvasMenuBtn');
                if (menu && menu.style.display === 'block' &&
                    !menu.contains(e.target) && !(btn && btn.contains(e.target))) {
                    menu.style.display = 'none';
                }
            });
        },

        _injectBtn: function (titleEl) {
            var self = this;
            var btn = document.createElement('button');
            btn.id = 'canvasMenuBtn';
            btn.className = 'topbar-icon';
            btn.title = '画布：保存 / 打开 / 撤销 / 重做';
            // 白线清淡型文件夹图标（与右上角专注/设置线条风格一致：stroke=currentColor）
            btn.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" style="display:block;margin:auto"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
            // 整个标题（logo + 文字）右侧 30px
            btn.style.marginLeft = '30px';
            btn.addEventListener('click', function (e) {
                e.stopPropagation();
                self.toggleMenu();
            });
            titleEl.appendChild(btn);

            /* 【2026-11-10 用户需求】文件菜单右侧「+」新建对话按钮已移除，
               迁移到底部 Dock（zf-app-dock.js 注册 id:'new-chat'），行为不变。 */

            // 下拉菜单容器
            var menu = document.createElement('div');
            menu.id = 'canvasMenuDropdown';
            menu.style.cssText = 'display:none;position:fixed;top:0;left:0;z-index:10000;min-width:250px;' +
                'background:var(--bg-card,#1e1e1e);border:1px solid var(--border,#333);border-radius:12px;' +
                'box-shadow:0 12px 40px rgba(0,0,0,0.5),0 0 0 1px rgba(255,255,255,0.04);' +
                'padding:8px;font-size:13px;color:var(--text,#eee);backdrop-filter:blur(10px);overflow:hidden;';
            document.body.appendChild(menu);

            // 【2026-09-18 调整】提速按钮（⚡ 页面健康提速）不再放顶栏独立按钮，
            // 收进本文件菜单，插在「一键重启后台」上面（见 renderMenu）。
        },

        toggleMenu: function () {
            var menu = document.getElementById('canvasMenuDropdown');
            if (!menu) return;
            if (menu.style.display === 'block') { menu.style.display = 'none'; return; }
            this.renderMenu();
            var btn = document.getElementById('canvasMenuBtn');
            var r = btn.getBoundingClientRect();
            menu.style.top = (r.bottom + 6) + 'px';
            menu.style.left = r.left + 'px';
            menu.style.display = 'block';
        },

        // ===== 线性 SVG 图标集（stroke=currentColor，与顶栏文件夹图标同风格） =====
        _icons: {
            '新建': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/><path d="M12 12v6M9 15h6"/></svg>',
            '保存': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/></svg>',
            '打开': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v1H6.2a2 2 0 0 0-1.94 1.5L3 17z"/><path d="M3 17l1.26-5.5A2 2 0 0 1 6.2 10h13.4a1 1 0 0 1 .97 1.24L19 17z"/></svg>',
            '撤销': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 0 12h-3"/></svg>',
            '重做': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M15 14l5-5-5-5"/><path d="M20 9H10a6 6 0 0 0 0 12h3"/></svg>',
            '快照': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>',
            '备份': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"/><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"/></svg>',
            '重启': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>',
            '监控': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/><path d="M7 9l2.5 2.5L12 8"/></svg>',
            '退出': '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="M16 17l5-5-5-5"/><path d="M21 12H9"/></svg>'
        },
        _iconSvg: function (key) {
            // 支持包含匹配：「创建快照」含「快照」即可命中，避免精确匹配导致长名菜单项无图标
            var s = this._icons[key] ||
                (function () {
                    for (var k in this._icons) { if (key.indexOf(k) !== -1) return this._icons[k]; }
                    return '';
                }).call(this);
            if (!s) return '';
            return '<span style="display:inline-flex;width:16px;height:16px;align-items:center;justify-content:center;flex:none;color:var(--text2,#9aa)">' + s + '</span>';
        },

        _item: function (label, hint, onclick, disabled) {
            var d = document.createElement('div');
            d.style.cssText = 'display:flex;align-items:center;gap:10px;' +
                'padding:7px 12px;border-radius:6px;cursor:' + (disabled ? 'default' : 'pointer') + ';' +
                (disabled ? 'opacity:0.4;' : '');
            var iconKey = String(label).replace(/^[^\u4e00-\u9fa5A-Za-z]+/, '').trim();
            d.innerHTML = this._iconSvg(iconKey) +
                '<span style="flex:1;">' + label + '</span>' +
                '<span style="font-size:11px;color:var(--text2,#888);">' + hint + '</span>';
            if (!disabled) {
                d.addEventListener('mouseenter', function () { d.style.background = 'var(--bg,#2a2a2a)'; });
                d.addEventListener('mouseleave', function () { d.style.background = ''; });
                d.addEventListener('click', function () {
                    document.getElementById('canvasMenuDropdown').style.display = 'none';
                    onclick();
                });
            }
            return d;
        },

        _sep: function () {
            var s = document.createElement('div');
            s.style.cssText = 'height:1px;background:var(--border,#333);margin:5px 8px;';
            return s;
        },

        renderMenu: function () {
            var self = this;
            var menu = document.getElementById('canvasMenuDropdown');
            if (!menu) return;
            menu.innerHTML = '';

            menu.appendChild(this._item('新建', '清空画布', function () { self.newWorkspace(); }, false));
            menu.appendChild(this._item('保存', 'Ctrl+S', function () { self.saveWorkspace(); }, false));
            menu.appendChild(this._item('打开', '', function () { self.showWorkspaceList(); }, false));

            menu.appendChild(this._sep());
            menu.appendChild(this._item('撤销', 'Ctrl+Z', function () { self.undo(); }, undoStack.length === 0));
            menu.appendChild(this._item('重做', 'Ctrl+Y', function () { self.redo(); }, redoStack.length === 0));

            menu.appendChild(this._sep());
            // 版本备份（快照）
            menu.appendChild(this._item('创建快照', '保存当前状态', function () {
                if (typeof App.createBackup === 'function') { App.createBackup(); }
            }, false));
            menu.appendChild(this._item('备份管理', '', function () {
                if (typeof App.showBackupPanel === 'function') { App.showBackupPanel(); }
            }, false));

            // 一键重启后台（原右下角悬浮按钮，收进文件菜单）
            // 走 /api/revive 安全重启：重启前自动等待 AI 半成品代码恢复可加载，
            // 绝不带病启动；旧进程精确结束，不误杀训练任务等其他 Python 程序。
            // 【体验重做】不再用全屏黑暗遮罩（用户反馈像"整个页面关掉又弹新节目"），
            // 改为右下角轻量 toast：界面全程可见可操作，当前对话原样保留。
            menu.appendChild(this._item('一键重启后台', '无感重启：先停发送中对话，后台恢复后自动提示', function () {
                if (window.__reviving) return;
                window.__reviving = true;
                // 【2026 修复】重启前先把所有「发送中」的对话干净停止（与手动点停止同款）：
                // 根因：对话发送中时旧进程被 DB 长事务占锁，优雅关停卡 15~30 秒，
                // 重启耗时 14s+ 远超原 10 秒 toast，用户看起来像"点了没反应/失败"。
                try {
                    // 【修复】App 上真实属性是 chatBoxes（chatList 从未定义），改为遍历 App.chatBoxes
                    if (window.App && App.chatBoxes) {
                        App.chatBoxes.forEach(function (c) {
                            if (c && (c.isSending || c.abortController)) {
                                try { App.stopSending(c); } catch (e) {}
                            }
                        });
                    }
                } catch (e) {}
                var bar = document.createElement('div');
                bar.style.cssText = 'position:fixed;top:14px;right:14px;z-index:99999;' +
                    'background:var(--bg1,#1e1e1e);border:1px solid var(--border,#3a3a3a);border-radius:10px;' +
                    'padding:12px 16px;min-width:220px;box-shadow:0 6px 24px rgba(0,0,0,.45);font-size:13px;' +
                    'color:var(--text,#eee);';
                var text = document.createElement('div');
                text.textContent = '🔄 正在重启后台（已停止发送中对话）…';
                bar.appendChild(text);
                document.body.appendChild(bar);
                var removed = false;
                function removeBar() {
                    if (removed) return;
                    removed = true;
                    clearInterval(timer);
                    if (bar.parentNode) bar.parentNode.removeChild(bar);
                    window.__reviving = false;
                }
                var t0 = Date.now();
                // 【2026 修复】轮询 /api/health，后台恢复后立即给出成功提示并消失；
                // 上限 30 秒兜底移除（实测重启约 14 秒，原 10 秒 toast 必然"看起来失败"）。
                var timer = setInterval(function () {
                    var elapsed = Math.floor((Date.now() - t0) / 1000);
                    if (elapsed > 30) { removeBar(); return; }
                    try {
                        fetch('/api/health', { cache: 'no-store' }).then(function (r) {
                            if (r && r.ok) {
                                // 【无感重启】后台恢复后只给提示，绝不刷新前台页面：
                                // 与右下角托盘右键重启一致——仅后台 server.py 换新进程，
                                // 当前界面/对话原样保留，用户可立即继续使用。
                                text.textContent = '✅ 后台已恢复（耗时 ' + elapsed + ' 秒），界面保持不动，对话可继续使用';
                                setTimeout(removeBar, 4000);
                                clearInterval(timer);
                            } else {
                                text.textContent = '🔄 正在重启后台（' + elapsed + ' 秒）…';
                            }
                        }).catch(function () {
                            text.textContent = '🔄 正在重启后台（' + elapsed + ' 秒）…';
                        });
                    } catch (e) {
                        text.textContent = '🔄 正在重启后台（' + elapsed + ' 秒）…';
                    }
                }, 1500);
                try { fetch('/api/revive', { method: 'POST' }).catch(function () {}); } catch (e) {}
            }, false));

            // 后台任务监控（原右下角悬浮 ⚙ 按钮，收进文件菜单——属高级功能不占常驻入口）
            // 打开自包含抽屉面板：排队/运行/审核/完成/失败一览 + 新建后台任务。
            var jobsItem = this._item('后台任务监控', '查看/新建无人值守后台任务', function () {
                menu.style.display = 'none';
                if (window.JobsPanel && typeof window.JobsPanel.toggle === 'function') {
                    window.JobsPanel.toggle(true);
                } else if (window.App && window.App._toast) {
                    App._toast('后台任务面板尚未就绪，请稍后再试', 'warn');
                }
            }, false);
            menu.appendChild(jobsItem);
            // 【角标】菜单构建后异步拉任务数，活动任务(排队/运行/待审核)>0 时在菜单项尾部显示
            try {
                fetch('/api/jobs', { credentials: 'same-origin' }).then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
                    var jobs = (d && d.jobs) || [];
                    var act = jobs.filter(function (j) {
                        return ['queued', 'running', 'await_review'].indexOf(j.status) >= 0;
                    }).length;
                    if (act > 0) {
                        var b = document.createElement('span');
                        b.textContent = ' ' + act;
                        b.style.cssText = 'background:#8a6d2b;color:#fff;border-radius:8px;padding:0 7px;font-size:10px;margin-left:auto;';
                        jobsItem.style.display = 'flex';
                        jobsItem.style.alignItems = 'center';
                        jobsItem.appendChild(b);
                    }
                }).catch(function () {});
            } catch (e) {}

            menu.appendChild(this._sep());
            var status = document.createElement('div');
            status.style.cssText = 'padding:4px 12px;font-size:11px;color:var(--text2,#888);';
            status.textContent = '可撤销 ' + undoStack.length + ' 步';
            menu.appendChild(status);

            // 底部：退出（重启统一走「🔄 一键重启后台」，避免两套重启逻辑冲突）
            menu.appendChild(this._sep());
            var sysRow = document.createElement('div');
            sysRow.style.cssText = 'display:flex;gap:6px;padding:2px 6px 4px;';
            var btnQuit = document.createElement('div');
            btnQuit.style.cssText = 'flex:1;display:flex;align-items:center;justify-content:center;gap:8px;padding:7px 0;border-radius:6px;cursor:pointer;background:var(--bg2,#2a2a2a);font-size:12px;color:var(--red,#ef5350);';
            btnQuit.innerHTML = this._iconSvg('退出').replace('var(--text2,#9aa)', 'var(--red,#ef5350)') + '<span>退出系统</span>';
            btnQuit.addEventListener('click', function () { menu.style.display = 'none'; self.quitApp(); });
            sysRow.appendChild(btnQuit);
            menu.appendChild(sysRow);
        },

        // ===== 新建：清空当前画布（先自动保存一份，再清空所有节点/消息/项目） =====
        newWorkspace: function () {
            var self = this;
            if (typeof App === 'undefined' || typeof DB === 'undefined') return;
            var doNew = function () {
                App._toast('⏳ 正在新建画布...', 'info');
                // 先自动保存当前画布，防止误删
                var backup = self._collectState().then(function (state) {
                    var name = 'workspace_auto_' + new Date().toISOString().slice(0, 19).replace(/[-T:]/g, '');
                    return App._apiPost('/api/workspace/save', { name: name, data: state });
                }).catch(function () {});
                var nodes = (Store.data && Store.data.chatBoxes) ? Store.data.chatBoxes.slice() : [];
                var jobs = [];
                nodes.forEach(function (b) {
                    jobs.push(DB.deleteNode(b.id));
                    if (b.id) jobs.push(DB.clearChatHistory(b.id));
                });
                jobs.push(DB.saveCanvasView(0, 0, 1));
                Promise.all(jobs.map(function (p) { return p.catch(function () {}); })).then(function () {
                    return backup;
                }).then(function () {
                    self.clearHistory();
                    App._toast('✅ 已新建画布（原画布已自动保存），即将刷新...', 'ok');
                    setTimeout(function () { location.reload(); }, 900);
                });
            };
            var confirmFix = function (opts, fallbackMsg, doAction) {
                if (App._confirmDialog) {
                    // _confirmDialog 返回 Promise（resolve(true)=确认 / resolve(false)=取消）
                    App._confirmDialog(opts).then(function (ok) {
                        if (ok) doAction();
                    });
                } else if (_dlgConfirmSync(fallbackMsg)) doAction();
            };
            confirmFix({
                title: '新建画布',
                icon: '✨',
                confirmText: '新建并清空',
                html: '<b style="color:var(--red,#ef5350)">此操作将清空当前画布的全部节点与消息！</b><br>' +
                      '<span style="font-size:12px;color:var(--text2,#888)">为防误删，清空前会自动把当前画布保存一份到「打开历史」，可随时找回。</span><br>' +
                      '<span style="font-size:12px;color:var(--text2,#888)">确定要继续吗？</span>'
            }, '将清空当前画布（会自动保存一份），确定？', doNew);
        },

        // ===== 重启服务（已废弃：统一走「🔄 一键重启后台」App._doRestart，避免两套重启逻辑冲突） =====

        // ===== 退出服务 =====
        quitApp: function () {
            if (typeof App === 'undefined' || !App._apiPost) return;
            var doQuit = function () {
                App._apiPost('/api/app/quit', {}).then(function () {
                    document.body.innerHTML = '<div style="display:flex;align-items:center;justify-content:center;height:100vh;color:#eee;font-size:16px;background:#111;">服务已退出，可关闭此页面。</div>';
                }).catch(function (err) {
                    App._toast('❌ 退出失败: ' + err.message, 'err');
                });
            };
            doQuit(); /* 【用户令 2026-12-02「右下角图标关闭不需要弹窗确认」】退出系统不再弹确认框，直接退出 */
        },

        // ===== 收集当前画布状态（节点 + 消息 + 视口 + 项目），序列化为 JSON =====
        _collectState: function () {
            var self = this;
            return new Promise(function (resolve, reject) {
                if (typeof Store === 'undefined' || !Store.data) { reject(new Error('Store 未就绪')); return; }
                var data = Store.data;
                // 【修复】Store.data.chatBoxes 仅在 saveChatBox 后才有内容；
                // 真实运行中的对话在 App.chatBoxes，此处优先采集 App.chatBoxes（含 DOM 位置），避免保存后打开画布为空。
                var boxes = [];
                if (typeof App !== 'undefined' && Array.isArray(App.chatBoxes) && App.chatBoxes.length > 0) {
                    boxes = App.chatBoxes.map(function (c) {
                        var el = c.el;
                        return {
                            id: c.id, title: c.title || (el && el.querySelector('.title') ? el.querySelector('.title').textContent : '') || '',
                            modelId: c.modelId || '', modelIdOverride: c._modelIdOverride || c.modelIdOverride || '',
                            reasoningEffort: c._reasoningEffort || c.reasoningEffort || '', engine: c._engine || '',
                            x: el ? (parseFloat(el.style.left) || 0) : (c.x || 0),
                            y: el ? (parseFloat(el.style.top) || 0) : (c.y || 0),
                            w: el ? (el.offsetWidth || 360) : (c.w || 360),
                            h: el ? (el.offsetHeight || 480) : (c.h || 480),
                            collapsed: el ? el.classList.contains('collapsed') : !!c.collapsed,
                            z: el ? (parseInt(el.style.zIndex) || 50) : (c.z || 0),
                            toolCategory: (typeof Tools !== 'undefined' && Tools.chatCategories && Tools.chatCategories[c.id]) || c.toolCategory || null,
                            projectId: c.projectId || null, createdAt: c.createdAt || null
                        };
                    });
                } else if (data.chatBoxes && data.chatBoxes.length > 0) {
                    boxes = (data.chatBoxes || []).map(function (b) {
                        return {
                            id: b.id, title: b.title || '', modelId: b.modelId || '',
                            modelIdOverride: b.modelIdOverride || '', reasoningEffort: b.reasoningEffort || '',
                            x: b.x, y: b.y, w: b.w || 0, h: b.h || 0,
                            collapsed: !!b.collapsed, z: b.z || 0,
                            toolCategory: b.toolCategory || null,
                            projectId: b.projectId || null, createdAt: b.createdAt || null
                        };
                    });
                }
                var canvas = data.canvas || { x: 0, y: 0, scale: 1 };
                var projects = data.projects || [];
                // 附带每个节点的消息（从内存取）
                var messages = {};
                Object.keys(data.messages || {}).forEach(function (sid) {
                    messages[sid] = (data.messages[sid] || []).map(function (m) {
                        return { role: m.role, content: m.content, type: m.type || 'text', ts: m.ts || null };
                    });
                });
                // 风筝节点（图片/提示词节点）
                var kite = null;
                try {
                    // 优先走 KiteCanvas 公开 API，避免依赖内部命名空间
                    var nodesList = (window.KiteCanvas && typeof window.KiteCanvas.list === 'function')
                        ? window.KiteCanvas.list() : null;
                    if (!nodesList && window.__KiteNS && window.__KiteNS.state
                        && window.__KiteNS.state.nodes && typeof window.__KiteNS.state.nodes.forEach === 'function') {
                        nodesList = [];
                        window.__KiteNS.state.nodes.forEach(function (node) { nodesList.push(node); });
                    }
                    if (Array.isArray(nodesList) || nodesList && typeof nodesList.forEach === 'function') {
                        kite = [];
                        nodesList.forEach(function (node) {
                            kite.push({
                                id: node.id, type: node.type, x: node.x, y: node.y,
                                w: node.w || 0, h: node.h || 0,
                                ratio: node.ratio || 0, text: node.text || '', prompt: node.prompt || node.text || '',
                                src: self._mediaSrc(node)
                            });
                        });
                    }
                } catch (e) {}
                resolve({
                    app: 'zhufeng-community-agent-infinite',
                    type: 'workspace',
                    version: 1,
                    savedAt: new Date().toISOString(),
                    canvas: canvas,
                    chatBoxes: boxes,
                    messages: messages,
                    projects: projects,
                    kiteNodes: kite
                });
            });
        },

        // ===== 保存（JSON 工作区文件，存于 private/workspace/，可自定义文件名） =====
        saveWorkspace: function (customName) {
            if (typeof App === 'undefined' || !App._apiPost) return;
            var self = this;
            var doSave = function (name) {
                self._collectState().then(function (state) {
                    App._toast('⏳ 正在保存画布...', 'info');
                    // 默认名：画布_2026-08-28_1917（本地时间，比 ISO 时间戳可读）
                    function _defaultName() {
                        var d = new Date(), p = function (n) { return (n < 10 ? '0' : '') + n; };
                        return '画布_' + d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + '_' + p(d.getHours()) + p(d.getMinutes());
                    }
                    var finalName = (name || '').trim() || _defaultName();
                    return App._apiPost('/api/workspace/save', { name: finalName, data: state });
                }).then(function (res) {
                    if (res && res.ok) {
                        self._lastWsName = finalName; // 记住上次文件名，Ctrl+S 再保存时默认复用
                        App._toast('✅ 已保存: ' + (res.filename || 'workspace.json') + '（private/workspace/）', 'ok');
                    } else {
                        App._toast('❌ 保存失败: ' + ((res && res.error) || '未知错误'), 'err');
                    }
                }).catch(function (err) {
                    if (App._toast) App._toast('❌ 保存失败: ' + err.message, 'err');
                });
            };
            if (customName !== undefined) { doSave(customName); return; }
            // 弹输入框让用户命名（默认复用上次文件名，避免产生一堆时间戳文件）
            var _d = new Date(), _p = function (n) { return (n < 10 ? '0' : '') + n; };
            var def = self._lastWsName || ('画布_' + _d.getFullYear() + '-' + _p(_d.getMonth() + 1) + '-' + _p(_d.getDate()) + '_' + _p(_d.getHours()) + _p(_d.getMinutes()));
            if (window.ConfirmDialog && typeof window.ConfirmDialog.prompt === 'function') {
                window.ConfirmDialog.prompt({
                    title: '保存画布', message: '保存为 JSON 文件（存于 private/workspace/）\n留空则自动按时间命名',
                    value: def, placeholder: '文件名（如 我的项目）', okText: '保存'
                }).then(function (name) { if (name !== null && name !== undefined) doSave(name || def); });
            } else {
                var v = _dlgPromptSync('保存文件名（存于 private/workspace/，留空自动命名）:', def);
                if (v === null) return;
                doSave(v);
            }
        },

        // ===== 打开（卡片式列出已保存的 JSON 工作区文件） =====
        showWorkspaceList: function () {
            if (typeof App === 'undefined' || !App._apiGet) return;
            var self = this;
            App._apiGet('/api/workspace/list').then(function (res) {
                var files = (res && res.ok) ? (res.files || res.workspaces || []) : [];
                var menu = document.getElementById('canvasMenuDropdown');
                if (!menu) return;
                menu.innerHTML = '';
                menu.style.minWidth = '320px';
                // 修复：点击「打开」时 _item 的 click 已把菜单 display:none，这里必须重新显示并定位，否则列表永远不可见
                menu.style.display = 'block';
                var btn0 = document.getElementById('canvasMenuBtn');
                if (btn0) {
                    var r0 = btn0.getBoundingClientRect();
                    menu.style.top = (r0.bottom + 6) + 'px';
                    menu.style.left = r0.left + 'px';
                }
                var head = document.createElement('div');
                head.style.cssText = 'padding:8px 12px;font-weight:bold;display:flex;justify-content:space-between;align-items:center;gap:8px;';
                head.innerHTML = '<span>📂 选择要打开的画布</span>';
                var back = document.createElement('span');
                back.textContent = '← 返回';
                back.style.cssText = 'font-size:11px;color:var(--blue,#4fc3f7);cursor:pointer;font-weight:normal;white-space:nowrap;';
                back.addEventListener('click', function () { menu.style.minWidth = '240px'; self.renderMenu(); });
                head.appendChild(back);
                menu.appendChild(head);
                menu.appendChild(self._sep());

                if (files.length === 0) {
                    var empty = document.createElement('div');
                    empty.style.cssText = 'padding:16px 12px;color:var(--text2,#888);font-size:12px;';
                    empty.textContent = '暂无保存，先「保存」一次';
                    menu.appendChild(empty);
                    return;
                }
                files.slice(0, 20).forEach(function (f) {
                    // 卡片：左侧图标+文件名+时间大小，右侧删除
                    var card = document.createElement('div');
                    card.style.cssText = 'display:flex;align-items:center;gap:10px;padding:8px 10px;margin:3px 6px;border-radius:8px;cursor:pointer;' +
                        'background:var(--bg2,rgba(255,255,255,0.04));border:1px solid transparent;transition:background .15s,border-color .15s;';
                    card.addEventListener('mouseenter', function () { card.style.background = 'var(--bg3,rgba(255,255,255,0.08))'; card.style.borderColor = 'var(--blue,#4fc3f7)'; });
                    card.addEventListener('mouseleave', function () { card.style.background = 'var(--bg2,rgba(255,255,255,0.04))'; card.style.borderColor = 'transparent'; });
                    var main = document.createElement('div');
                    main.style.cssText = 'flex:1;min-width:0;';
                    var displayName = (f.filename || '').replace(/\.json$/i, '');
                    main.innerHTML =
                        '<div style="font-size:13px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">📄 ' + self._esqHtml(displayName) + '</div>' +
                        '<div style="font-size:11px;color:var(--text2,#888);margin-top:2px;">' + (f.display_time || '') + ' · ' + (f.size_human || '') + '</div>';
                    var del = document.createElement('div');
                    del.textContent = '🗑️';
                    del.title = '删除此历史';
                    del.style.cssText = 'cursor:pointer;padding:6px;border-radius:6px;font-size:13px;opacity:0.5;flex-shrink:0;';
                    del.addEventListener('mouseenter', function () { del.style.opacity = '1'; });
                    del.addEventListener('mouseleave', function () { del.style.opacity = '0.5'; });
                    del.addEventListener('click', function (e) {
                        e.stopPropagation();
                        var doDel = function () {
                            fetch('/api/workspace/delete?name=' + encodeURIComponent(f.filename), { method: 'DELETE' })
                                .then(function (r) { return r.json(); })
                                .then(function (res) {
                                    if (res && res.ok) { App._toast('🗑️ 已删除: ' + f.filename, 'ok'); self.showWorkspaceList(); }
                                    else App._toast('❌ 删除失败', 'err');
                                });
                        };
                        if (App._confirmDialog) {
                            App._confirmDialog({ title: '删除历史', icon: '🗑️', confirmText: '删除', html: '确定删除 <b>' + self._esqHtml(f.filename) + '</b>？<br><span style="font-size:12px;color:var(--text2)">删除后不可恢复。</span>' }).then(function (ok) { if (ok) doDel(); });
                        } else if (_dlgConfirmSync('确定删除 ' + f.filename + '？')) doDel();
                    });
                    card.appendChild(main);
                    card.appendChild(del);
                    card.addEventListener('click', function () { menu.style.display = 'none'; self.loadWorkspace(f.filename); });
                    menu.appendChild(card);
                });
                // 底部：打开文件夹（维护保存路径）
                menu.appendChild(self._sep());
                var folderRow = document.createElement('div');
                folderRow.style.cssText = 'padding:4px 12px 8px;font-size:11px;color:var(--text2,#888);display:flex;justify-content:space-between;align-items:center;gap:8px;';
                folderRow.innerHTML = '<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">📁 private/workspace/</span>';
                var openBtn = document.createElement('span');
                openBtn.textContent = '打开文件夹';
                openBtn.style.cssText = 'color:var(--blue,#4fc3f7);cursor:pointer;white-space:nowrap;flex-shrink:0;';
                openBtn.addEventListener('click', function () {
                    menu.style.display = 'none';
                    App._apiPost('/api/workspace/open-folder', { confirm: true }).then(function (r) {
                        if (r && r.ok) App._toast('📁 已打开保存文件夹', 'ok');
                        else App._toast('❌ 打开失败: ' + ((r && r.error) || ''), 'err');
                    }).catch(function () {});
                });
                folderRow.appendChild(openBtn);
                menu.appendChild(folderRow);
            }).catch(function (err) {
                if (App._toast) App._toast('❌ 列表加载失败: ' + err.message, 'err');
            });
        },

        _esqHtml: function (s) {
            return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
                .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        },

        // ===== 读取 JSON 并恢复整个画布 =====
        loadWorkspace: function (filename) {
            if (typeof App === 'undefined') return;
            var self = this;
            var doLoad = function () {
                App._toast('⏳ 正在打开画布，请稍候...', 'info');
                App._apiGet('/api/workspace/load?name=' + encodeURIComponent(filename)).then(function (res) {
                    if (res && res.ok && res.data) {
                        return self._applyState(res.data).then(function () {
                            self.clearHistory();
                            App._toast('✅ 已打开: ' + filename + '，即将刷新页面...', 'ok');
                            setTimeout(function () { location.reload(); }, 900);
                        });
                    } else {
                        App._toast('❌ 打开失败: ' + ((res && res.error) || '无效文件'), 'err');
                    }
                }).catch(function (err) {
                    App._toast('❌ 打开失败: ' + err.message, 'err');
                });
            };
            if (App._confirmDialog) {
                App._confirmDialog({
                    title: '打开画布',
                    icon: '📂',
                    confirmText: '打开',
                    html: '将用 <b style="color:var(--blue)">' + filename + '</b> <b style="color:var(--red,#ef5350)">覆盖当前画布</b>（含全部节点与消息）。<br>' +
                          '<span style="font-size:12px;color:var(--text2)">当前未保存的内容将丢失，刷新后生效。确定继续吗？</span>'
                }).then(function (ok) { if (ok) doLoad(); });
            } else if (window.confirm) {
                if (_dlgConfirmSync('将用 ' + filename + ' 覆盖当前画布，确定？')) doLoad();
            }
        },

        // ===== 把 JSON 数据写回 SQLite（后台会识别并在刷新时恢复） =====
        _applyState: function (state) {
            return new Promise(function (resolve, reject) {
                if (typeof DB === 'undefined') { reject(new Error('DB 未就绪')); return; }
                var jobs = [];
                // 【修复】先清掉画布上已不存在于存档中的旧节点，避免打开后残留旧内容
                var keepIds = {};
                (state.chatBoxes || []).forEach(function (b) { if (b.id) keepIds[b.id] = true; });
                try {
                    if (typeof Store !== 'undefined' && Store.data && Array.isArray(Store.data.chatBoxes)) {
                        Store.data.chatBoxes.forEach(function (b) {
                            if (b.id && !keepIds[b.id]) jobs.push(DB.deleteNode(b.id).catch(function () {}));
                        });
                    }
                } catch (e) {}
                // 清理画布上的风筝节点（DOM 层），刷新后按存档重建
                try {
                    var NS = window.__KiteNS;
                    if (NS && NS.state && NS.state.nodes && typeof NS.state.nodes.forEach === 'function') {
                        if (window.KiteCanvas && typeof window.KiteCanvas.clear === 'function') window.KiteCanvas.clear();
                    }
                } catch (e) {}
                // 画布视口
                if (state.canvas) {
                    jobs.push(DB.saveCanvasView(state.canvas.x || 0, state.canvas.y || 0, state.canvas.scale || 1));
                }
                // 节点
                (state.chatBoxes || []).forEach(function (b) {
                    jobs.push(DB.saveNode(b));
                });
                // 消息
                Object.keys(state.messages || {}).forEach(function (sid) {
                    (state.messages[sid] || []).forEach(function (m) {
                        jobs.push(DB.addChatMessage(sid, m.role, m.content, '', null, m.ts));
                    });
                });
                // 【修复】恢复风筝画布节点（图片/视频/提示词）：_applyState 发生在刷新前，
                // 直接建 DOM 会随刷新丢失 → 先存入 localStorage，页面加载后由启动恢复逻辑重建
                try {
                    localStorage.setItem('zf3d_workspace_kite_restore', JSON.stringify(state.kiteNodes || []));
                } catch (e) {}
                Promise.all(jobs.map(function (p) { return p.catch(function () {}); }))
                    .then(resolve, reject);
            });
        },

        // ================================================================
        // ===== 撤销/重做核心 =====
        // ================================================================
        record: function (op) {
            if (_undoing) return;
            op.ts = Date.now();
            undoStack.push(op);
            if (undoStack.length > MAX_HISTORY) undoStack.shift();
            redoStack.length = 0;
        },

        clearHistory: function () { undoStack.length = 0; redoStack.length = 0; },

        undo: function () {
            var op = undoStack.pop();
            if (!op) return;
            _undoing = true;
            try { this._apply(op, true); } catch (e) { console.warn('[CanvasMenu] undo failed:', e); }
            _undoing = false;
            redoStack.push(op);
            if (typeof App !== 'undefined' && App._toast) {
                App._toast('↩️ 已撤销: ' + (op.label || op.type), 'info');
            }
        },

        redo: function () {
            var op = redoStack.pop();
            if (!op) return;
            _undoing = true;
            try { this._apply(op, false); } catch (e) { console.warn('[CanvasMenu] redo failed:', e); }
            _undoing = false;
            undoStack.push(op);
            if (typeof App !== 'undefined' && App._toast) {
                App._toast('↪️ 已重做: ' + (op.label || op.type), 'info');
            }
        },

        // 执行或回退一条操作。undoDir=true 表示回退，false 表示重做
        _apply: function (op, undoDir) {
            var K = (typeof window.__KiteNS !== 'undefined') ? window.__KiteNS : null;
            switch (op.type) {
                case 'chat-create':
                    // 回退=关闭该框；重做=重新创建
                    if (undoDir) {
                        var chat = this._findChat(op.chatId);
                        if (chat) App.closeChatBox(chat);
                    } else {
                        this._recreateChat(op);
                    }
                    break;
                case 'chat-close':
                    // 回退=恢复该框；重做=再次关闭
                    if (undoDir) {
                        this._recreateChat(op);
                    } else {
                        var c2 = this._findChat(op.box.id);
                        if (c2) App.closeChatBox(c2);
                    }
                    break;
                case 'kite-add':
                    if (undoDir) { if (K && K.removeNode) K.removeNode(op.nodeId); }
                    else { if (K && K.addNode) K.addNode(op.data); }
                    break;
                case 'kite-remove':
                    if (undoDir) { if (K && K.addNode) K.addNode(op.data); }
                    else { if (K && K.removeNode) K.removeNode(op.data.id || op.nodeId); }
                    break;
                case 'kite-move': {
                    var node5 = (K && K.state && K.state.nodes) ? K.state.nodes.get(op.nodeId) : null;
                    if (node5) {
                        var pos5 = undoDir ? op.from : op.to;
                        node5.x = pos5.x; node5.y = pos5.y;
                        if (node5.cardEl) {
                            node5.cardEl.style.left = pos5.x + 'px';
                            node5.cardEl.style.top = pos5.y + 'px';
                        }
                        if (K.saveState) K.saveState();
                    }
                    break;
                }
                case 'chat-move':
                    var chat3 = this._findChat(op.chatId);
                    if (chat3 && chat3.el) {
                        var pos = undoDir ? op.from : op.to;
                        chat3.el.style.left = pos.x + 'px';
                        chat3.el.style.top = pos.y + 'px';
                        if (typeof Store !== 'undefined') Store.saveChatBox(chat3, true);
                    }
                    break;
                // 'viewport'（平移画布）已移除：摄像机平移不参与撤销/重做

                // ===== 随手标题：新建 / 删除 / 重命名 / 移动 =====
                case 'qn-note-add': {
                    var QN1 = window.QuickNote && QuickNote._internal;
                    if (undoDir) {
                        // 回退新建 = 删除该标题
                        if (QN1) QN1.removeNote(op.note.id);
                    } else {
                        if (QN1) {
                            var notes1 = QN1.notes();
                            if (!notes1.some(function (n) { return n.id === op.note.id; })) {
                                notes1.push(JSON.parse(JSON.stringify(op.note)));
                                QN1.render(notes1[notes1.length - 1]);
                                QN1.saveAll();
                            }
                        }
                    }
                    break;
                }
                case 'qn-note-remove': {
                    var QN2 = window.QuickNote && QuickNote._internal;
                    if (undoDir) {
                        // 回退删除 = 恢复该标题到原位置
                        if (QN2) {
                            var notes2 = QN2.notes();
                            if (!notes2.some(function (n) { return n.id === op.note.id; })) {
                                var idx2 = Math.min(op.index || notes2.length, notes2.length);
                                notes2.splice(idx2, 0, JSON.parse(JSON.stringify(op.note)));
                                QN2.render(notes2[idx2]);
                                QN2.saveAll();
                            }
                        }
                    } else {
                        if (QN2) QN2.removeNote(op.note.id);
                    }
                    break;
                }
                case 'qn-note-rename': {
                    var QN3 = window.QuickNote && QuickNote._internal;
                    if (QN3) {
                        var n3 = QN3.notes().find(function (n) { return n.id === op.id; });
                        if (n3) {
                            n3.text = undoDir ? op.from : op.to;
                            var el3 = n3._el;
                            if (el3) { var t3 = el3.querySelector('.qn-text'); if (t3) t3.textContent = n3.text; }
                            QN3.saveAll();
                        }
                    }
                    break;
                }
                case 'qn-note-move': {
                    var QN4 = window.QuickNote && QuickNote._internal;
                    if (QN4) {
                        var n4 = QN4.notes().find(function (n) { return n.id === op.id; });
                        if (n4) {
                            var pos4 = undoDir ? op.from : op.to;
                            n4.x = pos4.x; n4.y = pos4.y;
                            var el4 = n4._el;
                            if (el4) { el4.style.left = pos4.x + 'px'; el4.style.top = pos4.y + 'px'; }
                            QN4.saveAll();
                        }
                    }
                    break;
                }
            }
        },

        _findChat: function (id) {
            if (typeof App === 'undefined' || !App.chatBoxes) return null;
            return App.chatBoxes.find(function (c) { return c.id === id; }) || null;
        },

        // 从快照数据重建对话框（含历史消息）
        _recreateChat: function (op) {
            var box = op.box || {};
            var chat = App.createChatBox(box.clientX || 200, box.clientY || 200, box.modelId || null);
            if (!chat) return;
            // 恢复位置
            if (chat.el && box.x != null) {
                chat.el.style.left = box.x + 'px';
                chat.el.style.top = box.y + 'px';
            }
            if (box.title && App.updateChatTitle) App.updateChatTitle(chat.el, box.title);
            // 先复用原 ID，再按该 ID 存消息，保证内存/DB 键一致（会话连续）
            if (box.id) chat.id = box.id;
            // 恢复历史消息（内存 + DB）
            var msgs = op.messages || [];
            if (typeof Store !== 'undefined' && typeof DB !== 'undefined') {
                Store.data.messages[chat.id] = msgs.slice();
                msgs.forEach(function (m) {
                    DB.addChatMessage(chat.id, m.role, m.content, m.type || 'text').catch(function () {});
                });
            }
            // 渲染消息气泡到对话框 —— 懒渲染（撤销重建路径；模块缺失降级原逐条渲染）
            var body = (chat.el && chat.el.querySelector) ? chat.el.querySelector('.chatbox-body') : null;
            if (body && msgs.length && typeof App.renderChatTail === 'function') {
                App.renderChatTail({ el: chat.el, querySelector: function(s) { return chat.el.querySelector(s); }, id: chat.id }, chat, msgs, {
                    source: 'app-undo\u91cd\u5efa',
                    onDone: function() {
                        var fuUndo = body.querySelector('.msg.user');
                        if (fuUndo && typeof App.updateChatTitle === 'function') App.updateChatTitle(chat.el, '');
                    }
                });
            } else if (body && msgs.length && typeof App.setMsgContent === 'function') {
                msgs.forEach(function (m) {
                    if (m.type === 'typing' || m.type === 'tool_call') return;
                    var whoCls = (m.role === 'user' ? 'user' : (m.role === 'error' ? 'error' : 'ai'));
                    var div = document.createElement('div');
                    div.className = 'msg ' + whoCls + (m.type === 'final' ? ' ai-final' : '');
                    App.setMsgContent(div, m.content, whoCls);
                    body.appendChild(div);
                });
                body.scrollTop = body.scrollHeight;
                var fuUndo = body.querySelector('.msg.user');
                if (fuUndo && typeof App.updateChatTitle === 'function') App.updateChatTitle(chat.el, '');
            }
            // 恢复 chat.history（供 AI 上下文使用）
            if (chat.history) {
                msgs.forEach(function (m) {
                    if (m.role === 'user' || m.role === 'assistant' || m.role === 'system') {
                        chat.history.push({ role: m.role, content: m.content });
                    }
                });
            }
            if (box.id && typeof Store !== 'undefined') {
                Store.saveChatBox(chat, true);
            }
        }
    };

    // ===== 拦截点：Hook 注入（在 App/Store 就绪后包装原函数） =====
    function installHooks() {
        if (typeof App === 'undefined' || typeof Store === 'undefined') {
            setTimeout(installHooks, 300);
            return;
        }

        // --- 1. 对话框创建 ---
        if (typeof App.createChatBox === 'function') {
            var origCreate = App.createChatBox;
            App.createChatBox = function (clientX, clientY, modelId) {
                var chat = origCreate.apply(this, arguments);
                if (chat && !_undoing) {
                    var box = _boxSnapshot(chat);
                    CanvasMenu.record({
                        type: 'chat-create', label: '创建对话框',
                        chatId: chat.id,
                        clientX: clientX, clientY: clientY, modelId: modelId,
                        box: box, messages: []
                    });
                }
                return chat;
            };
        }

        // --- 2. 对话框关闭（记录完整数据含消息，便于撤销恢复） ---
        if (typeof App.closeChatBox === 'function') {
            var origClose = App.closeChatBox;
            App.closeChatBox = function (chat) {
                /* 【P6 关闭语义正式版】_minimizedToTitle=最小化到标题（数据仍存活），
                   不是"关闭"，不记录撤销快照，避免撤销菜单里堆满伪关闭项 */
                /* P6 timing fix: flag is set inside the original fn (guard layer),
                   patches run BEFORE it, so pre-call check is always undefined on
                   first minimize. Call chain first, then decide by flag. */
                var r = origClose.apply(this, arguments);
                if (chat && !_undoing && !chat._minimizedToTitle) {
                    var box = _boxSnapshot(chat);
                    var msgs = [];
                    if (typeof Store !== 'undefined' && Store.data && Store.data.messages[chat.id]) {
                        msgs = Store.data.messages[chat.id].map(function (m) {
                            return { role: m.role, content: m.content, type: m.type || 'text' };
                        });
                    }
                    CanvasMenu.record({
                        type: 'chat-close', label: '关闭对话框',
                        chatId: chat.id, box: box, messages: msgs
                    });
                }
                return r;
            };
        }

        // --- 3. 对话框移动（拖拽结束经 Store.saveChatBox 持久化，取位置变化） ---
        if (typeof Store.saveChatBox === 'function') {
            var origSaveBox = Store.saveChatBox;
            Store.saveChatBox = function (chat, flushNow) {
                /* 【专注模式守卫】host 进舞台的对话 inline left/top 是舞台基准(0,0)，
                   此处会把它当成"从画布坐标移到 0,0"记一条假 chat-move 撤销记录，
                   且 host 期间每次落库都重复记录 → 撤销栈污染。host 态跳过移动检测。 */
                var _zfHostedUndo = !!(chat && chat.el && chat.el.classList && chat.el.classList.contains('zf-hosted'));
                if (chat && !_undoing && !_zfHostedUndo && Store.data) {
                    var prev = null;
                    for (var i = 0; i < Store.data.chatBoxes.length; i++) {
                        if (Store.data.chatBoxes[i].id === chat.id) { prev = Store.data.chatBoxes[i]; break; }
                    }
                    var nx = chat.el ? (parseFloat(chat.el.style.left) || 0) : null;
                    var ny = chat.el ? (parseFloat(chat.el.style.top) || 0) : null;
                    if (prev && nx != null && ny != null &&
                        (Math.abs(prev.x - nx) > 2 || Math.abs(prev.y - ny) > 2)) {
                        CanvasMenu.record({
                            type: 'chat-move', label: '移动对话框',
                            chatId: chat.id,
                            from: { x: prev.x, y: prev.y },
                            to: { x: nx, y: ny }
                        });
                    }
                }
                return origSaveBox.apply(this, arguments);
            };
        }

        // --- 4. 画布视口平移：不再记录到撤销历史（平移摄像机无实际意义，避免污染撤销栈） ---

        // --- 5. 风筝节点（图片/视频/提示词）创建与删除 ---
        function hookKite() {
            var NS = window.__KiteNS;
            if (!NS || typeof NS.addNode !== 'function' || typeof NS.removeNode !== 'function') {
                setTimeout(hookKite, 300);
                return;
            }
            var origAdd = NS.addNode;
            NS.addNode = function (data) {
                var node = origAdd.apply(this, arguments);
                if (node && !_undoing) {
                    CanvasMenu.record({
                        type: 'kite-add', label: '创建节点(' + (data.type || 'image') + ')',
                        nodeId: node.id,
                        data: { type: data.type, src: data.src, text: data.text, prompt: data.prompt, x: node.x, y: node.y, ratio: data.ratio || 0 }
                    });
                }
                return node;
            };
            var origRemove = NS.removeNode;
            NS.removeNode = function (id) {
                var node = NS.state && NS.state.nodes ? NS.state.nodes.get(id) : null;
                if (node && !_undoing) {
                    CanvasMenu.record({
                        type: 'kite-remove', label: '删除节点(' + (node.type || 'image') + ')',
                        nodeId: id,
                        data: { type: node.type, src: _mediaSrc(node), text: node.text, prompt: node.text, x: node.x, y: node.y, ratio: node.ratio || 0, id: id }
                    });
                }
                return origRemove.apply(this, arguments);
            };
        }
        hookKite();

        // --- 4. 节点拖拽移动的撤销记录（对话框 & 风筝卡片通用，拖完才记一次） ---
        var _dragStart = null;
        document.addEventListener('mousedown', function (e) {
            if (e.button !== undefined && e.button !== 0) return; // 仅左键
            var el = e.target && e.target.closest ? e.target.closest('.chatbox, .kite-card') : null;
            if (!el) return;
            _dragStart = {
                el: el,
                chatId: el.classList.contains('chatbox') ? (el.getAttribute('data-chat-id') || el.id || '') : null,
                kiteId: el.classList.contains('kite-card') ? (el.getAttribute('data-node-id') || '') : null,
                x: parseFloat(el.style.left) || 0,
                y: parseFloat(el.style.top) || 0
            };
        }, true);
        document.addEventListener('mouseup', function (e) {
            if (!_dragStart) return;
            var st = _dragStart; _dragStart = null;
            var el = st.el;
            if (!el || !el.isConnected || !el.style) return; // 元素拖动中被移除/销毁，忽略
            var to = { x: parseFloat(el.style.left) || 0, y: parseFloat(el.style.top) || 0 };
            if (Math.abs(to.x - st.x) < 2 && Math.abs(to.y - st.y) < 2) return; // 点击未拖动
            CanvasMenu.record({
                type: st.chatId ? 'chat-move' : 'kite-move',
                label: (st.chatId ? '移动对话' : '移动节点'),
                chatId: st.chatId, nodeId: st.kiteId,
                from: { x: st.x, y: st.y }, to: to
            });
        }, true);
    }

    function _boxSnapshot(chat) {
        var el = chat.el;
        return {
            id: chat.id,
            x: el ? (parseFloat(el.style.left) || 0) : 0,
            y: el ? (parseFloat(el.style.top) || 0) : 0,
            clientX: el ? (el.getBoundingClientRect().left) : 200,
            clientY: el ? (el.getBoundingClientRect().top) : 200,
            title: el && el.querySelector('.title') ? el.querySelector('.title').textContent : '',
            modelId: chat.modelId || ''
        };
    }

    function _mediaSrc(node) {
        try {
            var m = node.el.querySelector('img,video');
            return m ? (m.src || '') : '';
        } catch (e) { return ''; }
    }

    // 启动
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function () { CanvasMenu.init(); installHooks(); _restoreKiteFromWorkspace(); });
    } else {
        CanvasMenu.init();
        installHooks();
        _restoreKiteFromWorkspace();
    }

    // 【修复】打开工作区时把 kiteNodes 存入 localStorage，页面刷新后在此重建画布图片/提示词节点
    function _restoreKiteFromWorkspace() {
        var raw = null;
        try { raw = localStorage.getItem('zf3d_workspace_kite_restore'); } catch (e) {}
        if (!raw) return;
        try { localStorage.removeItem('zf3d_workspace_kite_restore'); } catch (e) {}
        var nodes = [];
        try { nodes = JSON.parse(raw) || []; } catch (e) { return; }
        if (!nodes.length) return;
        // 等 KiteCanvas 就绪后重建
        var tries = 0;
        (function tryRestore() {
            var KC = window.KiteCanvas;
            if (KC && typeof KC.addNode === 'function') {
                nodes.forEach(function (k) {
                    try {
                        var type = k.type || 'image';
                        if (type === 'text') {
                            KC.addTextNode({ text: k.text || k.prompt || '', x: k.x, y: k.y });
                        } else if (k.src) {
                            var n = KC.addNode({ type: type, src: k.src, prompt: k.prompt || '', x: k.x, y: k.y, ratio: k.ratio || 0 });
                            if (n && k.w && k.h) { n.w = k.w; n.h = k.h; n.el.style.width = k.w + 'px'; n.el.style.height = k.h + 'px'; }
                        }
                        // 无 src 的占位节点（生成中遗留）跳过
                    } catch (e) {}
                });
                if (typeof App !== 'undefined' && App.updateMinimap) App.updateMinimap();
            } else if (++tries < 40) {
                setTimeout(tryRestore, 250);
            }
        })();
    }

    // 暴露到全局供调试
    window.CanvasMenu = CanvasMenu;
})();
;
