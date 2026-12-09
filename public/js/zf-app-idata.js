/* zf-app-idata.js — i数据馆 · AI 记忆库（人机共用数据库检索台）
   接口真源：server/routes/domain_idata.py（/api/idata/search|questions|stats|item|rebuild）
   馆库真源/ETL：tools/idata_build.py → private/db/zf3d_idata.db（FTS5 全文索引）
   馆藏=全部对话（问题+AI回答）+ 记忆库（含 5.8.0/6.0.0/6.1.0 老版本）+ AI工作日志 + 应用日志。
   暴露 window.ZFIdata = { onOpen(body), onClose() } 供 Dock 挂载。 */
(function () {
  'use strict';
  if (window.ZFIdata) return;

  var state = { wd: '', kind: '', page: 1, size: 30, total: 0, items: [], loading: false, open: false };
  var root = null, els = {};

  var KIND_NAMES = {
    '': '全部',
    'question': '用户问题',
    'chat_msg': 'AI回答',
    'memory_note': '记忆',
    'worklog': '工作日志',
    'app_log': '运行日志',
    'law': '法律公约',
    'agent_q': '外部·问题',
    'agent_a': '外部·回答'
  };
  var KIND_BADGE = {
    'question': '#4a9eff', 'chat_msg': '#9aa4b2', 'memory_note': '#7dd3a0',
    'worklog': '#e8b04a', 'app_log': '#c07ee8', 'law': '#f0a35e',
    'agent_q': '#5fd0e8', 'agent_a': '#5f8de8'
  };

  function apiGet(url, cb) {
    fetch(url).then(function (r) { return r.json(); }).then(cb).catch(function (e) { cb({ ok: false, err: String(e) }); });
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }

  function mount(body) {
    root = body;
    body.innerHTML =
      '<div style="flex:1;display:flex;flex-direction:column;min-width:0;background:#141a22;color:#dde3ea;font-size:13px;">' +
        '<div style="padding:10px 12px 6px;display:flex;gap:8px;align-items:center;flex-wrap:wrap;border-bottom:1px solid #232c38;">' +
          '<input id="zfiDataWd" placeholder="全文检索：问题 / 回答 / 记忆 / 日志 / 法律公约…" style="flex:1;min-width:180px;background:#0e1319;border:1px solid #2a3542;border-radius:8px;color:#dde3ea;padding:7px 10px;outline:none;font-size:13px;" />' +
          '<select id="zfiDataKind" style="background:#0e1319;border:1px solid #2a3542;border-radius:8px;color:#dde3ea;padding:7px 6px;outline:none;">' +
            Object.keys(KIND_NAMES).map(function (k) {
              return '<option value="' + k + '">' + KIND_NAMES[k] + '</option>';
            }).join('') +
          '</select>' +
          '<button id="zfiDataGo" style="background:#2f6fd6;border:none;border-radius:8px;color:#fff;padding:7px 16px;cursor:pointer;">搜索</button>' +
          '<button id="zfiDataStats" title="馆藏统计" style="background:#232c38;border:none;border-radius:8px;color:#dde3ea;padding:7px 10px;cursor:pointer;">📊</button>' +
          '<button id="zfiDataSync" title="增量同步（把最新对话/记忆灌入馆库）" style="background:#232c38;border:none;border-radius:8px;color:#dde3ea;padding:7px 10px;cursor:pointer;">⟳</button>' +
          '<button id="zfiDataSources" title="外部数据源（codex/claude/dsh/zcode 等，只读合并·物理隔离）" style="background:#232c38;border:none;border-radius:8px;color:#dde3ea;padding:7px 10px;cursor:pointer;">🛢️</button>' +
        '</div>' +
        '<div id="zfiDataStatsBar" style="padding:6px 12px;font-size:12px;color:#8b96a5;border-bottom:1px solid #232c38;display:none;"></div>' +
        '<div id="zfiDataList" style="flex:1;overflow:auto;padding:8px 12px;"></div>' +
        '<div style="padding:6px 12px;border-top:1px solid #232c38;display:flex;gap:10px;align-items:center;justify-content:space-between;">' +
          '<span id="zfiDataStatus" style="font-size:12px;color:#8b96a5;">…</span>' +
          '<span style="display:flex;gap:6px;">' +
            '<button id="zfiDataPrev" style="background:#1c2430;border:1px solid #2a3542;border-radius:6px;color:#dde3ea;padding:4px 10px;cursor:pointer;">上一页</button>' +
            '<button id="zfiDataNext" style="background:#1c2430;border:1px solid #2a3542;border-radius:6px;color:#dde3ea;padding:4px 10px;cursor:pointer;">下一页</button>' +
          '</span>' +
        '</div>' +
      '</div>';
    els.wd = body.querySelector('#zfiDataWd');
    els.kind = body.querySelector('#zfiDataKind');
    els.go = body.querySelector('#zfiDataGo');
    els.statsBtn = body.querySelector('#zfiDataStats');
    els.syncBtn = body.querySelector('#zfiDataSync');
    els.sourcesBtn = body.querySelector('#zfiDataSources');
    els.statsBar = body.querySelector('#zfiDataStatsBar');
    els.list = body.querySelector('#zfiDataList');
    els.status = body.querySelector('#zfiDataStatus');
    els.prev = body.querySelector('#zfiDataPrev');
    els.next = body.querySelector('#zfiDataNext');

    els.go.addEventListener('click', function () { state.wd = els.wd.value.trim(); state.kind = els.kind.value; state.page = 1; load(); });
    els.wd.addEventListener('keydown', function (e) { if (e.key === 'Enter') els.go.click(); });
    els.kind.addEventListener('change', function () { state.kind = els.kind.value; state.page = 1; load(); });
    els.prev.addEventListener('click', function () { if (state.page > 1) { state.page--; load(); } });
    els.next.addEventListener('click', function () {
      if (state.page * state.size < state.total) { state.page++; load(); }
    });
    els.statsBtn.addEventListener('click', toggleStats);
    els.syncBtn.addEventListener('click', syncNow);
    els.sourcesBtn.addEventListener('click', toggleSources);
  }

  function toggleSources() {
    var bar = els.statsBar;
    if (bar.style.display !== 'none' && bar.dataset.view === 'sources') {
      bar.style.display = 'none';
      return;
    }
    apiGet('/api/idata/sources', function (r) {
      if (!r.ok) { els.status.textContent = '数据源读取失败：' + (r.err || '?'); return; }
      var html = '<b style="color:#dde3ea;">🛢️ 外部数据源（只读合并 · 物理隔离）</b>' +
        '<div style="margin-top:6px;display:flex;flex-direction:column;gap:4px;">';
      (r.sources || []).forEach(function (s) {
        var on = s.enabled !== false;
        var dot = s.exists === false ? '<span style="color:#e05252;">✗路径缺失</span>'
          : (on ? '<span style="color:#7dd3a0;">●启用</span>' : '<span style="color:#8b96a5;">○停用</span>');
        html += '<div style="font-size:12px;">' + dot +
          ' <b style="color:#dde3ea;">' + esc(s.label || s.name) + '</b>' +
          ' <span style="opacity:.7;">[' + esc(s.adapter) + ']</span>' +
          ' <span style="color:#8b96a5;">' + esc(s.root) + '</span>' +
          (on && s.exists !== false
            ? ' <a href="#" data-src="agent:' + esc(s.name) + '" class="zfiPurge" style="color:#e08b52;margin-left:8px;">撤出馆藏</a>'
            : '') +
          ' <span style="color:#5fd0e8;margin-left:8px;">入馆 ' + (s.count || 0) + ' 条</span>' +
          '</div>';
      });
      var bySrc = Object.keys(r.by_src || {}).map(function (k) {
        return k + ' ' + r.by_src[k];
      }).join(' · ');
      html += '</div><div style="margin-top:6px;opacity:.7;">本系来源：' + esc(bySrc) +
        '　管理：python tools/idata_sources.py（list/discover/add/remove/peek）</div>';
      bar.innerHTML = html;
      bar.style.display = 'block';
      bar.dataset.view = 'sources';
      bar.dataset.loaded = '';
      Array.prototype.forEach.call(bar.querySelectorAll('.zfiPurge'), function (a) {
        a.addEventListener('click', function (ev) {
          ev.preventDefault();
          var nm = a.getAttribute('data-src') || '';
          var known = r.by_agent && r.by_agent[nm];
          var cnt = 0;
          if (known) { Object.keys(known).forEach(function (k) { cnt += known[k]; }); }
          /* 【自有弹窗统一】原生 confirm → ConfirmDialog（异步），不可用时回落原生 */
          var purgeMsg = '把 ' + nm + ' 的 ' + cnt + ' 条数据整源撤出馆藏？（源库不受影响，可重新同步）';
          var purgeOk = window.ConfirmDialog
            ? ConfirmDialog.confirm({ title: '撤出来源', message: purgeMsg, danger: true, okText: '撤出', cancelText: '取消' })
            : _dlgConfirm(purgeMsg);
          purgeOk.then(function (ok) {
            if (!ok) return;
            els.status.textContent = '撤出中…';
            fetch('/api/idata/rebuild', {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ confirmed: 'true', purge_source: name })
            }).then(function (res) { return res.json(); }).then(function (res) {
              if (!res.ok) { els.status.textContent = '撤出失败：' + ((res.err || '').slice(0, 120)); return; }
              els.status.textContent = '已撤出 ' + name;
              toggleSources();
            });
          });
        });
      });
    });
  }

  function load() {
    if (state.loading) return;
    state.loading = true;
    els.status.textContent = '检索中…';
    var q = '/api/idata/search?wd=' + encodeURIComponent(state.wd) +
      '&kind=' + encodeURIComponent(state.kind) +
      '&page=' + state.page + '&size=' + state.size;
    apiGet(q, function (r) {
      state.loading = false;
      if (!r.ok) { els.status.textContent = '检索失败：' + (r.err || '?'); return; }
      state.total = r.total || 0;
      state.items = r.items || [];
      render();
      els.status.textContent = '第 ' + r.page + ' 页 / 共 ' + Math.max(1, Math.ceil(state.total / state.size)) + ' 页 · 命中 ' + state.total + ' 条';
    });
  }

  function itemHtml(it) {
    var badge = KIND_BADGE[it.kind] || '#666';
    var name = KIND_NAMES[it.kind] || it.kind;
    var src = (it.src_db || '').replace('.db', '');
    var head = esc(it.session_name || it.title || '');
    var body = esc((it.content || '').slice(0, 240));
    return '<div class="zfidata-item" data-id="' + it.id + '" style="border:1px solid #232c38;border-radius:10px;padding:9px 12px;margin-bottom:8px;cursor:pointer;background:#171e28;">' +
      '<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:5px;">' +
        '<span style="background:' + badge + '22;color:' + badge + ';border-radius:5px;padding:1px 8px;font-size:11.5px;">' + name + '</span>' +
        '<span style="color:#8b96a5;font-size:11.5px;">' + esc(it.created_str || '') + '</span>' +
        (it.session_name ? '<span style="color:#6d7887;font-size:11.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:200px;">💬 ' + head + '</span>' : '') +
        '<span style="color:#55606e;font-size:11px;margin-left:auto;">' + esc(src) + '</span>' +
      '</div>' +
      '<div class="zfidata-snippet" style="color:#c3cbd6;line-height:1.65;white-space:pre-wrap;word-break:break-word;">' + body + '</div>' +
      '<div class="zfidata-full" style="display:none;color:#e6ebf2;line-height:1.75;white-space:pre-wrap;word-break:break-word;border-top:1px dashed #2a3542;margin-top:7px;padding-top:7px;"></div>' +
    '</div>';
  }

  function render() {
    if (!state.items.length) {
      els.list.innerHTML = '<div style="text-align:center;color:#6d7887;padding:40px 0;">没有匹配的馆藏。换个关键词试试？</div>';
      return;
    }
    els.list.innerHTML = state.items.map(itemHtml).join('');
    Array.prototype.forEach.call(els.list.querySelectorAll('.zfidata-item'), function (el) {
      el.addEventListener('click', function () {
        var full = el.querySelector('.zfidata-full');
        if (full.style.display === 'block') { full.style.display = 'none'; return; }
        apiGet('/api/idata/item?id=' + el.dataset.id, function (r) {
          if (!r.ok || !r.item) { full.textContent = '（详情获取失败）'; }
          else { full.textContent = r.item.content || ''; }
          full.style.display = 'block';
        });
      });
    });
  }

  function toggleStats() {
    if (els.statsBar.style.display !== 'none' && els.statsBar.dataset.loaded) {
      els.statsBar.style.display = 'none';
      return;
    }
    apiGet('/api/idata/stats', function (r) {
      if (!r.ok) { els.status.textContent = '统计失败：' + (r.err || '?'); return; }
      var parts = Object.keys(r.by_kind || {}).map(function (k) {
        return KIND_NAMES[k] + ' ' + r.by_kind[k];
      });
      var srcs = Object.keys(r.by_src || {}).map(function (k) {
        return k.replace('.db', '') + ' ' + r.by_src[k];
      });
      els.statsBar.innerHTML = '<b style="color:#dde3ea;">馆藏 ' + r.total + ' 条</b>　' +
        esc(parts.join(' · ')) + '<br><span style="opacity:.75;">来源：' + esc(srcs.join(' · ')) +
        '　建馆：' + esc(new Date(Number((r.meta && r.meta.built_at) || 0)).toLocaleString()) + '</span>';
      els.statsBar.style.display = 'block';
      els.statsBar.dataset.loaded = '1';
    });
  }

  function syncNow() {
    els.syncBtn.disabled = true;
    els.status.textContent = '增量同步中（含外部源，首次较慢）…';
    fetch('/api/idata/rebuild', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ confirmed: 'true' })
    }).then(function (r) { return r.json(); }).then(function (r) {
      els.syncBtn.disabled = false;
      if (!r.ok) { els.status.textContent = '同步失败：' + ((r.err || '').slice(0, 120)); return; }
      els.status.textContent = '同步完成：' + (r.tail && r.tail.length ? r.tail[r.tail.length - 1] : '');
      els.statsBar.dataset.loaded = '';
      els.statsBar.dataset.view = '';
      if (els.statsBar.style.display !== 'none') toggleStats();
    }).catch(function (e) {
      els.syncBtn.disabled = false;
      els.status.textContent = '同步失败：' + e;
    });
  }

  window.ZFIdata = {
    onOpen: function (body) {
      state.open = true;
      if (!root || root !== body) mount(body);
      load();
    },
    onClose: function () { state.open = false; }
  };
})();
