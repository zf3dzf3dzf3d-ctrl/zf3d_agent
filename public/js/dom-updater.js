/* 顶部升级提示按钮（alpha 2026-12-06，v2 两步走）
   用户令四条插话全落地：
   ① 版本语义：6.2 本身不提示，只有后端判定 has_update===true（如有 6.3）才亮按钮；
   ②③ 两步走+选择权：第一步只下载（install:false），下载完成后弹「是否立即更新」让用户选择，绝不自动弹安装包；
   ④ 确认框醒目提示「升级前请先保存对话与记忆，避免升级重启丢失信息」。
   链路：启动后台查 GET /api/update-status → 有新版亮按钮 → hover 显示版本更新内容（POST /api/check-update）
        → 点击第一步下载（POST /api/do-update {install:false}，服务端后台下载+签名校验）
        → 轮询到 installer_ready → 弹确认框（含记忆保存提醒）→ 用户选「立即更新」才 POST {install:true} 启动安装包
        → 选「稍后再说」按钮保持就绪态，随时可再点进入确认框。
   兼容新旧返回形态：真实守护线程字段 / 旧静态 stub（has_update=false 时按钮不出现）。
*/
(function () {
  'use strict';

  var CHECK_DELAY_MS = 3500;          // 等顶栏 DOM 稳定后再首查
  var RETRY_MS = 10 * 60 * 1000;      // 查询失败 10 分钟后重试
  var POLL_MS = 3000;                 // 下载中轮询间隔
  var MAX_POLL = 100;                 // 轮询上限 ≈ 5 分钟

  var state = {
    checking: false, updating: false,  // updating=下载中
    hasUpdate: false, installerReady: false,
    notesLoaded: false, pollTimer: null, pollCount: 0,
    latestVersion: '', notes: '', dialogOpen: false
  };

  /* ---------- 工具 ---------- */
  function fetchJSON(url, opts) {
    opts = opts || {};
    var init = {
      method: opts.method || 'GET',
      headers: { 'Content-Type': 'application/json' },
      credentials: 'same-origin'
    };
    if (opts.body !== undefined) init.body = opts.body;
    return fetch(url + (url.indexOf('?') >= 0 ? '&' : '?') + '_t=' + Date.now(), init)
      .then(function (r) { return r.json(); })
      .catch(function () { return null; });
  }

  function toast(msg, type) {
    try { if (typeof window.showToast === 'function') { window.showToast(msg, type || 'info'); return; } } catch (e) { /* ignore */ }
    try { console.log('[updater]', msg); } catch (e2) { /* ignore */ }
  }

  /* 提取更新内容：兼容 release_notes/notes/changelog/body/latest_notes 多形态 */
  function pickNotes(d) {
    if (!d) return '';
    var n = d.release_notes || d.notes || d.changelog || d.body || d.latest_notes || '';
    if (Array.isArray(n)) n = n.join('\n');
    return String(n || '').trim();
  }

  function fmtVer(v) { return String(v || '').replace(/^v/i, ''); }

  /* ---------- 按钮与浮层 ---------- */
  var ICON_DL = '<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" style="display:block;margin:auto"><path d="M8 3.5V12"/><path d="M4.5 8.5L8 12l3.5-3.5"/><path d="M3 13.5h10"/></svg>';
  var ICON_OK = '<svg width="13" height="13" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" style="display:block;margin:auto"><path d="M3 8.5l3.5 3.5L13 5"/></svg>';

  function ensureButton() {
    var title = document.querySelector('.topbar-title');
    if (!title) return null;
    var btn = document.getElementById('zf-update-btn');
    if (btn) return btn;

    btn = document.createElement('div');
    btn.id = 'zf-update-btn';
    btn.className = 'zf-update-btn';
    btn.setAttribute('role', 'button');
    btn.setAttribute('tabindex', '0');
    btn.title = '发现新版本，点击升级';

    var icon = document.createElement('span');
    icon.className = 'zf-ub-icon';
    icon.innerHTML = ICON_DL; /* 静态图标常量 【innerHTML豁免】 */ /* 静态图标字符串，无用户数据 【innerHTML豁免】 */
    btn.appendChild(icon);

    var bubble = document.createElement('div');
    bubble.id = 'zf-update-bubble';
    bubble.className = 'zf-update-bubble';
    bubble.setAttribute('role', 'dialog');
    bubble.setAttribute('aria-label', '版本更新内容');

    var head = document.createElement('div');
    head.className = 'zf-ub-head';
    var verEl = document.createElement('span');
    verEl.className = 'zf-ub-ver';
    verEl.textContent = '检查更新中…';
    head.appendChild(verEl);
    bubble.appendChild(head);

    var notesEl = document.createElement('div');
    notesEl.className = 'zf-ub-notes';
    notesEl.textContent = '正在获取版本更新内容…';
    bubble.appendChild(notesEl);

    var foot = document.createElement('div');
    foot.className = 'zf-ub-foot';
    var prog = document.createElement('span');
    prog.className = 'zf-ub-progress';
    foot.appendChild(prog);
    var go = document.createElement('button');
    go.type = 'button';
    go.className = 'zf-ub-go';
    go.textContent = '立即升级';
    foot.appendChild(go);
    bubble.appendChild(foot);

    btn.appendChild(bubble);
    title.insertAdjacentElement('afterend', btn);

    /* 点击按钮主体 = 主行动（未下载→开始下载；已下载好→弹确认框）；浮层内点击不冒泡 */
    btn.addEventListener('click', function (e) {
      if (e.target && e.target.closest && e.target.closest('.zf-update-bubble')) return;
      mainAction();
    });
    btn.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); mainAction(); }
    });

    bubble.addEventListener('click', function (e) { e.stopPropagation(); });
    go.addEventListener('click', function (e) { e.stopPropagation(); mainAction(); });

    /* hover 首次拉取更新内容（changelog），失败静默保留占位文案 */
    btn.addEventListener('mouseenter', function () { loadNotes(); });

    return btn;
  }

  function setBtnState(mode) {
    var btn = document.getElementById('zf-update-btn');
    if (!btn) return;
    btn.classList.remove('is-downloading', 'is-ready');
    if (mode) btn.classList.add(mode);
    var icon = btn.querySelector('.zf-ub-icon');
    var go = btn.querySelector('.zf-ub-go');
    if (mode === 'is-ready' && state.installerReady) {
      btn.classList.add('is-installer-ready');
      if (icon) icon.innerHTML = ICON_OK; /* 静态图标常量 【innerHTML豁免】 */
      if (go) go.textContent = '立即安装';
      btn.title = '安装包已就绪，点击安装（升级前请先保存对话记忆）';
    } else if (mode === 'is-ready') {
      btn.classList.remove('is-installer-ready');
      if (icon) icon.innerHTML = ICON_DL; /* 静态图标常量 【innerHTML豁免】 */
      if (go) go.textContent = '立即升级';
      btn.title = '发现新版本，点击升级';
    }
  }

  function showBtn(statusData) {
    var btn = ensureButton();
    if (!btn) return;
    btn.style.display = '';
    setBtnState('is-ready');
    var ver = statusData && (statusData.latest_version || statusData.latest) || '';
    if (ver) { state.latestVersion = fmtVer(ver); }
    var verEl = btn.querySelector('.zf-ub-ver');
    if (verEl && state.latestVersion) verEl.textContent = '新版本 v' + state.latestVersion + ' 可用';
  }

  function hideBtn() {
    var btn = document.getElementById('zf-update-btn');
    if (btn) btn.style.display = 'none';
  }

  /* ---------- 更新内容浮层（hover 显示） ---------- */
  function loadNotes() {
    if (state.notesLoaded || state.notesLoading) return;
    state.notesLoading = true;
    fetchJSON('/api/check-update', { method: 'POST', body: '{}' }).then(function (r) {
      state.notesLoading = false;
      if (!r) return; /* 静默：浮层保留占位文案，不打扰 */
      var d = (r && typeof r.data === 'object' && r.data) ? r.data : r;
      var notes = pickNotes(d);
      var ver = (d && (d.latest_version || d.latest)) || '';
      var btn = document.getElementById('zf-update-btn');
      if (!btn) return;
      if (ver) state.latestVersion = fmtVer(ver);
      if (notes) state.notes = notes;
      var verEl = btn.querySelector('.zf-ub-ver');
      var notesEl = btn.querySelector('.zf-ub-notes');
      if (verEl && state.latestVersion) verEl.textContent = '新版本 v' + state.latestVersion + ' 可用';
      if (notesEl) notesEl.textContent = notes || '暂无更新说明';
      state.notesLoaded = true;
    });
  }

  /* ---------- 主行动：未下载→第一步下载；已就绪→直接确认框 ---------- */
  function mainAction() {
    if (state.dialogOpen) return;
    if (state.updating) { toast('正在后台下载更新，请稍候…'); return; }
    if (state.installerReady) { openConfirmDialog(); return; }
    requestDownload();
  }

  /* 第一步：只下载，不安装（install:false） */
  function requestDownload() {
    state.updating = true;
    state.pollCount = 0;
    setBtnState('is-downloading');

    var prog = document.querySelector('#zf-update-btn .zf-ub-progress');
    if (prog) prog.textContent = '准备下载…';
    toast('已开始后台下载新版本安装包（仅下载，不会自动安装）…');

    fetchJSON('/api/do-update', { method: 'POST', body: JSON.stringify({ install: false, force: true }) }).then(function (r) {
      if (!r) {
        state.updating = false; setBtnState('is-ready');
        if (prog) prog.textContent = '';
        toast('升级请求发送失败，请检查网络后重试', 'error');
        return;
      }
      if (r.ok === false) {
        state.updating = false; setBtnState('is-ready');
        if (prog) prog.textContent = '';
        toast('下载失败：' + (r.error || r.message || '未知错误'), 'error');
        return;
      }
      /* 服务端已受理：后台线程下载+签名校验，前端轮询到 installer_ready 停 */
      pollProgress();
    });
  }

  function pollProgress() {
    if (state.pollTimer) clearTimeout(state.pollTimer);
    state.pollCount++;
    if (state.pollCount > MAX_POLL) {
      state.updating = false;
      setBtnState('is-ready');
      toast('下载耗时较长，完成后会提示您选择是否安装', 'info');
      return;
    }
    fetchJSON('/api/update-status').then(function (d) {
      if (!d) { state.pollTimer = setTimeout(pollProgress, POLL_MS); return; }

      var phase = String(d.phase || d.state || '').toLowerCase();
      var msg = String(d.message || '');
      var pct = d.download_percent != null ? d.download_percent : (d.progress != null ? d.progress : d.percent);
      var prog = document.querySelector('#zf-update-btn .zf-ub-progress');

      /* 下载完成判定（v2 契约对齐后端 mixin_zf3d.py update-status）：installer_ready 直读；
         manual_phase='ready'（两步走状态机）；phase 兼容旧形态（installer_ready/downloaded/verified/ready） */
      var mphase = String(d.manual_phase || '').toLowerCase();
      var ready = d.installer_ready === true || mphase === 'ready' ||
        phase === 'installer_ready' || phase === 'downloaded' || phase === 'verified' || phase === 'ready' ||
        (d.updating === false && state.pollCount > 1 && /就绪|下载完成|校验通过/.test(msg));

      if (ready) {
        state.updating = false;
        state.installerReady = true;
        setBtnState('is-ready');
        if (prog) prog.textContent = '';
        toast('安装包已下载完成，请选择是否立即更新', 'success');
        openConfirmDialog(); /* 【用户令②】下载完成→停下来问用户，不自动安装 */
        return;
      }
      /* 失败判定（v2 契约）：manual_phase='error' 优先取 manual_error；兜底 daemon phase='error'+error；
         最后兼容旧形态 d.updating===false + msg 正则 */
      var errMsg = mphase === 'error' ? (d.manual_error || msg || '下载失败') : null;
      if (!errMsg && phase === 'error' && mphase !== 'downloading' && d.error) errMsg = d.error;
      if (!errMsg && d.updating === false && state.pollCount > 1 && /失败|错误|error/i.test(msg)) errMsg = msg;
      if (errMsg) {
        state.updating = false;
        setBtnState('is-ready');
        if (prog) prog.textContent = '';
        toast('下载更新失败：' + errMsg, 'error');
        return;
      }
      if (prog) prog.textContent = pct != null ? ('下载中 ' + pct + '%') : '下载中…';
      state.pollTimer = setTimeout(pollProgress, POLL_MS);
    });
  }

  /* ---------- 确认框：用户选择权 + 记忆保存提醒（用户令②③④）
     纯 DOM API 构建（不用 innerHTML 拼接），notes 走 textContent 天然防 XSS */
  function openConfirmDialog() {
    if (state.dialogOpen) return;
    state.dialogOpen = true;

    var ov = document.createElement('div');
    ov.className = 'zf-upd-dlg-ov';
    var dlg = document.createElement('div');
    dlg.className = 'zf-upd-dlg';
    dlg.setAttribute('role', 'dialog');
    dlg.setAttribute('aria-modal', 'true');
    dlg.setAttribute('aria-label', '确认更新');

    var title = document.createElement('div');
    title.className = 'zf-upd-dlg-title';
    title.textContent = state.latestVersion ? '发现新版本 v' + state.latestVersion : '新版本安装包已就绪';
    dlg.appendChild(title);

    if (state.notes) {
      var notes = document.createElement('div');
      notes.className = 'zf-upd-dlg-notes';
      notes.textContent = state.notes; /* textContent：天然防注入 */
      dlg.appendChild(notes);
    }

    var warn = document.createElement('div');
    warn.className = 'zf-upd-dlg-warn';
    warn.textContent = '⚠️ 升级前请先保存当前对话与记忆（在对话中保存或 设置 → 数据备份），避免升级重启导致未保存的信息丢失。';
    dlg.appendChild(warn);

    var btns = document.createElement('div');
    btns.className = 'zf-upd-dlg-btns';
    var laterBtn = document.createElement('button');
    laterBtn.type = 'button';
    laterBtn.className = 'zf-upd-dlg-btn zf-upd-later';
    laterBtn.textContent = '稍后再说';
    var nowBtn = document.createElement('button');
    nowBtn.type = 'button';
    nowBtn.className = 'zf-upd-dlg-btn zf-upd-now';
    nowBtn.textContent = '立即更新';
    btns.appendChild(laterBtn);
    btns.appendChild(nowBtn);
    dlg.appendChild(btns);
    ov.appendChild(dlg);
    document.body.appendChild(ov);

    function close() { state.dialogOpen = false; if (ov.parentNode) ov.parentNode.removeChild(ov); }

    laterBtn.addEventListener('click', function () {
      close();
      setBtnState('is-ready'); /* 保持就绪态，按钮随时可再点进入确认框 */
      toast('已取消本次安装，安装包保留在本地，随时可点顶部升级按钮继续');
    });
    nowBtn.addEventListener('click', function () {
      close();
      doInstall();
    });
    /* Esc = 稍后再说；点遮罩空白 = 稍后再说 */
    ov.addEventListener('keydown', function (e) { if (e.key === 'Escape') laterBtn.click(); });
    ov.addEventListener('click', function (e) { if (e.target === ov) laterBtn.click(); });
    /* 默认焦点给「稍后再说」：把选择权真正交给用户，防手滑误升级 */
    setTimeout(function () { try { laterBtn.focus(); } catch (e) { /* ignore */ } }, 50);
  }

  /* 第二步：用户确认后才启动安装（install:true） */
  function doInstall() {
    toast('正在启动安装程序…');
    fetchJSON('/api/do-update', { method: 'POST', body: JSON.stringify({ install: true }) }).then(function (r) {
      if (r && r.ok !== false) {
        state.installerReady = false; /* 已进入安装，避免重复启动 */
        toast('安装窗口即将弹出：按提示「下一步」完成安装即可（覆盖安装不丢 private/ 隐私数据）', 'success');
        hideBtn();
      } else {
        setBtnState('is-ready');
        toast('启动安装失败：' + ((r && (r.error || r.message)) || '未知错误，请稍后重试'), 'error');
      }
    });
  }

  /* ---------- 启动检查 ---------- */
  function checkNow() {
    if (state.checking) return;
    state.checking = true;
    fetchJSON('/api/update-status').then(function (r) {
      state.checking = false;
      if (!r) { setTimeout(checkNow, RETRY_MS); return; }
      var d = (r && typeof r.data === 'object' && r.data) ? r.data : r; /* 兼容 {success,data} 包裹形态 */
      /* 【用户令①】只有确有更新版本（如 6.3>6.2）才亮按钮。
         字段兼容：显式 has_update 优先；缺失时按 latest_version !== current_version 推导
         （bravo 后端实测返回 success/phase/current_version/latest_version 形态，2026-12-06） */
      var hu = d.has_update === true;
      if (d.has_update === undefined) {
        var cv = d.current_version || d.version || '';
        var lv = d.latest_version || d.latest || '';
        hu = !!lv && (!cv || lv !== cv);
      }
      if (hu) { state.hasUpdate = true; if (d.installer_ready === true || String(d.manual_phase || '').toLowerCase() === 'ready') state.installerReady = true; showBtn(d); }
      else { hideBtn(); }
    }).catch(function () { state.checking = false; setTimeout(checkNow, RETRY_MS); });
  }

  function boot() {
    /* 顶栏由 dom-topbar.js currentScript 原位注入，等一轮渲染后再找 .topbar-title */
    setTimeout(function () {
      if (!document.querySelector('.topbar-title')) { setTimeout(checkNow, 1200); }
      else checkNow();
    }, CHECK_DELAY_MS);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();

  /* 调试/手动触发口 */
  window.zfUpdater = { check: checkNow, state: state, openConfirmDialog: openConfirmDialog };
})();
