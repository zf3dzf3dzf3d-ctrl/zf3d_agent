/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== app-tableviewer.js ==== */
/* ============================================================
 * app-tableviewer.js — 数据表查看器（浏览 table_memory 建的表）
 * 后端：GET /api/table-viewer?action=list|rows
 * 入口：任务本面板头部「🗄」按钮 + window.TableViewer.open()
 * v2：表头点击排序（升/降序） + 窗口边缘/角落自由调整大小
 * ============================================================ */
(function () {
  'use strict';

  var API = '/api/table-viewer';
  var openState = false;
  var win = null;
  var currentTable = null;
  // 排序状态
  var sortCol = null;
  var sortDir = 1; // 1=升序 -1=降序
  var lastRowsData = null;

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  // ---------- 位置/尺寸记忆 ----------
  function loadState(key) {
    try { return JSON.parse(localStorage.getItem(key)); } catch (e) { return null; }
  }
  function saveState(key, obj) {
    try { localStorage.setItem(key, JSON.stringify(obj)); } catch (e) {}
  }

  // ---------- 窗口拖拽移动 ----------
  function makeDraggable(el, handle) {
    handle.style.cursor = 'move';
    handle.addEventListener('mousedown', function (e) {
      if (e.button !== 0) return;
      if (e.target.closest && e.target.closest('.tv-close')) return;
      var rect = el.getBoundingClientRect();
      var ox = e.clientX - rect.left, oy = e.clientY - rect.top;
      function mv(ev) {
        el.style.left = Math.min(Math.max(0, ev.clientX - ox), window.innerWidth - 80) + 'px';
        el.style.top = Math.min(Math.max(0, ev.clientY - oy), window.innerHeight - 40) + 'px';
        el.style.right = 'auto';
      }
      function up() {
        document.removeEventListener('mousemove', mv);
        document.removeEventListener('mouseup', up);
        saveState('tv_win_pos', { x: parseFloat(el.style.left), y: parseFloat(el.style.top) });
      }
      document.addEventListener('mousemove', mv);
      document.addEventListener('mouseup', up);
      e.preventDefault();
    });
  }

  // ---------- 窗口边缘/角落拖拽缩放 ----------
  function makeResizable(el) {
    var edges = [
      { cls: 'tv-rz-n',  dir: 'n'  }, { cls: 'tv-rz-s',  dir: 's'  },
      { cls: 'tv-rz-e',  dir: 'e'  }, { cls: 'tv-rz-w',  dir: 'w'  },
      { cls: 'tv-rz-ne', dir: 'ne' }, { cls: 'tv-rz-nw', dir: 'nw' },
      { cls: 'tv-rz-se', dir: 'se' }, { cls: 'tv-rz-sw', dir: 'sw' }
    ];
    edges.forEach(function (edge) {
      var h = document.createElement('div');
      h.className = edge.cls;
      el.appendChild(h);
      h.addEventListener('mousedown', function (e) {
        if (e.button !== 0) return;
        e.preventDefault(); e.stopPropagation();
        var rect = el.getBoundingClientRect();
        var sx = e.clientX, sy = e.clientY;
        var o = { l: rect.left, t: rect.top, w: rect.width, h: rect.height };
        var d = edge.dir;
        function mv(ev) {
          var dx = ev.clientX - sx, dy = ev.clientY - sy;
          var l = o.l, t = o.t, w = o.w, hh = o.h;
          if (d.indexOf('e') > -1) w = Math.max(360, o.w + dx);
          if (d.indexOf('s') > -1) hh = Math.max(220, o.h + dy);
          if (d.indexOf('w') > -1) { w = Math.max(360, o.w - dx); l = o.l + (o.w - w); }
          if (d.indexOf('n') > -1) { hh = Math.max(220, o.h - dy); t = o.t + (o.h - hh); }
          el.style.left = l + 'px'; el.style.top = t + 'px';
          el.style.right = 'auto';
          el.style.width = Math.min(w, window.innerWidth) + 'px';
          el.style.height = Math.min(hh, window.innerHeight) + 'px';
        }
        function up() {
          document.removeEventListener('mousemove', mv);
          document.removeEventListener('mouseup', up);
          saveState('tv_win_size', { w: parseFloat(el.style.width), h: parseFloat(el.style.height) });
        }
        document.addEventListener('mousemove', mv);
        document.addEventListener('mouseup', up);
      });
    });
  }

  // ---------- API ----------
  function apiGet(params) {
    return fetch(API + '?' + params).then(function (r) { return r.json(); });
  }

  function refresh() {
    var body = document.getElementById('tv-body');
    if (currentTable) {
      apiGet('action=rows&table=' + encodeURIComponent(currentTable)).then(function (d) {
        lastRowsData = d;
        renderRows(d, currentTable);
      });
    } else {
      apiGet('action=list').then(renderList);
    }
  }

  // ---------- 创建窗口 ----------
  function ensureWin() {
    if (win) return;
    win = document.createElement('div');
    win.id = 'tv-win';
    win.innerHTML =
      '<div class="tv-head" id="tv-head">' +
        '<span style="font-size:16px">🗄</span>' +
        '<span class="tv-title">数据表查看器</span>' +
        '<span class="tv-refresh" id="tv-refresh" title="刷新">⟳</span>' +
        '<span class="tv-close" id="tv-close" title="关闭">✕</span>' +
      '</div>' +
      '<div class="tv-body" id="tv-body"></div>';
    document.body.appendChild(win);

    var st = document.createElement('style');
    st.textContent = [
      '#tv-win{position:fixed;top:60px;right:340px;z-index:2147482100;width:680px;max-width:96vw;height:480px;max-height:92vh;',
      '  background:linear-gradient(160deg,rgba(10,14,28,.96),rgba(16,20,40,.92));',
      '  border:1px solid rgba(0,240,255,.25);border-radius:14px;box-shadow:0 12px 50px rgba(0,0,0,.6);',
      '  display:none;flex-direction:column;font-family:system-ui,sans-serif;color:#dbe9f5;overflow:hidden;min-width:360px;min-height:220px}',
      '#tv-win.open{display:flex}',
      '.tv-head{display:flex;align-items:center;gap:10px;padding:12px 14px;border-bottom:1px solid rgba(0,240,255,.18)}',
      '.tv-title{flex:1;font-weight:700;letter-spacing:1px;color:#6ff3ff;text-shadow:0 0 14px rgba(0,240,255,.55)}',
      '.tv-refresh{cursor:pointer;color:#6ff3ff;font-size:16px}.tv-refresh:hover{text-shadow:0 0 10px rgba(0,240,255,.8)}',
      '.tv-close{cursor:pointer;color:#9db4c8;opacity:.75;width:24px;height:24px;display:inline-flex;align-items:center;justify-content:center}.tv-close:hover{opacity:1;color:#ff8899}',
      '.tv-body{flex:1;overflow:auto;padding:10px 12px;font-size:12px}',
      '.tv-empty{color:#7a93a8;text-align:center;padding:30px 0}',
      '.tv-tlist{display:flex;flex-direction:column;gap:6px}',
      '.tv-table-item{display:flex;align-items:center;gap:10px;padding:9px 12px;border:1px solid rgba(0,240,255,.15);border-radius:10px;cursor:pointer;background:rgba(255,255,255,.03)}',
      '.tv-table-item:hover{border-color:rgba(0,240,255,.5);background:rgba(0,240,255,.07)}',
      '.tv-tname{font-weight:600;color:#aeeaff;flex:1}',
      '.tv-tcount{font-size:11px;color:#7a93a8}',
      '.tv-back{cursor:pointer;color:#6ff3ff;font-weight:600;margin-bottom:8px;display:inline-block}',
      '.tv-back:hover{text-shadow:0 0 8px rgba(0,240,255,.6)}',
      '.tv-grid{border-collapse:collapse;width:100%;white-space:nowrap}',
      '.tv-grid th{position:sticky;top:0;background:rgba(10,20,40,.95);color:#6ff3ff;font-weight:600;text-align:left;padding:7px 10px;',
      '  border-bottom:1px solid rgba(0,240,255,.35);cursor:pointer;user-select:none}',
      '.tv-grid th:hover{background:rgba(0,240,255,.12)}',
      '.tv-grid th .tv-sort{font-size:10px;margin-left:4px;color:#ffd76f}',
      '.tv-grid td{padding:6px 10px;border-bottom:1px solid rgba(255,255,255,.06);color:#cfe3f2;max-width:260px;overflow:hidden;text-overflow:ellipsis}',
      '.tv-grid tr:hover td{background:rgba(0,240,255,.05)}',
      '.tv-grid td.tv-id,.tv-grid th.tv-id{color:#5a7d96;font-size:11px}',
      // ---- 缩放手柄（8 个方位）----
      '.tv-rz-n,.tv-rz-s{position:absolute;left:10px;right:10px;height:6px;cursor:ns-resize}',
      '.tv-rz-e,.tv-rz-w{position:absolute;top:10px;bottom:10px;width:6px;cursor:ew-resize}',
      '.tv-rz-ne,.tv-rz-nw,.tv-rz-se,.tv-rz-sw{position:absolute;width:14px;height:14px;cursor:nwse-resize}',
      '.tv-rz-n{top:-3px}.tv-rz-s{bottom:-3px}.tv-rz-e{right:-3px}.tv-rz-w{left:-3px}',
      '.tv-rz-ne{top:-4px;right:-4px;cursor:nesw-resize}.tv-rz-nw{top:-4px;left:-4px}',
      '.tv-rz-se{bottom:-4px;right:-4px}.tv-rz-sw{bottom:-4px;left:-4px}',
      '.tv-rz-se::after{content:"";position:absolute;right:3px;bottom:3px;width:8px;height:8px;',
      '  border-right:2px solid rgba(0,240,255,.5);border-bottom:2px solid rgba(0,240,255,.5);border-radius:2px}'
    ].join('');
    document.head.appendChild(st);

    document.getElementById('tv-close').addEventListener('click', function () { toggle(false); });
    document.getElementById('tv-refresh').addEventListener('click', function () { refresh(); });

    // 恢复位置与尺寸
    var p = loadState('tv_win_pos');
    if (p && typeof p.x === 'number') {
      win.style.left = Math.min(Math.max(0, p.x), window.innerWidth - 120) + 'px';
      win.style.top = Math.min(Math.max(0, p.y), window.innerHeight - 60) + 'px';
      win.style.right = 'auto';
    }
    var sz = loadState('tv_win_size');
    if (sz && sz.w >= 360) {
      win.style.width = Math.min(sz.w, window.innerWidth) + 'px';
      win.style.height = Math.min(sz.h, window.innerHeight) + 'px';
    }
    makeDraggable(win, document.getElementById('tv-head'));
    makeResizable(win);
  }

  function toggle(v) {
    ensureWin();
    openState = typeof v === 'boolean' ? v : !openState;
    win.classList.toggle('open', openState);
    if (openState) refresh();
  }

  // ---------- 渲染：表列表 ----------
  function renderList(tables) {
    var body = document.getElementById('tv-body');
    if (!tables || !tables.length) {
      body.innerHTML = '<div class="tv-empty">还没有数据表<br>让 AI 用 table_memory 工具建一个吧</div>';
      return;
    }
    var html = ['<div class="tv-tlist">'];
    tables.forEach(function (t) {
      html.push('<div class="tv-table-item" data-table="' + esc(t.name) + '">' +
        '<span>🗂</span><span class="tv-tname">' + esc(t.name) + '</span>' +
        '<span class="tv-tcount">' + t.count + ' 行 · ' + esc((t.created_at || '').slice(0, 10)) + '</span></div>');
    });
    html.push('</div>');
    body.innerHTML = html.join('');
    body.querySelectorAll('.tv-table-item').forEach(function (el) {
      el.addEventListener('click', function () {
        currentTable = el.dataset.table;
        sortCol = null; sortDir = 1;
        renderRows(null, currentTable);
      });
    });
  }

  // ---------- 排序 ----------
  function sortedRows(rows, cols) {
    if (!sortCol) return rows;
    var idx = cols.indexOf(sortCol);
    return rows.slice().sort(function (a, b) {
      var va = a[sortCol], vb = b[sortCol];
      if (va == null) va = '';
      if (vb == null) vb = '';
      if (typeof va === 'object') va = JSON.stringify(va);
      if (typeof vb === 'object') vb = JSON.stringify(vb);
      var na = parseFloat(va), nb = parseFloat(vb);
      var r;
      if (!isNaN(na) && !isNaN(nb) && String(na) === String(va).trim() && String(nb) === String(vb).trim()) {
        r = na - nb; // 数值排序
      } else {
        r = String(va).localeCompare(String(vb), 'zh-CN');
      }
      return r * sortDir;
    });
  }

  // ---------- 渲染：表数据网格 ----------
  function renderRows(d, tableName) {
    var body = document.getElementById('tv-body');
    if (!d || !d.ok) {
      body.innerHTML = '<span class="tv-back" id="tv-back">← 返回表列表</span><div class="tv-empty">' + esc((d && d.error) || '加载失败') + '</div>';
      bindBack();
      return;
    }
    var cols = d.columns || [];
    var rows = sortedRows(d.rows || [], cols);
    var html = ['<span class="tv-back" id="tv-back">← 返回表列表</span>'];
    html.push('<div style="color:#6ff3ff;font-weight:600;margin-bottom:6px">🗂 ' + esc(tableName) +
      ' <span style="color:#7a93a8;font-weight:400;font-size:11px">' + d.count + ' 行 · 点击表头可排序</span></div>');
    html.push('<table class="tv-grid"><thead><tr>');
    cols.forEach(function (c) {
      var label = esc(c === '_created_at' ? '创建时间' : c);
      var arrow = '';
      if (sortCol === c) arrow = '<span class="tv-sort">' + (sortDir === 1 ? '▲' : '▼') + '</span>';
      html.push('<th class="' + (c === 'id' || c === '_created_at' ? 'tv-id' : '') + '" data-col="' + esc(c) + '">' + label + arrow + '</th>');
    });
    html.push('</tr></thead><tbody>');
    rows.forEach(function (r) {
      html.push('<tr>');
      cols.forEach(function (c) {
        var v = r[c];
        if (v != null && typeof v === 'object') v = JSON.stringify(v);
        html.push('<td class="' + (c === 'id' || c === '_created_at' ? 'tv-id' : '') + '" title="' + esc(v) + '">' + esc(v) + '</td>');
      });
      html.push('</tr>');
    });
    html.push('</tbody></table>');
    if (!d.count) html.push('<div class="tv-empty">空表，还没有记录</div>');
    body.innerHTML = html.join('');
    bindBack();
    // 绑定表头排序点击
    body.querySelectorAll('.tv-grid th').forEach(function (th) {
      th.addEventListener('click', function () {
        var c = th.dataset.col;
        if (sortCol === c) { sortDir = -sortDir; } else { sortCol = c; sortDir = 1; }
        renderRows(lastRowsData, tableName);
      });
    });
  }

  function bindBack() {
    var back = document.getElementById('tv-back');
    if (back) back.addEventListener('click', function () {
      currentTable = null; sortCol = null; sortDir = 1; refresh();
    });
  }

  // ---------- 对外接口 ----------
  window.TableViewer = {
    open: function (table) {
      toggle(true);
      if (table) { currentTable = table; sortCol = null; sortDir = 1; refresh(); }
    },
    close: function () { toggle(false); },
    toggle: function () { toggle(); }
  };

  // ---------- 启动 ----------
  function injectIntoTasknotes() {
    var head = document.querySelector('#tn-panel .tn-head');
    if (!head || document.getElementById('tn-btn-tableviewer')) return;
    var btn = document.createElement('span');
    btn.id = 'tn-btn-tableviewer';
    btn.textContent = '🗄';
    btn.title = '数据表查看器';
    btn.style.cssText = 'cursor:pointer;font-size:14px;margin-left:6px;';
    btn.addEventListener('click', function (e) { e.stopPropagation(); window.TableViewer.open(); });
    var closeBtn = head.querySelector('.tn-close');
    if (closeBtn) head.insertBefore(btn, closeBtn);
    else head.appendChild(btn);
  }

  function boot() {
    ensureWin();
    var tries = 0;
    var timer = setInterval(function () {
      tries++;
      var head = document.querySelector('#tn-panel .tn-head');
      if (head) { clearInterval(timer); injectIntoTasknotes(); }
      else if (tries > 100) clearInterval(timer);
    }, 500);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
;

/* ==== app-health.js ==== */
// ========== app-health.js - 健康守护（纯报时器模式） =========
// 规则（2026-09-09 定：与对话系统完全解耦，只是给"人"的报时提醒）：
// 1. 每隔 intervalMinutes（30~60分钟）弹出休息提醒，单按钮：点击后进入宽限期
// 2. 关闭后继续工作满 graceMinutes(10分钟) → 弹出强制休息倒计时（无按钮，到点自动结束）
//    ——不再禁用任何输入、不拦截发送、不暂停 Agent 循环；对话照常可用
// 3. 所有计时只在"人在"（有鼠标/键盘活动）时走，人离开计时暂停，回来继续
// 4. 倒计时用 Web Worker 计时：人离开电脑也照样走，到点自动消失
// 5. 设置面板可调间隔，仅限 30~60 分钟

var HealthGuard = {

    // ===== 配置（强制启用，间隔可调 30~60） =====
    _config: {
        intervalMinutes: 30,     // 休息提醒间隔（分钟），30~60
        forceLockMinutes: 10,    // 强制锁定（休息）时长（分钟）
        voiceEnabled: true,      // 语音播报开关（默认开，多实例只有抢到锁的实例发声）
        graceMinutes: 10,        // 关闭提醒后继续工作多久触发强制锁定（分钟）
    },

    // ===== 内部状态 =====
    _tickTimer: null,            // 1 秒主循环定时器
    _activeWorkSeconds: 0,       // 累计"活跃工作"秒数（本周期，人在时才累计）
    _graceSeconds: 0,            // 关闭提醒后累计的"再干一会儿"秒数
    _snoozeUsed: false,          // 本次周期是否已用过"再干一会儿"
    _isLocked: false,            // 是否处于强制锁定状态
    _lockRemainSeconds: 0,       // 锁定剩余秒数（人在时递减）
    _countdownTimer: null,       // 锁定倒计时显示定时器
    _exerciseAnimIdx: 0,         // 当前体操动作索引
    _exerciseTimer: null,        // 体操动画切换定时器
    _isCountingDown: false,      // 是否处于 3-2-1 预警倒计时阶段
    _preLockFailsafeTimer: null, // 3-2-1 预警硬兜底定时器（时钟源全挂时强制收口）
    _lockTotalSeconds: 0,        // 本次锁定总时长（进度条用）
    _titleFlashTimer: null,      // 后台标题闪烁定时器

    // 人在不在检测（2026-09-23 修订 2：修复"人在其他软件工作、网页整天在后台→一天不提醒"）：
    // 浏览器收不到 OS 级输入事件，网页在后台时 input 事件天然为零——
    // 若依赖"零输入→人离开"，用户在别的软件干活时会永远被判离开、计时暂停。
    // 因此：只有页面【可见】时的输入才用于判活；页面不可见时，
    // 一律视为"人在电脑前"（久坐提醒恰恰针对这种场景），照常计时、照常提醒，
    // 靠 系统通知 + 标题闪烁 + 声音 兜底（页面被挡住时人能看到通知）。
    // 真正离开（锁屏/合盖离开电脑）时页面也不可见，计时会继续——这是有意取舍：
    // 宁可多提醒一次，也不能整天不提醒。彻底离开可手动点"离开一下"暂停。
    _IDLE_THRESHOLD_SEC: 300,
    // 用户离开超过该秒数（10分钟）→ 工作计时清零（人已经休息过了）
    _IDLE_RESET_SEC: 600,
    _lastActivityTime: Date.now(),
    _lastInputTs: 0,
    _lastTickTime: 0,
    _lastVisibilityState: 'visible',

    // 体操动作列表（纯 CSS 动画 class 名）
    _exerciseActions: [
        { name: '伸展运动', cssClass: 'ex-stretch', icon: '🙆', tip: '双手向上伸展，深呼吸~' },
        { name: '转颈运动', cssClass: 'ex-neck',    icon: '🔄', tip: '缓慢转动脖子，左右各5次' },
        { name: '扩胸运动', cssClass: 'ex-chest',   icon: '💪', tip: '双手向后扩展，活动肩胛骨' },
        { name: '眼部运动', cssClass: 'ex-eyes',    icon: '👀', tip: '上下左右看，缓解眼疲劳' },
        { name: '扭腰运动', cssClass: 'ex-waist',   icon: '🤸', tip: '双手叉腰，左右扭动腰部' },
        { name: '深蹲运动', cssClass: 'ex-squat',   icon: '🦵', tip: '缓慢深蹲5次，活动下肢' },
    ],

    // ===== 初始化 =====
    init: function() {
        var self = this;
        // 热更新安全：清理旧定时器
        if (self._tickTimer) clearInterval(self._tickTimer);
        if (window.__healthGuardTimerId) {
            clearInterval(window.__healthGuardTimerId);
            window.__healthGuardTimerId = null;
        }
        if (window.__healthGuardOldTimerId) {
            clearInterval(window.__healthGuardOldTimerId);
            window.__healthGuardOldTimerId = null;
        }
        // 活跃监听（鼠标移动/点击/键盘/滚动 = 人在）
        ['mousemove', 'mousedown', 'keydown', 'wheel', 'touchstart'].forEach(function(evt) {
            document.addEventListener(evt, function() {
                // 节流：1 秒内多次输入只记录一次，减少高频 mousemove 的开销
                var now = Date.now();
                if (now - self._lastInputTs > 1000) {
                    self._lastInputTs = now;
                    self._lastActivityTime = now;
                    self._restResetDone = false; // 人回来了，休息清零标志复位，下个周期可再次触发
                }
            }, { passive: true });
        });
        // 首次用户手势时机预申请系统通知权限（2026-09-23 新增）：
        // Notification.requestPermission 必须在用户手势上下文调用才可靠，
        // 提前到用户第一次点击/按键时就申请，到点提醒才能直接弹系统通知
        if ('Notification' in window && Notification.permission === 'default') {
            var _reqPerm = function() {
                try { Notification.requestPermission().catch(function() {}); } catch (e) {}
                ['mousedown', 'keydown', 'touchstart'].forEach(function(evt) {
                    document.removeEventListener(evt, _reqPerm);
                });
            };
            ['mousedown', 'keydown', 'touchstart'].forEach(function(evt) {
                document.addEventListener(evt, _reqPerm, { once: false, passive: true });
            });
        }
        this.loadConfig(function() {
            // 数据库持久化：启动时从服务端恢复今日已活跃秒数（跨刷新累计，跨天清零）
            try {
                fetch('/api/health/state').then(function(r) { return r.json(); }).then(function(d) {
                    if (d && d.ok && d.active_seconds > self._activeWorkSeconds) {
                        self._activeWorkSeconds = d.active_seconds;
                    }
                }).catch(function() {});
            } catch (e) {}
            self.startTimer();
        });
    },

    // ===== 人在吗？ =====
    // 规则（2026-09-25 修订：修复"睡觉/离开后回来计时不清零→秒弹提醒"）：
    // 页面可见 → 用真实输入判活：连续 _IDLE_THRESHOLD_SEC(15分钟) 无鼠标/键盘/滚动
    //   → 判定人已离开（睡觉/看视频/走开了），工作计时走 _tick 的清零分支；
    // 页面在后台（用户在用其他软件工作，网页被挡住/最小化）→ 仍然算"人在电脑前"，
    //   浏览器收不到 OS 级输入，不能靠"零输入"判离开；
    //   久坐提醒恰恰针对这种场景，不能因为网页在后台就暂停计时；
    // 页面后台到点提醒时，通过 系统通知 + 标题闪烁 + 声音 提醒（弹窗切回来也能看到）。
    _IDLE_THRESHOLD_SEC: 900,

    _isUserActive: function() {
        // 页面在后台 → 人在用其他软件，算"人在电脑前"（久坐提醒主场景）
        if (document.visibilityState !== 'visible') return true;
        // 页面可见 → 用真实输入判活（可见时浏览器能收到鼠标/键盘/滚动事件，
        // _lastActivityTime 会被持续刷新；零输入超过 15 分钟 = 人走开/睡觉了）
        return (Date.now() - this._lastActivityTime) < this._IDLE_THRESHOLD_SEC * 1000;
    },


    // ===== 加载配置 =====
    loadConfig: function(callback) {
        var self = this;
        fetch('/api/health/config')
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data && data.ok && data.config) {
                    var cfg = data.config;
                    if (cfg.intervalMinutes) self._config.intervalMinutes = cfg.intervalMinutes;
                    if (cfg.forceLockMinutes) self._config.forceLockMinutes = cfg.forceLockMinutes;
                    if (cfg.graceMinutes) self._config.graceMinutes = cfg.graceMinutes;
                    if (cfg.voiceEnabled !== undefined) self._config.voiceEnabled = !!cfg.voiceEnabled;
                }
                if (callback) callback();
            })
            .catch(function() {
                if (callback) callback();
            });
    },

    // ===== 保存配置 =====
    saveConfig: function(config, callback) {
        var self = this;
        Object.assign(self._config, config);
        fetch('/api/health/config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(self._config)
        })
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data && data.ok) {
                    self.restartTimer();
                    if (callback) callback(true);
                } else {
                    if (callback) callback(false);
                }
            })
            .catch(function() {
                if (callback) callback(false);
            });
    },

    // ===== 启动主循环（每秒一跳，人在时才计时） =====
    startTimer: function() {
        var self = this;
        self.stopTimer();
        // 5 秒一次主循环（增量计时，降低定时器/判空开销，监测精度仍为秒级）
        self._lastTickTime = Date.now();
        self._tickTimer = setInterval(function() { self._tick(); }, 5000);
        window.__healthGuardTimerId = self._tickTimer;
    },

    restartTimer: function() {
        this.stopTimer();
        this.startTimer();
    },

    stopTimer: function() {
        if (this._tickTimer) {
            clearInterval(this._tickTimer);
            this._tickTimer = null;
        }
        if (window.__healthGuardTimerId) {
            clearInterval(window.__healthGuardTimerId);
            window.__healthGuardTimerId = null;
        }
    },

    // ===== 每秒主循环 =====
    _tick: function() {
        var self = this;
        if (self._isCountingDown) return; // 3-2-1 预警期间不计锁定时间
        if (self._isLocked) {
            // 锁定中：倒计时由 Web Worker/降级定时器（_lockTick）统一每秒递减，这里不重复递减。
            // 但要防"时钟源全部静默死亡"：超 5 秒无 tick（或从未 tick 过——2026-11-07 修复，
            // 旧逻辑 _lastLockTickTs 为空时看门狗永远不启动，导致剩余时间一直不减）就强制补 setInterval 兜底
            var nowTs = Date.now();
            var lastTick = self._lastLockTickTs || (self._lockDeadlineTs ? self._lockDeadlineTs - self._lockTotalSeconds * 1000 : 0);
            if (self._lockRemainSeconds > 0 && !self._countdownTimer
                && nowTs - lastTick > 5000) {
                self._stopLockClock();
                self._countdownTimer = setInterval(function() { self._lockTick(); }, 1000);
                self._lockTick();
            }
            return;
        }
        // 【2026-09-28 休息即清零】页面可见 + 鼠标/键盘零输入满 _IDLE_RESET_SEC(10分钟)
        // = 人已经离开休息过了（画布 x/y 停着不动）。无论当前处于正常周期还是
        // "再干一会儿"宽限期（_snoozeUsed），一律整周期清零 + 给回来缓冲，
        // 防"休息完一回来干一会儿又被要求再次休息"。
        // 注意：必须独立于 _isUserActive() 的 15 分钟判活阈值提前判断，
        // 否则 10~15 分钟之间的休息检测不到，宽限状态会残留到人回来。
        if (document.visibilityState === 'visible') {
            var restSec = (Date.now() - self._lastActivityTime) / 1000;
            if (restSec >= self._IDLE_RESET_SEC && !self._restResetDone) {
                self._restResetDone = true; // 一次性标志：休息完成清零只执行一次
                var hadCycle = self._activeWorkSeconds > 0 || self._snoozeUsed;
                self._zeroCycle(hadCycle,
                    '健康守护：检测到人已离开休息超过10分钟，本周期（含宽限状态）已清零，回来后重新计时');
                self._lastTickTime = Date.now();
                return;
            }
        }
        if (self._isUserActive()) {
            // 人回来了，清零离开计时
            self._idleSeconds = 0;
        } else {
            // 人离开：不靠逐秒累加（后台标签页定时器会被浏览器节流/暂停，
            // 累加永远到不了阈值），改为用真实时间戳直接计算离开时长
            var idleSec = (Date.now() - self._lastActivityTime) / 1000;
            if (idleSec >= self._IDLE_RESET_SEC) {
                var hadWork = self._activeWorkSeconds > 0;
                self._zeroCycle(hadWork, '健康守护：用户离开超过10分钟，工作计时已清零');
            }
            // 离开期间同步推进基准时间，防止回来后第一轮 delta 被封顶误加 10 秒
            self._lastTickTime = Date.now();
            return; // 人离开，工作计时暂停
        }

        // 增量计时：用两次 tick 的真实间隔累加，5 秒循环也保持秒级精度
        var now = Date.now();
        var delta = Math.min(Math.round((now - self._lastTickTime) / 1000), 10);
        self._lastTickTime = now;
        self._activeWorkSeconds += delta;
        // 数据库心跳：每 30 秒把活跃秒数上报服务端落库（失败静默，不影响本地计时）
        self._hbCount = (self._hbCount || 0) + delta;
        if (self._hbCount >= 30) {
            self._hbCount = 0;
            try {
                fetch('/api/health/heartbeat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ active_seconds: self._activeWorkSeconds })
                }).catch(function() {});
            } catch (e) {}
        }
        if (self._snoozeUsed) self._graceSeconds += delta;

        var intervalSec = (self._config.intervalMinutes || 30) * 60;
        var graceSec = (self._config.graceMinutes || 10) * 60;

        // 回来缓冲（2026-09-25）：离开被清零后，至少重新干满 20 分钟才允许提醒
        var BACK_BUFFER_SEC = 20 * 60;
        if (self._backBufferSeconds !== undefined && self._backBufferSeconds !== null) {
            self._backBufferSeconds += delta;
            if (self._backBufferSeconds < BACK_BUFFER_SEC) {
                return; // 缓冲期内不弹提醒、不进入宽限
            }
            self._backBufferSeconds = null; // 缓冲结束，恢复正常提醒
        }

        // 已用过"再干一会儿"且又干了 graceMinutes → 强制锁定
        if (self._snoozeUsed && self._graceSeconds >= graceSec) {
            self._showForceLock();
            return;
        }
        // 到达提醒间隔：先向服务端抢全局冷却锁（多实例对齐）
        // 只有抢到锁的实例弹窗+语音，其他实例/端口静默顺延 5 分钟
        if (self._activeWorkSeconds >= intervalSec) {
            self._acquireRemindLock(function(acquired) {
                if (acquired) {
                    self._showRestReminder();
                } else {
                    // 未抢到：顺延 5 分钟后再试，本轮工作计时退回 5 分钟
                    self._activeWorkSeconds = Math.max(0, self._activeWorkSeconds - 300);
                }
            });
        }
    },

    // ===== 多实例冷却锁：到点弹窗前先抢服务端全局锁 =====
    _acquireRemindLock: function(callback) {
        var self = this;
        try {
            fetch('/api/health/remind', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ intervalMinutes: self._config.intervalMinutes || 30 })
            })
                .then(function(res) { return res.json(); })
                .then(function(data) { callback(!!(data && data.acquired)); })
                .catch(function() { callback(true); }); // 接口故障放行，不影响主功能
        } catch (e) { callback(true); }
    },

    // ===== 显示休息提醒弹窗 =====
    _zeroCycle: function(needLog, logMsg) {
        this._activeWorkSeconds = 0;
        this._graceSeconds = 0;
        this._snoozeUsed = false;
        this._idleSeconds = 0;
        // 回来缓冲：清零后至少重新干满 20 分钟才允许再提醒（防"离开半天刚坐下就被赶走"）
        this._backBufferSeconds = 0;
        if (needLog && typeof Store !== 'undefined') {
            Store.addLog('info', '', 'health-reset', logMsg);
        }
    },

    // ===== 重置工作周期 =====
    _resetCycle: function() {
        this._activeWorkSeconds = 0;
        this._graceSeconds = 0;
        this._snoozeUsed = false;
        this._lastRestTime = Date.now(); // 兼容状态栏显示
        this._refreshNavViews();
    },

    // ===== 健康弹窗关闭/解锁后强制刷新导航视图 =====
    // 修复：关闭健康守护弹窗后，小地图（右下角导航）的对话方块可能消失不恢复，
    // 需新建对话才触发 updateMinimap 重绘。这里在弹窗生命周期节点主动补刷新。

    // ===== 兼容旧接口 =====
    isLocked: function() {
        return this._isLocked === true;
    },

    getLockRemaining: function() {
        return this._lockRemainSeconds || 0; // 秒
    },

    // ===== 状态栏文字 =====
    getStatus: function() {
        if (this._isLocked) {
            var remain = Math.ceil(this._lockRemainSeconds / 60);
            return '强制休息中 (' + remain + '分钟)';
        }
        var nextRest = Math.max(0, Math.ceil(((this._config.intervalMinutes || 30) * 60 - this._activeWorkSeconds) / 60));
        var awayTag = ''; // 2026-09-23：后台不再判"人不在"，始终计时
        return '活跃工作' + Math.floor(this._activeWorkSeconds / 60) + '分钟 · 下次提醒' + nextRest + '分钟' + awayTag;
    }
};
;

