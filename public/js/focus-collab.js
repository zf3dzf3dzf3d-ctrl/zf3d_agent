/* ================================================================================
 * 【专注模式·协作对话流置顶 · charlie 2026-12-01】用户令：
 * 「i专注模式，这个协作对话流应该在左侧项目的最上面，一个单独的协作对话流，
 *   然后右边文字就是他自己内部的文字，下面是输入框，和普通对话类似」
 *
 * 实现（纯增量，零改动 app-focus-mode.js 现有逻辑）：
 *  - 左栏 #zfSessList 最顶插固定条目「🤝 协作对话流」（自愈式挂载：refreshSess
 *    若整表重建把条目清掉，3s 心跳自动补回最顶）
 *  - 点击条目 → 舞台(#zfStage)内叠加协作流视图（z-index 高于已上台对话）：
 *    头部=组选择器+活跃状态；中部=组内流水（says/injects/notes/dones/user 按时间混排）
 *    【v9 2026-12-05·用户令「发送已经不要的功能了」】底部输入框+发送钮整体移除，
 *    专注模式协作对话流=纯只读流水视图（用户发言仍经 user_log 只读回流展示）
 *  - 【v8 2026-12-04·charlie·#2 统一UI单一稳定版（方案F·用户拍板）】协作流不再用
 *    v7 右上角小窗，改为舞台(#zfStage)全屏视图（absolute inset:0、z-index:5 盖台上
 *    对话、消息列左右 10% padding 与全屏对话体同款对齐）；右上角「← 返回会话」退出；
 *    ensureView 幂等挂载 + watchStage 每2s舞台互斥自愈（普通会话上台协作流让位，
 *    再点条目恢复）；app-focus-mode 旧 hostBox 自动收窗互斥已删（b267ad84）
 *  - 数据源：GET /api/plugin/collab/groups（组列表）+ GET /api/plugin/collab/feed
 *    （增量水位）+ GET /api/plugin/collab/user_log（用户发言回流）
 * ================================================================================ */
