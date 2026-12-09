/* ============================================================
 * app-quick-note.js - 随手标题（画布便签标记）
 * 功能：在创建对话框中点击「随手标题」，在画布对应位置创建一个小标签；
 *      回车确认 / 双击可再编辑 / 空内容回车取消 / 悬停出 ✕ 直接删除 / 可拖动。
 * 节点挂在 canvasContent 内，随画布平移；【v9.0】大小恒定：scale(1/k) 反向补偿，
 * 摄像机拉远（i缩小整理模式）标题屏幕字号恒定清晰可读（用户令 2026-12-06）。
 * 持久化：UserSettings（localStorage + 服务器 user_settings.json），键 zf3d_quick_notes。
 * 加载顺序：放在 app-kite-links.js 之后即可（仅依赖 window.UserSettings 延迟取用）。
 * ============================================================ */
(function () {
  'use strict';

  var LS_KEY = 'zf3d_quick_notes';
  var _notes = [];        // [{id, x, y, text}]
  var _seq = 0;
  var _saveTimer = null;
  /* 【v9.1 墓碑机制·用户令 2026-12-17"关闭就是关闭"】删除的 id 写入 localStorage 墓碑（24h 过期），
   * 堵死一切复活路径：服务器 GET 回程旧值覆盖 cache 后的 _safeRestoreAll 重放、多标签页旧数据回写、
   * 撤销栈意外回放等——只要 id 在墓碑里，loadAll 直接过滤；唯一例外是撤销"恢复已删标题"的显式回放，
   * render 收到墓碑 id 时按显式恢复处理（撤销墓碑放行），"关闭就是关闭"与"撤销可救回"并存。
   * 墓碑只走 localStorage（同源多标签共享），不进 UserSettings，避免被服务器旧值反向覆盖。 */
  var TOMB_KEY = 'zf3d_quick_notes_tombstones';
  var _tombs = {};
  function loadTombs() {
    try { _tombs = JSON.parse(localStorage.getItem(TOMB_KEY) || '{}') || {}; } catch (e) { _tombs = {}; }
    var cutoff = Date.now() - 24 * 3600 * 1000, dirty = false;
    for (var k in _tombs) { if (_tombs[k] < cutoff) { delete _tombs[k]; dirty = true; } }
    if (dirty) saveTombs();
  }
  function saveTombs() { try { localStorage.setItem(TOMB_KEY, JSON.stringify(_tombs)); } catch (e) {} }
  loadTombs();

  function hostEl() {
    return document.getElementById('canvasContent') || document.body;
  }

  function loadAll() {
    try {
      var raw = (window.UserSettings && UserSettings.get(LS_KEY, null)) || localStorage.getItem(LS_KEY);
      if (typeof raw === 'string') raw = JSON.parse(raw);
      if (Array.isArray(raw)) _notes = raw.filter(function (n) { return n && typeof n.x === 'number' && typeof n.y === 'number' && !_tombs[n.id]; });
    } catch (e) { _notes = []; }
    return _notes;
  }

  function saveAll() {
    // 防抖 300ms 合并写
    if (_saveTimer) clearTimeout(_saveTimer);
    _saveTimer = setTimeout(function () { _doSave(); }, 300);
  }
  /* 【修复 2026-12-17】删除走即时写（跳过防抖窗口）：
   * 此前 removeNote 只排队 300ms 防抖写，期间若 user-settings-refreshed 触发 _safeRestoreAll 全量重放，
   * 会从旧存储把刚删的标题复活重渲染，随后防抖定时器又把"复活后"的数组写回 → 删除被回滚、
   * 且重放的新元素缺恒定大小补偿（transform）→ 表现为"点关闭后又冒出一个小号随手标题"。 */
  function _doSave() {
    _saveTimer = null;
    try {
      if (window.UserSettings) UserSettings.set(LS_KEY, _notes);
      else localStorage.setItem(LS_KEY, JSON.stringify(_notes));
    } catch (e) {}
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  // ---- 撤销/重做记录（走画布菜单 CanvasMenu 统一历史栈）----
  function recordQn(op) {
    try {
      if (window.__qnApplying) return; // 撤销/重做回放期间不再记录
      if (window.CanvasMenu && typeof CanvasMenu.record === 'function') CanvasMenu.record(op);
    } catch (e) {}
  }

  // ---- 渲染单个节点 ----
  function render(note) {
    /* 【v9.1 墓碑守卫】loadAll 已把墓碑 id 挡在重放数据之外，能带着墓碑 id 走到这里的只有
     * 撤销"恢复已删标题"的显式回放——按显式恢复处理：撤销墓碑再正常渲染（关闭就是关闭≠不许撤销救回） */
    if (_tombs[note.id]) { delete _tombs[note.id]; saveTombs(); }
    var host = hostEl();
    /* 【修复 2026-12-17】防重守卫：同一 note 已有挂载元素时直接复用（补齐恒定大小补偿后返回），
     * 消灭"重复渲染产生第二份 DOM"——第二份不带 transform 补偿，在 i缩小整理模式下就是小号标题；
     * restoreAll 重放 / 撤销回放 / create 三条路径全部受益。 */
    if (note._el && note._el.isConnected) {
      qnFollowScale();
      return note._el;
    }
    if (note._el && note._el.parentNode) note._el.remove(); // 同 ID 残留死元素先摘掉
    var el = document.createElement('div');
    el.className = 'quick-note';
    el.dataset.qnId = note.id;
    el.style.left = note.x + 'px';
    el.style.top = note.y + 'px';
    el.title = '双击编辑 · 拖动移动 · ✕ 删除';
    // 注意：恢复渲染时不做“视口左侧自动收窄”判断（getBoundingClientRect 受画布平移/缩放影响，重启后易误判导致文字看似消失），收窄只在主动拖拽时生效
    el.innerHTML =
      '<span class="qn-icon">📍</span>' +
      '<span class="qn-text">' + esc(note.text) + '</span>' +
      '<button type="button" class="qn-del" title="删除随手标题">✕</button>';

    // 删除（直接删，用户已确认不要二次确认）
    el.querySelector('.qn-del').addEventListener('click', function (e) {
      e.stopPropagation();
      remove(note.id);
    });

    // 双击进入编辑
    el.addEventListener('dblclick', function (e) {
      e.stopPropagation();
      if (e.target.closest('.qn-ball') || e.target.closest('.qn-fold')) return;
      startEdit(note.id);
    });

    // 拖动（按住标签主体拖动；按下后移动超过 3px 才算拖动，避免干扰双击）
    el.addEventListener('mousedown', function (e) {
      if (e.button !== 0) return;
      // 连线小圆球 / 折叠按钮 / 删除按钮：不触发标题拖动
      if (e.target.closest('.qn-del') || e.target.closest('.qn-ball') || e.target.closest('.qn-fold')) return;
      // 阻止冒泡，避免触发画布整体平移（拖拽的应是标签本身）
      e.stopPropagation();
      var startX = e.clientX, startY = e.clientY;
      var nx = note.x, ny = note.y;
      var moved = false;

      function onMove(ev) {
        var dx = ev.clientX - startX, dy = ev.clientY - startY;
        if (!moved && Math.abs(dx) < 3 && Math.abs(dy) < 3) return;
        moved = true;
        // 【修复"无法平移/拖不动"】拖动一开始即脱离吸附跟随循环，
        // 否则 followTick 每帧把已吸附便签按 attach.dx/dy 拉回对话框，表现为拖不动或松手弹回
        if (note.attach) note.attach = null;
        e.preventDefault();
        nx = note.x + dx / _scale(); ny = note.y + dy / _scale();
        el.style.left = nx + 'px';
        el.style.top = ny + 'px';
        // 拖到屏幕左侧时收窄（宽度不超过 40px），离开后恢复
        if (el.getBoundingClientRect().left <= 100) el.classList.add('qn-narrow');
        else el.classList.remove('qn-narrow');
  
        // 松手后仍按最终位置决定是否保持收窄
        if (el.getBoundingClientRect().left <= 100) el.classList.add('qn-narrow');
        else el.classList.remove('qn-narrow');
      }
      function onUp(ev) {
        document.removeEventListener('mousemove', onMove);
        document.removeEventListener('mouseup', onUp);
        if (moved) {
          var fx = note.x, fy = note.y;
          note.x = nx; note.y = ny;
          // 【v7.4】吸附功能已移除：随手标题拖到任意位置即停，不再吸附对话框
          applyQnState(note);
          saveAll();

          recordQn({ type: 'qn-note-move', label: '移动随手标题', id: note.id, from: { x: fx, y: fy }, to: { x: note.x, y: note.y } });
          ev.stopPropagation(); e.preventDefault();
        }
      }
      document.addEventListener('mousemove', onMove);
      document.addEventListener('mouseup', onUp);
    });

    host.appendChild(el);
    note._el = el;
    // 【v7】右键菜单已彻底移除（与对话框右键冲突）；颜色走编辑态、列表走 Shift+L
    applyQnState(note);
    /* 【v9.1】渲染完立即对齐恒定大小补偿：新建/重放元素不再裸奔 0~700ms，
     * i缩小整理模式下杜绝"先出现小号标题、兜底定时器才补 scale"的变小闪烁 */
    qnFollowScale();
    return el;
  }

  // ---- 二期：吸附跟随 + 颜色标记（读坐标、无连线）----
  var QN_COLORS = [
    { key: '',        label: '默认', bg: '' },
    { key: 'yellow',  label: '黄',   bg: '#f6c945' },
    { key: 'green',   label: '绿',   bg: '#7bc96f' },
    { key: 'blue',    label: '蓝',   bg: '#5aa9e6' },
    { key: 'pink',    label: '粉',   bg: '#f08bb4' },
    { key: 'purple',  label: '紫',   bg: '#a78bdc' }
  ];

  // 注入样式（自包含，不动外部 css）
  (function () {
    var st = document.createElement('style');
    st.id = 'qn-v2-style';
    st.textContent =
      // 【基础规则·修复】.quick-note 必须自带定位/背景/布局，否则渲染为透明裸 div：
      // 缺 position:absolute→style.left/top 失效导致"选择不到"；缺背景边框→"缺少背景"；
      // 缺子元素样式→✕删除按钮不显示导致"关闭不了"。
      '.quick-note{position:absolute;display:flex;align-items:center;gap:2px;z-index:20;padding:2px 6px;border-radius:8px;background:#fff8b0;color:#4a3a00;border:1px solid rgba(0,0,0,.18);box-shadow:0 2px 6px rgba(0,0,0,.18);font-size:13px;line-height:1.4;white-space:nowrap;cursor:grab;user-select:none;max-width:260px;transform-origin:left top;will-change:transform;}' +
      '.quick-note:active{cursor:grabbing;}' +
      '.quick-note .qn-icon{flex:0 0 auto;font-size:12px;}' +
      '.quick-note .qn-text{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:200px;}' +
      '.quick-note .qn-del{display:inline-block;margin-left:2px;border:none;background:transparent;color:inherit;cursor:pointer;font-size:12px;line-height:1;padding:0 2px;flex:0 0 auto;opacity:.55;}' +
      '.quick-note .qn-del:hover{opacity:1;}' +
      '.quick-note .qn-input{font-size:13px;border:1px solid rgba(0,0,0,.25);border-radius:4px;padding:1px 4px;width:120px;background:#fff;color:#222;outline:none;}' +
      '.quick-note.qn-narrow .qn-text{display:none;}' +
      '.quick-note.qn-narrow{padding:2px 4px;max-width:60px;}' +
      '.quick-note.qn-attached{box-shadow:0 0 0 2px rgba(90,140,255,.55),0 2px 8px rgba(0,0,0,.25);}' +
      '.qn-pin{display:none;margin:0 2px;font-size:10px;}' +
      '.quick-note.qn-attached .qn-pin{display:inline;}' +
      '.quick-note.qn-c-yellow{background:#f6c945;color:#4a3a00;}' +
      '.quick-note.qn-c-green{background:#7bc96f;color:#123008;}' +
      '.quick-note.qn-c-blue{background:#5aa9e6;color:#04263f;}' +
      '.quick-note.qn-c-pink{background:#f08bb4;color:#4a0a24;}' +
      '.quick-note.qn-c-purple{background:#a78bdc;color:#25124a;}' +
      '.quick-note.qn-flash{animation:qnFlash 1s ease 2;}' +
      /* 【v9.0】flash 动画改 filter 通道：transform 已被恒定大小补偿占用（inline scale），动画若再用 transform 会把补偿清零导致闪动时尺寸跳变 */
      '@keyframes qnFlash{0%,100%{filter:brightness(1);}50%{filter:brightness(1.6);}}' +
      // 【v7.3】水吸动画：被磁吸时像水珠一样"啪"地贴上并轻微回弹（v9.0 同改 filter 通道，不碰 transform）
      '.quick-note.qn-snap-in{animation:qnSnapIn .45s cubic-bezier(.34,1.56,.64,1);}' +
      '@keyframes qnSnapIn{0%{filter:brightness(.6);}55%{filter:brightness(1.35);}100%{filter:brightness(1);}}' +
      '#qn-list-panel{position:fixed;right:16px;top:64px;width:260px;max-height:60vh;overflow:auto;z-index:9999;' +
      'background:#fff;border:1px solid #d5d9e0;border-radius:10px;box-shadow:0 8px 28px rgba(0,0,0,.2);font-size:13px;color:#222;}' +
      '#qn-list-panel .qnlp-head{display:flex;justify-content:space-between;align-items:center;padding:8px 12px;' +
      'font-weight:600;border-bottom:1px solid #eee;position:sticky;top:0;background:#fff;}' +
      '#qn-list-panel .qnlp-item{display:flex;gap:8px;align-items:center;padding:7px 12px;cursor:pointer;}' +
      '#qn-list-panel .qnlp-item:hover{background:#eef2ff;}' +
      '#qn-list-panel .qnlp-dot{width:10px;height:10px;border-radius:50%;flex:none;background:#bbb;}' +
      '#qn-list-panel .qnlp-text{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}' +
      '#qn-list-panel .qnlp-empty{padding:14px;color:#999;text-align:center;}';
    document.head.appendChild(st);
  })();

  function qnChatEl(chatId) {
    return document.getElementById('chatbox-' + chatId) ||
      (hostEl().querySelector ? hostEl().querySelector('.chatbox[data-chat-id="' + chatId + '"]') : null);
  }

  // 对话框画布坐标（与便签同处 canvasContent 坐标系）
  function qnChatPos(chatElm) {
    return { x: chatElm.offsetLeft || 0, y: chatElm.offsetTop || 0 };
  }

  function applyQnState(note) {
    if (!note._el) return;
    QN_COLORS.forEach(function (c) { if (c.key) note._el.classList.remove('qn-c-' + c.key); });
    if (note.color) note._el.classList.add('qn-c-' + note.color);
    // 【v7.4】吸附功能已移除：清掉吸附视觉残留（高亮边框/📌），并顺带清掉历史 attach 数据
    if (note.attach) { note.attach = null; }
    note._el.classList.remove('qn-attached');
    var pin = note._el.querySelector('.qn-pin');
    if (pin && pin.parentNode) pin.parentNode.removeChild(pin);
  }

  // 【v7.4】吸附跟随/磁吸功能已整体移除：随手标题独立定位，拖到哪停哪。

  // ---- 便签列表面板 ----
  var _qnListEl = null;
  function toggleQnList(forceOpen) {
    if (_qnListEl && forceOpen) { return; }
    if (_qnListEl) { _qnListEl.remove(); _qnListEl = null; return; }
    var p = document.createElement('div');
    p.id = 'qn-list-panel';
    var head = document.createElement('div');
    head.className = 'qnlp-head';
    head.innerHTML = '<span>📋 便签列表</span>';
    var x = document.createElement('span'); x.textContent = '✕'; x.style.cursor = 'pointer';
    x.onclick = function () { toggleQnList(); };
    head.appendChild(x);
    p.appendChild(head);
    var items = _notes.slice().sort(function (a, b) { return (a.text || '').localeCompare(b.text || ''); });
    if (!items.length) {
      var em = document.createElement('div'); em.className = 'qnlp-empty'; em.textContent = '暂无随手标题'; p.appendChild(em);
    }
    items.forEach(function (n) {
      var it = document.createElement('div'); it.className = 'qnlp-item';
      var dot = document.createElement('span'); dot.className = 'qnlp-dot';
      var cd = QN_COLORS.find(function (c) { return c.key === n.color; });
      if (cd && cd.bg) dot.style.background = cd.bg;
      if (n.attach && qnChatEl(n.attach.chatId)) {} // 【v7.4】吸附高亮已移除
      var tx = document.createElement('span'); tx.className = 'qnlp-text'; tx.textContent = n.text || '(空)';
      it.appendChild(dot); it.appendChild(tx);
      it.title = '点击定位';
      it.onclick = function () {
        toggleQnList();
        if (!n._el) render(n);
        try { n._el.scrollIntoView({ behavior: 'smooth', block: 'center', inline: 'center' }); } catch (e) {}
        n._el.classList.remove('qn-flash'); void n._el.offsetWidth; n._el.classList.add('qn-flash');
        setTimeout(function () { n._el.classList.remove('qn-flash'); }, 2200);
      };
      p.appendChild(it);
    });
    document.body.appendChild(p);
    _qnListEl = p;
  }

  // 画布缩放比例（canvasContent 的 transform scale），拖动时抵消
  function _scale() {
    try {
      var t = getComputedStyle(hostEl()).transform;
      if (t && t !== 'none') {
        var m = t.match(/matrix\(([^,]+),/);
        if (m) return Math.abs(parseFloat(m[1])) || 1;
      }
    } catch (e) {}
    return 1;
  }

  /* ---- 【v9.0 恒定大小·用户令 2026-12-06】随手标题屏幕字号恒定，不随摄像机拉远变小 ----
   * 范式照抄 app-canvas-groups.js L48-69（组名 scaleComp 反向补偿，用户已验收的同类效果）：
   * 节点仍在 canvasContent 世界坐标（left/top 不动，拖动/双击定位/小地图/持久化全兼容），
   * 但给节点叠加 scale(1/k) 反向补偿：画布缩到多小（i缩小整理总览 k≈0.1），屏幕上标题恒定基准大小可读。
   * 编辑态输入框（.qn-input）在补偿内一并放大，无需 v7.8 的单独分支。
   * 补偿上限夹 10 倍，防异常 k 把标题撑爆屏幕。 */
  function qnComp() {
    var host = hostEl();
    try {
      var r = host.getBoundingClientRect();
      var k = (host.offsetWidth > 0 && r.width > 0) ? r.width / host.offsetWidth : 1;
      if (k > 0.001) return Math.min(10, Math.max(1, 1 / k));
    } catch (e) {}
    return 1;
  }
  function qnFollowScale() {
    var comp = qnComp();
    for (var i = 0; i < _notes.length; i++) {
      var el = _notes[i]._el;
      if (!el || !el.isConnected) continue;
      var t = comp > 1.01 ? 'scale(' + comp.toFixed(3) + ')' : '';
      if (el._qnS !== t) { el.style.transform = t; el._qnS = t; }
    }
    /* 【修复 2026-12-17】兜底收割：清点画布上全部 .quick-note——
     * ① 无数据对应的孤儿元素（撤销回放/竞态产生的"幽灵小标题"）直接摘除；
     * ② 有数据但缺 transform 补偿的（回放新元素）补齐。
     * 本函数每 700ms 由 setInterval 兜底调用，孤儿最多存活 0.7s，视觉上即点即消。 */
    var all = hostEl().querySelectorAll('.quick-note');
    for (var j = 0; j < all.length; j++) {
      var g = all[j];
      var id = g.dataset && g.dataset.qnId;
      var owner = id ? _notes.find(function (n) { return n.id === id; }) : null;
      if (!owner) { g.remove(); continue; }
      var tt = comp > 1.01 ? 'scale(' + comp.toFixed(3) + ')' : '';
      if (g._qnS !== tt) { g.style.transform = tt; g._qnS = tt; owner._el = g; }
    }
  }
  /* 触发源：滚轮缩放（rAF 对齐缩放帧）+ 窗口尺寸变化 + 摄像机程序化变化 + 700ms 兜底 */
  document.addEventListener('wheel', function () { requestAnimationFrame(qnFollowScale); }, { passive: true });
  window.addEventListener('resize', qnFollowScale);
  /* 进入/退出 i缩小整理总览、聚焦飞行动画等程序化缩放：app-canvas apply() 每帧派发 wb-canvas-view，即时跟随（函数内有 _qnS 缓存，重复调用零成本） */
  window.addEventListener('wb-canvas-view', qnFollowScale);
  setInterval(qnFollowScale, 700);

  /* ---- 【v7.6】画布空白处双击鼠标中键 → 在鼠标位置直接创建随手标题（无限画布 / i缩小整理模式通用） ----
   * 浏览器原生 dblclick 只对左键生效，中键双击需手动检测：400ms 内两次 button=1 且位移 <8px。
   * 与既有「中键按住=平移画布」不冲突：快速两次短按不动=双击；拖动平移位移超阈值自动取消。
   * 只在画布空白处生效（复用 App._isCanvasBlankTarget：对话框/小地图/面板/分组头/快速创建条上一律不触发）。 */
  (function () {
    var _mt = 0, _mx = 0, _my = 0;
    document.addEventListener('mousedown', function (e) {
      if (e.button !== 1) { _mt = 0; return; }
      var area = document.getElementById('canvasArea');
      if (!area || !area.contains(e.target)) { _mt = 0; return; }
      /* 拦中键默认自动滚动（双击第二按会弹出滚动图标破坏体验）；capture 先拦，事件照常传播不影响画布平移 */
      e.preventDefault();
      if (window.App && typeof App._isCanvasBlankTarget === 'function') {
        var blank = true;
        try { blank = App._isCanvasBlankTarget(e.target); } catch (err) { blank = true; }
        if (!blank) { _mt = 0; return; }
      }
      var now = Date.now();
      if (_mt && now - _mt < 400 && Math.abs(e.clientX - _mx) < 8 && Math.abs(e.clientY - _my) < 8) {
        _mt = 0;
        if (!window.QuickNote) return;
        /* 屏幕坐标 → 画布逻辑坐标：与 openDualPanels 同公式（先减 rect 再除 scale 抵消 transform，transform-origin 0 0） */
        var content = document.getElementById('canvasContent') || document.body;
        var rect = content.getBoundingClientRect();
        var scale = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
        try {
          QuickNote.create((e.clientX - rect.left) / scale, (e.clientY - rect.top) / scale, '');
          if (window.App && App._toast) App._toast('📍 已在鼠标位置创建随手标题（双击中键）', 'ok');
        } catch (err) {}
      } else {
        _mt = now; _mx = e.clientX; _my = e.clientY;
      }
    }, true);
  })();

  // ---- 编辑态：input 小输入框，回车确认，空回车取消 ----
  function startEdit(id) {
    var note = _notes.find(function (n) { return n.id === id; });
    if (!note) return;
    var el = note._el;
    if (!el || !document.body.contains(el)) el = render(note);
    el.classList.add('qn-editing');
    var textSpan = el.querySelector('.qn-text');
    var input = document.createElement('input');
    input.type = 'text';
    input.className = 'qn-input';
    input.value = note.text;
    input.placeholder = DEFAULT_QN_TEXT;
    textSpan.style.display = 'none';
    textSpan.parentNode.insertBefore(input, textSpan);
    input.focus();
    input.select();
    qnFollowScale(); /* 【v9.0】补偿即时生效：不等下一次滚轮/700ms 兜底，总览态下输入框立刻可用 */

    var _committed = false;
    function commit() {
      if (_committed || !input.isConnected) return; // 防止 remove 触发 blur 导致二次 commit 报错
      _committed = true;
      var v = input.value.trim();
      input.remove();
      textSpan.style.display = '';
      el.classList.remove('qn-editing');
      qnFollowScale(); /* 【v9.0】编辑结束立刻刷新恒定补偿 */
      if (!v) {
        // 新建时空内容回车 → 取消；已有内容时空回车 → 保留原文
        if (!note.text) remove(id);
        return;
      }
      if (v !== note.text) {
        var oldText = note.text;
        note.text = v;
        textSpan.textContent = v;
        saveAll();
        recordQn({ type: 'qn-note-rename', label: '重命名随手标题', id: id, from: oldText, to: v });
  
      }
    }
    input.addEventListener('keydown', function (e) {
      e.stopPropagation(); // 不让画布快捷键接管
      if (e.key === 'Enter') commit();
      else if (e.key === 'Escape') {
        input.value = note.text; commit(); // Esc 取消修改
      }
    });
    input.addEventListener('blur', commit);
    input.addEventListener('mousedown', function (e) { e.stopPropagation(); });
    input.addEventListener('dblclick', function (e) { e.stopPropagation(); });
  }

  // ---- 新建 ----
  var DEFAULT_QN_TEXT = '随手标题'; // 默认文字：新建时直接带出，用户可改
  function create(canvasX, canvasY, initialText) {
    var note = { id: 'qn' + Date.now() + '_' + (++_seq), x: Math.round(canvasX), y: Math.round(canvasY), text: (initialText == null ? '' : String(initialText)) || DEFAULT_QN_TEXT };
    _notes.push(note);
    render(note);
    saveAll();
    recordQn({ type: 'qn-note-add', label: '新建随手标题', note: JSON.parse(JSON.stringify(note)) });
    startEdit(note.id);
    return note;
  }

  // ---- 删除 ----
  function removeNote(id) {
    var idx = _notes.findIndex(function (n) { return n.id === id; });
    if (idx < 0) return null;
    var el = _notes[idx]._el;
    if (el && el.parentNode) el.remove();
    var snapshot = JSON.parse(JSON.stringify({ note: _notes[idx], index: idx }));
    _notes.splice(idx, 1);
    /* 【v9.1 墓碑】记录已删 id（localStorage 同源多标签共享，24h 过期），任何重放路径不得复活 */
    _tombs[id] = Date.now(); saveTombs();
    _doSave(); /* 【修复 2026-12-17】删除即时落盘，不留 300ms 竞态窗口（详见 _doSave 注释） */
    /* 【v9.1】立即推送服务器（跳过 400ms 防抖）：压掉"旧值仍在服务器、被 GET 回程/别的标签页写回"的覆盖窗口 */
    try { if (window.UserSettings && typeof UserSettings.flushNow === 'function') UserSettings.flushNow(); } catch (e) {}
    return snapshot;
  }
  function remove(id) {
    var snap = removeNote(id);
    if (snap) recordQn({ type: 'qn-note-remove', label: '删除随手标题', note: snap.note, index: snap.index });
  }

  // 【v7.1】孤儿清理防误删：仅当画布上已出现对话框（说明渲染已完成）才清理，
  // 否则延迟重试，避免启动时异步渲染未挂载把合法吸附的便签当孤儿误删
  function _cleanOrphans(attempt) {
    var hasAnyChat = !!hostEl().querySelector('.chatbox');
    if (!hasAnyChat) {
      if (attempt < 8) { setTimeout(function () { _cleanOrphans(attempt + 1); }, 1500); }
      return; // 始终未见过任何对话框：保守跳过，不删数据
    }
    var removed = false;
    for (var i = _notes.length - 1; i >= 0; i--) {
      if (false && _notes[i].attach && !qnChatEl(_notes[i].attach.chatId)) { // 【v7.4】吸附已移除，不再按吸附孤儿删便签
        try { if (_notes[i]._el && _notes[i]._el.parentNode) _notes[i]._el.remove(); } catch (e) {}
        _notes.splice(i, 1); removed = true;
      }
    }
    if (removed) saveAll();
  }

  // ---- 恢复所有已保存的标题 ----
  function restoreAll() {
    loadAll();
    _notes.forEach(render);
  }

  // ---- 导出 API ----
  window.QuickNote = {
    create: create,
    remove: remove,
    restoreAll: restoreAll,
    all: function () { return _notes.slice(); },
    // ---- 撤销/重做内部句柄（供 app-undo.js 回放）----
    _internal: {
      notes: function () { return _notes; },
      render: render,
      removeNote: removeNote,
      saveAll: saveAll
    }
  };

  qnFollowScale(); /* 启动即对齐当前画布缩放 */

  // 页面就绪后恢复（延迟等 UserSettings 服务器数据到达；并在设置刷新后重放，防止被服务器覆盖丢失）
  function _safeRestoreAll() {
    // 先把已渲染的清掉再重放，避免重复
    _notes.forEach(function (n) { if (n._el && n._el.parentNode) n._el.remove(); n._el = null; });
    restoreAll();
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { setTimeout(_safeRestoreAll, 500); });
  } else {
    setTimeout(_safeRestoreAll, 500);
  }
  // 【v7.1】启动孤儿清理：等画布渲染出对话框后才开始（防误删）
  document.addEventListener('DOMContentLoaded', function () { setTimeout(function () { _cleanOrphans(0); }, 800); });
  window.addEventListener('user-settings-refreshed', function () {
    setTimeout(_safeRestoreAll, 50);
  });
  // 二期：吸附跟随循环已随吸附功能一并移除（v7.4）
  // 快捷键：Shift+L 打开便签列表
  document.addEventListener('keydown', function (e) {
    if (e.shiftKey && (e.key === 'L' || e.key === 'l') && !e.ctrlKey && !e.altKey) {
      var t = e.target;
      if (t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.isContentEditable)) return;
      toggleQnList();
    }
  });
})();