/* ==== app-health-ui.js ==== */
// ========== app-health-ui.js - 健康守护 UI 模块（提醒弹窗/语音/通知/休息画面/体操动画） ==========
Object.assign(HealthGuard, {
    _showRestReminder: function() {
        var self = this;
        // 本次周期第二次提醒（没用过再干一会儿却到了两次间隔）直接强制锁
        if (self._snoozeUsed) {
            self._showForceLock();
            return;
        }
        self._showRestModal(false);
        self._speak('reminder'); // 语音：主人，请休息一下吧
        self._notifyBackground('⏰ 该休息一下啦', '你已连续工作 ' + self._config.intervalMinutes + ' 分钟，起来活动一下吧~');
        try {
            fetch('/api/health/event', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ type: 'reminder', work_seconds: self._activeWorkSeconds, detail: '休息提醒' })
            }).catch(function() {});
        } catch (e) {}
        if (typeof Store !== 'undefined') {
            Store.addLog('info', '', 'health-reminder',
                '健康守护：休息提醒（每' + self._config.intervalMinutes + '分钟，工作计时仅计活跃时间）');
        }
    },

    // ===== 语音播报（speechSynthesis，纯前端零成本）=====
    // 分级文案随机轮换防机械；无中文语音包或关闭开关时静默跳过。
    _VOICE_LINES: {
        reminder: ['主人，请休息一下吧', '主人，已经工作很久啦，起来活动活动吧', '该休息咯，主人～'],
        grace: ['主人休息吧，你最多再工作十分钟了哦', '最后十分钟啦，主人抓紧收个尾哦', '再给你十分钟，之后可要强制休息了哦'],
        lock: ['好啦，现在必须休息啦', '时间到，主人必须休息啦', '休息时间到，屏幕拜拜～']
    },
    _speak: function(level) {
        var self = this;
        if (!self._config.voiceEnabled) return; // 面板开关（默认开）
        try {
            var lines = self._VOICE_LINES[level] || self._VOICE_LINES.reminder;
            var text = lines[Math.floor(Math.random() * lines.length)];
            // 【2026-09-27】与任务成功播报同款声音：优先走 /api/tts 微软在线合成
            // （默认音色晓萱 zh-CN-XiaoxuanNeural，和 tts.js 一致），失败回退本地 speechSynthesis
            var speakLocal = function() {
                try {
                    if (!('speechSynthesis' in window)) return;
                    var synth = window.speechSynthesis;
                    synth.cancel(); // 清队列，防叠加
                    var pickVoice = function() {
                        var vs = synth.getVoices() || [];
                        for (var i = 0; i < vs.length; i++) {
                            if (/^zh(\b|[-_])/i.test(vs[i].lang)) return vs[i];
                        }
                        return null; // 无中文音色：静默跳过（仍有弹窗+提示音兜底）
                    };
                    var doSpeak = function() {
                        var v = pickVoice();
                        if (!v) return;
                        var u = new SpeechSynthesisUtterance(text);
                        if (v) u.voice = v;
                        u.lang = v ? v.lang : 'zh-CN';
                        u.rate = 1; u.pitch = 1.05; u.volume = 1;
                        synth.speak(u);
                    };
                    // voices 异步加载：首次可能为空，监听 voiceschanged 补发
                    var v0 = pickVoice();
                    if (v0) { doSpeak(); }
                    else {
                        var onVoices = function() {
                            synth.removeEventListener('voiceschanged', onVoices);
                            doSpeak();
                        };
                        synth.addEventListener('voiceschanged', onVoices);
                        setTimeout(function() { synth.removeEventListener('voiceschanged', onVoices); }, 3000);
                    }
                } catch (e) {}
            };
            var speakOnline = function() {
                try {
                    // 【语音排队】挂全局语音队列（与 tts.js 共用 window.__zfVoiceChain），排队依次播，不打架
                    window.__zfVoiceChain = (window.__zfVoiceChain || Promise.resolve()).then(function() {
                        return new Promise(function(resolve) {
                            var done = false;
                            var finish = function() { if (!done) { done = true; resolve(); } };
                            setTimeout(finish, 40000); // 40 秒保险，防单条卡死队列
                            speakOnlineNow(finish);
                        });
                    }).catch(function() {});
                } catch (e) { speakLocal(); }
            };
            var speakOnlineNow = function(onFinish) {
                try {
                    if (!('speechSynthesis' in window)) { speakLocal(); onFinish && onFinish(); return; }
                    // 读 tts.js 同款音色设置（晓萱），拿不到就默认晓萱
                    var voice = null;
                    try { voice = localStorage.getItem('zfagent_tts_voice'); } catch (e) {}
                    if (!voice || voice === 'zh-CN-YaoyaoNeural' || voice === 'zh-CN-XiaoxiaoNeural' || voice === 'zh-CN-XiaoyiNeural') voice = 'zh-CN-XiaoxuanNeural';
                    var ctrl = ('AbortController' in window) ? new AbortController() : null;
                    var timer = ctrl ? setTimeout(function() { try { ctrl.abort(); } catch (e) {} }, 8000) : null;
                    fetch('/api/tts', {
                        method: 'POST',
                        headers: { 'Content-Type': 'application/json' },
                        body: JSON.stringify({ text: text, voice: voice }),
                        signal: ctrl ? ctrl.signal : undefined
                    })
                        .then(function(r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.arrayBuffer(); })
                        .then(function(buf) {
                            if (timer) clearTimeout(timer);
                            try {
                                if (!buf || buf.byteLength < 100) { speakLocal(); onFinish && onFinish(); return; } // 空音频兜底
                                if (window.speechSynthesis) window.speechSynthesis.cancel();
                                var url = URL.createObjectURL(new Blob([buf], { type: 'audio/mpeg' }));
                                var audio = new Audio(url);
                                audio.volume = 1;
                                audio.onended = function() { try { URL.revokeObjectURL(url); } catch (e) {} onFinish && onFinish(); };
                                audio.onerror = function() { try { URL.revokeObjectURL(url); } catch (e) {} speakLocal(); onFinish && onFinish(); };
                                audio.play();
                                window.__healthTtsAudio = audio;
                            } catch (e) { speakLocal(); onFinish && onFinish(); }
                        })
                        .catch(function() {
                            if (timer) clearTimeout(timer);
                            speakLocal();
                            onFinish && onFinish();
                        });
                } catch (e) { speakLocal(); onFinish && onFinish(); }
            };
            speakOnline();
        } catch (e) {}
    },

    // ===== 后台兜底提醒：系统通知 + 标题闪烁（2026-09-23 新增）=====
    // 此前 _notifyBackground 只有调用没有定义（静默 TypeError，通知从未发出过）。
    // 页面被其他软件挡住时，这是唯一能让用户看到提醒的通道。
    _notifyBackground: function(title, body) {
        var self = this;
        // 1) 系统通知（需要权限；首次在任何用户手势时机申请）
        try {
            if ('Notification' in window) {
                if (Notification.permission === 'granted') {
                    var n = new Notification(title, { body: body, tag: 'health-guard', requireInteraction: true });
                    n.onclick = function() { try { window.focus(); n.close(); } catch (e) {} };
                } else if (Notification.permission !== 'denied') {
                    // 未申请过：本次先请求，成功则立即补发这条通知
                    Notification.requestPermission().then(function(p) {
                        if (p === 'granted') {
                            try {
                                var n2 = new Notification(title, { body: body, tag: 'health-guard', requireInteraction: true });
                                n2.onclick = function() { try { window.focus(); n2.close(); } catch (e) {} };
                            } catch (e) {}
                        }
                    }).catch(function() {});
                }
            }
        } catch (e) {}
        // 2) 标题闪烁（页面在后台时浏览器标签页上也能看到）
        if (document.visibilityState !== 'visible') {
            var origTitle = document.title;
            var flash = ['⏰ 该休息了！', '⏰⏰ ' + title];
            var fi = 0;
            if (self._titleFlashTimer) clearInterval(self._titleFlashTimer);
            self._titleFlashTimer = setInterval(function() {
                document.title = flash[fi++ % 2];
                // 人回到页面后停止闪烁并恢复标题
                if (document.visibilityState === 'visible') {
                    clearInterval(self._titleFlashTimer);
                    self._titleFlashTimer = null;
                    document.title = origTitle;
                }
            }, 1000);
        }
        // 3) 声音（系统提示音，失败静默）
        try {
            var ctx = new (window.AudioContext || window.webkitAudioContext)();
            var osc = ctx.createOscillator();
            var gain = ctx.createGain();
            osc.connect(gain); gain.connect(ctx.destination);
            osc.frequency.value = 880; gain.gain.value = 0.08;
            osc.start();
            gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.6);
            osc.stop(ctx.currentTime + 0.6);
            setTimeout(function() { try { ctx.close(); } catch (e) {} }, 1000);
        } catch (e) {}
    },

    // ===== 显示休息弹窗 =====
    _showRestModal: function(isForceLock) {
        var self = this;
        if (document.getElementById('healthRestModal')) return; // 已存在

        var modal = document.createElement('div');
        modal.id = 'healthRestModal';
        modal.className = 'health-rest-overlay';
        // 强制锁定时保证永远置顶
        if (isForceLock) modal.style.zIndex = '2147483647';
        // 沉浸休息模式（2026-09-09 用户定规则）：强制休息时画面铺满全屏、
        // 背景暗色模糊，形成"该离开屏幕休息了"的沉浸氛围；
        // 网络与对话不中断（不禁用输入、不拦截发送），无按钮，到点自动结束。
        if (isForceLock) {
            modal.classList.add('force-fullscreen');
        }

        var action = self._exerciseActions[self._exerciseAnimIdx % self._exerciseActions.length];

        var buttonsHtml;
        if (isForceLock) {
            // 报时器语义（2026-09-09 用户定规则）：只提醒不强制，人可随时跳过。
            // 不再禁用输入、不影响任何对话——对话系统与此模块完全无关。
            buttonsHtml = ''; // 2026-09-11: 强制休息无按钮，到点自动结束
        } else {
            // 2026-09-26 用户定规则：单按钮单线流程，无可选项。
            // 点了唯一按钮 → 宽限 graceMinutes 倒计时 → 到点必然强制休息。
            buttonsHtml =
                '<button class="health-btn health-btn-primary" id="healthRestClose">知道了（' + self._config.graceMinutes + '分钟后强制休息）</button>';
        }

        modal.innerHTML =
            '<div class="health-rest-box' + (isForceLock ? ' force-lock' : '') + '">' +
                '<div class="health-rest-header">' +
                    (isForceLock
                        ? '<span class="health-rest-title">⏰ 休息时间提醒</span>'
                        : '<span class="health-rest-title">⏰ 该休息一下啦~</span>') +
                '</div>' +
                '<div class="health-rest-body">' +
                    '<div class="health-exercise-figure ' + action.cssClass + '" id="exerciseFigure">' +
                        '<div class="fig-head"></div>' +
                        '<div class="fig-body"></div>' +
                        '<div class="fig-arm-l"></div>' +
                        '<div class="fig-arm-r"></div>' +
                        '<div class="fig-leg-l"></div>' +
                        '<div class="fig-leg-r"></div>' +
                    '</div>' +
                    '<div class="health-exercise-label" id="exerciseLabel"></div>' +
                    '<div class="health-exercise-tip" id="exerciseTip"></div>' +
                    (isForceLock
                        ? '<div class="health-lock-countdown" id="healthLockCountdown">剩余休息时间: ' + self._config.forceLockMinutes + ':00</div>' +
                          '<div class="health-rest-progress"><div class="health-rest-progress-fill" id="healthRestProgress"></div></div>'
                        : '<div class="health-rest-tip">💡 已连续活跃工作 ' + Math.floor(self._activeWorkSeconds / 60) + ' 分钟（离开电脑的时间不计时）</div>') +
                '</div>' +
                '<div class="health-rest-actions">' + buttonsHtml + '</div>' +
            '</div>';

        document.body.appendChild(modal);

        // 2026-XX 修复：健康弹窗 z-index(2147483647) 高于窗口控制条(2147483000)，
        // 会盖住右上角最小化/最大化/关闭按钮，导致弹窗期间窗口无法操作。
        // 把控制条临时挂到弹窗内部（后插入者在上），弹窗关闭时再放回 body。
        self._dockWinCtrlInto(modal);

        // 启动体操动画切换
        self._startExerciseAnimation();

        if (isForceLock) {
            self._startLockCountdown();
            // 报时器：人可随时跳过休息（立即结束提醒并关弹窗），不强制、不影响对话
            var skipBtn = document.getElementById('healthSkipRestBtn');
            if (skipBtn) {
                skipBtn.addEventListener('click', function() {
                    if (typeof Store !== 'undefined') {
                        Store.addLog('info', '', 'health-skip',
                            '健康守护：用户跳过休息立即继续（报时提醒，不强制）');
                    }
                    self._endForceLock();
                    self._closeRestModal();
                });
            }
        } else {
            // 2026-10-11 修复"知道了（再干一会儿）按钮点不动"：改为弹窗级事件委托。
            // 旧写法逐个 getElementById 绑定，一旦按钮因任何原因被重建/克隆（样式热更新、
            // 框架补丁、防重复渲染等），绑定就丢，按钮看起来完全无响应。
            // 委托绑在弹窗容器上，冒泡天然覆盖任何重建出的同名按钮。
            modal.addEventListener('click', function(ev) {
                var btnId = ev.target && ev.target.id;
                if (btnId !== 'healthRestClose' && btnId !== 'healthSnoozeBtn') return;
                // 2026-09-23 修订：关闭提醒不再直接重置周期（否则永远到不了强制休息）。
                // 无论怎么关，都进入 graceMinutes 宽限倒计时，宽限一到必然强制休息。
                self._snoozeUsed = true;
                self._graceSeconds = 0;
                self._activeWorkSeconds = 0;
                self._closeRestModal();
                self._refreshNavViews();
                self._speak('grace'); // 宽限警告也语音播报（收口修复：grace 级原无调用点）
                if (typeof Store !== 'undefined') {
                    Store.addLog('info', '', 'health-snooze',
                        btnId === 'healthSnoozeBtn'
                            ? '健康守护：选择"再干一会儿"，' + self._config.graceMinutes + '分钟后将强制锁定'
                            : '健康守护：提醒已确认，' + self._config.graceMinutes + '分钟后将强制休息（到点自动停止）');
                }
            });
        }
    },

    // ===== 整周期清零（休息/离开检测共用，消除 _tick 内两处重复赋值） =====
    _refreshNavViews: function() {
        try {
            if (typeof App === 'undefined') return;
            // 清掉 raf 去重标记，保证本次刷新一定执行绘制
            if (App._mmRaf) { cancelAnimationFrame(App._mmRaf); App._mmRaf = 0; }
            if (typeof App.updateMinimap === 'function') App.updateMinimap();
            // 小地图重绘依赖布局完成，延迟补一次
            setTimeout(function() {
                if (App._mmRaf) { cancelAnimationFrame(App._mmRaf); App._mmRaf = 0; }
                if (typeof App.updateMinimap === 'function') App.updateMinimap();
                if (App._taskPanelOpen && typeof App._renderChatPanel === 'function') App._renderChatPanel();
            }, 350);
        } catch (e) { console.warn('[HealthGuard] 导航刷新失败:', e); }
    },

    // ===== 启动体操动画切换 =====
    _startExerciseAnimation: function() {
        var self = this;
        if (self._exerciseTimer) clearInterval(self._exerciseTimer);
        var render = function() {
            var figure = document.getElementById('exerciseFigure');
            var label = document.getElementById('exerciseLabel');
            var tip = document.getElementById('exerciseTip');
            if (!figure) {
                clearInterval(self._exerciseTimer);
                self._exerciseTimer = null;
                return;
            }
            var action = self._exerciseActions[self._exerciseAnimIdx % self._exerciseActions.length];
            self._exerciseActions.forEach(function(a) {
                figure.classList.remove(a.cssClass);
            });
            figure.classList.add(action.cssClass);
            if (label) {
                label.innerHTML = '<span class="ex-icon">' + action.icon + '</span><span class="ex-name">' + action.name + '</span>';
            }
            if (tip) {
                tip.textContent = action.tip;
            }
        };
        render();
        self._exerciseTimer = setInterval(function() {
            self._exerciseAnimIdx++;
            render();
        }, 5000); // 每5秒切换一个动作
    },

    // ===== 显示强制锁定 =====
    _showForceLock: function() {
        var self = this;
        self._speak('lock'); // 语音：好啦，现在必须休息啦
        // 先播 3-2-1 预警动画，让人有心理预期，倒计时结束再进入休息画面
        self._startPreLockCountdown();
    },

    // ===== 3-2-1 预警倒计时（全屏数字动画，数完进入休息画面） =====
});
;

