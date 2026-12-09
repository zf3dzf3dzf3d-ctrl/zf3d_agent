// ========== app-restart-banner.js - 后台重启黄条（d954 收敛项① 2026-12-03 bravo）==========
// 职责：检测「本页面不知情」的后台重启并提醒（只提醒不打断）。
//   - 30s 轮询 /api/health，对 boot_id（进程PID）做差分：
//       变了 = 后台发生过新进程重启（别处点了重启/外部重启/心跳自救重启）→ 弹黄条
//       不变 = 热重载（同进程）→ 不打扰
//   - 老版后台无 boot_id 字段 → 安静跳过，零误报
//   - 本页面自己触发的重启：监听 zf:backend-restarting 事件抑制弹条（重启后页面会自行刷新）
//   - localStorage 基线按 origin 隔离 → 多端口并行版本互不串扰
//   - 「稍后」关闭后同一 boot_id 不再重复弹（一次性提醒）
(function () {
  'use strict';

  var KEY = 'zf_boot_id_seen';
  var KEY_DISMISSED = 'zf_boot_id_dismissed';
  var BAR_ID = 'zfRestartBanner';
  var pendingBoot = '';      // 检测到 diff 时的当前后台 boot_id，等用户点按钮后落账
  var suppressed = false;   // 本页面主动重启期间不弹

  function host() { return location.origin; }

  function ensureBar() {
    var bar = document.getElementById(BAR_ID);
    if (bar) return bar;
    bar = document.createElement('div');
    bar.id = BAR_ID;
    var st = document.createElement('style');
    st.textContent = [
      '#' + BAR_ID + '{position:fixed;right:16px;bottom:16px;',
      'min-width:240px;max-width:420px;padding:8px 14px;',
      'background:#fffbe8;color:#7a5b00;border:1px solid #e8d48a;',
      'border-radius:8px;box-shadow:0 2px 8px rgba(0,0,0,.15);opacity:.96;',
      'font:12px/1.5 system-ui,-apple-system,sans-serif;z-index:2147482900;',
      'display:none;align-items:center;gap:10px;}',
      '#' + BAR_ID + '.show{display:flex;}',
      '#' + BAR_ID + ' .zfRB-txt{flex:1;}',
      '#' + BAR_ID + ' button{cursor:pointer;border:1px solid #d8c06a;background:transparent;',
      'color:inherit;border-radius:6px;padding:2px 10px;font:12px/1.6 system-ui;opacity:.75;}',
      '#' + BAR_ID + ' button:hover{opacity:1;background:rgba(0,0,0,.04);}',
      '#' + BAR_ID + ' button.zfRB-later{background:transparent;border-color:transparent;color:#9a8433;}'
    ].join('');
    document.head.appendChild(st);
/* 【innerHTML豁免】纯静态横幅模板（文案与按钮均为字面量） */
    bar.innerHTML =
      '<span class="zfRB-txt">后台已重启</span>' +
      '<button type="button" class="zfRB-refresh">刷新页面</button>' +
      '<button type="button" class="zfRB-later">稍后</button>';
    bar.querySelector('.zfRB-refresh').addEventListener('click', function () {
      ack(pendingBoot);
      location.reload();
    });
    bar.querySelector('.zfRB-later').addEventListener('click', function () {
      ack(pendingBoot);
      bar.classList.remove('show');
    });
    document.body.appendChild(bar);
    return bar;
  }

  function fmtTime(sec) {
    try {
      var d = new Date(sec * 1000);
      var p = function (n) { return (n < 10 ? '0' : '') + n; };
      return p(d.getHours()) + ':' + p(d.getMinutes());
    } catch (e) { return ''; }
  }

  function show(j) {
    pendingBoot = String((j && j.boot_id) || '');
    var bar = ensureBar();
    var parts = ['后台已重启'];
    var meta = [];
    if (j && j.version) meta.push('v' + j.version);
    if (j && j.started_at) { var t = fmtTime(j.started_at); if (t) meta.push(t + ' 重启'); }
    if (meta.length) parts.push('（' + meta.join(' · ') + '）');
    parts.push('，页面可能还在跑旧版本');
    bar.querySelector('.zfRB-txt').textContent = parts.join('');
    bar.classList.add('show');
  }

  function poll() {
    if (suppressed) return;
    fetch(host() + '/api/health?_=' + Date.now(), { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        if (!j || !j.ok || !j.boot_id) return;   // 老版后台无 boot_id：安静跳过
        var cur = String(j.boot_id);
        var seen = null, dismissed = null;
        try { seen = localStorage.getItem(KEY); } catch (e) {}
        try { dismissed = localStorage.getItem(KEY_DISMISSED); } catch (e) {}
        if (!seen) {
          // 首次建立基线，不弹（避免每次开页面都误报历史重启）
          try { localStorage.setItem(KEY, cur); } catch (e) {}
          return;
        }
        if (seen === cur) return;                // 进程没换：安静
        // 进程换了（检测到 diff）：暂不写基线，等用户点按钮才落账——
        // 这样多个标签页各自都能看到提醒；任一标签点过「稍后」→ 其他标签静默同步不重复弹
        if (dismissed === cur) {
          try { localStorage.setItem(KEY, cur); } catch (e) {}   // 同步基线，下次不再进 diff
          return;
        }
        show(j);
      })
      .catch(function () {});
  }

  function ack(cur) {
    // 用户点了「刷新」或「稍后」：落账已处理的新 boot_id，全组标签页静默同步
    if (!cur) return;
    try { localStorage.setItem(KEY_DISMISSED, cur); } catch (e) {}
    try { localStorage.setItem(KEY, cur); } catch (e) {}
  }

  // 本页面主动重启（如未来恢复 app-network-restart 圆点）：派发该事件即可抑制黄条
  window.addEventListener('zf:backend-restarting', function () { suppressed = true; });

  // 测试钩子：供实测验证手动触发一轮差分检查（生产无副作用，同 30s 轮询同一路径）
  window.zfRestartBannerCheck = poll;

  // ========== 重启待办台账低调 toast（alpha 2026-12-05；v2 用户令低调化 2026-12-05）==========
  // 轮询 /api/restart-ledger（与 boot 轮询同节拍）：
  //   - pending < 阈值(默认30) → 不弹任何提示条（低调为妙，宁可不出也不常驻）
  //   - alert=true（堆积>=阈值）→ 右下角 toast 仅弹一次：30 秒自动消失 + 可手动关闭；
  //       本页面周期内（直到降回阈值以下）不重复弹
  //   - 老版后台无此端点（404/非ok）→ 安静跳过，零误报
  var LEDGER_BAR_ID = 'zfRestartLedgerBar';
  var ledgerShownThisSession = false;   // 每轮堆积达阈值只弹一次（本页面周期内不再弹）
  var ledgerAutoHide = null;            // toast 自动消失定时器

  function ensureLedgerBar(red) {
    var bar = document.getElementById(LEDGER_BAR_ID);
    if (!bar) {
      bar = document.createElement('div');
      bar.id = LEDGER_BAR_ID;
      var st = document.createElement('style');
      st.textContent = [
        '#' + LEDGER_BAR_ID + '{position:fixed;right:16px;bottom:16px;max-width:360px;',
        'padding:8px 12px;font:12px/1.5 system-ui,-apple-system,sans-serif;',
        'z-index:2147482901;border-radius:8px;box-shadow:0 2px 8px rgba(0,0,0,.18);',
        'display:none;align-items:flex-start;gap:8px;opacity:.96;}',
        '#' + LEDGER_BAR_ID + '.show{display:flex;}',
        '#' + LEDGER_BAR_ID + '.amber{background:#fffbe8;color:#7a5b00;border:1px solid #e8d48a;}',
        '#' + LEDGER_BAR_ID + '.red{background:#fff0f0;color:#8f1616;border:1px solid #e8a0a0;font-weight:600;}',
        '#' + LEDGER_BAR_ID + ' .zfRL-txt{flex:1;white-space:pre-line;}',
        '#' + LEDGER_BAR_ID + ' button{cursor:pointer;border:1px solid #d8c06a;background:transparent;',
        'color:inherit;border-radius:6px;padding:2px 10px;font:12px/1.6 system-ui;flex-shrink:0;opacity:.75;}',
        '#' + LEDGER_BAR_ID + '.red button{border-color:#d8a0a0;background:transparent;color:inherit;}',
        '#' + LEDGER_BAR_ID + ' button:hover{opacity:1;background:rgba(0,0,0,.04);}'
      ].join('');
      document.head.appendChild(st);
      document.body.appendChild(bar);
    }
    bar.className = 'show ' + (red ? 'red' : 'amber');
    return bar;
  }

  function hideLedgerBar() {
    var bar = document.getElementById(LEDGER_BAR_ID);
    if (bar) bar.classList.remove('show');
  }

  function ledgerPoll() {
    if (suppressed) return;   // 本页面主动重启期间不弹
    fetch(host() + '/api/restart-ledger', { cache: 'no-store' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (j) {
        if (!j || !j.ok) return;   // 老版后台无端点：安静跳过
        var nP = (j.stats && j.stats.pending_count) || 0;
        if (j.alert) {
          // 用户令「低调为妙」：每堆积满阈值只弹一次右下角 toast，
          // 30 秒自动消失，可手动关闭；关过后本页面周期内不再弹
          if (ledgerShownThisSession) return;
          ledgerShownThisSession = true;
          var bar = ensureLedgerBar(true);
/* 【innerHTML豁免】alert_message 已内联剥毒（&<>"'全转义），nP 为数字，按钮静态 */
          bar.innerHTML = '<span class="zfRL-txt">⚠ ' + String(j.alert_message || (nP + ' 个改动等待重启生效')).replace(/[&<>"']/g, function (ch) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]; }) +
            '</span><button type="button" id="zfRLLater">知道了</button>';
          var later = document.getElementById('zfRLLater');
          if (later) later.addEventListener('click', hideLedgerBar);
          clearTimeout(ledgerAutoHide);
          ledgerAutoHide = setTimeout(hideLedgerBar, 30000);   // 30 秒后自动消失，绝不常驻
        } else {
          // 未达阈值（含重启后降回）：安静隐藏，并复位「只弹一次」标记供下一轮累积
          hideLedgerBar();
          ledgerShownThisSession = false;
        }
      })
      .catch(function () {});   // 网络异常静默：黄条绝不能比主功能吵
  }
  window.zfRestartLedgerCheck = ledgerPoll;   // 测试钩子

  function init() {
    setInterval(poll, 30000);
    setInterval(ledgerPoll, 30000);   // 台账与 boot 差分同节拍
    setTimeout(poll, 2500);   // 首轮延后：等页面就绪、避免与自家重启流程竞态
    setTimeout(ledgerPoll, 3200);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
