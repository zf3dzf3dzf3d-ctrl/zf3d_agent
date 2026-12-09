/* zf-app-idwatch.js — i数据 · 钉住网站数据点（用户令 2026-12-03）
   接口真源：server/routes/mixin_idwatch.py（/api/idwatch/list|detail|save|refresh|delete）
   与「i数据馆」(zf-app-idata.js, /api/idata/*) 完全无关——本 App 专管钉网站抓数据。
   暴露 window.ZFIdwatch = { onOpen(body), onClose() } 供 Dock 挂载。 */
(function () {
  'use strict';
  if (window.ZFIdwatch) return;

  var state = { list: [], open: false, cur: null, curDetail: null, loading: false };
  var root = null, els = {};

  function api(url, opt, cb) {
    fetch(url, opt || {}).then(function (r) { return r.json(); }).then(cb)
      .catch(function (e) { cb({ ok: false, err: String(e) }); });
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  function toast(msg, ok) {
    try {
      var t = document.createElement('div');
      t.textContent = msg;
      t.style.cssText = 'position:fixed;z-index:99999;left:50%;top:60px;transform:translateX(-50%);' +
        'background:' + (ok === false ? '#7a2718' : '#1d3a2a') + ';color:#fff;padding:8px 16px;border-radius:8px;font-size:13px;';
      document.body.appendChild(t);
      setTimeout(function () { t.remove(); }, 2600);
    } catch (e) { }
  }

  function mount(body) {
    root = body;
    body.innerHTML =
      '<div style="flex:1;display:flex;flex-direction:column;min-width:0;background:#141a22;color:#dde3ea;font-size:13px;">' +
        '<div style="padding:10px 12px;border-bottom:1px solid #232c38;display:flex;gap:8px;align-items:center;flex-wrap:wrap;">' +
          '<b style="font-size:14px;">📌 i数据 · 钉住网站数据</b>' +
          '<span style="flex:1"></span>' +
          '<button id="zfiwAdd" style="background:#2563eb;border:none;color:#fff;border-radius:8px;padding:6px 12px;cursor:pointer;">➕ 钉一个网站</button>' +
          '<button id="zfiwReload" style="background:#232c38;border:none;color:#dde3ea;border-radius:8px;padding:6px 12px;cursor:pointer;">刷新列表</button>' +
        '</div>' +
        '<div id="zfiwMain" style="flex:1;overflow:auto;padding:12px;"></div>' +
      '</div>';
    els.main = body.querySelector('#zfiwMain');
    body.querySelector('#zfiwAdd').addEventListener('click', showAddForm);
    body.querySelector('#zfiwReload').addEventListener('click', function () { load(); });
    load();
  }

  /* ---------- 列表 ---------- */
  function load() {
    els.main.innerHTML = '<div style="color:#9aa4b2;padding:20px;">加载中…</div>';
    api('/api/idwatch/list', null, function (r) {
      if (!r.ok) { els.main.innerHTML = '<div style="color:#e07a7a;padding:20px;">读取失败：' + esc(r.err) + '</div>'; return; }
      state.list = r.list || [];
      if (!state.list.length) {
        els.main.innerHTML =
          '<div style="color:#9aa4b2;padding:28px;text-align:center;line-height:2;">' +
          '还没有钉住任何网站。<br>点右上角「➕ 钉一个网站」，把你想盯的网页和数据点（如 价格/汇率/标题）钉在这里，' +
          '以后一键刷新看最新值。</div>';
        return;
      }
      els.main.innerHTML = state.list.map(function (s) {
        var vals = s.last_values || {}, prev = s.prev_values || {};
        var valHtml = Object.keys(vals).length
          ? Object.keys(vals).map(function (k) {
              var v = vals[k], pv = prev[k];
              var arrow = '';
              if (pv != null && String(pv) !== String(v)) arrow = ' <span style="color:#e8b04a;">(上次:' + esc(pv) + ')</span>';
              return '<div style="padding:3px 0;"><span style="color:#8ab4f8;">' + esc(k) + '</span> = <b>' + esc(v) + '</b>' + arrow + '</div>';
            }).join('')
          : '<div style="color:#9aa4b2;">尚无数据，点「刷新」抓一次</div>';
        var okColor = s.last_ok === true ? '#7dd3a0' : (s.last_ok === false ? '#e07a7a' : '#9aa4b2');
        return '<div style="border:1px solid #2a3542;border-radius:10px;padding:10px 12px;margin-bottom:10px;">' +
          '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">' +
            '<b style="font-size:14px;">' + esc(s.name) + '</b>' +
            '<span style="color:' + okColor + ';font-size:12px;">' + (s.last_ok === true ? '●正常' : (s.last_ok === false ? '●异常' : '●未抓')) + '</span>' +
            '<span style="color:#667;">' + esc(s.last_ts || '') + '</span>' +
            '<span style="flex:1"></span>' +
            '<button data-act="refresh" data-id="' + esc(s.id) + '" style="background:#1d3a2a;border:none;color:#7dd3a0;border-radius:6px;padding:4px 10px;cursor:pointer;">🔄 刷新</button>' +
            '<button data-act="detail" data-id="' + esc(s.id) + '" style="background:#232c38;border:none;color:#8ab4f8;border-radius:6px;padding:4px 10px;cursor:pointer;">详情</button>' +
            '<button data-act="del" data-id="' + esc(s.id) + '" style="background:#3a1d1d;border:none;color:#e07a7a;border-radius:6px;padding:4px 10px;cursor:pointer;">删除</button>' +
          '</div>' +
          '<div style="color:#667;font-size:12px;margin:4px 0;word-break:break-all;">' + esc(s.url) + '</div>' +
          '<div style="border-top:1px dashed #2a3542;margin-top:6px;padding-top:6px;">' + valHtml + '</div>' +
        '</div>';
      }).join('');
      els.main.querySelectorAll('button[data-act]').forEach(function (b) {
        b.addEventListener('click', function () {
          var id = b.dataset.id;
          if (b.dataset.act === 'refresh') refresh(id, b);
          else if (b.dataset.act === 'detail') detail(id);
          else if (b.dataset.act === 'del') del(id);
        });
      });
    });
  }

  function refresh(id, btn) {
    if (btn) { btn.disabled = true; btn.textContent = '抓取中…'; }
    api('/api/idwatch/refresh', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ id: id })
    }, function (r) {
      if (btn) { btn.disabled = false; btn.textContent = '🔄 刷新'; }
      if (!r.ok) { toast('刷新失败：' + (r.err || '?'), false); return; }
      var s = r.snap || {};
      if (s.ok) toast('抓取成功 ' + (s.ms || 0) + 'ms');
      else toast('抓到了但有问题：' + Object.keys(s.point_errs || {}).join('、') + (s.err ? ' / ' + s.err : ''), false);
      load();
    });
  }

  function detail(id) {
    api('/api/idwatch/detail?id=' + encodeURIComponent(id), null, function (r) {
      if (!r.ok) { toast('详情读取失败：' + (r.err || '?'), false); return; }
      var s = r.site || {}, hist = r.history || [];
      var ptsHtml = (s.points || []).map(function (p) {
        return '<div style="padding:2px 0;"><span style="color:#8ab4f8;">' + esc(p.name) + '</span> ← 正则 <code style="color:#e8b04a;">' + esc(p.regex) + '</code></div>';
      }).join('') || '<div style="color:#9aa4b2;">无数据点</div>';
      var histHtml = hist.slice().reverse().slice(0, 20).map(function (h) {
        var vs = Object.keys(h.values || {}).map(function (k) { return k + '=' + h.values[k]; }).join(' | ');
        return '<div style="padding:3px 0;border-bottom:1px dashed #232c38;">' +
          '<span style="color:#667;">' + esc(h.ts) + '</span> ' +
          (h.ok ? '<span style="color:#7dd3a0;">✓</span> ' : '<span style="color:#e07a7a;">✗</span> ') +
          '<span>' + esc(vs || h.err || '') + '</span></div>';
      }).join('') || '<div style="color:#9aa4b2;">无历史</div>';
      els.main.innerHTML =
        '<div style="display:flex;align-items:center;gap:8px;margin-bottom:10px;">' +
          '<button id="zfiwBack" style="background:#232c38;border:none;color:#dde3ea;border-radius:6px;padding:4px 12px;cursor:pointer;">← 返回列表</button>' +
          '<b style="font-size:15px;">' + esc(s.name) + '</b>' +
        '</div>' +
        '<div style="border:1px solid #2a3542;border-radius:10px;padding:10px 12px;margin-bottom:10px;">' +
          '<div style="color:#667;font-size:12px;word-break:break-all;">' + esc(s.url) + '</div>' +
          '<div style="margin-top:6px;">' + ptsHtml + '</div>' +
        '</div>' +
        '<b style="font-size:13px;">历史快照（最近 ' + Math.min(hist.length, 20) + ' 条）</b>' +
        '<div style="border:1px solid #2a3542;border-radius:10px;padding:10px 12px;margin-top:6px;">' + histHtml + '</div>';
      els.main.querySelector('#zfiwBack').addEventListener('click', function () { load(); });
    });
  }

  function del(id) {
    /* 【自有弹窗统一】原生 confirm → ConfirmDialog（异步），不可用时回落原生 */
    var delMsg = '确定删除这个钉住的网站及其全部历史？';
    var delOk = window.ConfirmDialog
      ? ConfirmDialog.confirm({ title: '删除确认', message: delMsg, danger: true, okText: '删除', cancelText: '取消' })
      : _dlgConfirm(delMsg);
    delOk.then(function (ok) {
      if (!ok) return;
      api('/api/idwatch/delete', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: id, confirmed: 'true' })
      }, function (r) {
        if (!r.ok) { toast('删除失败：' + (r.err || '?'), false); return; }
        toast('已删除');
        load();
      });
    });
  }

  /* ---------- 新建/编辑表单 ---------- */
  function showAddForm() {
    els.main.innerHTML =
      '<div style="display:flex;align-items:center;gap:8px;margin-bottom:10px;">' +
        '<button id="zfiwBack" style="background:#232c38;border:none;color:#dde3ea;border-radius:6px;padding:4px 12px;cursor:pointer;">← 返回列表</button>' +
        '<b>钉一个新网站</b>' +
      '</div>' +
      '<div style="border:1px solid #2a3542;border-radius:10px;padding:12px;">' +
        '<div style="color:#9aa4b2;line-height:1.8;margin-bottom:10px;">' +
          '填网址 + 想盯的数据点（数据点 = 名字 + 正则表达式，默认在页面纯文本上找，捕获组1为值）。' +
          '不会写正则没关系：先只填网址保存，点「刷新」后把抓到的页面文本发给 AI，让 AI 帮你写规则。' +
        '</div>' +
        '<label>备忘名</label>' +
        '<input id="zfiwName" placeholder="如：金价·某网站" style="width:100%;box-sizing:border-box;background:#0e1319;border:1px solid #2a3542;border-radius:8px;color:#dde3ea;padding:7px 10px;outline:none;margin:2px 0 8px;" />' +
        '<label>网址（http/https）</label>' +
        '<input id="zfiwUrl" placeholder="https://example.com/page" style="width:100%;box-sizing:border-box;background:#0e1319;border:1px solid #2a3542;border-radius:8px;color:#dde3ea;padding:7px 10px;outline:none;margin:2px 0 8px;" />' +
        '<label>数据点（可选，一行一个：名字 = 正则）</label>' +
        '<textarea id="zfiwPts" rows="4" placeholder="价格 = \\d+\\.\\d+' + "'" + '"' +
          ' style="width:100%;box-sizing:border-box;background:#0e1319;border:1px solid #2a3542;border-radius:8px;color:#dde3ea;padding:7px 10px;outline:none;margin:2px 0 8px;font-family:monospace;"></textarea>' +
        '<div style="display:flex;gap:8px;margin-top:8px;">' +
          '<button id="zfiwSave" style="background:#2563eb;border:none;color:#fff;border-radius:8px;padding:7px 16px;cursor:pointer;">保存并钉住</button>' +
        '</div>' +
        '<div id="zfiwSaveMsg" style="margin-top:8px;color:#9aa4b2;"></div>' +
      '</div>';
    els.main.querySelector('#zfiwBack').addEventListener('click', function () { load(); });
    els.main.querySelector('#zfiwSave').addEventListener('click', function () {
      var name = els.main.querySelector('#zfiwName').value.trim();
      var url = els.main.querySelector('#zfiwUrl').value.trim();
      var ptsRaw = els.main.querySelector('#zfiwPts').value.trim();
      if (!url) { toast('网址必填', false); return; }
      var id = ('iw-' + url.replace(/^https?:\/\//, '').replace(/[^0-9A-Za-z\u4e00-\u9fa5_\-]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 30)) || ('iw-' + Date.now());
      var points = ptsRaw ? ptsRaw.split('\n').map(function (line) {
        var m = line.split('=');
        if (m.length < 2) return null;
        var nm = m.shift().trim(), rx = m.join('=').trim();
        return (nm && rx) ? { name: nm, regex: rx } : null;
      }).filter(Boolean) : [];
      var msg = els.main.querySelector('#zfiwSaveMsg');
      msg.textContent = '保存中…';
      api('/api/idwatch/save', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: id, name: name || id, url: url, points: points, confirmed: 'true' })
      }, function (r) {
        if (!r.ok) { msg.textContent = '保存失败：' + (r.err || '?'); return; }
        toast('已钉住：' + (name || id));
        load();
      });
    });
  }

  window.ZFIdwatch = {
    onOpen: function (body) {
      state.open = true;
      mount(body);
    },
    onClose: function () { state.open = false; }
  };
})();