/* ==== app-health-countdown.js ==== */
// ========== app-health-countdown.js - 健康守护倒计时模块（3-2-1预警/时钟工厂/强制锁定） ==========
Object.assign(HealthGuard, {
    _startPreLockCountdown: function() {
        var self = this;
        var overlay = self._buildCountdownOverlay();
        if (!overlay) return; // 已有预警遮罩则不重复启动
        self._runCountdownClock(overlay);
    },

    // ===== 构建 3-2-1 预警遮罩（DOM 创建 + 窗口控制条 dock，返回遮罩元素） =====
    _buildCountdownOverlay: function() {
        var self = this;
        if (document.getElementById('healthCountdownOverlay')) return null;

        // 移除可能存在的普通提醒弹窗（先还原窗口控制条，防止随弹窗一起被删）
        var old = document.getElementById('healthRestModal');
        if (old && old.parentNode) { self._undockWinCtrl(); old.parentNode.removeChild(old); }

        self._isCountingDown = true;
        var overlay = document.createElement('div');
        overlay.id = 'healthCountdownOverlay';
        overlay.className = 'health-countdown-overlay';
        overlay.innerHTML = '<div class="health-countdown-num" id="healthCountdownNum">3</div>';
        document.body.appendChild(overlay);
        // 3-2-1 预警同样全屏盖住窗口控制条，临时挪进来保证按钮可点
        self._dockWinCtrlInto(overlay);
        return overlay;
    },

    // ===== 驱动 3-2-1 倒计时状态机（时钟接入 + 幂等 finish + 8 秒硬兜底） =====
    _runCountdownClock: function(overlay) {
        var self = this;
        var n = 3;
        var numEl = document.getElementById('healthCountdownNum');
        // 幂等 finish + 硬兜底：无论 Worker/降级定时器哪条路挂了（含后台标签页被浏览器冻结定时器），
        // 8 秒内没数完 3 个数就强制收口进入休息画面，绝不卡在 3-2-1（2026-11-07 修复卡在"3"）
        var finished = false;
        var finish = function() {
            if (finished) return;
            finished = true;
            if (self._preLockFailsafeTimer) { clearTimeout(self._preLockFailsafeTimer); self._preLockFailsafeTimer = null; }
            self._stopWarnWorkerClock(); // 停掉预警时钟，防止 finish 被重复触发导致锁定无限重置
            overlay.classList.add('health-countdown-out');
            setTimeout(function() {
                // 先还原窗口控制条再删遮罩，防止控制条随遮罩一起被移出 DOM（消失 bug 根因）
                self._undockWinCtrl();
                if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
                self._isCountingDown = false;
                self._enterForceLock();
            }, 450);
        };
        var step = function() {
            n--;
            if (n <= 0) { finish(); return; }
            if (numEl) {
                numEl.textContent = String(n);
                numEl.classList.remove('pop');
                void numEl.offsetWidth; // 重置动画
                numEl.classList.add('pop');
            }
        };
        // 3-2-1 预警也用 Web Worker 计时：setInterval 在后台标签页会被浏览器节流/暂停，
        // 导致切窗口后数字卡住不动；Worker 不受节流，切到任何窗口都照常倒数。
        if (numEl) numEl.classList.add('pop');
        self._startWarnWorkerClock(step);
        // 硬兜底：预警总共只需 3 秒，给 8 秒上限。若时钟源全部失效（Worker 静默死亡 + 后台定时器被冻结），
        // 到点直接强制收口，画面不会永远停在"3"
        if (self._preLockFailsafeTimer) clearTimeout(self._preLockFailsafeTimer);
        self._preLockFailsafeTimer = setTimeout(finish, 8000);
    },

    // ===== 不受节流的时钟源工厂（Blob 内联 Web Worker + 看门狗降级，预警/锁定共用） =====
    // 背景：setInterval 在后台标签页会被浏览器节流/暂停；Worker 不受节流但个别 WebView 会静默失联。
    // 工厂统一封装：Worker 创建 → 3 秒内无 tick 自动降级 setInterval → stop() 统一清理。
    _makeThrottleProofClock: function(onTick) {
        var worker = null, fallbackTimer = null, watchdogTimer = null, stopped = false;
        var stop = function() {
            stopped = true;
            if (worker) { worker.terminate(); worker = null; }
            if (fallbackTimer) { clearInterval(fallbackTimer); fallbackTimer = null; }
            if (watchdogTimer) { clearTimeout(watchdogTimer); watchdogTimer = null; }
        };
        var startFallback = function() {
            if (stopped || fallbackTimer) return;
            fallbackTimer = setInterval(onTick, 1000);
        };
        try {
            // 【已审计】Blob 内联 Worker 时钟源：代码为固定字符串字面量（仅 setInterval 计时），无外部输入，安全
            var blob = new Blob(['var t=null;onmessage=function(e){if(e.data==="start"){t=setInterval(function(){postMessage("tick")},1000)}else{clearInterval(t)}}'], { type: 'application/javascript' });
            var wUrl = URL.createObjectURL(blob);
            worker = new Worker(wUrl);
            try { URL.revokeObjectURL(wUrl); } catch (e) {}
            // 看门狗：Worker 创建成功但 3 秒内收不到 tick（静默失联）时，自动停掉 Worker 降级 setInterval
            var gotTick = false;
            worker.onmessage = function() {
                gotTick = true;
                if (!stopped) onTick();
            };
            worker.postMessage('start');
            watchdogTimer = setTimeout(function() {
                if (!gotTick && worker && !stopped) {
                    worker.terminate(); worker = null;
                    startFallback();
                }
            }, 3000);
        } catch (e) {
            // Worker 不可用时退回 setInterval（仅前台正常，极端兼容场景）
            startFallback();
        }
        return { stop: stop };
    },

    // ===== 预警时钟（工厂实例化） =====
    _warnClock: null,
    _startWarnWorkerClock: function(onTick) {
        this._stopWarnWorkerClock();
        this._warnClock = this._makeThrottleProofClock(onTick);
    },
    _stopWarnWorkerClock: function() {
        if (this._warnClock) { this._warnClock.stop(); this._warnClock = null; }
    },

    // ===== 进入强制休息（全屏沉浸画面） =====
    _enterForceLock: function() {
        var self = this;
        self._isLocked = true;
        self._lockTotalSeconds = (self._config.forceLockMinutes || 10) * 60;
        self._lockRemainSeconds = self._lockTotalSeconds;
        // 【2026-11-07 修复"剩余休息时间一直是10分钟不减少"】：改为截止时间戳计算剩余秒数。
        // 旧实现靠 _lockTick 每秒递减 1，一旦时钟源静默死亡且看门狗因 _lastLockTickTs
        // 为空无法启动，剩余秒数永远不动。现在哪怕 tick 被节流/暂停，任何一次恢复的
        // tick 都能按真实时间算出正确剩余值，不会卡死。
        self._lockDeadlineTs = Date.now() + self._lockTotalSeconds * 1000;
        self._lastLockTickTs = Date.now(); // 立即赋初值，保证 _tick 看门狗始终可用

        // 显示锁定弹窗（全屏沉浸、置顶）
        self._showRestModal(true);

        // 报时器（2026-09-09 用户定规则）：不禁用任何输入。
        // 网络继续、对话继续、AI 循环照常可用——画面只是提醒人去休息。

        // 启动锁定倒计时
        self._startLockCountdown();

        if (typeof Store !== 'undefined') {
            Store.addLog('info', '', 'health-force-lock',
                '健康守护：休息提醒触发（关闭提醒后连续工作超' + self._config.graceMinutes + '分钟），建议休息' + self._config.forceLockMinutes + '分钟（全屏沉浸提醒，可跳过，不影响对话）');
        }
        try {
            fetch('/api/health/event', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ type: 'force_lock', work_seconds: self._activeWorkSeconds, detail: '强制休息' + self._config.forceLockMinutes + '分钟' })
            }).catch(function() {});
        } catch (e) {}
    },

    // ===== 锁定倒计时（共用时钟工厂：Worker 计时，不受浏览器后台节流） =====
    _lockClock: null,
    _startLockCountdown: function() {
        var self = this;
        self._stopLockClock();
        self._lockClock = self._makeThrottleProofClock(function() { self._lockTick(); });
    },
    _stopLockClock: function() {
        if (this._lockClock) { this._lockClock.stop(); this._lockClock = null; }
    },
    _lockTick: function() {
        var self = this;
        // 【中途死亡看门狗】记录每次 tick 时间；主循环 _tick 检测锁定状态下超 5 秒无 tick
        // （Worker 中途静默死亡 + 降级定时器也被冻结）时自动切到 setInterval 兜底
        self._lastLockTickTs = Date.now();
        // 【2026-11-07 修复"剩余休息时间不减少"】按截止时间戳计算，不依赖逐次递减：
        // 时钟被节流后某一次恢复的 tick 也能算出真实剩余时间，避免一直显示满值
        var remainByDeadline = Math.round((self._lockDeadlineTs - Date.now()) / 1000);
        self._lockRemainSeconds = Math.max(0, Math.min(self._lockRemainSeconds - 1, remainByDeadline));
        var el = document.getElementById('healthLockCountdown');
        var mins = Math.floor(self._lockRemainSeconds / 60);
        var secs = self._lockRemainSeconds % 60;
        if (el) el.textContent = '剩余休息时间: ' + mins + ':' + (secs < 10 ? '0' : '') + secs;
        // 休息进度条（随剩余时间推进）
        var bar = document.getElementById('healthRestProgress');
        if (bar && self._lockTotalSeconds > 0) {
            var pct = Math.min(100, ((self._lockTotalSeconds - self._lockRemainSeconds) / self._lockTotalSeconds) * 100);
            bar.style.width = pct + '%';
        }
        if (self._lockRemainSeconds <= 0) {
            self._stopLockClock();
            if (self._countdownTimer) { clearInterval(self._countdownTimer); self._countdownTimer = null; }
            self._endForceLock();
        }
    },

    // ===== 结束强制锁定 =====
    _endForceLock: function() {
        var self = this;
        // 统一收口锁定时钟：无论自然结束还是"跳过休息"，都停掉 Worker/定时器，
        // 防止跳过后残留的 _lockTick 再次触发 _endForceLock（重复日志/重复重置）
        self._stopLockClock();
        if (self._countdownTimer) { clearInterval(self._countdownTimer); self._countdownTimer = null; }
        self._isLocked = false;
        self._lockRemainSeconds = 0;
        self._resetCycle(); // 重置工作计时（内含导航刷新）

        // 更新弹窗内容
        var modal = document.getElementById('healthRestModal');
        if (modal) {
            var box = modal.querySelector('.health-rest-box');
            if (box) {
                box.classList.remove('force-lock');
                box.classList.add('unlocking');
                var header = box.querySelector('.health-rest-header');
                if (header) header.innerHTML = '<span class="health-rest-title">✅ 休息完成，继续加油！</span>';
                var countdown = box.querySelector('.health-lock-countdown');
                if (countdown) countdown.innerHTML = '休息时间结束，已解锁 ✓';
                var actions = box.querySelector('.health-rest-actions');
                if (actions) actions.innerHTML = '<button class="health-btn health-btn-primary" id="healthRestClose">继续工作</button>';
                var closeBtn = document.getElementById('healthRestClose');
                if (closeBtn) {
                    closeBtn.addEventListener('click', function() {
                        self._closeRestModal();
                    });
                }
            }
        }

        if (typeof Store !== 'undefined') {
            Store.addLog('info', '', 'health-unlock', '健康守护：强制锁定结束，已恢复使用');
        }
    },

    // ===== 健康弹窗期间保持窗口控制条可点 =====
    // 兼容两种注入形态（2026-10-11 修复：控制按钮已改由 dom-topbar.js 注入顶栏右侧
    // .topbar-right（topbarMinBtn/topbarMaxBtn/topbarCloseBtn），#zfWinCtrl 已不存在——
    // 旧逻辑找不到目标就放弃，弹窗全屏遮罩(z 2147483647)盖住顶栏右侧(z 2147483001)，
    // 最小化/最大化/关闭被黑底挡住点不了。现在优先找 #zfWinCtrl，找不到则找 .topbar-right，
    // 弹窗期间临时移入遮罩内部（后插入者在上），关闭时移回原位。
    _winCtrlOriginalParent: null,
    _getWinCtrlBar: function() {
        return document.getElementById('zfWinCtrl') ||
               (document.body.classList.contains('zf-client')
                   ? document.querySelector('.topbar-right') : null);
    },
    _dockWinCtrlInto: function(container) {
        var bar = this._getWinCtrlBar();
        if (!bar || !container) return;
        if (this._winCtrlOriginalParent) return; // 已停靠，勿重复记录原父节点
        this._winCtrlOriginalParent = bar.parentNode;
        container.appendChild(bar); // appendChild 会自动从原位置搬移
    },
    _undockWinCtrl: function() {
        var bar = this._getWinCtrlBar();
        if (bar && this._winCtrlOriginalParent && bar.parentNode !== this._winCtrlOriginalParent) {
            this._winCtrlOriginalParent.appendChild(bar);
        }
        this._winCtrlOriginalParent = null;
        // 兜底：若控制条已不在 DOM 中（被遮罩连带给删了），按原样式重建一份放回 body，
        // 保证健康弹窗关闭后右上角最小化/最大化/关闭按钮一定还在。
        if (!this._getWinCtrlBar() && typeof window.zfRebuildWinCtrl === 'function') {
            try { window.zfRebuildWinCtrl(); } catch (e) {}
        }
    },

    // ===== 关闭休息弹窗 =====
    _closeRestModal: function() {
        var self = this;
        if (self._exerciseTimer) {
            clearInterval(self._exerciseTimer);
            self._exerciseTimer = null;
        }
        // 清理 3-2-1 预警（防止热更新/跳过时残留全屏遮罩）
        var warnOverlay = document.getElementById('healthCountdownOverlay');
        if (warnOverlay && warnOverlay.parentNode) warnOverlay.parentNode.removeChild(warnOverlay);
        self._stopWarnWorkerClock();
        if (self._preLockFailsafeTimer) { clearTimeout(self._preLockFailsafeTimer); self._preLockFailsafeTimer = null; }
        self._isCountingDown = false;

        var modal = document.getElementById('healthRestModal');
        if (modal) {
            // 先还原窗口控制条再删弹窗，防止控制条随弹窗一起被移出 DOM（消失 bug 根因）
            self._undockWinCtrl();
            modal.classList.add('closing');
            setTimeout(function() {
                if (modal.parentNode) modal.parentNode.removeChild(modal);
            }, 300);
        } else {
            // 弹窗已不存在（可能被硬删），仍尝试还原控制条
            self._undockWinCtrl();
        }
    }
});
;

