/* ============================================================
   button-fancy.js — 全系统按钮微交互增强 v1.0（bravo 2026-12-06）
   配套 public/css/button-fancy.css（基座动画在此文件，本 JS 只做增强）
   ------------------------------------------------------------
   设计：
   1) 纯事件委托（document click/mouseover）——按钮全部由 JS 动态创建
      （全仓 ~1.5 万处动态创建的按钮/HTML 串直出），委托天然覆盖
      未来新增按钮，零 MutationObserver 开销。
   2) 波纹=「声呐 ping」扩散圆环：fixed 浮层挂 body（不进按钮内部），
      animationend 自动移除，零布局侵入。
   3) 语义光晕：按按钮语义（id/class/title 文本）自动标 .zf-b-danger /
      .zf-b-primary，hover 时点亮红/蓝光晕（CSS 在基座文件）。
   4) 边界：窗口三键 #topbarMinBtn/#topbarMaxBtn/#topbarCloseBtn 与
      .zf-win-btn 归 win-controls 线（alpha），本模块完全跳过，防双特效；
      .no-zf-fx 为逃生口类。
   ============================================================ */
(function () {
  'use strict';
  if (window.__zfButtonFancy) return;
  window.__zfButtonFancy = true;

  /* 窗口控制线（alpha）的按钮：本模块不接管 */
  var WIN_IDS = { topbarMinBtn: 1, topbarMaxBtn: 1, topbarCloseBtn: 1 };

  function isWinControl(btn) {
    if (WIN_IDS[btn.id]) return true;
    if (btn.classList.contains('zf-win-btn')) return true;
    return false;
  }

  /* 危险语义（红光晕）*/
  var DANGER_RE = /(^|[\s_-])(close|del(?:ete)?|cancel|exit|stop|trash|remove)/i;
  /* 主行动语义（蓝光晕+脉冲）*/
  var PRIMARY_RE = /(^|[\s_-])(ok|save|submit|confirm|send|go|add|create|start|apply|export|generate)/i;

  function classify(btn) {
    if (btn.dataset.zfB) return; /* 已分类，幂等 */
    btn.dataset.zfB = '1';
    var sig = (btn.id || '') + ' ' + (btn.className || '') + ' ' + (btn.title || '');
    /* 类名是 SVG 串时（HTML 直出按钮）跳过文本匹配，只看 id/class */
    if (sig.length > 400) sig = (btn.id || '') + ' ' + (btn.className || '');
    if (DANGER_RE.test(sig)) {
      btn.classList.add('zf-b-danger');
      return;
    }
    if (PRIMARY_RE.test(sig)) btn.classList.add('zf-b-primary');
  }

  /* ---- 声呐 ping 波纹（fixed 浮层，不进按钮 DOM）---- */
  function ripple(btn, x, y) {
    var cs;
    try { cs = getComputedStyle(btn); } catch (e) { return; }
    var r = document.createElement('span');
    r.className = 'zf-ripple';
    var size = Math.max(btn.offsetWidth, btn.offsetHeight, 18);
    r.style.width = r.style.height = size + 'px';
    r.style.left = x + 'px';
    r.style.top = y + 'px';
    r.style.borderColor = cs.color || 'rgba(140,170,255,.9)';
    document.body.appendChild(r);
    r.addEventListener('animationend', function () { r.remove(); });
    /* 兜底：动画被禁用/极少数不触发 end 事件时，600ms 强制清 */
    setTimeout(function () { if (r.parentNode) r.remove(); }, 600);
  }

  /* ---- 点击：波纹 + primary 脉冲 ----
     【左上角冲击波修复】合成/键盘触发的 click 通常无真实坐标（clientX/Y=0 或 undefined），
     波纹会画到屏幕左上角——无坐标事件跳过波纹（保 focus 脉冲，零行为副作用）；
     带真实坐标的转发（如 chatbox-header-more fwdClick）波纹正常锚在鼠标位置。 */
  document.addEventListener('click', function (e) {
    var btn = e.target && e.target.closest ? e.target.closest('button, [role="button"]') : null;
    if (!btn || isWinControl(btn) || btn.classList.contains('no-zf-fx')) return;
    if (e.clientX == null || e.clientY == null || (!e.clientX && !e.clientY)) return; /* 无真实坐标：跳过 */
    classify(btn);
    if (btn.disabled) return;
    ripple(btn, e.clientX, e.clientY);
    if (btn.classList.contains('zf-b-primary')) {
      btn.classList.remove('zf-b-pulse');
      /* 强制 reflow 重启动画 */
      void btn.offsetWidth;
      btn.classList.add('zf-b-pulse');
      setTimeout(function () { btn.classList.remove('zf-b-pulse'); }, 350);
    }
  }, true);

  /* ---- 悬停：延迟语义分类（hover 前打标，CSS 光晕即时生效）----
     mouseenter 不冒泡，用 mouseover + closest 等效委托 */
  document.addEventListener('mouseover', function (e) {
    var btn = e.target && e.target.closest ? e.target.closest('button, [role="button"]') : null;
    if (!btn || isWinControl(btn) || btn.classList.contains('no-zf-fx')) return;
    classify(btn);
  }, true);
})();
