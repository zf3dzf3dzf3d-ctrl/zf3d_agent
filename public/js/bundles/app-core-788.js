/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== app-kiteportlink.js ==== */
/* ============================================================
 * app-kiteportlink.js - 统一端口拉线管线（独立文件）
 * 职责：所有「小圆圈端口 → 按下拉出一条宽3的贝塞尔预览线 →
 *       松开后在鼠标位置弹出对话框/面板」的交互统一走这里。
 * 全局挂在 window.KitePortLink：
 *   - KitePortLink.bezierPath(x1,y1,x2,y2)  贝塞尔路径工具
 *   - KitePortLink.bind(port, onRelease)    给端口绑定拉线交互
 *     onRelease(portCenter{x,y}, canvasPos{x,y}, viewportPos{x,y})
 * ============================================================ */
(function () {
  'use strict';

  // ---------- 工具：SVG 贝塞尔曲线路径 ----------
  function bezierPath(x1, y1, x2, y2) {
    const dx = Math.max(40, Math.abs(x2 - x1) * 0.5);
    return `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
  }

  // ---------- 统一端口拉线 ----------
  function bindPortLinkDrag(port, onRelease) {
    port.addEventListener('mousedown', (e) => {
      e.preventDefault();
      e.stopImmediatePropagation();
      port.classList.add('dragging');
      const host = (window.KiteCanvas && KiteCanvas.getHost && KiteCanvas.getHost())
        || document.getElementById('canvasContent')
        || document.body;
      const hr0 = host.getBoundingClientRect();
      const pr = port.getBoundingClientRect();
      const x1 = pr.left + pr.width / 2 - hr0.left, y1 = pr.top + pr.height / 2 - hr0.top;
      // 统一宽3的贝塞尔预览线（.kite-curve stroke-width:3）
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      path.setAttribute('class', 'kite-curve');
      const svg = document.getElementById('kiteCurveSvg') || host.querySelector('svg.kite-svg') || host.querySelector('svg');
      svg.appendChild(path);
      // 【优化】拖线预览用 rAF 节流；松开前每帧重算端口原点，面板/页面移动时预览线不脱节
      let _queued = false, _lastEv = null;
      const draw = () => {
        _queued = false;
        if (!_lastEv) return;
        const hrNow = host.getBoundingClientRect();
        const prNow = port.getBoundingClientRect();
        path.setAttribute('d', bezierPath(
          prNow.left + prNow.width / 2 - hrNow.left,
          prNow.top + prNow.height / 2 - hrNow.top,
          _lastEv.clientX - hrNow.left,
          _lastEv.clientY - hrNow.top));
      };
      const move = (ev) => {
        _lastEv = ev;
        if (_queued) return;
        _queued = true;
        requestAnimationFrame(draw);
      };
      const up = (ev) => {
        document.removeEventListener('mousemove', move);
        document.removeEventListener('mouseup', up);
        port.classList.remove('dragging');
        path.remove();
        onRelease(
          { x: x1, y: y1 },
          (() => { const hrNow = host.getBoundingClientRect(); return { x: ev.clientX - hrNow.left, y: ev.clientY - hrNow.top }; })(),
          { x: ev.clientX, y: ev.clientY }
        );
      };
      document.addEventListener('mousemove', move);
      document.addEventListener('mouseup', up);
    });
  }

  window.KitePortLink = { bezierPath, bind: bindPortLinkDrag };
})();
;

/* ==== app-kite-core.js ==== */
﻿/* ============================================================
 * app-kite-core.js - Kite 画布模块拆分：核心：状态/初始化/兜底样式/画布事件/默认尺寸
 * 由 app-kitecanvas.js 自动拆分，共享 window.__KiteNS 命名空间。
 * 加载顺序：core -> panels -> vision -> nodes -> links（见 index.html）
 * ============================================================ */
(function () {
  'use strict';
  const NS = (window.__KiteNS = window.__KiteNS || {});
  // ---- 本文件引用的外部符号（由前面的文件定义）----
  const dualPanelBuilders = NS.dualPanelBuilders; // from earlier file
  // ---- 本文件定义的符号（文件末尾统一写回 NS）----
// KITE_DEFAULT_SIZES, KITE_DEFAULT_SIZES_KEY, bezierPath, bindCanvasEvents, init, injectBaseStyles, state



  // 贝塞尔路径工具已抽离到独立文件 app-kiteportlink.js（统一端口拉线管线），
  // 这里保留一个本地引用，兼容本模块内部其它绘制逻辑的既有调用。
  function bezierPath(x1, y1, x2, y2) {
    if (window.KitePortLink && typeof KitePortLink.bezierPath === 'function') {
      return KitePortLink.bezierPath(x1, y1, x2, y2);
    }
    console.warn('[KiteCanvas] 缺少 app-kiteportlink.js，请确认 index.html 中已引入');
    return '';
  }

  // ---------- 状态 ----------
  const state = {
    canvas: null,       // 最外层 <div id="kite-canvas" class="kite-canvas">
    svg: null,          // <svg> 曲线层
    nodes: new Map(),   // id -> {id,type,x,y,w,h,el}
    nextId: 1,
    // Keep kite nodes below chatboxes; preserve ordering only within the kite layer.
    zIndex: 6000,
  };

  // ---------- 初始化 ----------
  function init() {
    if (state.canvas) return; // 单例

    // 容器：同时给 id 和 class，并加内联基础样式（即使 style-kite.css 没匹配上也能正常显示）
    // 统一挂到主画布内容层，节点、曲线和工具面板会随画布平移。
    const c = document.getElementById('canvasContent') || document.createElement('div');
    c.id = c.id || 'kite-canvas';
    c.classList.add('kite-canvas');
    c.style.overflow = 'visible';
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.classList.add('kite-svg');
    svg.setAttribute('xmlns', 'http://www.w3.org/2000/svg');
    svg.style.cssText = 'position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none;overflow:visible;';
    c.appendChild(svg);
    state.canvas = c;
    state.svg = c.querySelector('svg');

    // 内联基础样式（兜底，避免 style-kite.css 缺失或选择器不匹配导致节点看不见/点不到）
    injectBaseStyles();

    bindCanvasEvents();
    // 默认不再自动创建提示词节点：曾导致画布中间莫名其妙出现提示词框（init 可能被再次触发，或用户不想要默认节点）。需要时用双击面板的「✎ 提示词」创建。
  }

  // ---------- 兜底 CSS（防止外部样式丢失） ----------
  function injectBaseStyles() {
    if (document.getElementById('kite-base-styles')) return;
    const css = `
      #kite-canvas { position:fixed; left:0; top:0; width:100vw; height:100vh; z-index:1; pointer-events:none; overflow:visible; }
      .kite-svg { position:absolute; left:0; top:0; width:100%; height:100%; pointer-events:none; overflow:visible; }
      .kite-curve { fill:none; stroke:rgba(91,122,156,.64); stroke-width:3; stroke-linecap:round; pointer-events:visibleStroke; filter:drop-shadow(0 0 3px rgba(126,182,255,.35)); cursor:pointer; transition:stroke .12s ease, stroke-width .12s ease, filter .12s ease; stroke-dasharray:10 7; animation:kite-flow 1.1s linear infinite; }
      @keyframes kite-flow { from { stroke-dashoffset:34; } to { stroke-dashoffset:0; } }
      /* 连线可交互：悬停高亮，右键/Alt+点击 删除 */
      .kite-curve:hover { stroke:#7eb6ff; stroke-width:5; }
      .kite-curve.kite-link-deleting { stroke:#ff5a6e; stroke-width:5; }
      .kite-link-menu { position:fixed; z-index:10005; min-width:120px; padding:4px; background:var(--bg-card,#1b2130); border:1px solid var(--border); border-radius:8px; box-shadow:0 8px 30px rgba(0,0,0,.5); }
      .kite-link-menu button { display:block; width:100%; border:0; background:transparent; color:#e8edf5; text-align:left; padding:8px 11px; border-radius:4px; cursor:pointer; font-size:13px; }
      .kite-link-menu button:hover { background:rgba(255,90,110,.18); color:#ffb3bd; }
      .kite-node {
        position:absolute;
        width:320px; height:240px;
        background:var(--bg-card);
        border:1px solid var(--border);
        border-radius:8px;
        box-shadow:0 8px 30px rgba(0,0,0,0.5);
        overflow:hidden;
        display:flex; flex-direction:column;
        pointer-events:auto;
        user-select:none;
        color:var(--text);
        font:13px/1.4 -apple-system,Segoe UI,Helvetica,Arial,"PingFang SC","Microsoft YaHei",sans-serif;
      }
      .kite-node.selected { border-color:var(--blue); box-shadow:0 0 0 2px rgba(var(--blue-rgb),.35), 0 8px 30px rgba(0,0,0,0.5); }
      .kite-node.dragging { cursor:grabbing; }
      .kite-node-media { flex:1 1 auto; min-height:0; background:#000; display:flex; align-items:center; justify-content:center; }
      .kite-node-media img, .kite-node-media video { width:100%; height:100%; object-fit:contain; display:block; }
      .kite-node-bar { flex:0 0 auto; display:flex; align-items:center; gap:6px; height:36px; padding:0 8px; background:var(--bg-hover); border-bottom:1px solid var(--border); border-radius:8px 8px 0 0; cursor:move; }
      .kite-node-type { font-size:13px; flex-shrink:0; filter:saturate(1.2); }
      .kite-node-count { flex:0 0 auto; margin-left:2px; padding:0 6px; font-size:10px; line-height:16px; color:var(--text2); background:var(--border); border-radius:8px; opacity:.85; }
      .kite-node-title { flex:1 1 auto; min-width:0; font-size:14px; font-weight:600; color:var(--text); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
      /* 提示词节点标题占满剩余空间，使关闭按钮始终贴右侧并跟随宽度 */
      .kite-node-actions { display:flex; gap:2px; flex-shrink:0; }
      .kite-node-actions button { background:none; border:0; color:var(--text2); cursor:pointer; padding:2px 5px; border-radius:3px; font-size:13px; }
      .kite-node-actions button:hover { background:var(--border); color:var(--text); }
      .kite-panel-in-port { position:absolute; left:-5px; top:50%; transform:translateY(-50%); width:8px; height:8px; border-radius:50%; background:rgba(126,170,145,.72); border:1px solid rgba(224,232,228,.7); box-shadow:none; cursor:crosshair; z-index:5; }
      .kite-panel-in-port:hover { background:rgba(151,190,166,.86); }
      .kite-panel-out-port { position:absolute; right:-5px; top:50%; transform:translateY(-50%); width:8px; height:8px; border-radius:50%; background:rgba(126,155,190,.72); border:1px solid rgba(224,230,238,.7); box-shadow:none; cursor:crosshair; z-index:5; }
      .kite-node-in-port, .kite-node-out-port { position:absolute; top:50%; transform:translateY(-50%); width:7px; height:7px; border-radius:50%; border:1px solid rgba(224,230,238,.7); box-shadow:none; cursor:crosshair; z-index:6; }
      .kite-node-in-port { left:-4px; background:rgba(126,170,145,.72); opacity:0; pointer-events:none; } /* 隐藏图片左侧竖线状入点圆点 */
      .kite-node-out-port { right:-4px; background:rgba(126,155,190,.72); }
      .kite-node-in-port:hover, .kite-node-out-port:hover { box-shadow:0 0 4px rgba(150,175,205,.45); }
      .kite-panel-out-port:hover { background:rgba(151,178,210,.86); }
      .kite-panel-out-port.dragging { background:rgba(205,215,226,.92); }
      .kite-node-loading { position:absolute; inset:0; display:flex; align-items:center; justify-content:center; gap:9px; background:rgba(12,15,23,.88); color:var(--text); font-size:13px; letter-spacing:1px; }
      .kite-node-loading::before { content:''; width:18px; height:18px; border:2px solid rgba(126,182,255,.28); border-top-color:#7eb6ff; border-radius:50%; animation:kite-render-spin .75s linear infinite; }
      .kite-node-loading::after { content:'渲染中'; animation:kite-render-pulse 1.2s ease-in-out infinite; }
      @keyframes kite-render-pulse { 50% { opacity:.48; } }
      .kite-handle { position:absolute; width:14px; height:14px; background:transparent; border:0; border-radius:50%; z-index:2; }
      .kite-handle::after { content:''; position:absolute; left:4px; top:4px; width:6px; height:6px; border:1px solid rgba(190,200,215,.42); border-radius:50%; background:rgba(45,52,64,.62); transition:background .12s, border-color .12s, box-shadow .12s, transform .12s; }
      .kite-handle-nw:hover::after, .kite-handle-ne:hover::after, .kite-handle-se:hover::after, .kite-handle-sw:hover::after { background:rgba(126,182,255,.9); border-color:rgba(230,242,255,.95); box-shadow:0 0 5px rgba(126,182,255,.5); transform:scale(1.15); }
      .kite-handle-nw { left:-7px; top:-7px; cursor:nwse-resize; }
      .kite-handle-ne { right:-7px; top:-7px; cursor:nesw-resize; }
      .kite-handle-se { right:-7px; bottom:-7px; cursor:nwse-resize; }
      .kite-handle-sw { left:-7px; bottom:-7px; cursor:nesw-resize; }
      .kite-modal { position:fixed; inset:0; background:rgba(0,0,0,.85); display:flex; align-items:center; justify-content:center; z-index:9999; cursor:zoom-out; }
      .kite-modal-inner { position:relative; max-width:92vw; max-height:92vh; }
      .kite-modal-inner img, .kite-modal-inner video { max-width:92vw; max-height:92vh; object-fit:contain; }
      .kite-modal-close { position:absolute; top:-30px; right:0; color:#fff; font-size:20px; cursor:pointer; }
      .kite-node-text { background:var(--bg-card); border-color:var(--border); overflow:visible; }
      /* 提示词节点：默认内容自适应高度，可手动上下拖拽调整（手动后不再回弹为自适应） */
      .kite-node-text { height:auto; min-height:120px; }
      /* 手动调过高度后：textarea 填满剩余空间 */
      .kite-node-text.kite-manual-height .kite-text-body { height:calc(100% - 36px); box-sizing:border-box; }
      .kite-node-text.kite-manual-height .kite-textarea { height:100%; max-height:none; }
      .kite-node-text .kite-text-body { height:auto; min-height:0; }
      .kite-node-text .kite-textarea { height:auto; min-height:56px; max-height:420px; resize:none; overflow-y:auto; field-sizing:content; }
      @supports not (field-sizing: content) {
        .kite-node-text .kite-textarea { height:auto; }
      }
      .kite-text-header { flex:0 0 auto; display:flex; align-items:center; gap:6px; height:36px; padding:0 8px; color:var(--text); font-weight:600; font-size:14px; }
      /* 关闭按钮始终跟随宽度贴右侧：标题占满剩余空间 */
      .kite-text-header .kite-node-title { flex:1 1 auto; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
      .kite-text-header .kite-text-close { margin-left:auto; }
      .kite-text-body { flex:1 1 auto; min-height:0; padding:0 10px 10px; }
      .kite-textarea { width:100%; height:100%; min-height:90px; box-sizing:border-box; resize:none; border:1px solid var(--border); border-radius:6px; padding:8px; background:rgba(0,0,0,.25); color:var(--text); font:13px/1.5 inherit; outline:none; }
      .kite-textarea:focus { border-color:var(--blue); box-shadow:0 0 0 2px rgba(var(--blue-rgb),.15); }
      .kite-output-port { position:absolute; right:-5px; top:50%; width:10px; height:10px; transform:translateY(-50%); box-sizing:content-box; padding:0; border:1px solid rgba(224,230,238,.7); border-radius:50%; background:rgba(126,155,190,.72); box-shadow:none; cursor:crosshair; z-index:5; opacity:0; transition:opacity .18s ease, background .18s ease, transform .18s ease; }
      .kite-node-text:hover .kite-output-port, .kite-output-port:hover, .kite-output-port.dragging { opacity:1; }
      .kite-output-port:hover { background:rgba(151,178,210,.86); transform:translateY(-50%) scale(1.12); }
      .kite-action-menu { position:fixed; z-index:10001; min-width:150px; padding:5px; background:var(--bg-card); border:1px solid var(--border); border-radius:8px; box-shadow:0 8px 30px rgba(0,0,0,0.5); animation:kiteMenuIn .12s ease-out; }
      @keyframes kiteMenuIn { from { opacity:0; transform:translateY(-4px) scale(.98); } to { opacity:1; transform:none; } }
      .kite-action-menu-head { padding:4px 11px 6px; font-size:11px; font-weight:600; color:var(--text2); letter-spacing:.05em; border-bottom:1px solid var(--border); margin-bottom:4px; }
      .kite-action-menu button { position:relative; display:flex; align-items:center; gap:6px; width:100%; border:0; background:transparent; color:var(--text); text-align:left; padding:9px 11px 9px 22px; border-radius:4px; cursor:pointer; transition:background .12s; }
      .kite-action-menu button:hover { background:var(--bg-hover); }
      .kite-action-icon { flex:0 0 auto; font-size:13px; }
      .kite-action-port { position:absolute; left:9px; top:50%; width:6px; height:6px; transform:translateY(-50%); box-sizing:border-box; border:1px solid rgba(224,232,228,.7); border-radius:50%; background:rgba(126,170,145,.72); box-shadow:none; }
      .kite-image-panel { position:absolute; z-index:10000; width:400px; max-width:min(480px,92vw); min-width:320px; min-height:240px; padding:16px; background:var(--bg-card); color:var(--text); border:1px solid var(--border); border-radius:8px; box-shadow:0 8px 30px rgba(0,0,0,0.5); font:13px/1.4 -apple-system,Segoe UI,Helvetica,Arial,"PingFang SC","Microsoft YaHei",sans-serif; box-sizing:border-box; }
       .kite-panel-header { display:flex; align-items:center; justify-content:space-between; gap:8px; height:36px; margin:-16px -16px 14px; padding:0 8px; background:var(--bg-hover); border-bottom:1px solid var(--border); border-radius:8px 8px 0 0; cursor:move; }
       .kite-panel-header:active { cursor:grabbing; }
       .kite-panel-header h3 { margin:0; font-size:14px; font-weight:600; color:var(--text); }
       .kite-panel-close, .kite-text-close { flex:0 0 auto; border:0; background:none; color:var(--text2); cursor:pointer; font-size:13px; line-height:1; padding:2px 5px; border-radius:3px; }
       .kite-panel-close:hover, .kite-text-close:hover { color:var(--text); background:var(--border); }
       .kite-panel-resize { position:absolute; z-index:3; width:12px; height:12px; }
       .kite-panel-resize-nw { left:-6px; top:-6px; cursor:nwse-resize; } .kite-panel-resize-ne { right:-6px; top:-6px; cursor:nesw-resize; }
       .kite-panel-resize-se { right:-6px; bottom:-6px; cursor:nwse-resize; } .kite-panel-resize-sw { left:-6px; bottom:-6px; cursor:nesw-resize; }
      .kite-image-panel h3 { margin:0 0 14px; font-size:14px; font-weight:600; color:var(--text); }
      .kite-image-panel label { display:block; margin:10px 0 5px; color:var(--text2); font-size:11px; }
      .kite-image-panel input, .kite-image-panel select, .kite-image-panel textarea, .kite-textarea { transition:border-color .15s, box-shadow .15s; }
      .kite-image-panel input:focus, .kite-image-panel select:focus, .kite-image-panel textarea:focus, .kite-textarea:focus { border-color:var(--blue); box-shadow:0 0 0 2px rgba(var(--blue-rgb),.18); outline:none; }
      /* 下拉列表与整体风格统一：去掉原生外观，自定义箭头 */
      .kite-image-panel select { appearance:none; -webkit-appearance:none; -moz-appearance:none; cursor:pointer; padding-right:26px; border-radius:6px;
        background-image:url("data:image/svg+xml;charset=utf-8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6'%3E%3Cpath d='M1 1l4 4 4-4' fill='none' stroke='%23aeb9c9' stroke-width='1.6' stroke-linecap='round'/%3E%3C/svg%3E");
        background-repeat:no-repeat; background-position:right 8px center; }
      .kite-image-panel select option { background:#1b2130; color:#e8edf5; }
      [data-theme="light"] .kite-image-panel select { background-image:url("data:image/svg+xml;charset=utf-8,%3Csvg xmlns='http://www.w3.org/2000/svg' width='10' height='6'%3E%3Cpath d='M1 1l4 4 4-4' fill='none' stroke='%23566a85' stroke-width='1.6' stroke-linecap='round'/%3E%3C/svg%3E"); }
      [data-theme="light"] .kite-image-panel select option { background:#1b2130; color:#e8edf5; }
      /* ===== 输入框/下拉必须暗色系（不随主题变化）===== */
      .kite-image-panel input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=color]),
      .kite-image-panel select,
      .kite-image-panel .kite-textarea { background:#141a26 !important; color:#e8edf5 !important; border-color:rgba(255,255,255,.14); }
      .kite-image-panel input::placeholder, .kite-image-panel textarea::placeholder { color:rgba(232,237,245,.38); }
      .kite-image-panel select option { background:#1b2130; color:#e8edf5; }
      .kite-image-panel select option:checked { background:#25304a; }
      /* 生成类型/修改类型下拉：更宽更高 */
      .kite-image-panel .kite-panel-media-type { min-width:220px; width:100%; height:40px; }
      [data-theme="light"] .kite-image-panel select option { background:#1b2130; color:#e8edf5; }
      /* ===== 视觉对话框统一风格：label / 按钮 / 状态行 / 操作区 / textarea ===== */
      .kite-image-panel .kite-textarea { min-height:52px; border-radius:6px; }
      .kite-image-panel button { border:1px solid var(--border); border-radius:6px; padding:7px 12px; cursor:pointer; font:inherit; }
      .kite-image-panel .kite-panel-actions { display:flex; justify-content:flex-end; gap:8px; margin-top:12px; }
      .kite-image-panel .primary { background:var(--blue); border-color:var(--blue); color:#fff; font-weight:600; }
      .kite-image-panel .primary:hover { filter:brightness(1.1); }
      .kite-image-panel .kite-panel-status { margin-top:8px; font-size:12px; color:var(--text2); min-height:16px; }
      .kite-image-panel .kite-size-row { display:flex; align-items:center; gap:6px; }
      .kite-fit-size-btn { width:100%; margin-top:8px; padding:7px 10px; font-size:12px; color:var(--text2); background:var(--bg-hover); border:1px dashed var(--border); border-radius:6px; cursor:pointer; transition:border-color .15s, color .15s, background .15s; }
      .kite-fit-size-btn:hover { border-color:var(--blue); color:var(--text); }
      .kite-fit-size-btn:disabled { opacity:.6; cursor:wait; }
       .kite-image-panel .kite-panel-swap-size { position:relative; flex:0 0 30px; width:30px; height:30px; min-width:30px; padding:0; border-radius:4px; }
       .kite-panel-swap-size::before, .kite-panel-swap-size::after { content:''; position:absolute; left:8px; width:13px; height:7px; border:2px solid currentColor; opacity:.9; }
       .kite-panel-swap-size::before { top:6px; border-bottom:0; }
       .kite-panel-swap-size::after { bottom:6px; border-top:0; }
       .kite-panel-swap-size span::before, .kite-panel-swap-size span::after { position:absolute; display:block; content:''; width:0; height:0; border-style:solid; }
       .kite-panel-swap-size span::before { right:5px; top:5px; border-width:4px 0 4px 5px; border-color:transparent transparent transparent currentColor; }
       .kite-panel-swap-size span::after { left:5px; bottom:5px; border-width:4px 5px 4px 0; border-color:transparent currentColor transparent transparent; }
       .kite-panel-swap-size.kite-size-swapped { animation:kite-size-swap .28s ease-out; }
       @keyframes kite-size-swap { 50% { transform:rotate(180deg); } }
       .kite-image-panel.kite-panel-generating .kite-panel-status { display:flex; align-items:center; gap:7px; color:var(--text); }
       .kite-image-panel.kite-panel-generating .kite-panel-status::before { content:''; width:12px; height:12px; border:2px solid rgba(126,182,255,.3); border-top-color:#7eb6ff; border-radius:50%; animation:kite-render-spin .75s linear infinite; }
       .kite-image-panel.kite-panel-generating .kite-panel-generate { opacity:.65; cursor:wait; }
       @keyframes kite-render-spin { to { transform:rotate(360deg); } }
      .kite-image-panel .kite-size-row > div { flex:1; }
      .kite-image-panel .kite-panel-actions { display:flex; gap:8px; margin-top:16px; }
      .kite-image-panel button { flex:1; padding:8px 10px; border:1px solid var(--border); border-radius:6px; background:var(--bg-hover); color:var(--text); cursor:pointer; }
      .kite-image-panel .kite-panel-close { flex:0 0 auto; width:16px; height:16px; min-width:16px; padding:0; border:0; background:none; color:var(--text2); font-size:13px; line-height:16px; text-align:center; border-radius:3px; }
      .kite-image-panel .kite-panel-close:hover { color:var(--text); background:var(--border); }
      .kite-image-panel button.primary { background:rgba(var(--blue-rgb),0.6); border-color:rgba(var(--blue-rgb),0.8); }
      .kite-image-panel button.primary:hover { background:rgba(var(--blue-rgb),0.8); }
      .kite-image-panel .kite-panel-status { min-height:18px; margin-top:10px; color:var(--text2); font-size:12px; }
      /* ===== 图片修改对话框：左侧多图导入区 ===== */
      .kite-image-panel .kite-edit-rows { display:flex; flex-direction:column; gap:6px; max-height:216px; overflow-y:auto; padding-right:2px; }
      .kite-image-panel .kite-edit-empty { padding:14px 8px; border:1px dashed var(--border); border-radius:6px; color:var(--text2); font-size:11px; line-height:1.7; text-align:center; }
      .kite-image-panel .kite-edit-row { display:flex; align-items:center; gap:6px; }
      .kite-image-panel .kite-edit-thumb { flex:0 0 auto; width:54px; height:40px; object-fit:cover; border-radius:5px; border:1px solid var(--border); background:rgba(0,0,0,.3); cursor:zoom-in; display:block; }
      .kite-image-panel .kite-edit-num { flex:0 0 auto; min-width:46px; color:var(--text2); font-size:11px; }
      .kite-image-panel .kite-edit-at, .kite-image-panel .kite-edit-del { flex:0 0 auto; width:26px; padding:3px 0; border-radius:4px; font-size:11px; line-height:1.2; }
      .kite-image-panel .kite-edit-addrow { margin-top:6px; }
      .kite-image-panel .kite-edit-add { width:100%; padding:7px; border-style:dashed; font-size:12px; }
       .kite-aux-panel { position:absolute; z-index:10003; width:300px; min-width:240px; min-height:180px; padding:16px; background:var(--bg-card); color:var(--text); border:1px solid var(--border); border-radius:8px; box-shadow:0 8px 30px rgba(0,0,0,0.5); box-sizing:border-box; font:13px/1.4 -apple-system,Segoe UI,Helvetica,Arial,"PingFang SC","Microsoft YaHei",sans-serif; }
       .kite-aux-panel .kite-aux-preview { min-height:120px; margin:4px 0 12px; display:flex; align-items:center; justify-content:center; background:rgba(0,0,0,.22); border:1px solid var(--border); border-radius:6px; overflow:hidden; color:var(--text2); text-align:center; }
       .kite-aux-panel .kite-aux-preview img { display:block; max-width:100%; max-height:180px; object-fit:contain; cursor:zoom-in; }
       .kite-aux-panel .kite-aux-hint { color:var(--text2); font-size:12px; line-height:1.6; }
       .kite-aux-panel .kite-aux-actions { display:flex; gap:8px; margin-top:12px; }
       .kite-aux-panel button { flex:1; padding:8px 10px; border:1px solid var(--border); border-radius:6px; background:var(--bg-hover); color:var(--text); cursor:pointer; }
       .kite-aux-panel .kite-panel-close { flex:0 0 auto; width:16px; height:16px; min-width:16px; padding:0; border:0; background:none; color:var(--text2); font-size:13px; line-height:16px; text-align:center; border-radius:3px; }
       .kite-aux-panel .kite-panel-close:hover { color:var(--text); background:var(--border); }
       .kite-aux-panel button:hover { border-color:var(--blue); background:var(--border); }
       .kite-aux-panel button.primary { background:rgba(var(--blue-rgb),.6); border-color:rgba(var(--blue-rgb),.8); }
       .kite-aux-panel .kite-aux-prompt { width:100%; height:130px; min-height:90px; box-sizing:border-box; resize:vertical; }
       [data-theme="light"] .kite-aux-panel { background:#fff !important; border-color:rgba(60,100,160,.18) !important; box-shadow:0 8px 32px rgba(33,102,209,.12) !important; color:#1a1a1a !important; }
       [data-theme="light"] .kite-aux-panel .kite-aux-preview, [data-theme="light"] .kite-aux-panel button { background:#f5f9ff !important; border-color:rgba(60,100,160,.15) !important; color:#1a1a1a !important; }
       .kite-chat-panel { position:absolute; z-index:10000; width:auto; min-width:240px; max-width:760px; min-height:0; padding:16px; background:var(--bg-card); color:var(--text); border:1px solid var(--border); border-radius:8px; box-shadow:0 8px 30px rgba(0,0,0,0.5); font:13px/1.4 -apple-system,Segoe UI,Helvetica,Arial,"PingFang SC","Microsoft YaHei",sans-serif; box-sizing:border-box; display:flex; flex-direction:column; }
       .kite-chat-panel .kite-chat-list { flex:1 1 auto; min-height:60px; overflow-x:auto; overflow-y:auto; display:flex; flex-direction:row; align-items:flex-start; gap:10px; padding:2px; margin-top:4px; }
       .kite-chat-group { display:flex; flex-direction:column; gap:4px; min-width:150px; flex:0 0 auto; }
       .kite-chat-item { width:100%; text-align:left; padding:8px 10px; border:1px solid var(--border); border-radius:6px; background:var(--bg-hover); color:var(--text); cursor:pointer; font:inherit; }
       .kite-dual-create-panel .kite-chat-item, .kite-dual-create-panel .kite-chat-item:hover { background: transparent; }
       .kite-chat-item:hover { background:var(--border); border-color:var(--blue); }
       .kite-chat-group-title { margin:8px 2px 2px; font-size:12px; font-weight:600; color:var(--text2); letter-spacing:1px; }
       .kite-chat-group-title:first-child { margin-top:0; }
       .kite-chat-empty { padding:14px 8px; text-align:center; color:var(--text2); line-height:1.6; }
       .kite-chat-panel .kite-panel-status { min-height:18px; margin-top:10px; color:var(--text2); font-size:12px; }
       /* ===== 改图面板：左侧两个输入小圆 ===== */
       .kite-edit-panel .kite-edit-in-port { width:14px; height:14px; left:-7px; background:var(--bg-card); border:2px solid var(--blue); z-index:5; cursor:crosshair; }
       .kite-edit-panel .kite-edit-prompt-port { top:86px; }
       .kite-edit-panel .kite-edit-images-port { top:calc(86px + 34px); border-color:#e0953f; }
       .kite-curve-in { stroke:rgba(224,149,63,.75); }
       .kite-edit-src-hint { color:var(--text2); font-weight:400; font-size:12px; }
       /* ===== 双击创建对话框（双栏：文本 | 视觉） ===== */
  .kite-dual-create-panel .kite-create-cols { display: flex; gap: 8px; min-height: 0; }
  .kite-dual-create-panel .kite-create-col { display: flex; flex-direction: column; min-width: 0; }
  .kite-dual-create-panel .kite-create-col-text { flex: 1.2; border-right: 1px solid var(--border); padding-right: 8px; }
  .kite-dual-create-panel .kite-create-col-visual { flex: 1; }
  .kite-dual-create-panel .kite-create-col-title { font-size: 12px; color: var(--text2); margin: 4px 0 6px; font-weight: 600; }
  /* 视觉栏已正式启用（此前🚧占位样式保留兼容，不再使用） */
  /* 双栏面板：加宽整体面板 */
  .kite-dual-create-panel.kite-chat-panel { min-width: 150px; width: min(450px, 90vw); }
  /* 双栏面板内：文本列表纵向排列（保持 左文本|右视觉 两列结构），列表加高20px */
  .kite-dual-create-panel .kite-chat-list { flex-direction: column; min-width: 0; min-height: 80px; overflow-y: auto; overflow-x: hidden; scrollbar-width: none; -ms-overflow-style: none; }
  .kite-dual-create-panel .kite-chat-list::-webkit-scrollbar { width: 0; height: 0; display: none; }
  /* 创建对话框本体不出现滚动条（内部列表自滚动且隐藏滚动条） */
  .kite-dual-create-panel { overflow: hidden; }
  .kite-dual-create-panel::-webkit-scrollbar { width: 0; height: 0; display: none; }
  .kite-dual-create-panel .kite-create-cols { overflow: hidden; }
  .kite-dual-create-panel .kite-chat-group { min-width: 0; width: 100%; }
  .kite-dual-create-panel .kite-chat-item { text-align: left; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .kite-dual-create-panel .kite-chat-model-settings { margin-top: 6px; border-style: dashed; color: var(--text2); }
  .kite-dual-create-panel .kite-chat-model-settings:hover { color: var(--text); border-color: var(--blue); }
   /* ===== v5 排版优化：间距体系 + 文字层级（覆盖上方默认，聚焦呼吸感与可读性） ===== */
   .kite-dual-create-panel.kite-chat-panel { padding: 14px; }
   .kite-dual-create-panel .kite-panel-header { margin-bottom: 8px; }
   .kite-dual-create-panel .kite-panel-header h3 { font-size: 14px; font-weight: 700; }
   .kite-dual-create-panel .kite-create-col-title { margin: 2px 0 8px; }
   .kite-dual-create-panel .kite-chat-list { gap: 5px; padding: 2px 0; }
   .kite-dual-create-panel .kite-chat-item { min-height: 34px; padding: 7px 10px; margin: 0 2px; border-radius: 6px; transition: background .12s ease, border-color .12s ease; background: transparent; border-color: transparent; color: var(--text); opacity: .82; }
   .kite-dual-create-panel .kite-chat-item:hover { background: rgba(255,255,255,.06); border-color: rgba(255,255,255,.14); opacity: 1; }
   .kite-dual-create-panel .kite-chat-item .ctx-icon { flex: 0 0 auto; font-size: 13px; }
   .kite-dual-create-panel .kite-chat-item .kite-item-name { font-size: 13px; font-weight: 600; color: var(--text); }
   .kite-dual-create-panel .kite-chat-latency, .kite-dual-create-panel .kite-chat-mult { font-size: 11px; font-weight: 400; opacity: .6; margin-left: 2px; }
   .kite-dual-create-panel .kite-chat-section-label { padding: 5px 12px 3px; margin: 4px 6px 2px; }
   .kite-dual-create-panel .kite-chat-divider { margin: 8px 10px; }
   .kite-dual-create-panel .kite-chat-quick-note, .kite-dual-create-panel .kite-chat-model-settings { margin-top: 8px; }
   .kite-dual-create-panel .kite-chat-empty { padding: 18px 8px; font-size: 12px; }
   .kite-dual-create-panel .kite-chat-empty .kite-empty-guide { margin-top: 10px; padding: 6px 14px; border-radius: 6px; border: 1px solid var(--blue); background: rgba(var(--blue-rgb, 33,102,209), .15); color: var(--text); font-size: 12px; cursor: pointer; }
   .kite-dual-create-panel .kite-chat-empty .kite-empty-guide:hover { background: rgba(var(--blue-rgb, 33,102,209), .3); }
   @media (prefers-reduced-motion: reduce) { .kite-dual-create-panel .kite-chat-item { transition: none; } }
   [data-theme="light"] .kite-dual-create-panel .kite-chat-latency, [data-theme="light"] .kite-dual-create-panel .kite-chat-mult { opacity: .75; }

  /* 双击弹出的三按钮工具条 */
       .kite-toolbar { position:absolute; z-index:10002; display:flex; gap:6px; padding:6px; background:var(--bg-card); border:1px solid var(--border); border-radius:8px; box-shadow:0 8px 30px rgba(0,0,0,0.5); }
       .kite-toolbar button { border:1px solid var(--border); border-radius:6px; background:var(--bg-hover); color:var(--text); padding:7px 12px; cursor:pointer; white-space:nowrap; font-size:13px; }
       .kite-toolbar button:hover { background:var(--border); border-color:var(--blue); }
      /* ===== 浅色主题适配（与对话框风格统一） ===== */
      [data-theme="light"] .kite-node { background:#fff !important; border-color:rgba(60,100,160,.18) !important; box-shadow:0 8px 32px rgba(33,102,209,.12), 0 2px 8px rgba(33,102,209,.08) !important; color:#1a1a1a !important; }
      [data-theme="light"] .kite-node-bar { background:#f5f9ff !important; border-bottom-color:rgba(60,100,160,.15) !important; }
      [data-theme="light"] .kite-node-title { color:#1a1a1a !important; }
      [data-theme="light"] .kite-node-actions button { color:#5a6b85 !important; }
      [data-theme="light"] .kite-node-actions button:hover { background:rgba(60,100,160,.12) !important; color:#333 !important; }
      [data-theme="light"] .kite-node-text { background:#fff !important; border-color:rgba(60,100,160,.18) !important; }
      [data-theme="light"] .kite-text-header { color:#1a1a1a !important; }
      [data-theme="light"] .kite-textarea { background:rgba(255,255,255,.9) !important; color:#333 !important; border-color:rgba(60,100,160,.25) !important; }
      [data-theme="light"] .kite-image-panel { background:#fff !important; border-color:rgba(60,100,160,.18) !important; box-shadow:0 8px 32px rgba(33,102,209,.12) !important; color:#1a1a1a !important; }
      [data-theme="light"] .kite-panel-header { background:#f5f9ff !important; border-bottom-color:rgba(60,100,160,.15) !important; }
      [data-theme="light"] .kite-panel-header h3 { color:#1a1a1a !important; }
      [data-theme="light"] .kite-panel-close, [data-theme="light"] .kite-text-close { color:#5a6b85 !important; }
      [data-theme="light"] .kite-panel-close:hover, [data-theme="light"] .kite-text-close:hover { background:rgba(60,100,160,.12) !important; color:#333 !important; }
      [data-theme="light"] .kite-image-panel label { color:#5a6b85 !important; }
      [data-theme="light"] .kite-image-panel input { background:rgba(255,255,255,.9) !important; color:#333 !important; border-color:rgba(60,100,160,.25) !important; }
      /* 下拉列表保持暗色系：去掉白色背景 */
      [data-theme="light"] .kite-image-panel button { background:#f5f9ff !important; border-color:rgba(60,100,160,.15) !important; color:#1a1a1a !important; }
      [data-theme="light"] .kite-image-panel button.primary { background:#2166d1 !important; border-color:#6da5ed !important; color:#fff !important; }
      [data-theme="light"] .kite-image-panel .kite-panel-status { color:#5a6b85 !important; }
      [data-theme="light"] .kite-image-panel .kite-edit-empty { border-color:rgba(60,100,160,.25) !important; color:#5a6b85 !important; }
      [data-theme="light"] .kite-image-panel .kite-edit-thumb { background:#eef3fb !important; }
      [data-theme="light"] .kite-image-panel .kite-edit-at { background:#2166d1 !important; border-color:#6da5ed !important; color:#fff !important; }
      [data-theme="light"] .kite-chat-panel { background:#fff !important; border-color:rgba(60,100,160,.18) !important; box-shadow:0 8px 32px rgba(33,102,209,.12) !important; color:#1a1a1a !important; }
      [data-theme="light"] .kite-dual-create-panel .kite-chat-item, [data-theme="light"] .kite-dual-create-panel .kite-chat-item:hover { background: transparent !important; border-color: transparent !important; color:#1a1a1a !important; }
      [data-theme="light"] .kite-dual-create-panel .kite-chat-item:hover { background: rgba(0,0,0,.05) !important; }
      [data-theme="light"] .kite-chat-group-title { color:#5a6b85 !important; }
      [data-theme="light"] .kite-chat-empty { color:#8a9bb5 !important; }
      [data-theme="light"] .kite-dual-create-panel .kite-create-col-text { border-right-color:rgba(60,100,160,.15) !important; }
      [data-theme="light"] .kite-dual-create-panel .kite-create-col-title { color:#5a6b85 !important; }
      [data-theme="light"] .kite-toolbar { background:#fff !important; border-color:rgba(60,100,160,.18) !important; box-shadow:0 8px 32px rgba(33,102,209,.12) !important; }
      [data-theme="light"] .kite-toolbar button { background:#f5f9ff !important; border-color:rgba(60,100,160,.15) !important; color:#1a1a1a !important; }
      [data-theme="light"] .kite-toolbar button:hover { background:rgba(60,100,160,.12) !important; border-color:#2166d1 !important; }
      [data-theme="light"] .kite-action-menu { background:#fff !important; border-color:rgba(60,100,160,.18) !important; box-shadow:0 8px 32px rgba(33,102,209,.12) !important; }
      [data-theme="light"] .kite-action-menu button { color:#1a1a1a !important; }
      [data-theme="light"] .kite-action-menu button:hover { background:#f5f9ff !important; }
    `;
    const style = document.createElement('style');
    style.id = 'kite-base-styles';
    style.textContent = css + `
      /* Unified ports override legacy node and panel port styles. */
      .kite-curve { stroke:rgba(91,122,156,.64) !important; stroke-width:3 !important; stroke-dasharray:10 7 !important; animation:kite-flow 1.1s linear infinite; }
      /* 悬停/删除时停止流动并切换为高亮实线 */
      .kite-curve:hover, .kite-curve.kite-link-deleting { stroke-dasharray:none !important; animation:none; }
      .kite-curve:hover { filter:drop-shadow(0 0 6px rgba(126,182,255,.65)) !important; }
      .kite-curve:hover, .kite-curve.kite-link-deleting { stroke-width:5 !important; }
      .kite-curve:hover { stroke:#7eb6ff !important; }
      .kite-curve.kite-link-deleting { stroke:#ff5a6e !important; }
      .kite-port, .kite-panel-in-port, .kite-panel-out-port, .kite-node-in-port, .kite-node-out-port, .kite-output-port { position:absolute; top:50%; width:7px; height:7px; box-sizing:content-box; padding:0; transform:translateY(-50%); border:1px solid rgba(224,230,238,.7); border-radius:50%; box-shadow:none; cursor:crosshair; z-index:6; opacity:0; pointer-events:none; transition:opacity .18s ease, transform .18s ease, background .18s ease; }
      .kite-port-in, .kite-panel-in-port, .kite-node-in-port { left:-4px; right:auto; background:rgba(126,170,145,.72); }
      .kite-port-out, .kite-panel-out-port, .kite-node-out-port, .kite-output-port { right:-4px; left:auto; background:rgba(126,155,190,.72); }
      .kite-node:hover .kite-port, .kite-image-panel:hover .kite-port, .kite-node:hover .kite-node-in-port, .kite-node:hover .kite-node-out-port, .kite-image-panel:hover .kite-panel-in-port, .kite-image-panel:hover .kite-panel-out-port, .kite-port:hover, .kite-port.dragging, .kite-node-in-port:hover, .kite-node-out-port:hover, .kite-panel-in-port:hover, .kite-panel-out-port:hover, .kite-output-port:hover, .kite-output-port.dragging { opacity:1; pointer-events:auto; }
      .kite-port:hover, .kite-port.dragging, .kite-node-in-port:hover, .kite-node-out-port:hover, .kite-panel-in-port:hover, .kite-panel-out-port:hover, .kite-output-port:hover, .kite-output-port.dragging { transform:translateY(-50%) scale(1.12); box-shadow:0 0 4px rgba(150,175,205,.45); }
      .kite-port.dragging, .kite-panel-out-port.dragging, .kite-output-port.dragging { background:#fff; }
    `;
    document.head.appendChild(style);
  }

  // ---------- 画布事件：背景点击取消选中 ----------
  function bindCanvasEvents() {
    state.canvas.addEventListener('mousedown', (e) => {
      if (e.target === state.canvas || e.target === state.svg) {
        state.canvas.querySelectorAll('.kite-node').forEach(n => n.classList.remove('selected'));
      }
    });
  }

  // ---------- 双击画布双面板：右=创建对话框 · 左=文生图 ----------
  // 说明：两个面板都挂在 canvasContent 内，随画布平移；标题栏可拖动、八方向可缩放、✕可关闭。
  // 可扩展：注册表 dualPanelBuilders，后续新分类（如视频生成）只需注册一个构造函数即可。
  // ===== 画布节点默认尺寸（private/用户设置/user_settings.json） =====
  // 每种画布模块单独保存为一个 JSON 对象；用户缩放后，后续创建的同类模块沿用该尺寸。
  const KITE_DEFAULT_SIZES_KEY = 'zf3d_kite_default_sizes_v4'; // v4：视觉面板重设计宽高（文生图400x560/图片修改380x500/提示词320x240/识图400x420）；旧尺寸记录作废
  const KITE_DEFAULT_SIZES = {
    prompt: { w: 320, h: 240, minW: 160, minH: 120 },
    imagePanel: { w: 400, h: 560, minW: 320, minH: 260 }, // 文生图/视频面板
    editPanel: { w: 380, h: 500, minW: 320, minH: 260 }, // 图片修改面板
    visionPanel: { w: 400, h: 420, minW: 320, minH: 240 }, // 识图面板
    image: { w: 360, h: 270, minW: 140, minH: 105 },
  };

  // ---- 写回共享命名空间 ----
  var __defs = {KITE_DEFAULT_SIZES: KITE_DEFAULT_SIZES, KITE_DEFAULT_SIZES_KEY: KITE_DEFAULT_SIZES_KEY, bezierPath: bezierPath, bindCanvasEvents: bindCanvasEvents, init: init, injectBaseStyles: injectBaseStyles, state: state};
  for (var __k in __defs) NS[__k] = __defs[__k];
})();
;

/* ==== app-kite-panels.js ==== */
﻿
/* ============================================================
 * app-kite-panels.js - Kite 画布模块拆分：图片面板：设置读写/控件绑定/端口连线辅助面板
 * 由 app-kitecanvas.js 自动拆分，共享 window.__KiteNS 命名空间。
 * 加载顺序：core -> panels -> vision -> nodes -> links（见 index.html）
 * ============================================================ */
(function () {
  'use strict';
  const NS = (window.__KiteNS = window.__KiteNS || {});
  // ---- 本文件引用的外部符号（由前面的文件定义）----
  const KITE_DEFAULT_SIZES = NS.KITE_DEFAULT_SIZES; // from earlier file
  const KITE_DEFAULT_SIZES_KEY = NS.KITE_DEFAULT_SIZES_KEY; // from earlier file
  const addNode = NS.addNode; // from earlier file
  const applyMediaNodeUrl = NS.applyMediaNodeUrl; // from earlier file
  const bezierPath = NS.bezierPath; // from earlier file
  const bindPanelWindow = (p) => NS.bindPanelWindow && NS.bindPanelWindow(p); // defined in nodes.js, load later
  const state = NS.state; // from earlier file
  // ---- 本文件定义的符号（文件末尾统一写回 NS）----
// _panelRefreshers, _refreshQueued, bindAuxPort, bindImageEditControls, bindImagePanelControls, bindPortLinkDrag, bindSourcePrompt, dualPanelBuilders, ensureGlobalLinkListeners, fillImageModelSelect, getKiteDefaultSize, insertAtRef, loadImagePanelSettings, nodePortCenter, normalizeDataUrl, observePanelMove, openImageAuxPanel, panelPortCenter, readFilesAsDataUrls, refreshPanelLink, refreshSourceLink, registerPanelRefresher, renderEditRows, saveImagePanelSettings, saveKiteDefaultSize, scheduleAllPanelRefresh, setImagePanelGenerating


  function getKiteDefaultSize(kind) {
    const fallback = KITE_DEFAULT_SIZES[kind] || KITE_DEFAULT_SIZES.image;
    try {
      const raw = window.UserSettings && UserSettings.get(KITE_DEFAULT_SIZES_KEY);
      const saved = typeof raw === 'string' ? JSON.parse(raw) : raw;
      const value = saved && saved[kind];
      const w = Number(value && value.w), h = Number(value && value.h);
      if (Number.isFinite(w) && Number.isFinite(h)) {
        return { w: Math.max(fallback.minW, Math.round(w)), h: Math.max(fallback.minH, Math.round(h)) };
      }
    } catch (e) {}
    return { w: fallback.w, h: fallback.h };
  }
  function saveKiteDefaultSize(kind, width, height) {
    const fallback = KITE_DEFAULT_SIZES[kind];
    if (!fallback || !window.UserSettings) return;
    const w = Math.max(fallback.minW, Math.round(Number(width) || 0));
    const h = Math.max(fallback.minH, Math.round(Number(height) || 0));
    if (!w || !h) return;
    try {
      const raw = UserSettings.get(KITE_DEFAULT_SIZES_KEY);
      const sizes = typeof raw === 'string' ? JSON.parse(raw) : (raw || {});
      sizes[kind] = { w, h };
      UserSettings.set(KITE_DEFAULT_SIZES_KEY, JSON.stringify(sizes));
    } catch (e) {}
  }

  // ===== 文生图设置持久化（private/用户设置/user_settings.json，localStorage 仅作缓存）=====
  // 键: zf3d_image_w / zf3d_image_h / zf3d_image_model（与设置面板 renderImageModelSelect 共用 zf3d_image_model）
  function loadImagePanelSettings(panel) {
    try {
      var w = UserSettings.get('zf3d_image_w'); var h = UserSettings.get('zf3d_image_h');
      if (w) panel.querySelector('.kite-panel-width').value = w;
      if (h) panel.querySelector('.kite-panel-height').value = h;
    } catch (e) {}
  }
  function saveImagePanelSettings(panel) {
    try {
      UserSettings.set('zf3d_image_w', String(panel.querySelector('.kite-panel-width').value || '1024'));
      UserSettings.set('zf3d_image_h', String(panel.querySelector('.kite-panel-height').value || '1024'));
      UserSettings.set('zf3d_image_model', panel.querySelector('.kite-panel-model').value || '');
    } catch (e) {}
  }

  function bindImagePanelControls(panel) {
    const widthInput = panel.querySelector('.kite-panel-width');
    const heightInput = panel.querySelector('.kite-panel-height');
    // 视频选项（时长/帧率）：仅在生成类型为视频时显示
    const mediaTypeSel = panel.querySelector('.kite-panel-media-type');
    const videoOpts = panel.querySelector('.kite-video-opts');
    function syncVideoOpts() {
      if (videoOpts) videoOpts.style.display = (mediaTypeSel && mediaTypeSel.value === 'video') ? '' : 'none';
    }
    if (mediaTypeSel && videoOpts) {
      mediaTypeSel.addEventListener('change', syncVideoOpts);
      syncVideoOpts();
    }
    const swapButton = panel.querySelector('.kite-panel-swap-size');
    if (swapButton && widthInput && heightInput) {
      swapButton.addEventListener('click', () => {
        const width = widthInput.value;
        widthInput.value = heightInput.value;
        heightInput.value = width;
        swapButton.classList.remove('kite-size-swapped');
        requestAnimationFrame(() => swapButton.classList.add('kite-size-swapped'));
      });
    }
    // ⤢ 自适应尺寸：读取参考图（修改面板）或原图的实际像素，自动填入宽高输入框
    const fitBtn = panel.querySelector('.kite-fit-size-btn');
    if (fitBtn && widthInput && heightInput) {
      fitBtn.addEventListener('click', async () => {
        const status = panel.querySelector('.kite-panel-status');
        const prevText = status ? status.textContent : '';
        // 来源优先级：修改面板连入的参考图 > 面板连线图片节点 > 最近查看的图片
        let srcs = [];
        try { srcs = (typeof panel.collectEditInputs === 'function') ? (panel.collectEditInputs().images || []) : []; } catch (e) {}
        if (!srcs.length && panel._imageNodes && panel._imageNodes.length) {
          srcs = panel._imageNodes.map(id => { const nd = state.nodes.get(id); const img = nd && nd.el && nd.el.querySelector('.kite-node-media img'); return img ? img.src : ''; }).filter(Boolean);
        }
        if (!srcs.length && panel._imageNode && state.nodes.has(panel._imageNode.id)) {
          const nd = state.nodes.get(panel._imageNode.id);
          const img = nd && nd.el && nd.el.querySelector('.kite-node-media img');
          if (img && img.src) srcs = [img.src];
        }
        if (!srcs.length && window.ImageViewer && ImageViewer._lastUrl) srcs = [ImageViewer._lastUrl];
        if (!srcs.length) {
          if (status) status.textContent = '请先连入参考图或先生成一张图片';
          return;
        }
        fitBtn.disabled = true;
        try {
          const dims = await Promise.all(srcs.slice(0, 6).map(src => new Promise(resolve => {
            const im = new Image();
            im.onload = () => resolve({ w: im.naturalWidth, h: im.naturalHeight });
            im.onerror = () => resolve(null);
            im.src = src;
          })));
          const ok = dims.filter(Boolean);
          if (!ok.length) throw new Error('无法读取图片尺寸');
          // 多张取最大值；单张取原图像素
          const w = Math.max(...ok.map(d => d.w));
          const h = Math.max(...ok.map(d => d.h));
          const cw = Math.min(4096, Math.max(64, Math.round(w)));
          const ch = Math.min(4096, Math.max(64, Math.round(h)));
          widthInput.value = String(cw);
          heightInput.value = String(ch);
          if (status) status.textContent = '已按图片实际尺寸填充：' + cw + '×' + ch;
        } catch (err) {
          if (status) status.textContent = err.message || '读取图片尺寸失败';
        } finally {
          fitBtn.disabled = false;
          if (status) setTimeout(() => { if (status.textContent.indexOf('已按图片实际尺寸') === 0 || status.textContent === '请先连入参考图或先生成一张图片') status.textContent = prevText; }, 3500);
        }
      });
    }
  }

  function setImagePanelGenerating(panel, generating, message) {
    const status = panel.querySelector('.kite-panel-status');
    const button = panel.querySelector('.kite-panel-generate');
    panel.classList.toggle('kite-panel-generating', generating);
    if (button) button.disabled = generating;
    if (status) status.textContent = message || (generating ? '正在渲染图片...' : '');
  }
  // ===== 图片修改面板：多图导入 + 按视觉顺序编号（上→下、左→右）+ @图片N 引用 =====
  function normalizeDataUrl(value) {
    return String(value || '');
  }
  function insertAtRef(promptEl, n) {
    var el = promptEl;
    var tag = '@图片' + n;
    var pos = (el && typeof el.selectionStart === 'number') ? el.selectionStart : (el ? el.value.length : 0);
    if (el) {
      var before = el.value.slice(0, pos), after = el.value.slice(pos);
      var glue = (!before || /[\s，。,、]$/.test(before)) ? '' : '';
      el.value = before + glue + tag + after;
      try { el.focus(); el.setSelectionRange(pos + tag.length, pos + tag.length); } catch (e2) {}
    }
  }
  function renderEditRows(panel) {
    var rowsBox = panel.querySelector('.kite-edit-rows');
    var countLabel = panel.querySelector('.kite-edit-count');
    var srcs = panel._editImages || [];
    var html = '';
    for (var i = 0; i < srcs.length; i++) {
      html += '<div class="kite-edit-row" draggable="true">'
        + '<img class="kite-edit-thumb" alt="参考图' + (i + 1) + '" title="双击放大查看（图片' + (i + 1) + '）">'
        + '<span class="kite-edit-num">图片' + (i + 1) + '</span>'
        + '<button type="button" class="kite-edit-at" title="在提示词光标处插入引用">@</button>'
        + '<button type="button" class="kite-edit-del" title="移除此图">✕</button></div>';
    }
    if (!srcs.length) {
      html = '<div class="kite-edit-empty">点击下方按钮导入 1~8 张图片<br>按 上→下、左→右 的选择顺序自动编号<br>提示词中用 @图片N 引用对应图片</div>';
    }
    rowsBox.innerHTML = html;
    var thumbs = rowsBox.querySelectorAll('.kite-edit-thumb');
    for (var t = 0; t < thumbs.length; t++) {
      thumbs[t].src = srcs[t];
      thumbs[t].addEventListener('dblclick', function (e) {
        e.preventDefault(); e.stopPropagation();
        if (window.ImageViewer) ImageViewer.show(e.target.src);
      });
    }
    Array.prototype.forEach.call(rowsBox.querySelectorAll('.kite-edit-row'), function (row, idx) {
      row.querySelector('.kite-edit-at').addEventListener('click', function () {
        insertAtRef(panel.querySelector('.kite-panel-prompt'), idx + 1);
      });
      row.querySelector('.kite-edit-del').addEventListener('click', function () {
        panel._editImages.splice(idx, 1); renderEditRows(panel);
      });
      row.addEventListener('dragstart', function (e) { panel._dragEditIndex = idx; try { e.dataTransfer.setData('text/plain', String(idx)); } catch (e2) {} });
      row.addEventListener('dragover', function (e) { e.preventDefault(); });
      row.addEventListener('drop', function (e) {
        e.preventDefault();
        var from = (typeof panel._dragEditIndex === 'number') ? panel._dragEditIndex : parseInt(e.dataTransfer.getData('text/plain'), 10);
        var to = idx;
        panel._dragEditIndex = null;
        if (isNaN(from) || from === to || from < 0 || from >= srcs.length) return;
        var moved = panel._editImages.splice(from, 1)[0];
        panel._editImages.splice(to, 0, moved);
        renderEditRows(panel);
      });
    });
    if (countLabel) {
      countLabel.textContent = srcs.length ? ('共 ' + srcs.length + ' 张：' + srcs.map(function (_, i2) { return '图片' + (i2 + 1); }).join(' ')) : '';
    }
  }
  function readFilesAsDataUrls(files, panel) {
    var list = Array.prototype.slice.call(files || []).filter(function (f) { return f.type && f.type.indexOf('image/') === 0; }).slice(0, 8);
    if (!list.length) return;
    var pending = list.length;
    Array.prototype.forEach.call(list, function (file) {
      var reader = new FileReader();
      reader.onload = function () {
        try { panel._editImages.push(normalizeDataUrl(reader.result)); } catch (e) {}
        pending--;
        if (pending <= 0) renderEditRows(panel);
      };
      reader.onerror = function () { pending--; if (pending <= 0) renderEditRows(panel); };
      reader.readAsDataURL(file);
    });
  }
  function bindImageEditControls(panel) {
    panel._editImages = [];
    panel._dragEditIndex = null;
    var fileInput = panel.querySelector('.kite-edit-file');
    var addBtn = panel.querySelector('.kite-edit-add');
    addBtn.addEventListener('click', function () { fileInput.value = ''; fileInput.click(); });
    fileInput.addEventListener('change', function () { readFilesAsDataUrls(fileInput.files, panel); });
    panel.querySelector('.kite-edit-clear').addEventListener('click', function () { panel._editImages = []; renderEditRows(panel); });
    var promptEl = panel.querySelector('.kite-panel-prompt');
    ['paste', 'drop'].forEach(function (type) {
      promptEl.addEventListener(type, function (ev) {
        var dt = ev.clipboardData || ev.dataTransfer;
        if (dt && dt.files && dt.files.length) {
          ev.preventDefault();
          readFilesAsDataUrls(dt.files, panel);
          setTimeout(function(){ renderEditRows(panel); }, 350);
        }
      });
    });
    renderEditRows(panel);
  }
  // ===== 视觉模型联动：从 Models.list 的 imageGen 模型动态填充下拉（与设置面板/对话面板一致）=====
  function fillImageModelSelect(select) {
    var saved = '';
    try { saved = UserSettings.get('zf3d_image_model') || ''; } catch (e) {}
    var html = '<option value="pollinations">Pollinations（免费默认）</option><option value="siliconflow">SiliconFlow</option><option value="zhipu">智谱 GLM</option>';
    var list = [];
    try { list = (window.Models && Models.list ? Models.list : []).filter(function (m) { return m.imageGen; }); } catch (e) {}
    list.forEach(function (m) {
      var value = m.modelId || m.id || '';
      html += '<option value="' + String(value).replace(/"/g, '&quot;') + '">' + String(m.name || value).replace(/[<>&]/g, function (c) { return ({ '<': '&lt;', '>': '&gt;', '&': '&amp;' })[c]; }) + '</option>';
    });
    select.innerHTML = html;
    if (saved) {
      select.value = saved;
      // 视觉模型后来才加上/改名导致保存值不在列表里时，补一个选项避免丢失
      if (select.value !== saved) {
        var opt = document.createElement('option');
        opt.value = saved; opt.textContent = saved;
        select.appendChild(opt); select.value = saved;
      }
    }
  }
  // ---------- 面板 ↔ 图片节点的持久连线 ----------
  // 连线两端始终贴住：面板右侧小圆点 和 图片节点左侧小圆点，随面板/节点移动实时更新
  function panelPortCenter(panel) {
    const host = panel.offsetParent || state.canvas;
    const pr = panel.getBoundingClientRect(), hr = host.getBoundingClientRect();
    return { x: pr.right - hr.left, y: pr.top - hr.top + pr.height / 2 };
  }
  function nodePortCenter(node, side) {
    // 修复：统一用 getBoundingClientRect 换算到画布坐标系（考虑画布平移/缩放），保证连线端点贴住小圆点
    if (node && node.el && state.canvas) {
      const hr = state.canvas.getBoundingClientRect();
      const nr = node.el.getBoundingClientRect();
      const x = side === 'in' ? nr.left - hr.left : nr.right - hr.left;
      return { x, y: nr.top - hr.top + nr.height / 2 };
    }
    return side === 'in'
      ? { x: node.x, y: node.y + node.h / 2 }
      : { x: node.x + node.w, y: node.y + node.h / 2 };
  }
  function refreshPanelLink(panel) {
    const path = panel._linkPath;
    const node = panel._imageNode;
    // 【修复】节点被删除时立即清掉残留连线，而不是默默不刷新
    if (path && (!node || !state.nodes.has(node.id) || !document.body.contains(panel))) {
      path.remove(); panel._linkPath = null; panel._imageNode = null;
      return;
    }
    if (!path || !node) return;
    const a = panelPortCenter(panel);
    const b = nodePortCenter(state.nodes.get(node.id), 'in');
    path.setAttribute('d', bezierPath(a.x, a.y, b.x, b.y));
  }
  function refreshSourceLink(panel) {
    const path = panel._sourceLinkPath;
    const node = panel._sourceNode;
    // 【修复】来源节点或面板被关闭时立即清理连线
    if (path && (!node || !state.nodes.has(node.id) || !panel.isConnected)) {
      path.remove(); panel._sourceLinkPath = null; panel._sourceNode = null;
      if (typeof panel._sourcePromptCleanup === 'function') panel._sourcePromptCleanup();      return;
    }
    if (!path || !node) return;
    const a = nodePortCenter(node, 'out');
    const pr = panel.getBoundingClientRect();
    const hr = (panel.offsetParent || state.canvas).getBoundingClientRect();
    const b = { x: pr.left - hr.left, y: pr.top - hr.top + pr.height / 2 };
    path.setAttribute('d', bezierPath(a.x, a.y, b.x, b.y));
  }
  function bindSourcePrompt(panel, sourceNode, sourceLinkPath) {
    const prompt = panel.querySelector('.kite-panel-prompt');
    if (!prompt || !sourceNode) return;
    panel._sourceNode = sourceNode;
    panel._sourceLinkPath = sourceLinkPath || null;
    prompt.value = sourceNode.text || '';
    prompt.disabled = true;
    prompt.title = '此提示词由关联的提示词节点提供';
    const sourceInput = sourceNode.el.querySelector('.kite-textarea');
    const syncPrompt = () => { prompt.value = sourceNode.text || ''; };
    if (sourceInput) sourceInput.addEventListener('input', syncPrompt);
    panel._sourcePromptCleanup = () => {
      if (sourceInput) sourceInput.removeEventListener('input', syncPrompt);
      if (panel._sourceLinkPath) { panel._sourceLinkPath.remove(); panel._sourceLinkPath = null; }
      panel._sourcePromptCleanup = null; // 防止重复触发
    };
    refreshSourceLink(panel);
  }
  // 面板被拖动/缩放时刷新连线（bindPanelWindow 内部会改 left/top/width/height）
  // 【重构】统一注册中心：全局只挂 1 个 rAF 节流的 mousemove + 缩放/平移/resize 监听，
  // 所有面板的连线刷新函数集中到这里，替代原来每个面板各挂一个监听器的做法。
  const _panelRefreshers = new Set();
  let _refreshQueued = false;
  function scheduleAllPanelRefresh() {
    if (_refreshQueued) return;
    _refreshQueued = true;
    requestAnimationFrame(() => {
      _refreshQueued = false;
      _panelRefreshers.forEach(fn => { try { fn(); } catch (e) {} });
    });
  }
  function registerPanelRefresher(panel, fn) {
    _panelRefreshers.add(fn);
    if (!panel) return fn;
    panel._unregisterPanelRefresher = () => _panelRefreshers.delete(fn);
    return fn;
  }
  // 全局初始化一次（懒加载，首次注册时挂监听）
  function ensureGlobalLinkListeners() {
    if (ensureGlobalLinkListeners._done) return;
    ensureGlobalLinkListeners._done = true;
    document.addEventListener('mousemove', scheduleAllPanelRefresh);
    window.addEventListener('resize', scheduleAllPanelRefresh);
    // 滚轮缩放 / 触摸板滚动：画布 transform 变化后统一刷新所有连线
    const canvasHost = document.getElementById('canvasContent') || document.body;
    canvasHost.addEventListener('wheel', () => {
      scheduleAllPanelRefresh();
      // 再补两帧，覆盖惯性滚动结束后位置
      setTimeout(scheduleAllPanelRefresh, 60);
      setTimeout(scheduleAllPanelRefresh, 180);
    }, { passive: true });
    // 平移通常由 pointer 拖拽完成，mousemove 已覆盖；touch 结束也兜底一次
    canvasHost.addEventListener('touchend', scheduleAllPanelRefresh, { passive: true });

    // ---------- 连线交互：右键/Alt+点击 删除任意连线（含视觉面板连线），悬停高亮走 CSS ----------
    const svgEl = state.svg;
    function deleteLinkPath(p) {
      if (!p || !p.parentNode) return;
      // 清理节点引用
      const f = p.dataset && p.dataset.from, t = p.dataset && p.dataset.to;
      [f, t].forEach(id => {
        if (!id || id === 'panel') return;
        const n = state.nodes.get(id);
        if (n && n._nodeLinks) n._nodeLinks = n._nodeLinks.filter(x => x !== p);
      });
      // 面板持有的连线引用
      document.querySelectorAll('.kite-image-panel').forEach(pl => {
        if (pl._linkPath === p) pl._linkPath = null;
        if (pl._sourceLinkPath === p) pl._sourceLinkPath = null;
        if (pl._visionLinkPath === p) pl._visionLinkPath = null;
        if (Array.isArray(pl._visionSources)) pl._visionSources = pl._visionSources.filter(s => s.id !== f);
      });
      p.remove();
    }
    function showLinkMenu(e, p) {
      e.preventDefault(); e.stopPropagation();
      svgEl.querySelectorAll('.kite-link-menu').forEach(m => m.remove());
      const menu = document.createElement('div');
      menu.className = 'kite-link-menu';
      menu.innerHTML = '<button type="button" data-act="del">🗑️ 删除连线</button>';
      menu.querySelector('button').addEventListener('click', () => { deleteLinkPath(p); menu.remove(); });
      document.body.appendChild(menu);
      menu.style.left = Math.min(e.clientX, window.innerWidth - 140) + 'px';
      menu.style.top = Math.min(e.clientY, window.innerHeight - 60) + 'px';
      setTimeout(() => {
        const dismiss = ev => { if (!menu.contains(ev.target)) { menu.remove(); document.removeEventListener('mousedown', dismiss); } };
        document.addEventListener('mousedown', dismiss);
      }, 0);
    }
    svgEl.addEventListener('contextmenu', e => {
      const p = e.target.closest && e.target.closest('.kite-curve');
      if (!p) return;
      showLinkMenu(e, p);
    });
    svgEl.addEventListener('mousedown', e => {
      const p = e.target.closest && e.target.closest('.kite-curve');
      if (!p || !e.altKey || e.button !== 0) return;
      e.preventDefault(); e.stopPropagation();
      deleteLinkPath(p);
    });
  }
  function observePanelMove(panel) {
    ensureGlobalLinkListeners();
    const refresh = () => {
      if (document.body.contains(panel)) {
        refreshPanelLink(panel);
        refreshSourceLink(panel);
      } else {
        if (panel._unregisterPanelRefresher) panel._unregisterPanelRefresher();
      }
    };
    registerPanelRefresher(panel, refresh);
    panel._linkObserver = refresh; // 兼容旧的移除逻辑
    scheduleAllPanelRefresh();
  }

  // 从文生图面板两侧端口拉出辅助面板：左侧编辑/创建提示词；右侧(查看)统一改为打开浮动图片查看窗。
  function openImageAuxPanel(kind, imagePanel, host, clientX, clientY) {
    // 图片查看：与其他图片面板统一，直接弹出右侧浮动小图查看窗（可拖拽/调尺寸/记忆）
    if (kind === 'viewer') {
      if (window.ImageViewer) ImageViewer.show(ImageViewer._lastUrl);
      return null;
    }    const old = host.querySelector('.kite-aux-panel[data-aux-kind="' + kind + '"]');
    if (old) old.remove();
    const panel = document.createElement('section');
    panel.className = 'kite-aux-panel';
    panel.dataset.auxKind = kind;
    const title = '✎ 提示词';
    {
      const initial = imagePanel.querySelector('.kite-panel-prompt').value || '';
      panel.innerHTML = '<div class="kite-panel-header"><h3>' + title + '</h3><button type="button" class="kite-panel-close" title="关闭">✕</button></div>' +
        '<label>提示词内容</label><textarea class="kite-textarea kite-aux-prompt" placeholder="输入图片描述或创作提示词"></textarea>' +
        '<div class="kite-aux-hint">创建后会在画布上生成一个提示词节点，可继续连接到文生图面板。</div>' +
        '<div class="kite-aux-actions"><button type="button" class="kite-aux-cancel">取消</button><button type="button" class="primary kite-aux-create">创建提示词</button></div>';
      panel.querySelector('.kite-aux-prompt').value = initial;
      panel.querySelector('.kite-aux-create').addEventListener('click', () => {
        const text = panel.querySelector('.kite-aux-prompt').value.trim();
        if (!text) { panel.querySelector('.kite-aux-hint').textContent = '请输入提示词内容'; return; }
        const hr = host.getBoundingClientRect();
        const pr = panel.getBoundingClientRect();
        addNode({ type: 'text', text, x: clientX - hr.left - pr.width - 40, y: clientY - hr.top - 80 });
        panel.remove();
      });
      panel.querySelector('.kite-aux-cancel').addEventListener('click', () => panel.remove());
    }
    const hr = host.getBoundingClientRect();
    // 统一管线：对话框/面板直接出现在鼠标释放的位置（视口坐标转画布坐标）
    panel.style.left = Math.max(8, clientX - hr.left) + 'px';
    panel.style.top = Math.max(8, clientY - hr.top) + 'px';
    host.appendChild(panel);
    ['mousedown', 'click', 'dblclick'].forEach(type => panel.addEventListener(type, e => e.stopPropagation()));
    panel.querySelector('.kite-panel-close').addEventListener('click', () => panel.remove());
    bindPanelWindow(panel);
    return panel;
  }

  // ========= 统一端口拉线管线 =========
  // 已抽离为独立文件 public/js/app-kiteportlink.js（window.KitePortLink）。
  // 端口拉线交互统一调用 KitePortLink.bind(port, onRelease)。
  function bindPortLinkDrag(port, onRelease) {
    if (!(window.KitePortLink && typeof KitePortLink.bind === 'function')) {
      console.warn('[KiteCanvas] 缺少 app-kiteportlink.js，端口拉线功能不可用');
      return;
    }
    KitePortLink.bind(port, onRelease);
  }

  function bindAuxPort(port, kind, imagePanel, host) {
    bindPortLinkDrag(port, (_p, _canvasPos, vp) => {
      openImageAuxPanel(kind, imagePanel, host, vp.x, vp.y);
    });
  }

  const dualPanelBuilders = new Map([
    ['image', function (host, anchor, origin) {
      const panel = document.createElement('section');
      panel.className = 'kite-image-panel';
      panel.innerHTML = `<div class="kite-panel-header"><h3>🖼️ 文生图</h3><button type="button" class="kite-panel-close" title="关闭">✕</button></div>
        <label>提示词</label><textarea class="kite-textarea kite-panel-prompt" style="height:76px;min-height:76px;resize:vertical" placeholder="描述你想生成的图片或视频"></textarea>
        <label>生成类型</label><select class="kite-panel-media-type"><option value="image">🖼️ 图片</option><option value="video">🎬 视频</option></select>
        <div class="kite-video-opts" style="display:none">
          <label>视频时长 / 帧率</label><div class="kite-size-row"><div><input class="kite-panel-duration" type="number" min="1" max="30" step="0.5" value="5" title="时长（秒）" aria-label="时长秒"></div><span style="align-self:center;color:#889;font-size:12px;">秒 ·</span><div><input class="kite-panel-fps" type="number" min="4" max="60" step="1" value="30" title="帧率 FPS" aria-label="帧率"></div><span style="align-self:center;color:#889;font-size:12px;">FPS</span></div>
        </div>
        <label>尺寸</label><div class="kite-size-row"><div><input class="kite-panel-width" type="number" min="64" max="4096" value="1024" aria-label="宽度"></div><button type="button" class="kite-panel-swap-size" title="反转宽高比" aria-label="反转宽高比"><span></span></button><div><input class="kite-panel-height" type="number" min="64" max="4096" value="1024" aria-label="高度"></div></div>
        <button type="button" class="kite-fit-size-btn" title="读取参考图/原图的实际像素，自动填入宽高">⤢ 自适应尺寸</button>
        <label>大模型</label><select class="kite-panel-model"></select>
        <div class="kite-panel-status"></div><div class="kite-panel-actions"><button type="button" class="kite-panel-cancel">取消</button><button type="button" class="primary kite-panel-generate">生成</button></div>`;
      const panelSize = getKiteDefaultSize('imagePanel');
      panel.style.left = anchor.x + 'px';
      panel.style.top = anchor.y + 'px';
      panel.style.width = panelSize.w + 'px';
      panel.style.height = panelSize.h + 'px';
      panel.dataset.kiteSizeKind = 'imagePanel';
      host.appendChild(panel);
      bindPanelWindow(panel);
      loadImagePanelSettings(panel);
      bindImagePanelControls(panel);
      fillImageModelSelect(panel.querySelector('.kite-panel-model'));
      // Models 异步加载完成后再补填一次视觉模型
      if (window.Models && !Models._loaded && typeof Models.load === 'function') {
        Models.load().then(function () { fillImageModelSelect(panel.querySelector('.kite-panel-model')); }).catch(function () {});
      }
      // 右侧输出小圆点：拖出一条线，松开后在落点创建图片节点（并与面板建立持久连线，两端贴住小圆点）
      const promptPort = document.createElement('div');
      promptPort.className = 'kite-port kite-port-in kite-panel-in-port';
      promptPort.title = '拖出以创建提示词面板';
      panel.appendChild(promptPort);
      bindAuxPort(promptPort, 'prompt', panel, host);
      const outPort = document.createElement('div');
      outPort.className = 'kite-port kite-port-out kite-panel-out-port';
      outPort.title = '拖出以打开图片查看面板';
      panel.appendChild(outPort);
      bindAuxPort(outPort, 'viewer', panel, host);
      // 【重构】右侧输出端口统一走 KitePortLink 管线（bindAuxPort 已绑定查看面板），
      // 不再叠加自写 mousedown 拖线，避免一次按下同时触发「打开查看器」和「创建图片节点」的双重行为。
      // 建立/重建 面板->图片节点 的持久连线（左侧贴节点入点小圆点，右侧贴面板出点小圆点）
      function createPanelLink(pnl, imgNode) {
        if (pnl._linkPath) { pnl._linkPath.remove(); pnl._linkPath = null; }
        const p2 = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        p2.setAttribute('class', 'kite-curve');
        p2.dataset.from = 'panel';
        p2.dataset.to = imgNode.id;
        state.svg.appendChild(p2);
        pnl._linkPath = p2;
        pnl._imageNode = imgNode;
        if (!pnl._linkObserver) observePanelMove(pnl);
        refreshPanelLink(pnl);
      }
      panel.createPanelLink = createPanelLink;
      // 关闭面板时同时移除它的连线
      function closePanel() {
        saveImagePanelSettings(panel);
        if (panel._linkPath) { panel._linkPath.remove(); panel._linkPath = null; }
        if (panel._unregisterPanelRefresher) { panel._unregisterPanelRefresher(); panel._unregisterPanelRefresher = null; }
        panel.remove();
      }
      panel.querySelector('.kite-panel-close').addEventListener('click', closePanel);
      panel.querySelector('.kite-panel-cancel').addEventListener('click', closePanel);
      // 生成：若有连线媒体节点则更新它，否则在面板右侧创建（图片/视频由下拉决定）
      panel.querySelector('.kite-panel-generate').addEventListener('click', () => {
        const prompt = panel.querySelector('.kite-panel-prompt').value.trim();
        const width = Math.max(64, Number(panel.querySelector('.kite-panel-width').value) || 1024);
        const height = Math.max(64, Number(panel.querySelector('.kite-panel-height').value) || 1024);
        const model = panel.querySelector('.kite-panel-model').value;
        const mediaTypeSel = panel.querySelector('.kite-panel-media-type');
        const mediaType = mediaTypeSel ? mediaTypeSel.value : 'image';
        const durationInput = panel.querySelector('.kite-panel-duration');
        const fpsInput = panel.querySelector('.kite-panel-fps');
        const vDuration = Math.max(1, Number(durationInput && durationInput.value) || 5);
        const vFps = Math.max(4, Math.round(Number(fpsInput && fpsInput.value) || 30));
        const status = panel.querySelector('.kite-panel-status');
        saveImagePanelSettings(panel); // 生成时也记住本次设置
        if (!prompt) { status.textContent = '请输入提示词'; return; }
        // 【移除视频生成确认弹窗】直接生成，不再弹确认

        // 未拖出连线时：自动在面板右侧创建结果节点并连线（保持与生成尺寸一致的宽高比）
        if (!panel._imageNode || !state.nodes.has(panel._imageNode.id)) {
          const pr = panel.getBoundingClientRect();
          const hr = host.getBoundingClientRect();
          const nx = pr.left - hr.left + pr.width + 60, ny = pr.top - hr.top + 40;
          const imgNode = addNode({ type: mediaType === 'video' ? 'video' : 'image', src: '', prompt: '', x: nx, y: ny, pending: true, ratio: width / height });
          createPanelLink(panel, imgNode);
        }
        const targetNode = panel._imageNode;
        targetNode.ratio = width / height; // 节点比例与面板一致
        setImagePanelGenerating(panel, true, mediaType === 'video' ? '正在生成视频（可能需要较长时间）...' : '');
        if (mediaType === 'video') {
          // 视频生成：走 video_gen 后端
          const vPayload = { action: 'generate', prompt, size: width + 'x' + height, model, duration: vDuration, fps: vFps };
          let vResult;
          try { vResult = window.Tools && Tools._callToolApi ? Tools._callToolApi('video_gen', vPayload, '双击菜单文生视频') : null; } catch (e) { vResult = null; }
          if (!vResult || typeof vResult.then !== 'function') { setImagePanelGenerating(panel, false, '当前无法调用视频生成接口'); return; }
          vResult.then(data => {
            let url = data && (data.url || (data.data && (data.data.url || ((data.data.videos || [])[0] || {}).url)));
            if (!url && data && data.videos && data.videos[0]) url = data.videos[0].url;
            if (url) {
              applyMediaNodeUrl(targetNode.id, url, prompt, 'video');
              refreshPanelLink(panel);
              setImagePanelGenerating(panel, false, '视频生成完成');
              // 统一输出：生成完成后右侧浮动查看窗同步显示
              if (window.ImageViewer && ImageViewer.show) { try { ImageViewer.show(url); } catch (e) {} }
            } else setImagePanelGenerating(panel, false, (data && data.error) || '视频生成失败');
          }).catch(() => { setImagePanelGenerating(panel, false, '视频生成失败'); });
          return;
        }
        const payload = { action: 'generate', prompt, size: width + 'x' + height, model };
        let result;
        try { result = window.Tools && Tools._callToolApi ? Tools._callToolApi('image_gen', payload, '双击菜单文生图') : null; } catch (e) { result = null; }
        if (!result || typeof result.then !== 'function') { setImagePanelGenerating(panel, false, '当前无法调用生图接口'); return; }
        result.then(data => {
          const url = data && (data.url || (data.data && data.data.url) || (data.result && data.result.url));
          if (url) {
            applyMediaNodeUrl(targetNode.id, url, prompt, 'image');
            refreshPanelLink(panel);
            setImagePanelGenerating(panel, false, '生成完成');
            // 统一输出：生成完成后右侧浮动查看窗同步显示
            if (window.ImageViewer) ImageViewer.show(url);
          } else setImagePanelGenerating(panel, false, (data && data.error) || '生成失败');
        }).catch(() => { setImagePanelGenerating(panel, false, '生成失败'); });
      });
      return panel;
    }],
    // ===== 替换面板：双栏「创建对话框」（左=文本 模型列表，右=视觉 功能项） =====
    // 文本栏：文本类大模型（点击即在双击点创建对话框）；视觉栏：文生图 / 提示词 / 图片查看
    ['chat', function (host, anchor, origin) {
      const panel = document.createElement('section');
      panel.className = 'kite-chat-panel kite-dual-create-panel';
      panel.innerHTML = `<div class="kite-panel-header"><h3><svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" style="vertical-align:-2px;margin-right:7px" aria-hidden="true"><path d="M9.937 15.5A2 2 0 0 0 8.5 14.063l-6.135-1.582a.5.5 0 0 1 0-.962L8.5 9.936A2 2 0 0 0 9.937 8.5l1.582-6.135a.5.5 0 0 1 .963 0L14.063 8.5A2 2 0 0 0 15.5 9.937l6.135 1.581a.5.5 0 0 1 0 .964L15.5 14.063a2 2 0 0 0-1.437 1.437l-1.582 6.135a.5.5 0 0 1-.963 0z"/><path d="M20 3v4"/><path d="M22 5h-4"/></svg>创建对话框</h3><button type="button" class="kite-panel-close" title="关闭">✕</button></div>
        <div class="kite-create-cols">
          <div class="kite-create-col kite-create-col-text">
            <div class="kite-create-col-title" style="display:flex;align-items:center;justify-content:space-between;"><span></span></div>
            <div class="kite-team-row" style="display:flex;align-items:center;gap:5px;padding:4px 10px 6px;border-bottom:1px solid rgba(122,90,248,.18);">
              <span title="协作师组队：选 ≥2 人后输入一句话任务，点「派出」自动建组开 N 个协作窗" style="font-size:12px;user-select:none;flex:0 0 auto;">👥</span>
              <button type="button" class="kite-tc-minus" title="减少协作师人数" style="flex:0 0 auto;width:22px;height:22px;border-radius:6px;border:1px solid rgba(122,90,248,.45);background:rgba(74,108,247,.12);color:#c9b8ff;font-size:14px;line-height:1;cursor:pointer;">−</button>
              <span class="kite-tc-n" style="flex:0 0 auto;min-width:18px;text-align:center;font-size:13px;font-weight:700;color:#c9b8ff;user-select:none;">2</span>
              <button type="button" class="kite-tc-plus" title="增加协作师人数（2~10；≥2 即组队模式）" style="flex:0 0 auto;width:22px;height:22px;border-radius:6px;border:1px solid rgba(122,90,248,.45);background:rgba(74,108,247,.12);color:#c9b8ff;font-size:14px;line-height:1;cursor:pointer;">＋</button>
              <input type="text" class="kite-team-task" placeholder="组队任务一句话…" style="flex:1 1 auto;display:none;min-width:0;height:24px;border-radius:6px;border:1px solid rgba(122,90,248,.35);background:rgba(10,12,20,.55);color:#e6e6f0;font-size:12px;padding:0 8px;outline:none;">
              <button type="button" class="kite-team-go" style="flex:0 0 auto;display:none;height:24px;padding:0 10px;border-radius:6px;border:1px solid rgba(122,90,248,.55);background:rgba(122,90,248,.28);color:#fff;font-size:12px;font-weight:700;cursor:pointer;white-space:nowrap;">派出</button>
            </div>
            <div class="kite-chat-list"></div>
          </div>
        </div>`;
      panel.style.left = anchor.x + 'px';
      panel.style.top = anchor.y + 'px';
      // ===== 尺寸记忆（private/用户设置/user_settings.json，关闭智能体后仍保留）=====
      // 只记忆宽度；高度由按钮内容自然撑开，避免模型数量变化后出现空白或裁切。
      try {
        var savedW = parseInt(UserSettings.get('zf3d_create_panel_w'), 10) || 0;
        panel.style.width = Math.max(savedW || 0, 280) + 'px'; // 加宽到至少280，完整展示模型名+倍率+延迟（仍可拖宽）
      } catch (e) { panel.style.width = '280px'; }
      panel.style.height = 'auto';
      panel.style.minHeight = '0';
      host.appendChild(panel);
      bindPanelWindow(panel);
      // v5 轻入场动效：淡入+上浮 6px，尊重系统减弱动效设置
      try {
        if (!window.matchMedia || !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
          panel.style.opacity = '0';
          panel.style.transform = 'translateY(6px)';
          panel.style.transition = 'opacity .16s ease, transform .16s ease';
          requestAnimationFrame(function () { panel.style.opacity = '1'; panel.style.transform = 'translateY(0)'; });
          panel.addEventListener('transitionend', function te() { panel.style.transition = ''; panel.removeEventListener('transitionend', te); });
        }
      } catch (e) {}
      // ===== 点击空白处关闭面板（点面板自身不关）=====
      // 【用户令 2026-11-20】v6：改用 document 捕获阶段 + pointerdown，防止整理模式
      // capture 拦截器(zf-organize-create-fix)或画布引擎截断 bubble 事件导致关不掉。
      setTimeout(() => {
        const dismiss = (e) => {
          if (document.body.contains(panel) && !panel.contains(e.target)) {
            e.stopPropagation(); // 空白处关闭面板，同时阻止引擎「点空白」联动行为
            panel.remove();
            document.removeEventListener('pointerdown', dismiss, true);
            document.removeEventListener('mousedown', dismiss, true);
          }
        };
        document.addEventListener('pointerdown', dismiss, true);
        document.addEventListener('mousedown', dismiss, true);
      }, 0);
      // ===== 关闭/移除时保存宽度 =====
      // 高度不保存，始终由当前按钮内容自然撑开。
      const saveCreatePanelSize = () => {
        try {
          if (panel.offsetWidth) UserSettings.set('zf3d_create_panel_w', panel.offsetWidth);
        } catch (e) {}
      };
      panel.addEventListener('remove', saveCreatePanelSize);
      const _origRemove = panel.remove.bind(panel);
      panel.remove = function () { saveCreatePanelSize(); _origRemove(); };
      // ✕ 关闭
      panel.querySelector('.kite-panel-close').addEventListener('click', () => panel.remove());
      // ===== 👥 组队计数器【v11 alpha 2026-11-28】用户令：双击面板要能「选几个人再创建」=====
      // 与快速创建条共用 localStorage 'qcTeamMode' 状态源；选 ≥2 人 → 显出任务输入+派出按钮，
      // 点派出走 ZFCollab.spawnStandalone 无父建组（协作师本体即主体，自动分窗落位）。
      (function () {
        var tcMinus = panel.querySelector('.kite-tc-minus');
        var tcPlus = panel.querySelector('.kite-tc-plus');
        var tcN = panel.querySelector('.kite-tc-n');
        var taskIn = panel.querySelector('.kite-team-task');
        var goBtn = panel.querySelector('.kite-team-go');
        /* 【默认 2 窗 2026-11-30 用户令】未设置过=新默认 2；用户显式减到 1 持久化 'solo'，尊重显示 1（与快速创建条同款逻辑） */
        function readN() { try { var raw = localStorage.getItem('qcTeamMode'); if (raw === 'solo') return 1; var v = parseInt(raw, 10); return (v >= 2 && v <= 10) ? v : 2; } catch (e) { return 2; } }
        function paint(n) {
          tcN.textContent = String(n);
          var team = n >= 2;
          tcN.style.color = team ? '#8ab4ff' : '#9aa4b2';
          taskIn.style.display = team ? '' : 'none';
          goBtn.style.display = team ? '' : 'none';
          goBtn.textContent = '派出' + n + '窗';
        }
        function writeN(n) {
          n = Math.max(1, Math.min(10, n | 0));
          try { localStorage.setItem('qcTeamMode', n >= 2 ? String(n) : 'solo'); } catch (e) {}
          paint(n);
        }
        tcMinus.addEventListener('click', function (e) { e.stopPropagation(); writeN(readN() - 1); });
        tcPlus.addEventListener('click', function (e) { e.stopPropagation(); writeN(readN() + 1); });
        goBtn.addEventListener('click', function (e) {
          e.stopPropagation();
          var n = readN();
          var task = String(taskIn.value || '').trim();
          if (!task) { taskIn.placeholder = '⚠ 请输入组队任务一句话…'; taskIn.focus(); return; }
          if (!window.ZFCollab || typeof ZFCollab.spawnStandalone !== 'function') { if (window.showToast) showToast('协作组件未加载（请刷新页面后重试）', 'error'); return; }
          var r = ZFCollab.spawnStandalone(task, n);
          var done = function () { try { panel.remove(); } catch (eR) {} };
          if (r && typeof r.then === 'function') r.then(done).catch(done); else done();
        });
        taskIn.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); goBtn.click(); } });
        paint(readN());
      })();
      // ---------- 语言栏：仅列出语言类模型（识图模型不显示） ----------
      const list = panel.querySelector('.kite-chat-list');
      function isTextModel(m) {
        // 创建对话只允许：文本（语言）模型；语音/图片/视频/识图/向量化即使可见也不显示
        if (m.imageGen) return false;
        // 【修复】识图模型（visionInput=true）不得混入语言列表（旧数据 modelType 为空时会漏判）
        if (m.visionInput) return false;
        const t = String(m.modelType || '').toLowerCase();
        if (t !== 'language' && t !== '' && t !== 'text' && t !== 'chat') return false;
        const ep = (m.endpoint || m.baseUrl || '').toLowerCase();
        if (ep.includes('/images/')) return false;
        if (ep.includes('embedding')) return false;
        return true;
      }
      function fillModelList(sortByLatency) {
        // 【与主对话框 modelOptions 对齐】统一过滤：仅保留语言类模型，
        // 且 visible !== false（语音/音频/omni/识图/生图等其他分类一律不显示）
        var models = (window.Models && Models.list ? Models.list : []).filter(function (m) {
          if (!m) return false;
          if (m.imageGen) return false;
          if (m.visionInput) return false;
          var t = String(m.modelType || '').toLowerCase();
          if (!(t === 'language' || t === 'text' || t === 'chat' || t === '')) return false;
          if ((m.endpoint || m.baseUrl || '').toLowerCase().indexOf('/images/') !== -1) return false;
          return m.visible !== false;
        });
        if (sortByLatency) {
          // ⚡ 测速排序：有延迟数据的排前面（快→慢），没数据的排后面（保持原序）
          models = models.slice().sort(function (a, b) {
            var ra = Models.getLatency ? Models.getLatency(a.id) : null;
            var rb = Models.getLatency ? Models.getLatency(b.id) : null;
            if (ra && rb) return ra.avg - rb.avg;
            if (ra) return -1;
            if (rb) return 1;
            return 0;
          });
        }
        list.innerHTML = '';
        // ===== 分组渲染：朱峰官方线路在上段，本机模型在下段，中间金色分界条 =====
        var isZfModel = function (m) { return !!(m && (m.zfManaged || m.zfPinned || m.zfLine)); };
        // 朱峰官方线路只显示语言大模型（排除识图/生图/语音/视频/向量化等分类）
        var zfOnlyLanguage = function (m) {
          if (!m || m.visible === false || m.visionInput || m.imageGen) return false;
          var t = String(m.modelType || '').toLowerCase();
          return t === '' || t === 'language' || t === 'text' || t === 'chat';
        };
        var zfModels = models.filter(function (m) { return isZfModel(m) && zfOnlyLanguage(m); });
        var localModels = models.filter(function (m) { return !isZfModel(m); });
        var makeItem = function (m) {
          const item = document.createElement('button');
          item.type = 'button';
          item.className = 'kite-chat-item';
          item.dataset.mid = m.id; // 标记模型ID，供后台测速完成后单独刷新延迟标注
          var lat = (Models.latencyText ? Models.latencyText(m.id) : '');
          var _sn = (function(s, n){ s = String(s||''); return s.length > n ? s.slice(0, n) + '…' : s; })((m.name || m.id), 18); // 名称超长截断（加宽面板后放宽到18，保证信息展示完整）
          // ===== 倍率标注（×N）：取模型自带倍率；朱峰官方线路缺省按 ×1 显示，本机模型仅在显式带倍率时显示 =====
          var _mult = (m.zfMultiplier != null) ? m.zfMultiplier
                    : (m.billing && m.billing.multiplier != null) ? m.billing.multiplier
                    : (m.multiplier != null) ? m.multiplier
                    : (isZfModel(m) ? 1 : null);
          var _multTxt = (_mult != null) ? ' <span class="kite-chat-mult" title="计费倍率 ×' + _mult + '" style="flex:0 0 auto;opacity:.75;font-size:.85em;color:#7ec699;white-space:nowrap;">×' + _mult + '</span>' : '';
          // 【v4】批量按钮：flex 布局 margin-left:auto 贴行右侧，不会被溢出裁剪
          item.style.display = 'flex';
          item.style.alignItems = 'center';
          item.style.gap = '4px';
          item.innerHTML = '<span class="ctx-icon">💬</span> <span class="kite-item-name" style="flex:1 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + _sn + '</span>' +
            (lat ? ' <span class="kite-chat-latency" style="flex:0 0 auto;opacity:.65;font-size:.85em;">⚡' + lat + '</span>' : '') +
            _multTxt +
            ' <span class="kite-chat-batch-entry" title="批量问题：基于该线路一次创建多个对话并发送" style="flex:0 0 auto;margin-left:auto;padding:2px 8px;border-radius:6px;border:1px solid rgba(122,90,248,.45);background:rgba(74,108,247,.18);color:#c9b8ff;font-size:11px;cursor:pointer;white-space:nowrap;overflow:visible;">📚</span>';
          item.title = (m.name || m.id) + (m.modelId ? ' (' + m.modelId + ')' : '') + (_mult != null ? ' · 倍率 ×' + _mult : '') + (lat ? ' · 平均响应 ' + lat : '');
          item.addEventListener('click', (e) => {
            // 📚 批量小按钮：基于该模型线路打开批量问题弹窗（不新建单个对话）
            const batchHit = e.target && e.target.closest && e.target.closest('.kite-chat-batch-entry');
            if (batchHit) {
              e.stopPropagation();
              panel.remove();
              try { if (window.ZfBatchQuestions) ZfBatchQuestions.open({ modelId: m.id }); else console.warn('[批量问题] ZfBatchQuestions 未加载'); } catch (err) { console.warn('打开批量问题失败', err); }
              return;
            }
            // 【用户令 2026-11-20·修复选不了模型】不再用 e.clientX（面板在缩放容器内时
            // 点击坐标换算错位 → createChatBox 失败 → 表现为"选不了模型"）。
            // 改用双击时的画布逻辑坐标 origin（openDualPanels 已算好，天然正确）。
            const px = (origin && typeof origin.x === 'number') ? origin.x + 50 : (e.clientX || 0); /* 【50px 间隔】原 +12 → +50 */
            const py = (origin && typeof origin.y === 'number') ? origin.y + 50 : (e.clientY || 0) + 50; /* 【50px 间隔】原 +40 → +50 */
            let chat = null;
            try { chat = window.App && App.createChatBox ? App.createChatBox(px, py, m.id) : null; } catch (err) { console.warn('[创建面板] createChatBox 异常', err); }
            if (chat) { panel.remove(); } // 创建成功后面板立刻关闭
            else if (window.showToast) showToast('对话框创建失败（模型：' + (m.name || m.id) + '）', 'error');
          });
          return item;
        };
        var makeSectionLabel = function (text) {
          var lb = document.createElement('div');
          lb.className = 'kite-chat-section-label';
          lb.style.cssText = 'padding:4px 12px 2px;font-size:11px;font-weight:700;letter-spacing:.5px;user-select:none;color:#c9d1d9;background:#161b22;border-radius:4px;margin:2px 6px;';
          lb.textContent = text;
          return lb;
        };
        if (zfModels.length) {
          list.appendChild(makeSectionLabel('☁️ 朱峰官方线路'));
          zfModels.forEach(m => list.appendChild(makeItem(m)));
        }
        if (localModels.length) {
          if (zfModels.length) {
            // 金色分界条：区分朱峰官方与本地模型
            var div = document.createElement('div');
            div.className = 'kite-chat-divider';
            div.style.cssText = 'height:2px;margin:6px 10px;background:linear-gradient(90deg,transparent,#d4a017,#d4a017,transparent);opacity:.75;user-select:none;';
            list.appendChild(div);
          }
          list.appendChild(makeSectionLabel('💾 本机模型'));
          localModels.forEach(m => list.appendChild(makeItem(m)));
        }
        // ===== 列表最下面：随手标题入口（在双击的画布位置创建便签标记）=====
        const noteBtn = document.createElement('button');
        noteBtn.type = 'button';
        noteBtn.className = 'kite-chat-item kite-chat-quick-note';
        noteBtn.innerHTML = '<span class="ctx-icon">📍</span> 随手标题';
        noteBtn.title = '在画布此位置创建一个随手标题（回车确认，可拖动/双击编辑/✕删除）';
        noteBtn.addEventListener('click', () => {
          // origin 是双击时的画布内坐标（openDualPanels 传入）
          if (window.QuickNote) QuickNote.create(origin.x, origin.y, '随手标题');
          panel.remove();
        });
        list.appendChild(noteBtn);
        // ===== 设置大模型入口（直接跳到任务面板的大模型设置页） =====
        const settingsBtn = document.createElement('button');
        settingsBtn.type = 'button';
        settingsBtn.className = 'kite-chat-item kite-chat-model-settings';
        settingsBtn.innerHTML = '<span class="ctx-icon">⚙️</span> 设置大模型';
        settingsBtn.title = '打开设置面板 · 大模型配置';
        settingsBtn.addEventListener('click', () => {
          panel.remove(); // 先关掉创建面板，避免遮挡
          try {
            // 打开设置面板的「大模型」配置页（与顶栏 ⚙️ 入口一致），而不是右侧任务面板
            if (window.App && typeof App.openSettingsPanel === 'function') {
              App.openSettingsPanel('models');
            } else {
              var ov = document.getElementById('settingsOverlay');
              if (ov) ov.classList.add('show');
            }
          } catch (err) { console.warn('打开设置大模型失败', err); }
        });
        list.appendChild(settingsBtn);
        if (list.children.length === 1) {
          list.innerHTML = '<div class="kite-chat-empty">暂无文本模型<br>请先在「⚙️ 模型配置」中添加<br><button type="button" class="kite-empty-guide">前往添加模型</button></div>';
          var guide = list.querySelector('.kite-empty-guide');
          if (guide) guide.addEventListener('click', function () {
            panel.remove();
            try {
              if (window.App && typeof App.openSettingsPanel === 'function') App.openSettingsPanel('models');
              else { var ov = document.getElementById('settingsOverlay'); if (ov) ov.classList.add('show'); }
            } catch (err) { console.warn('打开设置大模型失败', err); }
          });
          list.appendChild(settingsBtn);
        }
      }
      function runAutoLatencyTest() {
        if (!window.Models || typeof Models.test !== 'function') return;
        var autoTargets = (Models.list || []).filter(function (m) {
          // 【朱峰官方线路不测速】只有本地模型才做后台延迟测试
          if (m.zfLine || m.zfManaged || m.zfPinned) return false;
          return isTextModel(m) && m.visible !== false;
        });
        // 后台测速：每个模型测完立刻单独刷新它自己的延迟标注，不阻塞列表、不互相等待
        autoTargets.forEach(function (m) {
          Promise.resolve(Models.test(m)).catch(function () { return null; }).then(function () {
            var item = list.querySelector('.kite-chat-item[data-mid="' + (m.id || '').replace(/"/g, '\\"') + '"]');
            if (!item) return; // 面板已重建或该模型已隐藏，跳过
            var lat = (Models.latencyText ? Models.latencyText(m.id) : '');
            var latHtml = lat ? ' <span class="kite-chat-latency" style="flex:0 0 auto;opacity:.65;font-size:.85em;">⚡' + lat + '</span>' : '';
            var iconHtml = '<span class="ctx-icon">💬</span> ';
            var _sn = (function(s, n){ s = String(s||''); return s.length > n ? s.slice(0, n) + '…' : s; })((m.name || m.id), 18); // 名称超长截断（与初次渲染一致：18字+省略号）
            var nameHtml = '<span class="kite-item-name" style="flex:0 1 auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + _sn + '</span>';
            // 【修复】测速刷新重写 innerHTML 时必须保留行尾「📚 批量」按钮，
            // 否则测速一跑完批量入口就消失（表现为按钮有时有一时无）。
            // 倍率标注一并保留，保证刷新前后行内容与初次渲染一致。
            var _isZf = !!(m && (m.zfManaged || m.zfPinned || m.zfLine));
            var _mult = (m.zfMultiplier != null) ? m.zfMultiplier
                        : (m.billing && m.billing.multiplier != null) ? m.billing.multiplier
                        : (m.multiplier != null) ? m.multiplier
                        : (_isZf ? 1 : null);
            var _multHtml = (_mult != null) ? ' <span class="kite-chat-mult" title="计费倍率 ×' + _mult + '" style="flex:0 0 auto;opacity:.75;font-size:.85em;color:#7ec699;white-space:nowrap;">×' + _mult + '</span>' : '';
            var batchHtml = ' <span class="kite-chat-batch-entry" title="批量问题：基于该线路一次创建多个对话并发送" style="flex:0 0 auto;margin-left:auto;padding:2px 8px;border-radius:6px;border:1px solid rgba(122,90,248,.45);background:rgba(74,108,247,.18);color:#c9b8ff;font-size:11px;cursor:pointer;white-space:nowrap;overflow:visible;">📚</span>';
            item.innerHTML = iconHtml + nameHtml + _multHtml + latHtml + batchHtml;
            item.title = (m.name || m.id) + (m.modelId ? ' (' + m.modelId + ')' : '') + (_mult != null ? ' · 倍率 ×' + _mult : '') + (lat ? ' · 平均响应 ' + lat : '');
          });
        });
      }
      // ===== 防底部裁剪：面板超出视口底部时整体上移，保证底部区域完整显示 =====
      var clampCreatePanelToViewport = function () {
        requestAnimationFrame(function () {
          try {
            panel.style.height = 'auto';
            var r = panel.getBoundingClientRect();
            var limit = window.innerHeight - 40;
            if (r.bottom > limit) {
              // 高出多少就上移多少，让底部完整露出来
              panel.style.top = Math.max(4, anchor.y - (r.bottom - limit)) + 'px';
            }
            // 右缘/左缘夹取：面板超出视口左右边界时整体平移进来（v5）
            var r2 = panel.getBoundingClientRect();
            if (r2.right > window.innerWidth - 4) {
              panel.style.left = Math.max(4, anchor.x - (r2.right - (window.innerWidth - 4))) + 'px';
            }
            var r3 = panel.getBoundingClientRect();
            if (r3.left < 4) panel.style.left = '4px';
            panel.style.maxHeight = (window.innerHeight - 40) + 'px';
            panel.style.overflowY = 'hidden'; // 不显示面板滚动条，内部列表自滚动
          } catch (e) {}
        });
      };
      fillModelList(); // 先立即显示模型列表（不等测速）
      clampCreatePanelToViewport();
      if (window.Models && !Models._loaded && typeof Models.load === 'function') {
        Models.load().then(function() {
          fillModelList(); // 模型列表异步加载完成后重建列表（带最新延迟数据）
          clampCreatePanelToViewport(); // 列表变多后重新防裁剪
          runAutoLatencyTest(); // 再启动后台测速，防止首次打开时列表为空导致漏测
        }).catch(function() {});
      }
      runAutoLatencyTest(); // 后台测速（不阻塞列表显示，测完一个刷新一个）
      return panel;
    }],
  ]);

  // ---------- 识图面板：左侧连线输入图片节点 -> 选识图模型识别 -> 结果右侧连线传到提示词/对话框 ----------

  // ---- 写回共享命名空间 ----
  var __defs = {_panelRefreshers: _panelRefreshers, _refreshQueued: _refreshQueued, bindAuxPort: bindAuxPort, bindImageEditControls: bindImageEditControls, bindImagePanelControls: bindImagePanelControls, bindPortLinkDrag: bindPortLinkDrag, bindSourcePrompt: bindSourcePrompt, dualPanelBuilders: dualPanelBuilders, ensureGlobalLinkListeners: ensureGlobalLinkListeners, fillImageModelSelect: fillImageModelSelect, getKiteDefaultSize: getKiteDefaultSize, insertAtRef: insertAtRef, loadImagePanelSettings: loadImagePanelSettings, nodePortCenter: nodePortCenter, normalizeDataUrl: normalizeDataUrl, observePanelMove: observePanelMove, openImageAuxPanel: openImageAuxPanel, panelPortCenter: panelPortCenter, readFilesAsDataUrls: readFilesAsDataUrls, refreshPanelLink: refreshPanelLink, refreshSourceLink: refreshSourceLink, registerPanelRefresher: registerPanelRefresher, renderEditRows: renderEditRows, saveImagePanelSettings: saveImagePanelSettings, saveKiteDefaultSize: saveKiteDefaultSize, scheduleAllPanelRefresh: scheduleAllPanelRefresh, setImagePanelGenerating: setImagePanelGenerating};
  for (var __k in __defs) NS[__k] = __defs[__k];
})();
;

/* ==== app-kite-vision.js ==== */

/* ============================================================
 * app-kite-vision.js - Kite 画布模块拆分：识图面板/修图面板/双栏面板
 * 由 app-kitecanvas.js 自动拆分，共享 window.__KiteNS 命名空间。
 * 加载顺序：core -> panels -> vision -> nodes -> links（见 index.html）
 * ============================================================ */
(function () {
  'use strict';
  const NS = (window.__KiteNS = window.__KiteNS || {});
  // ---- 本文件引用的外部符号（由前面的文件定义）----
  const addNode = NS.addNode; // from earlier file
  const applyMediaNodeUrl = NS.applyMediaNodeUrl; // from earlier file
  const bezierPath = NS.bezierPath; // from earlier file
  const bindImagePanelControls = NS.bindImagePanelControls; // from earlier file
  const bindPanelWindow = (p) => NS.bindPanelWindow && NS.bindPanelWindow(p); // defined in nodes.js, load later
  const bindPortLinkDrag = NS.bindPortLinkDrag; // from earlier file
  const dualPanelBuilders = NS.dualPanelBuilders; // from earlier file
  const ensureGlobalLinkListeners = NS.ensureGlobalLinkListeners; // from earlier file
  const fillImageModelSelect = NS.fillImageModelSelect; // from earlier file
  const getKiteDefaultSize = NS.getKiteDefaultSize; // from earlier file
  const loadImagePanelSettings = NS.loadImagePanelSettings; // from earlier file
  const nodePortCenter = NS.nodePortCenter; // from earlier file
  const observePanelMove = NS.observePanelMove; // from earlier file
  const refreshPanelLink = NS.refreshPanelLink; // from earlier file
  const registerPanelRefresher = NS.registerPanelRefresher; // from earlier file
  const saveImagePanelSettings = NS.saveImagePanelSettings; // from earlier file
  const scheduleAllPanelRefresh = NS.scheduleAllPanelRefresh; // from earlier file
  const setImagePanelGenerating = NS.setImagePanelGenerating; // from earlier file
  const state = NS.state; // from earlier file
  // ---- 本文件定义的符号（文件末尾统一写回 NS）----
// openDualPanels, openImageEditPanel, openVisionPanel, setVisionStatus


  function openVisionPanel(host, anchor) {
    const panel = document.createElement('section');
    panel.className = 'kite-image-panel kite-vision-panel';
    panel.innerHTML = `<div class="kite-panel-header"><h3>👁️ 识图/视频</h3><button type="button" class="kite-panel-close" title="关闭">✕</button></div>
        <label>图片/视频（从左侧小圆点连线引入图片或视频节点，1~8 个）<span class="kite-vision-count"></span></label>
        <div class="kite-edit-rows kite-vision-rows"></div>
        <label>识图要求（可选）</label><textarea class="kite-textarea kite-vision-prompt" style="height:52px;min-height:52px;resize:vertical" placeholder="例如：详细描述图片内容 / 提取图中文字 / 分析设计布局 / 描述视频内容与动作"></textarea>
        <label>识图模型</label><select class="kite-vision-model"></select>
        <div class="kite-panel-status"></div>
        <div class="kite-panel-actions"><button type="button" class="kite-panel-cancel">取消</button><button type="button" class="primary kite-vision-run">开始识图</button></div>`;
    const panelSize = getKiteDefaultSize('visionPanel');
    panel.style.left = anchor.x + 'px';
    panel.style.top = anchor.y + 'px';
    panel.style.width = panelSize.w + 'px';
    panel.style.height = panelSize.h + 'px';
    panel.dataset.kiteSizeKind = 'visionPanel';
    host.appendChild(panel);
    ['mousedown', 'click', 'dblclick'].forEach(type => panel.addEventListener(type, e => e.stopPropagation()));
    bindPanelWindow(panel);
    function closeVisionPanel() {
      if (panel._visionLinkPath) { panel._visionLinkPath.remove(); panel._visionLinkPath = null; }
      if (panel._unregisterPanelRefresher) { panel._unregisterPanelRefresher(); panel._unregisterPanelRefresher = null; }
      if (panel.isConnected) panel.querySelectorAll('._visionSrcPath').forEach(p => p.remove());
      panel.remove();
    }
    panel.querySelector('.kite-panel-close').addEventListener('click', closeVisionPanel);
    panel.querySelector('.kite-panel-cancel').addEventListener('click', closeVisionPanel);

    // ---------- 图片暂存与渲染 ----------
    const MAX_IMAGES = 8, MAX_BYTES = 8 * 1024 * 1024;
    let imgs = [];
    const rowsEl = panel.querySelector('.kite-vision-rows');
    const countEl = panel.querySelector('.kite-vision-count');
    function renderRows() {
      rowsEl.innerHTML = '';
      imgs.forEach((it, i) => {
        const row = document.createElement('div');
        row.className = 'kite-edit-row';
        row.style.cssText = 'display:flex;align-items:center;gap:8px;padding:4px 0;';
        const thumb = it.type === 'video'
          ? '<span style="width:56px;height:42px;display:flex;align-items:center;justify-content:center;border-radius:6px;border:1px solid #e2e6ee;background:#111;font-size:18px;">🎬</span>'
          : '<img src="' + it.dataUrl + '" alt="" style="width:56px;height:42px;object-fit:cover;border-radius:6px;border:1px solid #e2e6ee;">';
        row.innerHTML = '<span style="font-size:12px;color:#889;flex:none;">' + (it.type === 'video' ? '视' : '图') + (i + 1) + '</span>' +
          thumb +
          '<span style="font-size:11px;color:#99a;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + (it.name || 'media') + '</span>' +
          '<button type="button" class="kite-vision-del" data-idx="' + i + '" title="移除" style="border:none;background:#f1f2f5;border-radius:5px;padding:2px 8px;cursor:pointer;">×</button>';
        row.querySelector('.kite-vision-del').addEventListener('click', () => { imgs.splice(i, 1); renderRows(); });
        rowsEl.appendChild(row);
      });
      countEl.textContent = imgs.length ? ('（' + imgs.length + ' 个，来自连线节点）') : '';
      // 来源被删除时同步清理，并立即重建输入连线（去掉死线）
      const before = panel._visionSources.length;
      panel._visionSources = panel._visionSources.filter(s => state.nodes.has(s.id));
      if (panel._visionSources.length !== before && typeof refreshVisionSourceLinks === 'function') refreshVisionSourceLinks();
    }
    // ---------- 左侧输入小圆点：从图片节点拖线连入，自动收集节点图片 ----------
    const inPort = document.createElement('div');
    inPort.className = 'kite-port kite-port-in kite-panel-in-port';
    inPort.title = '拖入：连接图片或视频节点作为识图输入（可连多个）';
    panel.appendChild(inPort);
    // 【重构】左侧输入端口统一走 KitePortLink 管线，松开后命中图片节点即连入
    bindPortLinkDrag(inPort, (_pc, _cp, vp) => {
      const hitEl = document.elementsFromPoint(vp.x, vp.y)
        .find(t => t.closest && t.closest('.kite-node'));
      if (!hitEl) return;
      const srcEl = hitEl.closest('.kite-node');
      const src = state.nodes.get(srcEl.dataset.id);
      if (!src || (src.type !== 'image' && src.type !== 'video')) { setVisionStatus(panel, '⚠️ 只能连入图片或视频节点'); return; }
      addVisionSourceNode(src);
    });
    panel._visionSources = []; // [{ id, url }]
    function visionPanelCenter() {
      const pr = panel.getBoundingClientRect(), cr = state.canvas.getBoundingClientRect();
      return { x: pr.left - cr.left, y: pr.top - cr.top + pr.height / 2 };
    }
    function refreshVisionSourceLinks() {
      panel.querySelectorAll('._visionSrcPath').forEach(p => p.remove());
      panel._visionSources.forEach(s => {
        const node = state.nodes.get(s.id);
        if (!node) return;
        const a = nodePortCenter(node, 'out');
        const b = visionPanelCenter();
        const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
        p.setAttribute('class', 'kite-curve');
        p.classList.add('_visionSrcPath');
        p.dataset.from = s.id; p.dataset.visionInputLink = '1';
        p.setAttribute('d', bezierPath(a.x, a.y, b.x, b.y));
        state.svg.appendChild(p);
      });
    }
    function addVisionSourceNode(node) {
      if (panel._visionSources.some(s => s.id === node.id)) return;
      if (panel._visionSources.length >= MAX_IMAGES) { setVisionStatus(panel, '⚠️ 最多 ' + MAX_IMAGES + ' 个输入图片/视频'); return; }
      let url, kind;
      if (node.type === 'video') {
        const vEl = node.el.querySelector('.kite-node-media video');
        kind = 'video';
        url = (vEl && vEl.getAttribute('src')) || node.src || '';
        if (!url || !/^data:video\/|^https?:|^blob:/.test(url)) { setVisionStatus(panel, '⚠️ 该视频节点暂无可用视频'); return; }
      } else {
        const imgEl = node.el.querySelector('.kite-node-media img');
        kind = 'image';
        url = imgEl && imgEl.src;
        if (!url || !/^data:image\/|^https?:|^blob:/.test(url)) { setVisionStatus(panel, '⚠️ 该图片节点暂无可用图片'); return; }
      }
      panel._visionSources.push({ id: node.id, name: ((node.text || node.prompt || (node.type === 'video' ? 'video' : 'image')) + '').slice(0, 20), dataUrl: url, type: kind });
      renderVisionSources();
    }
    function renderVisionSources() {
      imgs = panel._visionSources.map(s => ({ dataUrl: s.dataUrl, name: s.name, type: s.type || 'image' }));
      renderRows();
      refreshVisionSourceLinks();
    }

    // ---------- 模型下拉：只列识图模型（visionInput）----------
    const sel = panel.querySelector('.kite-vision-model');
    function fillVisionModels() {
      const models = ((window.Models && Models.list) || []).filter(m => m.visionInput || m.modelType === 'types_vision');
      sel.innerHTML = '';
      models.forEach(m => {
        const opt = document.createElement('option');
        opt.value = m.id;
        opt.textContent = '👁️ ' + (m.name || m.id) + (m.modelId ? '（' + m.modelId + '）' : '');
        sel.appendChild(opt);
      });
      if (!models.length) sel.innerHTML = '<option value="">暂无识图模型，请在「⚙️ 模型配置」添加</option>';
    }
    fillVisionModels();
    if (window.Models && !Models._loaded && typeof Models.load === 'function') {
      Models.load().then(fillVisionModels).catch(function () {});
    }

    // ---------- 开始识图：直接调用 OpenAI 兼容 chat/completions ----------
    const runBtn = panel.querySelector('.kite-vision-run');
    runBtn.addEventListener('click', async () => {
      if (!imgs.length) { setVisionStatus(panel, '请先从左侧小圆点连入图片或视频节点'); return; }
      const model = ((window.Models && Models.list) || []).find(m => m.id === sel.value);
      if (!model) { setVisionStatus(panel, '请先在「⚙️ 模型配置」中添加识图模型'); return; }
      const question = (panel.querySelector('.kite-vision-prompt').value || '').trim() ||
        (imgs.some(it => it.type === 'video') ? '请详细描述这些图片/视频的内容。' : '请详细描述这些图片的内容。');
      const content = [{ type: 'text', text: question }].concat(
        imgs.map(it => it.type === 'video'
          ? { type: 'video_url', video_url: { url: it.dataUrl } }
          : { type: 'image_url', image_url: { url: it.dataUrl } })
      );
      runBtn.disabled = true;
      setVisionStatus(panel, '⏳ 正在识图/识视频…');
      try {
        // 【CORS 修复】统一走后端 /api/proxy 代理，避免浏览器直连第三方 API 被跨域拦截
        if (!(window.DB && typeof DB.proxy === 'function')) throw new Error('DB.proxy 不可用');
        const _payload = { model: model.modelId, messages: [{ role: 'user', content: content }], stream: false };
        const _headers = Object.assign({ 'Content-Type': 'application/json' }, model.headers || {}, { 'Authorization': 'Bearer ' + (model.apiKey || model.key || '') });
        // DB.proxy 内部已执行 res.json()，这里直接拿到解析后的对象，不能再调一次 .json()
        const data = await DB.proxy(model.endpoint || model.baseUrl, _headers, _payload);
        const text = data && data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content;
        if (!text) {
          const emsg = (data && (data.error && (data.error.message || data.error))) || ('HTTP 响应异常');
          throw new Error(typeof emsg === 'string' ? emsg : JSON.stringify(emsg));
        }
        panel._visionResult = text;
        // 已有连线时自动把结果注入目标（提示词节点 / 对话框输入框）
        deliverVisionResult();
      } catch (err) {
        setVisionStatus(panel, '❌ 识图/识视频失败: ' + (err.message || err));
      } finally {
        runBtn.disabled = false;
      }
    });

    // ---------- 结果连线传值：右侧输出小圆点，拖到提示词节点/对话框上建立持久连线，识图结果自动注入 ----------
    function deliverVisionResult() {
      const text = panel._visionResult || '';
      if (!text) return false;
      // 目标1：连接的画布节点（提示词 text 节点）
      let ok = false;
      if (panel._visionTarget && state.nodes.has(panel._visionTarget.id)) {
        const n = state.nodes.get(panel._visionTarget.id);
        const ta = n.el.querySelector('textarea');
        if (ta) { ta.value = text; ta.dispatchEvent(new Event('input', { bubbles: true })); n.text = text; ok = true; }
        setVisionStatus(panel, '✅ 识图完成，已传入「' + (n.type === 'text' ? '提示词' : '节点') + '」');
        return true;
      }
      // 目标2：连接的对话框（chatbox）——【防护】必须是仍挂在 DOM 里的真实元素才调 querySelector，避免 Uncaught TypeError
      if (panel._visionChatEl && panel._visionChatEl.nodeType === 1 &&
          typeof panel._visionChatEl.querySelector === 'function' &&
          document.body.contains(panel._visionChatEl)) {
        try {
          const box = panel._visionChatEl;
          const ta = box.querySelector('textarea');
          if (ta) { ta.value = text; ta.dispatchEvent(new Event('input', { bubbles: true })); try { ta.focus(); } catch (e) {} ok = true; }
          setVisionStatus(panel, '✅ 识图完成，已传入右侧对话框');
        } catch (e) { console.warn('[KiteCanvas] 注入对话框失败:', e); setVisionStatus(panel, '⚠️ 结果已生成，但注入对话框失败'); }
        return ok;
      }
      return false;
    }
    panel._deliverVisionResult = deliverVisionResult;
    // 【重构】统一建立 面板出点 -> 目标 的持久连线（节点/对话框共用）
    function linkVisionTarget(kind) {
      if (panel._visionLinkPath) { panel._visionLinkPath.remove(); panel._visionLinkPath = null; }
      const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      p.setAttribute('class', 'kite-curve');
      p.dataset.from = 'panel'; p.dataset.visionLink = '1';
      state.svg.appendChild(p);
      panel._visionLinkPath = p;
      refreshVisionLink();
    }

    // 持久连线：面板出点 -> 目标（节点入点 / 对话框左侧），随移动刷新
    function refreshVisionLink() {
      const path = panel._visionLinkPath;
      if (!path) return;
      const hr = host.getBoundingClientRect();
      const pr0 = outPort.getBoundingClientRect();
      const a = { x: pr0.left + pr0.width / 2 - hr.left, y: pr0.top + pr0.height / 2 - hr.top };
      let b = null;
      if (panel._visionTarget && state.nodes.has(panel._visionTarget.id)) {
        b = nodePortCenter(state.nodes.get(panel._visionTarget.id), 'in');
      } else if (panel._visionChatEl && document.body.contains(panel._visionChatEl)) {
        const cr = panel._visionChatEl.getBoundingClientRect();
        b = { x: cr.left - hr.left, y: cr.top - hr.top + cr.height / 2 };
      }
      // 【修复】目标失效（节点被删/对话框已关闭）时立即删除连线并清空目标引用
      if (!b || !panel.isConnected) {
        if (path.parentNode) path.remove();
        panel._visionLinkPath = null; panel._visionTarget = null; panel._visionChatEl = null;
        return;
      }
      path.setAttribute('d', bezierPath(a.x, a.y, b.x, b.y));
    }
    // 【重构】连线刷新注册到统一中心（rAF 节流 + 缩放/平移自动触发），不再各挂一个 mousemove
    if (!panel._visionLinkObserver) {
      panel._visionLinkObserver = () => {
        if (document.body.contains(panel)) { refreshVisionLink(); refreshVisionSourceLinks(); }
        else if (panel._unregisterPanelRefresher) panel._unregisterPanelRefresher();
      };
      ensureGlobalLinkListeners();
      registerPanelRefresher(panel, panel._visionLinkObserver);
      scheduleAllPanelRefresh();
    }

    const outPort = document.createElement('div');
    outPort.className = 'kite-port kite-port-out kite-panel-out-port';
    outPort.title = '拖出以连接提示词节点或对话框（传递识图结果）';
    panel.appendChild(outPort);
    // 【重构】右侧输出端口统一走 KitePortLink 管线
    bindPortLinkDrag(outPort, (_pc, cp, vp) => {
      const ev = { clientX: vp.x, clientY: vp.y };
      // 命中已有节点 -> 连线并立即传值
      const hitEl = document.elementsFromPoint(ev.clientX, ev.clientY)
        .find(t => t.closest && t.closest('.kite-node'));
      if (hitEl) {
        const targetEl = hitEl.closest('.kite-node');
        const target = state.nodes.get(targetEl.dataset.id);
        if (target) {
          panel._visionTarget = target; panel._visionChatEl = null;
          linkVisionTarget();
          deliverVisionResult(); // 已有识图结果则直接注入
          return;
        }
      }
      // 命中已有对话框(chatbox) -> 连线
      const chatHit = document.elementsFromPoint(ev.clientX, ev.clientY)
        .find(t => t.closest && t.closest('.chatbox'));
      if (chatHit) {
        panel._visionChatEl = chatHit.closest('.chatbox'); panel._visionTarget = null;
        linkVisionTarget();
        deliverVisionResult();
        return;
      }
      // 空白处：创建文本(提示词)节点并连线上传值
      if (panel._visionResult) {
        const txtNode = addNode({ type: 'text', text: '', x: cp.x - 120, y: cp.y - 40 });
        if (txtNode) {
          panel._visionTarget = txtNode; panel._visionChatEl = null;
          linkVisionTarget();
          setTimeout(() => deliverVisionResult(), 30);
          setVisionStatus(panel, '✅ 已创建提示词节点并注入识图结果');
        }
      } else {
        setVisionStatus(panel, '⚠️ 请先开始识图，再拖出连线传递结果');
      }
    });

    renderVisionSources();
    return panel;
  }

  function setVisionStatus(panel, msg) {
    const el = panel.querySelector('.kite-panel-status');
    if (el) { el.textContent = msg; el.style.display = 'block'; }
  }

  // ---------- 图片修改面板：节点式输入 ----------
  // 左侧两个输入小圆：上=提示词节点（提供提示词，可继续编辑），下=图片节点（按连线顺序编号 @图片N）
  // 面板本身不展示图片、无导入按钮；结果输出到右侧连线/自动创建的图片预览节点
  function openImageEditPanel(host, anchor) {
    const panel = document.createElement('section');
    panel.className = 'kite-image-panel kite-edit-panel';
    panel.innerHTML = `<div class="kite-panel-header"><h3>🖍️ 图生图/视频</h3><button type="button" class="kite-panel-close" title="关闭">✕</button></div>
        <label>提示词<span class="kite-edit-src-hint"></span></label><textarea class="kite-textarea kite-panel-prompt" style="height:64px;min-height:64px;resize:vertical" placeholder="描述修改要求；参考图按左下圆点连入顺序编号为 @图片1、@图片2…"></textarea>
        <label>修改类型</label><select class="kite-panel-media-type"><option value="image">🖼️ 图片</option><option value="video">🎬 视频</option></select>
        <label>尺寸</label><div class="kite-size-row"><div><input class="kite-panel-width" type="number" min="64" max="4096" value="1024" aria-label="宽度"></div><button type="button" class="kite-panel-swap-size" title="反转宽高比"><span></span></button><div><input class="kite-panel-height" type="number" min="64" max="4096" value="1024" aria-label="高度"></div></div>
        <button type="button" class="kite-fit-size-btn" title="读取参考图实际像素，自动填入宽高">⤢ 自适应尺寸</button>
        <label>大模型</label><select class="kite-panel-model"></select>
        <div class="kite-panel-status"></div><div class="kite-panel-actions"><button type="button" class="kite-panel-cancel">取消</button><button type="button" class="primary kite-panel-generate">生成新图片/视频</button></div>`;
    const panelSize = getKiteDefaultSize('editPanel');
    panel.style.left = anchor.x + 'px';
    panel.style.top = anchor.y + 'px';
    panel.style.width = panelSize.w + 'px';
    panel.style.height = panelSize.h + 'px';
    panel.dataset.kiteSizeKind = 'editPanel';
    host.appendChild(panel);
    ['mousedown', 'click', 'dblclick'].forEach(type => panel.addEventListener(type, e => e.stopPropagation()));
    bindPanelWindow(panel);
    loadImagePanelSettings(panel);
    bindImagePanelControls(panel);
    fillImageModelSelect(panel.querySelector('.kite-panel-model'));
    if (window.Models && !Models._loaded && typeof Models.load === 'function') {
      Models.load().then(function () { fillImageModelSelect(panel.querySelector('.kite-panel-model')); }).catch(function () {});
    }
    // ----- 连接状态 -----
    panel._promptNodes = [];   // 提示词节点 id（顺序）
    panel._imageNodes = [];    // 参考图片节点 id（顺序=编号顺序）
    panel._editInputs = [];    // 输入连线 { nodeId, path }

    function inputPortCenter(port) {
      const hr = host.getBoundingClientRect();
      const pr = port.getBoundingClientRect();
      return { x: pr.left + pr.width / 2 - hr.left, y: pr.top + pr.height / 2 - hr.top };
    }
    function refreshEditLinks() {
      (panel._editInputs || []).forEach(it => {
        const node = state.nodes.get(it.nodeId);
        if (!node || !document.body.contains(panel)) { it.path.remove(); it.dead = true; return; }
        const port = node.type === 'text' ? panel._promptPort : panel._imagesPort;
        if (!port) return;
        const a = nodePortCenter(node, 'out');
        const b = inputPortCenter(port);
        it.path.setAttribute('d', bezierPath(a.x, a.y, b.x, b.y));
      });
      panel._editInputs = (panel._editInputs || []).filter(it => !it.dead);
      updateSrcHint();
    }
    function addEditLink(nodeId) {
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      path.setAttribute('class', 'kite-curve kite-curve-in');
      state.svg.appendChild(path);
      panel._editInputs.push({ nodeId: nodeId, path: path });
    }
    function hasLink(nodeId) { return (panel._editInputs || []).some(it => it.nodeId === nodeId); }
    function updateSrcHint() {
      const hint = panel.querySelector('.kite-edit-src-hint');
      if (hint) {
        const n = (panel._imageNodes || []).length;
        hint.textContent = n ? ('　已连 ' + n + ' 张参考图（@图片1~@图片' + n + '）') : '';
      }
    }
    panel.refreshEditLinks = refreshEditLinks;
    function syncPromptFromNodes() {
      const ta = panel.querySelector('.kite-panel-prompt');
      const first = panel._promptNodes.map(id => state.nodes.get(id)).find(Boolean);
      if (first && document.activeElement !== ta) ta.value = first.text || '';
    }

    // ----- 左侧两个输入小圆 -----
    function makeInPort(cls, title) {
      const p = document.createElement('div');
      p.className = 'kite-port kite-port-in kite-edit-in-port ' + cls;
      p.title = title;
      panel.appendChild(p);
      return p;
    }
    const promptPort = makeInPort('kite-edit-prompt-port', '连接提示词节点（提供提示词）');
    const imagesPort = makeInPort('kite-edit-images-port', '连接图片节点作为参考图（按连线顺序编号）');
    panel._promptPort = promptPort; panel._imagesPort = imagesPort;

    // 【修复】输入小圆支持双向连线：从小圆拖出，松在图片/提示词节点上也建立连接
    // （此前小圆只是被动落点，从小圆往外拖线完全无响应；且落点判定无容差容易落空）
    [promptPort, imagesPort].forEach(port => {
      bindPortLinkDrag(port, (_pc, _cp, vp) => {
        // 松开点命中哪个媒体/文本节点
        const hitEl = document.elementsFromPoint(vp.x, vp.y)
          .find(t => t.closest && t.closest('.kite-node'));
        if (!hitEl) return;
        const srcEl = hitEl.closest('.kite-node');
        if (!srcEl) return;
        if (typeof panel.connectNodeToEdit === 'function') panel.connectNodeToEdit(srcEl.dataset.id);
        else if (typeof connectNodeToEdit === 'function') connectNodeToEdit(srcEl.dataset.id);
      });
    });

    function collectImages() {
      return (panel._imageNodes || [])
        .map(id => state.nodes.get(id)).filter(Boolean)
        .map(nd => {
          let media = nd.el.querySelector('.kite-node-media img') || nd.el.querySelector('.kite-node-media video');
          return media ? media.src : '';
        })
        .filter(s => s);
    }
    panel.collectEditInputs = function () {
      syncPromptFromNodes();
      return { prompts: panel._promptNodes.map(id => { const nd = state.nodes.get(id); return nd ? (nd.text || '') : ''; }).filter(Boolean), images: collectImages() };
    };
    // 外部拖线松开到输入圆点时由全局调用
    panel.connectNodeToEdit = function (nodeId) {
      const nd = state.nodes.get(nodeId);
      if (!nd || hasLink(nodeId)) return false;
      if (nd.type === 'text' && !panel._promptNodes.includes(nodeId)) panel._promptNodes.push(nodeId);
      else if ((nd.type === 'image' || nd.type === 'video') && !panel._imageNodes.includes(nodeId)) panel._imageNodes.push(nodeId);
      else return false;
      addEditLink(nodeId);
      syncPromptFromNodes();
      refreshEditLinks();
      return true;
    };

    // ----- 右侧输出小圆：拖出创建结果图片预览节点并持久连线 -----
    function createResultLinkFor(pnl, imgNode) {
      if (pnl._linkPath) { pnl._linkPath.remove(); pnl._linkPath = null; }
      const p2 = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      p2.setAttribute('class', 'kite-curve');
      p2.dataset.from = 'panel';
      p2.dataset.to = imgNode.id;
      state.svg.appendChild(p2);
      pnl._linkPath = p2;
      pnl._imageNode = imgNode;
      if (!pnl._linkObserver) observePanelMove(pnl);
      refreshPanelLink(pnl);
    }
    panel.createPanelLink = createResultLinkFor;
    const outPort = document.createElement('div');
    outPort.className = 'kite-port kite-port-out kite-panel-out-port';
    outPort.title = '拖出以放置结果图片';
    panel.appendChild(outPort);
    // 【重构】右侧输出端口统一走 KitePortLink 管线：拖出松开后在落点创建结果图片节点
    bindPortLinkDrag(outPort, (_pc, cp) => {
      const imgNode = addNode({ type: 'image', src: '', prompt: '', x: cp.x - 160, y: cp.y - 120, pending: true });
      if (imgNode) createResultLinkFor(panel, imgNode);
    });

    refreshEditLinks();
    // 【重构】输入连线刷新与提示词回填注册到统一中心（rAF 节流 + 缩放/平移自动触发）
    let _lastText = '';
    const _editMove = () => {
      if (document.body.contains(panel)) {
        refreshEditLinks();
        const nd = panel._promptNodes.map(id => state.nodes.get(id)).find(Boolean);
        if (nd && nd.text !== _lastText) { syncPromptFromNodes(); _lastText = nd.text; }
      } else if (panel._unregisterPanelRefresher) panel._unregisterPanelRefresher();
    };
    ensureGlobalLinkListeners();
    registerPanelRefresher(panel, _editMove);
    scheduleAllPanelRefresh();

    function closeEditPanel() {
      saveImagePanelSettings(panel);
      if (panel._linkPath) { panel._linkPath.remove(); panel._linkPath = null; }
      if (panel._linkObserver && panel._unregisterPanelRefresher) { panel._unregisterPanelRefresher(); panel._unregisterPanelRefresher = null; }
      (panel._editInputs || []).forEach(it => it.path.remove());
      if (panel._unregisterPanelRefresher) { panel._unregisterPanelRefresher(); panel._unregisterPanelRefresher = null; }
      panel.remove();
    }
    panel.querySelector('.kite-panel-close').addEventListener('click', closeEditPanel);
    panel.querySelector('.kite-panel-cancel').addEventListener('click', closeEditPanel);

    // 生成：参考图来自下圆点连入的图片节点；提示词=本地编辑优先，否则用连入提示词节点文本
    panel.querySelector('.kite-panel-generate').addEventListener('click', () => {
      const width = Math.max(64, Number(panel.querySelector('.kite-panel-width').value) || 1024);
      const height = Math.max(64, Number(panel.querySelector('.kite-panel-height').value) || 1024);
      const model = panel.querySelector('.kite-panel-model').value;
      const mediaTypeSel = panel.querySelector('.kite-panel-media-type');
      const mediaType = mediaTypeSel ? mediaTypeSel.value : 'image';
      saveImagePanelSettings(panel);
      const inputs = panel.collectEditInputs();
      const editTa = panel.querySelector('.kite-panel-prompt');
      let prompt = editTa.value.trim();
      const linkedPrompt = inputs.prompts.join('\n').trim();
      if (!prompt && linkedPrompt) { prompt = linkedPrompt; editTa.value = prompt; }
      const imgs = inputs.images;
      const status = panel.querySelector('.kite-panel-status');
      if (!imgs.length) { status.textContent = '请先从图片/视频节点的输出圆点拖线连到左下方圆点'; return; }
      if (!prompt) { status.textContent = '请输入修改要求（可用 @图片N 引用）'; return; }
      // 【移除视频生成确认弹窗】直接生成，不再弹确认

      // 结果：已连结果预览则直接更新；否则右侧自动创建结果节点并连线
      if (!panel._imageNode || !state.nodes.has(panel._imageNode.id)) {
        const pr = panel.getBoundingClientRect();
        const hr = host.getBoundingClientRect();
        const nx = pr.right - hr.left + 60, ny = pr.top - hr.top + 40;
        const imgNode = addNode({ type: mediaType === 'video' ? 'video' : 'image', src: '', prompt, x: nx, y: ny, pending: true, ratio: width / height });
        createResultLinkFor(panel, imgNode);
      }
      panel._imageNode.ratio = width / height;
      setImagePanelGenerating(panel, true, mediaType === 'video' ? '正在生成视频（可能需要较长时间）...' : '正在根据 ' + imgs.length + ' 张参考图生成新图片...');
      if (mediaType === 'video') {
        // 视频修改：把参考图 URL 并入提示词，走 video_gen 通道
        let vPrompt = prompt;
        if (imgs.length) vPrompt += '\n参考素材：' + imgs.join('\n');
        const vPayload = { action: 'generate', prompt: vPrompt, size: width + 'x' + height, model };
        let vResult;
        try { vResult = window.Tools && Tools._callToolApi ? Tools._callToolApi('video_gen', vPayload, '视频修改') : null; } catch (e) { vResult = null; }
        if (!vResult || typeof vResult.then !== 'function') { setImagePanelGenerating(panel, false, '当前无法调用视频生成接口'); return; }
        vResult.then(data => {
          let url = data && (data.url || (data.data && (data.data.url || ((data.data.videos || [])[0] || {}).url)));
          if (!url && data && data.videos && data.videos[0]) url = data.videos[0].url;
          if (url) {
            applyMediaNodeUrl(panel._imageNode.id, url, prompt, 'video');
            refreshPanelLink(panel);
            setImagePanelGenerating(panel, false, '视频生成完成');
            if (window.ImageViewer && ImageViewer.show) { try { ImageViewer.show(url); } catch (e) {} }
          } else setImagePanelGenerating(panel, false, (data && data.error) || '视频生成失败');
        }).catch(() => { setImagePanelGenerating(panel, false, '视频生成失败'); });
        return;
      }
      const payload = { action: 'edit_multi', prompt, size: width + 'x' + height, model, image_urls: imgs };
      let result;
      try { result = window.Tools && Tools._callToolApi ? Tools._callToolApi('image_gen', payload, '图片修改') : null; } catch (e) { result = null; }
      if (!result || typeof result.then !== 'function') { setImagePanelGenerating(panel, false, '当前无法调用生图接口'); return; }
      result.then(data => {
        const url = data && (data.url || (data.data && data.data.url) || (data.result && data.result.url));
        if (url) {
          applyMediaNodeUrl(panel._imageNode.id, url, prompt, 'image');
          refreshPanelLink(panel);
          setImagePanelGenerating(panel, false, '生成完成');
          // 统一输出：图片修改完成后右侧浮动查看窗同步显示
          if (window.ImageViewer) ImageViewer.show(url);
        } else setImagePanelGenerating(panel, false, (data && data.error) || '生成失败');
      }).catch(() => { setImagePanelGenerating(panel, false, '生成失败'); });
    });
    return panel;
  }

  // 双击画布空白处：直接弹出「创建对话框」双栏面板（左=文本模型，右=视觉功能），不再显示三按钮工具条
  var _panelMo = null;
  function openDualPanels(clientX, clientY) {
    // 【i整理 v3】面板一律挂 body + position:fixed + 屏幕坐标，与画布缩放彻底解耦：
    // 此前普通画布滚轮缩小（scale<1）后双击，面板挂 canvasContent 内被 transform 等比缩小到无法使用。
    // 落点 origin 仍按画布 scale 换算（保持创建位置正确），仅显示层不再参与缩放。
    var _orgMode = !!(window.MinimapOrganize && typeof MinimapOrganize.isActive === 'function' && MinimapOrganize.isActive());
    const host = document.body;
    // 双击弹出创建面板时立即隐藏画布中央的引导提示（不等真正创建对话框后才消失）
    var _hint = document.getElementById('canvasHint');
    if (_hint && _hint.style.display !== 'none') {
      _hint.style.display = 'none';
      // 标记由面板触发的隐藏：面板关闭且画布仍无对话时应恢复提示
      _hint._hiddenByDualPanel = true;
    }
    // 清掉旧实例
    // 新建创建面板不应关闭已经打开的文生图面板；只替换同类创建面板。
    document.querySelectorAll('.kite-dual-create-panel').forEach(p => p.remove());
    const oldBar = document.querySelector('.kite-toolbar');
    if (oldBar) oldBar.remove();

    // 屏幕坐标 -> 画布内坐标（画布有 transform 平移+缩放：先减 rect 再除以 scale 抵消，
    // 否则画布非100%缩放时面板位置会偏离鼠标——位置bug根因）
    const rect = host.getBoundingClientRect();
    // transform-origin 为 0 0：rect = canvasContent.getBoundingClientRect() 已含 transform，
    // 即 rect.left 已等于 areaRect.left + view.x，故 local = (clientX - rect.left) / scale。
    // 【bug修复】此前又额外减了一次 view.x/y，导致平移量被扣两遍：
    // 画布未平移时正常，平移越远偏差越大（表现为面板只在初始区域附近跟随鼠标）。
    const scale = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1;
    const origin = { x: (clientX - rect.left) / scale, y: (clientY - rect.top) / scale };
    // anchor：面板显示坐标。挂 body + fixed 定位 → 一律用屏幕坐标（clientX/Y）
    const anchor = { x: clientX, y: clientY };
    // 防御：chat 构建器未注册时给出可见提示而非静默失败（排查「双击没反应」）
    var _chatBuilder = dualPanelBuilders.get('chat');
    if (typeof _chatBuilder !== 'function') {
      try { console.error('[openDualPanels] chat 面板构建器未注册，当前已注册：', [...dualPanelBuilders.keys()]); } catch (e) {}
      try { if (window.App && App._toast) App._toast('创建面板组件未加载完成，请刷新页面（Ctrl+F5）后重试', 'warn'); } catch (e2) {}
      return { toolbar: null };
    }
    const panel = _chatBuilder(host, anchor, origin);
    if (panel) {
      panel.classList.add('kite-dual-panel');
      // 【v3】挂 body 场景下固定定位，彻底脱离画布缩放/滚动影响（创建面板永远标准大小）
      panel.style.position = 'fixed';
      // ===== 自适应：弹出后按实际尺寸 clamp 到画布可视范围，防止贴边时出屏 =====
      requestAnimationFrame(function () {
        try {
          var pw = panel.offsetWidth, ph = panel.offsetHeight;
          var vw = rect.width / _cvScale, vh = rect.height / _cvScale; // 画布坐标系下的可视尺寸
          var nx = Math.min(Math.max(anchor.x, 0), Math.max(0, vw - pw - 8));
          var ny = Math.min(Math.max(anchor.y, 0), Math.max(0, vh - ph - 8));
          if (nx !== anchor.x || ny !== anchor.y) { panel.style.left = nx + 'px'; panel.style.top = ny + 'px'; }
        } catch (e) {}
      });
      // z-index 不写死：取当前所有节点最大 z-index +1，保证永远压在普通对话节点之上
      var _maxZ = 0;
      host.querySelectorAll('.kite-node,.node,.chatbox,[class*="node"]').forEach(function (el) {
        var z = parseInt(el.style.zIndex, 10);
        if (!isNaN(z) && z > _maxZ) _maxZ = z;
      });
      var _pz = Math.max(_maxZ + 1, 10001);
      // 【i整理 v4】整理遮罩层 .minimap-organize-overlay z-index 100050：整理模式弹出创建面板
      // 时抬到其之上（100060），否则面板被遮罩盖住点不到（面板弹出后整理面板立即退出，双保险）
      if (_orgMode) _pz = 100060;
      panel.style.zIndex = _pz;
      // 同步抬高普通对话窗口的 zCounter，防止后续点击对话窗口时 ++zCounter 反超面板
      try {
        if (window.App) {
          if (typeof App.zCounter !== 'number' || App.zCounter < _pz + 1) App.zCounter = _pz + 1;
          if (App.store && typeof App.store === 'object' && 'zCounter' in App.store) App.store.zCounter = App.zCounter;
        }
      } catch (e) {}
      /* 【层级修复】面板与 #zfEmptyOverlay 不在同一层叠上下文（容器 transform 隔离），
         面板打开时给 body 加类让反应屏幕漂浮字让位；面板移除时恢复，避免空态引导被误隐藏。 */
      try {
        document.body.classList.add('zf-dual-panel-open');
        if (_panelMo) { try { _panelMo.disconnect(); } catch (e0) {} }
        _panelMo = new MutationObserver(function () {
          if (!document.querySelector('.kite-dual-create-panel')) {
            document.body.classList.remove('zf-dual-panel-open');
            try { _panelMo.disconnect(); } catch (e1) {}
            _panelMo = null;
          }
        });
        _panelMo.observe(host, { childList: true, subtree: true });
      } catch (e2) {}
    }
    return { toolbar: null };

  }

  // ---------- 文生图配置面板 ----------

  // ---- 写回共享命名空间 ----
  var __defs = {openDualPanels: openDualPanels, openImageEditPanel: openImageEditPanel, openVisionPanel: openVisionPanel, setVisionStatus: setVisionStatus};
  for (var __k in __defs) NS[__k] = __defs[__k];
})();
;

/* ==== app-kite-nodes.js ==== */
/* ============================================================
 * app-kite-nodes.js - Kite 画布模块拆分：节点：文生图面板/节点创建/事件/更新
 * 由 app-kitecanvas.js 自动拆分，共享 window.__KiteNS 命名空间。
 * 加载顺序：core -> panels -> vision -> nodes -> links（见 index.html）
 * ============================================================ */
(function () {
  'use strict';
  const NS = (window.__KiteNS = window.__KiteNS || {});
  // ---- 本文件引用的外部符号（由前面的文件定义）----
  const bezierPath = NS.bezierPath; // from earlier file
  const bindAuxPort = NS.bindAuxPort; // from earlier file
  const bindImagePanelControls = NS.bindImagePanelControls; // from earlier file
  const bindPortLinkDrag = NS.bindPortLinkDrag; // from earlier file
  const bindSourcePrompt = NS.bindSourcePrompt; // from earlier file
  const fillImageModelSelect = NS.fillImageModelSelect; // from earlier file
  const getKiteDefaultSize = NS.getKiteDefaultSize; // from earlier file
  const init = NS.init; // from earlier file
  const loadImagePanelSettings = NS.loadImagePanelSettings; // from earlier file
  const nodePortCenter = NS.nodePortCenter; // from earlier file
  const observePanelMove = NS.observePanelMove; // from earlier file
  const refreshPanelLink = NS.refreshPanelLink; // from earlier file
  // removeNode 定义在后加载的 app-kite-links.js 末尾才写回 NS；
  // 不能在加载期捕获（捕获到的永远是 undefined，会导致所有节点关闭/删除按钮点击报错失效），
  // 必须运行时经 NS 取用
  function removeNode(id) { return NS.removeNode ? NS.removeNode(id) : null; }
  const saveImagePanelSettings = NS.saveImagePanelSettings; // from earlier file
  const saveKiteDefaultSize = NS.saveKiteDefaultSize; // from earlier file
  const scheduleAllPanelRefresh = NS.scheduleAllPanelRefresh; // from earlier file
  const setImagePanelGenerating = NS.setImagePanelGenerating; // from earlier file
  const state = NS.state; // from earlier file
  // updateCurvesToNearestChat 在后加载的 app-kite-links.js 中定义，运行时经 NS 取用，不可在加载期捕获
  // ---- 本文件定义的符号（文件末尾统一写回 NS）----
// addNode, applyMediaNodeUrl, bindNodeEvents, bindPanelWindow, bindTextOutput, closeActionMenu, createNodeLink, escapeHtml, handleImagePanelResult, node_ports_setup, openImagePanel, refreshNodeLink, refreshNodeLinksOf, showActionMenu, updateImageNode, updateVideoNode


  function openImagePanel(textNode, releasePoint, keepActionMenu, sourceLinkPath) {
    if (!keepActionMenu) closeActionMenu();
    // 打开任意视觉面板（文生图等）时同样隐藏画布中央的「双击创建」引导提示
    var _hint2 = document.getElementById('canvasHint');
    if (_hint2 && _hint2.style.display !== 'none') {
      _hint2.style.display = 'none';
      _hint2._hiddenByDualPanel = true;
    }
    const old = document.querySelector('.kite-image-panel');
    if (old) old.remove();
    const panel = document.createElement('section');
    panel.className = 'kite-image-panel';
    panel.innerHTML = `<div class="kite-panel-header"><h3>文生图</h3><button type="button" class="kite-panel-close" title="关闭">✕</button></div>
      <label>提示词</label><textarea class="kite-textarea kite-panel-prompt" style="height:76px;min-height:76px;resize:vertical">${escapeHtml(textNode.text || '')}</textarea>
      <label>尺寸</label><div class="kite-size-row"><div><input class="kite-panel-width" type="number" min="64" max="4096" value="1024" aria-label="宽度"></div><button type="button" class="kite-panel-swap-size" title="反转宽高比" aria-label="反转宽高比"><span></span></button><div><input class="kite-panel-height" type="number" min="64" max="4096" value="1024" aria-label="高度"></div></div>
      <label>大模型</label><select class="kite-panel-model"></select>
      <div class="kite-panel-status"></div><div class="kite-panel-actions"><button type="button" class="kite-panel-cancel">取消</button><button type="button" class="primary kite-panel-generate">生成</button></div>`;
    // releasePoint 是视口坐标，面板挂在 canvasContent（带 transform 平移），需先转画布内坐标
    const host = document.getElementById('canvasContent') || document.body;
    const hostRect = host.getBoundingClientRect();
    const local = { x: releasePoint.x - hostRect.left, y: releasePoint.y - hostRect.top };
    const panelSize = getKiteDefaultSize('imagePanel');
    panel.style.left = (local.x + 24) + 'px';
    panel.style.top = (local.y + 24) + 'px';
    panel.style.right = 'auto';
    panel.style.width = panelSize.w + 'px';
    panel.style.height = panelSize.h + 'px';
    panel.dataset.kiteSizeKind = 'imagePanel';
    host.appendChild(panel);
    ['mousedown', 'click', 'dblclick'].forEach(type => {
      panel.addEventListener(type, e => e.stopPropagation());
    });
    bindSourcePrompt(panel, textNode, sourceLinkPath);
    // 设置持久化 + 视觉模型联动（与双击菜单文生图面板共用）
    loadImagePanelSettings(panel);
    bindImagePanelControls(panel);
    fillImageModelSelect(panel.querySelector('.kite-panel-model'));
    if (window.Models && !Models._loaded && typeof Models.load === 'function') {
      Models.load().then(function () { fillImageModelSelect(panel.querySelector('.kite-panel-model')); }).catch(function () {});
    }
    function closePanelCleanup() {
      saveImagePanelSettings(panel);
      if (panel._sourcePromptCleanup) panel._sourcePromptCleanup();
      if (panel._linkPath) { panel._linkPath.remove(); panel._linkPath = null; }
      if (panel._linkObserver && panel._unregisterPanelRefresher) { panel._unregisterPanelRefresher(); panel._linkObserver = null; }
      panel.remove();
    }
    panel.querySelector('.kite-panel-close').addEventListener('click', closePanelCleanup);
    panel.querySelector('.kite-panel-cancel').addEventListener('click', closePanelCleanup);
    bindPanelWindow(panel);
    // 右侧输出小圆点：拖出一条线，松开后在落点创建图片节点（并与面板建立持久连线，两端贴住小圆点）
    const outPort = document.createElement('div');
    outPort.className = 'kite-port kite-port-out kite-panel-out-port';
    outPort.title = '拖出以放置生成图片';
    panel.appendChild(outPort);
    const promptPort = document.createElement('div');
    promptPort.className = 'kite-port kite-port-in kite-panel-in-port';
    promptPort.title = '拖出以创建提示词面板';
    panel.appendChild(promptPort);
    bindAuxPort(promptPort, 'prompt', panel, host);
    // 输出端口绑定查看面板管线（viewer），title 只赋最终值，避免冗余赋值造成语义混乱
    outPort.title = '拖出以打开图片查看面板';
    bindAuxPort(outPort, 'viewer', panel, host);
    // 建立/重建 面板->图片节点 的持久连线（左侧贴节点入点小圆点，右侧贴面板出点小圆点）
    function createPanelLinkFor(pnl, imgNode) {
      if (pnl._linkPath) { pnl._linkPath.remove(); pnl._linkPath = null; }
      const p2 = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      p2.setAttribute('class', 'kite-curve');
      p2.dataset.from = 'panel';
      p2.dataset.to = imgNode.id;
      state.svg.appendChild(p2);
      pnl._linkPath = p2;
      pnl._imageNode = imgNode;
      if (!pnl._linkObserver) observePanelMove(pnl);
      refreshPanelLink(pnl);
    }
    panel.createPanelLink = createPanelLinkFor;
    panel.querySelector('.kite-panel-generate').addEventListener('click', () => {
      const prompt = panel.querySelector('.kite-panel-prompt').value.trim();
      const width = Math.max(64, Number(panel.querySelector('.kite-panel-width').value) || 1024);
      const height = Math.max(64, Number(panel.querySelector('.kite-panel-height').value) || 1024);
      const model = panel.querySelector('.kite-panel-model').value;
      const status = panel.querySelector('.kite-panel-status');
      saveImagePanelSettings(panel); // 生成时也记住本次设置
      if (!prompt) { status.textContent = '请输入提示词'; return; }
      if (!panel._imageNode || !state.nodes.has(panel._imageNode.id)) {
        const hr = host.getBoundingClientRect();
        const local = { x: releasePoint.x - hr.left, y: releasePoint.y - hr.top };
        panel._imageNode = addNode({ type: 'image', src: '', prompt, x: local.x + 24, y: local.y - 100, pending: true, ratio: width / height });
        if (typeof panel.createPanelLink === 'function') panel.createPanelLink(panel, panel._imageNode);
      }
      panel._imageNode.ratio = width / height;
      setImagePanelGenerating(panel, true);
      const payload = { action: 'generate', prompt, size: width + 'x' + height, model };
      let result;
      try { result = window.Tools && Tools._callToolApi ? Tools._callToolApi('image_gen', payload, '画布文生图') : null; } catch (e) { result = null; }
      if (result && typeof result.then === 'function') {
        result.then(data => handleImagePanelResult(data, prompt, textNode, panel, releasePoint)).catch(() => { setImagePanelGenerating(panel, false, '生成失败'); });
      } else {
        setImagePanelGenerating(panel, false, '当前无法调用生图接口');
      }
    });
  }

  function handleImagePanelResult(data, prompt, textNode, panel, releasePoint) {
    const url = data && (data.url || (data.data && data.data.url) || (data.result && data.result.url));
    if (url) {
      // 从提示词节点拉线弹出的面板：图片节点跟随提示词节点右侧，再次生成更新同一节点
      const host = document.getElementById('canvasContent') || document.body;
      const hr = host.getBoundingClientRect();
      const local = { x: releasePoint.x - hr.left, y: releasePoint.y - hr.top };
      if (panel._imageNode && state.nodes.has(panel._imageNode.id)) {
        updateImageNode(panel._imageNode.id, { url, prompt });
      } else {
        panel._imageNode = addNode({ type: 'image', src: url, prompt, x: local.x + 24, y: local.y - 100 });
        // 建立面板->图片节点持久连线（两端贴住小圆点）
        if (typeof panel.createPanelLink === 'function') panel.createPanelLink(panel, panel._imageNode);
      }
      refreshPanelLink(panel);
      setImagePanelGenerating(panel, false, '生成完成');
      // 统一输出：生成完成后右侧浮动查看窗同步显示
      if (window.ImageViewer) ImageViewer.show(url);
    } else setImagePanelGenerating(panel, false, (data && data.error) || '生成失败');
  }

  function escapeHtml(value) {
    return String(value || '').replace(/[&<>"']/g, ch => ({ '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;' }[ch]));
  }

  // 工具面板作为画布窗口：标题栏移动，八方向调整尺寸。
  function bindPanelWindow(panel) {
    let drag = null;
    const header = panel.querySelector('.kite-panel-header');
    if (!header) return;
    header.addEventListener('mousedown', (e) => {
      if (e.target.closest('button')) return;
      drag = { sx: e.clientX, sy: e.clientY, left: panel.offsetLeft, top: panel.offsetTop };
      e.preventDefault();
    });
    const handles = ['nw','ne','se','sw'];
    handles.forEach((dir) => {
      const handle = document.createElement('span');
      handle.className = 'kite-panel-resize kite-panel-resize-' + dir;
      handle.dataset.dir = dir;
      panel.appendChild(handle);
      handle.addEventListener('mousedown', (e) => {
        drag = { mode: 'resize', dir, sx: e.clientX, sy: e.clientY, left: panel.offsetLeft, top: panel.offsetTop, width: panel.offsetWidth, height: panel.offsetHeight };
        e.preventDefault();
        e.stopPropagation();
      });
    });
    const move = (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.sx, dy = e.clientY - drag.sy;
      if (drag.mode === 'resize') {
        let left = drag.left, top = drag.top, width = drag.width, height = drag.height;
        if (drag.dir.includes('e')) width = Math.max(240, drag.width + dx);
        if (drag.dir.includes('w')) { width = Math.max(240, drag.width - dx); left = drag.left + drag.width - width; }
        if (!panel.classList.contains('kite-dual-create-panel')) {
          if (drag.dir.includes('s')) height = Math.max(180, drag.height + dy);
          if (drag.dir.includes('n')) { height = Math.max(180, drag.height - dy); top = drag.top + drag.height - height; }
        }
        Object.assign(panel.style, { left: left + 'px', top: top + 'px', width: width + 'px' });
        if (!panel.classList.contains('kite-dual-create-panel')) panel.style.height = height + 'px';
      } else {
        panel.style.left = (drag.left + dx) + 'px';
        panel.style.top = (drag.top + dy) + 'px';
      }
    };
    const up = () => {
      if (drag && drag.mode === 'resize' && panel.dataset.kiteSizeKind) {
        saveKiteDefaultSize(panel.dataset.kiteSizeKind, panel.offsetWidth, panel.offsetHeight);
      }
      drag = null;
    };
    document.addEventListener('mousemove', move);
    document.addEventListener('mouseup', up);
  }

  function closeActionMenu() {
    const menu = document.querySelector('.kite-action-menu');
    if (menu && typeof menu._cleanupLink === 'function') menu._cleanupLink();
    if (menu) menu.remove();
  }

  function showActionMenu(textNode, x, y, link) {
    closeActionMenu();
    const menu = document.createElement('div');
    menu.className = 'kite-action-menu';
    menu.style.left = Math.min(x + 8, window.innerWidth - 180) + 'px';
    menu.style.top = Math.min(y + 8, window.innerHeight - 70) + 'px';
    menu.innerHTML = '<div class="kite-action-menu-head">创建节点</div><button type="button" data-create="image"><span class="kite-action-icon">🖼️</span><span class="kite-action-port"></span>文生图</button><button type="button" data-create="prompt"><span class="kite-action-icon">✎</span><span class="kite-action-port"></span>提示词</button>';
    const button = menu.querySelector('button[data-create="image"]');
    let linked = false;
    let dismissTimer = null;
    const refreshLink = () => {
      if (!link || !link.path || !link.path.isConnected) return;
      const hr = (state.canvas || document.body).getBoundingClientRect();
      const sp = textNode.el.querySelector('.kite-output-port');
      if (!sp) return;
      const source = sp.getBoundingClientRect();
      const target = button.querySelector('.kite-action-port').getBoundingClientRect();
      link.path.setAttribute('d', bezierPath(source.left + source.width / 2 - hr.left, source.top + source.height / 2 - hr.top, target.left + target.width / 2 - hr.left, target.top + target.height / 2 - hr.top));
    };
    const cleanupLink = () => {
      if (dismissTimer) { clearTimeout(dismissTimer); dismissTimer = null; }
      if (link && link.path) link.path.remove();
      document.removeEventListener('mousemove', refreshLink);
      window.removeEventListener('resize', refreshLink);
    };
    const dismiss = () => {
      if (!linked) cleanupLink();
      menu.remove();
    };
    menu._cleanupLink = cleanupLink;
    button.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      linked = true;
      if (dismissTimer) { clearTimeout(dismissTimer); dismissTimer = null; }
      refreshLink();
      openImagePanel(textNode, { x, y }, true, link && link.path ? link.path : null);
    });
    menu.querySelector('button[data-create="prompt"]').addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      linked = true;
      cleanupLink();
      const host = state.canvas || document.getElementById('canvasContent') || document.body;
      const hr = host.getBoundingClientRect();
      const promptNode = addNode({ type: 'text', text: '', x: x - hr.left + 24, y: y - hr.top - 70 });
      if (promptNode) createNodeLink(textNode, promptNode);
      menu.remove();
    });
    document.body.appendChild(menu);
    refreshLink();
    document.addEventListener('mousemove', refreshLink);
    window.addEventListener('resize', refreshLink);
    dismissTimer = setTimeout(dismiss, 3000);
    setTimeout(() => document.addEventListener('mousedown', function dismissOnOutsideClick(e) {
      if (!e.target || !menu.contains(e.target)) dismiss();
      document.removeEventListener('mousedown', dismissOnOutsideClick);
    }, { once: true }), 0);
  }

  // ---------- 自动落点：优先放在来源对话右侧（多个结果依序错开），避免离对话太远/互相叠压 ----------
  // 坐标系：canvasContent 局部坐标（节点 left/top 直接使用）
  function pickAutoPos(w, h, preferChatId) {
    const canvasEl = state.canvas || document.getElementById('canvasContent');
    const hr = (canvasEl || document.body).getBoundingClientRect();
    const vw = window.innerWidth, vh = window.innerHeight;
    // 依序错开：按已有节点数轮转偏移，避免同一落点叠压
    const seq = state.nodes.size;
    const dx = (seq % 4) * 28, dy = (seq % 6) * 36;

    // 优先锚定指定对话；否则取视口中心最近的可见对话（视为"当前"对话）
    let rect = null;
    if (preferChatId) {
      const el = document.getElementById(preferChatId);
      if (el && el.classList && el.classList.contains('chatbox') && el.offsetParent !== null) rect = el.getBoundingClientRect();
    }
    if (!rect) {
      let bestD = Infinity;
      document.querySelectorAll('.chatbox').forEach(c => {
        if (c.offsetParent === null) return;
        const r = c.getBoundingClientRect();
        const d = Math.hypot(r.left + r.width / 2 - vw / 2, r.top + r.height / 2 - vh / 2);
        if (d < bestD) { bestD = d; rect = r; }
      });
    }

    if (!rect) {
      // 无可见对话兜底：视口中央
      return { x: Math.round((vw / 2 - w / 2) - hr.left + dx), y: Math.round(Math.max(8, (vh / 2 - h / 2) - hr.top + dy)) };
    }

    // 首选：对话右侧，顶部对齐
    let x = rect.right - hr.left + 48 + dx;
    let y = rect.top - hr.top + 8 + dy;
    // 右侧放不下 → 对话左侧
    if (hr.left + x + w > vw - 24) {
      x = rect.left - hr.left - 48 - w - dx;
      y = rect.top - hr.top + 8 + dy;
    }
    // 左侧也放不下 → 对话下方居中
    if (hr.left + x < 24) {
      x = rect.left + rect.width / 2 - hr.left - w / 2 + dx;
      y = rect.bottom - hr.top + 24 + dy;
    }
    // 纵向越界贴底
    if (hr.top + y + h > vh - 16) y = (vh - 16 - h) - hr.top;
    if (y < 8) y = 8;
    return { x: Math.round(x), y: Math.round(y) };
  }

  // ---------- 创建节点 ----------
  // data: { type:'image'|'video'|'text', src, prompt, text, chatId?, x?, y? }
  function addNode(data) {
    init();
    const id = 'kn' + (state.nextId++);

    const nodeKind = data.type === 'text' ? 'prompt' : 'image';
    const nodeSize = getKiteDefaultSize(nodeKind);
    // 工作区恢复时按存档尺寸重建
    const sizeW = (data.w && data.w > 40) ? data.w : nodeSize.w;
    const sizeH = (data.h && data.h > 40) ? data.h : nodeSize.h;

    // 未显式指定坐标时自动落点：来源对话右侧依序排布（修复：原先固定屏幕中心，离对话太远且互相叠压）
    let x = data.x, y = data.y;
    if (x == null || y == null) {
      const pos = pickAutoPos(sizeW, sizeH, data.chatId);
      if (x == null) x = pos.x;
      if (y == null) y = pos.y;
    }
    // 防跑飞：把节点钳制在当前可视区域内（修复：节点/恢复工作区后跑到屏幕外看不见）
    try {
      const hostC = state.canvas || document.getElementById('canvasContent');
      if (hostC) {
        const hrC = hostC.getBoundingClientRect();
        const vw = window.innerWidth, vh = window.innerHeight;
        const minX = -hrC.left + 24, minY = -hrC.top + 24;
        const maxX = -hrC.left + vw - sizeW - 24, maxY = -hrC.top + vh - sizeH - 24;
        if (maxX >= minX) x = Math.min(Math.max(x, minX), maxX);
        if (maxY >= minY) y = Math.min(Math.max(y, minY), maxY);
      }
    } catch (e) {}
    const el = document.createElement('div');
    el.className = 'kite-node kite-node-' + (data.type || 'image');
    el.dataset.id = id;
    el.dataset.kiteSizeKind = nodeKind;
    el.style.left = x + 'px';
    el.style.top  = y + 'px';
    el.style.width = sizeW + 'px';
    el.style.height = sizeH + 'px';
    el.style.zIndex = ++state.zIndex;

    // 文本节点与媒体节点共用同一套拖动/缩放容器。
    if (data.type === 'text') {
      el.classList.add('kite-node-text');
      const header = document.createElement('div');
      header.className = 'kite-text-header kite-node-bar';
      header.innerHTML = '<span class="kite-node-type">✎</span><span class="kite-node-title" title="双击可重命名">提示词</span><span class="kite-node-count">0</span><button type="button" class="kite-text-close" title="关闭 (Del)">✕</button>';
      // 标题双击重命名：回车/失焦保存到 node.title，Esc 还原
      const titleEl = header.querySelector('.kite-node-title');
      const countEl = header.querySelector('.kite-node-count');
      const renameCommit = (save) => {
        if (!titleEl.isContentEditable) return;
        titleEl.contentEditable = 'false';
        const nv = (titleEl.textContent || '').trim().slice(0, 40) || '提示词';
        titleEl.textContent = nv;
        if (save) node.title = nv;
      };
      titleEl.addEventListener('dblclick', (e) => {
        e.stopPropagation();
        titleEl.contentEditable = 'true';
        titleEl.focus();
        try { const r = document.createRange(); r.selectNodeContents(titleEl); const s = getSelection(); s.removeAllRanges(); s.addRange(r); } catch (err) {}
      });
      titleEl.addEventListener('keydown', (e) => {
        e.stopPropagation();
        if (e.key === 'Enter') { e.preventDefault(); renameCommit(true); titleEl.blur(); }
        else if (e.key === 'Escape') { titleEl.textContent = node.title || '提示词'; renameCommit(false); }
      });
      titleEl.addEventListener('blur', () => renameCommit(true));
      const updateCount = () => { try { countEl.textContent = String((input.value || '').length); } catch (e) {} };
      // 缩放手柄拖拽后标记手动高度，让 textarea 填满剩余空间（保持关闭按钮贴右）
      el.addEventListener('mousedown', (e) => {
        const hd = e.target.closest('.kite-handle');
        if (hd && hd.dataset.handle && hd.dataset.handle.includes('s')) {
          requestAnimationFrame(() => { el.classList.add('kite-manual-height'); autoGrowPrompt(input, true); });
        }
      }, true);
      const body = document.createElement('div');
      body.className = 'kite-text-body';
      const input = document.createElement('textarea');
      input.className = 'kite-textarea';
      input.placeholder = '输入图片描述...';
      input.value = data.text || data.prompt || '';
      updateCount();
      // 背景适配文字尺寸：不支持 field-sizing 的浏览器用 JS 自适应高度
      requestAnimationFrame(() => autoGrowPrompt(input));
      function autoGrowPrompt(ta, manual) {
        try {
          if (manual && el.classList.contains('kite-manual-height')) { ta.style.height = '100%'; return; }
          if (CSS.supports && CSS.supports('field-sizing', 'content')) return;
          ta.style.height = 'auto';
          ta.style.height = Math.min(Math.max(ta.scrollHeight, 56), 420) + 'px';
          el.style.height = 'auto';
        } catch (e) {}
      }
      body.appendChild(input);
      el.appendChild(header);
      el.appendChild(body);
      // 已移除：提示词节点右侧输出端口小球（kite-output-port）
    } else {
      // 媒体区
      const media = document.createElement('div');
      media.className = 'kite-node-media';
      if (data.type === 'video') {
        const v = document.createElement('video');
        v.src = data.src;
        v.controls = true;
        v.autoplay = true;
        v.loop = true;
        v.muted = true;
        v.playsInline = true;
        media.appendChild(v);
      } else {
        const img = document.createElement('img');
        img.src = data.src || '';
        img.alt = data.prompt || '';
        media.appendChild(img);
        // 无 src 时显示加载占位
        if (!data.src) {
          const loading = document.createElement('div');
          loading.className = 'kite-node-loading';
          loading.setAttribute('aria-label', '图片渲染中');
          media.appendChild(loading);
        }
        // 原图比例只用于后续等比缩放，不覆盖用户配置的图片缩略图默认尺寸。
        img.addEventListener('load', () => {
          const r = img.naturalWidth / img.naturalHeight;
          if (isFinite(r) && r > 0) node.ratio = r;
        });
      }
      const bar = document.createElement('div');
      bar.className = 'kite-node-bar';
      bar.innerHTML = `
        <span class="kite-node-type">${data.type === 'video' ? '🎬' : '🖼️'}</span>
        <span class="kite-node-title" title="${escapeHtml(data.prompt || '')}">${escapeHtml((data.prompt || '').slice(0, 30))}</span>
        <span class="kite-node-actions">
          <button class="kite-btn-zoom" title="放大">⤢</button>
          <button class="kite-btn-del" title="删除">✕</button>
        </span>`;
      // 拖拽条放顶部，媒体区在下方
      el.appendChild(bar);
      el.appendChild(media);
      // 媒体节点（图片/视频）：左侧入点 + 右侧出点小圆点，支持连入连出
      const inPort = document.createElement('div');
      inPort.className = 'kite-port kite-port-in kite-node-in-port';
      inPort.title = '输入端口（可连入）';
      el.appendChild(inPort);
      const outPort = document.createElement('div');
      outPort.className = 'kite-port kite-port-out kite-node-out-port';
      outPort.title = '输出端口（拖出连线）';
      el.appendChild(outPort);
      node_ports_setup(inPort, outPort);
    }

    // 仅四个角落的调节手柄（上下左右边手柄已移除）
    const handles = ['nw','ne','se','sw'];
    handles.forEach(h => {
      const hd = document.createElement('div');
      hd.className = 'kite-handle kite-handle-' + h;
      hd.dataset.handle = h;
      el.appendChild(hd);
    });

    state.canvas.appendChild(el);

    const node = { id, type: data.type || 'image', text: data.text || data.prompt || '', x, y, w: sizeW, h: sizeH, ratio: data.ratio || 0, el };
    state.nodes.set(id, node);
    bindNodeEvents(node);
    if (data.type === 'text') bindTextOutput(node);
    if (data.type === 'text') {
      el.querySelector('.kite-textarea').addEventListener('mousedown', e => e.stopPropagation());
      const close = el.querySelector('.kite-text-close');
      if (close) close.addEventListener('click', (e) => { e.stopPropagation(); removeNode(node.id); });
    }
    // 生成中：节点带 loading 状态可先创建，稍后通过 updateSrc 填充图片
    if (data.pending) node.pending = true;
    return node;
  }

  // 更新图片节点内容（再次生成时复用同一节点，图片跟着更新，不重复创建）
  function applyMediaNodeUrl(id, url, prompt, type) {
    // 按类型把 URL 填入已有节点；若节点类型不匹配则移除重建为对应类型
    const node = state.nodes.get(id);
    if (node && node.type === (type || 'image')) {
      if (type === 'video') return updateVideoNode(id, { url, prompt });
      return updateImageNode(id, { url, prompt });
    }
    if (!node) return null;
    const x = node.x, y = node.y, ratio = node.ratio;
    const oldId = id;
    removeNode(id);
    const newNode = addNode({ type: type === 'video' ? 'video' : 'image', src: url, prompt: prompt || '', x, y, ratio });
    // 【修复】类型切换重建后，把所有仍指向旧节点的面板连线重新挂到新节点上，避免连线永久断开
    if (newNode) {
      document.querySelectorAll('.kite-image-panel').forEach(p => {
        if (p._imageNode && p._imageNode.id === oldId) {
          if (typeof p.createPanelLink === 'function') p.createPanelLink(p, newNode);
          else { p._imageNode = newNode; }
        }
      });
      scheduleAllPanelRefresh();
    }
    return newNode;
  }
  // 更新视频节点内容
  function updateVideoNode(id, data) {
    const node = state.nodes.get(id);
    if (!node || node.type !== 'video') return null;
    let v = node.el.querySelector('.kite-node-media video');
    const loading = node.el.querySelector('.kite-node-loading');
    if (loading) loading.remove();
    if (!v) {
      v = document.createElement('video');
      v.controls = true; v.autoplay = true; v.loop = true; v.muted = true; v.playsInline = true;
      node.el.querySelector('.kite-node-media').appendChild(v);
    }
    if (data.url) { v.src = data.url; v.play().catch(() => {}); node.pending = false; }
    const title = node.el.querySelector('.kite-node-title');
    if (title && data.prompt) {
      title.textContent = (data.prompt || '').slice(0, 30);
      title.title = data.prompt;
    }
    NS.updateCurvesToNearestChat(node);
    return node;
  }
  function updateImageNode(id, data) {
    const node = state.nodes.get(id);
    if (!node || node.type !== 'image') return null;
    const img = node.el.querySelector('.kite-node-media img');
    const loading = node.el.querySelector('.kite-node-loading');
    if (loading) loading.remove();
    if (img && data.url) {
      img.src = data.url;
      node.pending = false;
    }
    const title = node.el.querySelector('.kite-node-title');
    if (title && data.prompt) {
      title.textContent = (data.prompt || '').slice(0, 30);
      title.title = data.prompt;
    }
    NS.updateCurvesToNearestChat(node);
    return node;
  }

  // ---------- 媒体节点小圆点：左入右出，可拖出连线到其他节点入点 ----------
  function node_ports_setup(inPort, outPort) {
    const el = inPort.parentElement;
    const nodeId = el.dataset.id;
    // 统一管线：出点拉出宽3预览线，松开时命中其它节点/改图面板则建立持久连线
    bindPortLinkDrag(outPort, (_p, _cp, vp) => {
      // 先看是否落在改图面板的输入小圆上（提示词/参考图输入）
      // 【修复】按视口坐标外扩 14px 命中容差，并支持直接落在面板上就近接入对应端口
      const expanded = document.elementsFromPoint(vp.x, vp.y)
        .concat(document.elementsFromPoint(vp.x + 14, vp.y), document.elementsFromPoint(vp.x - 14, vp.y),
                document.elementsFromPoint(vp.x, vp.y - 14), document.elementsFromPoint(vp.x, vp.y + 14));
      let editPanelEl = null;
      for (const t of expanded) {
        const p = t.closest && t.closest('.kite-edit-panel');
        if (p) { editPanelEl = p; break; }
      }
      if (editPanelEl && typeof editPanelEl.connectNodeToEdit === 'function') {
        if (editPanelEl.connectNodeToEdit(nodeId)) return;
      }
      // 命中检测：落在哪个 kite-node 上（排除自身）
      const hitEl = document.elementsFromPoint(vp.x, vp.y)
        .find(t => t.closest && t.closest('.kite-node') && t.closest('.kite-node').dataset.id !== nodeId);
      if (!hitEl) return;
      const targetEl = hitEl.closest('.kite-node');
      const target = state.nodes.get(targetEl.dataset.id);
      if (!target) return;
      // 建立持久连线：源节点出点 -> 目标节点入点
      createNodeLink(state.nodes.get(nodeId), target);
    });
  }
  // 建立 节点->节点 持久连线（from 出点 / to 入点），替换旧的
  function createNodeLink(fromNode, toNode) {
    if (!fromNode || !toNode || fromNode.id === toNode.id) return null;
    state.svg.querySelectorAll(`[data-from="${fromNode.id}"][data-to="${toNode.id}"]`).forEach(s => s.remove());
    const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    p.setAttribute('class', 'kite-curve');
    p.dataset.from = fromNode.id;
    p.dataset.to = toNode.id;
    state.svg.appendChild(p);
    if (!fromNode._nodeLinks) fromNode._nodeLinks = [];
    fromNode._nodeLinks.push(p);
    if (!toNode._nodeLinks) toNode._nodeLinks = [];
    toNode._nodeLinks.push(p);
    refreshNodeLink(fromNode, toNode, p);
    return p;
  }
  function refreshNodeLink(fromNode, toNode, p) {
    const a = nodePortCenter(fromNode, 'out');
    const b = nodePortCenter(toNode, 'in');
    p.setAttribute('d', bezierPath(a.x, a.y, b.x, b.y));
  }
  // 节点移动/缩放后，刷新与该节点相关的所有节点↔节点连线
  function refreshNodeLinksOf(node) {
    state.svg.querySelectorAll(`[data-from="${node.id}"],[data-to="${node.id}"]`).forEach(p => {
      if (p.dataset.from === 'panel') return; // 面板连线由 updateCurvesToNearestChat 里统一刷新
      const f = state.nodes.get(p.dataset.from), t = state.nodes.get(p.dataset.to);
      if (f && t) refreshNodeLink(f, t, p);
    });
  }


  function bindTextOutput(node) {
    const port = node.el.querySelector('.kite-output-port');
    if (!port) return;
    // 统一管线：拉出宽3预览线，松开时先尝试接入改图面板，否则弹出动作菜单
    bindPortLinkDrag(port, (_p, cp, vp) => {
      const ep = document.elementsFromPoint(vp.x, vp.y)
        .map(t => t.closest && t.closest('.kite-edit-panel')).find(Boolean);
      if (!(ep && typeof ep.connectNodeToEdit === 'function' && ep.connectNodeToEdit(node.id))) {
        showActionMenu(node, vp.x, vp.y, null);
      }
    });
  }

  // ---------- 节点事件：拖动 / 缩放 ----------
  function bindNodeEvents(node) {
    const el = node.el;
    let drag = null;

    // 拖动
    el.querySelector('.kite-node-bar').addEventListener('mousedown', (e) => {
      if (e.target.tagName === 'BUTTON') return;
      el.classList.add('dragging');
      drag = { mode: 'move', sx: e.clientX, sy: e.clientY, ox: node.x, oy: node.y };
      if (window.SFX) SFX.play('grab');
      e.preventDefault();
    });

    // 缩放手柄（图片节点按生成比例等比缩放）
    el.querySelectorAll('.kite-handle').forEach(hd => {
      hd.addEventListener('mousedown', (e) => {
        const ratio = (node.type === 'image' && node.ratio) ? node.ratio : 0;
        drag = { mode: 'resize', dir: hd.dataset.handle, ratio, sx: e.clientX, sy: e.clientY, ox: node.x, oy: node.y, ow: node.w, oh: node.h };
        e.preventDefault();
        e.stopPropagation();
      });
    });

    // 选中：普通=单选；Ctrl=加选/切换；Alt=减选
    el.addEventListener('mousedown', (e) => {
      if (e.button !== 0) return;
      if (e.ctrlKey || e.altKey) {
        e.preventDefault();
        e.stopPropagation();
        if (e.altKey) { el.classList.remove('selected'); return; }
        // Ctrl：已选中则取消，未选中则加入
        el.classList.toggle('selected');
        if (el.classList.contains('selected')) el.style.zIndex = ++state.zIndex;
        return;
      }
      state.canvas.querySelectorAll('.kite-node').forEach(n => n.classList.remove('selected'));
      el.classList.add('selected');
      el.style.zIndex = ++state.zIndex;
    });

    // 按钮
    const deleteButton = el.querySelector('.kite-btn-del');
    if (deleteButton) deleteButton.addEventListener('click', (e) => { e.stopPropagation(); if (window.SFX) SFX.play('trash'); removeNode(node.id); });
    const zoomButton = el.querySelector('.kite-btn-zoom');
    if (zoomButton) zoomButton.addEventListener('click', (e) => {
      e.stopPropagation();
      const url = el.querySelector('img,video')?.src;
      if (!url) return;
      const m = document.createElement('div');
      m.className = 'kite-modal';
      // 【XSS 纵深加固 issue#7】url 经 src 属性直插，属性转义防引号逃逸
      const escAttr = s => String(s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
      m.innerHTML = `<div class="kite-modal-inner">${node.type === 'video' ? `<video src="${escAttr(url)}" controls autoplay loop muted></video>` : `<img src="${escAttr(url)}">`}<span class="kite-modal-close">✕</span></div>`;
      m.addEventListener('click', () => m.remove());
      document.body.appendChild(m);
    });

    document.addEventListener('mousemove', (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.sx, dy = e.clientY - drag.sy;
      if (drag.mode === 'move') {
        node.x = drag.ox + dx;
        node.y = drag.oy + dy;
        el.style.left = node.x + 'px';
        el.style.top  = node.y + 'px';
        NS.updateCurvesToNearestChat(node);
        refreshNodeLinksOf(node);
      } else if (drag.mode === 'resize') {
        const d = drag.dir;
        // 等比缩放：图片节点保持宽高比（与文生图生成比例一致），文本节点自由缩放
        if (drag.ratio) {
          const ratio = drag.ratio;
          let dx2 = 0, dy2 = 0;
          if (d.includes('e')) dx2 = dx;
          if (d.includes('s')) dy2 = dy;
          if (d.includes('w')) dx2 = -dx;
          if (d.includes('n')) dy2 = -dy;
          // 取变化幅度较大的轴作为基准，另一轴按比例跟随
          let scale = Math.abs(dx2) >= Math.abs(dy2) ? dx2 : dy2 * ratio;
          let newW = Math.max(120, drag.ow + scale);
          let newH = Math.max(90, drag.oh + newW / ratio - drag.ow / ratio);
          node.w = newW; node.h = newH;
          el.style.width = node.w + 'px'; el.style.height = node.h + 'px';
          if (d.includes('w')) node.x = drag.ox + (drag.ow - node.w);
          if (d.includes('n')) node.y = drag.oy + (drag.oh - node.h);
          if (d.includes('w')) el.style.left = node.x + 'px';
          if (d.includes('n')) el.style.top  = node.y + 'px';
        } else {
          if (d.includes('e')) { node.w = Math.max(120, drag.ow + dx); el.style.width = node.w + 'px'; }
          if (d.includes('s')) { node.h = Math.max(90,  drag.oh + dy); el.style.height = node.h + 'px'; }
          if (d.includes('w')) { node.w = Math.max(120, drag.ow - dx); node.x = drag.ox + (drag.ow - node.w); el.style.width = node.w + 'px'; el.style.left = node.x + 'px'; }
          if (d.includes('n')) { node.h = Math.max(90,  drag.oh - dy); node.y = drag.oy + (drag.oh - node.h); el.style.height = node.h + 'px'; el.style.top = node.y + 'px'; }
        }
        NS.updateCurvesToNearestChat(node);
        refreshNodeLinksOf(node);
      }
    });
    document.addEventListener('mouseup', () => {
      if (!drag) return;
      if (drag.mode === 'resize') {
        saveKiteDefaultSize(el.dataset.kiteSizeKind, node.w, node.h);
      }
      if (drag.mode === 'move' && (Math.abs(node.x - drag.ox) > 3 || Math.abs(node.y - drag.oy) > 3) && window.SFX) SFX.play('drop');
      el.classList.remove('dragging');
      drag = null;
    });
  }


  // ---- 写回共享命名空间 ----
  var __defs = {addNode: addNode, applyMediaNodeUrl: applyMediaNodeUrl, bindNodeEvents: bindNodeEvents, bindPanelWindow: bindPanelWindow, bindTextOutput: bindTextOutput, closeActionMenu: closeActionMenu, createNodeLink: createNodeLink, escapeHtml: escapeHtml, handleImagePanelResult: handleImagePanelResult, node_ports_setup: node_ports_setup, openImagePanel: openImagePanel, refreshNodeLink: refreshNodeLink, refreshNodeLinksOf: refreshNodeLinksOf, showActionMenu: showActionMenu, updateImageNode: updateImageNode, updateVideoNode: updateVideoNode};
  for (var __k in __defs) NS[__k] = __defs[__k];
})();
;

/* ==== app-kite-links.js ==== */
/* ============================================================
 * app-kite-links.js - Kite 画布模块拆分：连线刷新/节点连线/暴露 window.KiteCanvas API
 * 由 app-kitecanvas.js 自动拆分，共享 window.__KiteNS 命名空间。
 * 加载顺序：core -> panels -> vision -> nodes -> links（见 index.html）
 * ============================================================ */
(function () {
  'use strict';
  const NS = (window.__KiteNS = window.__KiteNS || {});
  // ---- 本文件引用的外部符号（由前面的文件定义）----
  const addNode = NS.addNode; // from earlier file
  const bezierPath = NS.bezierPath; // from earlier file
  const init = NS.init; // from earlier file
  const openDualPanels = NS.openDualPanels; // from earlier file
  const refreshPanelLink = NS.refreshPanelLink; // from earlier file
  const state = NS.state; // from earlier file
  const updateImageNode = NS.updateImageNode; // from earlier file
  // ---- 本文件定义的符号（文件末尾统一写回 NS）----
// removeNode, updateCurvesToNearestChat


  function removeNode(id) {
    const n = state.nodes.get(id);
    if (!n) return;
    n.el.remove();
    state.nodes.delete(id);
    state.svg.querySelectorAll(`[data-from="${id}"],[data-to="${id}"]`).forEach(s => s.remove());
  }

  // ---------- 曲线：自动连接节点和最近的对话 ----------
  function updateCurvesToNearestChat(node) {
    // 提示词等文本节点默认不自动连线（手动从小圆点拖出才连）；视频节点按要求也不自动连线；仅图片等媒体节点自动连最近对话
    if (node && (node.type === 'text' || node.type === 'video')) return;
    // 只移除非“面板连线”的旧曲线；面板连线（data-from="panel"）保留并在之后刷新
    state.svg.querySelectorAll(`path:not([data-from="panel"])[data-from="${node.id}"], path:not([data-from="panel"])[data-to="${node.id}"]`).forEach(s => s.remove());
    // 刷新所有连到该节点的面板连线（贴住小圆点）
    document.querySelectorAll('.kite-image-panel').forEach(p => {
      if (p._imageNode && p._imageNode.id === node.id) refreshPanelLink(p);
    });
    // 刷新所有以该节点为源的面板连线
    document.querySelectorAll('.kite-image-panel').forEach(p => refreshPanelLink(p));

    const chats = document.querySelectorAll('.chatbox');
    if (!chats.length) return;
    let best = null, bestD = Infinity;
    chats.forEach(c => {
      if (c.offsetParent === null) return;
      const r = c.getBoundingClientRect();
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const d = Math.hypot(cx - (node.x + node.w / 2), cy - (node.y + node.h / 2));
      if (d < bestD) { bestD = d; best = c; }
    });
    if (!best) return;
    const cr = best.getBoundingClientRect();
    const hr0 = (state.canvas || document.getElementById('canvasContent') || document.body).getBoundingClientRect();
    const cx = cr.left + cr.width / 2 - hr0.left, cy = cr.top + cr.height / 2 - hr0.top;
    const nx = node.x + node.w / 2, ny = node.y + node.h / 2;

    const p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    p.setAttribute('d', bezierPath(nx, ny, cx, cy));
    p.setAttribute('class', 'kite-curve');
    p.dataset.from = node.id;
    p.dataset.to = best.id || '';
    state.svg.appendChild(p);
  }

  // ---------- 暴露 API ----------
  window.KiteCanvas = {
    addNode,
    openDualPanels,
    addTextNode(opts) {
      opts = opts || {};
      return addNode({ type: 'text', text: opts.text || opts.prompt || '', x: opts.x, y: opts.y });
    },
    removeNode,
    // 修复：tools.js 视频生成后调用 addVideoNode({url, prompt, connectToChat}) 自动上画布，原方法不存在导致静默失效
    addVideoNode(opts) {
      opts = opts || {};
      const url = opts.url || '';
      if (!url) return null;
      // 转换为 addNode 需要的 {type, src, prompt, chatId} 格式
      // 用户要求：生成视频后不自动连线，不传 chatId
      return addNode({ type: 'video', src: url, prompt: opts.prompt || '' });
    },
    // 生图/修图完成后自动上画布：addImageNode({url, prompt, connectToChat})
    addImageNode(opts) {
      opts = opts || {};
      const url = opts.url || '';
      if (!url) return null;
      // 同一 prompt 的图片节点若已存在则更新（避免重复创建）
      const exist = Array.from(state.nodes.values()).find(n => n.type === 'image' && n.pending);
      if (exist) return updateImageNode(exist.id, { url, prompt: opts.prompt || '' });
      // 用户要求：生成图片后不自动连线，不传 chatId
      return addNode({ type: 'image', src: url, prompt: opts.prompt || '' });
    },
    // 显式更新图片节点
    updateImageNode,
    clear() {
      state.nodes.forEach((_, id) => removeNode(id));
    },
    list() { return Array.from(state.nodes.values()); },
    init,
  };

  // 页面加载完自动初始化
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  // ---- 写回共享命名空间 ----
  var __defs = {removeNode: removeNode, updateCurvesToNearestChat: updateCurvesToNearestChat};
  for (var __k in __defs) NS[__k] = __defs[__k];
})();
;

/* ==== app-quick-note.js ==== */
/* ============================================================
 * app-quick-note.js - 随手标题（画布便签标记）
 * 功能：在创建对话框中点击「随手标题」，在画布对应位置创建一个小标签；
 *      回车确认 / 双击可再编辑 / 空内容回车取消 / 悬停出 ✕ 直接删除 / 可拖动。
 * 节点挂在 canvasContent 内，随画布平移缩放（用户确认：跟随画布）。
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
      '@keyframes qnFlash{0%,100%{transform:scale(1);}50%{transform:scale(1.18);}}' +
      // 【v7.3】水吸动画：被磁吸时像水珠一样"啪"地贴上并轻微回弹
      '.quick-note.qn-snap-in{animation:qnSnapIn .45s cubic-bezier(.34,1.56,.64,1);}' +
      '@keyframes qnSnapIn{0%{transform:translateY(10px) scaleY(.82) scaleX(1.08);opacity:.55;}' +
      '55%{transform:translateY(-3px) scaleY(1.08) scaleX(.96);opacity:1;}' +
      '100%{transform:translateY(0) scale(1);}}' +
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

  /* ---- 【v7.8】随手标题回归「跟随画布摄像机」（用户拍板，推翻 v7.5~v7.7 反向补偿）----
   * i缩小整理模式里标题就是世界坐标元素：随 z 轴滚轮缩放一起缩小/放大——
   * 整理时缩小让位不挡缩略对话框，想看清哪条就滚轮放大到哪里再读（缩小后放大才看得到）。
   * 实现：平时不再给节点叠加 scale 补偿（transform 留空），left/top 世界坐标不动，
   * 拖动/双击定位/小地图/持久化与画布其它节点行为完全一致。
   * 唯一例外：正在编辑的标题（.qn-input 已插入）仍按 1/画布scale 反向补偿（夹 1~14），
   * 否则总览态 0.12 缩放下输入框只有约 1.6px 高没法打字（v7.6 中键双击总览创建依赖此通道）。 */
  function qnFollowScale() {
    for (var i = 0; i < _notes.length; i++) {
      var el = _notes[i]._el;
      if (!el || !el.isConnected) continue;
      var t = '';
      if (el.querySelector('.qn-input')) {
        var s = Math.max(1, Math.min(14, 1 / _scale()));
        t = s > 1.01 ? 'scale(' + s.toFixed(3) + ')' : '';
      }
      if (el._qnS !== t) { el.style.transform = t; el._qnS = t; }
    }
    /* 【修复 2026-12-17】兜底收割：清点画布上全部 .quick-note——
     * 1) 无数据对应的孤儿元素（撤销回放/竞态产生的幽灵小标题）直接摘除；
     * 2) 有数据但缺 transform 补偿的（回放新元素）补齐。每 700ms 兜底调用，孤儿最多存活 0.7s。 */
    var all = hostEl().querySelectorAll('.quick-note');
    for (var j = 0; j < all.length; j++) {
      var g = all[j];
      var gid = g.dataset && g.dataset.qnId;
      var owner = gid ? _notes.find(function (n) { return n.id === gid; }) : null;
      if (!owner) { g.remove(); continue; }
      var ts = '';
      if (g.querySelector('.qn-input')) {
        var sc = Math.max(1, Math.min(14, 1 / _scale()));
        ts = sc > 1.01 ? 'scale(' + sc.toFixed(3) + ')' : '';
      }
      if (g._qnS !== ts) { g.style.transform = ts; g._qnS = ts; owner._el = g; }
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
    qnFollowScale(); /* 【v7.8】编辑态反向补偿即时生效：不等下一次滚轮/700ms 兜底，总览态下输入框立刻可用 */

    var _committed = false;
    function commit() {
      if (_committed || !input.isConnected) return; // 防止 remove 触发 blur 导致二次 commit 报错
      _committed = true;
      var v = input.value.trim();
      input.remove();
      textSpan.style.display = '';
      el.classList.remove('qn-editing');
      qnFollowScale(); /* 【v7.8】编辑结束立刻撤掉反向补偿，标题回到跟随摄像机缩放 */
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
;