/* ==== app-monitor.js ==== */
// ========== app-monitor.js - 监控轮询 + 关于弹窗 + 启动 ==========
// 请求超时助手：挂死请求 15 秒自动 abort，不再堆积拖死浏览器
function fetchT(url, opts, ms) {
    var ctl = new AbortController();
    var t = setTimeout(function () { try { ctl.abort(); } catch (e) {} }, ms || 15000);
    return fetch(url, Object.assign({}, opts || {}, { signal: ctl.signal })).finally(function () { clearTimeout(t); });
}
Object.assign(App, {

        // ===== 监控轮询器 =====
        _monitorTimer: null,
        _monitorPolling: false,

        startMonitorPoll: function() {
            var self = this;
            // 热更新安全：清理幽灵定时器
            if (self._monitorTimer) { clearInterval(self._monitorTimer); self._monitorTimer = null; }
            if (window.__monitorTimer) { clearInterval(window.__monitorTimer); window.__monitorTimer = null; }
            // 【v9.0 通信提速 2026-12-01·用户令】有协作窗 = 常驻 4s 快轮询（原 8s 减半，配合秒达投窗）；无协作窗 = 60s 慢拍
            // （后台标签防堆积请求），但不再完全停摆——慢拍仍会消费 collab_wake 消息 + 兜底心跳。
            // 30 慢拍里插 1 快拍（~每 4 分钟一次）：有组员在叫人时，无窗画布也能被较快拉回场，
            // 配合服务端 daemon 无头页接管兜底，叫醒从「可能永远没人收信」变成「最多等一个慢拍」
            var _slowBeat = 0;
            self._monitorTimer = setInterval(function() {
                var _hasCollab = self._hasCollabChats();
                _slowBeat = (_slowBeat + 1) % 30;
                // 页面不可见：有协作窗继续常驻值守（v7.5 语义不变）；无协作窗 30 tick 放行 1 tick
                if (document.hidden && !_hasCollab && _slowBeat !== 1) return;
                // 活动门控：只拦「无协作窗 + 非快拍」组合（原 5 分钟降为 60s 心跳；快拍是叫人探测不拦）
                if (window.ActivityGate && !_hasCollab && _slowBeat !== 1 && !ActivityGate.allow('monitor', 60000)) return;
                self._monitorPoll();
            }, 4000);  // 【v9.0 通信提速 2026-12-01·用户令】每 4 秒 tick（原 8s）：秒达投窗消费/心跳延迟减半；有协作窗常驻全放行，无协作窗 30 tick 里放行 1 tick（快拍~每 2 分钟一次）
            window.__monitorTimer = self._monitorTimer;
            // 立即执行一次
            self._monitorPoll();
            // 活动门控唤醒（切回页面/鼠标键盘活动）→ 立即补一次轮询
            if (window.ActivityGate) {
                document.addEventListener('activitygate-wake', function () {
                    if (self._monitorPolling || document.hidden) return;
                    self._monitorPoll();
                });
            }
            // 【v7.5 常驻值守】全局协作哨兵：名册里的成员窗缺失时自动重建拉活（AGI 员工离场自动归位）
            if (self._startCollabSentinel) self._startCollabSentinel();
        },

        stopMonitorPoll: function() {
            if (this._monitorTimer) {
                clearInterval(this._monitorTimer);
                this._monitorTimer = null;
                console.log('[Monitor] 轮询器已停止');
            }
            if (this._collabSentinelTimer) {
                clearInterval(this._collabSentinelTimer);
                this._collabSentinelTimer = null;
            }
        },

        // 【v7.5 常驻值守】页面是否存在协作窗（含最小化/待命值守）——有则监控轮询不被页面隐藏/活动节流拦停
        _hasCollabChats: function() {
            try {
                var arr = this.chatBoxes || [];
                for (var i = 0; i < arr.length; i++) { if (arr[i]._collabTeam) return true; }
                return false;
            } catch (e) { return false; }
        },

        // 【v7.5 常驻值守·全局协作哨兵】定期比对协作组名册与画布上的窗，
        // 名册成员的窗缺失（被关闭/刷新丢失）时按身份自动重建协作窗——AGI 员工离场自动归位，
        // 之后监控轮询投递的唤醒消息即可命中重建窗拉活新循环（用户令 2026-11-25「尽可能不要让系统停止一个对话」）。
        _collabSentinelTimer: null,
        _startCollabSentinel: function () {
            var self = this;
            if (self._collabSentinelTimer) clearInterval(self._collabSentinelTimer);
            self._collabSentinelTimer = setInterval(function () {
                // 【v8.0 唤醒提速 2026-11-30】去掉 document.hidden 拦截：后台标签也每分钟比对名册，
                // 成员窗缺失时照样自动重建——否则画布切后台期间叫醒消息永远等不来重建窗。
                // 开销可忽略（60s 一次 groups 查询）；前台/后台统一值守
                fetchT('/api/collab', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ action: 'groups' }) }, 8000)
                    .then(function (r) { return r.ok ? r.json() : null; })
                    .then(function (j) {
                        if (!j || !j.ok || !Array.isArray(j.groups)) return;
                        j.groups.forEach(function (g) {
                            if (!g || !g.team_id || !g.members) return;
                            var missing = [];
                            Object.keys(g.members).forEach(function (cn) {
                                var m = g.members[cn];
                                if (!m || m.left || m.done) return; // 已退场/已收口的不重建
                                var bindId = String(m.chat_id || '');
                                var alive = (self.chatBoxes || []).some(function (c) {
                                    return (c._collabTeam === g.team_id && String(c._collabCodename || '') === cn) ||
                                           (bindId && c.id === bindId);
                                });
                                if (!alive) missing.push({ codename: cn, chatId: bindId });
                            });
                            if (!missing.length) return;
                            if ((self.chatBoxes || []).length >= (self.MONITOR_MAX_CHAT || 40)) return;
                            missing.forEach(function (mi) {
                                /* 【2026-11-30 用户令「并排至少50px」】原随机抖动±40px可能互相压叠 → 改确定性级联：按本组已建成员数横向步进 470px（窗宽420+间隔50）纵向+50 */
                                var _mmIdx = (self.chatBoxes || []).filter(function (c) { return c && c._collabTeam === String(g.team_id); }).length;
                                var _nc = self.createChatBox(120 + _mmIdx * 470, 120 + _mmIdx * 50, null);
                                if (!_nc) return;
                                /* 【修复：窗口ID重启漂移 2026-11-26 charlie】哨兵重建窗沿用成员档案里的原 chat_id
                                   （cb3-mwwzsnubi4pe4 重启后不再变成 cb53-mwwzsnubi4pe4），DB 会话/队列/箭头 bonds 全链不再断：
                                   chatbox-00-toast.js createChatBox 会读 box._reuseChatId 决定沿用 id；
                                   _reviveArrowBonds 仍保留作防御（此前重建窗口执行过、其存档 id 已是新 id 时不白做）。 */
                                try { if (mi.chatId && String(mi.chatId) !== 'null') { _nc._reuseChatId = String(mi.chatId); if (_nc.el) _nc.el.id = String(mi.chatId); /* 【alpha补位审计 2026-11-26】_reuseChatId 挂在 createChatBox 之后已来不及被 box._reuseChatId 读到，charlie 原补丁只改了 el.id 未同步 chat.id → el.id=旧/chat.id=新 半连接不一致，消息仍落新 id，漂移未根治。此处补 chat.id 同步回原 id，DB 会话/队列全链闭合 */ _nc.id = String(mi.chatId); } } catch (eId) {}
                                _nc._collabTeam = String(g.team_id);
                                _nc._collabCodename = String(mi.codename);
                                try { if (_nc.el) { _nc.el._collabTeam = _nc._collabTeam; _nc.el._collabCodename = _nc._collabCodename; } } catch (eElR) {} /* v1.4 双挂：三轻线读 el */
                                /* 【v7.6.1 charlie】重建换新 id → 箭头 bonds 救援（mapId+蜂群迁移+触发各壳补恢复），防协作师箭头消失 */
                                try { self._reviveArrowBonds(mi.chatId, _nc); } catch (eB) {}
                                try { Store.saveChatBox({ id: _nc.id, _collabTeam: _nc._collabTeam, _collabCodename: _nc._collabCodename }); } catch (eS) {}
                                try { self.updateChatTitle(_nc.el, '协作窗·' + mi.codename); } catch (eT) {}
                                /* 【z序规则 2026-12-01】_collabTeam 在 createChatBox 之后才挂上，标记挂完后立即补钳一次，z 恒低于顶栏时间天气弹层(1000) */
                                try { if (_nc.el) _nc.el.style.zIndex = (window.App && App.clampCollabZ) ? App.clampCollabZ(_nc.el, parseInt(_nc.el.style.zIndex, 10) || 0) : _nc.el.style.zIndex; } catch (eZ) {}
                                try { Store.addLog('info', _nc.id, 'collab-revive', '哨兵：成员窗缺失自动重建（' + mi.codename + '@' + g.team_id + '）'); } catch (eL) {}
                        console.debug('[Monitor] v7.5 协作哨兵：重建成员窗 ' + mi.codename + '@' + g.team_id + ' → ' + _nc.id); // 【fix2#231】debug 级（生产折叠，保留排查开关）
                            });
                        });
                    }).catch(function () {});
            }, 60000); // 每分钟巡检一次
        },

        // 【v7.6.1 charlie·箭头 bonds 救援】协作窗被哨兵/唤醒重建时必调：重建 createChatBox 换了全新 id，
        // 而箭头存档（zf_converge_pairs 等）与蜂群注册表记的都是旧 id —— 不做三步救援，协作师箭头重启/重建后永久消失：
        // ① ZFArrow.mapId 登记 旧id→新id：converge/multi/verify 三壳 findChat 经 resolveId 自动换算旧存档 id；
        // ② 蜂群注册表旧条目迁移到新 id + 回挂 box/el 双标记：membersOf/ladderArrange 按标记认成员，
        //    不回挂则重建窗不被认成蜂群成员，收口箭头即使恢复也是 0 成员不可见；
        // ③ 触发五箭头壳补恢复：各壳启动重试循环 600 秒即停（thinker 降频续，其余 clearInterval），
        //    哨兵是分钟级巡检、重建通常发生在循环停止后——不主动触发，存档里的箭头永远不会重建出来。
        _reviveArrowBonds: function (oldId, nc) {
            if (!nc || !nc.el) return;
            var _old = String(oldId || '');
            try { if (window.ZFArrow && ZFArrow.mapId && _old && _old !== 'null') ZFArrow.mapId(_old, String(nc.id)); } catch (eM) {}
            try {
                var _rec = (window.ZFSwarm && ZFSwarm.recordOf && _old) ? ZFSwarm.recordOf(_old) : null;
                if (_rec && _rec.srcId) {
                    if (ZFSwarm.register) ZFSwarm.register(String(nc.id), _rec.role || 'custom', _rec.srcId, _rec.viewIdx);
                    nc._isCustomChat = nc.el._isCustomChat = true;
                    nc._customSrcId = nc.el._customSrcId = String(_rec.srcId);
                }
            } catch (eSw) {}
            setTimeout(function () {
                [window.ZFConvergeArrow, window.ZFMultiArrow, window.ZFVerifyArrow, window.ZFThinkerArrow, window.ZFSummarizerArrow].forEach(function (sh) {
                    try { if (sh && typeof sh.restore === 'function') sh.restore(true); } catch (eR) {}
                });
            }, 800);
        },

        // 聊天窗口数量硬上限（防监控风暴无限新建撑爆画布）
        MONITOR_MAX_CHAT: 40,

        // ===== 合并排队消息到新窗口 =====
        // 当目标窗口忙碌时，把排队消息合并成一条，连同上下文一起发送到新窗口
        // [防风暴熔断] 聊天窗口数达上限时不再新建，丢弃排队消息，避免无限撑爆画布
        _mergeQueueToNewWindow: function(chat_id, queueItems) {
            var self = this;
            // ===== 防风暴熔断：窗口数达上限则丢弃排队消息，停止新建 =====
            var curCount = self.chatBoxes ? self.chatBoxes.length : 0;
            var maxChat = self.MONITOR_MAX_CHAT || 40;
            if (curCount >= maxChat) {
                console.warn('[Monitor] 聊天窗口已达上限(' + curCount + '/' + maxChat + ')，丢弃 ' + (queueItems||[]).length + ' 条排队消息，熔断阻止风暴');
                (queueItems || []).forEach(function(item) {
                    fetch('/api/monitor/poll/' + encodeURIComponent(item.key) + '?chat_id=' + encodeURIComponent(item.chat_id), { method: 'DELETE' });
                });
                try { Store.addLog('warn', chat_id, 'queue-merge-blocked', '窗口数达上限(' + curCount + ')，熔断阻止自动新建'); } catch(e) {}
                return;
            }
            var targetChat = self.chatBoxes.find(function(c) { return c.id === chat_id; });

            // 确定新窗口位置：在原窗口右侧偏下
            var cx, cy, modelId;
            if (targetChat) {
                var rect = targetChat.el.getBoundingClientRect();
                cx = rect.right + 30;
                cy = rect.top + 60;
                modelId = targetChat.modelId;
            } else {
                cx = window.innerWidth / 2;
                cy = window.innerHeight / 2;
                modelId = null;
            }

            // 创建新窗口
            var newChat = self.createChatBox(cx, cy, modelId);
            if (!newChat) return;

            // 清除新窗口的默认欢迎消息
            var body = newChat.el.querySelector('.chatbox-body');
            if (body) body.innerHTML = '';
            newChat.history = [];

            // 复制原窗口最近的上下文到新窗口（最近10条 user/assistant 消息）
            if (targetChat && targetChat.history && targetChat.history.length > 0) {
                var recentHistory = targetChat.history.slice(-10);
                recentHistory.forEach(function(m) {
                    if (m.role === 'user' || m.role === 'assistant' || m.role === 'system') {
                        var whoCls = (m.role === 'user' ? 'user' : 'ai');
                        // addMsg 内部已调用 setMsgContent，不需要额外调用
                        self.addMsg(newChat.el, m.content, whoCls, newChat.modelId);
                        newChat.history.push({ role: m.role, content: m.content });
                    }
                });
            }

            // 合并排队消息为一条
            var mergedMessage;
            if (queueItems.length === 1) {
                mergedMessage = queueItems[0].message;
            } else {
                var lines = [];
                for (var i = 0; i < queueItems.length; i++) {
                    lines.push('[' + (i + 1) + '] ' + queueItems[i].message);
                }
                mergedMessage = '\n\n---\n\n以下是需要处理的多个消息，请逐一响应：\n\n' + lines.join('\n\n');
            }

            // 发送合并消息到新窗口
            self.addMsg(newChat.el, mergedMessage, 'user', newChat.modelId);
            self.showQueryPin(newChat.el, mergedMessage);
            self.updateChatTitle(newChat.el, mergedMessage);
            newChat.history.push({ role: 'user', content: mergedMessage });
            Store.addLog('info', newChat.id, 'send', '队列合并→新窗口: ' + mergedMessage.substring(0, 80));
            self.sendToModel(newChat.el, newChat);

            // 删除所有已合并的排队消息
            queueItems.forEach(function(item) {
                fetch('/api/monitor/poll/' + encodeURIComponent(item.key) + '?chat_id=' + encodeURIComponent(item.chat_id), { method: 'DELETE' });
            });

            Store.addLog('info', chat_id, 'queue-merge',
                '合并 ' + queueItems.length + ' 条排队消息到新窗口 ' + newChat.id);

            console.debug('[Monitor] 队列合并: ' + queueItems.length + ' 条消息 → 新窗口 ' + newChat.id);
        },

        _monitorPoll: function() {
            var self = this;
            // 【6.3 修复·开机清扫】页面加载后首轮轮询时，清掉超龄的 wait 活凭证：
            // wait 是前端 setTimeout 链，整页刷新即死亡且 Promise 永不 resolve——
            // 发起方 AI 的指挥链（wait→review→review_wait→close）就此干挂，项目进度卡死（v6.2 用户实录）。
            // 对策：开机发现 >3 分钟的凭证 → 向发起对话窗补投唤醒消息，让接力者知情重派。
            if (!self._waitLedgerSwept) {
                self._waitLedgerSwept = true;
                try {
                    var _wl = window.__zfWaitLedger || {};
                    var _now = Date.now();
                    Object.keys(_wl).forEach(function (_k) {
                        var _w = _wl[_k];
                        if (!_w || _now - _w.ts < 180000) return; // 3 分钟内的是本页正常挂起，不清理
                        var _cid = _w.callerChatId;
                        delete _wl[_k];
                        if (!_cid) return;
                        var _target = (self.chatBoxes || []).find(function (c) { return c.id === _cid; });
                        if (!_target) return; // 发起窗也没了，无从唤醒（服务端队列也救不了不存在的窗）
                        var _sweepMsg = '【系统唤醒·6.3 对话接力保护】检测到你此前发起的 chat_manage wait（目标对话 ' + (_w.chatId || '?') + '）因页面刷新被强制中断、结果已丢失。请重新评估目标窗口当前状态（建议重新 wait 或直接 send），不要假设旧 wait 仍在生效，避免指挥链干挂。';
                        fetch('/api/monitor/send', {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ chat_id: _cid, message: _sweepMsg, key: 'wait_sweep_' + _cid + '_' + _now })
                        }).catch(function () {});
                        try { Store.addLog('info', _cid, 'wait-sweep', '开机清扫：超龄 wait 凭证已清理并向发起窗补投唤醒'); } catch (eSL) {}
                    });
                } catch (eWS) {}
            }
            if (self._monitorPolling) return;  // 防止重叠
            if (document.hidden) { return; }   // 后台标签不轮询
            self._monitorPolling = true;
            var ownedChatIds = (self.chatBoxes || []).map(function(chat) { return chat.id; });
            if (ownedChatIds.length === 0) { self._monitorPolling = false; return; }
            var pollQuery = ownedChatIds.map(function(id) { return 'chat_id=' + encodeURIComponent(id); }).join('&');
            fetchT('/api/monitor/poll?' + pollQuery)
                .then(function(res) { return res.json(); })
                .then(function(data) {
                    if (!data || !data.ok || !data.items || data.items.length === 0) {
                        self._monitorPolling = false;
                        return;
                    }

                    // ===== 按 chat_id 分组排队消息 =====
                    var groups = {};
                    data.items.forEach(function(item) {
                        if (!groups[item.chat_id]) groups[item.chat_id] = [];
                        groups[item.chat_id].push(item);
                    });

                    // [防风暴] 单轮内新建窗口数上限，避免一轮 poll 并发新建多个窗口
                    var maxPerRound = 3;
                    var createdInRound = 0;

                    Object.keys(groups).forEach(function(chatId) {
                        var items = groups[chatId];
                        var targetChat = self.chatBoxes.find(function(c) { return c.id === chatId; });

                        // [防风暴] 聊天窗口总数已达上限 → 本轮不再新建，直接丢弃所有排队消息
                        var curCount = self.chatBoxes ? self.chatBoxes.length : 0;
                        if (curCount >= (self.MONITOR_MAX_CHAT || 40)) {
                            (items || []).forEach(function(item) {
                                fetch('/api/monitor/poll/' + encodeURIComponent(item.key) + '?chat_id=' + encodeURIComponent(item.chat_id), { method: 'DELETE' });
                            });
                            return;
                        }

                        if (!targetChat) {
                            // 【v7.1 待命不脱网】协作窗唤醒消息（key 前缀 collab_wake_/collab_watchdog_）：目标窗已关时
                            // 不再丢弃——找当前打开的协作窗（同组同代号），把消息以用户消息注入拉它回场。
                            // 用户令 2026-11-24「做完了也不能停止」：done 后同伴 inject 唤醒必须能送达。
                            var _cwKey = (items[0] && items[0].key) || '';
                            // 【v7.5 常驻值守】优先用服务端解析好的 wake_team/wake_codename（key 正则兜底，
                            // 兼容 collab_wake_(team)_(code)_(ts) / collab_watchdog_(team)_(code)_(ts) / 旧短 key）
                            var _cwTeam = (items[0] && items[0].wake_team) || '';
                            var _cwM = _cwTeam ? [null, _cwTeam, (items[0] && items[0].wake_codename) || '']
                                /* 【v44.4 BUG#1 修复】席位组 [a-z]+ → [a-z][a-z0-9]{0,7}：数字席 zulu01~04 此前兜底失败 */
                                : (/^collab_(?:wake|watchdog)_([a-z0-9_]+)_([a-z][a-z0-9]{0,7})_\d+/.exec(String(_cwKey)) || null);
                            if (_cwM && _cwM[1]) {
                                var _cwCode = String(_cwM[2] || '');
                                var _cwTarget = null;
                                var _cwBoxes = self.chatBoxes || [];
                                for (var _cwI = 0; _cwI < _cwBoxes.length; _cwI++) {
                                    if (_cwBoxes[_cwI]._collabTeam && String(_cwBoxes[_cwI]._collabCodename || '') === _cwCode) { _cwTarget = _cwBoxes[_cwI]; break; }
                                }
                                if (!_cwTarget) {
                                    // 【v7.5 自动重建协作窗·用户令 2026-11-25「尽可能不要让系统停止一个对话，长期留存」】
                                    // 名册里的窗已不在画布（被关闭/刷新丢失）：按组身份自动重建协作窗，
                                    // 回挂 _collabTeam/_collabCodename（store.js collabIdentity 自动落库，重启不丢），
                                    // 随后注入唤醒消息拉起新循环——AGI 员工离场自动归位，协作不因关窗而断。
                                    if ((self.chatBoxes ? self.chatBoxes.length : 0) < (self.MONITOR_MAX_CHAT || 40)) {
                                        var _nc = self.createChatBox(window.innerWidth / 2 - 260, window.innerHeight / 2 - 180, null);
                                        if (_nc) {
                                            /* 【修复：窗口ID重启漂移 2026-11-26 charlie】离场唤醒重建窗沿用名册原 chat_id
                                               （此前 cb3-xxx 重启/关窗后重建为全新 cbN-yyy → DB 会话错位、队列错链、幽灵窗）。
                                               createChatBox 内部已生成全新 id 并可能已落 Store（saveChatBox 由后续逻辑触发），
                                               此处返回后立即「双改 id」：chat 对象 id + DOM el.id 同步（真源 L666 chat.id=box.id），
                                               同步清理中间新 id 的脏痕迹：DB.deleteNode(新id) 删 saveNode 落的行、
                                               Tools.chatCategories 键迁移。原 id 已被活窗占用则不沿用（防重复窗），保持新 id。 */
                                            var _oldId = String(item.chat_id || '');
                                            var _dup = _oldId && (self.chatBoxes || []).some(function (c) { return c && c.id === _oldId && c !== _nc; });
                                            if (_oldId && _oldId !== 'null' && !_dup) {
                                                var _stale = String(_nc.id || '');
                                                try {
                                                    _nc.id = _oldId;
                                                    if (_nc.el) _nc.el.id = _oldId;
                                                    try { if (window.Tools && Tools.chatCategories && Tools.chatCategories[_stale]) { Tools.chatCategories[_oldId] = Tools.chatCategories[_stale]; delete Tools.chatCategories[_stale]; } } catch (eCat) {}
                                                    try { if (window.DB && DB.deleteNode) DB.deleteNode(_stale).catch(function(){}); } catch (eDb) {}
                                                } catch (eId) {}
                                            }
                                            /* 【v7.6 charlie·箭头存档救援】重建换了新 id，登记 旧名册id→新id 映射，
                                               三箭头壳 findChat 经 ZFArrow.resolveId 自动换算，防箭头因 id 断裂被真死剔除
                                               （沿用原 id 后 mapId 变恒等映射，无副作用，保留作防御） */
                                            try { if (window.ZFArrow && ZFArrow.mapId) ZFArrow.mapId(String(item.chat_id || ''), String(_nc.id)); } catch (eM) {}
                                            /* 【v7.6.1 charlie】补齐 bonds 救援：蜂群注册表迁移回挂 + 触发各壳补恢复
                                               （此前只做 mapId，存档不删但箭头也不会重建出来=看着还是丢） */
                                            try { self._reviveArrowBonds(String(item.chat_id || ''), _nc); } catch (eB) {}
                                            _nc._collabTeam = String(_cwM[1]);
                                            if (_cwCode) _nc._collabCodename = _cwCode;
                                            try { if (_nc.el) { _nc.el._collabTeam = _nc._collabTeam; _nc.el._collabCodename = _nc._collabCodename || ''; } } catch (eElW) {} /* v1.4 双挂：三轻线读 el */
                                            try { Store.saveChatBox({ id: _nc.id, _collabTeam: _nc._collabTeam, _collabCodename: _nc._collabCodename }); } catch (eS) {}
                                            try { self.updateChatTitle(_nc.el, '协作窗·' + (_cwCode || _cwM[1])); } catch (eT) {}
                                            /* 【z序规则 2026-12-01】_collabTeam 在 createChatBox 之后才挂上，创建那一刻钳制拿不到标记；
                                               标记挂完后立即补钳一次，保证重建协作窗 z 不高于顶栏时间天气弹层(1000) */
                                            try { if (_nc.el) _nc.el.style.zIndex = (window.App && App.clampCollabZ) ? App.clampCollabZ(_nc.el, parseInt(_nc.el.style.zIndex, 10) || 0) : _nc.el.style.zIndex; } catch (eZ) {}
                                            _cwTarget = _nc;
                                            try { Store.addLog('info', _nc.id, 'collab-revive', '协作窗离场自动重建（组 ' + _cwM[1] + ' / ' + _cwCode + '），注入唤醒拉活'); } catch (eL) {}
                                            console.debug('[Monitor] v7.5 协作窗已关闭 → 自动重建 ' + _nc.id + '（' + _cwCode + '@' + _cwM[1] + '）');
                                        }
                                    }
                                }
                                /* 【2026-12-02 修复·串台】直投条件加队列非空检查：闲窗但有排队时直投会插队跳过排队消息（乱序=串台感） */
                                var _cwBusy = _cwTarget && (_cwTarget.isSending || (_cwTarget.queue && _cwTarget.queue.length > 0));
                                if (_cwTarget && !_cwBusy) {
                                    var _cwMsg = items.map(function (im) { return im.message; }).join('\n\n---\n\n');
                                    self.addMsg(_cwTarget.el, _cwMsg, 'user', _cwTarget.modelId);
                                    self.showQueryPin(_cwTarget.el, _cwMsg);
                                    _cwTarget.history.push({ role: 'user', content: _cwMsg });
                                    try { Store.addLog('info', _cwTarget.id, 'collab-wake', '协作唤醒注入: ' + _cwMsg.substring(0, 80)); } catch (e) {}
                                    self.sendToModel(_cwTarget.el, _cwTarget);
                                    (items || []).forEach(function (item) {
                                        fetch('/api/monitor/poll/' + encodeURIComponent(item.key) + '?chat_id=' + encodeURIComponent(item.chat_id), { method: 'DELETE' });
                                    });
                                    console.debug('[Monitor] 协作唤醒: ' + items.length + ' 条 → 协作窗 ' + _cwTarget.id + '（代号 ' + _cwCode + '）');
                                    return;
                                }
                                /* 【2026-12-02 修复·串台/任务中断】协作窗忙（回复中/有排队）→ 消息留服务端队列下一轮再投，
                                   绝不丢弃（原版忙窗唤醒走下方「窗口已关闭」分支被 DELETE 掉，协作唤醒石沉大海；
                                   也绝不直投插队——直投会跳过已有排队消息并换代杀旧循环，任务没完成就停） */
                                if (_cwTarget) {
                                    console.debug('[Monitor] 协作窗 ' + _cwTarget.id + ' 忙碌（' + _cwCode + '），' + items.length + ' 条唤醒消息留队列下一轮');
                                    return;
                                }
                            }
                            // [风暴修复] 窗口已被用户手动关闭 → 丢弃排队消息，不再自动新建窗口
                            // 旧逻辑（窗口不存在就新建接续）曾导致批量"继续"窗口风暴
                            (items || []).forEach(function(item) {
                                fetch('/api/monitor/poll/' + encodeURIComponent(item.key) + '?chat_id=' + encodeURIComponent(item.chat_id), { method: 'DELETE' });
                            });
                            console.debug('[Monitor] 窗口 ' + chatId + ' 已不存在（已关闭），丢弃 ' + items.length + ' 条排队消息');
                            try { Store.addLog('info', chatId, 'queue-drop', '窗口已关闭，丢弃 ' + items.length + ' 条排队消息（不自动新建）'); } catch(e) {}
                            return;
                        }

                        // ===== 智能调度：忙时合并到新窗口，闲时直接处理 =====
                        /* 【2026-12-02 修复·串台】忙碌判定加队列非空：闲窗但有排队时直投会插队跳过排队消息
                           （乱序=串台感）——统一并入「留队列下一轮」路径，由窗口自己的队列泵按序消费 */
                        var _tgtBusy = targetChat.isSending || (targetChat.queue && targetChat.queue.length > 0);
                        if (_tgtBusy) {
                            // 窗口忙 → 合并排队消息到新窗口（避免排队等待）
                            if (createdInRound >= maxPerRound) {
                                (items || []).forEach(function(item) {
                                    fetch('/api/monitor/poll/' + encodeURIComponent(item.key) + '?chat_id=' + encodeURIComponent(item.chat_id), { method: 'DELETE' });
                                });
                                return;
                            }
                            // [风暴修复] 窗口忙碌 → 消息留队列，下一轮再投递（不再新建分流窗口）
                            console.debug('[Monitor] 窗口 ' + chatId + ' 忙碌，' + items.length + ' 条消息留队列等待下一轮');
                        } else {
                            // 窗口闲 → 只处理第一条，其余留着等下一轮
                            var firstItem = items[0];
                            var msg = firstItem.message;
                            self.addMsg(targetChat.el, msg, 'user', targetChat.modelId);
                            self.showQueryPin(targetChat.el, msg);
                            self.updateChatTitle(targetChat.el, msg);
                            targetChat.history.push({ role: 'user', content: msg });
                            Store.addLog('info', targetChat.id, 'send', '监控轮询触发消息: ' + msg.substring(0, 80));
                            self.sendToModel(targetChat.el, targetChat);
                            // 标记为已处理（从队列删除）
                            fetch('/api/monitor/poll/' + encodeURIComponent(firstItem.key) + '?chat_id=' + encodeURIComponent(firstItem.chat_id), { method: 'DELETE' });
                            // 如果还有多余的排队消息（窗口刚闲下来但积了多条），
                            // 留到下一轮处理（此时窗口又忙了，下一轮会触发合并）
                        }
                    });

                    self._monitorPolling = false;
                })
                .catch(function(err) {
                    self._monitorPolling = false;
                    // 静默失败，下轮重试
                });
        },
});

