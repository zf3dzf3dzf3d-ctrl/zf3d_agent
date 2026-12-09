/* =====================================================================
   select-fancy.js —— 全系统下拉框微交互增强（A线·bravo 2026-12-05）
   ---------------------------------------------------------------------
   职责（纯增量，不碰任何业务逻辑）：
   1. change 脉冲闪光：任何 select 选择变化时加 .zf-sel-pulse（CSS 动画）
   2. focus 标记：加 .zf-sel-focus 供 CSS 呼吸光环（focus-visible 对原生
      弹层键盘导航覆盖不全，用 JS 类兜底）
   3. 档位型下拉识别：给档位语义的 select 打 data-zf-tier="<档位数>"，
      供 B线 zf-color-slider-select 彩色滑块组件按需接管渲染
   4. 事件委托挂 document，动态注入的 select 天然生效，零轮询
   ===================================================================== */
(function () {
  'use strict';
  if (window.__zfSelectFancy) return;           // 防双挂载
  window.__zfSelectFancy = true;

  /* 档位识别表：class/id/option 文本特征 → 档位语义
     仅打标记不接管交互；B线组件自行扫描 [data-zf-tier] 决定是否渲染滑块 */
  var TIER_PATTERNS = [
    { sel: '.zf-escape-diff', tier: 3 },                          // i密室难度 1/2/3
    { sel: '#zfmFit', tier: 3 },                                  // i漫画画质档 适应宽/高/原始
    { sel: '#mcF_think', tier: 3 },                               // 思考强度 低/中/高
    { sel: '#health-interval', tier: 7 },                         // 健康提醒间隔（range 例外保护，仅标记）
    { sel: '[data-mc-field="reasoningEffort"]', tier: 3 },
    { sel: '[data-inline-field="reasoningEffort"]', tier: 3 },
    { sel: '[data-mc-new-field="reasoningEffort"]', tier: 3 },
    { sel: '[data-reasoning-input]', tier: 3 }
  ];

  function markTier(el) {
    for (var i = 0; i < TIER_PATTERNS.length; i++) {
      try { if (el.matches(TIER_PATTERNS[i].sel)) { el.dataset.zfTier = TIER_PATTERNS[i].tier; return; } } catch (e) { /* noop */ }
    }
    /* 通用档位启发：选项数 2~5 且全为纯档位词（低中高/数字档）→ 也打标 */
    if (!el.dataset.zfTier && el.options && el.options.length >= 2 && el.options.length <= 5) {
      var tierWords = /^(低|中|高|低档|中档|高档|fast|balanced|quality|\d)$/;
      var all = true;
      for (var j = 0; j < el.options.length; j++) {
        var t = (el.options[j].textContent || '').trim();
        if (!tierWords.test(t)) { all = false; break; }
      }
      if (all) el.dataset.zfTier = el.options.length;
    }
  }

  /* 全量标记一次（含已注入的），随后靠 MutationObserver 增量 */
  function scanAll(root) {
    var list = (root || document).querySelectorAll('select');
    for (var i = 0; i < list.length; i++) markTier(list[i]);
  }

  function pulse(el) {
    el.classList.remove('zf-sel-pulse');
    /* 强制 reflow 以重启动画 */
    void el.offsetWidth;
    el.classList.add('zf-sel-pulse');
    setTimeout(function () { el.classList.remove('zf-sel-pulse'); }, 600);
  }

  document.addEventListener('change', function (e) {
    var el = e.target;
    if (el && el.tagName === 'SELECT') pulse(el);
  }, true);

  document.addEventListener('focusin', function (e) {
    if (e.target && e.target.tagName === 'SELECT') e.target.classList.add('zf-sel-focus');
  }, true);
  document.addEventListener('focusout', function (e) {
    if (e.target && e.target.tagName === 'SELECT') e.target.classList.remove('zf-sel-focus');
  }, true);

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () { scanAll(); });
  } else {
    scanAll();
  }

  new MutationObserver(function (muts) {
    for (var i = 0; i < muts.length; i++) {
      var m = muts[i];
      for (var j = 0; j < m.addedNodes.length; j++) {
        var n = m.addedNodes[j];
        if (n.nodeType !== 1) continue;
        if (n.tagName === 'SELECT') markTier(n);
        else if (n.querySelectorAll) scanAll(n);
      }
    }
  }).observe(document.documentElement, { childList: true, subtree: true });

  console.log('[select-fancy] 微交互增强已挂载（change脉冲/focus光环/档位标记）');
})();
