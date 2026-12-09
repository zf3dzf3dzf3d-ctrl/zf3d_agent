/* bundle_assets.py 生成（fix4 白屏税治理）：勿手改，改源文件后重跑 --apply */
/* ==== panel-settings-drag.js ==== */
/* ========== panel-settings-drag.js - 设置面板：仅整体拖动平移（缩放/拖拽改大小已按需求禁用） ==========
 * 依赖：index.html 中 .settings-modal（dom-settings-panel.js 注入）、window.UserSettings（localStorage）
 * 键：settingsWin = JSON.stringify({ x, y, w, h })（历史字段，现只用 x/y）
 */
(function () {
  var KEY = 'settingsWin';
  var MIN_W = 480, MIN_H = 320;
  var EDGE = 24; // 缩放柄留白：保证 W/H 上下限留出屏幕边缘，缩放柄永远可见可抓

  function getModal() { return document.querySelector('#settingsOverlay .settings-modal'); }
  function loadPrefs() {
    try {
      var raw = window.UserSettings && UserSettings.get(KEY);
      if (!raw) return null;
      var p = typeof raw === 'string' ? JSON.parse(raw) : raw;
      // 只信任 x/y/w/h 四个字段（历史上误存过 sx/sy/dir 等缩放临时字段，需剔除）
      if (p && Number.isFinite(p.x) && Number.isFinite(p.y) && Number.isFinite(p.w) && Number.isFinite(p.h)) {
        return { x: p.x, y: p.y, w: p.w, h: p.h };
      }
    } catch (e) {}
    return null;
  }
  function savePrefs(p) {
    try { if (window.UserSettings) UserSettings.set(KEY, JSON.stringify({ x: p.x, y: p.y, w: p.w, h: p.h })); } catch (e) {}
  }
  function clamp(p) {
    var vw = window.innerWidth, vh = window.innerHeight;
    // 硬上限：宽高都不允许超过视口（留一点边缘），下限取 min(MIN, 视口) 防极小窗口死锁
    p.w = Math.min(p.w, vw - 16);
    p.h = Math.min(p.h, vh - EDGE);
    p.w = Math.max(Math.min(MIN_W, vw - 16), p.w);
    p.h = Math.max(Math.min(MIN_H, vh - EDGE), p.h);
    // 位置保证面板完整留在视口内（视口比面板还小时贴 0）
    p.x = Math.max(0, Math.min(p.x, Math.max(0, vw - p.w)));
    p.y = Math.max(0, Math.min(p.y, Math.max(0, vh - p.h)));
    return p;
  }
  function apply(m, p) {
    // 存档里 w/h 已归零（只记位置不记尺寸）：用面板当前真实尺寸参与钳制，
    // 否则 clamp 会按 480×320 下限算边界，导致恢复出的位置在窄屏上右侧/底部溢出。
    if (!p.w || !p.h) {
      var r0 = m.getBoundingClientRect();
      if (r0.width) p.w = r0.width;
      if (r0.height) p.h = r0.height;
    }
    clamp(p);
    // 修复「移动1缩放2」：.modal 弹出 transition 会让几何滞后，拖拽期间读到中间值导致基准被污染。
    m.classList.add('settings-no-anim');
    // 只平移不改尺寸：保持 CSS 默认尺寸（90vw/max960 × 85vh/max780，即 5.5.0 大小），
    // 不再加 .is-user-resized（其 width:auto !important 会清掉默认尺寸导致面板被内容撑大）
    m.style.setProperty('position', 'fixed', 'important');
    m.style.setProperty('left', p.x + 'px', 'important');
    m.style.setProperty('top', p.y + 'px', 'important');
    m.style.setProperty('right', 'auto', 'important');
    m.style.setProperty('bottom', 'auto', 'important');
    m.style.setProperty('margin', '0', 'important');
    // 只平移不改尺寸：不再强制设置 width/height（缩放功能已禁用）
    void m.offsetWidth; /* 强制回流，几何立即生效 */
  }

  // ===== 打开时恢复记忆的位置与大小 =====
  function restoreOnOpen() {
    var overlay = document.getElementById('settingsOverlay');
    if (!overlay || overlay.__dragRestoreBound) return;
    overlay.__dragRestoreBound = true;
    var obs = new MutationObserver(function () {
      if (!overlay.classList.contains('show')) return;
      var m = getModal();
      var p = loadPrefs();
      if (m && p) apply(m, p);
      // 一次性清理：历史版本存过被撑大的 w/h，恢复 5.5.0 默认尺寸后不再需要
      if (p && (p.w || p.h)) { try { if (window.UserSettings) UserSettings.set(KEY, JSON.stringify({ x: p.x, y: p.y, w: 0, h: 0 })); } catch (e) {} }
    });
    obs.observe(overlay, { attributes: true, attributeFilter: ['class'] });
  }

  // ===== 注入缩放柄并绑定拖动/缩放 =====
  function init() {
    var m = getModal();
    if (!m || m.__dragInit) return;
    m.__dragInit = true;

    // 1) 缩放柄/边缘热区已按需求禁用（只允许平移）：不再注入，也不绑定任何 resize
    var handle = m.querySelector('.settings-resize-handle');
    if (handle) { handle.style.display = 'none'; }
    m.querySelectorAll('.settings-edge-n,.settings-edge-s,.settings-edge-e,.settings-edge-w,.settings-edge-ne,.settings-edge-nw,.settings-edge-se,.settings-edge-sw').forEach(function (hz) { hz.remove(); });

    // 2) 拖动平移：顶部拖拽条 #settingsDragBar 与左侧导航标题栏（⚙️ 设置）两处都可拖。
    //    统一走同一套「位置记忆」逻辑（apply→position:fixed + savePrefs→UserSettings），
    //    松手即存档、下次打开/重启自动恢复（restoreOnOpen），实现「拖拽后记住位置」。
    var p = loadPrefs() || null;

    function currentRect() {
      var r = m.getBoundingClientRect();
      return { x: r.left, y: r.top, w: r.width, h: r.height };
    }

    function bindDragZone(dragZone) {
      if (!dragZone || dragZone.__dragMemBound) return;
      dragZone.__dragMemBound = true;
      dragZone.style.cursor = 'move';
      var drag = null;
      dragZone.addEventListener('pointerdown', function (e) {
        if (e.button !== 0) return;
        // 不拦截关闭按钮
        if (e.target.closest && e.target.closest('.settings-close-btn')) return;
        var r = currentRect();
        drag = { sx: e.clientX, sy: e.clientY, ox: r.x, oy: r.y, rect: r };
        try { dragZone.setPointerCapture(e.pointerId); } catch (ex) {}
        // 顶部条 hover/拖拽视觉（旧内联拖拽同款 class，纯样式反馈）
        if (dragZone.id === 'settingsDragBar') dragZone.classList.add('is-dragging');
        e.preventDefault();
      });
      dragZone.addEventListener('pointermove', function (e) {
        if (!drag) return;
        if (!p) { p = drag.rect; apply(m, p); } // 延迟到首次移动再切 fixed，避免一帧跳动
        p = drag.rect;
        p.x = drag.ox + (e.clientX - drag.sx);
        p.y = drag.oy + (e.clientY - drag.sy);
        apply(m, p);
      });
      function endDrag(e) {
        if (!drag) return;
        drag = null;
        try { dragZone.releasePointerCapture(e.pointerId); } catch (ex) {}
        if (dragZone.id === 'settingsDragBar') dragZone.classList.remove('is-dragging');
        // 结束时以面板实际位置为准存档（p 可能尚未在无移动时更新）
        p = currentRect();
        apply(m, p);
        setTimeout(function () { m.classList.remove('settings-no-anim'); }, 60);
        savePrefs(p);
      }
      dragZone.addEventListener('pointerup', endDrag);
      dragZone.addEventListener('pointercancel', endDrag);
    }

    // 顶部拖拽条 + 左侧标题栏都接管为「可记忆平移」
    var _topBar = document.getElementById('settingsDragBar');
    bindDragZone(_topBar);
    bindDragZone(m.querySelector('.settings-nav-header') || m.querySelector('.settings-close-btn'));
    // 标记顶部条已被本脚本接管，避免 inline-model-panel-mount 的 _initSettingsDragMove（transform 平移、关闭即复位、不记忆）重复绑定冲突
    if (_topBar) _topBar.dataset.bound = '1';

    // 3) 双击拖动条/导航标题栏：恢复默认大小与位置
    function resetToDefault() {
      try { if (window.UserSettings) UserSettings.set(KEY, ''); } catch (e) {}
      try { localStorage.removeItem(KEY); } catch (e) {}
      m.classList.remove('is-user-resized');
      ['position', 'left', 'top', 'width', 'height', 'min-width', 'min-height', 'margin', 'right', 'bottom', 'transform'].forEach(function (k) { m.style.removeProperty(k); });
      p = null;
    }
    [document.getElementById('settingsDragBar'), m.querySelector('.settings-nav-header')].forEach(function (el) {
      if (el) el.addEventListener('dblclick', function (e) {
        if (e.target.closest && e.target.closest('.settings-close-btn')) return;
        resetToDefault();
      });
    });

    // 缩放柄已禁用（恢复 5.5.0 固定尺寸行为）：不注入、不绑定 resize
    void 0;

    // 缩放绑定整体移除：设置面板只允许平移，不允许拖拽放大/缩小（含四边/四角热区）

    // 窗口尺寸变化时兜底校正
    window.addEventListener('resize', function () {
      if (p && m.style.getPropertyValue('position') === 'fixed') apply(m, p);
    });
  }

  function boot() {
    restoreOnOpen();
    // 弹窗由 dom-settings-panel.js 同步注入，此时多半已在 DOM 中
    init();
    // 兜底：若注入晚于本脚本，监听一次
    if (!getModal() || !getModal().__dragInit) {
      var obs = new MutationObserver(function () {
        var m = getModal();
        if (m && !m.__dragInit) { init(); if (m.__dragInit) obs.disconnect(); }
      });
      obs.observe(document.body, { childList: true, subtree: true });
      // 兜底观察器 15 秒后自动断开，避免 modal 永不注入时常驻开销
      setTimeout(function () { try { obs.disconnect(); } catch (e) {} }, 15000);
    }
  }
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
;

/* ==== panel-log-health.js ==== */
// ========== panel-log-health.js - 日志面板/面板状态/健康守护 ==========
// 拆分自 app-panels.js（原 104~296 行），Object.assign(App,{...}) 注册
// 【XSS】局部转义（ZFMD.escapeHtml 优先，未加载时本地兜底），覆盖 &<>"'
function esc(s) {
    if (typeof window !== 'undefined' && window.ZFMD && ZFMD.escapeHtml) return ZFMD.escapeHtml(s);
    return String(s == null ? '' : s).replace(/[&<>"']/g, function(c) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
}
Object.assign(App, {
        // ===== 日志面板 =====
        setupLogPanel: function() {
            // logBtn 已移入左侧导航，无需单独绑定
        },

        // ===== 面板状态 =====
        _panelTab: 'log',

        showLogPanel: function(tab) {
            this._panelTab = tab || 'log';
            var overlay = document.getElementById('settingsOverlay');
                if (!overlay) return;
                overlay.classList.add('show');
            this.switchSettingsTab('logs');
        },

        switchTab: function(tab) {
            this._panelTab = tab;
            var tabLog = document.getElementById('tabLog');
            var tabChat = document.getElementById('tabChat');
            if (tab === 'log') {
                tabLog.classList.remove('ghost');
                tabChat.classList.add('ghost');
                this._renderLogTab();
            } else {
                tabChat.classList.remove('ghost');
                tabLog.classList.add('ghost');
                this._renderChatTab();
            }
        },

        // ===== 日志分页/筛选状态 =====
        _logPage: 1,
        _logLevelFilter: 'all',
        _LOG_PAGE_SIZE: 50,

        _getFilteredLogs: function() {
            var logs = Store.getLogs().slice().reverse(); // 最新的在前
            if (this._logLevelFilter === 'all') return logs;
            return logs.filter(function(l) { return l.level === App._logLevelFilter; });
        },

        _renderLogStats: function(logs) {
            // 按 action 统计占比 + 纯文本表格（方便复制给 AI）
            var byAction = {};
            logs.forEach(function(l) {
                var k = l.action || 'unknown';
                if (!byAction[k]) byAction[k] = { count: 0, error: 0, warn: 0 };
                byAction[k].count++;
                if (l.level === 'error') byAction[k].error++;
                if (l.level === 'warn') byAction[k].warn++;
            });
            var rows = Object.keys(byAction).map(function(k) {
                return { action: k, count: byAction[k].count, error: byAction[k].error, warn: byAction[k].warn,
                    pct: logs.length ? (byAction[k].count * 100 / logs.length) : 0 };
            }).sort(function(a, b) { return b.count - a.count; });

            var maxCount = rows.length ? rows[0].count : 1;
            var html = '<details style="margin-bottom:8px;border:1px solid var(--border);border-radius:6px;padding:6px 10px;background:var(--bg2,rgba(255,255,255,0.03));">' +
                '<summary style="cursor:pointer;font-size:12px;color:var(--text2);user-select:none;">📊 日志统计分析（点击展开 / 收起）</summary>' +
                '<div style="margin-top:8px;">';
            // HTML 表格 + 比例条
            html += '<table style="width:100%;border-collapse:collapse;font-size:11px;font-family:monospace;">' +
                '<tr style="color:var(--text2);">' +
                '<th style="text-align:left;padding:3px 6px;border-bottom:1px solid var(--border);">类别</th>' +
                '<th style="text-align:left;padding:3px 6px;border-bottom:1px solid var(--border);width:30%;">占比</th>' +
                '<th style="text-align:right;padding:3px 6px;border-bottom:1px solid var(--border);width:60px;">数量</th>' +
                '<th style="text-align:right;padding:3px 6px;border-bottom:1px solid var(--border);width:60px;">百分比</th>' +
                (rows.some(function(r){return r.warn;}) ? '<th style="text-align:right;padding:3px 6px;border-bottom:1px solid var(--border);width:50px;color:#ffc107;">⚠️</th>' : '') +
                (rows.some(function(r){return r.error;}) ? '<th style="text-align:right;padding:3px 6px;border-bottom:1px solid var(--border);width:50px;color:#f44336;">❌</th>' : '') +
                '</tr>';
            rows.forEach(function(r) {
                var barW = Math.round(r.count * 100 / maxCount);
                html += '<tr>' +
                    '<td style="padding:3px 6px;border-bottom:1px solid var(--border);color:#5599ff;max-width:180px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="' + esc(r.action) + '">' + esc(r.action) + '</td>' +
                    '<td style="padding:3px 6px;border-bottom:1px solid var(--border);">' +
                        '<span style="display:block;height:9px;background:var(--border);border-radius:3px;overflow:hidden;min-width:50px;">' +
                            '<span style="display:block;height:100%;width:' + barW + '%;background:linear-gradient(90deg,#4a9eff,#28a745);"></span></span></td>' +
                    '<td style="padding:3px 6px;border-bottom:1px solid var(--border);text-align:right;">' + r.count + '</td>' +
                    '<td style="padding:3px 6px;border-bottom:1px solid var(--border);text-align:right;color:var(--text2);">' + r.pct.toFixed(1) + '%</td>' +
                    (rows.some(function(x){return x.warn;}) ? '<td style="padding:3px 6px;border-bottom:1px solid var(--border);text-align:right;color:#ffc107;">' + (r.warn || '') + '</td>' : '') +
                    (rows.some(function(x){return x.error;}) ? '<td style="padding:3px 6px;border-bottom:1px solid var(--border);text-align:right;color:#f44336;">' + (r.error || '') + '</td>' : '') +
                '</tr>';
            });
            html += '</table>';
            // 可复制的纯文本统计表
            var textRows = rows.map(function(r) {
                return r.action + '\t' + r.count + '\t' + r.pct.toFixed(1) + '%' + (r.error ? '\terr:' + r.error : '') + (r.warn ? '\twarn:' + r.warn : '');
            }).join('\n');
            var textTable = '【日志统计】共 ' + logs.length + ' 条\n类别\t数量\t占比' + (rows.some(function(r){return r.error;}) ? '\t错误' : '') + (rows.some(function(r){return r.warn;}) ? '\t警告' : '') + '\n' + textRows;
            html += '<textarea id="logStatsText" style="display:none;">' + textTable.replace(/</g, '&lt;') + '</textarea>';
            html += '</div></details>';
            return html;
        },

        copyLogStats: function() {
            var ta = document.getElementById('logStatsText');
            if (!ta) return;
            navigator.clipboard.writeText(ta.value).then(function() { App._toast('统计表已复制', 'ok'); })
                .catch(function() { ta.style.display = 'block'; ta.select(); document.execCommand('copy'); ta.style.display = 'none'; App._toast('统计表已复制', 'ok'); });
        },

        copyErrorLogs: function() {
            var errs = Store.getLogs().filter(function(l) { return l.level === 'error'; });
            if (errs.length === 0) { this._toast('没有错误日志', 'ok'); return; }
            var text = '【错误日志】共 ' + errs.length + ' 条\n' + errs.map(function(l) {
                return new Date(l.ts).toLocaleString('zh-CN', { hour12: false }) + ' [' + (l.boxId || '-') + '] ' + (l.action || '') + ' ' + (l.detail || '');
            }).join('\n');
            navigator.clipboard.writeText(text).then(function() { App._toast('已复制 ' + errs.length + ' 条错误日志', 'ok'); })
                .catch(function() { App._toast('复制失败', 'err'); });
        },

        _setLogLevelFilter: function(level) {
            this._logLevelFilter = level;
            this._logPage = 1;
            this._renderLogTab();
        },

        _setLogPage: function(p) {
            this._logPage = p;
            this._renderLogTab();
        },

        _renderLogTab: function() {
            var self = this;
            var content = document.getElementById('logContent');
            var footer = document.getElementById('panelFooter');
            var allLogs = Store.getLogs();
            var logs = this._getFilteredLogs(); // 已倒序（最新在前）
            var html = '';

            var errorCount = allLogs.filter(function(l) { return l.level === 'error'; }).length;
            var warnCount = allLogs.filter(function(l) { return l.level === 'warn'; }).length;
            var infoCount = allLogs.filter(function(l) { return l.level === 'info'; }).length;

            // 统计分析（可折叠）
            html += this._renderLogStats(allLogs);

            // 级别筛选按钮
            var levels = [['all', '全部', allLogs.length], ['info', '✅ info', infoCount], ['warn', '⚠️ warn', warnCount], ['error', '❌ error', errorCount]];
            html += '<div style="display:flex;gap:4px;margin-bottom:6px;flex-wrap:wrap;">';
            levels.forEach(function(it) {
                var active = self._logLevelFilter === it[0];
                var c = it[0] === 'error' ? '#f44336' : (it[0] === 'warn' ? '#ffc107' : (it[0] === 'info' ? '#28a745' : 'var(--text2)'));
                html += '<button class="btn ' + (active ? '' : 'ghost') + '" style="font-size:11px;padding:3px 10px;color:' + (active ? '' : c) + ';" onclick="App._setLogLevelFilter(\'' + it[0] + '\')">' + it[1] + ' (' + it[2] + ')</button>';
            });
            html += '</div>';

            if (logs.length === 0) {
                html += '<div style="text-align:center;padding:40px 0;color:var(--text2);">' + (allLogs.length === 0 ? '暂无日志记录' : '该级别暂无日志') + '</div>';
            } else {
                // 分页
                var pageSize = this._LOG_PAGE_SIZE;
                var totalPages = Math.ceil(logs.length / pageSize);
                if (this._logPage > totalPages) this._logPage = totalPages;
                if (this._logPage < 1) this._logPage = 1;
                var page = this._logPage;
                var start = (page - 1) * pageSize;
                var pageLogs = logs.slice(start, start + pageSize);

                html += '<div style="margin-bottom:6px;font-size:12px;color:var(--text2);">第 ' + page + ' / ' + totalPages + ' 页 · 本页 ' + pageLogs.length + ' 条 · 筛选后共 ' + logs.length + ' 条</div>';

                pageLogs.forEach(function(l) {
                    var time = new Date(l.ts).toLocaleTimeString('zh-CN', { hour12: false });
                    var ms = new Date(l.ts).getMilliseconds();
                    var levelColor = l.level === 'error' ? '#f44336' : (l.level === 'warn' ? '#ffc107' : '#28a745');
                    var levelIcon = l.level === 'error' ? '❌' : (l.level === 'warn' ? '⚠️' : '✅');
                    html += '<div style="padding:4px 0;border-bottom:1px solid var(--border);font-size:11px;font-family:monospace;line-height:1.6;">' +
                        '<span style="color:var(--text2);">' + time + '.' + String(ms).padStart(3,'0') + '</span> ' +
                        '<span style="color:' + levelColor + ';">' + levelIcon + ' [' + l.level + ']</span> ' +
                        (l.boxId ? '<span style="color:#5599ff;">[' + esc(l.boxId) + ']</span> ' : '') +
                        '<span style="color:#aaa;">' + esc(l.action) + '</span> ' +
                        '<span style="color:var(--text);">' + esc(l.detail || '') + '</span>' +
                    '</div>';
                });

                // 翻页控件
                html += '<div style="display:flex;justify-content:center;align-items:center;gap:8px;margin-top:10px;font-size:12px;">' +
                    '<button class="btn ghost" style="font-size:11px;padding:3px 12px;" ' + (page <= 1 ? 'disabled' : '') + ' onclick="App._setLogPage(' + (page - 1) + ')">‹ 上一页</button>' +
                    '<span style="color:var(--text2);">' + page + ' / ' + totalPages + '</span>' +
                    '<button class="btn ghost" style="font-size:11px;padding:3px 12px;" ' + (page >= totalPages ? 'disabled' : '') + ' onclick="App._setLogPage(' + (page + 1) + ')">下一页 ›</button>' +
                    '<button class="btn ghost" style="font-size:11px;padding:3px 12px;" ' + (page >= totalPages ? 'disabled' : '') + ' onclick="App._setLogPage(1)">« 首页(最新)</button>' +
                    '<button class="btn ghost" style="font-size:11px;padding:3px 12px;" ' + (page <= 1 ? 'disabled' : '') + ' onclick="App._setLogPage(' + totalPages + ')">末页(最旧) »</button>' +
                '</div>';
            }
            content.innerHTML = html;
            footer.innerHTML = '<button class="btn ghost" style="font-size:11px;padding:4px 10px;" onclick="App.copyLogs()">📋 复制日志</button>' +
                '<button class="btn ghost" style="font-size:11px;padding:4px 10px;" onclick="App.copyLogStats()">📊 复制统计表</button>' +
                '<button class="btn ghost" style="font-size:11px;padding:4px 10px;" onclick="App.copyErrorLogs()">❌ 复制全部错误日志</button>' +
                '<button class="btn ghost" style="font-size:11px;padding:4px 10px;" onclick="App.clearLogs()">清空日志</button>';
        },

        _renderChatTab: function() {
            var self = this;
            var content = document.getElementById('logContent');
            var footer = document.getElementById('panelFooter');
            var html = '';

            if (this.chatBoxes.length === 0) {
                html += '<div style="text-align:center;padding:40px 0;color:var(--text2);">暂无对话框</div>';
            } else {
                this.chatBoxes.forEach(function(chat) {
                    var msgs = Store.getMessages(chat.id);
                    var modelName = chat.modelId ? (Models.get(chat.modelId) ? Models.get(chat.modelId).name : chat.modelId) : '未选择模型';
                    html += '<div style="margin-bottom:12px;border:1px solid var(--border);border-radius:6px;overflow:hidden;">' +
                        '<div style="padding:6px 10px;background:var(--border);font-size:12px;display:flex;align-items:center;justify-content:space-between;">' +
                            '<span><span style="color:#5599ff;">[' + esc(chat.id) + ']</span> ' + esc(modelName) + ' · ' + msgs.length + ' 条消息</span>' +
                            '<button class="btn ghost" style="font-size:10px;padding:2px 8px;" data-copy-id="' + esc(chat.id) + '">📋</button>' +
                        '</div>';
                    if (msgs.length === 0) {
                        html += '<div style="padding:8px 10px;font-size:11px;color:var(--text2);">（空）</div>';
                    } else {
                        msgs.forEach(function(m) {
                            var role = m.role === 'user' ? '🧑' : (m.role === 'error' ? '❌' : '🤖');
                            var preview = (m.content || '').substring(0, 120);
                            if ((m.content || '').length > 120) preview += '...';
                            html += '<div style="padding:4px 10px;border-bottom:1px solid var(--border);font-size:11px;line-height:1.5;">' +
                                role + ' <span style="color:var(--text2);">' + esc(preview) + '</span>' +
                            '</div>';
                        });
                    }
                    html += '</div>';
                });
            }
            content.innerHTML = html;
            // 【XSS】复制按钮已改为 data-copy-id 属性 + 容器事件委托（替代拼接 onclick 内联串）
            if (!content._chatCopyDelegated) {
                content._chatCopyDelegated = true;
                content.addEventListener('click', function(e) {
                    var btn = e.target.closest ? e.target.closest('[data-copy-id]') : null;
                    if (btn) App.copyChat(btn.getAttribute('data-copy-id'));
                });
            }
            footer.innerHTML = '<button class="btn ghost" style="font-size:11px;padding:4px 10px;" onclick="App.copyAllChats()">📋 复制全部对话</button>';
        },

        clearLogs: function() {
            var self = this;
            var doClear = function() {
                Store.data.logs = [];
                // 同步清空所有对话消息（与日志一并清除）
                try {
                    (self.chatBoxes || Store.data.chatBoxes || []).forEach(function(chat) {
                        Store.clearMessages(chat.id);
                        var box = document.getElementById(chat.id);
                        var body = box && box.querySelector('.chatbox-body');
                        if (body) body.innerHTML = '';
                    });
                } catch (e) {}
                Store._saveLocal();
                self._renderLogTab();
            };
            if (typeof ConfirmDialog !== 'undefined' && ConfirmDialog.confirm) {
                ConfirmDialog.confirm({
                    title: '清空日志和对话',
                    message: '确定清空日志和全部对话消息吗？',
                    okText: '清空', danger: true
                }).then(function(ok) { if (ok) doClear(); });
            } else if (typeof _dlgConfirm === 'function') {
                _dlgConfirm('确定清空日志和全部对话消息吗？').then(function(ok) { if (ok) doClear(); });
            } else {
                doClear();
            }
        },

        // ===== 健康守护 =====
        showHealthSettings: function() {
            var overlay = document.getElementById('settingsOverlay');
                if (!overlay) return;
                overlay.classList.add('show');
            this.switchSettingsTab('health');
            this.loadHealthConfig();
            this._startHealthLiveTimer();
        },

        loadHealthConfig: function() {
            var self = this;
            if (typeof HealthGuard === 'undefined') return;
            var cfg = HealthGuard._config;
            var interval = document.getElementById('health-interval');
            var graceMinutes = document.getElementById('health-grace-minutes');
            var lockMinutes = document.getElementById('health-lock-minutes');
            if (interval) interval.value = Math.min(60, Math.max(30, cfg.intervalMinutes || 30));
            if (graceMinutes) graceMinutes.value = cfg.graceMinutes || 10;
            if (lockMinutes) lockMinutes.value = cfg.forceLockMinutes || 10;
            var voiceCb = document.getElementById('health-voice-enabled');
            if (voiceCb) voiceCb.checked = cfg.voiceEnabled !== false;
            self._updateHealthSliderLabels();
            self._updateHealthStatusDisplay();
        },

        saveHealthConfig: function() {
            var self = this;
            var config = {
                intervalMinutes: Math.min(60, Math.max(30, parseInt(document.getElementById('health-interval').value))),
                graceMinutes: parseInt(document.getElementById('health-grace-minutes').value),
                forceLockMinutes: parseInt(document.getElementById('health-lock-minutes').value),
                voiceEnabled: (document.getElementById('health-voice-enabled') || {}).checked !== false
            };
            if (typeof HealthGuard !== 'undefined') {
                HealthGuard.saveConfig(config, function(ok) {
                    if (ok) {
                        App._toast('✅ 健康配置已保存', 'ok');
                        App._updateHealthStatusDisplay();
                    } else {
                        App._toast('❌ 保存失败', 'err');
                    }
                });
            }
        },

        _healthVoicePreview: function() {
            if (typeof HealthGuard !== 'undefined') HealthGuard._speak('reminder');
        },
        // 试听按钮入口（与 _healthVoicePreview 同义）
        testHealthVoice: function() {
            if (typeof HealthGuard !== 'undefined') HealthGuard._speak('reminder');
        },

        _updateHealthSliderLabels: function() {
            var iv = parseInt(document.getElementById('health-interval').value);
            var gm = parseInt((document.getElementById('health-grace-minutes') || {}).value || 10);
            var lm = parseInt(document.getElementById('health-lock-minutes').value);
            var ivLabel = document.getElementById('health-interval-value');
            var gmLabel = document.getElementById('health-grace-minutes-value');
            var lmLabel = document.getElementById('health-lock-minutes-value');
            if (ivLabel) ivLabel.textContent = iv + ' 分钟';
            if (gmLabel) gmLabel.textContent = gm + ' 分钟';
            if (lmLabel) lmLabel.textContent = lm + ' 分钟';
            var tipI = document.getElementById('health-tip-interval');
            var tipG = document.getElementById('health-tip-grace');
            var tipM = document.getElementById('health-tip-minutes');
            if (tipI) tipI.textContent = iv;
            if (tipG) tipG.textContent = gm;
            if (tipM) tipM.textContent = lm;
        },

        _updateHealthStatusDisplay: function() {
            var detail = document.getElementById('healthStatusDetail');
            if (typeof HealthGuard === 'undefined') return;
            var statusText = document.getElementById('healthStatusText');
            var statusIcon = document.getElementById('healthStatusIcon');
            var workEl = document.getElementById('healthWorkTime');
            var nextEl = document.getElementById('healthNextRest');
            var barEl = document.getElementById('healthProgressBar');
            var cfg = HealthGuard._config || {};

            function fmt(sec) {
                sec = Math.max(0, Math.floor(sec));
                var h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
                var mm = (m < 10 && h > 0 ? '0' : '') + m;
                var ss = (s < 10 ? '0' : '') + s;
                return h > 0 ? h + ':' + mm + ':' + ss : m + ':' + ss;
            }

            if (typeof HealthGuard.getStatus === 'function' && detail) {
                detail.textContent = HealthGuard.getStatus();
            }

            if (HealthGuard._isLocked) {
                if (statusText) statusText.textContent = '强制休息中';
                if (statusIcon) statusIcon.textContent = '🧘';
                if (workEl) workEl.textContent = fmt(HealthGuard._lockRemainSeconds || 0);
                if (nextEl) { nextEl.textContent = fmt(HealthGuard._lockRemainSeconds || 0); nextEl.style.color = '#90caf9'; }
                if (barEl) { barEl.max = 100; barEl.value = HealthGuard._lockTotalSeconds ? Math.min(100, 100 - (HealthGuard._lockRemainSeconds || 0) / HealthGuard._lockTotalSeconds * 100) : 0; }
            } else {
                if (statusText) statusText.textContent = '守护运行中';
                if (statusIcon) statusIcon.textContent = HealthGuard._isUserActive() ? '💚' : '⏸️';
                var intervalSec = (cfg.intervalMinutes || 30) * 60;
                var workSec = HealthGuard._activeWorkSeconds || 0;
                var remainSec = Math.max(0, intervalSec - workSec);
                if (workEl) workEl.textContent = fmt(workSec);
                if (nextEl) { nextEl.textContent = fmt(remainSec); nextEl.style.color = remainSec <= 300 ? 'var(--s-accent,#ff9800)' : 'var(--s-accent,#4caf50)'; }
                if (barEl) { barEl.max = 100; barEl.value = Math.min(100, workSec / intervalSec * 100); }
            }
        },

        _healthLiveTimer: null,
        _startHealthLiveTimer: function() {
            var self = this;
            if (self._healthLiveTimer) return; // 已启动
            self._healthLiveTimer = setInterval(function() {
                // 面板可见才刷新，避免空转；面板关闭时自动停表
                var stats = document.getElementById('healthLiveStats');
                if (!stats) { clearInterval(self._healthLiveTimer); self._healthLiveTimer = null; return; }
                if (stats.offsetParent === null) return; // 面板隐藏（display:none）时不刷新
                self._updateHealthStatusDisplay();
            }, 1000);
        },

        _testHealthReminder: function() {
            if (typeof HealthGuard === 'undefined') {
                this._toast('HealthGuard 未加载', 'err');
                return;
            }
            var result = document.getElementById('healthTestResult');
            if (result) result.innerHTML = '<div style="color:#ffc107;font-size:12px;">✨ 测试弹出中...</div>';
            HealthGuard._showRestModal(false);
            if (result) result.innerHTML = '<div style="color:#28a745;font-size:12px;">✅ 弹出已显示，检查体操动画</div>';
        },
});
;

/* ==== panel-copy.js ==== */
// ========== panel-copy.js - 一键复制/导出对话与日志 ==========
// 拆分自 app-panels.js（原 297~493 行），Object.assign(App,{...}) 注册
Object.assign(App, {
        // ===== 一键复制工具函数 =====
        _copyToClipboard: function(text, label) {
            // 优先用 execCommand('copy')，HTTP 环境下 navigator.clipboard 会挂起
            var ta = document.createElement('textarea');
            ta.value = text;
            ta.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;opacity:0;';
            document.body.appendChild(ta);
            ta.focus();
            ta.select();
            var ok = false;
            try { ok = document.execCommand('copy'); } catch(e) {}
            document.body.removeChild(ta);
            if (ok) {
                this._toast('✅ ' + label + '已复制到剪贴板', 'ok');
                return;
            }
            // execCommand 失败才尝试 clipboard API（加 2 秒超时保护）
            if (navigator.clipboard && navigator.clipboard.writeText) {
                var self = this;
                var done = false;
                var timer = setTimeout(function() {
                    if (!done) { done = true; self._toast('❌ 复制超时', 'err'); }
                }, 2000);
                navigator.clipboard.writeText(text).then(function() {
                    if (!done) { done = true; clearTimeout(timer); self._toast('✅ ' + label + '已复制到剪贴板', 'ok'); }
                }).catch(function() {
                    if (!done) { done = true; clearTimeout(timer); self._toast('❌ 复制失败', 'err'); }
                });
            } else {
                this._toast('❌ 复制失败', 'err');
            }
        },
        _toast: function(msg, type) {
            var el = document.createElement('div');
            el.textContent = msg;
            var bg = type === 'ok' ? '#28a745' : type === 'err' ? '#f44336' : '#3b82f6';
            el.style.cssText =
                'padding:8px 20px;border-radius:6px;font-size:13px;font-weight:bold;' +
                'background:' + bg + ';color:#fff;box-shadow:0 4px 12px rgba(0,0,0,.3);';
            // 使用全局 ToastStack（左下角堆叠排列）
            if (window.ToastStack) {
                window.ToastStack.show(el, 2000);
            } else {
                el.style.cssText += 'position:fixed;bottom:16px;left:16px;z-index:99999;transition:opacity .3s;';
                document.body.appendChild(el);
                setTimeout(function() { el.style.opacity = '0'; }, 1500);
                setTimeout(function() { if(el.parentNode) el.parentNode.removeChild(el); }, 1800);
            }
        },

        // ===== 复制日志 =====
        copyLogs: function() {
            var logs = Store.getLogs();
            if (logs.length === 0) { this._toast('暂无日志', 'err'); return; }
            var text = logs.map(function(l) {
                var d = new Date(l.ts);
                return d.toLocaleString('zh-CN', { hour12: false }) + ' | ' + l.level + ' | ' + l.boxId + ' | ' + l.action + ' | ' + l.detail;
            }).join('\n');
            this._copyToClipboard(text, '日志(' + logs.length + '条) ');
            Store.addLog('info', '', 'copy', '复制日志 ' + logs.length + ' 条');
        },

        // ===== 格式化消息列表用于导出（连续工具调用折叠为一个块） =====
        _formatMsgsForExport: function(msgs) {
            var text = '';
            var toolGroup = [];  // 收集连续的工具调用

            function flushToolGroup() {
                if (toolGroup.length === 0) return;
                var firstTs = new Date(toolGroup[0].ts || Date.now()).toLocaleTimeString('zh-CN', { hour12: false });
                text += '[' + firstTs + '] 🔧 工具调用 (' + toolGroup.length + '次):\n';
                toolGroup.forEach(function(m) {
                    text += '  ' + (m.content || '') + '\n';
                });
                text += '\n';
                toolGroup = [];
            }

            msgs.forEach(function(m) {
                var isTool = (m.type === 'tool' || m.type === 'tool_call' || m.role === 'tool_call');
                if (isTool) {
                    toolGroup.push(m);
                } else {
                    flushToolGroup();
                    var role = m.role === 'user' ? '🧑 用户' : (m.role === 'error' ? '❌ 错误' : '🤖 AI');
                    text += '[' + new Date(m.ts || Date.now()).toLocaleTimeString('zh-CN', { hour12: false }) + '] ' + role + ':\n' + (m.content || '') + '\n\n';
                }
            });
            flushToolGroup();
            return text;
        },

        // ===== 复制全部（对话+日志 一键完整调试报告） =====
        copyAll: function() {
            var self = this;
            var logs = Store.getLogs();
            var totalMsgs = 0;

            var text = '╔══════════════════════════════════════════╗\n';
            text += '║  朱峰智能体无限 - 完整调试报告          ║\n';
            text += '╚══════════════════════════════════════════╝\n';
            text += '导出时间: ' + new Date().toLocaleString('zh-CN', { hour12: false }) + '\n';
            text += '对话框数: ' + this.chatBoxes.length + '\n';
            text += '日志条数: ' + logs.length + '\n';
            text += '════════════════════════════════════════════\n\n';

            // ---- 第一部分：全部对话 ----
            text += '【一】对话记录\n';
            text += '────────────────────────────────────────────\n\n';
            if (this.chatBoxes.length === 0) {
                text += '（暂无对话框）\n\n';
            } else {
                this.chatBoxes.forEach(function(chat) {
                    var msgs = Store.getMessages(chat.id);
                    totalMsgs += msgs.length;
                    var modelName = chat.modelId ? (Models.get(chat.modelId) ? Models.get(chat.modelId).name : chat.modelId) : '未选择模型';
                    text += '── 对话框: ' + chat.id + ' | 模型: ' + modelName + ' | 消息数: ' + msgs.length + ' ──\n\n';
                    if (msgs.length === 0) {
                        text += '（空）\n\n';
                    } else {
                        text += self._formatMsgsForExport(msgs);
                    }
                });
            }

            // ---- 第二部分：全部日志 ----
            text += '════════════════════════════════════════════\n';
            text += '【二】运行日志\n';
            text += '────────────────────────────────────────────\n\n';
            if (logs.length === 0) {
                text += '（暂无日志）\n';
            } else {
                logs.forEach(function(l) {
                    var d = new Date(l.ts);
                    text += d.toLocaleString('zh-CN', { hour12: false }) + ' | ' + l.level + ' | ' + (l.boxId || '-') + ' | ' + l.action + ' | ' + (l.detail || '') + '\n';
                });
            }

            text += '\n════════════════════════════════════════════\n';
            text += '报告结束 · 对话' + totalMsgs + '条 · 日志' + logs.length + '条\n';

            this._copyToClipboard(text, '完整报告(对话' + totalMsgs + '+日志' + logs.length + '条) ');
            Store.addLog('info', '', 'copy', '复制全部: 对话' + totalMsgs + '条 + 日志' + logs.length + '条');
        },

        // ===== 复制单个对话框对话 =====
        copyChat: function(chatId) {
            var chat = this.chatBoxes.find(function(c) { return c.id === chatId; });
            if (!chat) return;
            var msgs = Store.getMessages(chatId);
            if (msgs.length === 0) { this._toast('暂无对话内容', 'err'); return; }
            var modelName = chat.modelId ? (Models.get(chat.modelId) ? Models.get(chat.modelId).name : chat.modelId) : '未选择模型';
            var text = '=== 朱峰智能体无限 - 对话记录 ===\n';
            text += '对话框ID: ' + chatId + '\n';
            text += '模型: ' + modelName + '\n';
            text += '时间: ' + new Date().toLocaleString('zh-CN') + '\n';
            text += '消息数: ' + msgs.length + '\n';
            text += '=========================================\n\n';
            text += this._formatMsgsForExport(msgs);
            this._copyToClipboard(text, '对话(' + msgs.length + '条) ');
            Store.addLog('info', chatId, 'copy', '复制对话 ' + msgs.length + ' 条');
        },

        // ===== 复制全部对话 =====
        copyAllChats: function() {
            var self = this;
            if (this.chatBoxes.length === 0) { this._toast('暂无对话框', 'err'); return; }
            var text = '=== 朱峰智能体无限 - 全部对话记录 ===\n';
            text += '时间: ' + new Date().toLocaleString('zh-CN') + '\n';
            text += '对话框数: ' + this.chatBoxes.length + '\n';
            text += '=========================================\n\n';
            this.chatBoxes.forEach(function(chat) {
                var msgs = Store.getMessages(chat.id);
                var modelName = chat.modelId ? (Models.get(chat.modelId) ? Models.get(chat.modelId).name : chat.modelId) : '未选择模型';
                text += '--- 对话框: ' + chat.id + ' | 模型: ' + modelName + ' | 消息数: ' + msgs.length + ' ---\n\n';
                text += self._formatMsgsForExport(msgs);
                text += '\n';
            });
            this._copyToClipboard(text, '全部对话(' + this.chatBoxes.length + '框) ');
            Store.addLog('info', '', 'copy', '复制全部对话 ' + this.chatBoxes.length + ' 框');
        },

        renderImageModelSelect: function() {
            var select = document.getElementById('image-model-select');
            if (!select || typeof Models === 'undefined') return;
            var selected = UserSettings.get('zf3d_image_model') || '';
            var list = (Models.list || []).filter(function(m) { return m.imageGen; });
            select.innerHTML = '<option value="">默认 pollinations（免费，不自动切换）</option>' + list.map(function(m) {
                var value = m.modelId || m.id || '';
                return '<option value="' + String(value).replace(/"/g, '&quot;') + '">' + String(m.name || value).replace(/[<>&]/g, function(c) { return ({'<':'&lt;','>':'&gt;','&':'&amp;'})[c]; }) + '</option>';
            }).join('');
            select.value = selected;
            select.onchange = function() { UserSettings.set('zf3d_image_model', this.value || ''); };
            // 渲染渠道状态卡片
            this.renderImageChannels();
        },
});
;

/* ==== panel-image-channels.js ==== */
// ========== panel-image-channels.js - 生图渠道管理 ==========
// 拆分自 app-panels.js（原 494~661 行），Object.assign(App,{...}) 注册
// 【XSS】局部转义（ZFMD.escapeHtml 优先，未加载时本地兜底），覆盖 &<>"'
function esc(s) {
    if (typeof window !== 'undefined' && window.ZFMD && ZFMD.escapeHtml) return ZFMD.escapeHtml(s);
    return String(s == null ? '' : s).replace(/[&<>"']/g, function(c) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
}
Object.assign(App, {
        // ===== 渲染生图渠道状态列表（官网直达 + 免费积分入口）=====
        renderImageChannels: function() {
            var panel = document.getElementById('image-channels-panel');
            if (!panel) return;
            panel.innerHTML = '<div style="font-size:12px;color:var(--text2);">加载渠道状态中…</div>';
            var self = this;
            fetch('/api/image-gen', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ action: 'status' }) })
                .then(function(res) { return res.json(); })
                .then(function(raw) {
                    var data = raw && raw.data ? raw.data : raw;
                    if (!data || !data.channels || !data.channels.length) {
                        panel.innerHTML = '<div style="font-size:12px;color:var(--text2);">未获取到渠道状态。</div>';
                        return;
                    }
                    var html = '';
                    data.channels.forEach(function(ch) {
                        html += self._channelCardHtml(ch);
                    });
                    panel.innerHTML = html + '<div style="font-size:11px;color:var(--text2);margin-top:2px;">' +
                        '今日共生成 ' + (data.total_today || 0) + ' 张 · ' + esc(data.hint || '') + '</div>';
                    panel.querySelectorAll('.ch-refresh').forEach(function(b) {
                        b.onclick = function() { self.renderImageChannels(); };
                    });
                })
                .catch(function() {
                    panel.innerHTML = '<div style="font-size:12px;color:#e06c75;">渠道状态加载失败（后端未启动 image-gen 路由？）</div>';
                });
        },

        _channelCardHtml: function(ch) {
            // 【安全】渠道 id 白名单校验：仅允许字母/数字/下划线/连字符（≤64 位）。
            // 不合法则跳过渲染密钥输入行与保存/清除按钮（id 会拼进选择器与 onclick，不可信输入直接不放行）
            var idOk = /^[A-Za-z0-9_-]{1,64}$/.test(String(ch.id || ''));
            // 匹配 Models.list 拿官方URL
            var officialUrl = '';
            if (typeof Models !== 'undefined') {
                var m = (Models.list || []).filter(function(x) { return x.imageGen && (x.modelId === ch.id || x.modelId === ch.model); })[0];
                if (m && m.officialUrl) officialUrl = m.officialUrl;
            }
            // 【P2 链接安全·2026-11-23】officialUrl 进 href 前强制 ^https?:// 白名单（对齐 panel-models），不合规置 '#'
            if (officialUrl && !/^https?:\/\//i.test(String(officialUrl).trim())) officialUrl = '#';
            // 状态徽标
            var badge, badgeColor;
            if (ch.exhausted_today) { badge = '今日额度已耗尽'; badgeColor = '#e06c75'; }
            else if (ch.cooldown_left > 0) { badge = '冷却中 ' + Math.ceil(ch.cooldown_left / 60) + ' 分钟'; badgeColor = '#e5c07b'; }
            else if (!ch.ready) { badge = '缺 Key 未启用'; badgeColor = '#7f8c8d'; }
            else if (ch.daily_free) { badge = '每日免费额度'; badgeColor = '#61afef'; }
            else { badge = '可用'; badgeColor = '#98c379'; }
            var usage = ch.daily_free ? ('今日已用 ' + (ch.used_today || 0) + ' 次') : (ch.ready ? '免费无 Key' : '需 API Key');
            // 该渠道是否需要填 Key（pollinations 免费渠道无需）
            var needKey = (String(ch.provider || '') !== 'pollinations');
            var freeBtn = '';
            if (ch.provider === 'zhipu') freeBtn = '<a class="btn ghost" href="https://open.bigmodel.cn/usercenter/apikeys" target="_blank" rel="noopener noreferrer" style="font-size:11px;">🎁 领免费积分</a>';
            else if (ch.provider === 'siliconflow') freeBtn = '<a class="btn ghost" href="https://siliconflow.cn/pricing" target="_blank" rel="noopener noreferrer" style="font-size:11px;">🎁 领免费额度</a>';
            else if (ch.provider === 'miaomio') freeBtn = '<a class="btn ghost" href="https://miaomio.net/" target="_blank" rel="noopener noreferrer" style="font-size:11px;">🎁 官网领积分</a>';
            // Key 输入行（复用文字模型的 mi-keyrow 防自动填充结构，左侧密匙文字提示；id 未过白名单时不渲染）
            var keyRow = '';
            if (needKey && idOk) {
                var ph = ch.ready ? '已填密钥（留空保持不变）' : '输入API密钥';
                keyRow = '<div class="mi-keyrow" style="margin-top:8px;width:100%;">' +
                    '<span class="mi-key-label">密匙</span>' +
                    '<form onsubmit="return false" style="display:flex;flex:1 1 auto;min-width:0;align-items:center;">' +
                        '<input type="text" name="username" autocomplete="username" aria-label="Username" tabindex="-1" style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0">' +
                        '<input type="password" data-imgkey-input="' + esc(ch.id) + '" placeholder="' + ph + '" autocomplete="new-password" name="imgapikey_' + Math.random().toString(36).slice(2,9) + '" readonly onfocus="this.removeAttribute(\'readonly\');this.value=\'\';" style="width:100%;box-sizing:border-box;font-size:12px;padding:5px 8px;border:1px solid var(--border);border-radius:6px;background:var(--bg);color:var(--text);outline:none;" />' +
                    '</form>' +
                '</div>';
            }
            return '<div style="display:flex;align-items:center;gap:10px;padding:8px 10px;border:1px solid var(--border);border-radius:8px;background:var(--bg2);flex-wrap:wrap;">' +
                '<span style="width:10px;height:10px;border-radius:50%;background:' + badgeColor + ';flex-shrink:0;" title="' + badge + '"></span>' +
                '<div style="flex:1;min-width:150px;">' +
                    '<div style="font-size:13px;font-weight:600;color:var(--text);">' + esc(ch.name || ch.id) + '</div>' +
                    '<div style="font-size:11px;color:var(--text2);margin-top:2px;">' + badge + ' · ' + usage + '</div>' +
                    '<div style="font-size:11px;color:var(--text3);margin-top:2px;">' + esc(ch.model || '') + '</div>' +
                '</div>' +
                (officialUrl ? '<a class="btn ghost" href="' + esc(officialUrl) + '" target="_blank" rel="noopener noreferrer" style="font-size:11px;">直达官网</a>' : '') +
                freeBtn +
                keyRow +
                (needKey && idOk ? '<div class="mi-actions" style="width:100%;justify-content:flex-start;">' +
                    '<button class="btn ghost" onclick="App.saveImageChannelKey(&#39;' + ch.id + '&#39;)">保存</button>' +
                    '<button class="btn ghost" onclick="App.clearImageChannelKey(&#39;' + ch.id + '&#39;)">清除</button>' +
                    '</div>' +
                    '<div class="test-result" data-imgtest-result="' + esc(ch.id) + '"></div>' : '') +
                '</div>';
        },

        // ===== 保存生图渠道密钥（写入 private/image_gen_keys.json）=====
        saveImageChannelKey: function(id) {
            var container = document.getElementById('image-channels-panel') || document;
            var inp = container.querySelector('[data-imgkey-input="' + id + '"]');
            var result = container.querySelector('[data-imgtest-result="' + id + '"]');
            var setResult = function(html) { if (result) result.innerHTML = html; };
            if (!inp) return;
            var val = (inp.value || '').trim();
            var provider = id;  // 后端 set_key 支持按渠道 id 解析 provider
            if (!val) { setResult('<span class="err">✗ 请先输入 API 密钥再保存</span>'); return; }
            if (typeof Store !== 'undefined' && Store.addLog) Store.addLog('info', id, 'imgkey', '保存生图渠道密钥: ' + id);
            setResult('<span class="muted">保存中…</span>');
            var that = this;
            fetch('/api/image-gen', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'set_key', provider: provider, key: val })
            }).then(function(r) { return r.json(); }).then(function(res) {
                if (res && res.ok) {
                    setResult('<span class="ok">✓ 密钥已保存</span>');
                    that.renderImageChannels();
                    // 立即触发一次连通测试
                    setTimeout(function() { that.testImageChannel(id); }, 300);
                } else {
                    var msg = (res && res.data && res.data.error) ? res.data.error : '密钥保存失败';
                    setResult('<span class="err">✗ ' + esc(msg) + '</span>'); // 【XSS】服务端错误信息 esc 后再进 innerHTML
                }
            }).catch(function(e) {
                setResult('<span class="err">✗ 保存失败: ' + esc(e) + '</span>'); // 【XSS】异常信息 esc
            });
        },

        // ===== 清除生图渠道密钥 =====
        clearImageChannelKey: async function(id) {
            var container = document.getElementById('image-channels-panel') || document;
            var result = container.querySelector('[data-imgtest-result="' + id + '"]');
            var setResult = function(html) { if (result) result.innerHTML = html; };
            var ok = await ConfirmDialog.confirm({
                title: '清除生图密钥',
                message: '确定清除该生图渠道已保存的密钥吗？清除后必须重新填写并保存才能连接。',
                okText: '清除', danger: true
            });
            if (!ok) return;
            if (typeof Store !== 'undefined' && Store.addLog) Store.addLog('warn', id, 'imgkey', '清除生图渠道密钥: ' + id);
            var that = this;
            fetch('/api/image-gen', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'clear_key', provider: id })
            }).then(function(r) { return r.json(); }).then(function(res) {
                if (res && res.ok) {
                    setResult('<span class="ok">✓ 密钥已清除</span>');
                    that.renderImageChannels();
                } else {
                    var msg = (res && res.data && res.data.error) ? res.data.error : '清除失败';
                    setResult('<span class="err">✗ ' + esc(msg) + '</span>'); // 【XSS】服务端错误信息 esc 后再进 innerHTML
                }
            }).catch(function(e) {
                setResult('<span class="err">✗ 清除失败: ' + esc(e) + '</span>'); // 【XSS】异常信息 esc
            });
        },

        // ===== 测试生图渠道连通性（走一次真实生图）=====
        testImageChannel: function(id) {
            var container = document.getElementById('image-channels-panel') || document;
            var result = container.querySelector('[data-imgtest-result="' + id + '"]');
            var setResult = function(html) { if (result) result.innerHTML = html; };
            setResult('<span class="muted">连通测试中…（约需几秒）</span>');
            if (typeof Store !== 'undefined' && Store.addLog) Store.addLog('info', id, 'imgtest', '测试生图渠道: ' + id);
            var that = this;
            fetch('/api/image-gen', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'generate', channel: id, prompt: 'test', nolog: true })
            }).then(function(r) { return r.json(); }).then(function(res) {
                if (res && res.ok && (res.data && (res.data.url || res.data.image || res.data.b64))) {
                    setResult('<span class="ok">✓ 连通正常（已成功生成测试图）</span>');
                } else {
                    var msg = (res && res.data && res.data.error) ? res.data.error : '测试失败';
                    setResult('<span class="err">✗ 测试失败: ' + esc(msg) + '</span>'); // 【XSS】服务端错误信息 esc 后再进 innerHTML
                }
                that.renderImageChannels();
            }).catch(function(e) {
                setResult('<span class="err">✗ 测试失败: ' + esc(e) + '</span>'); // 【XSS】异常信息 esc
            });
        },
});
;