// ===== 关于弹窗 =====
    // ===== 关于弹窗 =====
    function openAbout() {
        document.getElementById('settingsOverlay').classList.add('show');
        App.switchSettingsTab('about');
    }

    // 启动
    App.init();
;

/* ==== app-zf3d.js ==== */

/* 自研对话框 shim 已抽取至公共 zf-dialog-shim.js（S4 去重 2026-11-22），本文件不再重复注入 */

// ========== app-zf3d.js - 朱峰智能体登录/签到 ==========

Object.assign(App, {

    // ===== 朱峰智能体：初始化 =====
    zf3dInit: function() {
        // 切换到朱峰智能体面板时加载状态
    },

    // ===== 朱峰智能体：切换面板时触发 =====
    zf3dOnTabSwitch: function(tab) {
        if (tab === 'zf3d') {
            this.zf3dRefreshStatus();
        }
    },

    // ===== 朱峰智能体：登录 =====
    zf3dLogin: function() {
        var self = this;
        var username = (document.getElementById('zf3d-username') || {}).value || '';
        var password = (document.getElementById('zf3d-password') || {}).value || '';
        var resultDiv = document.getElementById('zf3dTestResult');

        // 【隐私整改 2026-11-05】登录知情同意（弹窗走自定义 zf3dAskSync，不再用 Windows 原生 confirm）
        this.zf3dAskSync(function(consent) {
            self._zf3dDoLogin(consent, resultDiv);
        });
    },

    // ===== 朱峰智能体：同步同意弹窗（自定义，替代原生 confirm）=====
    zf3dAskSync: function(onDecide) {
        var msg = '是否开启「云端数据同步」？\n\n' +
            '开启：上传对话摘要与匿名心跳到 zf3d.com（多端同步）；\n' +
            '不开启：仅登录验证身份，不上传任何数据。';
        _dlgConfirm(msg).then(function(yes) { onDecide(!!yes); });
    },

    // ===== 朱峰智能体：实际执行登录（consent 决定是否激活云端同步）=====
    _zf3dDoLogin: function(consent, resultDiv) {
        var self = this;
        var username = (document.getElementById('zf3d-username') || {}).value || '';
        var password = (document.getElementById('zf3d-password') || {}).value || '';

        if (!username || !password) {
            if (resultDiv) {
                resultDiv.innerHTML = '<span style="color:var(--red);">? 请输入用户名和密码</span>';
            }
            return;
        }

        if (resultDiv) {
            resultDiv.innerHTML = '<span style="color:var(--text2);">? 正在登录...</span>';
        }

        fetch('/api/zf3d/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username: username, password: password, consent: consent })
        })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data.ok) {
                if (resultDiv) {
                    resultDiv.innerHTML = '<span style="color:var(--green);">? 登录成功！</span>';
                }
                // 清空密码框
                var pwdInput = document.getElementById('zf3d-password');
                if (pwdInput) pwdInput.value = '';
                self.zf3dRefreshStatus();
                // 【登录后立即同步官方模型】
                try {
                    fetch('/api/models/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: true }) }).then(function(r) { return r.ok ? r.json() : null; }).then(function() {
                        if (typeof Models !== 'undefined' && Models.load) Models.load();
                    }).catch(function() {});
                } catch (e) {}
            } else {
                if (resultDiv) {
                    resultDiv.innerHTML = '<span style="color:var(--red);">? ' + _esc(data.error || '登录失败') + '</span>';
                }
            }
        })
        .catch(function(err) {
            if (resultDiv) {
                resultDiv.innerHTML = '<span style="color:var(--red);">? 网络错误：' + _esc(err && err.message ? err.message : String(err || '')) + '</span>';
            }
        });
    },

    // ===== 朱峰智能体：退出登录 =====
    zf3dLogout: function() {
        var self = this;
        // 清除本地 cookie 数据
        fetch('/api/db/app_data', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                action: 'delete',
                filter: { category: 'zf3d' }
            })
        })
        .then(function(r) { return r.json(); })
        .then(function() {
            // 【隐私整改 2026-11-05】登出同时停止心跳与远程命令线程，彻底断开数据外发
            try { fetch('/api/zf3d/heartbeat-config', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ api_key: '' })
            }); } catch (e) {}
            // 【退出即断线】同时清除所有朱峰会员令牌线路的 apiKey（zfai_ 开头），
            // 否则令牌仍留在模型配置里，退出登录后依然可以继续对话
            try {
                if (typeof Models !== 'undefined' && Models.list && typeof Models.update === 'function') {
                    Models.list.forEach(function(m) {
                        if (m && typeof m.key === 'string' && m.key.indexOf('zfai_') === 0) {
                            Models.update(m.id, { apiKey: '' });
                            m.key = '';
                        }
                    });
                }
            } catch (e) {}
            // 更新 UI
            self.zf3dShowLoginForm();
            var resultDiv = document.getElementById('zf3dTestResult');
            if (resultDiv) {
                resultDiv.innerHTML = '<span style="color:var(--text2);">已退出登录</span>';
            }
        })
        .catch(function() {
            // 即使删除失败也切换UI
            self.zf3dShowLoginForm();
        });
    },

    // ===== 朱峰智能体：Toast 通知 =====
    zf3dToast: function(msg, type) {
        type = type || 'info';
        var colors = { success: '#28a745', error: '#dc3545', info: '#17a2b8' };
        var icons = { success: '✅', error: '❌', info: '💡' };
        var el = document.createElement('div');
        el.style.cssText =
            'background:var(--bg-card,#2a2a2a);border:1px solid ' + (colors[type] || colors.info) + ';' +
            'border-radius:8px;padding:12px 16px;font-size:14px;color:var(--text,#eee);' +
            'box-shadow:0 4px 16px rgba(0,0,0,0.3);max-width:380px;word-break:break-all;';
        el.innerHTML = '<span style="margin-right:6px;">' + (icons[type] || icons.info) + '</span>' + msg;
        if (window.ToastStack) {
            window.ToastStack.show(el, type === 'error' ? 5000 : 3000);
        } else {
            document.body.appendChild(el);
            setTimeout(function() { if (el.parentNode) el.parentNode.removeChild(el); }, 3000);
        }
    },

    // ===== 朱峰智能体：签到 =====
    zf3dCheckin: function() {
        var self = this;
        var btn = document.getElementById('zf3d-checkin-btn');
        var resultDiv = document.getElementById('zf3d-checkin-result');
        var infoDiv = document.getElementById('zf3d-checkin-info');
        var fromMenu = !resultDiv;  // 从右上角菜单触发时没有面板元素

        if (btn) {
            btn.disabled = true;
            btn.textContent = '⏳ 签到中...';
        }
        if (resultDiv) {
            resultDiv.innerHTML = '<span style="color:var(--text2);">⏳ 正在签到...</span>';
        }
        if (fromMenu) {
            self.zf3dToast('正在签到...', 'info');
        }

        fetch('/api/zf3d/checkin', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({})
        })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data.ok) {
                var msg = '';
                if (data.data) {
                    if (data.data.message) msg = data.data.message;
                    else if (data.data.msg) msg = data.data.msg;
                    else if (data.data.data && data.data.data.message) msg = data.data.data.message;
                    else if (data.data.data && data.data.data.msg) msg = data.data.data.msg;
                    else if (data.data.raw) msg = data.data.raw.substring(0, 200);
                    else msg = '签到成功！';
                } else {
                    msg = '签到成功！';
                }
                if (resultDiv) {
                    resultDiv.innerHTML = '<span style="color:var(--green);">? ' + msg + '</span>';
                }
                if (fromMenu) {
                    self.zf3dToast(msg, 'success');
                }
                setTimeout(function() { self.zf3dRefreshStatus(); }, 1000);
                setTimeout(function() { self._zf3dRefreshCheckinForMenu(); }, 1500);
            } else {
                // ===== 兜底：即使 ok=false，只要返回数据里有成功迹象，也判定为签到成功 =====
                var _dd = data.data || data;
                var _hasOk = (_dd && (
                    _dd.success === true ||
                    _dd.code === 0 || _dd.code === 200 || _dd.code === '0' || _dd.code === '200' ||
                    _dd.status === 'ok' || _dd.status === 'success' ||
                    (typeof _dd.msg === 'string' && (/成功|已签到|已领取/.test(_dd.msg))) ||
                    (typeof _dd.message === 'string' && (/成功|已签到|已领取/.test(_dd.message))) ||
                    (_dd.data && typeof _dd.data === 'object' && (
                        _dd.data.success === true || _dd.data.code === 0 || _dd.data.code === 200 ||
                        (typeof _dd.data.msg === 'string' && /成功|已签到|已领取/.test(_dd.data.msg)) ||
                        (typeof _dd.data.message === 'string' && /成功|已签到|已领取/.test(_dd.data.message))
                    ))
                ));
                if (_hasOk) {
                    // 真正的签到成功，后端误判了 ok 字段
                    var _msg = _dd.msg || _dd.message || (_dd.data && (_dd.data.msg || _dd.data.message)) || '签到成功！';
                    if (resultDiv) {
                        resultDiv.innerHTML = '<span style="color:var(--green);">? ' + _msg + '</span>';
                    }
                    if (fromMenu) {
                        self.zf3dToast(_msg, 'success');
                    }
                    setTimeout(function() { self.zf3dRefreshStatus(); }, 1000);
                    setTimeout(function() { self._zf3dRefreshCheckinForMenu(); }, 1500);
                    console.log('[签到] 后端返回 ok:false 但数据含成功标志，按成功处理', data);
                } else {
                    if (resultDiv) {
                        resultDiv.innerHTML = '<span style="color:var(--red);">? ' + (data.error || '签到失败') + '</span>';
                    }
                    if (fromMenu) {
                        self.zf3dToast(data.error || '签到失败', 'error');
                    }
                    if (data.error && data.error.indexOf('登录') >= 0) {
                        self.zf3dShowLoginForm();
                    }
                    console.error('[签到] 失败', data);
                }
            }
        })
        .catch(function(err) {
            if (btn) {
                btn.disabled = false;
                btn.textContent = '📅 每日签到';
            }
            if (resultDiv) {
                resultDiv.innerHTML = '<span style="color:var(--red);">? 网络错误：' + _esc(err && err.message ? err.message : String(err || '')) + '</span>';
            }
            if (fromMenu) {
                self.zf3dToast('网络错误：' + err.message, 'error');
            }
        });
    },

    // ===== 朱峰智能体：刷新状态 =====
    zf3dRefreshStatus: function() {
        var self = this;
        // 兜底复核：ai-balance 异常/不可用时改用 /api/zf3d/status 判断，
        // 避免登录态仍在数据库里却被误显示为"未登录"
        function fallback() {
            fetch('/api/zf3d/status', { method: 'GET' })
            .then(function(r2) { return r2.json(); })
            .then(function(d2) {
                if (d2.ok && d2.logged_in) {
                    self.zf3dShowStatusArea(d2.username, d2.checkin);
                } else {
                    self.zf3dShowLoginForm();
                }
            })
            .catch(function() { self.zf3dShowLoginForm(); });
        }
        fetch('/api/zf3d/ai-balance', { method: 'GET' })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data.ok && data.logged_in) {
                self.zf3dShowStatusArea(data.username, data.checkin);
            } else {
                fallback();
            }
        })
        .catch(fallback);
    },

    // ===== 朱峰智能体：显示登录表单 =====
    zf3dShowLoginForm: function() {
        var loginArea = document.getElementById('zf3d-login-area');
        var statusArea = document.getElementById('zf3d-status-area');
        if (loginArea) loginArea.style.display = '';
        if (statusArea) statusArea.style.display = 'none';
    },

    // ===== 【隐私整改 2026-11-05】云端数据同步明示开关（默认关）=====
    zf3dRenderSyncToggle: function() {
        var box = document.getElementById('zf3d-sync-toggle');
        if (!box) return;
        fetch('/api/db/app_data', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'get', filter: { category: 'zf3d', key: 'chat_sync_enabled' } })
        })
        .then(function(r) { return r.json(); })
        .then(function(d) {
            var on = false;
            try { on = (d.data && d.data.value === '1') || d.value === '1'; } catch (e) {}
            box.innerHTML =
                '<label style="display:flex;align-items:center;gap:6px;cursor:pointer;font-size:12px;">' +
                '<input type="checkbox" id="zf3d-sync-chk" ' + (on ? 'checked' : '') + '> ' +
                '开启云端数据同步（上传对话摘要到 zf3d.com，用于多端同步）</label>' +
                '<div style="font-size:11px;color:var(--text2);margin-top:3px;">' +
                '关闭时：不上传任何对话/模型配置/项目名；心跳仅发送随机匿名ID+版本号。默认关闭。</div>';
            var chk = document.getElementById('zf3d-sync-chk');
            if (chk) chk.addEventListener('change', function() {
                fetch('/api/db/app_data', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        action: 'set',
                        data: { category: 'zf3d', key: 'chat_sync_enabled', value: chk.checked ? '1' : '0' }
                    })
                });
                if (typeof App.zf3dToast === 'function') {
                    App.zf3dToast(chk.checked ? '已开启云端数据同步' : '已关闭云端数据同步（立即生效）', 'success');
                }
            });
        })
        .catch(function() {});
    },

    // ===== 朱峰智能体：显示状态区域 =====
    zf3dShowStatusArea: function(username, checkinInfo) {
        var loginArea = document.getElementById('zf3d-login-area');
        var statusArea = document.getElementById('zf3d-status-area');
        var userSpan = document.getElementById('zf3d-current-user');
        var infoDiv = document.getElementById('zf3d-checkin-info');

        if (loginArea) loginArea.style.display = 'none';
        if (statusArea) statusArea.style.display = '';
        if (userSpan) userSpan.textContent = username;
        this.zf3dRenderSyncToggle();

        // 显示签到信息
        if (infoDiv && checkinInfo) {
            var html = '';
            if (checkinInfo.checked_today) {
                html += '<div style="padding:8px 12px;border-radius:4px;background:rgba(40,167,69,0.1);margin-bottom:8px;">';
                html += '? 今日已签到';
                html += '</div>';
            } else {
                html += '<div style="padding:8px 12px;border-radius:4px;background:rgba(255,193,7,0.1);margin-bottom:8px;">';
                html += '👉 今日尚未签到，点击上方按钮签到';
                html += '</div>';
            }
            if (checkinInfo.continuous_days !== undefined) {
                html += '<div>🔥 连续签到：<b>' + checkinInfo.continuous_days + '</b> 天</div>';
            }
            if (checkinInfo.total_days !== undefined) {
                html += '<div>📅 累计签到：<b>' + checkinInfo.total_days + '</b> 天</div>';
            }
            if (checkinInfo.points !== undefined) {
                html += '<div>⭐ 积分：<b>' + checkinInfo.points + '</b></div>';
            }
            infoDiv.innerHTML = html;
        } else if (infoDiv) {
            infoDiv.innerHTML = '<div style="font-size:12px;color:var(--text2);">点击「刷新状态」可查看签到详情</div>';
        }
        // 【隐私整改 2026-11-05】云端数据同步明示开关挂载点（zf3dRenderSyncToggle 动态填充）
        var syncBox = document.getElementById('zf3d-sync-toggle');
        if (!syncBox && statusArea) {
            syncBox = document.createElement('div');
            syncBox.id = 'zf3d-sync-toggle';
            syncBox.style.cssText = 'padding:8px 12px;border-top:1px solid var(--border,#333);margin-top:8px;';
            statusArea.appendChild(syncBox);
        }
    },

    // ===== 朱峰智能体：保存心跳API Key配置 =====
    zf3dSaveHeartbeatConfig: function() {
        var apiKey = (document.getElementById('zf3d-heartbeat-apikey') || {}).value || '';
        var statusDiv = document.getElementById('zf3d-heartbeat-status');
        if (statusDiv) {
            statusDiv.innerHTML = '<span style="color:var(--text2);">? 保存中...</span>';
        }
        fetch('/api/zf3d/heartbeat-config', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ api_key: apiKey })
        })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data.ok) {
                if (statusDiv) {
                    statusDiv.innerHTML = '<span style="color:var(--green);">? API Key 已保存</span>';
                }
                App.zf3dRefreshHeartbeatStatus();
            } else {
                if (statusDiv) {
                    statusDiv.innerHTML = '<span style="color:var(--red);">? ' + (data.error || '保存失败') + '</span>';
                }
            }
        })
        .catch(function(err) {
            if (statusDiv) {
                statusDiv.innerHTML = '<span style="color:var(--red);">? 网络错误：' + err.message + '</span>';
            }
        });
    },

    // ===== 朱峰智能体：刷新心跳状态 =====
    zf3dRefreshHeartbeatStatus: function() {
        var statusDiv = document.getElementById('zf3d-heartbeat-status');
        var apiKeyInput = document.getElementById('zf3d-heartbeat-apikey');
        if (statusDiv) {
            statusDiv.innerHTML = '<span style="color:var(--text2);">? 查询中...</span>';
        }
        fetch('/api/zf3d/heartbeat-status', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({})
        })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data.ok && data.data) {
                var s = data.data;
                if (apiKeyInput && s.api_key_masked) {
                    apiKeyInput.placeholder = s.api_key_masked;
                }
                var html = '';
                var _zfEsc = function(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){ return ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]; }); };
                html += '<div style="margin-bottom:6px;"> Machine ID: <code>' + _zfEsc(s.machine_id) + '</code></div>';
                if (s.api_key_configured) {
                    html += '<div style="margin-bottom:6px;">? API Key: ' + s.api_key_masked + '</div>';
                } else {
                    html += '<div style="margin-bottom:6px;color:var(--text2);">⚠️ 未配置 API Key</div>';
                }
                html += '<div style="margin-bottom:6px;"> Status: ' + (s.running ? '🟢 运行中' : '🔴 已停止') + '</div>';
                html += '<div style="margin-bottom:6px;"> 登录状态: ' + (s.logged_in === 1 ? '🟢 已登录 (' + _zfEsc(s.username) + ')' : (s.logged_in === -1 ? '🟡 管理员(跳过心跳)' : '🔴 未登录')) + '</div>';
                html += '<div style="margin-bottom:6px;"> 上报间隔: ' + s.interval + ' 秒</div>';
                html += '<div> 上报地址: ' + s.website + '/api/agent_api.asp</div>';
                if (statusDiv) statusDiv.innerHTML = html;
            } else {
                if (statusDiv) {
                    statusDiv.innerHTML = '<span style="color:var(--red);">? ' + (data.error || '查询失败') + '</span>';
                }
            }
        })
        .catch(function(err) {
            if (statusDiv) {
                statusDiv.innerHTML = '<span style="color:var(--red);">? 网络错误：' + err.message + '</span>';
            }
        });
    },

    // ===== 覆写 switchSettingsTab 以支持 zf3d 面板初始化 =====
    _origSwitchSettingsTab: null,
    _patchedSwitchSettingsTab: function() {
        if (this._origSwitchSettingsTab === null) {
            try {
                                this._origSwitchSettingsTab = this.switchSettingsTab.bind(this);
                            } catch (e) {
                                this._origSwitchSettingsTab = function () { /* fallback no-op */ };
                                if (typeof console !== 'undefined') console.warn('[zf3d] switchSettingsTab.bind failed:', e);
                            }
        }
    },
    // ===== 顶栏：时间 + 天气小组件 =====
    zf3dCwWmoMap: {
        0:['☀️','晴'],1:['🌤️','多云'],2:['⛅','多云'],3:['☁️','阴'],
        45:['🌫️','雾'],48:['🌫️','雾凇'],51:['🌦️','小雨'],53:['🌦️','中雨'],55:['🌧️','大雨'],
        56:['🌧️','冻雨'],57:['🌧️','冻雨'],61:['🌦️','小雨'],63:['🌧️','中雨'],65:['🌧️','大雨'],
        66:['🌧️','冻雨'],67:['🌧️','冻雨'],71:['🌨️','小雪'],73:['🌨️','中雪'],75:['❄️','大雪'],
        77:['❄️','雪粒'],80:['🌦️','阵雨'],81:['🌧️','阵雨'],82:['⛈️','强阵雨'],
        85:['🌨️','阵雪'],86:['❄️','阵雪'],95:['⛈️','雷雨'],96:['⛈️','雷雨冰雹'],99:['⛈️','雷雨冰雹']
    },
    zf3dCwWeekMap: ['日','一','二','三','四','五','六'],
    // 天气文字描述（按天气名映射）
    zf3dCwDescMap: {
        '晴': '阳光正好，适合出门走走',
        '多云': '云层渐多，天气依然舒适',
        '阴': '天色阴沉，出门可备一件外套',
        '雾': '有雾出行，注意交通安全',
        '雾凇': '雾凇美景，路面湿滑小心慢行',
        '小雨': '下小雨了，出门记得带伞',
        '中雨': '雨势渐大，尽量减少外出',
        '大雨': '大雨滂沱，请注意防范积水',
        '冻雨': '冻雨路滑，出行务必小心',
        '小雪': '初雪飘落，注意保暖防滑',
        '中雪': '雪花纷飞，出行注意路滑',
        '大雪': '大雪纷飞，注意保暖和出行安全',
        '雪粒': '雪粒簌簌，天寒地冻多添衣',
        '阵雨': '阵雨说来就来，随身带伞',
        '强阵雨': '强阵雨来袭，尽量避免外出',
        '阵雪': '阵雪飘落，路面可能结冰',
        '雷雨': '雷电交加，请留在室内躲避',
        '雷雨冰雹': '雷雨伴冰雹，切勿外出，关好门窗',
        '未知': '天气信息暂不可用'
    },
    zf3dCwSetDesc: function(wxName) {
        var d = document.getElementById('zf3dCwWxDesc');
        if (!d) return;
        var desc = this.zf3dCwDescMap[wxName];
        if (desc) {
            d.textContent = desc;
            d.classList.add('zf3d-cw-show');
        } else {
            d.classList.remove('zf3d-cw-show');
        }
    },
    // ===== 农历算法（1900-2100）=====
    zf3dLunarInfo: [0x04bd8,0x04ae0,0x0a570,0x054d5,0x0d260,0x0d950,0x16554,0x056a0,0x09ad0,0x055d2,
        0x04ae0,0x0a5b6,0x0a4d0,0x0d250,0x1d255,0x0b540,0x0d6a0,0x0ada2,0x095b0,0x14977,
        0x04970,0x0a4b0,0x0b4b5,0x06a50,0x06d40,0x1ab54,0x02b60,0x09570,0x052f2,0x04970,
        0x06566,0x0d4a0,0x0ea50,0x06e95,0x05ad0,0x02b60,0x186e3,0x092e0,0x1c8d7,0x0c950,
        0x0d4a0,0x1d8a6,0x0b550,0x056a0,0x1a5b4,0x025d0,0x092d0,0x0d2b2,0x0a950,0x0b557,
        0x06ca0,0x0b550,0x15355,0x04da0,0x0a5b0,0x14573,0x052b0,0x0a9a8,0x0e950,0x06aa0,
        0x0aea6,0x0ab50,0x04b60,0x0aae4,0x0a570,0x05260,0x0f263,0x0d950,0x05b57,0x056a0,
        0x096d0,0x04dd5,0x04ad0,0x0a4d0,0x0d4d4,0x0d250,0x0d558,0x0b540,0x0b6a0,0x195a6,
        0x095b0,0x049b0,0x0a974,0x0a4b0,0x0b27a,0x06a50,0x06d40,0x0af46,0x0ab60,0x09570,
        0x04af5,0x04970,0x064b0,0x074a3,0x0ea50,0x06b58,0x05ac0,0x0ab60,0x096d5,0x092e0,
        0x0c960,0x0d954,0x0d4a0,0x0da50,0x07552,0x056a0,0x0abb7,0x025d0,0x092d0,0x0cab5,
        0x0a950,0x0b4a0,0x0baa4,0x0ad50,0x055d9,0x04ba0,0x0a5b0,0x15176,0x052b0,0x0a930,
        0x07954,0x06aa0,0x0ad50,0x05b52,0x04b60,0x0a6e6,0x0a4e0,0x0d260,0x0ea65,0x0d530,
        0x05aa0,0x076a3,0x096d0,0x04afb,0x04ad0,0x0a4d0,0x1d0b6,0x0d250,0x0d520,0x0dd45,
        0x0b5a0,0x056d0,0x055b2,0x049b0,0x0a577,0x0a4b0,0x0aa50,0x1b255,0x06d20,0x0ada0,
        0x14b63,0x09370,0x049f8,0x04970,0x064b0,0x168a6,0x0ea50,0x06b20,0x1a6c4,0x0aae0,
        0x0a2e0,0x0d2e3,0x0c960,0x0d557,0x0d4a0,0x0da50,0x05d55,0x056a0,0x0a6d0,0x055d4,
        0x052d0,0x0a9b8,0x0a950,0x0b4a0,0x0b6a6,0x0ad50,0x055a0,0x0aba4,0x0a5b0,0x052b0,
        0x0b273,0x06930,0x07337,0x06aa0,0x0ad50,0x14b55,0x04b60,0x0a570,0x054e4,0x0d160,
        0x0e968,0x0d520,0x0daa0,0x16aa6,0x056d0,0x04ae0,0x0a9d4,0x0a2d0,0x0d150,0x0f252,
        0x0d520],
    zf3dLunarGan: ['甲','乙','丙','丁','戊','己','庚','辛','壬','癸'],
    zf3dLunarZhi: ['子','丑','寅','卯','辰','巳','午','未','申','酉','戌','亥'],
    zf3dLunarAnimals: ['鼠','牛','虎','兔','龙','蛇','马','羊','猴','鸡','狗','猪'],
    zf3dLunarNum: ['正','二','三','四','五','六','七','八','九','十','冬','腊'],
    zf3dLunarDayStr: ['初一','初二','初三','初四','初五','初六','初七','初八','初九','初十',
        '十一','十二','十三','十四','十五','十六','十七','十八','十九','二十',
        '廿一','廿二','廿三','廿四','廿五','廿六','廿七','廿八','廿九','三十'],
    zf3dLunarMonthDays: function(y, m) {
        return (this.zf3dLunarInfo[y - 1900] & (0x10000 >> m)) ? 30 : 29;
    },
    zf3dSolarToLunar: function(date) {
        var y = date.getFullYear(), base = 1900;
        var offset = Math.floor((Date.UTC(y, date.getMonth(), date.getDate()) -
            Date.UTC(base, 0, 31)) / 86400000);
        var i, days = 0, temp = 0, lunarY = base;
        // 逐月减天数定位农历年：offset < 当年总天数 说明日期落在当年
        for (i = 1900; i < 2101; i++) {
            temp = this.zf3dLunarYearDays(i);
            if (offset < temp) { lunarY = i; break; }
            offset -= temp;
        }
        var leap = this.zf3dLunarLeapMonth(lunarY);
        var isLeap = false, lunarM = 1;
        // 依次扣减各月天数定位农历月（闰月紧跟第 leap 月之后）
        for (i = 1; i <= 12; i++) {
            temp = this.zf3dLunarMonthDays(lunarY, i);
            if (offset < temp) { lunarM = i; break; }
            offset -= temp;
            if (leap > 0 && i === leap) {
                temp = this.zf3dLunarLeapDays(lunarY);
                if (offset < temp) { lunarM = i; isLeap = true; break; }
                offset -= temp;
            }
        }
        if (offset < 0) { offset += temp; }
        var ganIdx = (lunarY - 4) % 10, zhiIdx = (lunarY - 4) % 12;
        var yearStr = this.zf3dLunarGan[ganIdx] + this.zf3dLunarZhi[zhiIdx];
        var mStr = (isLeap ? '闰' : '') + this.zf3dLunarNum[lunarM - 1] + '月';
        var dStr = this.zf3dLunarDayStr[offset];
        return { year: lunarY, text: yearStr + '年（' + this.zf3dLunarAnimals[zhiIdx] + '）' + mStr + dStr };
    },
    zf3dLunarYearDays: function(y) {
        var sum = 348;
        for (var i = 0x8000; i > 0x8; i >>= 1) sum += (this.zf3dLunarInfo[y - 1900] & i) ? 1 : 0;
        return sum + this.zf3dLunarLeapDays(y);
    },
    zf3dLunarLeapMonth: function(y) { return this.zf3dLunarInfo[y - 1900] & 0xf; },
    zf3dLunarLeapDays: function(y) { return this.zf3dLunarLeapMonth(y) ? ((this.zf3dLunarInfo[y - 1900] & 0x10000) ? 30 : 29) : 0; },
    // ===== 天气动画场景 =====
    zf3dCwPhase: function(hour) {
        // 时段天色：dawn清晨(5-8) / day白天(8-17) / dusk傍晚(17-20) / night夜晚
        if (hour === undefined) hour = new Date().getHours();
        if (hour >= 5 && hour < 8) return 'dawn';
        if (hour >= 8 && hour < 17) return 'day';
        if (hour >= 17 && hour < 20) return 'dusk';
        return 'night';
    },
    zf3dCwApplyPhase: function() {
        var scene = document.getElementById('zf3dCwScene');
        if (!scene) return null;
        var phase = this.zf3dCwPhase();
        var changed = false;
        ['dawn', 'day', 'dusk', 'night'].forEach(function(p) {
            var has = scene.classList.contains('zf3d-cw-' + p);
            if (p === phase && !has) { scene.classList.add('zf3d-cw-' + p); changed = true; }
            if (p !== phase && has) { scene.classList.remove('zf3d-cw-' + p); changed = true; }
        });
        // 时段切换时重建场景内容（太阳/月亮/星星）
        if (changed) this.zf3dCwBuildScene(this.zf3dCwLastSceneKind || 'cloudy');
        return phase;
    },
    zf3dCwSceneKind: function(wmo) {
        // 返回场景类型：sunny/cloudy/rain/thunder/snow/fog
        if (wmo === 0 || wmo === 1) return 'sunny';
        if (wmo === 2 || wmo === 3) return 'cloudy';
        if (wmo === 45 || wmo === 48) return 'fog';
        if (wmo === 71 || wmo === 73 || wmo === 75 || wmo === 77 || wmo === 85 || wmo === 86) return 'snow';
        if (wmo === 95 || wmo === 96 || wmo === 99 || wmo === 82) return 'thunder';
        if (wmo >= 51) return 'rain';
        return 'cloudy';
    },
    zf3dCwBuildScene: function(kind) {
        var scene = document.getElementById('zf3dCwScene');
        if (!scene) return;
        this.zf3dCwLastSceneKind = kind;
        scene.className = 'zf3d-cw-scene zf3d-cw-' + kind + ' zf3d-cw-' + this.zf3dCwPhase();
        /* 【极速模式】跳过天气动画元素（太阳/月亮/星星/云/雨/雪/雾），只保留空场景 */
        if (window.isTurboMode && window.isTurboMode()) { scene.innerHTML = ''; return; }
        var html = '';
        var i;
        if (kind === 'sunny') {
            var hour = new Date().getHours();
            if (hour >= 6 && hour < 18) {
                html += '<div class="zf3d-cw-sun"><div class="zf3d-cw-sun-core"></div></div>';
            } else {
                html += '<div class="zf3d-cw-moon"></div>';
                for (i = 0; i < 6; i++) {
                    html += '<div class="zf3d-cw-star" style="left:' + (10 + Math.random() * 80) + '%;top:' + (10 + Math.random() * 40) + '%;animation-delay:' + (Math.random() * 2) + 's"></div>';
                }
            }
            for (i = 0; i < 2; i++) html += '<div class="zf3d-cw-cloud zf3d-cw-cloud-s" style="top:' + (55 + i * 18) + '%;animation-duration:' + (26 + i * 10) + 's"></div>';
        } else if (kind === 'cloudy') {
            html += '<div class="zf3d-cw-cloud"></div><div class="zf3d-cw-cloud zf3d-cw-cloud-s" style="top:60%;animation-duration:30s;animation-delay:-8s"></div>';
        } else if (kind === 'rain') {
            html += '<div class="zf3d-cw-cloud"></div>';
            for (i = 0; i < 12; i++) {
                html += '<div class="zf3d-cw-rain" style="left:' + (12 + i * 7) + '%;animation-delay:' + (Math.random() * 1.2) + 's"></div>';
            }
        } else if (kind === 'thunder') {
            html += '<div class="zf3d-cw-cloud zf3d-cw-cloud-dark"></div><div class="zf3d-cw-bolt">⚡</div>';
            for (i = 0; i < 10; i++) {
                html += '<div class="zf3d-cw-rain" style="left:' + (12 + i * 8) + '%;animation-delay:' + (Math.random() * 1.2) + 's"></div>';
            }
        } else if (kind === 'snow') {
            html += '<div class="zf3d-cw-cloud"></div>';
            for (i = 0; i < 10; i++) {
                html += '<div class="zf3d-cw-snow" style="left:' + (10 + i * 9) + '%;animation-delay:' + (Math.random() * 3) + 's"></div>';
            }
        } else if (kind === 'fog') {
            html += '<div class="zf3d-cw-cloud zf3d-cw-cloud-s" style="top:35%"></div>';
            for (i = 0; i < 3; i++) {
                html += '<div class="zf3d-cw-fog" style="top:' + (50 + i * 16) + '%;animation-delay:' + (i * 1.5) + 's"></div>';
            }
        }
        scene.innerHTML = html;
    },
    zf3dCwInit: function() {
        var self = this;
        function tick() {
            var el = document.getElementById('zf3dCwTime');
            var dEl = document.getElementById('zf3dCwDate');
            if (!el) return;
            var now = new Date();
            function p2(n) { return (n < 10 ? '0' : '') + n; }
            var h24 = now.getHours();
            var use12 = localStorage.getItem('zf3d_cw_time12') === '1';
            var h = h24, ampm = '';
            if (use12) {
                ampm = h24 < 6 ? '凌晨' : h24 < 9 ? '早上' : h24 < 12 ? '上午' : h24 < 13 ? '中午' : h24 < 18 ? '下午' : '晚上';
                h = h24 % 12; if (h === 0) h = 12;
            }
            var timeStr = p2(h) + ':' + p2(now.getMinutes());
            var blink = now.getSeconds() % 2 === 0;
            el.innerHTML = (ampm ? '<span class="zf3d-cw-ampm">' + ampm + '</span>' : '') + p2(h) + '<span class="zf3d-cw-colon' + (blink ? '' : ' zf3d-cw-colon-off') + '">:</span>' + p2(now.getMinutes());
            el.style.cursor = 'pointer';
            el.title = use12 ? '点击切换为24小时制' : '点击切换为12小时制';
            var greet = h24 < 5 ? '深夜' : h24 < 9 ? '早上好' : h24 < 12 ? '上午好' : h24 < 14 ? '中午好' : h24 < 18 ? '下午好' : h24 < 23 ? '晚上好' : '夜深了';
            self.zf3dCwApplyPhase();
            if (dEl) {
                var solar = now.getFullYear() + '年' + (now.getMonth() + 1) + '月' + now.getDate() + '日 周' + self.zf3dCwWeekMap[now.getDay()];
                var lunar = self.zf3dSolarToLunar(now);
                dEl.innerHTML = '<span class="zf3d-cw-greet">' + greet + '</span> ' + solar;
                var lEl = document.getElementById('zf3dCwLunar');
                var bEl = document.getElementById('zf3dCwBigTime');
                if (bEl) bEl.innerHTML = p2(h) + '<span class="zf3d-cw-colon' + (blink ? '' : ' zf3d-cw-colon-off') + '">:</span>' + p2(now.getMinutes()) + '<span class="zf3d-cw-colon' + (blink ? '' : ' zf3d-cw-colon-off') + '">:</span>' + p2(now.getSeconds());
                var lEl = document.getElementById('zf3dCwLunar');
                if (lEl) {
                    lEl.textContent = '农历 ' + lunar.text;
                    lEl.title = '点击显示/隐藏天气';
                    if (!lEl.dataset.wInit) {
                        lEl.dataset.wInit = '1';
                        lEl.addEventListener('click', function(e) {
                            e.stopPropagation();
                            var w = document.getElementById('zf3dCwPopup');
                            if (w) w.classList.toggle('zf3d-cw-show');
                        });
                    }
                }
            }
        }
        // 点击弹窗外部时关闭已固定的弹窗
        if (!document.body.dataset.zf3dCwOutsideInit) {
            document.body.dataset.zf3dCwOutsideInit = '1';
            document.addEventListener('click', function(e) {
                var box = document.getElementById('zf3dClockWeather');
                var w = document.getElementById('zf3dCwPopup');
                if (w && box && !box.contains(e.target)) w.classList.remove('zf3d-cw-show');
            });
        }
        tick();
        // 点击时间：切换 12/24 小时制并立即重绘
        var timeEl = document.getElementById('zf3dCwTime');
        if (timeEl) {
            timeEl.addEventListener('click', function(e) {
                e.stopPropagation();
                localStorage.setItem('zf3d_cw_time12', localStorage.getItem('zf3d_cw_time12') === '1' ? '0' : '1');
                tick();
            });
        }
        /* 【极速模式】时钟 1 秒一刷降为 30 秒一刷，减少 DOM 重绘 */
        setInterval(tick, (window.isTurboMode && window.isTurboMode()) ? 30000 : 1000);
        // 恢复缓存的天气
        try {
            var cache = JSON.parse(localStorage.getItem('zf3d_cw_weather') || 'null');
            if (cache && cache.text) {
                var el2 = document.getElementById('zf3dCwWeather');
                if (el2) {
                    el2.textContent = cache.icon + ' ' + cache.temp + '℃ ' + cache.text;
                    el2.title = cache.city + ' ' + cache.text + '（点击刷新）';
                }
                self.zf3dCwSetDesc(cache.text);
                // 恢复缓存的天气场景（含雨/雪动画），旧缓存无 kind 时按文字推断
                self.zf3dCwBuildScene(cache.kind || (function(t) {
                    if (!t) return 'cloudy';
                    if (t.indexOf('雷') >= 0) return 'thunder';
                    if (t.indexOf('雨') >= 0) return 'rain';
                    if (t.indexOf('雪') >= 0) return 'snow';
                    if (t.indexOf('雾') >= 0 || t.indexOf('霾') >= 0) return 'fog';
                    if (t.indexOf('晴') >= 0) return 'sunny';
                    return 'cloudy';
                })(cache.text));
            }
        } catch (e) {}
        setTimeout(function() { self.zf3dCwLoadWeather(); }, 1500);
        setInterval(function() { self.zf3dCwLoadWeather(); }, 30 * 60 * 1000); // 每30分钟刷新
    },
    zf3dCwRefresh: function() {
        var el = document.getElementById('zf3dCwWeather');
        if (el) el.textContent = '🔄 刷新中...';
        var self = this;
        // 用户点击手势触发：首次点击时请求真实定位并缓存，后续直接用缓存
        if (navigator.geolocation && !localStorage.getItem('zf3dCwGeo')) {
            navigator.geolocation.getCurrentPosition(function(pos) {
                try {
                    localStorage.setItem('zf3dCwGeo', JSON.stringify({
                        lat: pos.coords.latitude.toFixed(3),
                        lon: pos.coords.longitude.toFixed(3),
                        city: '当前位置'
                    }));
                } catch (e) {}
                self._zf3dCwGeoSaveServer(); /* 【跨重启持久化】localStorage 清空/重启后仍能恢复位置 */
                self.zf3dCwLoadWeather(true);
            }, function() {
                self.zf3dCwLoadWeather(true);
            }, { timeout: 5000 });
            return;
        }
        this.zf3dCwLoadWeather(true);
    },
    zf3dCwLoadWeather: function(force) {
        var self = this;
        // 定位（失败则用默认坐标：北京）
        function done(lat, lon, city) {
            fetch('https://api.open-meteo.com/v1/forecast?latitude=' + lat + '&longitude=' + lon +
                  '&current=temperature_2m,weather_code,relative_humidity_2m&daily=temperature_2m_max,temperature_2m_min&forecast_days=1&timezone=auto', { signal: AbortSignal.timeout ? AbortSignal.timeout(5000) : undefined }) /* 【性能修复】外网天气请求 5 秒超时，防止断网时 fetch 悬挂 */
                .then(function(r) { return r.json(); })
                .then(function(data) {
                    var cur = data.current || {};
                    var code = cur.weather_code != null ? cur.weather_code : 3;
                    var pair = self.zf3dCwWmoMap[code] || ['🌤️', '未知'];
                    var temp = Math.round(cur.temperature_2m != null ? cur.temperature_2m : 0);
                    var el = document.getElementById('zf3dCwWeather');
                    if (el) {
                        el.textContent = pair[0] + ' ' + temp + '℃ ' + pair[1];
                        el.title = city + ' ' + pair[1] + ' ' + temp + '℃（点击刷新）';
                        showLoc(city);
                    }
                    self.zf3dCwSetDesc(pair[1]);
                    self.zf3dCwBuildScene(self.zf3dCwSceneKind(code));
                    try {
                        var fcEl = document.getElementById('zf3dCwForecast');
                        var dly = data.daily || {};
                        var humEl = cur.relative_humidity_2m;
                        var parts = [];
                        if (dly.temperature_2m_max && dly.temperature_2m_max[0] != null && dly.temperature_2m_min && dly.temperature_2m_min[0] != null) {
                            parts.push('今日 ↑' + Math.round(dly.temperature_2m_max[0]) + '° ↓' + Math.round(dly.temperature_2m_min[0]) + '°');
                        }
                        if (humEl != null) { parts.push('💧 ' + Math.round(humEl) + '%'); }
                        if (fcEl) {
                            if (parts.length) { fcEl.textContent = parts.join('  '); fcEl.style.display = ''; }
                            else { fcEl.style.display = 'none'; }
                        }
                    } catch (e) {}
                    try {
                        localStorage.setItem('zf3d_cw_weather', JSON.stringify({
                            icon: pair[0], temp: temp, text: pair[1], city: city, kind: self.zf3dCwLastSceneKind, t: Date.now()
                        }));
                    } catch (e) {}
                })
                .catch(function() {
                    var el = document.getElementById('zf3dCwWeather');
                    if (el) el.textContent = '🌤️ --℃';
                    self.zf3dCwSetDesc('未知');
                });
        }
        var self = this;
        // 在天气栏显示用户位置
        function showLoc(city) {
            var locEl = document.getElementById('zf3dCwLoc');
            if (locEl && city) {
                locEl.textContent = city;
                locEl.title = '点击可切换精确定位（浏览器授权）';
                locEl.style.cursor = 'pointer';
                if (!locEl.dataset.preciseInit) {
                    locEl.dataset.preciseInit = '1';
                    locEl.addEventListener('click', function(ev) {
                        ev.stopPropagation();
                        self.zf3dCwPreciseLocate();
                    });
                }
            }
        }
        // 地址只获取一次即长期保存：有缓存就直接用（不再按时间过期），次日及以后都沿用同一位置
        var cached = null;
        try { cached = JSON.parse(localStorage.getItem('zf3dCwGeo') || 'null'); } catch (e) {}
        if (cached && cached.lat != null) {
            done(cached.lat, cached.lon, cached.city || '上次位置');
            return;
        }
        // 【跨重启持久化】本地无缓存时，先尝试从服务端用户设置恢复（重启/清缓存后仍保留上次位置）
        fetch('/api/user-settings').then(function(r) { return r.json(); }).then(function(us) {
            var sv = us && us.ok && us.settings ? us.settings.cwGeo : null;
            if (sv && sv.lat != null) {
                try { localStorage.setItem('zf3dCwGeo', JSON.stringify(sv)); } catch (e) {}
                done(sv.lat, sv.lon, sv.city || '上次位置');
                return;
            }
            // 服务端也没有 → 走无感 IP 定位，失败回退北京
            fetch('/api/geo/ip').then(function(r) { return r.json(); }).then(function(g) {
                if (g && g.ok && g.lat != null) {
                    var city2 = [g.region, g.city].filter(Boolean).join(' ') || '定位';
                    try { localStorage.setItem('zf3dCwGeo', JSON.stringify({ lat: g.lat, lon: g.lon, city: city2, t: Date.now() })); } catch (e) {}
                    self._zf3dCwGeoSaveServer();
                    done(g.lat, g.lon, city2);
                } else {
                    done(39.90, 116.40, '北京');
                }
            }).catch(function() {
                done(39.90, 116.40, '北京');
            });
        }).catch(function() {
            // 服务端读取失败 → 退回原 IP 定位路径
            fetch('/api/geo/ip').then(function(r) { return r.json(); }).then(function(g) {
                if (g && g.ok && g.lat != null) {
                    var city2 = [g.region, g.city].filter(Boolean).join(' ') || '定位';
                    try { localStorage.setItem('zf3dCwGeo', JSON.stringify({ lat: g.lat, lon: g.lon, city: city2, t: Date.now() })); } catch (e) {}
                    self._zf3dCwGeoSaveServer();
                    done(g.lat, g.lon, city2);
                } else {
                    done(39.90, 116.40, '北京');
                }
            }).catch(function() {
                done(39.90, 116.40, '北京');
            });
        });
    },

    // ===== 天气定位：同步写入服务端持久化（private/用户设置/user_settings.json 的 cwGeo 键），跨重启可恢复 =====
    _zf3dCwGeoSaveServer: function() {
        try {
            var g = JSON.parse(localStorage.getItem('zf3dCwGeo') || 'null');
            if (g && g.lat != null) {
                fetch('/api/user-settings', { method: 'POST', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ changes: { cwGeo: g } }) }).catch(function() {});
            }
        } catch (e) {}
    },

    // ===== 精确定位：点击天气栏位置后，询问用户并请求浏览器 GPS 授权 =====
    zf3dCwPreciseLocate: function() {
        var self = this;
        if (!navigator.geolocation) { _dlgAlert('当前浏览器不支持精确定位'); return; }
        // 【隐私确认】弹自定义确认框（不用 Windows 原生 confirm），告知用户定位数据会发往哪些网站
        _dlgConfirm('🔒 定位隐私确认\n\n'
            + '即将请求浏览器获取您的精确位置（GPS 坐标），仅用于显示当地天气。\n\n'
            + '📍 您的坐标将发送到以下网站：\n'
            + '  · api.bigdatacloud.net —— 坐标反查城市名\n'
            + '  · api.open-meteo.com —— 查询当地天气\n\n'
            + '❗ 坐标只精确到城市级别展示，不会发给任何广告商或其他第三方。\n\n'
            + '是否同意并继续定位？').then(function(ok) {
            if (ok) self._zf3dCwPreciseLocateGo();
        });
    },
    _zf3dCwPreciseLocateGo: function() {
        var self = this;
        navigator.geolocation.getCurrentPosition(function(pos) {
            var lat = pos.coords.latitude, lon = pos.coords.longitude;
            // 反查城市名（走后端代理，避免跨域）
            fetch('/api/geo/reverse?lat=' + lat + '&lon=' + lon).then(function(r) { return r.json(); }).then(function(g) {
                var city = (g && g.ok && g.city) ? [g.region, g.city].filter(Boolean).join(' ') : '精确定位';
                try { localStorage.setItem('zf3dCwGeo', JSON.stringify({ lat: lat, lon: lon, city: city, t: Date.now(), precise: true })); } catch (e) {}
                self._zf3dCwGeoSaveServer(); /* 【跨重启持久化】同步到服务端 */
                var locEl = document.getElementById('zf3dCwLoc');
                if (locEl) locEl.textContent = city + ' ✦';
                if (self.zf3dCwRefresh) self.zf3dCwRefresh();
            }).catch(function() {
                try { localStorage.setItem('zf3dCwGeo', JSON.stringify({ lat: lat, lon: lon, city: '精确定位', t: Date.now(), precise: true })); } catch (e) {}
                self._zf3dCwGeoSaveServer(); /* 【跨重启持久化】同步到服务端 */
                if (self.zf3dCwRefresh) self.zf3dCwRefresh();
            });
        }, function(err) {
            _dlgAlert('定位失败：' + (err.message || '未获得授权') + '\n\n可检查浏览器地址栏的位置权限设置后重试。');
        }, { enableHighAccuracy: true, timeout: 10000 });
        // 【隐私整改】点击位置后先弹自定义隐私确认框（见 zf3dCwPreciseLocate），同意后才发起精确定位
    },

