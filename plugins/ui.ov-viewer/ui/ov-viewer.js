/* =====================================================================
 * app-ov-viewer.js  v2 【i缩小整理模式·对话查看窗口】
 * 【用户令 2026-12-06】在 i缩小整理模式（body.zf-overview-mode）里点击某个对话框，
 *   右侧弹出「查看窗口」：显示该对话完整消息流（含思维链），底部输入框可直接发消息，
 *   与普通模式的对话框体验一致；点击查看窗口不触发画布选中/拖拽/框选。
 *
 * 【用户令 2026-12-XX v2 升级】
 *   ① 滚轮滚动消息区（总览 wheel 捕获层放行 #ovViewer，画布不再抢缩放）
 *   ② 快速向下按钮（滚上去时浮出，点击回底部；流式期间持续吸底）
 *   ③ UI 对齐普通对话框：用户右蓝/AI 左灰气泡、圆角输入框、蓝色发送按钮、
 *      细滚动条、消息宽度自适应（用户消息右对齐收窄）
 *   ④ 标题栏拖拽移动（pointer 事件，越界钳制防丢）
 *   ⑤ 三边+两角拖拽调大小（右/下/左/右下/左下，左扩需同步回写 left）
 *   ⑥ 位置/大小持久化 localStorage（zf-ovviewer-geom，下次打开不丢）
 *   ⑦ 最小化按钮：收成右下角圆形胶囊，点击恢复
 *
 * 数据与发送真源（均复用普通模式既有链路，零新增后端）：
 *   · chat 对象 = window.App.chatBoxes[] 项（{id, el, history:[{role,content,_meta...}]}）
 *   · 思维链   = history 里带 _meta 标记的条目 + content 内 .think-block/.thinking/.tool-call
 *   · 发送     = chat.history.push({role:'user',content}) → App.sendToModel(el, chat)
 *
 * 事件契约（与 app-canvas-overview.js 的捕获层接管协作）：
 *   · overview 的 wheel 捕获层开头放行 ZFOvViewer.contains(target)（v2 新增，滚轮归消息区）
 *   · overview 的 mousedown 捕获层开头放行 ZFOvViewer.contains(target)
 *   · overview 的 click 拦截层同样放行 → 输入框打字/按钮点击全部原生生效
 *   · Esc：viewer 打开时先关 viewer，再按一次才退出总览（keydown 同样放行 viewer 内焦点）
 *
 * 渲染策略：rAF 节流（400ms）全量重建消息区 + 自动滚底——简单可靠，与
 *   overview 染色定时器同量级开销，避免逐节点增量更新的一致性复杂度。
 *
 * 【用户令 2026-12-06 v5 升级】输入区对齐普通对话框完整模式（用户贴图验收标准）：
 *   ① 输入区重构为「代理容器」：.ovw-inputwrap 结构含 .pending-images-bar /
 *      .pending-pastes-bar / textarea / .send-btn，与 App 全套暂存函数的 box 约定一致；
 *      id 用 defineProperty 映射为当前会话 id（不写 DOM attribute，不产生重名节点），
 *      直接复用 App.bindPasteAndDrop / _addPendingImages / renderPendingImages /
 *      renderPendingPastes / persistChatAttachments / restoreChatAttachments 全链路——
 *      粘贴图片自动落盘暂存 + @图N 占位插入、大段文本自动转 @粘贴N 卡片、跨重启恢复，
 *      全部与普通对话框同一套实现，零重复造轮子。
 *   ② ＋按钮：图片走识图暂存（缩略条 + @图N），其他文件走 App._handleUpload 附件链路。
 *   ③ 模型按钮：点击真实对话框 .model-picker-btn 同源联动（下拉菜单/思考强度全原生），
 *      模型名实时从真实 .model-picker-name 同步。
 *   ④ 📂按钮：复用 DB.openProjectFolder 打开会话绑定的项目文件夹。
 *   ⑤ 发送：把 viewer 暂存区镜像回真实 chatbox（图片/粘贴卡片/文本）后点真实 .send-btn，
 *      完整继承普通发送的忙碌排队/插话/接力/识图链路；兜底回退旧 history.push+sendToModel。
 *
 * 【用户令 2026-12-06 v6 升级】细节属性面板全面对齐「图片对话框」（普通对话窗）样式：
 *   ① 头部：透明底 + var(--border) 分隔线（=chatbox-header 同款观感）；
 *      最小化/关闭按钮加 .hd-btn 同类（透明底、悬停淡蓝晕、关闭悬停红）——
 *      用户明确「不需要右上角更多和四球系统」→ 不引入 ⋯ 菜单与 header 内四球，工作台按钮同样不引入。
 *   ② 输入框：textarea 无边框/透明底/聚焦无样式跳变（=普通窗「输入框无论是否聚焦都不带边框」同款），
 *      排版改为「textarea 在上、工具排在下」的双排结构（=chatbox-inputwrap 同构）。
 *   ③ 按钮：＋/📂/模型▾ 全部透明底 28px 高、悬停淡蓝晕（=inputrow 第二排控件同款）；
 *      发送键 = .send-btn 同款：透明底 + 蓝色纸飞机 SVG 18px + 悬停淡显，不再是实底蓝色矩形。
 * ===================================================================== */