/* ==== panel-models.js ==== */
// ========== panel-models.js - 模型列表/添加/编辑/拖拽排序/连通测试 ==========
// 拆分自 app-panels.js（原 662~1342 行），Object.assign(App,{...}) 注册
Object.assign(App, {
        // ===== 渲染模型列表 =====
        renderModelList: function() {
            var listEl = document.getElementById('modelList');
            var self = this;
            if (!listEl) return;
            if (Models.list.length === 0) {
                listEl.innerHTML = '<div style="font-size:12px;color:var(--text2);padding:8px 0 12px 0;">尚未配置模型。添加一个模型后，右键画布即可选择它创建对话框。</div>' + self._renderAddModelForm();
                self._bindAddModelForm(listEl);
                return;
            }
            var html = '';
            var seen = {};
            Models.list.forEach(function(m) {
                if (m.imageGen) return; // 生图模型不放入聊天模型配置
                // 【v5.2.5】设置面板只显示本地模型：朱峰官方模型不可配置，不出现在此面板
                if (m.isOfficial || m.zfPinned || m.zfLine || m.zfManaged) return;
                if (seen[m.id]) return; // 防重复
                seen[m.id] = true;
                // 【P2 密钥安全】不再把明文 key 写入 DOM：value 恒为空，仅标记是否已保存（占位符提示）
                var hasKey = !!(m.key || m.apiKey);
                var visible = m.visible !== false;
                var re = m.reasoningEffort || 'medium';
                var esc = function(s) { return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); };

                html += '<div class="model-item" data-model-id="' + esc(m.id) + '" draggable="true">' +
                    // 第1行：名称输入框 + 操作按钮
                    '<div class="mi-head">' +
                        '<span class="mi-drag" title="拖拽调整顺序">⋮⋮</span>' +
                        '<input type="text" class="mi-name-input" data-name-input="' + esc(m.id) + '" value="' + esc(m.name) + '" title="' + esc(m.name) + '" />' +
                        '<button class="mi-toggle' + (visible ? ' on' : '') + '" data-toggle="visible" data-id="' + esc(m.id) + '" title="在画布右键菜单中显示/隐藏此模型">' + (visible ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2.5 12s3.5-6.5 9.5-6.5 9.5 6.5 9.5 6.5-3.5 6.5-9.5 6.5S2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="3"/></svg>' : '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.9 5.2A9.8 9.8 0 0 1 12 5c6 0 9.5 7 9.5 7a17.6 17.6 0 0 1-3 3.9M6.1 6.8A16.8 16.8 0 0 0 2.5 12s3.5 7 9.5 7a9.5 9.5 0 0 0 5.4-1.7"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/><line x1="3" y1="3" x2="21" y2="21"/></svg>') + '</button>' +
                        '<button class="mi-default' + ((m.isDefault) ? ' on' : '') + '" data-default="' + esc(m.id) + '" title="' + ((m.isDefault) ? '当前是默认模型（点击取消）' : '设为此类型默认模型') + '">⭐</button>' +
                        '<button class="mi-copy" data-copy="' + esc(m.id) + '" title="复制为新通道（保留规则，清空 API Key）">⧉</button>' +
                        '<button class="mi-del" data-del="' + esc(m.id) + '" title="删除此模型">✕</button>' +
                    '</div>' +
                    // 第2行：模型ID（火山方舟可选模型下拉） + 思考强度
                    '<div class="mi-settings-row">' +
                        '<div class="mi-field"><span class="mi-field-label">模型ID</span>' +
                        '<select data-modelid-input="' + esc(m.id) + '">' +
                            (function() {
                                var PROVIDER_IDS = (typeof Models !== 'undefined' && Models.modelIdsFor) ? Models.modelIdsFor(m) : [];
                                var cur = m.modelId || '';
                                var opts = '';
                                if (cur && PROVIDER_IDS.indexOf(cur) < 0) {
                                    opts += '<option value="' + esc(cur) + '" selected>' + esc(cur) + ' (当前)</option>';
                                }
                                PROVIDER_IDS.forEach(function(mid) {
                                    opts += '<option value="' + esc(mid) + '"' + (mid === cur ? ' selected' : '') + '>' + esc(mid) + '</option>';
                                });
                                return opts;
                            })() +
                        '</select></div>' +
                        '<div class="mi-field"><span class="mi-field-label">思考强度</span>' +
                        '<select data-reasoning-input="' + esc(m.id) + '">' +
                            (function() {
                                // 档位优先取模型条目内部的 reasoningLevels（models.json 已合并），无图标
                                var list = (typeof ReasoningLevels !== 'undefined') ? ReasoningLevels.listFor(m.modelId, m) : [];
                                var cur2 = m.reasoningEffort || (list[0] && list[0].value) || '';
                                var o = '';
                                list.forEach(function(it) {
                                    o += '<option value="' + esc(it.value) + '"' + (it.value === cur2 ? ' selected' : '') + '>' + esc(it.label || it.value) + '</option>';
                                });
                                if (cur2 && !list.some(function(it){ return it.value === cur2; })) {
                                    o += '<option value="' + esc(cur2) + '" selected>' + esc(cur2) + ' (当前)</option>';
                                }
                                return o;
                            })() +
                        '</select>' +
                        '<span class="mi-re-stepwrap">' +
                        '<button type="button" class="mi-re-btn" data-re-lv-add="' + esc(m.id) + '" title="添加一个新的思考强度档位">＋</button>' +
                        '<button type="button" class="mi-re-btn" data-re-lv-del="' + esc(m.id) + '" title="删除当前选中的思考强度档位">−</button>' +
                        '</span></div>' +
                    '</div>' +
                    // 第3行：API 网址（可编辑）
                    '<div class="mi-settings-row">' +
                        '<div class="mi-field mi-field-grow"><span class="mi-field-label">API 网址</span>' +
                        '<input type="text" data-endpoint-input="' + esc(m.id) + '" value="' + esc(m.endpoint || '') + '" placeholder="https://..." /></div>' +
                    '</div>' +
                    // 第3.5行：协议格式（v5.1.3：自动识别 / OpenAI / Anthropic）
                    '<div class="mi-settings-row">' +
                        '<div class="mi-field"><span class="mi-field-label">协议格式</span>' +
                        '<select data-apiformat-select="' + esc(m.id) + '">' +
                        '<option value=""' + (!m.apiFormat ? ' selected' : '') + '>自动识别</option>' +
                        '<option value="openai"' + (m.apiFormat === 'openai' ? ' selected' : '') + '>OpenAI 格式</option>' +
                        '<option value="anthropic"' + (m.apiFormat === 'anthropic' ? ' selected' : '') + '>Anthropic 格式</option>' +
                        '</select></div>' +
                    '</div>' +
                    // 第4行：API 密钥输入（【P2 密钥安全】明文不回显进 DOM：value 恒为空，已保存时仅占位符提示；留空保存=不修改密钥）
                    '<div class="mi-keyrow">' +
                    (m.zfLine ?
                    '<span class="mi-key-label">令牌</span>' +
                    '<form onsubmit="return false" style="display:flex;gap:6px;flex:1 1 auto;min-width:0;align-items:center;"><input type="text" name="username" autocomplete="username" aria-label="Username" tabindex="-1" style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0"><input type="password" data-key-input="' + esc(m.id) + '" value="" placeholder="' + (hasKey ? '已保存(留空保持不变)' : '粘贴朱峰社区会员令牌（aitoken 页面获取）') + '" autocomplete="new-password" name="apikey_' + Math.random().toString(36).slice(2,9) + '" /></form>' +
                    '<button type="button" class="mi-eye" data-eye="' + esc(m.id) + '" title="显示/隐藏令牌">👁</button>' +
                    '<a class="btn ghost" href="https://www.zf3d.com/airecharge.asp" target="_blank" rel="noopener noreferrer" title="打开朱峰社区令牌页面">获取令牌</a>' +
                    '<a class="btn ghost" href="https://www.zf3d.com/airecharge.asp" target="_blank" rel="noopener noreferrer" title="充值积分">充值</a>'
                :
                    '<span class="mi-key-label">密匙</span>' +
                    '<form onsubmit="return false" style="display:flex;gap:6px;flex:1 1 auto;min-width:0;align-items:center;"><input type="text" name="username" autocomplete="username" aria-label="Username" tabindex="-1" style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0"><input type="password" data-key-input="' + esc(m.id) + '" value="" placeholder="' + (hasKey ? '已保存(留空保持不变)' : '输入API密钥') + '" autocomplete="new-password" name="apikey_' + Math.random().toString(36).slice(2,9) + '" /></form>' +
                        '<button type="button" class="mi-eye" data-eye="' + esc(m.id) + '" title="显示/隐藏密钥">👁</button>'
                    ) +
                    '</div>' +
                    // 第5行：操作按钮
                    '<div class="mi-actions">' +
                        '<button class="btn ghost" onclick="App.saveModelSettings(\'' + esc(m.id) + '\')">保存</button>' +
                        '<button class="btn ghost" onclick="App.testModel(\'' + esc(m.id) + '\')">测试</button>' +
                        '<button class="btn ghost" onclick="App.clearModelKey(\'' + esc(m.id) + '\')">清除</button>' +
                        // 【P2 链接安全·2026-11-23】officialUrl 进 href 前强制 ^https?:// 白名单
                        // （拦 javascript:/data: 等危险协议），不合规置 '#'；再用 esc 防属性逃逸。
                        (function() { var u = String(m.officialUrl || '').trim(); if (u && !/^https?:\/\//i.test(u)) u = '#'; return u ? '<a class="btn ghost" href="' + esc(u) + '" target="_blank" rel="noopener noreferrer" title="打开模型服务官网">官网</a>' : ''; })() +
                    '</div>' +
                    '<div class="test-result" data-test-result="' + esc(m.id) + '"></div>' +
                '</div>';
            });
            // 底部添加模型表单
            html += self._renderAddModelForm();
            listEl.innerHTML = html;
            // 绑定密钥眼睛切换（显示/隐藏明文）
            listEl.querySelectorAll('[data-eye]').forEach(function(eyeBtn) {
                eyeBtn.addEventListener('click', function() {
                    var input = listEl.querySelector('[data-key-input="' + this.getAttribute('data-eye') + '"]');
                    if (!input) return;
                    if (input.type === 'password') {
                        input.type = 'text';
                        this.textContent = '🙈';
                        this.title = '隐藏密钥';
                    } else {
                        input.type = 'password';
                        this.textContent = '👁';
                        this.title = '显示密钥';
                    }
                });
            });
            this._bindModelListEvents(listEl);
            this._bindAddModelForm(listEl);
        },

        // ===== 添加模型表单 HTML =====
        _renderAddModelForm: function() {
            var esc = function(s) { return String(s == null ? '' : s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); };
            return '<div class="model-item mi-add-form" style="border-style:dashed;">' +
                '<div class="mi-head"><div class="mi-name" style="font-size:13px;">＋ 添加新模型</div></div>' +
                '<div class="mi-settings-row">' +
                    '<div class="mi-field"><span class="mi-field-label">名称</span>' +
                    '<input type="text" id="cfg-name" placeholder="如：火山方舟" /></div>' +
                    '<div class="mi-field"><span class="mi-field-label">模型ID</span>' +
                    '<input type="text" id="cfg-modelid" placeholder="如：glm-5.3" /></div>' +
                '</div>' +
                '<div class="mi-settings-row">' +
                    '<div class="mi-field mi-field-grow"><span class="mi-field-label">API 网址</span>' +
                    '<input type="text" id="cfg-endpoint" placeholder="https://..." /></div>' +
                    '<div class="mi-field"><span class="mi-field-label">协议格式</span>' +
                    '<select id="cfg-apiformat">' +
                    '<option value="" selected>自动识别</option>' +
                    '<option value="openai">OpenAI 格式</option>' +
                    '<option value="anthropic">Anthropic 格式</option>' +
                    '</select></div>' +
                    '<div class="mi-field"><span class="mi-field-label">思考强度</span>' +
                    '<select id="cfg-reasoning">' +
                        (function() {
                            // 档位统一由 reasoning_levels.json 提供，无图标
                            var list = (typeof ReasoningLevels !== 'undefined') ? ReasoningLevels.listFor('') : [];
                            var o = '';
                            list.forEach(function(it, idx) {
                                o += '<option value="' + esc(it.value) + '"' + (idx === 0 ? ' selected' : '') + '>' + esc(it.label || it.value) + '</option>';
                            });
                            return o || '<option value="medium" selected>中</option>';
                        })() +
                    '</select>' +
                    '<span style="display:inline-flex;gap:4px;margin-left:4px;">' +
                    '<button type="button" class="mi-re-btn" data-re-lv-add-new title="添加一个新的思考强度档位">＋</button>' +
                    '<button type="button" class="mi-re-btn" data-re-lv-del-new title="删除当前选中的思考强度档位">−</button>' +
                    '</span></div>' +
                '</div>' +
                '<div class="mi-keyrow">' +
                    '<span class="mi-key-label">密匙</span>' +
                    '<form onsubmit="return false" style="display:flex;flex:1 1 auto;min-width:0;"><input type="text" name="username" autocomplete="username" aria-label="Username" tabindex="-1" style="position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0"><input type="password" id="cfg-key" placeholder="API 密钥" autocomplete="new-password" /></form>' +
                '</div>' +
                '<div class="mi-actions">' +
                    '<button class="btn ghost" id="cfg-test-btn" onclick="App.testModel()">🧪 测试连通</button>' +
                    '<button class="btn ghost" style="background:#2f81f7;color:#fff;" onclick="App.saveModel()">💾 保存模型</button>' +
                '</div>' +
                '<div class="test-result" id="testResult"></div>' +
            '</div>';
        },

        // ===== 绑定添加模型表单事件 =====
        _bindAddModelForm: function(listEl) {
            // Enter 键提交
            var inputs = listEl.querySelectorAll('#cfg-name, #cfg-endpoint, #cfg-modelid, #cfg-key');
            inputs.forEach(function(inp) {
                if (inp._zf3dEnterBound) return;
                inp._zf3dEnterBound = true;
                inp.addEventListener('keydown', function(e) {
                    if (e.key === 'Enter') { e.preventDefault(); App.saveModel(); }
                });
            });
        },

        // ===== 保存模型设置（名称 + 网址 + 模型ID + 思考强度 + 密钥，一键保存全部项目）=====
        saveModelSettings: async function(id) {
            var container = document.getElementById('modelList');
            var nameInput = container.querySelector('[data-name-input="' + id + '"]');
            var modelIdInput = container.querySelector('[data-modelid-input="' + id + '"]');
            var endpointInput = container.querySelector('[data-endpoint-input="' + id + '"]');
            var reasoningInput = container.querySelector('[data-reasoning-input="' + id + '"]');
            var keyInput = container.querySelector('[data-key-input="' + id + '"]');
            if (!modelIdInput || !reasoningInput) return;
            var newName = nameInput ? nameInput.value.trim() : '';
            var newModelId = modelIdInput.value.trim();
            var newEndpoint = endpointInput ? endpointInput.value.trim() : '';
            var newReasoning = reasoningInput.value;
            var tr = container.querySelector('[data-test-result="' + id + '"]');
            if (!newName) { this._toast('名称不能为空', 'err'); return; }
            if (!newModelId) { this._toast('模型ID不能为空', 'err'); return; }
            if (!newEndpoint) { this._toast('API 网址不能为空', 'err'); return; }
            var m = Models.get(id);
            if (!m) return;
            // 密钥：【P2 密钥安全】输入框不再回显已存明文 → 空值 = 不修改密钥（不提交 key 字段，保持已存值）；
            // 仅当用户输入新值时才覆盖。主动清除请用「清除」按钮（clearModelKey）。
            var newKey = keyInput ? keyInput.value.trim() : '';
            if (newKey) {
                // 清除可能残留的掩码文本（兼容旧版）
                newKey = newKey.replace(/sk-•+•?/g, '').trim();
            }
            if (newKey) {
                m.key = newKey;
                m.apiKey = newKey;
            }
            // newKey 为空：保持 m.key/m.apiKey 原值不动（不清空、不覆盖）
            m.name = newName;
            m.modelId = newModelId;
            m.endpoint = newEndpoint;
            m.baseUrl = newEndpoint;
            m.reasoningEffort = newReasoning;
            // 【v5.1.3】协议格式（自动识别 / openai / anthropic）
            var _afSel = container.querySelector('[data-apiformat-select="' + id + '"]');
            m.apiFormat = _afSel ? _afSel.value : '';
            var self = this;
            try {
                await Models.save();
            } catch (e) {
                if (tr) tr.innerHTML = '<span class="err">✗ 保存失败:' + (e && e.message ? e.message : e) + '</span>';
                Store.addLog('error', id, 'model-settings', '保存模型设置失败: ' + m.name + ' ' + (e && e.message ? e.message : e));
                return;
            }
            self._toast('✅ 模型设置已保存', 'ok');
            if (tr) tr.innerHTML = '<span class="ok">✓ 设置已保存（名称/网址/模型ID/思考强度/密钥）</span>';
            Store.addLog('info', id, 'model-settings', '更新模型设置: ' + m.name + ' | endpoint=' + newEndpoint + ' | modelId=' + newModelId + ' | reasoning=' + newReasoning);
            self.renderModelList();
            self.updateStatusModelText();
            self.refreshAllModelSelects();
        },

        _bindModelListEvents: function(list) {
            var self = this;
            if (list._eventsBound) return; // 防止重复绑定
            list._eventsBound = true;

            function clearMarks() {
                var marks = list.querySelectorAll('.insert-before, .insert-after');
                for (var i = 0; i < marks.length; i++) marks[i].classList.remove('insert-before', 'insert-after');
            }

            // 删除 + 开关按钮（事件委托，只更新按钮自身，不整列表重渲染）
            list.addEventListener('click', function(e) {
                var del = e.target.closest ? e.target.closest('.mi-del') : null;
                if (del) { App.removeModel(del.getAttribute('data-del')); return; }
                var copy = e.target.closest ? e.target.closest('.mi-copy') : null;
                if (copy) { App.cloneModel(copy.getAttribute('data-copy')); return; }
                var btn = e.target.closest ? e.target.closest('.mi-toggle') : null;
                if (!btn) return;
                var id = btn.getAttribute('data-id');
                var type = btn.getAttribute('data-toggle');
                var m = Models.get(id);
                if (!m) return;
                var on;
                if (type === 'visible') {
                    m.visible = (m.visible === false);
                    Models.setVisible(id, m.visible);
                    on = m.visible;
                } else { return; }
                btn.classList.toggle('on', on);
                btn.innerHTML = on ? '👁' : '🚫';
                try { Store.addLog('info', '', 'model', '「' + m.name + '」窗口可见 → ' + (on ? '开' : '关')); } catch(ex) {}
            });

            list.addEventListener('click', function(e) {
                var dbtn = e.target.closest ? e.target.closest('.mi-default') : null;
                if (!dbtn) return;
                var id = dbtn.getAttribute('data-default');
                Models.setDefaultForType(id).then(function(r) {
                    if (!r || !r.ok) { if (self._toast) self._toast((r && r.error) || '设置失败', 'err'); return; }
                    try {
                        var mm = Models.get(id);
                        Store.addLog('info', '', 'model', mm ? (r.isDefault ? '「' + mm.name + '」已设为' + (r.type === 'vision' ? '识图' : '语言') + '默认模型' : '「' + mm.name + '」已取消默认') : '默认已更新');
                    } catch(ex) {}
                    if (typeof self.renderModelList === 'function') self.renderModelList();
                    if (typeof self.updateStatusModelText === 'function') self.updateStatusModelText();
                });
            });

            list.addEventListener('click', function(e) {
                var b = e.target.closest ? e.target.closest('.mi-re-btn') : null;
                if (!b) return;
                e.preventDefault();
                // 添加表单的档位增删（⊕/⊖），编辑的是表单下拉自身选项
                var addLvAdd = b.getAttribute('data-re-lv-add-new');
                var addLvDel = b.getAttribute('data-re-lv-del-new');
                if (addLvAdd || addLvDel) {
                    var selNew = document.getElementById('cfg-reasoning');
                    if (!selNew) return;
                    // 从下拉选项读出当前档位列表
                    var opts = [];
                    for (var oi = 0; oi < selNew.options.length; oi++) {
                        opts.push({ value: selNew.options[oi].value, label: selNew.options[oi].textContent });
                    }
                    var selfN = self;
                    if (addLvDel) {
                        if (opts.length <= 1) { self._toast('至少保留一个思考强度档位', 'err'); return; }
                        var delIdx = selNew.selectedIndex;
                        if (delIdx < 0 || delIdx >= opts.length) return;
                        var removedOpt = opts.splice(delIdx, 1)[0];
                        var nextOpt = opts[delIdx] || opts[opts.length - 1];
                        _rebuildReasoningSel(selNew, opts, nextOpt.value);
                        self._toast('✓ 已删除档位 ' + (removedOpt.label || removedOpt.value), 'ok');
                        return;
                    }
                    _promptText('新增思考强度档位', '请输入档位 value（发给 API 的值，如 extreme）:').then(function (v) {
                        v = (v == null ? '' : String(v).trim());
                        if (!v) return;
                        if (opts.some(function (it) { return it.value === v; })) { selfN._toast('档位 value 已存在: ' + v, 'err'); return; }
                        return _promptText('新增思考强度档位', '请输入档位显示名（如 极强，留空则用 value）:', v).then(function (label) {
                            label = (label == null ? '' : String(label).trim()) || v;
                            opts.push({ value: v, label: label });
                            _rebuildReasoningSel(selNew, opts, v);
                            selfN._toast('✓ 已新增档位 ' + label + ' 并选中', 'ok');
                        });
                    }).catch(function () {});
                    return;
                }
            });

            // ===== 思考强度档位增删（⊕ 新增档位 / ⊖ 删除当前档位）=====
            function _promptText(title, message, value) {
                if (typeof ConfirmDialog !== 'undefined' && ConfirmDialog.prompt) {
                    return ConfirmDialog.prompt({ title: title, message: message, value: value || '' });
                }
                if (typeof _dlgPrompt === 'function') {
                    return _dlgPrompt(message, value || '');
                }
                return Promise.resolve(null);   /* 无弹窗组件时按取消处理，杜绝原生 prompt */
            }
            function _ensureLvList(m) {
                if (!Array.isArray(m.reasoningLevels) || !m.reasoningLevels.length) {
                    var base = (typeof ReasoningLevels !== 'undefined') ? ReasoningLevels.listFor(m.modelId, m) : [];
                    m.reasoningLevels = base.map(function (it) { return { value: it.value, label: it.label || it.value }; });
                }
                return m.reasoningLevels;
            }
            function _rebuildReasoningSel(sel, list, curVal) {
                if (!sel) return;
                var o = '';
                list.forEach(function (it) {
                    o += '<option value="' + String(it.value).replace(/"/g, '&quot;') + '"' + (it.value === curVal ? ' selected' : '') + '>' + String(it.label || it.value).replace(/</g, '&lt;') + '</option>';
                });
                if (curVal && !list.some(function (it) { return it.value === curVal; })) {
                    o += '<option value="' + String(curVal).replace(/"/g, '&quot;') + '" selected>' + String(curVal) + ' (当前)</option>';
                }
                sel.innerHTML = o;
            }
            list.addEventListener('click', function (e) {
                var addBtn = e.target.closest ? e.target.closest('[data-re-lv-add]') : null;
                var delBtn = e.target.closest ? e.target.closest('[data-re-lv-del]') : null;
                if (!addBtn && !delBtn) return;
                e.preventDefault();
                var id = (addBtn || delBtn).getAttribute(addBtn ? 'data-re-lv-add' : 'data-re-lv-del');
                var sel = list.querySelector('[data-reasoning-input="' + id + '"]');
                var m = Models.get(id);
                if (!m || !sel) return;
                var lvs = _ensureLvList(m);
                if (delBtn) {
                    if (lvs.length <= 1) { self._toast('至少保留一个思考强度档位', 'err'); return; }
                    var curVal = sel.value;
                    var idx = -1;
                    for (var i = 0; i < lvs.length; i++) { if (lvs[i].value === curVal) { idx = i; break; } }
                    if (idx < 0) { self._toast('当前值不在档位列表中，无法删除', 'err'); return; }
                    var removed = lvs.splice(idx, 1)[0];
                    var nextVal = (lvs[idx] || lvs[lvs.length - 1]).value;
                    m.reasoningEffort = nextVal;
                    _rebuildReasoningSel(sel, lvs, nextVal);
                    Models.save();
                    self._toast('✓ 已删除档位 ' + (removed.label || removed.value) + '，当前档位: ' + nextVal, 'ok');
                    Store.addLog('info', id, 'model-levels', '删除思考强度档位: ' + (removed.label || removed.value) + ' | 模型: ' + m.name);
                    return;
                }
                // ⊕ 新增档位：先问 value，再问 label
                _promptText('新增思考强度档位', '请输入档位 value（发给 API 的值，如 extreme）:').then(function (v) {
                    v = (v == null ? '' : String(v).trim());
                    if (!v) return;
                    if (lvs.some(function (it) { return it.value === v; })) { self._toast('档位 value 已存在: ' + v, 'err'); return; }
                    return _promptText('新增思考强度档位', '请输入档位显示名（如 极强，留空则用 value）:', v).then(function (label) {
                        label = (label == null ? '' : String(label).trim()) || v;
                        lvs.push({ value: v, label: label });
                        m.reasoningEffort = v;
                        _rebuildReasoningSel(sel, lvs, v);
                        Models.save();
                        self._toast('✓ 已新增档位 ' + label + ' 并设为当前', 'ok');
                        Store.addLog('info', id, 'model-levels', '新增思考强度档位: ' + v + '(' + label + ') | 模型: ' + m.name);
                    });
                }).catch(function () {});
            });

            // ===== 拖拽排序（HTML5 Drag API + 插入位置预览线）=====
            var dragEl = null;
            list.addEventListener('dragstart', function(e) {
                dragEl = e.target.closest ? e.target.closest('.model-item') : null;
                if (!dragEl) return;
                e.dataTransfer.effectAllowed = 'move';
                try { e.dataTransfer.setData('text/plain', dragEl.getAttribute('data-model-id')); } catch(ex) {}
                var el = dragEl;
                setTimeout(function() { el.classList.add('dragging'); }, 0);
            });
            list.addEventListener('dragend', function() {
                if (!dragEl) return;
                dragEl.classList.remove('dragging');
                clearMarks();
                dragEl = null;
            });
            list.addEventListener('dragover', function(e) {
                if (!dragEl) return;
                e.preventDefault();
                e.dataTransfer.dropEffect = 'move';
                var target = e.target.closest ? e.target.closest('.model-item') : null;
                clearMarks();
                if (!target || target === dragEl) return;
                var rect = target.getBoundingClientRect();
                if (e.clientY < rect.top + rect.height / 2) {
                    target.classList.add('insert-before');
                } else {
                    target.classList.add('insert-after');
                }
            });
            list.addEventListener('drop', function(e) {
                if (!dragEl) return;
                e.preventDefault();
                var target = e.target.closest ? e.target.closest('.model-item') : null;
                if (!target || target === dragEl) return;
                var dragId = dragEl.getAttribute('data-model-id');
                var rect = target.getBoundingClientRect();
                var isTop = e.clientY < rect.top + rect.height / 2;
                var items = Models.list.filter(function(mm) { return !mm.imageGen; });
                var targetIdx = -1;
                for (var i = 0; i < items.length; i++) {
                    if (items[i].id === target.getAttribute('data-model-id')) { targetIdx = i; break; }
                }
                if (targetIdx < 0) return;
                var insertIdx = isTop ? targetIdx : targetIdx + 1;
                var fromIdx = -1;
                for (var j = 0; j < Models.list.length; j++) {
                    if (Models.list[j].id === dragId) { fromIdx = j; break; }
                }
                if (fromIdx < 0) return;
                if (fromIdx < insertIdx) insertIdx--;
                Models.move(dragId, insertIdx);
                try { Store.addLog('info', '', 'model', '模型顺序已调整'); } catch(ex) {}
                self.renderModelList();
            });
        },

        // ===== 保存模型 =====
        saveModel: function() {
            var name = document.getElementById('cfg-name').value.trim();
            var endpoint = document.getElementById('cfg-endpoint').value.trim();
            var key = document.getElementById('cfg-key').value.trim();
            var modelId = document.getElementById('cfg-modelid').value.trim();
            var apiFormat = (document.getElementById('cfg-apiformat') || {}).value || '';
            if (!name || !endpoint || !key || !modelId) {
                document.getElementById('testResult').innerHTML = '<span class="err">请填写完整信息</span>';
                return;
            }
                        // 密钥格式校验：禁止把 JWT token（eyJ...）当模型密钥；该网关 网关只接受 sk- 开头的 Virtual Key
            if (false) {
                document.getElementById('testResult').innerHTML = '<span class="err">✗ 密钥格式错误：检测到 JWT token（eyJ... 开头）。该网关 网关不接受 JWT，请到 服务商控制台的密钥页面 获取 sk- 开头的虚拟密钥节点后重新填写。</span>';
                Store.addLog('error', '', 'model-add', '密钥格式错误: ' + name + ' (检测到 JWT, eyJ... 开头)');
                return;
            }
            if (false) {
                document.getElementById('testResult').innerHTML = '<span class="err">✗ 密钥格式错误：该网关 需要 sk- 开头的虚拟密钥（到 服务商控制台的密钥页面 获取），不能使用 JWT token。</span>';
                Store.addLog('error', '', 'model-add', '密钥格式错误: ' + name + ' (非sk-开头)');
                return;
            }
            // 允许重复 API Key（用户要求：同一 API Key 可添加到多个模型），去掉重复校验
            var reasoningEl = document.getElementById('cfg-reasoning');
            var reasoningEffort = reasoningEl ? reasoningEl.value : 'medium';
            // 表单下拉的完整选项即该模型的档位表（含用 ⊕/⊖ 增删过的）
            var reasoningLevels = [];
            if (reasoningEl) {
                for (var ri = 0; ri < reasoningEl.options.length; ri++) {
                    reasoningLevels.push({ value: reasoningEl.options[ri].value, label: reasoningEl.options[ri].textContent });
                }
            }
            var newModel = { name: name, endpoint: endpoint, key: key, modelId: modelId, apiFormat: apiFormat, reasoningEffort: reasoningEffort, visible: true, enabled: true };
            if (reasoningLevels.length) newModel.reasoningLevels = reasoningLevels;
            Models.add(newModel).then(function(r) {
                if (r && r.ok) {
                    Store.addLog('info', '', 'model-add', '添加模型: ' + name + ' | endpoint=' + endpoint + ' | modelId=' + modelId + ' | reasoning=' + reasoningEffort);
                }
            });
            this.renderModelList();
            this.updateStatusModelText();
            this.refreshAllModelSelects();
            // 保存后自动测试连通
            this.testModel();
        },

        // saveModelKey 已合并进 saveModelSettings 一键保存（保留兼容入口）
        saveModelKey: async function(id) {
            await this.saveModelSettings(id);
        },

        // ===== 删除模型 =====
        removeModel: async function(id) {
            var m0 = Models.get(id);
            var mName0 = m0 ? m0.name : id;
            var ok = await ConfirmDialog.confirm({
                title: '删除模型',
                message: '确定删除「' + mName0 + '」模型配置？删除后不可恢复。',
                okText: '删除', danger: true
            });
            if (!ok) return;
            var m = Models.get(id);
            var mName = m ? m.name : id;
            Models.remove(id);
            this.renderModelList();
            this.updateStatusModelText();
            this.refreshAllModelSelects();
            Store.addLog('warn', id, 'model-remove', '删除模型: ' + mName);
        },

        // ===== 清除模型密钥 =====
        clearModelKey: async function(id) {
            var m = Models.get(id);
            if (!m) return;
            var ok = await ConfirmDialog.confirm({
                title: '清除密钥',
                message: '确定清除「' + m.name + '」当前已保存的密钥吗？清除后必须重新填写并保存才能连接。',
                okText: '清除', danger: true
            });
            if (!ok) return;
            m.key = '';
            m.apiKey = '';
            Models.save();
            if (typeof Store !== 'undefined' && Store.clearModelKey) Store.clearModelKey(id);
            this.renderModelList();
            var tr = document.querySelector('[data-test-result="' + id + '"]');
            if (tr) tr.innerHTML = '<span class="ok">✓ 密钥已清除，请重新填写并保存</span>';
            Store.addLog('warn', id, 'model-key-clear', '清除模型密钥: ' + m.name);
        },

        // ===== 修改模型显示名称 =====
        renameModel: async function(id) {
            var m = Models.get(id);
            if (!m) return;
            var name = await ConfirmDialog.prompt({
                title: '修改模型名称',
                message: '请输入模型显示名称：',
                value: m.name
            });
            if (name === null || name === undefined) return;
            name = (name || '').trim();
            if (!name) {
                await ConfirmDialog.alert({ title: '提示', message: '模型名称不能为空。' });
                return;
            }
            if (name === m.name) return;
            var previousName = m.name;
            m.name = name;
            Models.save();
            this.renderModelList();
            this.updateStatusModelText();
            this.refreshAllModelSelects();
            Store.addLog('info', id, 'model-rename', '修改模型名称: ' + previousName + ' → ' + name);
        },

        // ===== 复制模型通道 =====
        cloneModel: function(id) {
            var source = Models.get(id);
            if (!source) return;
            var copy = Models.clone(id);
            if (!copy) return;
            this.renderModelList();
            this.updateStatusModelText();
            this.refreshAllModelSelects();
            Store.addLog('info', copy.id, 'model-clone', '复制模型通道: ' + source.name + ' → ' + copy.name + '（API Key 已清空）');
        },

        // ===== 测试连通 =====
        testModel: function(id) {
            var self = this;
            var resultEl;
            var endpoint, key, modelId, name;

            if (id) {
                var m = Models.get(id);
                if (!m) return;
                // 优先从输入框读取当前值（用户可能改了还没保存）
                var container = document.getElementById('modelList');
                var endpointInputEl = container.querySelector('[data-endpoint-input="' + id + '"]');
                var modelIdInputEl = container.querySelector('[data-modelid-input="' + id + '"]');
                var inputEl = container.querySelector('[data-key-input="' + id + '"]');
                endpoint = (endpointInputEl ? endpointInputEl.value.trim() : '') || m.endpoint;
                modelId = (modelIdInputEl ? modelIdInputEl.value.trim() : '') || m.modelId;
                name = m.name;
                var inputVal = inputEl ? inputEl.value.trim() : '';
                if (inputVal) {
                    // 清除可能残留的掩码文本（兼容旧版）
                    inputVal = inputVal.replace(/sk-•+•?/g, '').trim();
                }
                if (inputVal) {
                    // 输入框有新密钥：先保存再测试
                    m.key = inputVal;
                    m.apiKey = inputVal;
                    Models.save();
                    key = inputVal;
                } else {
                    // 输入框为空 = 不修改密钥，回退用已保存的密钥测试
                    key = m.key || m.apiKey || '';
                    if (!key) {
                        resultEl = container.querySelector('[data-test-result="' + id + '"]');
                        if (resultEl) resultEl.innerHTML = '<span class="err">尚未保存 API 密钥，请先输入并保存</span>';
                        return;
                    }
                }
                if (!key) {
                    resultEl = container.querySelector('[data-test-result="' + id + '"]');
                    if (resultEl) resultEl.innerHTML = '<span class="err">请先输入 API 密钥</span>';
                    return;
                }
                resultEl = container.querySelector('[data-test-result="' + id + '"]');
            } else {
                endpoint = document.getElementById('cfg-endpoint').value.trim();
                key = document.getElementById('cfg-key').value.trim();
                modelId = document.getElementById('cfg-modelid').value.trim();
                name = document.getElementById('cfg-name').value.trim() || '测试';
                resultEl = document.getElementById('testResult');
                if (!endpoint || !key || !modelId) {
                    resultEl.innerHTML = '<span class="err">请先填写完整配置</span>';
                    return;
                }
            }

            resultEl.innerHTML = '<span>正在测试…</span>';
            Store.addLog('info', id || '', 'model-test', '测试连通: ' + name + ' | endpoint=' + endpoint + ' | model=' + modelId);

            // 请求头：基础 + 模型自定义附加头
            var headers = { 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key };
            if (id) {
                var mm = Models.get(id);
                if (mm && mm.headers) for (var hk in mm.headers) if (mm.headers.hasOwnProperty(hk)) headers[hk] = mm.headers[hk];
            }
            // 请求体：基础 + 模型自定义附加参数
            // 生图模型（火山方舟 images/generations 等接口）必须用 prompt 字段，不能发 messages
            var _isImageEndpoint = /images\/generations/i.test(endpoint || '');
            var _mmPayload = (id || '').trim() ? Models.get(String(id).trim()) : (typeof Models !== 'undefined' && Models.list ? (Models.list.find ? Models.list.find(function(x){return x.endpoint===endpoint && x.modelId===modelId;}) : null) : null);
            if (!_isImageEndpoint && _mmPayload && _mmPayload.imageGen) _isImageEndpoint = true;
            var payload;
            if (_isImageEndpoint) {
                payload = { model: modelId, prompt: '一张连通性测试图：晴朗天空下的一只小猫', size: '1920x1920', response_format: 'url' };
            } else {
                payload = { model: modelId, messages: [{ role: 'user', content: '你好，请回复"连通成功"' }], stream: false };
            }
            // 注入思考强度（与正式对话一致）
            var _re = null;
            if (id) {
                var mm2 = Models.get(id);
                _re = mm2 && mm2.reasoningEffort;
                if (mm2 && mm2.body) for (var bk in mm2.body) if (mm2.body.hasOwnProperty(bk)) payload[bk] = mm2.body[bk];
            } else {
                var _reEl = document.getElementById('cfg-reasoning');
                if (_reEl) _re = _reEl.value;
            }
            if (_re && _re !== 'off') {
                payload.reasoning_effort = _re;
            }

            // 所有模型统一通过标准 OpenAI 兼容代理测试。
            var reqP = DB.proxy(endpoint, headers, payload);
            reqP.then(function(res) {
                if (res.ok && res.data) {
                    resultEl.innerHTML = '<span class="ok">✓ ' + name + ' 连通成功</span>';
                    Store.addLog('info', id || '', 'model-test-ok', '连通成功: ' + name + ' | HTTP ' + (res.status || 200));
                } else {
                    var showMsg = (typeof _translateApiError === 'function')
                        ? _translateApiError(res.status, res.error || res.raw)
                        : ('HTTP ' + (res.status || '?') + ': ' + (res.error || res.raw || '未知错误'));
                    resultEl.innerHTML = '<span class="err">✗ 连通失败：' + showMsg + '</span>';
                    Store.addLog('error', id || '', 'model-test-fail', '连通失败: ' + name + ' | ' + showMsg);
                }
            }).catch(function(err) {
                var _em = (typeof _translateApiError === 'function') ? _translateApiError(0, err.message) : (err.message || '未知错误');
                resultEl.innerHTML = '<span class="err">✗ 代理请求失败：' + _em + '</span>';
                Store.addLog('error', id || '', 'model-test-fail', '代理请求失败: ' + name + ' | ' + _em);
            });
        },
});
;

/* ==== panel-mail.js ==== */
// ========== panel-mail.js - 邮件通知配置 ==========
// 拆分自 app-panels.js（原 1343~1436 行），Object.assign(App,{...}) 注册
// 【XSS】局部转义（ZFMD.escapeHtml 优先，未加载时本地兜底），覆盖 &<>"'
function esc(s) {
    if (typeof window !== 'undefined' && window.ZFMD && ZFMD.escapeHtml) return ZFMD.escapeHtml(s);
    return String(s == null ? '' : s).replace(/[&<>"']/g, function(c) {
        return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
}
Object.assign(App, {
        // ===== 邮件通知配置 =====
        loadEmailConfig: function() {
            var self = this;
            fetch('/api/tools/send_email', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'get_config' })
            }).then(function(r) { return r.json(); }).then(function(data) {
                if (data.ok && data.config) {
                    var cfg = data.config;
                    document.getElementById('email-enabled').checked = !!cfg.enabled;
                    document.getElementById('email-smtp-host').value = cfg.smtp_host || '';
                    document.getElementById('email-smtp-port').value = cfg.smtp_port || 465;
                    document.getElementById('email-use-ssl').value = String(cfg.use_ssl !== false);
                    document.getElementById('email-smtp-user').value = cfg.smtp_user || '';
                    document.getElementById('email-smtp-pass').value = (cfg.smtp_pass && cfg.smtp_pass.indexOf('•') >= 0) ? '' : (cfg.smtp_pass || '');
                    document.getElementById('email-to').value = cfg.to_email || '';
                    document.getElementById('email-from-name').value = cfg.from_name || '';
                    self._updateEmailToggle();
                } else {
                    // No config yet, set defaults
                    document.getElementById('email-smtp-host').value = 'smtp.qq.com';
                    document.getElementById('email-smtp-port').value = '465';
                    document.getElementById('email-use-ssl').value = 'true';
                    document.getElementById('email-from-name').value = '';
                }
                self._updateEmailToggle();
            }).catch(function(err) {
                console.warn('Load email config failed:', err);
            });
        },

        saveEmailConfig: function() {
            var cfg = {
                enabled: document.getElementById('email-enabled').checked,
                smtp_host: document.getElementById('email-smtp-host').value.trim(),
                smtp_port: parseInt(document.getElementById('email-smtp-port').value) || 465,
                use_ssl: document.getElementById('email-use-ssl').value === 'true',
                smtp_user: document.getElementById('email-smtp-user').value.trim(),
                smtp_pass: document.getElementById('email-smtp-pass').value.trim(),
                to_email: document.getElementById('email-to').value.trim(),
                from_name: document.getElementById('email-from-name').value.trim() || 'AI Agent'
            };
            var result = document.getElementById('emailTestResult');
            if (result) { result.innerHTML = '<span style="color:var(--text2)">正在保存...</span>'; }
            fetch('/api/tools/send_email', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'save_config', config: cfg })
            }).then(function(r) { return r.json(); }).then(function(data) {
                if (data.ok) {
                    if (result) { result.innerHTML = '<span style="color:var(--s-accent,#4caf50)">✓ ' + esc(data.message || '已保存') + '</span>'; }
                } else {
                    if (result) { result.innerHTML = '<span style="color:#f44336">✗ ' + esc(data.error || '操作失败') + '</span>'; }
                }
            }).catch(function(err) {
                if (result) { result.innerHTML = '<span style="color:#f44336">✗ ' + esc(err.message || '网络错误') + '</span>'; }
            });
        },

        testEmail: function() {
            var result = document.getElementById('emailTestResult');
            if (result) { result.innerHTML = '<span style="color:var(--text2)">正在发送测试邮件...</span>'; }
            fetch('/api/tools/send_email', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ action: 'test' })
            }).then(function(r) { return r.json(); }).then(function(data) {
                if (data.ok) {
                    if (result) { result.innerHTML = '<span style="color:var(--s-accent,#4caf50)">✓ ' + esc(data.message || '已发送') + '</span>'; }
                } else {
                    if (result) { result.innerHTML = '<span style="color:#f44336">✗ ' + esc(data.error || '操作失败') + '</span>'; }
                }
            }).catch(function(err) {
                if (result) { result.innerHTML = '<span style="color:#f44336">✗ ' + esc(err.message || '网络错误') + '</span>'; }
            });
        },

        sendBugReport: function() {
            var result = document.getElementById('bugReportResult');
            var desc = (document.getElementById('bug-desc') || {}).value || '';
            var contact = (document.getElementById('bug-contact') || {}).value || '';
            desc = desc.trim();
            if (!desc) {
                if (result) { result.innerHTML = '<span style="color:#f44336">✗ 请先填写 Bug 描述</span>'; }
                return;
            }
            var env = '';
            try {
                env = 'UA: ' + navigator.userAgent + '\n' +
                      '时间: ' + new Date().toLocaleString() + '\n' +
                      '页面: ' + location.href + '\n' +
                      '屏幕: ' + screen.width + 'x' + screen.height;
            } catch (e) { env = 'env收集失败'; }
            var body = '【Bug 汇报】\n\n' + desc + '\n\n' +
                       (contact ? '联系方式: ' + contact + '\n\n' : '') +
                       '—— 环境信息 ——\n' + env;
            if (result) { result.innerHTML = '<span style="color:var(--text2)">正在发送 Bug 汇报...</span>'; }
            fetch('/api/tools/send_email', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    action: 'send',
                    to: 'zf3d@vip.qq.com',
                    subject: '【朱峰智能体 Bug 汇报】' + desc.slice(0, 40),
                    body: body
                })
            }).then(function(r) { return r.json(); }).then(function(data) {
                if (data.ok) {
                    if (result) { result.innerHTML = '<span style="color:var(--s-accent,#4caf50)">✓ Bug 汇报已发送，感谢反馈！</span>'; }
                    var d = document.getElementById('bug-desc'); if (d) d.value = '';
                    var c = document.getElementById('bug-contact'); if (c) c.value = '';
                } else {
                    if (result) { result.innerHTML = '<span style="color:#f44336">✗ ' + esc(data.error || '发送失败') + '</span>'; }
                }
            }).catch(function(err) {
                if (result) { result.innerHTML = '<span style="color:#f44336">✗ ' + esc(err.message || '网络错误') + '</span>'; }
            });
        },

        _updateEmailToggle: function() {
            var cb = document.getElementById('email-enabled');
            if (!cb) return;
            var field = cb.closest ? cb.closest('.email-toggle-field') : null;
            var track = cb.parentElement.querySelector('.email-toggle-track');
            if (cb.checked) {
                if (field) field.classList.add('on');
                if (track) track.classList.add('active');
            } else {
                if (field) field.classList.remove('on');
                if (track) track.classList.remove('active');
            }
        },


});
;