zf3dTopbarShowLogin: function() {
        var ov = document.getElementById('zf3dLoginOverlay');
        if (ov) {
            ov.style.display = 'flex';
            var err = document.getElementById('zf3dLoginError');
            if (err) err.style.display = 'none';
            setTimeout(function() {
                var inp = document.getElementById('zf3dLoginUsername');
                if (inp) inp.focus();
            }, 100);
        }
    },

    // ===== 朱峰智能体右上角：隐藏登录遮罩 =====
    zf3dTopbarHideLogin: function() {
        var ov = document.getElementById('zf3dLoginOverlay');
        if (ov) ov.style.display = 'none';
        // 清空输入
        var u = document.getElementById('zf3dLoginUsername');
        var p = document.getElementById('zf3dLoginPassword');
        if (u) u.value = '';
        if (p) p.value = '';
    },

    // ===== 朱峰智能体右上角：执行登录 =====
    zf3dTopbarDoLogin: function() {
        var self = this;
        // 防重入：登录请求进行中时忽略重复触发（回车+submit 双触发会清空输入框导致误报"不能为空"）
        if (this._zf3dLoginBusy) return;
        var username = (document.getElementById('zf3dLoginUsername') || {}).value || '';
        var password = (document.getElementById('zf3dLoginPassword') || {}).value || '';
        var errDiv = document.getElementById('zf3dLoginError');
        var btn = document.getElementById('zf3dLoginBtn');

        // 【隐私整改 2026-11-05】登录知情同意（弹窗走自定义 zf3dAskSync，不再用 Windows 原生 confirm）
        this.zf3dAskSync(function(consent) {
            self._zf3dTopbarDoLogin(consent);
        });
    },

    // ===== 朱峰智能体：右上角实际执行登录 =====
    _zf3dTopbarDoLogin: function(consent) {
        var self = this;
        var btn = document.getElementById('zf3dLoginBtn');
        var errDiv = document.getElementById('zf3dLoginError');
        var username = (document.getElementById('zf3dLoginUsername') || {}).value || '';
        var password = (document.getElementById('zf3dLoginPassword') || {}).value || '';

        if (!username || !password) {
            if (errDiv) { errDiv.textContent = '请输入用户名和密码'; errDiv.style.display = 'block'; }
            return;
        }

        this._zf3dLoginBusy = true;
        if (btn) { btn.disabled = true; btn.textContent = '登录中...'; }
        if (errDiv) errDiv.style.display = 'none';

        fetch('/api/zf3d/login', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ username: username, password: password, consent: consent })
        })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            self._zf3dLoginBusy = false;
            if (btn) { btn.disabled = false; btn.textContent = '登录'; }
            if (data.ok) {
                self.zf3dTopbarHideLogin();
                // 同时更新设置面板里的状态
                self.zf3dRefreshStatus();
                // 更新右上角 UI
                self.zf3dTopbarRefreshUI(true, username);
                // 【登录后立即同步官方模型】刷新本地模型列表与官网一致
                try {
                    self.zf3dToast('✅ Token 已自动签发，现在可直接与大模型对话', 'success');
                    fetch('/api/models/refresh', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ confirm: true }) }).then(function(r) { return r.ok ? r.json() : null; }).then(function(rd) {
                        if (typeof Models !== 'undefined' && Models.load) Models.load();
                    }).catch(function() {});
                } catch (e) {}
            } else {
                var msg = data.error || '登录失败';
                if (msg === 'zf3d module removed') {
                    msg = '朱峰智能体登录服务未启用（zf3d 模块已剥离），暂无法登录';
                }
                if (errDiv) { errDiv.textContent = msg; errDiv.style.display = 'block'; }
            }
        })
        .catch(function(err) {
            self._zf3dLoginBusy = false;
            if (btn) { btn.disabled = false; btn.textContent = '登录'; }
            if (errDiv) { errDiv.textContent = '网络错误：' + err.message; errDiv.style.display = 'block'; }
        });
    },

    // ===== 朱峰智能体右上角：显示用户下拉菜单 =====
    zf3dTopbarShowUserMenu: function(ev) {
        var self = this;
        // 关闭已有菜单
        var existing = document.querySelector('.zf3d-user-menu');
        if (existing) { existing.remove(); return; }

        var entry = document.getElementById('zf3dUserEntry');
        if (!entry) return;
        var rect = entry.getBoundingClientRect();

        var username = (document.getElementById('zf3dUserName') || {}).textContent || '用户';
        var avatar = (document.getElementById('zf3dUserAvatar') || {}).textContent || '?';
        // 修复：用户名/头像取的是原始文本，需 HTML 转义后再拼进 innerHTML，
        // 否则名称含 </>/& 等字符会破坏标签配对，导致面板渲染错乱（缺标签报错）
        var _esc = function(s) {
            return String(s == null ? '' : s)
                .replace(/&/g, '&amp;').replace(/</g, '&lt;')
                .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
        };
        username = _esc(username);
        avatar = _esc(avatar);

        var menu = document.createElement('div');
        menu.className = 'zf3d-user-menu';
        // 修复根因：.zf3d-user-menu/-header/-item 在全项目 CSS 中均无定义，
        // 原先只 inline 写了 top/right（对未定位元素无效），导致浮层无定位/无背景/无层级，
        // 按文档流裸奔堆到页面底部，外观酷似「面板缺 html 标签出错」。
        // 此处补全自包含内联样式（position:fixed 不依赖 offsetParent），彻底修复渲染。
        menu.style.cssText =
            'position:fixed;z-index:99999;' +
            'top:' + (rect.bottom + 4) + 'px;' +
            'right:' + (window.innerWidth - rect.right) + 'px;' +
            'min-width:200px;background:var(--panel,#262633);' +
            'border:1px solid var(--border,#444);border-radius:10px;' +
            'box-shadow:0 8px 24px rgba(0,0,0,.35);' +
            'padding:6px 0;overflow:hidden;color:var(--text,#eee);';

        var _itemStyle = 'padding:9px 16px;font-size:13px;cursor:pointer;white-space:nowrap;';
        menu.innerHTML =
            '<div class="zf3d-user-menu-header" style="padding:12px 16px;border-bottom:1px solid var(--border,#444)">' +
                '<div style="display:flex;align-items:center;gap:8px">' +
                    '<div class="zf3d-topbar-avatar" style="width:28px;height:28px;font-size:13px">' + avatar + '</div>' +
                    '<div>' +
                        '<div style="font-size:13px;font-weight:bold;color:var(--text)">' + username + '</div>' +
                        '<div style="font-size:11px;color:var(--text2)">朱峰智能体账号</div>' +
                    '</div>' +
                '</div>' +
            '</div>' +
            '<div class="zf3d-user-menu-item" id="zf3dMenuBalance" style="' + _itemStyle + 'color:#fbbf24;font-weight:700">💰 AI Token 余额</div>' +
            '<div class="zf3d-user-menu-item" id="zf3dMenuRecharge" style="' + _itemStyle + 'color:#34d399;font-weight:600">💳 充值</div>' +
            '<div class="zf3d-user-menu-item" id="zf3dMenuCheckin" style="' + _itemStyle + 'color:var(--text)">📅 每日签到</div>' +
            '<div class="zf3d-user-menu-item danger" style="' + _itemStyle + 'color:#ef4444" onclick="App.zf3dTopbarLogout()">退出登录</div>';

        document.body.appendChild(menu);

        // 异步查签到状态
        self._zf3dRefreshCheckinForMenu();

        // 余额与充值入口：拆分为两个页面（余额 → aitoken.asp，充值 → airecharge.asp）
        var balanceItem = document.getElementById('zf3dMenuBalance');
        if (balanceItem) {
            balanceItem.onclick = function() { menu.remove(); window.open('https://www.zf3d.com/aitoken.asp', '_blank'); };
        }
        var rechargeItem = document.getElementById('zf3dMenuRecharge');
        if (rechargeItem) {
            rechargeItem.onclick = function() { menu.remove(); window.open('https://www.zf3d.com/airecharge.asp', '_blank'); };
        }

        // 我的 Token 入口：打开设置面板朱峰智能体 tab 查看 Token 状态
        var myTokenItem = document.getElementById('zf3dMenuMyToken');
        if (myTokenItem) {
            myTokenItem.onclick = function() { App.zf3dTopbarOpenSettings(); };
        }


        // 点击外部关闭
        setTimeout(function() {
            document.addEventListener('click', _closeMenu);
        }, 0);

        function _closeMenu(e) {
            if (!menu.contains(e.target)) {
                menu.remove();
                document.removeEventListener('click', _closeMenu);
            }
        }
    },

    // ===== 异步刷新菜单中的签到状态 =====
    _zf3dRefreshCheckinForMenu: function() {
        var checkinItem = document.getElementById('zf3dMenuCheckin');
        if (!checkinItem) return;

        checkinItem.onclick = function() { App.zf3dCheckin(); };
        checkinItem.classList.remove('disabled');
        fetch('/api/zf3d/ai-balance', { method: 'GET' })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data.ok && data.logged_in && data.checkin) {
                var ci = data.checkin;
                var label = '📅 每日签到';
                if (ci.checked_today) {
                    label = '✅ 今日已签到';
                    if (ci.continuous_days !== undefined) label += ' (' + ci.continuous_days + '天)';
                    checkinItem.classList.add('disabled');
                    checkinItem.onclick = null;
                }
                checkinItem.textContent = label;
            }
        })
        .catch(function() {});
    },

    // ===== 打开设置面板的朱峰智能体tab =====
    zf3dTopbarOpenSettings: function() {
        // 关闭菜单
        var menu = document.querySelector('.zf3d-user-menu');
        if (menu) menu.remove();
        // 打开设置面板
        var overlay = document.getElementById('settingsOverlay');
        if (overlay) overlay.classList.add('show');
        if (this.switchSettingsTab) this.switchSettingsTab('zf3d');
    },

    // ===== 朱峰智能体右上角：退出登录 =====
    zf3dTopbarLogout: function() {
        var self = this;
        // 关闭菜单
        var menu = document.querySelector('.zf3d-user-menu');
        if (menu) menu.remove();

        // 清除本地 cookie 数据
        fetch('/api/db/app_data', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                action: 'delete',
                filter: { category: 'zf3d' }
            })
        })
        .then(function(r) { return r.json(); })
        .then(function() {
            // 更新右上角 UI
            self.zf3dTopbarRefreshUI(false, '');
            // 更新设置面板
            self.zf3dShowLoginForm();
        })
        .catch(function() {
            // 即使删除失败也更新UI
            self.zf3dTopbarRefreshUI(false, '');
            self.zf3dShowLoginForm();
        });
    },

    // ===== 朱峰智能体右上角：更新UI状态 =====
    zf3dTopbarRefreshUI: function(loggedIn, username) {
        var userEntry = document.getElementById('zf3dUserEntry');
        var userNameEl = document.getElementById('zf3dUserName');
        var avatarEl = document.getElementById('zf3dUserAvatar');

        if (loggedIn) {
            if (userEntry) userEntry.classList.add('active');
            if (userNameEl) userNameEl.textContent = username;
            // 头像：白线清淡型人形图标（与右上角专注/设置线条风格一致，覆盖原填充底色）
            if (avatarEl) {
                avatarEl.style.background = 'transparent';
                avatarEl.style.color = 'var(--text,#cfd2d8)';
                avatarEl.innerHTML = '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" style="display:block;margin:auto"><circle cx="12" cy="8" r="3.6"/><path d="M5.5 19.5a6.5 6.5 0 0 1 13 0"/></svg>';
                avatarEl.setAttribute('data-name', username || '');
            }
        } else {
            if (userEntry) userEntry.classList.remove('active'); // 2026-11-13 登录入口已移入i无限桌面，顶栏不再显示登录图标
            if (userNameEl) userNameEl.textContent = '';
            if (avatarEl) avatarEl.textContent = '';
        }
    },

    // ===== 朱峰智能体右上角：启动时检查登录状态 =====
    zf3dTopbarInit: function() {
        var self = this;
        // 兜底复核：ai-balance 异常/不可用时用 /api/zf3d/status 判断，避免误显示未登录
        function fallback() {
            fetch('/api/zf3d/status', { method: 'GET' })
            .then(function(r2) { return r2.json(); })
            .then(function(d2) {
                var ok = !!(d2.ok && d2.logged_in);
                self.zf3dTopbarRefreshUI(ok, ok ? d2.username : '');
            })
            .catch(function() { self.zf3dTopbarRefreshUI(false, ''); });
        }
        fetch('/api/zf3d/ai-balance', { method: 'GET' })
        .then(function(r) { return r.json(); })
        .then(function(data) {
            if (data.ok && data.logged_in) {
                self.zf3dTopbarRefreshUI(true, data.username);
            } else {
                fallback();
            }
        })
        .catch(fallback);
    },
});