(function () {
  'use strict';
  if (window.ZFFocusCollab) return; // 防重入
  var API = '/api/plugin/collab/';
  var LS_TEAM = 'zfFocusCollabTeam';
  var TICK_MS = 3000;
  var MSG_MAX = 200;

  var entry = null;        // 左栏置顶条目
  var view = null;         // 舞台叠加视图
  var team = '';           // 当前组
  var water = 0;           // feed 增量水位
  var seen = {};           // 消息去重 key 集合
  var userSeen = {};       // user_log seq 去重
  var visible = false;     // 视图是否正在显示
  var stick = true;        // 滚动吸附（在底部才自动滚）
  var tickTimer = null;
  /* 【v2 成员状态徽标 · charlie 2026-12-01】当前组成员状态映射 + 状态配色 */
  var curMembers = {};     // { 代号: working|standby|offline }
  var STATUS_COL = { working: '#63d68d', standby: '#e8b64c', offline: '#7a8496' };

  function $ (s, r) { return (r || document).querySelector(s); }
  function esc (x) { return String(x == null ? '' : x).replace(/[<>&"]/g, ''); }
  function toast (m) { try { if (typeof window.toast === 'function') window.toast(m); else _dlgAlert(m); } catch (e) {} }
  function fmtTs (t) {
    try {
      if (!t) return '';
      var d = new Date(t * 1000), p = function (n) { return String(n).padStart(2, '0'); };
      return p(d.getHours()) + ':' + p(d.getMinutes());
    } catch (e) { return ''; }
  }
  function parseTsStr (s) {
    try { var t = new Date(String(s).replace(' ', 'T')); var v = t.getTime() / 1000; return isFinite(v) ? v : 0; } catch (e) { return 0; }
  }

  /* ---------------- 左栏置顶条目（自愈挂载） ---------------- */
  function ensureEntry () {
    var list = $('#zfSessList');
    if (!list) return null;
    /* 【#6 2026-12-04·alpha】协作对话流条目常驻：app-focus-mode refreshSess 每 1.5s
       对列表整表清空重建（列表置空再重建的写法）会摘走条目，3s 心跳才补回 → 用户观感「偶尔消失偶尔出现」。
       改用 MutationObserver：列表一被重建/条目被移走立即原位补回顶部，与心跳自愈双保险，
       视觉上恒常驻不闪。 */
    try {
      if (!list._zcEntryObs) {
        var eObs = new MutationObserver(function () {
          var lst = $('#zfSessList');
          if (lst && (!entry || !entry.isConnected)) {
            ensureEntry();
            if (entry) lst.insertBefore(entry, lst.firstChild);
          }
        });
        eObs.observe(list, { childList: true });
        list._zcEntryObs = eObs;
      }
    } catch (eEO) {}
    if (entry && entry.isConnected) {
      if (list.firstElementChild !== entry) list.insertBefore(entry, list.firstChild); // 保持恒顶
      return entry;
    }
    entry = document.createElement('div');
    entry.className = 'zf-sess-item zf-collab-entry';
    entry.id = 'zfCollabEntry';
    entry.innerHTML = '<span class="zf-sess-ico">🤝</span>'
      + '<span class="zf-sess-name">协作对话流</span>'
      + '<span class="zf-collab-badge" style="margin-left:auto;font-size:10px;color:var(--text-3,#8fa3c8);"></span>';
    entry.title = '协作组内部对话流（多组时可切换）';
    /* 【#7 2026-12-04·alpha v7.1】点协作条目=只开右上常驻小窗；v7 已废舞台互斥
       （不再自动切下台已上台对话、不抢舞台）。反方向互斥（普通会话上台→自动收小窗）
       由 app-focus-mode.js hostBox 内 ZFFocusCollab.close() 负责，本文件不重复做。
       【v7.1 修复·charlie 互审行级证据】原此处 `if (hostBoxId != null) unhost()` 引用的
       hostBoxId/unhost 是 app-focus-mode.js 闭包私有变量，本文件独立 'use strict' IIFE
       内求值必抛 ReferenceError 被 catch 静默吞掉（永不生效的死代码），已删除。 */
    entry.addEventListener('click', function () {
      open();
    });
    list.insertBefore(entry, list.firstChild);
    return entry;
  }

  /* ---------------- 舞台全屏视图 ---------------- */
  /* 【v8 单一稳定版 2026-12-04·用户拍板「方案F：全屏对话体同款，全场一致」】
     收敛四种并存 UI（右上28%小窗/主面板/舞台叠加历史版/派窗渲染）为一种：
     专注模式内协作流 = 舞台全屏视图（absolute inset:0 挂 #zfStage，z-index:5 盖住上台对话 z-index:2），
     消息列左右 10% padding 对齐专注模式对话体裁定（focus-mode.css v15 硬兜底同款），
     墨黑实底 var(--bg)、纸白透底跟随主题；圆角/阴影/边框全去除（全屏铺满无需窗感）。
     舞台视图互斥：普通会话上台自动让位（恢复 watchStage，v7 曾删——小窗形态才不需要），
     点左栏「🤝 协作对话流」条目随时再开。 */
  function ensureView () {
    var stage = $('#zfStage');
    if (!stage) return null;
    if (view && view.isConnected) return view;
    view = document.createElement('div');
    view.id = 'zfCollabView';
    view.style.cssText = 'position:absolute;left:0;top:0;right:0;bottom:0;' +
      'z-index:5;display:none;flex-direction:column;background:var(--bg,#10141f);overflow:hidden;';
    view.innerHTML =
      '<div class="zc-head" style="flex:0 0 auto;padding:12px 10% 10px;border-bottom:1px solid var(--line,#2a3550);display:flex;align-items:center;gap:10px;">'
      + '  <span style="font-size:13px;">🤝 协作对话流</span>'
      + '  <select class="zc-team" style="max-width:46%;background:var(--bg-2,#161d2e);color:var(--text-1,#dde6f5);border:1px solid var(--line,#2a3550);border-radius:6px;padding:3px 6px;font-size:11px;outline:none;"></select>'
      + '  <span class="zc-members" style="display:inline-flex;align-items:center;flex-wrap:wrap;min-width:0;max-width:40%;overflow:hidden;"></span>'
      + '  <span class="zc-live" style="margin-left:auto;font-size:10px;color:var(--text-3,#8fa3c8);"></span>'
      + '</div>'
      /* 【v6 回到底部箭头 2026-12-03·alpha 用户令「向下箭头应该在文本居中的位置下面，然后微微有空隙和下方」】
         .zc-bodywrap（position:relative）包裹滚动列与按钮：▼ 是滚动列的「兄弟」而非子节点——
         absolute 放滚动容器内部会随内容滚走，放包裹层才钉得住可视区；
         left:50% = 水平居中于文本列；bottom:14px = 悬在最后一条消息下方、
         文本列底边内缩 14px，与下方留隙；远离底部 >120px 才浮现，点击回底 */
      + '<div class="zc-bodywrap" style="flex:1 1 auto;position:relative;display:flex;min-height:0;">'
      + '  <div class="zc-body" style="flex:1 1 auto;overflow-y:auto;padding:12px 10% 14px;"></div>'
      + '  <div class="zc-bottom" title="回到底部" style="position:absolute;left:50%;bottom:14px;transform:translateX(-50%);z-index:6;display:none;width:30px;height:30px;border-radius:50%;border:1px solid var(--line,#2a3550);background:var(--bg-2,#161d2e);color:var(--text-2,#c6d4ee);font-size:13px;line-height:1;align-items:center;justify-content:center;cursor:pointer;box-shadow:0 2px 8px rgba(0,0,0,.4);">▼</div>'
      + '</div>';
      /* 【v9 移除发送区 2026-12-05·用户令「把发送去掉，已经不要的功能了，协作对话流不需要发送了，发送框也去掉」】
         原 .zc-inputrow 整块删除（textarea.zc-in 输入框 + button.zc-send 纸飞机发送钮），
         关联 click/keydown 绑定与 send()/RISK 函数一并移除——专注模式协作对话流=纯只读流水视图 */
    stage.appendChild(view);
    $('.zc-team', view).addEventListener('change', function () {
      team = this.value;
      try { localStorage.setItem(LS_TEAM, team); } catch (e) {}
      water = 0; seen = {}; userSeen = {};
      var body = $('.zc-body', view); body.innerHTML = '';
      fullLoad();
      /* 【v2】换组后重拉 groups 刷新成员状态映射/头部成员条 */
      pickTeam(function (b2, gs2) { fillTeamSel(gs2); });
    });
    var body = $('.zc-body', view);
    var btnBottom = $('.zc-bottom', view);
    /* 【v5】远离底部 >120px 浮现 ▼；点击回底并恢复吸附 */
    function syncBottomBtn () {
      var far = body.scrollHeight - body.scrollTop - body.clientHeight > 120;
      btnBottom.style.display = far ? 'flex' : 'none';
    }
    btnBottom.addEventListener('click', function () {
      stick = true;
      body.scrollTop = body.scrollHeight;
      syncBottomBtn();
    });
    body.addEventListener('scroll', function () {
      stick = body.scrollHeight - body.scrollTop - body.clientHeight < 60;
      syncBottomBtn();
    });
    return view;
  }

  /* ---------------- 数据拉取 ---------------- */
  function fetchJSON (url, opts) {
    return fetch(url, opts).then(function (r) { return r.json(); });
  }
  function pickTeam (cb) {
    fetchJSON(API + 'groups').then(function (j) {
      if (!j || !j.ok) return cb('', []);
      var gs = (j.groups || []).slice().sort(function (a, b) { return (b.latest_act || 0) - (a.latest_act || 0); });
      cb(gs.length ? gs[0].team_id : '', gs);
    }).catch(function () { cb('', []); });
  }

  /* 【v2】组切换时同步成员状态映射（代号→working/standby/offline），驱动消息行状态点 */
  function syncMembers (gs) {
    curMembers = {};
    var g = (gs || []).find(function (x) { return x.team_id === team; });
    if (!g) return;
    Object.keys(g.members || {}).forEach(function (k) {
      var m = g.members[k];
      if (m && m.status) curMembers[k] = m.status;
    });
    renderMemberBar();
  }

  /* 【v2】头部成员条：每位成员「色点+代号」，随状态换色 */
  function renderMemberBar () {
    if (!view || !view.isConnected) return;
    var bar = $('.zc-members', view);
    if (!bar) return;
    var keys = Object.keys(curMembers);
    bar.innerHTML = keys.length
      ? keys.map(function (k) {
          var st = curMembers[k];
          var col = STATUS_COL[st] || '#7a8496';
          return '<span title="' + esc(k + ' · ' + st) + '" style="display:inline-flex;align-items:center;gap:3px;margin-right:8px;font-size:10px;color:var(--text-3,#8fa3c8);white-space:nowrap;">'
            + '<span style="width:6px;height:6px;border-radius:50%;background:' + col + ';display:inline-block;"></span>'
            + esc(k) + '</span>';
        }).join('')
      : '';
  }

  function fillTeamSel (gs) {
    if (!view) return;
    var sel = $('.zc-team', view);
    var cur = team;
    sel.innerHTML = gs.length
      ? gs.map(function (g) {
          var gid = g.team_id || '';
          var label = g.task || ('组 ' + gid.slice(-6));
          return '<option value="' + esc(gid) + '">' + esc(label) + '</option>';
        }).join('')
      : '<option value="">（暂无活跃协作组）</option>';
    if (cur && gs.some(function (g) { return g.team_id === cur; })) sel.value = cur;
    var live = $('.zc-live', view);
    if (live) live.textContent = gs.length ? (gs.length + ' 个组') : '无组';
    syncMembers(gs);
  }

  function msgKey (kind, m) {
    return kind + '|' + Math.round((m.ts || 0) * 1000) + '|' + (m.codename || m.by || m.from || m.seq || '') + '|' + String(m.text || m.body || '').slice(0, 24);
  }

  /* 【v2-B 头像色块】按代号哈希生成头像色（用户固定金色） */
  function avatarCol (name) {
    var s = String(name || ''), n = 0;
    for (var i = 0; i < s.length; i++) n = (n * 31 + s.charCodeAt(i)) >>> 0;
    return 'hsl(' + (n % 360) + ',55%,55%)';
  }

  function renderMsg (body, kind, m) {
    var who = m.codename || m.by || m.from || '';
    var conf = {
      say:    { icon: '💬', name: '播报', col: '#aab8d8' },
      inject: { icon: '⚡', name: '插话', col: '#e8b64c' },
      note:   { icon: '📌', name: '便签', col: '#5fd0e8' },
      done:   { icon: '✅', name: '完成', col: '#63d68d' },
      user:   { icon: '👤', name: '用户', col: '#ffd76e' }
    }[kind] || { icon: '💬', name: kind, col: '#aab8d8' };
    var el = document.createElement('div');
    var isUser = kind === 'user';
    /* 【v5 间距 2026-12-03·alpha 用户令「上面全部堆到一块了」】10px→14px 拉开条目层次；padding-left 防头像色块贴左被滚动容器裁切 */
    el.style.cssText = 'margin-bottom:14px;padding-left:2px;max-width:84%;' + (isUser ? 'margin-left:auto;' : '');
    var toTxt = '';
    if (kind === 'say' && m.to && m.to.length) toTxt = '→ ' + m.to.join(',');
    if (kind === 'inject' && m.to) toTxt = '→ ' + m.to;
    /* 【v2】成员状态色点：组内成员才有（working/standby/offline），组外系统消息不带 */
    var stDot = '';
    var st = curMembers[who];
    if (who && st) {
      stDot = '<span title="' + esc(st) + '" style="width:7px;height:7px;border-radius:50%;background:' + (STATUS_COL[st] || '#7a8496') + ';display:inline-block;flex:0 0 auto;"></span>';
    }
    el.innerHTML =
      '<div style="font-size:10px;color:var(--text-3,#8fa3c8);margin-bottom:3px;display:flex;gap:6px;align-items:baseline;">'
      + '<b style="color:' + conf.col + ';">' + esc(conf.icon + ' ' + (who || conf.name)) + '</b>'
      + stDot
      + '<span>' + conf.name + '</span>'
      + (toTxt ? '<span style="opacity:.75;">' + esc(toTxt) + '</span>' : '')
      + '<span style="margin-left:auto;">' + esc(m.ts ? fmtTs(m.ts) : String(m.ts_str || '').slice(11, 16)) + '</span>'
      + '</div>'
      + '<div style="display:flex;gap:6px;align-items:flex-start;' + (isUser ? 'flex-direction:row-reverse;' : '') + '">'
      /* 【v2-B】头像色块：12px 圆角方，首字/图标居中；用户用金色 */
      + '<span style="flex:0 0 auto;width:18px;height:18px;border-radius:5px;background:' + (isUser ? '#ffd76e' : avatarCol(who || conf.name)) + ';color:#10141f;font-size:11px;font-weight:600;display:inline-flex;align-items:center;justify-content:center;">'
      + (isUser ? '👤' : esc((who || conf.name).charAt(0).toUpperCase())) + '</span>'
      + '<div class="zc-txt" style="background:var(--bg-2,#161d2e);border:1px solid var(--line,#2a3550);border-radius:10px;padding:7px 10px;font-size:12px;line-height:1.55;color:var(--text-1,#dde6f5);white-space:pre-wrap;word-break:break-word;' + (isUser ? 'border-color:rgba(255,215,110,.45);' : '') + '"></div>'
      + '</div>';
    $('.zc-txt', el).textContent = String(m.text || m.body || '').slice(0, 4000);
    body.appendChild(el);
    while (body.children.length > MSG_MAX) body.removeChild(body.firstChild);
    return el;
  }

  function mergeItem (body, kind, m) {
    var k = msgKey(kind, m);
    if (seen[k]) return;
    seen[k] = 1;
    markNew(); // 【v2-C】拉到新消息：恢复快档轮询
    var tmp = document.createElement('div');
    renderMsg(tmp, kind, m); // 先渲染到临时容器取节点
    var node = tmp.firstChild;
    if (!node) return;
    // 按 ts 插到正确位置（流水整体按时间升序）
    var ts = m.ts || parseTsStr(m.ts_str);
    var kids = body.children, inserted = false;
    for (var i = kids.length - 1; i >= 0; i--) {
      var kt = kids[i]._zcTs || 0;
      if (kt <= ts) { body.insertBefore(node, kids[i].nextSibling); inserted = true; break; }
    }
    if (!inserted) body.insertBefore(node, body.firstChild);
    /* 【v5 间距】历史节点是旧 10px 间距渲染的，插入时把前一条补齐为 14px，整列间距一致 */
    var _pv = node.previousSibling;
    if (_pv) _pv.style.marginBottom = '14px';
    node._zcTs = ts;
    while (body.children.length > MSG_MAX) body.removeChild(body.firstChild);
  }

  function applyFeed (j) {
    if (!j || !j.ok || !view) return;
    water = j.server_ts || water;
    var body = $('.zc-body', view);
    var arr = [];
    /* 【防重复 2026-12-01】用户发言会同时出现在 feed.says(codename=_user) 和 user_log 里，
       统一由 user_log 通道渲染，这里过滤 _user，避免双份 */
    (j.says || []).forEach(function (m) { if ((m.codename || '') === '_user') return; arr.push({ ts: m.ts, kind: 'say', m: m }); });
    (j.injects || []).forEach(function (m) { arr.push({ ts: m.ts, kind: 'inject', m: m }); });
    (j.notes || []).forEach(function (m) { arr.push({ ts: m.ts, kind: 'note', m: m }); });
    (j.dones || []).forEach(function (m) { arr.push({ ts: m.ts, kind: 'done', m: m }); });
    arr.sort(function (a, b) { return (a.ts || 0) - (b.ts || 0); });
    arr.forEach(function (it) { mergeItem(body, it.kind, it.m); });
  }

  function applyUserLog (j) {
    if (!j || !j.ok || !view) return;
    var body = $('.zc-body', view);
    (j.items || []).forEach(function (m) {
      if (userSeen[m.seq]) return;
      userSeen[m.seq] = 1;
      mergeItem(body, 'user', { ts: parseTsStr(m.ts_str), ts_str: m.ts_str, codename: '用户', text: m.text || m.body || '' });
    });
  }

  function tickFeed () {
    if (!visible || !team) return;
    fetchJSON(API + 'feed?team=' + encodeURIComponent(team) + '&since=' + water)
      .then(function (j) { if (j && j.ok) { applyFeed(j); autoScroll(); $('.zc-live', view).textContent = '实时 · ' + fmtTs(j.now || (Date.now() / 1000)); } })
      .catch(function () { var l = $('.zc-live', view); if (l) l.textContent = '离线'; });
    fetchJSON(API + 'user_log?team=' + encodeURIComponent(team) + '&limit=30&offset=0')
      .then(function (j) { applyUserLog(j); autoScroll(); })
      .catch(function () {});
  }

  function fullLoad () {
    if (!team || !view) return;
    water = 0; seen = {}; userSeen = {};
    var live = $('.zc-live', view); if (live) live.textContent = '加载中…';
    fetchJSON(API + 'feed?team=' + encodeURIComponent(team) + '&since=0')
      .then(function (j) {
        if (!j || !j.ok) { if (live) live.textContent = '加载失败'; return; }
        applyFeed(j); autoScroll();
        if (live) live.textContent = '实时 · ' + fmtTs(j.now || (Date.now() / 1000));
      })
      .catch(function () { if (live) live.textContent = '离线'; });
    fetchJSON(API + 'user_log?team=' + encodeURIComponent(team) + '&limit=50&offset=0')
      .then(function (j) { applyUserLog(j); autoScroll(); })
      .catch(function () {});
  }

  function autoScroll () {
    if (!view) return;
    var body = $('.zc-body', view);
    if (stick) body.scrollTop = body.scrollHeight;
    /* 【v5】无论是否吸附都同步箭头显隐：不在底部 + 来新消息 → 浮现 ▼ */
    var b = $('.zc-bottom', view);
    if (b) b.style.display = (body.scrollHeight - body.scrollTop - body.clientHeight > 120) ? 'flex' : 'none';
  }

  /* ---------------- 开 / 合（v7：只认手动，去舞台互斥自动摘除） ---------------- */
  function open () {
    var stage = $('#zfStage');
    if (!stage) { toast('请先开启 i专注模式'); return; }
    ensureEntry();
    var v = ensureView();
    visible = true;
    v.style.display = 'flex';
    if (entry) entry.style.background = 'var(--bg-2,#161d2e)';
    stick = true;
    pickTeam(function (best, gs) {
      var saved = '';
      try { saved = localStorage.getItem(LS_TEAM) || ''; } catch (e) {}
      var valid = saved && gs.some(function (g) { return g.team_id === saved; });
      team = valid ? saved : best;
      fillTeamSel(gs);
      fullLoad();
    });
  }
  function close () {
    visible = false;
    if (view) view.style.display = 'none';
    if (entry) entry.style.background = '';
  }

  /* 【v8】头部右侧「← 返回会话」：全屏视图覆盖舞台，此钮=退出协作流回到原上台会话 */
  function ensureCloseBtn () {
    if (!view) return;
    if (view.querySelector('.zc-x')) return;
    var x = document.createElement('button');
    x.className = 'zc-x';
    x.textContent = '← 返回会话';
    x.title = '退出协作对话流，回到当前会话';
    x.style.cssText = 'flex:0 0 auto;margin-left:auto;background:transparent;border:1px solid var(--line,#2a3550);border-radius:6px;color:var(--text-2,#c6d4ee);cursor:pointer;font-size:11px;line-height:1;padding:5px 10px;';
    x.addEventListener('click', close);
    var head = view.querySelector('.zc-head');
    if (head) head.appendChild(x);
  }

  /* 【v9 移除发送区 2026-12-05·用户令「把发送去掉，已经不要的功能了」】
     原 send()/RISK 风险词拦截与 user_say POST 整块删除（配套输入框/发送钮已移除）；
     本视图降级为纯只读流水，用户发言经协作面板 feedstream 或后端 user_log 仍照常回流展示 */

  /* 【v8】恢复舞台互斥：普通会话上台 → 协作全屏视图让位（全屏形态下必须，避免覆盖对话）
     （v7 小窗形态曾删除；v8 回归全屏=舞台唯一前台，不再有「闪现」感——视图恒占满、切换即整屏交接） */
  function watchStage () {
    var stage = $('#zfStage');
    if (!stage) return;
    if (stage._zcObs) return;
    var obs = new MutationObserver(function () {
      if (!visible) return;
      var hasBox = stage.querySelector('.chatbox');
      if (hasBox) close(); // 普通对话上台，协作视图让位
    });
    obs.observe(stage, { childList: true, subtree: false });
    stage._zcObs = obs;
  }

/* ---------------- 心跳：条目自愈 + 徽标 + 视图保活 ---------------- */
  /* 【v8】恢复 watchStage 舞台互斥（全屏形态=舞台唯一前台，普通会话上台协作流让位；
     v7 小窗形态才需要手动开合。全屏切换即整屏交接，无 v6「闪现」感） */
  function tick () {
    var stage = $('#zfStage');
    if (!stage) { if (entry && entry.isConnected) entry.remove(); return; }
    watchStage();
    ensureEntry();
    ensureView();
    ensureCloseBtn();
    if (visible) tickFeed();
  }

  function badgeTick () {
    if (!entry || !entry.isConnected) return;
    fetchJSON(API + 'groups').then(function (j) {
      if (!j || !j.ok) return;
      var gs = j.groups || [];
      var working = 0;
      gs.forEach(function (g) { Object.keys(g.members || {}).forEach(function (k) { var m = g.members[k]; if (m && m.status === 'working') working++; }); });
      var b = entry.querySelector('.zf-collab-badge');
      if (b) b.textContent = gs.length ? (gs.length + '组' + (working ? ' · ' + working + '人中' : '')) : '';
      /* 【v2】顺带刷新当前组成员状态（不增加请求数，复用本次 groups 响应） */
      if (visible && team) syncMembers(gs);
    }).catch(function () {});
  }

  /* 【v2-C 通信降频】视图可见但持续无新消息时降频省流量，来新消息立即恢复快档 */
  var IDLE_LIMIT = 10 * 60 * 1000;   // 连续 10 分钟无新消息 → 降频
  var SLOW_MS = 10000;               // 慢档 10s
  var lastNewAt = Date.now();        // 最近一次拉到新消息的时刻
  var slowed = false;                // 是否处于慢档
  function markNew () {              // 拉到新消息时调用：恢复快档
    lastNewAt = Date.now();
    if (slowed) {
      slowed = false;
      clearInterval(tickTimer);
      tickTimer = setInterval(tick, TICK_MS);
    }
  }
  setInterval(function () {
    if (visible && !slowed && Date.now() - lastNewAt > IDLE_LIMIT) {
      slowed = true;
      clearInterval(tickTimer);
      tickTimer = setInterval(tick, SLOW_MS);
    }
  }, 30000);                         // 每 30s 检查一次是否该降频

  tickTimer = setInterval(tick, TICK_MS);
  setInterval(badgeTick, TICK_MS * 2);
  tick();

  window.ZFFocusCollab = { open: open, close: close, tick: tick };
})();