(function () {
  'use strict';
  if (window.ZFOvViewer) return;

  var root = null;        // viewer 容器（#ovViewer）
  var chatId = null;      // 当前查看的会话 id
  var pendingRaf = 0;     // rAF 节流句柄
  var lastSig = '';       // 上次渲染签名（条数+末条长度+状态；流式打字机增长也触发重绘）
  var userScrolledUp = false; // 用户主动向上翻过 → 停吸底 + 显示快速向下按钮

  /* ---------- 几何持久化 ---------- */
  var GEO_KEY = 'zf-ovviewer-geom';
  var GEO_DEFAULT = { left: null, top: null, w: 400, h: null, min: false };
  var lastNormal = null; /* 非 min 态几何缓存（min 胶囊态保存时沿用，防止恢复后窗口缩成胶囊尺寸） */
  function loadGeom() {
    try {
      var g = JSON.parse(localStorage.getItem(GEO_KEY) || '{}');
      var out = {};
      out.w = (parseInt(g.w, 10) > 280) ? parseInt(g.w, 10) : GEO_DEFAULT.w;
      out.h = (parseInt(g.h, 10) > 180) ? parseInt(g.h, 10) : null;
      out.left = (isFinite(parseFloat(g.left)) && g.left !== null && g.left !== '') ? parseFloat(g.left) : null;
      out.top = (isFinite(parseFloat(g.top)) && g.top !== null && g.top !== '') ? parseFloat(g.top) : null;
      out.min = !!g.min;
      return out;
    } catch (e) { return { w: 400, h: null, left: null, top: null, min: false }; }
  }
  function saveGeom() {
    if (!root) return;
    try {
      var isMin = root.classList.contains('ovw-min');
      var r = root.getBoundingClientRect();
      var cs = getComputedStyle(root);
      var geo;
      if (isMin && lastNormal) {
        /* 胶囊态：保留上次正常态几何，只更新 min 标记 */
        geo = { left: lastNormal.left, top: lastNormal.top, w: lastNormal.w, h: lastNormal.h, min: true };
      } else {
        geo = {
          left: parseFloat(cs.left) || r.left,
          top: parseFloat(cs.top) || r.top,
          w: r.width,
          h: r.height,
          min: false
        };
        lastNormal = geo;
      }
      localStorage.setItem(GEO_KEY, JSON.stringify(geo));
    } catch (e) {}
  }
  /* 恢复持久化几何（clamp 到视口内；h 未自定义时用 CSS 默认 bottom:96px 拉伸） */
  function applyGeom() {
    var g = loadGeom();
    if (g.w) root.style.width = g.w + 'px';
    if (g.h) { root.style.height = g.h + 'px'; root.style.bottom = 'auto'; }
    else { root.style.height = ''; root.style.bottom = ''; }
    if (g.left != null) {
      root.style.left = Math.min(Math.max(8, g.left), Math.max(8, window.innerWidth - 120)) + 'px';
      root.style.right = 'auto';
    }
    if (g.top != null) {
      root.style.top = Math.min(Math.max(8, g.top), Math.max(8, window.innerHeight - 80)) + 'px';
    }
    /* 【v3 修复】min 持久化只恢复"胶囊待命"语义，绝不把用户点开的查看动作恢复成隐身/胶囊：
       点击对话后必须看到正常窗口；胶囊兜底只留顶部小徽标，不至于"看似没出现"。 */
    if (g.min) root.classList.remove('ovw-min');
    root.dataset.savedMin = g.min ? '1' : '0';
  }

  /* ---------- 工具 ---------- */
  function isOverview() { return document.body.classList.contains('zf-overview-mode'); }
  function chatById(id) {
    var a = (window.App && window.App.chatBoxes) || [];
    for (var i = 0; i < a.length; i++) { if (a[i] && String(a[i].id) === String(id)) return a[i]; }
    return null;
  }
  /* 消息 title 降级链：窗头标题（与总览卡片同源）→ id */
  function titleOf(c) {
    try {
      if (c && c.el) {
        var t = c.el.querySelector('.chatbox-header .title, .chatbox-title, .title');
        if (t && String(t.textContent || '').trim()) return String(t.textContent).trim();
      }
    } catch (e) {}
    return (c && c.id != null) ? String(c.id) : '对话';
  }
  function stateOf(c) {
    if (!c) return '';
    if (c.isSending) return '回复中…';
    if (c.queue && c.queue.length > 0) return '排队中(' + c.queue.length + ')';
    if (c._taskStatus === 'fail') return '出错';
    if (c._taskStatus === 'success') return '已完成';
    return '';
  }
  /* 消息气泡宽度自适应：短消息不占满整行（canvas 测量，零 reflow） */
  var _measCanvas = null;
  function fitBubble(el, txtEl) {
    try {
      if (!_measCanvas) _measCanvas = document.createElement('canvas');
      var ctx = _measCanvas.getContext('2d');
      var fs = getComputedStyle(txtEl).fontSize || '14px';
      ctx.font = fs + ' "Segoe UI", "Microsoft YaHei", sans-serif';
      var oneLine = ctx.measureText(txtEl.textContent).width;
      var maxW = root.clientWidth * 0.92 - 24; /* 气泡 max-width 92% - padding */
      el.style.maxWidth = (Math.min(oneLine + 26, Math.max(120, maxW))) + 'px';
    } catch (e) {}
  }

  /* ---------- DOM 构建（一次性） ---------- */
  function ensureDom() {
    if (root && root.isConnected) return;
    root = document.createElement('div');
    root.id = 'ovViewer';
    /* 结构：头(标题/状态/最小化/关闭) + 消息区 + 快速向下 + 输入行 + 5 个 resize 手柄 */
    root.innerHTML =
      '<div class="ovw-head">' +
        '<span class="ovw-title">对话</span>' +
        '<span class="ovw-state"></span>' +
        '<button class="ovw-btn ovw-min hd-btn" title="最小化">—</button>' +
        '<button class="ovw-btn ovw-close hd-btn" title="关闭 (Esc)">✕</button>' +
      '</div>' +
      '<div class="ovw-body"></div>' +
      '<button class="ovw-gobtm" title="快速向下">⌄</button>' +
      /* v5：输入区 = 代理容器结构（与普通对话框 App 暂存函数的 box 约定一致）：
         .pending-images-bar / .pending-pastes-bar / textarea / .send-btn，
         App.bindPasteAndDrop 等按 box.querySelector 找这些子元素，同一套链路直接生效 */
      '<div class="ovw-inputwrap">' +
        '<div class="pending-images-bar"></div>' +
        '<div class="pending-pastes-bar"></div>' +
        '<div class="ovw-inputrow">' +
          '<textarea class="ovw-input" rows="2" placeholder="输入消息，Enter 发送（Shift+Enter 换行，可直接粘贴图片/文本）"></textarea>' +
        '</div>' +
        '<div class="ovw-tools">' +
          '<button class="ovw-plus" title="添加图片/附件">＋</button>' +
          '<button class="ovw-folder" title="打开项目文件夹">📂</button>' +
          '<button class="ovw-model" title="切换模型（同普通对话框）"><span class="ovw-model-name">模型</span><span class="ovw-model-arrow">▾</span></button>' +
          '<button class="ovw-send send-btn" title="发送 (Enter)"><svg class="send-icon" viewBox="0 0 24 24" fill="currentColor" stroke="none" width="18" height="18"><line x1="22" y1="2" x2="11" y2="13"></line><polygon points="22 2 15 22 11 13 2 9 22 2"></polygon></svg></button>' +
          '<input type="file" multiple class="ovw-file" style="display:none" />' +
        '</div>' +
      '</div>' +
      '<div class="ovw-rz ovw-rz-r" title=""></div>' +
      '<div class="ovw-rz ovw-rz-b" title=""></div>' +
      '<div class="ovw-rz ovw-rz-l" title=""></div>' +
      '<div class="ovw-rz ovw-rz-br" title=""></div>' +
      '<div class="ovw-rz ovw-rz-bl" title=""></div>';
    root.dataset.voiceBox = '1'; /* 【语音白得】voice-input.js 对 [data-voice-box] 自动注入麦克风按钮 */
    document.body.appendChild(root);

    root.querySelector('.ovw-close').addEventListener('click', function () { saveGeom(); close(); });
    root.querySelector('.ovw-min').addEventListener('click', function () { toggleMin(); });

    var sendBtn = root.querySelector('.ovw-send');
    var input = root.querySelector('.ovw-input');
    sendBtn.addEventListener('click', doSend);
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); doSend(); }
      e.stopPropagation(); /* 输入键不冒泡给总览快捷键层 */
    });

    /* 快速向下按钮 */
    var gbtm = root.querySelector('.ovw-gobtm');
    gbtm.addEventListener('click', function () {
      userScrolledUp = false;
      var body = root.querySelector('.ovw-body');
      body.scrollTop = body.scrollHeight;
      updateGobtm();
    });

    /* 消息区滚动 → 维护吸底/快速向下状态 */
    var body = root.querySelector('.ovw-body');
    body.addEventListener('scroll', function () {
      var nearBtm = body.scrollHeight - body.scrollTop - body.clientHeight < 60;
      if (nearBtm) userScrolledUp = false;
      else if (body.scrollTop < body.scrollHeight - body.clientHeight - 60) userScrolledUp = true;
      updateGobtm();
    });

    /* ---------- 工具行：加号(附件)/模型/文件夹 + 粘贴图片 ---------- */
    bindTools();

    bindDrag();
    bindResize();
    applyGeom();
  }

  /* ---------- v5 代理容器：与普通对话框同一套暂存链路 ---------- */
  /* proxyBox 是 viewer 输入区的「影子 box」：id 动态映射为当前会话 id，
     内含 .pending-images-bar/.pending-pastes-bar/textarea，App 的暂存函数
     （_addPendingImages/renderPendingImages/renderPendingPastes/persist/restore/
     bindPasteAndDrop）全部按 box.id 存取、按 box.querySelector 找子元素
     → 一套代码两端通用。id 不写 DOM attribute，避免与真实对话框节点重名。 */
  var _proxyBox = null;
  var _lastBarSig = '';
  function ensureProxyBox() {
    var wrap = root.querySelector('.ovw-inputwrap');
    if (!wrap) return null;
    if (_proxyBox && _proxyBox.isConnected) return _proxyBox;
    _proxyBox = wrap;
    var cid = null;
    try {
      Object.defineProperty(_proxyBox, 'id', {
        get: function () { return cid; },
        set: function (v) { cid = v; },
        configurable: true
      });
    } catch (e) { _proxyBox = null; return null; }
    return _proxyBox;
  }
  /* 会话切换/暂存变化 → 同步 id + 绑粘贴 + 重绘暂存条（bindPasteAndDrop 自带跨重启恢复） */
  function syncProxyBox() {
    var pb = ensureProxyBox();
    var c = chatById(chatId);
    if (!pb || !c) return;
    pb.id = c.id;
    _lastBarSig = ''; /* 强制下轮 render 重绘暂存条 */
    try { if (window.App && typeof App.bindPasteAndDrop === 'function') App.bindPasteAndDrop(pb); } catch (e) {}
    try {
      if (window.App && typeof App.renderPendingImages === 'function') App.renderPendingImages(pb);
      if (window.App && typeof App.renderPendingPastes === 'function') App.renderPendingPastes(pb);
    } catch (e2) {}
  }

  /* 【v5 工具行】加号=选文件→App 现有上传链路（识图暂存条@图N/附件）；模型=点真实对话框
     .model-picker-btn 同源联动；文件夹=DB.openProjectFolder；粘贴=App.bindPasteAndDrop 全链路 */
  function bindTools() {
    var plusBtn = root.querySelector('.ovw-plus');
    var modelBtn = root.querySelector('.ovw-model');
    var modelName = root.querySelector('.ovw-model-name');
    var folderBtn = root.querySelector('.ovw-folder');
    var fileInput = root.querySelector('.ovw-file');

    /* 加号 → 隐藏 file input → 普通对话框同链路：图片进识图暂存条（@图N），其他进附件 */
    plusBtn.addEventListener('click', function () { fileInput.value = ''; fileInput.click(); });
    fileInput.addEventListener('change', function () {
      var files = Array.prototype.slice.call(fileInput.files || []);
      if (!files.length) return;
      var c = chatById(chatId);
      var pb = ensureProxyBox();
      if (!c || !pb) { if (window.Toast) Toast.show('会话不存在'); return; }
      var imgs = [], others = [];
      files.forEach(function (f) {
        if (/^image\//.test(f.type || '') || /\.(png|jpe?g|webp|gif)$/i.test(f.name || '')) imgs.push(f);
        else others.push(f);
      });
      try {
        pb.id = c.id; /* 图片暂存按 box.id 分键，@图N 占位插 viewer 输入框 */
        if (imgs.length && window.App && typeof App._addPendingImages === 'function') {
          App._addPendingImages(pb, imgs); /* 读取完成后自动重绘缩略条 + 光标处插 @图N */
        }
        if (others.length && window.App && typeof App._handleUpload === 'function') {
          App._handleUpload(c.el, c, others, false); /* 非图片附件走真实对话框链路（挂消息流） */
        }
        if (!imgs.length && !others.length && window.Toast) Toast.show('浏览器不支持文件附加');
      } catch (e) { if (window.Toast) Toast.show('附件失败：' + e.message); }
    });

    /* 模型 chip → 点真实对话框 .model-picker-btn（下拉/搜索/思考强度全原生），viewer 实时镜像模型名 */
    modelBtn.addEventListener('click', function () {
      var c = chatById(chatId);
      var real = c && c.el ? c.el.querySelector('.model-picker-btn') : null;
      if (real) { real.click(); return; }
      /* 兜底：旧结构对话框没有 model-picker-btn 时按类名模糊找 */
      var fallback = c && c.el ? (c.el.querySelector('[class*="model-picker"]') || c.el.querySelector('[class*="model"]')) : null;
      if (fallback) { fallback.click(); return; }
      if (window.Toast) Toast.show('该会话未找到模型选择器');
    });

    /* 文件夹 → 复用 DB.openProjectFolder（会话绑了项目就开项目目录） */
    folderBtn.addEventListener('click', function () {
      var c = chatById(chatId);
      var pid = c && (c.projectId || (c.project && c.project.id));
      if (pid && window.DB && typeof DB.openProjectFolder === 'function') {
        DB.openProjectFolder(pid).catch(function () { if (window.Toast) Toast.show('打开文件夹失败'); });
      } else if (window.Toast) Toast.show('该会话未绑定项目文件夹');
    });

    /* 模型名同步刷新（render 后调用）：真实对话框按钮里的名字 → viewer chip */
    bindTools.refresh = function () {
      var c = chatById(chatId);
      var real = c && c.el ? c.el.querySelector('.model-picker-btn .model-picker-name') : null;
      var name = real ? String(real.textContent || '').trim()
                      : ((c && (c.modelName || c.model || (c.config && c.config.model))) || '');
      if (modelName && name) modelName.textContent = name;
    };

    /* 粘贴/拖拽：直接挂 App.bindPasteAndDrop（图片落盘暂存+@图N、大段文本转 @粘贴N 卡片、
       跨重启恢复），与普通对话框一套代码；v4 的局部 paste 监听废弃删除 */
    syncProxyBox();
  }

  /* ---------- 最小化 / 恢复 ---------- */
  function toggleMin() {
    if (!root) return;
    var going = !root.classList.contains('ovw-min');
    root.classList.toggle('ovw-min', going);
    saveGeom();
  }

  /* ---------- 标题栏拖拽移动（pointer 事件；越界钳制防丢） ---------- */
  function bindDrag() {
    var head = root.querySelector('.ovw-head');
    var drag = null;
    head.addEventListener('pointerdown', function (e) {
      if (e.target.closest('button')) return; /* 按钮不吃拖拽 */
      if (e.button !== 0) return;
      var r = root.getBoundingClientRect();
      drag = { dx: e.clientX - r.left, dy: e.clientY - r.top };
      try { head.setPointerCapture(e.pointerId); } catch (err) {}
      e.preventDefault();
      e.stopPropagation();
    });
    head.addEventListener('pointermove', function (e) {
      if (!drag) return;
      var x = e.clientX - drag.dx;
      var y = e.clientY - drag.dy;
      var w = root.offsetWidth, h = root.offsetHeight;
      x = Math.min(Math.max(8 - w + 60, x), Math.max(60, window.innerWidth - 60));
      y = Math.min(Math.max(8, y), Math.max(8, window.innerHeight - 48));
      root.style.left = x + 'px';
      root.style.top = y + 'px';
      root.style.right = 'auto';
      e.preventDefault();
      e.stopPropagation();
    });
    head.addEventListener('pointerup', function (e) {
      if (!drag) return;
      drag = null;
      try { head.releasePointerCapture(e.pointerId); } catch (err) {}
      saveGeom();
      e.stopPropagation();
    });
    head.addEventListener('pointercancel', function () { drag = null; });
  }

  /* ---------- 三边 + 两角拖拽调大小 ---------- */
  function bindResize() {
    var MINW = 280, MINH = 180;
    root.querySelectorAll('.ovw-rz').forEach(function (h) {
      var dir = '';
      if (h.classList.contains('ovw-rz-r')) dir = 'r';
      else if (h.classList.contains('ovw-rz-b')) dir = 'b';
      else if (h.classList.contains('ovw-rz-l')) dir = 'l';
      else if (h.classList.contains('ovw-rz-br')) dir = 'br';
      else if (h.classList.contains('ovw-rz-bl')) dir = 'bl';
      var st = null;
      h.addEventListener('pointerdown', function (e) {
        if (e.button !== 0) return;
        var r = root.getBoundingClientRect();
        st = { x0: e.clientX, y0: e.clientY, w0: r.width, h0: r.height, l0: r.left };
        try { h.setPointerCapture(e.pointerId); } catch (err) {}
        e.preventDefault();
        e.stopPropagation();
      });
      h.addEventListener('pointermove', function (e) {
        if (!st) return;
        var dx = e.clientX - st.x0, dy = e.clientY - st.y0;
        var w = st.w0, hh = st.h0, left = st.l0;
        if (dir === 'r' || dir === 'br') w = Math.max(MINW, st.w0 + dx);
        if (dir === 'b' || dir === 'br' || dir === 'bl') hh = Math.max(MINH, st.h0 + dy);
        if (dir === 'l' || dir === 'bl') {
          w = Math.max(MINW, st.w0 - dx);
          left = st.l0 + (st.w0 - w); /* 左边固定，右缘不动 */
        }
        root.style.width = w + 'px';
        root.style.height = hh + 'px';
        root.style.bottom = 'auto';
        if (dir === 'l' || dir === 'bl') { root.style.left = left + 'px'; root.style.right = 'auto'; }
        e.preventDefault();
        e.stopPropagation();
      });
      var end = function (e) {
        if (!st) return;
        st = null;
        try { h.releasePointerCapture(e.pointerId); } catch (err) {}
        saveGeom();
        e.stopPropagation();
      };
      h.addEventListener('pointerup', end);
      h.addEventListener('pointercancel', function () { st = null; });
    });
  }

  /* ---------- 快速向下按钮显隐 ---------- */
  function updateGobtm() {
    if (!root) return;
    var body = root.querySelector('.ovw-body');
    var gbtm = root.querySelector('.ovw-gobtm');
    if (!body || !gbtm) return;
    var dist = body.scrollHeight - body.scrollTop - body.clientHeight;
    gbtm.classList.toggle('show', dist > 120);
  }

  /* ---------- 消息区渲染 ---------- */
  function render(force) {
    if (!root || chatId == null) return;
    var c = chatById(chatId);
    if (!c) { saveGeom(); close(); return; } /* 会话已关闭 → 随手收起 */
    var body = root.querySelector('.ovw-body');
    var h = c.history || [];
    /* 签名 = 条数|末条长度|状态——流式回复（末条持续增长）也触发重绘，静止时零开销 */
    var sig = h.length + '|' + ((h.length && (h[h.length - 1] || {}).content != null) ? String(h[h.length - 1].content).length : 0) + '|' + (stateOf(c) || '');
    if (!force && sig === lastSig) return;
    lastSig = sig;

    /* 【v5】暂存条同步：会话切换或图片/粘贴卡数量变化时重绘代理容器的暂存条
       （renderPendingImages/renderPendingPastes 按 box.querySelector 找 bar，代理容器直接生效） */
    try {
      if (_proxyBox && _proxyBox.isConnected) {
        var _pc = (window.App && App._pendingImages) ? (App._pendingImages[chatId] || []) : [];
        var _pp = (window.App && App._pendingPastes) ? (App._pendingPastes[chatId] || []) : [];
        var _bsig = chatId + '|' + _pc.length + '|' + _pp.length;
        if (_bsig !== _lastBarSig) {
          _lastBarSig = _bsig;
          if (_proxyBox.id !== chatId) _proxyBox.id = chatId;
          if (typeof App.renderPendingImages === 'function') App.renderPendingImages(_proxyBox);
          if (typeof App.renderPendingPastes === 'function') App.renderPendingPastes(_proxyBox);
          if (typeof bindTools.refresh === 'function') bindTools.refresh();
        }
      }
    } catch (_be) {}

    /* 记录重绘前的滚动状态：若原本贴底则重绘后继续吸底（流式场景） */
    var wasNearBtm = body.scrollHeight - body.scrollTop - body.clientHeight < 60;

    var html = '';
    for (var i = 0; i < h.length; i++) {
      var m = h[i];
      if (!m) continue;
      if (m._meta) {
        /* 思维链/工具轨迹：灰色小字折叠展示（<details> 原生免 JS） */
        html += '<details class="ovw-meta"><summary>💭 思维/工具</summary><div class="ovw-meta-text"></div></details>';
      } else if (m.role === 'user') {
        html += '<div class="ovw-msg ovw-user"><div class="ovw-text"></div></div>';
      } else {
        /* assistant：content 可能是 HTML（含 .think-block/.tool-call 等页面既有结构，样式由页面 CSS 接管） */
        html += '<div class="ovw-msg ovw-ai"><div class="ovw-text"></div></div>';
      }
    }
    body.innerHTML = html || '<div class="ovw-empty">（暂无消息）</div>';

    /* 用 DOM API 安全填充（textContent 转义 / innerHTML 保结构），随后按 data-i 回填 */
    var nodes = body.querySelectorAll('.ovw-msg, .ovw-meta');
    var k = 0;
    for (var j = 0; j < h.length && k < nodes.length; j++) {
      var m2 = h[j];
      if (!m2) continue;
      var el = nodes[k++];
      var txt = el.querySelector('.ovw-text, .ovw-meta-text');
      if (!txt) continue;
      var content = m2.content;
      if (m2._meta) {
        txt.textContent = (typeof content === 'string') ? content : JSON.stringify(content);
      } else if (typeof content === 'string' && /[<]\s*(\w+)[\s>]/.test(content)) {
        txt.innerHTML = content; /* 富文本：交由页面 .think-block/.tool-call 既有样式渲染（思维链可视化） */
      } else if (typeof content === 'string') {
        txt.textContent = content;
      } else {
        txt.textContent = JSON.stringify(content);
      }
      if (el.classList.contains('ovw-msg')) fitBubble(el, txt);
    }

    /* 头部状态 */
    root.querySelector('.ovw-title').textContent = titleOf(c);
    root.querySelector('.ovw-state').textContent = stateOf(c);

    /* 吸底策略：用户向上翻过（userScrolledUp）就不打断；否则（含流式）持续吸底 */
    var nearBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 80;
    if (!userScrolledUp && (nearBottom || wasNearBtm)) body.scrollTop = body.scrollHeight;
    updateGobtm();
  }
  function scheduleRender(force) {
    if (pendingRaf) return;
    pendingRaf = setTimeout(function () { pendingRaf = 0; render(force); }, 400);
  }

  /* ---------- 打开 / 关闭 ---------- */
  function open(id) {
    if (!isOverview()) return; /* 只在缩小整理模式里工作 */
    var c = chatById(id);
    if (!c) return;
    ensureDom();
    chatId = id;
    lastSig = '';
    syncProxyBox(); /* 【v5】代理容器换绑会话 + 绑定粘贴链路 + 恢复该会话暂存条 */
    userScrolledUp = false; /* 换会话重新吸底 */
    root.classList.add('open');
    /* 【v3】视口外几何守卫：显示器变小/换屏/坐标漂移 → 窗口整体不可见时重置右侧默认位 */
    try {
      var _r = root.getBoundingClientRect();
      if (!(_r.right > 40 && _r.bottom > 40 && _r.left < window.innerWidth - 40 && _r.top < window.innerHeight - 40)) {
        root.style.left = ''; root.style.top = ''; root.style.right = '';
        root.style.height = ''; root.style.bottom = ''; root.style.width = '400px';
      }
    } catch (_e) {}
    render(true);
    scheduleRender(true);
    if (bindTools.refresh) bindTools.refresh(); /* 刷新模型名显示 */
    var input = root.querySelector('.ovw-input');
    if (input) input.focus();
  }
  function close() {
    chatId = null;
    lastSig = '';
    if (root) root.classList.remove('open');
  }
  function toggle(id) {
    if (chatId != null && String(chatId) === String(id)) { saveGeom(); close(); } else { open(id); }
  }

  /* ---------- 发送（v5 镜像发送：暂存区回真实对话框 → 点真实 .send-btn 走全链路） ----------
     图片/粘贴卡片按 box.id 存在 App._pendingImages/_pendingPastes（id=会话id，viewer 与真实
     对话框天然同键）→ take 语义在 _doSend 里只发生一次：viewer 侧只把余额镜像回真实侧，
     不在此 take（防双取丢图）。若真实发送按钮不可用则回退旧链路（history.push+sendToModel）。 */
  function doSend() {
    if (!root || chatId == null) return;
    var c = chatById(chatId);
    if (!c) { saveGeom(); close(); return; }
    var input = root.querySelector('.ovw-input');
    var text = String(input.value || '').trim();
    var hasImgs = !!((window.App && App._pendingImages && App._pendingImages[chatId]) || []).length;
    var hasPastes = !!((window.App && App._pendingPastes && App._pendingPastes[chatId]) || []).length;
    if (!text && !hasImgs && !hasPastes) return;

    var real = c && c.el;
    var realBtn = real ? real.querySelector('.send-btn') : null;
    var realTa = real ? real.querySelector('textarea') : null;
    var busy = !!c.isSending;
    var mirrored = false;
    try {
      if (real && realTa && busy) {
        /* 【流式中】真实 send-btn 此刻=停止按钮，点了会误停对话！
           对齐普通对话框排队语义：text+图片入 c.queue，@粘贴N 卡片不 take（留给下次发送） */
        var qimgs = ((window.App && App._pendingImages && App._pendingImages[c.id]) || []).slice();
        if (!text && !qimgs.length) return; /* 空文本+无图：不产生空排队项 */
        if (qimgs.length) App._pendingImages[c.id] = [];
        var qItem = { id: 'q' + Date.now() + Math.floor(Math.random() * 1000), text: text };
        if (qimgs.length) qItem.images = qimgs;
        c.queue = c.queue || [];
        c.queue.push(qItem);
        if (window.App && typeof App.renderQueue === 'function') App.renderQueue(real, c);
        input.value = '';
        _lastBarSig = '';
        if (_proxyBox && _proxyBox.isConnected && typeof App.renderPendingImages === 'function') {
          App.renderPendingImages(_proxyBox);
        }
        if (window.Toast) Toast.show('AI 回复中，已排队（第 ' + c.queue.length + ' 条）');
        mirrored = true;
      } else if (real && realTa && realBtn) {
        /* 【空闲】文本镜像进真实 textarea → 点真实 .send-btn 走普通发送全链路
          （@图N/@粘贴N 暂存与真实侧同键共享，_doSend take 后两侧同步清空） */
        realTa.value = text;
        realTa.dispatchEvent(new Event('input', { bubbles: true }));
        mirrored = true;
        realBtn.click();
      }
    } catch (me) { mirrored = false; }
    if (!mirrored) {
      /* 兜底：真实对话框 DOM 不可用 → 旧链路（忙碌时同样排队，防打断流式） */
      if (busy) {
        var imgsF = ((window.App && App._pendingImages && App._pendingImages[c.id]) || []).slice();
        if (!text && !imgsF.length) return;
        var qItemF = { id: 'q' + Date.now() + Math.floor(Math.random() * 1000), text: text };
        if (imgsF.length) { qItemF.images = imgsF; App._pendingImages[c.id] = []; }
        c.queue = c.queue || [];
        c.queue.push(qItemF);
        input.value = '';
        _lastBarSig = '';
      } else {
        if (!text) return;
        input.value = '';
        c.history.push({ role: 'user', content: text });
        try {
          if (window.App && typeof window.App.sendToModel === 'function') {
            window.App.sendToModel(c.el, c);
          }
        } catch (e) {
          if (window.Toast) Toast.show('发送失败：' + e.message);
        }
      }
    } else if (!busy) {
      input.value = '';
      try {
        /* 发送成功后 viewer 暂存条同步清空（真实侧 _doSend 已 take 走） */
        _lastBarSig = '';
        if (_proxyBox && _proxyBox.isConnected) {
          if (window.App && typeof App.renderPendingImages === 'function') App.renderPendingImages(_proxyBox);
          if (window.App && typeof App.renderPendingPastes === 'function') App.renderPendingPastes(_proxyBox);
        }
      } catch (_ce) {}
    }
    userScrolledUp = false; /* 发消息后重新吸底看回复 */
    render(true); /* 立即回显用户消息 */
    input.focus();
  }

  /* ---------- 样式（独立作用域 #ovViewer，暗色玻璃拟态，对齐普通对话框观感） ---------- */
  function injectCss() {
    if (document.getElementById('ovViewerCss')) return;
    var st = document.createElement('style');
    st.id = 'ovViewerCss';
    st.textContent =
      /* 容器：默认贴右侧；持久化几何由 applyGeom 内联覆盖 */
      '#ovViewer{position:fixed;top:76px;right:16px;bottom:96px;width:400px;max-width:90vw;max-height:88vh;display:none;' +
        'flex-direction:column;z-index:999999;background:rgba(24,28,38,.96);color:#e8ecf4;' +
        'border:1px solid rgba(120,150,220,.35);border-radius:14px;box-shadow:0 12px 48px rgba(0,0,0,.5);' +
        'font-size:14px;overflow:hidden;}' +
      '#ovViewer.open{display:flex;}' +
      /* 标题栏：可拖拽抓手（=普通对话框 chatbox-header 同款：透明底 + var(--border) 分隔线） */
      '#ovViewer .ovw-head{display:flex;align-items:center;gap:8px;padding:8px 12px;flex:0 0 auto;cursor:grab;' +
        'background:transparent;border-bottom:1px solid var(--border,rgba(120,150,220,.25));touch-action:none;}' +
      '#ovViewer .ovw-head:active{cursor:grabbing;}' +
      '#ovViewer .ovw-title{flex:1;font-weight:600;font-size:13px;color:var(--text,#e8ecf4);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}' +
      '#ovViewer .ovw-state{font-size:12px;color:var(--blue,#7fb0ff);white-space:nowrap;}' +
      /* 头部按钮 = 普通对话框 .hd-btn 同款：透明底无边框，悬停淡蓝晕，关闭悬停红 */
      '#ovViewer .ovw-btn{flex:0 0 auto;width:26px;height:26px;border:0;border-radius:6px;cursor:pointer;' +
        'background:transparent;color:var(--text,#e8ecf4);font-size:14px;line-height:1;padding:0;' +
        'display:inline-flex;align-items:center;justify-content:center;}' +
      '#ovViewer .ovw-btn:hover{background:rgba(var(--blue-rgb,61,126,255),.12);}' +
      '#ovViewer .ovw-close:hover{background:rgba(255,90,90,.25);}' +
      /* 消息区：普通对话框同款细滚动条 */
      '#ovViewer .ovw-body{flex:1;overflow-y:auto;overflow-x:hidden;padding:12px;display:flex;flex-direction:column;gap:8px;scrollbar-width:thin;scrollbar-color:rgba(255,255,255,.25) transparent;}' +
      '#ovViewer .ovw-body::-webkit-scrollbar{width:6px;}' +
      '#ovViewer .ovw-body::-webkit-scrollbar-thumb{background:rgba(255,255,255,.25);border-radius:3px;}' +
      '#ovViewer .ovw-body::-webkit-scrollbar-track{background:transparent;}' +
      /* 气泡：右蓝用户 / 左灰 AI（宽度自适应由 fitBubble 内联） */
      '#ovViewer .ovw-msg{max-width:92%;padding:8px 12px;border-radius:12px;line-height:1.55;word-break:break-word;}' +
      '#ovViewer .ovw-user{align-self:flex-end;background:#2f6fdb;color:#fff;border-bottom-right-radius:4px;}' +
      '#ovViewer .ovw-ai{align-self:flex-start;background:rgba(255,255,255,.07);border:1px solid rgba(255,255,255,.08);border-bottom-left-radius:4px;}' +
      '#ovViewer .ovw-empty{color:#8892a6;text-align:center;padding:24px 0;}' +
      /* 思维链（_meta 条目）：可折叠灰色块 */
      '#ovViewer .ovw-meta{align-self:flex-start;max-width:92%;font-size:12px;color:#9aa7c0;' +
        'background:rgba(120,150,220,.08);border:1px dashed rgba(120,150,220,.3);border-radius:8px;padding:4px 8px;}' +
      '#ovViewer .ovw-meta summary{cursor:pointer;user-select:none;}' +
      '#ovViewer .ovw-meta-text{white-space:pre-wrap;margin-top:6px;max-height:220px;overflow-y:auto;}' +
      /* assistant 富文本内的页面既有思维链结构（.think-block/.thinking/.tool-call）兜底可读性 */
      '#ovViewer .ovw-ai .think-block,#ovViewer .ovw-ai .thinking{font-size:12px;color:#9aa7c0;' +
        'background:rgba(120,150,220,.08);border-left:2px solid #567; padding:6px 8px;border-radius:6px;margin:4px 0;}' +
      '#ovViewer .ovw-ai .tool-call{font-size:12px;color:#c9d6ef;background:rgba(90,120,180,.12);' +
        'border-radius:6px;padding:6px 8px;margin:4px 0;}' +
      '#ovViewer .ovw-ai img{max-width:100%;}' +
      '#ovViewer .ovw-ai pre{white-space:pre-wrap;background:rgba(0,0,0,.3);padding:8px;border-radius:8px;overflow-x:auto;}' +
      '#ovViewer .ovw-ai code{font-size:13px;}' +
      /* 快速向下按钮（滚上去时浮出；v6 输入区变矮，浮起点随 inputwrap 高度上移） */
      '#ovViewer .ovw-gobtm{position:absolute;left:50%;transform:translateX(-50%);bottom:76px;width:34px;height:34px;border-radius:50%;' +
        'border:1px solid rgba(120,150,220,.4);background:rgba(40,48,66,.92);color:#dfe8ff;font-size:18px;line-height:1;' +
        'cursor:pointer;display:none;align-items:center;justify-content:center;z-index:5;' +
        'box-shadow:0 4px 14px rgba(0,0,0,.4);transition:opacity .15s;}' +
      '#ovViewer .ovw-gobtm.show{display:flex;}' +
      '#ovViewer .ovw-gobtm:hover{background:rgba(60,72,96,.95);}' +
      /* 输入区 = 普通对话框同款外壳：textarea 无边框透明通铺在上，工具行在下（v6 对齐 bottom-merge 实测值） */
      '#ovViewer .ovw-inputwrap{flex:0 0 auto;display:flex;flex-direction:column;' +
        'border-top:1px solid var(--border,rgba(120,150,220,.2));background:transparent;}' +
      '#ovViewer .ovw-tools{display:flex;align-items:center;height:28px;padding:6px 10px 8px;flex:0 0 auto;}' +
      '#ovViewer .ovw-tools button{display:inline-flex;align-items:center;justify-content:center;height:28px;margin:0;flex-shrink:0;' +
        'background:transparent;border:none;box-shadow:none;padding:0 5px;border-radius:6px;color:var(--text,#e8ecf4);' +
        'cursor:pointer;font-size:14px;line-height:1;}' +
      '#ovViewer .ovw-tools button:hover{background:rgba(var(--blue-rgb,61,126,255),.12);}' +
      '#ovViewer .ovw-model{margin-left:auto;font-size:12px;}' +
      '#ovViewer .ovw-model-name{display:inline;font-size:12px;max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}' +
      '#ovViewer .ovw-model-arrow{font-size:10px;opacity:.7;margin-left:1px;}' +
      /* 暂存条：默认隐藏（与普通对话框 .chatbox 规则同语义），App.renderPending* 填充时以内联样式点亮 */
      '#ovViewer .pending-images-bar,#ovViewer .pending-pastes-bar{display:none;flex-wrap:wrap;gap:8px;padding:8px 12px 0;}' +
      '#ovViewer .pending-image-item{position:relative;display:inline-flex;align-items:center;}' +
      '#ovViewer .pending-image-item img{width:48px;height:48px;object-fit:cover;border-radius:6px;border:1px solid rgba(120,150,220,.4);}' +
      '#ovViewer .pending-image-del{position:absolute;top:-6px;right:-6px;width:18px;height:18px;line-height:16px;border-radius:50%;' +
        'border:none;cursor:pointer;background:#e74c3c;color:#fff;font-size:12px;font-weight:700;padding:0;}' +
      '#ovViewer .pending-image-del:hover{background:#c0392b;}' +
      /* @粘贴N 大文本卡片（类名与普通对话框同源；样式兜底，内联样式优先） */
      '#ovViewer .pending-paste-item{display:flex;align-items:center;gap:6px;max-width:100%;' +
        'background:rgba(255,255,255,.07);border:1px solid rgba(120,150,220,.35);border-radius:8px;' +
        'padding:4px 8px;color:#c9d6ef;font-size:12px;cursor:pointer;}' +
      '#ovViewer .pending-paste-item .pending-paste-title{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:320px;}' +
      '#ovViewer .pending-paste-item .pending-paste-del{width:16px;height:16px;line-height:14px;border-radius:50%;border:none;cursor:pointer;' +
        'background:#e74c3c;color:#fff;font-size:11px;font-weight:700;padding:0;flex:0 0 auto;}' +
      /* 输入行：textarea 独占第一行（=普通窗 style-tools 同款：无论聚焦都不带边框底色） */
      '#ovViewer .ovw-inputrow{display:flex;padding:6px 12px 2px;flex:0 0 auto;}' +
      '#ovViewer .ovw-input{flex:1;resize:none;background:transparent;color:var(--text,#e8ecf4);' +
        'border:none;outline:none;box-shadow:none;padding:0;font:inherit;font-size:13px;line-height:1.5;max-height:160px;}' +
      '#ovViewer .ovw-input::placeholder{color:var(--text,#aab6cf);opacity:.45;white-space:nowrap;overflow:hidden;}' +
      /* 发送键 = 普通窗 inputrow 同款：透明底蓝图标 28×28，悬停淡蓝晕，紧跟模型键右侧 */
      '#ovViewer .ovw-send{margin-left:4px;}' +
      '#ovViewer .ovw-send .send-icon{width:18px;height:18px;color:var(--blue,#3d7eff);transition:opacity .18s ease-in-out, transform .18s ease-in-out;}' +
      '#ovViewer .ovw-send:hover{background:rgba(var(--blue-rgb,61,126,255),.12) !important;}' +
      '#ovViewer .ovw-send:hover .send-icon{opacity:.8;}' +
      /* resize 手柄：右/下/左三边 + 右下/左下两角 */
      '#ovViewer .ovw-rz{position:absolute;z-index:6;touch-action:none;}' +
      '#ovViewer .ovw-rz-r{top:12px;bottom:12px;right:-3px;width:7px;cursor:ew-resize;}' +
      '#ovViewer .ovw-rz-b{left:12px;right:12px;bottom:-3px;height:7px;cursor:ns-resize;}' +
      '#ovViewer .ovw-rz-l{top:12px;bottom:12px;left:-3px;width:7px;cursor:ew-resize;}' +
      '#ovViewer .ovw-rz-br{right:-3px;bottom:-3px;width:14px;height:14px;cursor:nwse-resize;}' +
      '#ovViewer .ovw-rz-bl{left:-3px;bottom:-3px;width:14px;height:14px;cursor:nesw-resize;}' +
      /* 最小化态：收成右下角圆胶囊（仅显示头部一行+恢复钮） */
      '#ovViewer.ovw-min{top:auto !important;bottom:18px !important;left:auto !important;right:18px !important;' +
        'width:auto !important;height:auto !important;max-width:340px;border-radius:24px;bottom:18px;}' +
      '#ovViewer.ovw-min .ovw-body,#ovViewer.ovw-min .ovw-inputrow,#ovViewer.ovw-min .ovw-gobtm,#ovViewer.ovw-min .ovw-rz,#ovViewer.ovw-min .ovw-tools{display:none !important;}' +
      '#ovViewer.ovw-min .ovw-head{padding:8px 12px;border-radius:24px;cursor:default;}' +
      '#ovViewer.ovw-min .ovw-title{font-size:13px;}' +
      '#ovViewer.ovw-min .ovw-state{font-size:11px;}' +
      /* 总览态下输入控件可聚焦（部分主题会给画布子树加 user-select:none，查看窗口不受影响） */
      'body.zf-overview-mode #ovViewer, body.zf-overview-mode #ovViewer *{user-select:text;-webkit-user-select:text;}';
    document.head.appendChild(st);
  }

  /* ---------- 与总览事件层的协作（自注册钩子，overview 侧只认 window.ZFOvViewer）---------- */
  /* 滚轮：overview 的 wheel 捕获层放行 ZFOvViewer.contains(target)（v2 在 app-canvas-overview.js 加放行），
     viewer 内滚轮自然滚消息区；viewer 不在 canvasContent 内，不会联动摄像机 */

  injectCss();

  /* 全局 API */
  window.ZFOvViewer = {
    open: open,
    close: close,
    toggle: toggle,
    openForEl: function (el) { /* overview 拖拽 onUp 直接给节点元素用 */
      /* 第一优先：overview 导出的 chatIdOfEl；兜底：el.closest('.chatbox') 与 chat.el 引用比对 */
      try {
        if (window.ZFCanvasOverview && typeof window.ZFCanvasOverview.chatIdOfEl === 'function') {
          var id0 = window.ZFCanvasOverview.chatIdOfEl(el);
          if (id0 != null) return toggle(id0);
        }
        var box = el && el.closest ? el.closest('.chatbox') : null;
        if (box) {
          var a = (window.App && window.App.chatBoxes) || [];
          for (var i = 0; i < a.length; i++) {
            if (a[i] && a[i].el === box) return toggle(a[i].id);
          }
        }
      } catch (e) {}
    },
    contains: function (t) { return !!(root && t && root.contains(t)); },
    isOpen: function () { return chatId != null && !!(root && root.classList.contains('open')); }
  };

  /* 定期跟随刷新（复用 overview 同款 400ms 间隔；流式回复时消息条数变化触发重绘）*/
  setInterval(function () {
    if (chatId != null && root && root.classList.contains('open') && isOverview()) scheduleRender(false);
  }, 400);
  /* 退出总览模式 → 收起查看窗口（归属该模式的临时 UI）；收起前存几何 */
  new MutationObserver(function () {
    if (!isOverview() && chatId != null) { saveGeom(); close(); }
  }).observe(document.body, { attributes: true, attributeFilter: ['class'] });
})();