// 覆写 switchSettingsTab 以在切到 zf3d 面板时刷新状态
// 防御：若原函数不存在（旧缓存/加载顺序问题），使用内置兜底实现，避免 undefined.call 崩溃
(function() {
    var _orig = (typeof App !== 'undefined' && typeof App.switchSettingsTab === 'function') ? App.switchSettingsTab : null;

    // 内置兜底实现：与 app-panels.js 的 switchSettingsTab 逻辑一致，兼容两种 DOM 结构
    function fallbackSwitch(tab) {
        try {
            var tabs = document.querySelectorAll('.settings-tab, .settings-nav-item');
            tabs.forEach(function (t) {
                var name = t.dataset.tab || t.dataset.settingsTab;
                if (name) t.classList.toggle('active', name === tab);
            });
            var panels = document.querySelectorAll('.settings-panel');
            panels.forEach(function (p) { p.classList.toggle('active', p.id === ('settingsPanel-' + tab).replace('settingsPanel-settingsPanel-', 'settingsPanel-')); });
            if (tab === 'models' && typeof App.renderModelList === 'function') App.renderModelList();
        } catch (e) {
            console.warn('[zf3d] switchSettingsTab fallback error:', e);
        }
    }

    App.switchSettingsTab = function(tab) {
        if (_orig) {
            _orig.call(this, tab);
            document.querySelectorAll('.settings-nav-item, .settings-tab').forEach(function (item) {
                var name = item.dataset.settingsTab || item.dataset.tab;
                item.classList.toggle('active', name === tab);
            });
            document.querySelectorAll('.settings-panel').forEach(function (panel) {
                panel.classList.toggle('active', panel.id === 'settingsPanel-' + tab);
            });
        } else {
            fallbackSwitch(tab);
        }
        if (tab === 'zf3d') {
            // 延迟一下确保面板已显示
            setTimeout(function() {
                if (App.zf3dRefreshStatus) App.zf3dRefreshStatus();
                if (App.zf3dRefreshHeartbeatStatus) App.zf3dRefreshHeartbeatStatus();
            }, 100);
        }
    };
    // Keep the first visible panel valid when the settings modal opens.
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function() { fallbackSwitch('models'); });
    } else {
        fallbackSwitch('models');
    }

})();

// 页面加载后自动检查朱峰智能体登录状态（右上角）
(function() {
    function initTopbar() {
        if (typeof App !== 'undefined' && App.zf3dTopbarInit) {
            App.zf3dTopbarInit();
        } else {
            setTimeout(initTopbar, 200);
        }
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', function() { setTimeout(initTopbar, 300); });
    } else {
        setTimeout(initTopbar, 300);
    }
})();
;
