/* ============================ chatbox-collab.js ============================
 * 多路协作通气·前端派出与落窗（策划案 v3.3 一期 #1/#2，用户令：单目录，无双目录副本）
 *
 * 职责：
 *   1. ZFCollab.dispatch(srcChat, n) —— 面板「👥 协作师」卡入口：
 *      POST /api/plugin/collab/dispatch 建组 → 拿 {team_id, members:[{codename,token,protocol_head}]}
 *      → 逐窗 App.createChatBox 开「协作师」窗 → 窗挂 _collabTeam/_collabCodename/_collabToken
 *      → 协议头作为首条派单消息注入输入框并发送（per-lane 无全局串号，v3.1 反驳师③裁决落实）。
 *   2. agent-02-loop-core.js 发请求时经 ZFCollab.markPayload(chat, payload) 把
 *      _collab_team/_collab_codename 带进 payload → db.js L668 提升到 body 顶层 →
 *      pool_worker.run_upstream 顶层 collab_hear_inject 生效（耳旁听 + L1 心跳）。
 *   3. 组色徽章 + 耳挡格 + say 涟漪的可视化入口（fx 部分一期内联在本文件，不单开文件）。
 *
 * 【v14 2026-11-28 charlie】面板可拖拽(标题栏pointer拖动/5px阈值防误触折叠) · z-index 99989→9590(低于i漫画9600) · 组tab序号化(组1/组2,hover见组id+任务) · 活跃点加「活跃」文字标签
 * v4.1 父子收口（2026-11-24 用户令）：建组成功即在「父对话→子窗组」之间建一条
 * ZFConvergeArrow 协作收口箭头（collabTeam 标记；点击=按服务器 done 账本汇总回注父对话）。
 * ========================================================================== */
(function () {
  'use strict';

  /* 【v35 池扩容 10→30 2026-11-30 用户令「保证10-30个协作师没问题」】通道层 v30 已扩到
     30 席（VALID_CODENAMES alpha…zulu04），前端 CODES/HUE 停在 v10.1 的 10 席——第 11 席起
     面板无色卡、活跃点丢、dispatch 上限钳到 10。本版对齐 30；HUE 后 20 席按黄金角(~137.5°)
     均匀散布色相避免撞色。改这里前先看 collab_channel.py L80 池，两处必须同长同序。 */
  var CODES = ['alpha', 'bravo', 'charlie', 'delta', 'echo', 'foxtrot', 'golf', 'hotel', 'india', 'juliet',
    'kilo', 'lima', 'mike', 'november', 'oscar', 'papa', 'quebec', 'romeo', 'sierra', 'tango',
    'uniform', 'victor', 'whiskey', 'xray', 'yankee', 'zulu', 'zulu01', 'zulu02', 'zulu03', 'zulu04'];
  var HUE = { alpha: 210, bravo: 150, charlie: 30, delta: 285, echo: 95, foxtrot: 330, golf: 60, hotel: 260, india: 195, juliet: 15,
    kilo: 45, lima: 130, mike: 320, november: 75, oscar: 245, papa: 15, quebec: 175, romeo: 355, sierra: 105, tango: 265,
    uniform: 55, victor: 190, whiskey: 340, xray: 85, yankee: 230, zulu: 125, zulu01: 310, zulu02: 40, zulu03: 200, zulu04: 285 }; // 组员色相【v35 池扩容 10→30】
  /* 【i导航协作师箭头 2026-11-28】导出 HUE 供 app-minimap.js 画协作师连线时取组色（本文件 IIFE 内部变量外界原本拿不到） */
  window.ZFCollabHUE = HUE;
  var API = '/api/plugin/collab/dispatch';

  function toast(msg) {
    try { if (window.App && typeof App._stepToast === 'function') App._stepToast(msg, false); } catch (e) { console.warn(msg); }
  }

  /* ---------- 派出：面板卡 fn 调这里 ---------- */
  /* 【v2 修复 2026-11-24】签名扩展：dispatch(srcChat, n, note, nArg)
     - note   = 面板「一句话叮嘱」（此前协作师卡 note:false → 任务永远空白）
     - nArg   = 点卡次数（卡点 2 次 = 一个 2 人组，不是两个组）
     面板派出循环会对同一角色连续调用 dispatch（错峰 500ms 每次 1 份），
     旧版每次调用都 POST 建组 → 派2个出去4个（两组各2人，实锤）。
     新版：800ms 防抖窗口内的再次调用直接「并入首组」扩员（charlie/delta），
     绝不新建第二组；任务文本三层取材：叮嘱 > 源窗标题 > 源窗首条用户消息。 */
  async function dispatch(srcChat, n, note, nArg) {
    note = String(note == null ? '' : note).trim();
    if (typeof nArg === 'undefined' || nArg === null) nArg = 1;
    nArg = parseInt(nArg, 10);
    if (!nArg || nArg < 1) nArg = 1;
    n = parseInt(n, 10);
    if (!n || n < 2) n = 2;
    if (n > CODES.length) n = CODES.length; // 【v8.0 代号池扩容】上限跟随 CODES（4→8）
    if (!window.App || typeof App.createChatBox !== 'function') { toast('❌ 对话组件未就绪'); return; }
    /* 【v9 组队化 2026-11-28】srcChat 允许为 null（协作师本体即主体）：无父建组时
       任务取材退化为面板叮嘱一句话，协议头照常注入，收口箭头/父子线自动跳过。 */
    /* 任务描述四层取材（v3）：面板一句话叮嘱 > 源窗输入框未发送文本 > 源窗标题 > 源窗首条用户消息。
       【第④取材缺口修复 2026-11-24】用户最常见姿势=在源窗输入框打好字（如"写一首诗…李白.txt"）
       直接点 👥 卡派出、不点发送 → 标题/首条消息两层全空 → 协议头永远占位符 → 全组跑偏
       （7f85 组实测铁证：三窗【本次任务】全是"从主对话同步"）。 */
    var task = note;
    if (!task) {
      try {
        var _srcEl = srcChat && (srcChat.el || srcChat);
        var _inp = _srcEl && (_srcEl.querySelector('textarea.chatbox-input') || _srcEl.querySelector('textarea') || _srcEl.querySelector('.chatbox-input') || _srcEl.querySelector('input[type="text"]'));
        var _draft = _inp ? String(_inp.value || '').trim() : '';
        if (_draft) { var _t1 = _draft; task = _t1.slice(0, 1500) + (_t1.length > 1500 ? '…（任务过长已截断，完整版见主对话）' : ''); } /* 【干活能力整改 2026-12-02】200→1500：旧版腰斩复杂任务，协作师拿残缺任务干不好活 */
      } catch (eI) {}
    }
    if (!task) {
      try { task = String((srcChat && srcChat.title) || ''); } catch (eT) { task = ''; }
    }
    if (!task && srcChat && srcChat.history && srcChat.history.length) {
      try {
        /* 【干活能力整改 2026-12-02】倒序取最近一条用户消息（旧版从头取首条——对话后期才派活时任务全错）；上限 200→1500（残缺任务=干不好活的头号根因） */
        for (var i0 = srcChat.history.length - 1; i0 >= 0; i0--) {
          var m0 = srcChat.history[i0];
          /* 【防污染 2026-12-02】_guardInject（风筝停滞自动打断注入）与停滞/待机系统提示语不是用户任务，
             旧版把它们当任务派给协作师 → 全组答非所问（tmp/groups.json 残留铁证） */
          if (m0 && !m0._meta && !m0._guardInject && m0.role === 'user' && !/刚才检测到响应停滞|协作师已转待机|暂停\/继续指令/.test(String(m0.content || ''))) {
            var _t2 = String(m0.content || '').replace(/<[^>]+>/g, '');
            task = _t2.slice(0, 1500) + (_t2.length > 1500 ? '…（任务过长已截断，完整版见主对话背景与源窗）' : '');
            break;
          }
        }
      } catch (eH) { task = ''; }
    }

    /* 【v4.3 上下文简报 2026-11-24】协作师出门带父对话背景（审核师/收口蜂群同款思路）：
       从 srcChat.messages/history 提取「最近用户诉求 + 最近 AI 结论」，做成一段
       【主对话背景】注入协议头——子成员不必瞎猜"主对话正在干嘛"，跑偏率大幅下降。
       过滤 _meta/报错占位/协作注入，双向各取 N 条，全部 try 包裹（源窗结构异常时静默降级为无简报）。 */
    function _ctxMsgs(chat) {
      try {
        if (chat && Array.isArray(chat.messages) && chat.messages.length) return chat.messages;
      } catch (eM) {}
      try {
        if (chat && Array.isArray(chat.history)) return chat.history;
      } catch (eH2) {}
      return [];
    }
    function _ctxClean(t) {
      return String(t || '')
        .replace(/<[^>]+>/g, ' ')                          /* 剥 HTML 标签 */
        .replace(/\[(?:协作旁听|协作协议[^\]]*)\][\s\S]*$/g, '') /* 剥协作注入/协议头自身 */
        .replace(/（网络错误，发送失败|⚠️\s*请求失败|请求超时|模型未配置|发送失败）[\s\S]*$/g, '') /* 剥报错占位 */
        .replace(/\s+/g, ' ').trim();
    }
    function _ctxBrief(chat) {
      var ms = _ctxMsgs(chat), brief = { asks: [], replies: [] };
      for (var i = ms.length - 1; i >= 0; i--) {
        var m = ms[i];
        if (!m || m._meta || !m.role || m._guardInject) continue; /* 【防污染 2026-12-02】_guardInject=停滞自动注入，不是用户诉求 */
        if (m.role === 'user' && brief.asks.length < 5) {
          var u = _ctxClean(m.content || m.text || '');
          if (u && u.length > 4 && u.indexOf('【协作') !== 0 && u.indexOf('[协作协议') !== 0 && u.indexOf('刚才检测到响应停滞') !== 0 && u.indexOf('协作师已转待机') !== 0 && u.indexOf('暂停/继续指令') !== 0) brief.asks.push(u.slice(0, 220)); /* 【干活能力整改 2026-12-02】3条×120字→5条×220字；【防污染】系统停滞/待机提示不是用户诉求 */
        } else if (m.role === 'assistant' && brief.replies.length < 3) {
          var a = _ctxClean(m.content || m.text || '');
          if (a && a.length > 20) brief.replies.push(a.slice(0, 320)); /* 2条×150字→3条×320字 */
        }
        if (brief.asks.length >= 5 && brief.replies.length >= 3) break;
      }
      return brief;
    }
    function _ctxRender(b) {
      if (!b.asks.length && !b.replies.length) return '';
      var out = '\n【主对话背景】（派出你的对话最近在聊什么，供理解任务用；与你的分内事冲突时以【本次任务】为准）';
      if (b.asks.length) out += '\n- 用户最近诉求：' + b.asks.join(' / ');
      if (b.replies.length) out += '\n- AI 最近结论：' + b.replies.join(' / ');
      return out;
    }
    var _ctxB = null;
    try { _ctxB = _ctxRender(_ctxBrief(srcChat)); } catch (eC) { _ctxB = ''; }

    /* 【防抖并入 2026-11-24】800ms 内的再次 dispatch = 面板错峰循环的下一份：
       并入首组扩员（重发 n=groupSize+nArg 建组请求），返回原 team_id 新 members，
       只为新成员开窗；首组已开窗不重开、token 不变，绝无第二组。 */
    try {
      if (dispatch._last && (Date.now() - dispatch._last.ts) < 800) {
        var cur = dispatch._last.groupSize;
        var want = Math.min(10, cur + nArg);
        if (want > cur) {
          var rr = null;
          try {
            rr = await fetch(API, {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ task: dispatch._last.task, n: want, team_id: dispatch._last.teamId })
            }).then(function (x) { return x.json(); });
          } catch (eF) { rr = null; }
          if (rr && rr.ok && rr.team_id === dispatch._last.teamId && rr.members) {
            dispatch._last.groupSize = want;
            var opened2 = 0;
            for (var k2 = cur; k2 < rr.members.length; k2++) {
              var c2 = openCollabWindow(rr.members[k2], rr.team_id, dispatch._last.task, k2, srcChat, _ctxB);
              if (c2) opened2++;
            }
            toast('👥 已并入组 ' + rr.team_id + '（扩至 ' + want + ' 路）');
          } else {
            toast('❌ 并入失败：' + ((rr && rr.error) || '未知错误'));
          }
        }
        return; /* 防抖窗内一律并入，绝不建第二组 */
      }
    } catch (eDedup) {}

    // 1) 后端建组（flag 关/内部错都会 ok:false，前端不动任何窗——零残留）
    var r;
    try {
      r = await fetch(API, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ task: task, n: n, parent_chat_id: (srcChat && srcChat.id) ? String(srcChat.id) : '' })
      }).then(function (x) { return x.json(); });
    } catch (e) { toast('❌ 协作建组请求失败：' + (e.message || e)); return; }
    if (!r || !r.ok || !r.team_id || !r.members || !r.members.length) {
      toast('❌ 协作建组失败：' + ((r && r.error) || '未知错误') + '（协作师通道未启用？）');
      return;
    }
    dispatch._last = { ts: Date.now(), teamId: r.team_id, task: task, groupSize: r.members.length };

    // 2) 逐窗开协作师窗 + 挂 per-lane 标记 + 注入协议头首条消息
    var opened = [];
    for (var k = 0; k < r.members.length; k++) {
      var mem = r.members[k];
      var chat = openCollabWindow(mem, r.team_id, task, k, srcChat, _ctxB);
      if (chat) opened.push(chat);
    }
    if (opened.length) {
      toast('👥 协作组 ' + r.team_id + ' 已派出 ' + opened.length + ' 路（alpha↔bravo 互相旁听，耳挡 L1）');
      try { localStorage.setItem('zf_collab_last_team', r.team_id); } catch (eL) {} /* 【v11.3】面板重启存活记忆（localStorage 跨重启，主派组路径同享） */
      // 【v4.5 chat_id 回绑】开窗后把真实窗 id 回绑服务器（修「成员 chat_id 全空」：collect 可定位子窗）
      try {
        var binds = opened.map(function (c, i2) { return { codename: r.members[i2].codename, chat_id: String(c.id || '') }; });
        binds = binds.filter(function (b) { return b.codename && b.chat_id; });
        if (binds.length) {
          fetch('/api/plugin/collab/bind', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ team_id: r.team_id, binds: binds }) }).catch(function () {});
        }
      } catch (eBind) {}
      // 【v4.1 父子收口·默认开】建组成功 → 父→子组协作收口箭头（点击=按 done 账本汇总回注）
      try { createTeamArrow(srcChat, opened, r.team_id); } catch (eArrow) { console.warn('[ZFCollab] 收口箭头创建失败:', eArrow); }
    } else {
      toast('❌ 协作窗全部创建失败（窗口数量限制？）');
    }
  }

  /* ================================================================================
    * 【v9 组队化 2026-11-28 charlie】无父派组 spawnStandalone + 面板整合（用户令三连）：
    * ①「协作师本体就是主体，无主对话也可存在」→ spawnStandalone(note, n)：不依赖父窗，
    *   直接 POST dispatch(parent_chat_id='') 建组开窗；无父时收口箭头/子箭头自动跳过（组内互线仍在）。
    * ②「协作对话流与协作中面板整合为一个，可切换多组」→ 面板头部加组 tab 行（数据源 GET /groups），
    *   点 tab 切换当前观察组（feed/livebar 跟随）；tab 下嵌成员状态行（🟢干/💤待/✅完/↩爹窗跳转）。
    * ③「默认就是组队方式」→ 快速创建条加「单窗/双人组/三人组/四人组」选择（app-quick-create.js），
    *   多窗选项走 spawnStandalone 自动建组自动分组。
    * ================================================================================ */
    var _fsCurTeam = null; /* 面板当前观察组（多组切换的记忆值；null=跟随页面第一个活组） */
    var _fsAllMode = false; /* 【v17 charlie 2026-11-28】全部组聚合观察：true=一次看所有组往来流（每条消息标组名）——点「全部」tab 进入，点单组退出；sessionStorage zfFsAll 跨刷新记忆 */
  function _curTeamOf(boxes) {
    /* 当前组解析：页面有 _collabTeam 窗则取其组；否则记忆值仍在活组列表里就用它 */
    for (var i = 0; i < boxes.length; i++) {
      var c = boxes[i];
      if (c && c._collabTeam && c.el && c.el.isConnected) return c._collabTeam;
    }
    return _fsCurTeam;
  }
    /* 【v45 带图组队 2026-12-06 alpha】修复用户报「快速创建粘贴图片后即使选多人也只出 1 个窗」：
       旧根因不在本函数——调用侧 app-quick-create.js 遇 theImages/theTexts 非空直接回退单窗（设计性降级）。
       本函数升级：第三参 images=[{dataUrl,name}] 可选。派组成功后逐席写入该席识图暂存区
       （照抄单窗首送带图双 key 口径 arr[chat.id]/arr[chat.el.id] + renderPendingImages），
       openCollabWindow 的 stealth 注入 60ms 后 sendToModel 自动发出 → 每席首送均带图。 */
    function spawnStandalone(note, n, images) {
    n = parseInt(n, 10); if (!n || n < 2) n = 2;
    if (n > CODES.length) n = CODES.length;
    var task = String(note || '').trim();
    if (!task) { toast('❌ 组队需要一句话任务描述（没有父窗可自动取材）'); return; }
    if (!window.App || typeof App.createChatBox !== 'function') { toast('❌ 对话组件未就绪'); return; }
    /* 【v19 鼠标锚点 2026-11-28 用户令「创建出来的协作师位置应该在鼠标的位置，然后并列产生」】
       fetch 前先取最近一次鼠标位置（index.html 全局 mousemove 记录的 window.__zfLastMouse），
       换算成画布逻辑坐标（(client-cRect.left)/scale，与 createChatBox trustedSpawn 口径一致）；
       必须在 fetch 前算——fetch 异步回来时鼠标早移走了。 */
    var _origin = null;
    try {
      var _cv = document.getElementById('canvasContent') || document.getElementById('canvasArea');
      var _r = _cv.getBoundingClientRect();
      var _sc = 1;
      try { _sc = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1; } catch (eS) { _sc = 1; }
      if (!(_sc > 0)) _sc = 1;
      var _mm = window.__zfLastMouse || {};
      if (_mm.clientX != null && _mm.clientY != null) {
        _origin = { x: Math.round((_mm.clientX - _r.left) / _sc), y: Math.round((_mm.clientY - _r.top) / _sc) };
      }
    } catch (eO) { _origin = null; }
    var r;
    try {
      r = fetch('/api/plugin/collab/dispatch', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ task: task, n: n, parent_chat_id: '' }) /* 无父：parent_chat_id 留空=协作师本体即主体 */
      }).then(function (x) { return x.json(); });
    } catch (e) { toast('❌ 协作建组请求失败：' + (e.message || e)); return Promise.resolve(null); }
    return r.then(function (rr) {
      if (!rr || !rr.ok || !rr.team_id || !rr.members || !rr.members.length) {
        toast('❌ 协作建组失败：' + ((rr && rr.error) || '未知错误'));
        return null;
      }
      var opened = [];
      /* 【v19】无源窗时带鼠标锚点 origin，组员从鼠标位置起横向并列排开（窗宽420+间距80=步长500），间距=80px */
      var _org = (typeof _origin === 'object' && _origin && isFinite(_origin.x) && isFinite(_origin.y)) ? _origin : null;
      for (var k = 0; k < rr.members.length; k++) {
        /* srcChat=null：openCollabWindow 内部已兼容（v19 起优先鼠标锚点并列排开，无锚点回退固定阶梯） */
        var chat = openCollabWindow(rr.members[k], rr.team_id, task, k, null, '', _org);
        if (chat) opened.push(chat);
      }
      /* 【v45 带图组队 2026-12-06 alpha】每席写入识图暂存区（口径对齐单窗首送带图 fix 双 key）：
         openCollabWindow 的 stealth 注入在 60ms 后才 sendToModel → _doSend 里 takePendingImages(box)
         会取走暂存图并以 image_url 附到协议首送消息——本块必须在同一 tick 同步写完（赶在定时器前）。 */
      if (opened.length && images && images.length) {
        try {
          var _imgPayload = images
            .filter(function (it) { return it && it.dataUrl; })
            .map(function (it) { return { dataUrl: it.dataUrl, name: it.name || 'image.png' }; });
          if (_imgPayload.length) {
            var arrP = window.App._pendingImages = window.App._pendingImages || {};
            for (var gi = 0; gi < opened.length; gi++) {
              var gc = opened[gi];
              if (gc && gc.id) arrP[gc.id] = _imgPayload.slice();
              if (gc && gc.el && gc.el.id && gc.el.id !== gc.id) arrP[gc.el.id] = _imgPayload.slice();
              if (typeof window.App.renderPendingImages === 'function' && gc.el) window.App.renderPendingImages(gc.el);
            }
            console.log('[ZFCollab] 带图组队：已为 ' + opened.length + ' 席写入识图暂存区（' + _imgPayload.length + ' 图）');
          }
        } catch (eImg) { console.warn('[ZFCollab] 带图组队：图片写入暂存区失败（组照常派出）', eImg); }
      }
      if (opened.length) {
        toast('👥 组 ' + rr.team_id.slice(-4) + ' 已独立派出 ' + opened.length + ' 路（无父窗·协作师本体即主体）');
        _fsCurTeam = rr.team_id; /* 新组即当前观察组 */
        try { localStorage.setItem('zf_collab_last_team', rr.team_id); } catch (eL) {} /* 【v11.3】面板重启存活记忆（localStorage 跨重启） */
        try {
          var binds = opened.map(function (c, i2) { return { codename: rr.members[i2].codename, chat_id: String(c.id || '') }; });
          binds = binds.filter(function (b) { return b.codename && b.chat_id; });
          if (binds.length) fetch('/api/plugin/collab/bind', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ team_id: rr.team_id, binds: binds }) }).catch(function () {});
        } catch (eBind) {}
        return rr.team_id;
      }
      toast('❌ 协作窗全部创建失败（窗口数量限制？）');
      return null;
    }).catch(function (eF) { toast('❌ 建组失败：' + (eF.message || eF)); return null; });
  }
  /* 【v10.2 修复 2026-11-28】spawnStandalone/setCurTeam 原在此处(248/249行)以
     window.ZFCollab.spawnStandalone=... 形式赋值——但 window.ZFCollab 对象本体在
     914 行才创建，此处执行时为 undefined → TypeError → 整个 IIFE 中断 →
     ZFCollab 永不挂载（协作师面板报"未加载"+快速创建组队静默降级单窗的根因）。
     现并入 914 行对象字面量。 */

  /* ---------- v4.1 父子收口：建「父→子组」协作收口箭头（复用 ZFConvergeArrow 薄壳） ---------- */
  function createTeamArrow(srcChat, opened, teamId) {
    if (!window.ZFConvergeArrow || typeof window.ZFConvergeArrow.create !== 'function') return;
    var inst = window.ZFConvergeArrow.create(srcChat, opened, '协作组 ' + teamId.slice(-4), null);
    if (!inst) return;
    inst.collabTeam = teamId; /* 收口走服务器 done 账本的标记 */
    try { if (inst.el) inst.el.title = '协作组收口箭头：全员完成后点击 = 按 done 账本汇总回注父对话'; } catch (e) {}
    /* 【v4.4 子箭头】父→每个协作师窗各一条小箭头（用户令：每个协作师都有一个箭头，外加一条总箭头）。
       sub 小号不与总箭头抢屏；组色区分；点击=读该窗最后一条 assistant 回复回注父对话（单窗局部收口）。 */
    try {
      opened.forEach(function (c) {
        var s = makeMemberArrow(srcChat, c, teamId);
        if (s) memberArrows.push(s);
      });
    } catch (eMA) { console.warn('[ZFCollab] 子箭头创建失败:', eMA); }
  }

  /* ---------- v4.4 子箭头（collab-sub）：一条/协作师窗 ---------- */
  var memberArrows = [];           /* 本组子箭头实例（随窗熔断由内核 onMissing 兜底） */
  var SUB_STATUS = {
    working:  { color: '#4fc3f7', text: '协作中', flow: true },
    replied:  { color: '#00e676', text: '已回复', flow: false },
    failed:   { color: '#9e9e9e', text: '已失效', flow: false }
  };
  function makeMemberArrow(srcChat, memberChat, teamId) {
    if (!window.ZFArrow || typeof window.ZFArrow.create !== 'function') return null;
    if (!srcChat || !memberChat || !srcChat.el || !memberChat.el) return null;
    var code = String(memberChat._collabCodename || '?');
    var hue = HUE[code] || 210;
    var lastAns = function (ch) {
      try {
        var META = '\u23F1__TASKMETA__';
        var h = ch.history || [];
        for (var i = h.length - 1; i >= 0; i--) {
          if (h[i].role === 'assistant') {
            var t = String(h[i].content || '');
            if (t.indexOf(META) === 0) continue;
            if (t.trim()) return t;
          }
        }
      } catch (e) {}
      return '';
    };
    var inst = window.ZFArrow.create({
      srcId: srcChat.id, dstId: memberChat.id,
      kind: 'collab-sub',
      type: 'sub', /* 派出小队箭头 → sub 小号（约 main 60%），总箭头保持大号 */
      colors: { line: 'hsl(' + hue + ',80%,60%)', headStroke: '#e1f5fe', badgeText: '#0d1b2a' },
      statuses: SUB_STATUS,
      badge: '协作中',
      state: 'toDst', status: 'working',
      noteInput: false,
      persistKey: 'zf_collab_sub_pairs',
      persist: function () {
        try {
          var list = window.ZFArrow.all().filter(function (p) { return p.kind === 'collab-sub'; });
          localStorage.setItem('zf_collab_sub_pairs', JSON.stringify(list.map(function (p) {
            return { srcId: p.srcId, dstId: p.dstId, state: p.state, status: p.status, team: p.collabTeam || '', code: p.collabCode || '', token: p._collabToken || '' };
          })));
        } catch (e) {}
      },
      onMissing: function (pair, missing) {
        try {
          if (!pair.el) return;
          if (missing) { if (pair.el.style.display !== 'none') { pair.el.style.display = 'none'; } }
          else if (pair.el.style.display === 'none') { pair.el.style.display = ''; window.ZFArrow.applyStatus(pair); }
        } catch (e) {}
      },
      onClick: function (pair) {
        /* 点击子箭头 = 把该协作师窗最新回复回注父对话（局部收口；总箭头仍走 done 账本全组收口） */
        var findBox = function (id) {
          try {
            var L = (window.App && App.chatBoxes) || [];
            for (var i = 0; i < L.length; i++) {
              var b = L[i];
              if (b && String(b.id) === String(id) && b.el && b.el.isConnected) return b;
            }
          } catch (e) {}
          return null;
        };
        var src = findBox(pair.srcId), dst = findBox(pair.dstId);
        if (!src || !dst) { try { toast('子箭头目标窗已关闭，无法回注'); } catch (e2) {} return; }
        var txt = lastAns(dst);
        if (!txt) { try { toast('该协作师窗还没有回复可收'); } catch (e2) {} return; }
        try {
          src.history.push({ role: 'user', content: '【收口·' + code + '】以下是该协作师的最新回复，请核对其是否完成任务并给出判断：\n' + txt.slice(0, 4000) });
          if (typeof src.render === 'function') src.render();
          if (typeof src.sendToModel === 'function') src.sendToModel();
          pair.status = 'replied'; window.ZFArrow.applyStatus(pair);
          try { toast('已把 ' + code + ' 的回复回注父对话（局部收口）', true); } catch (e2) {}
        } catch (eI) { console.warn('[ZFCollab] 子箭头回注失败:', eI); }
      },
      detect: function (p) {
        /* 徽章联动：该窗有回复 → 已回复 */
        try {
          var L = (window.App && App.chatBoxes) || [];
          for (var i = 0; i < L.length; i++) {
            var b = L[i];
            if (b && String(b.id) === String(p.dstId) && b.el && b.el.isConnected) {
              if (lastAns(b) && p.status === 'working') { p.status = 'replied'; window.ZFArrow.applyStatus(p); }
              break;
            }
          }
        } catch (e) {}
      },
      getTitle: function (p, st) {
        return '协作师·' + (p.collabCode || '?') + ' 子箭头（组 ' + String(p.collabTeam || '').slice(-4) + '）当前：' + st.text + '（点击=把该协作师回复回注父对话）';
      }
    });
    if (inst) {
      inst.collabTeam = String(teamId || memberChat._collabTeam || '');
      inst.collabCode = code;
      /* 【v7.7 重启身份回填】token 挂箭头实例 → persist 序列化进 zf_collab_sub_pairs →
         重启后 restoreMemberArrows 用它回填 dst._collabToken（per-lane 耳令牌回执用） */
      inst._collabToken = String(memberChat._collabToken || '');
    }
    return inst || null;
  }

  /* 子箭头恢复：页面刷新后按 localStorage 重建（窗已关的不恢复） */
  function restoreMemberArrows() {
    try {
      var arr = JSON.parse(localStorage.getItem('zf_collab_sub_pairs') || '[]');
      if (!arr.length || !window.ZFArrow) return;
      var boxes = (window.App && App.chatBoxes) || [];
      arr.forEach(function (rec) {
        /* 【v7.7 幂等去重】该目标窗已有 collab-sub 箭头则跳过（重试恢复不重复建） */
        var _has = false;
        try {
          window.ZFArrow.all().forEach(function (p) { if (p.kind === 'collab-sub' && String(p.dstId) === String(rec.dstId)) _has = true; });
        } catch (eH) {}
        if (_has) return;
        var src = null, dst = null;
        boxes.forEach(function (b) {
          if (!b || !b.el || !b.el.isConnected) return;
          if (String(b.id) === String(rec.srcId)) src = b;
          if (String(b.id) === String(rec.dstId)) dst = b;
        });
        /* 【v7.7 重启身份回填·2026-11-27】窗持久化快照只存 history/位置，不带内存属性
           _collabTeam/_collabCodename → 重启后 chat 对象重建、标记蒸发，三连丢失（实锤）：
           ① 下方 !dst._collabTeam → 小箭头全弃（大箭头独立持久化幸存）；
           ② markPayload 读不到 → 请求体无 _collab_team → 服务端 hear 注入静默早退 → 听觉失效；
           ③ inject 哨兵/duties/HUD 全哑 → 协作关系体感丢失。
           修复：恢复前先从 zf_collab_sub_pairs 记录回填身份标记（team/code 本就存了，
           v7.7 起再补存 token）。回填后箭头检查自然通过，markPayload/哨兵/HUD
           全链路即刻复活，无需服务端改动、无需重新 join。组若已被服务端清档，
           标记带来的请求会被服务端拒绝（错误信息人话），AI 可走 collab join 自救重建。 */
        if (dst && !dst._collabTeam && rec.team) {
          try {
            dst._collabTeam = String(rec.team);
            if (rec.code) dst._collabCodename = String(rec.code);
            if (rec.token) dst._collabToken = String(rec.token);
            try { dst.el.dataset.collabTeam = dst._collabTeam; dst.el.dataset.collabCode = dst._collabCodename || ''; } catch (eDs) {}
            /* 窗头 chrome 复活：标题/组色描边/耳挡徽章/在听动画（人类一眼认出协作窗） */
            var _code2 = dst._collabCodename || 'alpha';
            var _hue2 = HUE[_code2] || 210;
            try {
              dst.title = '协作师·' + _code2;
              var _tEl = dst.el.querySelector('.title');
              if (_tEl) { _tEl.textContent = '👥 协作师·' + _code2; _tEl.title = '协作组成员（组 ' + rec.team + '·代号 ' + _code2 + '）'; }
              dst.el.style.boxShadow = '0 0 0 2px hsla(' + _hue2 + ',80%,55%,.55), 0 6px 24px rgba(0,0,0,.4)';
              ensureFxLayer(dst.el, _code2);
              fx(dst, 'hear', '旁听中', true);
            } catch (eCh) {}
            try { Store && Store.addLog && Store.addLog('info', dst.id, 'collab', '重启身份回填：组 ' + rec.team + ' · ' + _code2 + '（耳/嘴/哨兵/箭头已复活）'); } catch (eLg) {}
          } catch (eBf) {}
        }
        if (!src || !dst || !dst._collabTeam) return; /* 源/目标窗任一不在 → 放弃该条 */
        var s = makeMemberArrow(src, dst, String(dst._collabTeam || ''));
        if (s) {
          s.collabTeam = rec.team || '';
          s.collabCode = rec.code || (dst._collabCodename || '');
          if (rec.status) s.status = rec.status;
          window.ZFArrow.applyStatus(s);
          memberArrows.push(s);
        }
      });
    } catch (e) {}
  }
  /* 【v7.7 恢复重试】窗重建可能晚于首次 1200ms（异步取档案），未全恢复则每 1.5s 重试至多 6 次 */
  (function _restoreRetry(n) {
    n = n || 0;
    setTimeout(function () {
      try { restoreMemberArrows(); } catch (e) {}
      try {
        var _saved = JSON.parse(localStorage.getItem('zf_collab_sub_pairs') || '[]');
        var _done = (window.ZFArrow ? window.ZFArrow.all() : []).filter(function (p) { return p.kind === 'collab-sub'; }).length;
        /* 【v11.3 放宽 2026-11-28 alpha】「重启后子箭头没了」根因②：重试窗仅 ≤6 次共 ~9.7s，
           而页面刷新后画布窗从档案异步重建可能更晚（多窗/慢档案时 10s+），窗口关死后小箭头永久弃建。
           放宽到 ≤20 次（首 1.2s + 19×1.5s ≈ 30s 覆盖慢恢复），幂等去重在位不会重复建。 */
        if (_saved.length && _done < _saved.length && n < 20) _restoreRetry(n + 1);
      } catch (e2) {}
    }, n === 0 ? 1200 : 1500);
  })(0);

  /* ---------- 开单窗 ---------- */
  function openCollabWindow(mem, teamId, task, idx, srcChat, ctxBrief, origin) {
    var code = String(mem.codename || CODES[idx] || 'alpha');
    // 落点（v20）：① 有源窗 → 贴源窗右下（原行为不动）；② 无源窗且调用方传 origin={x,y}（画布逻辑坐标锚点）→ 从锚点横向并列排开
    //   （【v20 间距修复 2026-11-30 用户令「快速新建三窗横间距≥50px」】旧步长写死 500=旧默认窗宽420+80，
    //    但 2026-11-26 起新窗默认宽 550（chatbox-00-toast.js getLastBoxSize 兜底{w:550}）且应用用户记忆宽度
    //    （280~5000 任意）→ 500 步长下实际间距 = 500-550 = -50px 重叠。现改为「本次新建将应用的实际窗宽+50px」；
    //    超出画布逻辑宽 8000 时换行，行距 360）；③ 都没有 → 旧固定阶梯回退（斜阶梯错位为有意设计）
    /* 【落点 2026-12-01 用户令「派出的新成员初始位置在本组一排的右侧而不是随意放置，中间留空隙」】
       优先级①：组内已有队友窗 → 新窗排到本组现有窗中「最靠右那扇」的右侧
       （x=右沿+60px 空隙、y=与其顶边对齐 → 与本组排成同一排；数学上天然不与队友窗重叠）。
       ②无队友窗：沿用原锚点逻辑（源窗右下 / 画布锚点横排 / 固定阶梯兜底）。 */
    var x, y;
    /* 画布容器 rect / 缩放 / 兜底行 y —— 供右侧排布换算画布逻辑坐标用 */
    var _cvL0 = null, _sc0 = 1, _l0 = 90;
    try { _cvL0 = (document.getElementById('canvasContent') || document.getElementById('canvasArea') || document.body).getBoundingClientRect(); } catch (eC0) { _cvL0 = null; }
    try { _sc0 = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1; } catch (eS0) { _sc0 = 1; }
    if (!(_sc0 > 0)) _sc0 = 1;
    var _ROW_GAP = 60; /* 与 v13 spawn 扩员同口径的排间隙（px） */
    try {
      var _tmBoxes = (window.App && App.chatBoxes) || [];
      var _tmMaxR = -Infinity, _tmTop = null;
      for (var _ti = 0; _ti < _tmBoxes.length; _ti++) {
        var _tc = _tmBoxes[_ti];
        if (_tc && _tc._collabTeam === teamId && _tc !== chat && _tc.el && _tc.el.isConnected) {
          var _tr = _tc.el.getBoundingClientRect();
          var _tScale = 1;
          try { _tScale = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1; } catch (eTS) {}
          if (!(_tScale > 0)) _tScale = 1;
          var _twT = Math.round((_tr.top - _cvL0.top) / _tScale);
          if (_tr.right > _tmMaxR) { _tmMaxR = _tr.right; _tmTop = _twT; }
        }
      }
      if (_tmMaxR !== -Infinity && _cvL0) {
        /* 数学上不可能与其他队友窗重叠：落点 x = 最右窗右沿 + 60，
           其余窗右沿必 ≤ 最右窗右沿 < 落点，横向天然无交叠（换算是单调线性变换，次序保持）。
           y 与最右窗顶边对齐 → 与本组排成同一行。 */
        var _rowTop = (typeof _tmTop === 'number') ? _tmTop : (isFinite(_l0) ? _l0 : 90);
        x = Math.round((_tmMaxR + _ROW_GAP - _cvL0.left) / _sc0);
        y = _rowTop;
      }
    } catch (eTM) {}
    if (srcChat && srcChat.el && document.contains(srcChat.el)) {
      try {
        var srcEl = srcChat.el;
        var offW = srcEl.offsetWidth || 420, offH = srcEl.offsetHeight || 300;
        var _l = parseFloat(srcEl.style.left), _t = parseFloat(srcEl.style.top);
        if (!(typeof x === 'number' && isFinite(x)) && isFinite(_l) && isFinite(_t)) { x = _l + offW + 10 + idx * 20; y = _t + offH + 10 + idx * 20; }
      } catch (e) {}
    } else if (origin && isFinite(origin.x) && isFinite(origin.y)) {
      /* 【v20】步长 = 实际窗宽 + 50px（与 createChatBox 应用尺寸同口径：getLastBoxSize 的偏好/记忆/默认550） */
      var _BW = 550;
      try {
        var _sz = (window.App && typeof App.getLastBoxSize === 'function') ? App.getLastBoxSize() : null;
        if (_sz && _sz.w > 0) _BW = _sz.w;
      } catch (eW) { _BW = 550; }
      _BW = Math.max(280, Math.min(_BW, 5000)); /* 夹取口径同 createChatBox L643 */
      var _GAPX = 50; /* 用户令：两个对话框横向间隔至少 50px */
      var _STEP = origin.step || (_BW + _GAPX);
      x = origin.x + idx * _STEP;
      y = origin.y;
      if (x + _BW > 8000) { x = origin.x + (idx % 8) * _STEP; y = origin.y + Math.floor(idx / 8) * 360; }
    }
    if (!(typeof x === 'number' && isFinite(x))) { x = 90 + idx * 46; y = 90 + idx * 46; } /* 旧固定阶梯兜底 */
    var chat = null;
    try { chat = App.createChatBox(Math.round(x), Math.round(y), null, true); } catch (e) { chat = null; }
    if (!chat) { console.warn('[ZFCollab] createChatBox 被拦截:', teamId, code); return null; }

    var boxEl = chat.el ? chat.el : chat;
    // per-lane 协作标记（真源：agent-02-loop-core markPayload 只认这三样；绝不走全局 _zfCustomNoteNext）
    chat._collabTeam = teamId;
    chat._collabCodename = code;
    chat._collabToken = String(mem.token || '');
    try { boxEl.dataset.collabTeam = teamId; boxEl.dataset.collabCode = code; } catch (e) {}

    /* 【项目继承·2026-11-30 用户令「重启后对话框项目路径可能变更，这是不对的」】
       根因：本文件建窗后从不设 projectId → canvas_nodes.project_id 落库为空 →
       重启后 agent-02-loop-core _projIdForCtx 回退链命中全局 App._activeProjectId
       （当前选中项目）→ 协作窗项目路径随"全局选中"漂移（实测 6 窗 5 窗漂到 web 项目，
       run_code cwd 变成 E:\work\web）。
       修法：继承父对话 srcChat.projectId，内存 chat / Store.data.chatBoxes /
       DB.setNodeProject 三处同步。
       【无父窗不落库 2026-12-02·漂移根治】srcChat 为空（无父窗独立派组路径）时
       不再兜底"全局活动项目"并落库——派组那一刻全局选中是谁就整组锁死到谁
       （实测 cb90/cb91 组派组时全局恰为 web 项目，整组绑死 E:\work\web）。
       改为：不设 projectId 留空；发送时 _projIdForCtx 借用当时全局项目且不回写，
       用户可随时在📁切换器显式绑定。施工队窗/专家团窗同口径。 */
    try {
      var _inheritPid = (srcChat && srcChat.projectId) || '';
      if (_inheritPid) {
        chat.projectId = _inheritPid;
        try {
          if (typeof Store !== 'undefined' && Store.data && Store.data.chatBoxes) {
            for (var _i = 0; _i < Store.data.chatBoxes.length; _i++) {
              if (Store.data.chatBoxes[_i].id === chat.id) { Store.data.chatBoxes[_i].projectId = _inheritPid; break; }
            }
          }
        } catch (eSt) {}
        try { if (typeof DB !== 'undefined' && DB.setNodeProject) DB.setNodeProject(chat.id, _inheritPid).catch(function () {}); } catch (eDb) {}
        try { if (typeof App !== 'undefined' && typeof App._updateProjectBtn === 'function') App._updateProjectBtn(chat); } catch (eBtn) {}
      }
    } catch (eInh) {}

    // 窗头命名 + 组色描边 + 耳挡格（可视化一期内联版）
    var hue = HUE[code] || 210;
    try {
      chat.title = '协作师·' + code;
      boxEl._swarmLabel = '协作师·' + code;
      var tEl = boxEl.querySelector('.title');
      if (tEl) { tEl.textContent = '👥 协作师·' + code; tEl.title = '协作组成员（组 ' + teamId + '·代号 ' + code + '）'; }
      boxEl.style.boxShadow = '0 0 0 2px hsla(' + hue + ',80%,55%,.55), 0 6px 24px rgba(0,0,0,.4)';
      ensureFxLayer(boxEl, code);
      fx(chat, 'hear', '旁听中', true);
    } catch (e) {}

    // 协议头 = 派单首条模型消息（自带 say 用法说明 + per-lane token；模型照协议头自发调 collab 工具）
    var head = String(mem.protocol_head || '');
    var pack = head
      + '\n【本次任务】\n' + (task || '（未取到任务文本：立即 collab(action=peek) 看全组便签与钉区；若全组均无任务文本=派工失误，直接 collab(action=done, text=「无任务，待主人补派」) 退场，禁止猜活空转）')
      + (ctxBrief || '')   /* 【v4.3】主对话背景简报段（无则不注入） */
      + '\n【协作规约】你是组成员 ' + code + '，另有同伴在并行干活：'
      + '\n- 需要告诉同伴结论/进展时，调 collab 工具 action=say（一句话结论，勿提问；每分钟限 6 条）'
      + '\n- 同伴的动向会以「[协作旁听]」系统消息自动出现在你的对话里，读到即可，无需回复'
      + '\n- 完成自己的分内事优先，say 只在有关键结论时用'
      + '\n- 分工前置（2026-12-02 用户令）：开工第一步先 peek 看同伴动向再 say 认领分工（谁主做/谁备用），'
      + '同名同题交付只做一份——发现同伴已在做就转增量或审核岗，不许并排重做'
       + '\n- 并行配合（2026-12-02 用户令）：分工认领后全体同时开工、并行推进，禁止串行等待或围观一人干活；中途 say 播报进展、note 留痕产物路径，收口前互相合并引用产出'
      + '\n- 密切配合（2026-12-02 用户令，v2 组内讨论修订）：干活中主动交叉围观同伴产物，守三限——锚点触发（绑同伴 note 留痕节点围观，不持续盯梢）+每同伴 1~2 次封顶+分级打断（致命当场 inject/一般攒互审/同伴已发现不重复提）；备用岗帮工只读只跑只报，写文件与 commit 归主做岗；多条问题合并一条 inject 守限速'
      + '\n- 方案讨论规约（2026-12-02 用户令，v2 组内讨论修订）：任务原文即为方案/设计/论证/商量类时全程走自由讨论，干活中途分歧仅分歧点单点走一轮；流程链：独立亮观点→互相交锋指出漏洞（禁复读机式附和与全票走过场）→收敛（每争议点两轮交锋或全员无新增异议+异议台账）→唯一认领人把结论（含未采纳反对意见及理由）note 钉黑板+写项目记录留痕→互审审最终结论→双门过才 done，异议人可 fail 申辩；轻量小商量（影响面仅本组/无文件改动/一句话可定）减仪式免留痕但互审不减'
      + '\n- 审核幂等：耳流看到「[审核] xx 通过了你的交付」→ 直接 collab(action=done) 收口；'
      + '重复发审核请求/重复投票=空转（服务端对重复 pass 幂等跳过，不会刷新票）'
      + '\n- 干活纪律（2026-12-02 用户令「协作师干活能力不足必须整改」）：收到任务先用工具实测摸底（读文件/搜索/跑命令确认现状）再动手，禁止纯嘴上交付；产物必须真实落盘或命令真实执行，关键中间结论 note 留痕'
      + '\n- 交付验证（必须）：done 前先实测验证（读回文件/跑测试/看命令退出码），done 的 text 必须附证据（文件绝对路径+行号/命令输出摘要）；无证据的「完成」视同未完成，互审按此把关';
    /* 【v7.6 协议头隐形化·2026-11-26 用户令「像其他师那样不显形」】
       其他师（反驳师等 agent-01 L2281-2295）同款三步隐形链路：
       ① App.addMsg 只显示一条轻量摘要气泡（用户看到的就这一小条）
       ② 完整协议包直接 push 进 chat.history（大模型可见，不上屏）
       ③ App.sendToModel 直接触发模型轮（不走输入框/发送按钮）
       老输入框路径保留为异常兜底（addMsg/sendToModel 不可用时降级，行为同旧版）。 */
    (function _inject(tries) {
      tries = tries || 0;
      try {
        var _canStealth = typeof App !== 'undefined' && typeof App.sendToModel === 'function'
          && (typeof App.addMsg === 'function' || !boxEl.querySelector('textarea'));
        if (_canStealth) {
          // ① 轻量摘要气泡（占位可见的就这一条，样式与「素材包」摘要同口径）
          try {
            if (typeof App.addMsg === 'function') {
              App.addMsg(boxEl, '（协作派单·' + code + '·组 ' + teamId + '，协议+任务共 ' + pack.length + ' 字，已注入）', 'user');
            }
          } catch (eAm) {}
          // ② 完整协议包直接进 history（不进 DOM、不进输入框）
          chat.history.push({ role: 'user', content: pack, _collabBoot: true });
          try { Store && Store.addLog && Store.addLog('info', chat.id, 'collab', '协议头已隐形注入（' + pack.length + ' 字）'); } catch (eLog) {}
          // ③ 直接触发模型轮
          setTimeout(function () { try { App.sendToModel(boxEl, chat); } catch (eStm) { console.warn('[ZFCollab] sendToModel 失败，回退输入框路径:', eStm); _legacyInject(); } }, 60);
          return;
        }
      } catch (e) {}
      _legacyInject();
      function _legacyInject() {
        /* 兜底老路径：塞输入框→点发送（App 链路不可用时才走，行为同旧版显形） */
        try {
          var input = boxEl.querySelector('textarea') || boxEl.querySelector('.chatbox-input') || boxEl.querySelector('input[type="text"]');
          var btn = boxEl.querySelector('.send-btn');
          if (input && btn && !input.value) {
            input.value = pack;
            input.dispatchEvent(new Event('input', { bubbles: true }));
            setTimeout(function () { try { btn.click(); } catch (e) { console.warn('[ZFCollab] btn.click 失败:', e); } }, 60);
            return;
          }
        } catch (e) {}
        if (tries < 20) setTimeout(function () { _inject(tries + 1); }, 300);
        else console.warn('[ZFCollab] 协议头注入失败:', teamId, code);
      }
    })(0);

    fxRippleOn(chat, teamId, code);
    /* 【v5.0】发送按钮挂「干活」钩子：用户/哨兵点发送 → 该窗进入工作态（三点跳动） */
    try {
      var _sb = boxEl.querySelector('.send-btn');
      if (_sb && !_sb._zfCollabWorkHook) {
        _sb._zfCollabWorkHook = true;
        _sb.addEventListener('click', function () { fx(chat, 'work', '干活中…', true); }, true);
      }
    } catch (eW2) {}
    return chat;
  }

  /* ==================== v5.0 动态可视化·bravo（2026-11-24） ====================
   * 用户令：「协作师的眼睛嘴等动态，带动画，让人类一下子知道你们在干什么」。
   * 窗头状态徽章五态（组色染色，人类一眼读懂）：
   *   👂 在听   —— 眨眼动画（hear 旁听；开窗默认态）
   *   💬 在播报 —— 嘴部涟漪扩散（say 广播/定向，半径=让远处也看见）
   *   ⚙ 干活中 —— 三点跳动（工具循环中）
   *   📡 回执   —— ping 波纹一圈（ack 回执）
   *   🏁 完成   —— 绿光呼吸（done 收口）
   *   📣 被插话 —— 红色抖动 2.6s（inject 定向唤醒，最抓眼球）
   * 同步机制：localStorage 'zf_collab_fx' + storage 事件 → 本页所有窗 + 父页组状态条
   * 都能瞬时联动（同页多窗直接 DOM 也可达，storage 事件统一走一条路）。
   * ========================================================================== */
  /* 【线性图标 2026-11-30 用户令「图标线性化」】六态图标全部换成内联 SVG 描边(stroke)风格，
   * 告别彩色 emoji 面画感；stroke=currentColor 自动继承窗头文字色，深浅主题通用 */
  var FX_SVG = {
    ear:   '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8.5a6.5 6.5 0 0 1 13 0c0 4-3.5 5-3.5 8a3.5 3.5 0 0 1-7 0"/><path d="M9.5 14.5a2.5 2.5 0 0 0 5 0"/></svg>',
    mouth: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 12c3-1.2 5.6-1.2 9 0s6 1.2 9 0"/><path d="M5 8c2.2-1 4.5-1 7 0s4.8 1 7 0"/><path d="M5 16c2.2-1 4.5-1 7 0s4.8 1 7 0"/></svg>',
    gear:  '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3.2"/><path d="M12 2.8v3M12 18.2v3M2.8 12h3M18.2 12h3M5.5 5.5l2.1 2.1M16.4 16.4l2.1 2.1M18.5 5.5l-2.1 2.1M7.6 16.4l-2.1 2.1"/></svg>',
    radar: '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/><path d="M12 5a7 7 0 0 1 7 7"/><path d="M12 8.5a3.5 3.5 0 0 1 3.5 3.5"/><path d="M4.9 4.9l1.4 1.4"/><path d="M12 2a10 10 0 0 1 10 10"/></svg>',
    flag:  '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M5 21V4"/><path d="M5 4c4-2 7 2 11 0v9c-4 2-7-2-11 0"/></svg>',
    horn:  '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10v4a1 1 0 0 0 1 1h3l7 4V5L7 9H4a1 1 0 0 0-1 1z"/><path d="M17.5 8.5a5 5 0 0 1 0 7"/></svg>'
  };
  var FX_KINDS = {
    hear:   { icon: FX_SVG.ear,   label: '在听',    cls: 'hear'   },
    say:    { icon: FX_SVG.mouth, label: '在播报',  cls: 'say'    },
    work:   { icon: FX_SVG.gear,  label: '干活中…', cls: 'work'   },
    ack:    { icon: FX_SVG.radar, label: '已回执',  cls: 'ack'    },
    done:   { icon: FX_SVG.flag,  label: '完成',    cls: 'done'   },
    inject: { icon: FX_SVG.horn,  label: '被插话',  cls: 'inject' }
  };
  var FX_HOLD = { hear: 0, say: 4500, work: 0, ack: 4000, done: 0, inject: 2600 }; // ms，0=常驻态；【v5.2】say 6000→4500 说完 4.5s 还挂「在播报」偏误导

  /* 窗头徽章 DOM：id=徽章+状态文字，一次性创建 */
  function ensureFxLayer(boxEl, code) {
    try {
      var fxEl = _fxFind(boxEl);
      if (fxEl) return fxEl;
      var hue = HUE[code] || 210;
      var fx = document.createElement('div');
      fx.className = 'zf-collab-fx';
      /* 【2026-11-30 用户令】深底实心块 → 组色半透明毛玻璃，线性图标透出窗头背景，视觉更轻
         【2026-12-01 用户令·alpha】不再挂窗体内部：absolute;top:-10px 骑窗头上沿，画布视口/lod-mini
         (overflow:hidden + contain:paint) 等祖先一裁就把「旁听中」上半截切没（非焦点窗贴视口上沿必现，
         用户截图实证）。改挂 document.body（fixed + rect 视觉坐标逐帧对齐，见 fxSyncPos）与窗头解耦，任何祖先裁剪都够不到；
         位置由 fxSyncAll 按窗头【布局盒】实时对齐（见 fxSyncPos），窗没了立即摘除 */
      fx.style.cssText = 'position:fixed;top:-100px;left:-100px;z-index:9580;display:flex;align-items:center;gap:4px;' /* 【v44.3 用户令 bravo】在听等窗态徽章 z 低于协作面板(9590)：面板打开时徽章被面板盖住而非悬浮其上 */
        + 'background:hsla(' + hue + ',45%,18%,.55);backdrop-filter:blur(6px);border:1px solid hsla(' + hue + ',80%,55%,.5);border-radius:8px;'
        + 'padding:1px 7px 1px 5px;font-size:10px;color:#cfe3ff;pointer-events:none;'
        + 'box-shadow:0 0 6px hsla(' + hue + ',80%,55%,.35);';
      fx.innerHTML =
        '<span class="zfcfx-dot" style="width:8px;height:8px;border-radius:50%;background:hsl(' + hue + ',80%,60%);"></span>'
        + '<span class="zfcfx-icon" style="font-size:11px;line-height:1;display:inline-flex;width:13px;height:13px;">' + FX_SVG.ear + '</span>'
        + '<span class="zfcfx-label">在听</span>';
      document.body.appendChild(fx);
      _fxReg.push({ b: boxEl, f: fx });
      fxSyncPos(boxEl, fx);
      if (!document.getElementById('zf-collab-fx-style')) {
        var st = document.createElement('style');
        st.id = 'zf-collab-fx-style';
        st.textContent =
          '@keyframes zfcfxBlink{0%,86%,100%{transform:scaleY(1)}90%,94%{transform:scaleY(.15)}}'
          + '@keyframes zfcfxRipple{0%{box-shadow:0 0 0 0 hsla(var(--zfcfx-hue),80%,60%,.7)}100%{box-shadow:0 0 0 14px hsla(var(--zfcfx-hue),80%,60%,0)}}'
          + '@keyframes zfcfxJump{0%,60%,100%{transform:translateY(0)}30%{transform:translateY(-3px)}}'
          + '@keyframes zfcfxPing{0%{transform:scale(1);opacity:1}100%{transform:scale(1.9);opacity:0}}'
          + '@keyframes zfcfxBreath{0%,100%{box-shadow:0 0 2px 1px rgba(0,230,118,.25)}50%{box-shadow:0 0 10px 3px rgba(0,230,118,.65)}}'
          + '@keyframes zfcfxShake{0%,100%{transform:translateX(0)}20%{transform:translateX(-3px)}40%{transform:translateX(3px)}60%{transform:translateX(-2px)}80%{transform:translateX(2px)}}'
          + '.zf-collab-fx .zfcfx-icon{display:inline-block;transform-origin:center;}'
          + '.zf-collab-fx.fx-hear .zfcfx-icon{animation:zfcfxBlink 3.2s ease-in-out infinite;}'
          + '.zf-collab-fx.fx-say{--zfcfx-hue:210;animation:zfcfxRipple 1s ease-out 3;}'
          + '.zf-collab-fx.fx-say .zfcfx-icon{animation:zfcfxJump .5s ease-in-out 3;}'
          + '.zf-collab-fx.fx-work .zfcfx-icon{animation:zfcfxJump .9s ease-in-out infinite;}'
          + '.zf-collab-fx.fx-ack .zfcfx-dot{animation:zfcfxPing .7s ease-out 3;}'
          + '.zf-collab-fx.fx-done{animation:zfcfxBreath 2s ease-in-out infinite;border-color:rgba(0,230,118,.7)!important;}'
          + '.zf-collab-fx.fx-inject{animation:zfcfxShake .3s linear 8;border-color:rgba(255,82,82,.85)!important;}'
          + '.zf-collab-fx.fx-inject .zfcfx-icon{font-size:13px;}'
          /* 【v5.2 bravo】状态切换平滑：徽章阴影/边框过渡 + 文字淡入 + 图标弹跳 + 状态条变更行脉冲 */
          + '.zf-collab-fx{transition:box-shadow .25s ease,border-color .25s ease;}'
          + '.zf-collab-fx .zfcfx-label{display:inline-block;}'
          + '@keyframes zfcfxSwap{0%{opacity:0;transform:translateY(3px);}100%{opacity:1;transform:translateY(0);}}'
          + '@keyframes zfcfxPop{0%{transform:scale(1);}40%{transform:scale(1.35);}100%{transform:scale(1);}}'
          + '@keyframes zfcfxRowPulse{0%{box-shadow:0 0 0 0 hsla(var(--rowhue,210),80%,60%,.55);}100%{box-shadow:0 2px 10px rgba(0,0,0,.35);}}';
        document.head.appendChild(st);
      }
      return fx;
    } catch (e) { return null; }
  }

  /* ===== 徽章注册表与位置同步（2026-12-01·alpha，配合挂 body 的 fixed 徽章）
     【2026-12-01 用户令·alpha】跟随对话框而非跟随画面：旧 fxSyncPos 用 getBoundingClientRect()
     取视觉坐标本身是对的（对话窗在画布 world 层带 transform，rect 才含平移缩放，画布平移时徽章
     才跟得上窗），真凶是末尾的 Math.max(2,…) 钳位——窗拖到画面顶时 rect.top≤0 被钳成 2px，
     徽章被钉死在视口顶 →「跟随到画面顶部」（用户截图实证）。
     修复：保留 fixed+rect 逐帧对齐，【去掉全部钳位】——窗在哪儿徽章就在哪儿，窗拖出画面上沿时
     徽章跟着出画面、被视口自然裁掉（与窗同命运，物理直觉正确）；徽章挂 body 无祖先能裁剪，
     视口是唯一裁剪面，根治「贴画面顶」假象，同时保住画布平移/缩放(wb-canvas-view)的跟随能力 */
  var _fxReg = [];
  function _fxFind(boxEl) {
    for (var i = 0; i < _fxReg.length; i++) { if (_fxReg[i].b === boxEl && _fxReg[i].f.isConnected) return _fxReg[i].f; }
    return null;
  }
  function fxSyncPos(boxEl, fxEl) {
    try {
      if (!boxEl || !boxEl.isConnected) { if (fxEl && fxEl.parentNode) fxEl.parentNode.removeChild(fxEl); return; }
      /* 总览模式沿用旧行为：旧内挂徽章本被子树 visibility:hidden 规则盖住，外挂后显式对齐 */
      if (document.body.classList.contains('zf-overview-mode')) { fxEl.style.display = 'none'; return; }
      var cs = getComputedStyle(boxEl);
      var r = boxEl.getBoundingClientRect();
      if (cs.display === 'none' || cs.visibility === 'hidden' || r.width < 4 || r.height < 4) { fxEl.style.display = 'none'; return; }
      fxEl.style.display = 'flex';
      /* 【2026-12-01 用户令·alpha】跟随对话框：直接用窗头 rect 视觉坐标（对话窗在画布 world 层
         带 transform，rect 已含平移缩放，画布平移/缩放/窗拖动由 wb-canvas-view/pointermove 事件
         源逐帧对齐）。关键修复【去掉 Math.max 钳位】——旧代码 Math.max(2,...) 把 rect.top≤0 钳成
         2px，窗拖到画面顶时徽章被钉死在视口顶；现在窗在哪儿徽章在哪儿，窗出画面徽章跟出画面 */
      fxEl.style.left = Math.round(r.left + 10) + 'px';
      fxEl.style.top = Math.round(r.top - 10) + 'px';
    } catch (e) {}
  }
  var _fxRafPending = false;
  function fxSyncAll() {
    _fxRafPending = false;
    try {
      for (var i = _fxReg.length - 1; i >= 0; i--) {
        var rec = _fxReg[i], b = rec.b, f = rec.f;
        if (!b || !b.isConnected || !f.isConnected) { if (f && f.parentNode) f.parentNode.removeChild(f); _fxReg.splice(i, 1); continue; }
        fxSyncPos(b, f);
      }
    } catch (e) {}
  }
  function fxRequestSync() {
    if (_fxRafPending) return;
    _fxRafPending = true;
    try { requestAnimationFrame(fxSyncAll); } catch (e) { _fxRafPending = false; }
  }
  /* 事件源：画布摄像机平移/缩放(wb-canvas-view)/视口滚动/窗拖动(pointermove) → rAF 合帧对齐 */
  window.addEventListener('wb-canvas-view', fxRequestSync, true);
  window.addEventListener('resize', fxRequestSync, true);
  window.addEventListener('scroll', fxRequestSync, true);
  window.addEventListener('pointermove', fxRequestSync, true);
  /* 低频兜底：无事件源的变化（类名切换、动画中开窗等）每 800ms 对齐一次 */
  setInterval(function () { try { fxSyncAll(); } catch (e) {} }, 800);

  /* 组状态条：本页所有协作窗状态的汇总（【v34·用户令 2026-11-30 bravo】集成进协作对话流面板）。
     旧版独立浮条 fixed 在右下角（v7.7 曾为避开 i 导航箭头左移到 right:264），但成员多时
     胶囊向上堆叠会盖住无限图标 Dock（用户截图反馈）。现改为面板内部区块：插在活跃指示行
     之后、任务看板之前；面板未创建时临时挂 body 回退（fixed 右下），面板就绪后渲染时惰性搬入 */
  function ensureTeamBar() {
    try {
      var bar = document.getElementById('zf-collab-teambar');
      var fs = document.getElementById('zf-feedstream');
      var host = fs || null;
      var before = fs ? fs.querySelector('.zf-fs-board') : null;
      if (!bar) {
        bar = document.createElement('div');
        bar.id = 'zf-collab-teambar';
        if (host) {
          /* 面板内区块样式：流式排列，撑满面板宽 */
          bar.style.cssText = 'display:none;flex-direction:column;gap:5px;padding:0 10px;'
            + 'pointer-events:none;font-family:inherit;';
          host.insertBefore(bar, before);
        } else {
          /* 回退：面板还没建，先按旧版浮条挂 body（面板就绪后下一帧渲染即搬入） */
          bar.style.cssText = 'position:fixed;right:264px;bottom:14px;z-index:99997;display:none;flex-direction:column;gap:5px;'
            + 'pointer-events:none;font-family:inherit;';
          document.body.appendChild(bar);
        }
      } else if (host && bar.parentElement !== host) {
        /* 惰性搬入面板：重写为面板内样式（去掉 fixed/z-index） */
        bar.style.cssText = 'display:none;flex-direction:column;gap:5px;padding:0 10px;'
          + 'pointer-events:none;font-family:inherit;';
        host.insertBefore(bar, before);
      }
      return bar;
    } catch (e) { return null; }
  }

  /* 【v5.2 bravo】签名缓存：内容没变不重绘 innerHTML（4s 兜底轮询不再整条闪烁）；
     状态变更行播一次组色脉冲，人类视线自然被引到「刚刚动了的那一行」 */
  var _barSig = '';
  var _barState = {}; // codename → 上次状态
  function fxRenderBar() {
    try {
      var bar = ensureTeamBar();
      if (!bar) return;
      var boxes = (window.App && App.chatBoxes) || [];
      var rows = [], sig = [];
      var _seen = {}; /* 【v5.3 去重·charlie】同一代号多窗只渲染一行：重启恢复常带回旧组遗留协作窗，
         旧逻辑每个带身份的窗各渲染一行 → 同一人堆叠出 N 行「在听」。按代号去重，先到先得。 */
      boxes.forEach(function (c) {
        if (!c || !c._collabTeam || !c._collabCodename || !c.el || !c.el.isConnected) return;
        if (_seen[c._collabCodename]) return;
        _seen[c._collabCodename] = 1;
        var st = c._collabFxState || 'hear';
        /* 【v11.2 bravo】群听/单发定向听均已由服务端 hear/inject 落盘（collab_hear_inject 无条件注入），
           空闲「在听」行不再占用汇总条——只在 say/work/inject/done 等活跃态亮行，全员空闲时整条隐藏 */
        if (st === 'hear') return;
        var k = FX_KINDS[st] || FX_KINDS.hear;
        var hue = HUE[c._collabCodename] || 210;
        var changed = _barState[c._collabCodename] !== st;
        _barState[c._collabCodename] = st;
        sig.push(c._collabCodename + ':' + st);
        rows.push('<div style="--rowhue:' + hue + ';display:flex;align-items:center;gap:5px;background:var(--zf-fs-pop,rgba(20,20,34,.88));'
          + 'border:1px solid hsla(' + hue + ',80%,55%,.55);border-radius:8px;padding:2px 9px;'
          + 'font-size:11px;color:var(--text-1,#dfeaff);box-shadow:var(--zf-fs-shadow,0 2px 10px rgba(0,0,0,.35));'
          + (changed && _barSig ? 'animation:zfcfxRowPulse .6s ease-out 2;' : '') + '">'
          + '<b style="color:hsl(' + hue + ',80%,65%);">' + c._collabCodename + '</b>'
          + '<span>' + k.icon + '</span><span>' + k.label + '</span></div>');
      });
      if (!rows.length) { bar.style.display = 'none'; _barSig = ''; return; }
      var newSig = sig.join('|');
      bar.style.display = 'flex';
      if (newSig !== _barSig) { _barSig = newSig; bar.innerHTML = rows.join(''); }
    } catch (e) {}
  }

  /* 状态机：fx(chat, kind, labelText, sticky) —— kind 见 FX_KINDS */
  function fx(chat, kind, labelText, sticky) {
    try {
      var boxEl = chat && (chat.el || chat);
      if (!boxEl || !boxEl.isConnected) return;
      var fxEl = ensureFxLayer(boxEl, chat._collabCodename || 'alpha');
      if (!fxEl) return;
      var k = FX_KINDS[kind] || FX_KINDS.hear;
      var hue = HUE[chat._collabCodename] || 210;
      var prev = chat._collabFxState || '';
      fxEl.className = 'zf-collab-fx fx-' + k.cls;
      var icoEl = fxEl.querySelector('.zfcfx-icon');
      var labEl = fxEl.querySelector('.zfcfx-label');
      icoEl.innerHTML = k.icon;   /* 【线性图标】SVG 描边，随态切换 */
      labEl.textContent = labelText || k.label;
      if (prev && prev !== kind) {
        /* 【v5.2 bravo】状态真切换时：文字淡入 + 图标弹跳各播一次；
           内联动画播完即清空，让位给 class 常驻动画（如 hear 眨眼），防覆盖杀动画 */
        labEl.style.animation = 'zfcfxSwap .22s ease-out';
        icoEl.style.animation = 'zfcfxPop .35s ease-out';
        setTimeout(function () { try { labEl.style.animation = ''; } catch (eL) {} }, 260);
        setTimeout(function () { try { icoEl.style.animation = ''; } catch (eI) {} }, 400);
      }
      fxEl.querySelector('.zfcfx-dot').style.background = 'hsl(' + hue + ',80%,60%)';
      chat._collabFxState = kind;
      chat._collabFxUntil = sticky || !FX_HOLD[kind] ? 0 : (Date.now() + FX_HOLD[kind]);
      if (kind === 'say') { fxEl.style.setProperty('--zfcfx-hue', hue); }
      fxRenderBar();
      /* 跨窗广播：其他 chatbox 页签/父页也能联动（storage 事件） */
      try {
        localStorage.setItem('zf_collab_fx', JSON.stringify({
          team: chat._collabTeam, code: chat._collabCodename, kind: kind, ts: Date.now()
        }));
      } catch (eS) {}
      /* 【v5.2 bravo】回落：瞬时态到点回退，但回落目标不盲选「在听」——
         窗若还在发送/流式干活就回「干活中」，防「明明在跑却显示在听」的误报 */
      if (chat._collabFxUntil) {
        clearTimeout(chat._collabFxTimer);
        chat._collabFxTimer = setTimeout(function () {
          try {
            if (Date.now() < (chat._collabFxUntil || 0)) return;
            var busy = !!(chat._collabBusy || (boxEl.querySelector('.send-btn') || {}).disabled
              || boxEl.querySelector('.msg-streaming, .streaming-cursor'));
            fx(chat, busy ? 'work' : 'hear', busy ? '干活中…' : '在听', true);
          } catch (eR) {}
        }, FX_HOLD[kind] + 60);
      }
    } catch (e) {}
  }

  /* storage 事件联动：收到同伴广播 → 本页同组同名窗同步状态（跨页签） */
  window.addEventListener('storage', function (ev) {
    try {
      if (!ev || ev.key !== 'zf_collab_fx' || !ev.newValue) return;
      var d = JSON.parse(ev.newValue);
      if (!d || !d.code || !FX_KINDS[d.kind]) return;
      var boxes = (window.App && App.chatBoxes) || [];
      boxes.forEach(function (c) {
        if (c && c._collabCodename === d.code) fx(c, d.kind, (FX_KINDS[d.kind] || {}).label, false);
      });
    } catch (e) {}
  });
  /* 【v5.0 bravo】干活→在听 回落哨兵：每 1.2s 扫协作窗，输入框空且无流式光标
     即视为空闲回「在听」（work 是常驻态，靠这里归还，防止干完活还显示干活） */
  setInterval(function () {
    try {
      var boxes = (window.App && App.chatBoxes) || [];
      boxes.forEach(function (c) {
        if (!c || !c._collabTeam || c._collabFxState !== 'work' || !c.el) return;
        var inp = c.el.querySelector('textarea') || c.el.querySelector('.chatbox-input');
        var sending = !!(c._collabBusy || (c.el.querySelector('.send-btn') || {}).disabled);
        var streaming = c.el.querySelector('.msg-streaming, .streaming-cursor');
        if (!sending && !streaming && inp && !String(inp.value || '').trim()) {
          fx(c, 'hear', '在听', true);
        }
      });
    } catch (e) {}
  }, 1200);
  /* 组状态条兜底刷新：有协作窗时每 4s 对齐一次（防漏事件） */
  setInterval(function () { try { fxRenderBar(); } catch (e) {} }, 4000);

  /* ---------- payload 标记：agent-02-loop-core 发请求前调 ---------- */
  function markPayload(chat, payload) {
    try {
      if (chat && chat._collabTeam && chat._collabCodename && payload) {
        payload._collab_team = String(chat._collabTeam);
        payload._collab_codename = String(chat._collabCodename);
        /* 【v5.0 bravo】每轮请求出网 = 该窗「干活中」（三点跳动）；回复静默后由
           fxWorkWatcher 的 1.2s 静默判定回「在听」，人类全程看得见窗在忙 */
        try { if (window.ZFCollab && ZFCollab.fx) fx(chat, 'work', '干活中…', true); } catch (eFx) {}
      }
    } catch (e) {}
    return payload;
  }

  /* ---------- 可视化（一期内联）：say 涟漪 ---------- */
  function fxRippleOn(chat, teamId, code) {
    // say 涟漪：通道 record_injection 落档案后前端无推送通道（一期从简），改在本窗
    // 发送成功时自闪一圈组色光环，提示"我说了"；真正跨窗涟漪归二期（work_order 事件源）。
    try {
      var boxEl = chat.el ? chat.el : chat;
      var btn = boxEl.querySelector('.send-btn');
      if (!btn || btn._zfRippleOn) return;   /* alpha v6.1：防重复调用叠加监听器 */
      btn._zfRippleOn = 1;
      var hue = HUE[code] || 210;
      btn.addEventListener('click', function () {
        var r = boxEl.getBoundingClientRect();
        var d = document.createElement('div');
        d.style.cssText = 'position:fixed;z-index:99998;border-radius:50%;pointer-events:none;'
          + 'border:2px solid hsla(' + hue + ',80%,60%,.8);'
          + 'left:' + (r.left - 6) + 'px;top:' + (r.top - 6) + 'px;width:' + (r.width + 12) + 'px;height:' + (r.height + 12) + 'px;'
          + 'transition:all .8s ease-out;opacity:.9;';
        document.body.appendChild(d);
        requestAnimationFrame(function () {
          d.style.left = (r.left - 30) + 'px'; d.style.top = (r.top - 30) + 'px';
          d.style.width = (r.width + 60) + 'px'; d.style.height = (r.height + 60) + 'px';
          d.style.opacity = '0';
        });
        setTimeout(function () { d.remove(); }, 900);
      }, true);
    } catch (e) {}
  }

  /* ---------- inject 唤醒哨兵（报话ACK·真实回馈闭环）----------
   * 每 2.5s 轮询本页协作窗 → /api/tools/collab status 拿发给我的未回应插话 →
   * 空闲窗（输入框空）注入插话消息并触发发送；忙窗跳过（轮间 hear 兜底，不丢）。
   * 同一插话只送一次（窗上 _injSeen 幂等）。 */
  function startInjectWatch() {
    try {
      var boxes = document.querySelectorAll('.chatbox-window');
      if (!boxes.length) return;
      Array.prototype.forEach.call(boxes, function (el) {
        var chat = el._chat || el;
        var team = chat._collabTeam, code = chat._collabCodename;
        if (!team || !code || chat._collabBusy) return;
        var inp = el.querySelector('textarea') || el.querySelector('.chatbox-input');
        var btn = el.querySelector('.send-btn');
        if (!inp || !btn || String(inp.value || '').trim()) return;
        fetch('/api/tools/collab', { method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'status', team: team, codename: code }) })
          .then(function (r) { return r.json(); })
          .then(function (j) {
            if (!j || !j.ok) return;
            var mine = (j.injects || []).filter(function (e) { return e.to === code && !e.answered; });
            if (!mine.length) return;
            var e = mine[mine.length - 1];
            chat._injSeen = chat._injSeen || {};
            if (chat._injSeen[e.id]) return;
            chat._injSeen[e.id] = 1;
            inp.value = '【定向插话·' + e.from + '】' + e.text
              + '\n（务必调 collab(action=ack, ref=' + e.id + ', text=收到+要点复诵) 回应）';
            inp.dispatchEvent(new Event('input', { bubbles: true }));
            setTimeout(function () { try { btn.click(); } catch (eC) {} }, 80);
          })
          .catch(function () {});
      });
    } catch (eW) {}
  }

  /* ---------- v6 动态可视化：协作师眼/耳/嘴/笔/回执 HUD + 思考光环 ----------
   * 用户令：把协作师的眼睛嘴等动态做出来，带动画，让人类一眼知道你们在干什么。
   * 数据源（纯前端，零服务器改动）：
   *   - chat.isSending=true → 思考中：整窗组色呼吸光环 + 眼常亮（扫描状）
   *   - fetch 钩子捕获 /api/tools/collab 请求 → 按 action 映射五件套动画：
   *     peek/status=眼扫描；say/inject/review/done=嘴波纹；note=笔书写；
   *     set_ear/wakeup=耳振动；ack/ack_ear=回执打勾 */
  (function () {
    if (document.getElementById('zf-collab-fx-style')) return;
    var st = document.createElement('style');
    st.id = 'zf-collab-fx-style';
    st.textContent =
      '/* 【v11】五件套 HUD 已并入窗头状态徽章（图标线性化），此处仅保留光环与动效 */' +
      '.zf-collab-think{position:absolute;inset:-3px;border-radius:14px;pointer-events:none;' +
      'z-index:4;animation:fxBreath 1.6s ease-in-out infinite;display:none;}' +
      '@keyframes fxBreath{0%,100%{box-shadow:0 0 4px 1px var(--fxHalo,hsla(210,80%,60%,.25));}' +
      '50%{box-shadow:0 0 18px 4px var(--fxHalo,hsla(210,80%,60%,.6));}}' +
      '@keyframes fxSay{0%,100%{transform:scale(1);}30%{transform:scale(1.45) translateY(-1px);}}' +
      '@keyframes fxEye{0%,100%{transform:scaleX(1);}25%{transform:scaleX(.35);}75%{transform:scaleX(1.2);}}' +
      '@keyframes fxPen{0%,100%{transform:rotate(0);}50%{transform:rotate(-14deg);}}' +
      '@keyframes fxEar{0%,100%{transform:rotate(0);}30%{transform:rotate(12deg);}70%{transform:rotate(-8deg);}}';
    document.head.appendChild(st);
  })();

  /* 窗头光环层 + 组色变量（fx 状态徽章呼吸光环依赖；五件套 HUD 已并入状态徽章，此函数只管光环） */
  function hudEnsure(boxEl, code) {
    try {
      var hue = HUE[code] || 210;
      boxEl.style.setProperty('--fxHalo', 'hsla(' + hue + ',80%,60%,.55)');
      var halo = boxEl.querySelector('.zf-collab-think');
      if (!halo) {
        halo = document.createElement('div');
        halo.className = 'zf-collab-think';
        halo.style.display = 'none';
        boxEl.appendChild(halo);
      }
      return null; /* 【v11 整合】不再返回 HUD DOM，五件套已删 */
    } catch (e) { return null; }
  }

  /* 【v36 i内核派单桥 2026-12-04 bravo】对外暴露「建组后开真窗」：
     i内核（app-ikernel.js）capDispatch 此前只 POST dispatch 建组就停——没人开协作师窗、
     没人注入协议头首条消息 → 幽灵组（无窗无 chat_id，user_say 投进没人收的队列，
     实锤遗骸组 collab_1796353308617_d996）。此桥复用主派单链 openCollabWindow
     （真窗+per-lane 标记+协议头首条触发模型轮）+ bind 回绑，产出链闭环。
     返回 opened 数组；bind 已在内部完成，调用方无需再做。 */
  function openWindowsForTeam(members, teamId, task) {
    var opened = [];
    var binds = [];
    if (!members || !members.length || !teamId) return opened;
    for (var k = 0; k < members.length; k++) {
      var chat = null;
      try { chat = openCollabWindow(members[k], teamId, task || '', k, null, ''); } catch (eW) { chat = null; }
      if (chat) {
        opened.push(chat);
        /* 【v36.1 复审修正 2026-12-04】bind 对象在开窗成功时同步登记（charlie 互审指出：
           原实现 opened.map 回索引 members[i2]，中间成员开窗失败时下标错位绑定；
           改为循环内就地登记 codename↔chat_id，部分失败也只绑已成功窗，绝不错配） */
        binds.push({ codename: String(members[k] && members[k].codename || ''), chat_id: String(chat.id || '') });
      }
    }
    binds = binds.filter(function (b) { return b.codename && b.chat_id; });
    if (binds.length) {
      try {
        fetch('/api/plugin/collab/bind', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ team_id: teamId, binds: binds }) }).catch(function () {});
      } catch (eBind) {}
    }
    return opened;
  }

  window.ZFCollab = {
    dispatch: dispatch,
    openWindowsForTeam: openWindowsForTeam,   /* 【v36 i内核派单桥】 */
    markPayload: markPayload,
    createTeamArrow: createTeamArrow,
    makeMemberArrow: makeMemberArrow,
    restoreMemberArrows: restoreMemberArrows,
    startInjectWatch: startInjectWatch,
    spawnStandalone: spawnStandalone,       /* 【v10 快速创建组队】并入此处（v10.2 时序修复） */
    setCurTeam: function (teamId) { _fsCurTeam = teamId; }, /* 面板 tab 切换入口（v10.2 时序修复） */
    CODES: CODES,
    fx: fx,                 /* 【v5.0 bravo】对外暴露：tools 执行器等外部挂钩调窗头动画 */
    FX_KINDS: FX_KINDS
  };
  /* inject 唤醒哨兵：每 2.5s 轮询各协作窗的未回应定向插话 → 空闲窗注入并发送（真实回馈闭环） */
  (function () {
    if (window.ZFCollab._injectWatchOn) return;
    window.ZFCollab._injectWatchOn = true;
    setInterval(function () { try { startInjectWatch(); } catch (e) {} }, 2500);
  })();

  /* ---------- v6 动态可视化数据线（纯前端零服务器改动）---------- */

  /* A. fetch 钩子：捕获协作师模型调 collab 工具 → POST /api/tools/collab
   *    body._chat_id 定位窗口 → 按 args.action 点亮对应器官动画 */
  (function () {
    if (window.fetch.__zfCollabFx) return;
    var _rawFetch = window.fetch;
    window.fetch = function (input, init) {
      try {
        var url = (typeof input === 'string') ? input : (input && input.url) || '';
        if (url.indexOf('/api/tools/collab') !== -1 && init && init.method === 'POST' && init.body) {
          var b = JSON.parse(init.body);
          var act = String(b.action || '').toLowerCase();
          /* 【v13 动态扩缩员】spawn=AI 侧 +1：组内现有窗右侧顺延开新队友窗
             （用户插话令：新智能体一定从本体队友右侧加出来，位置匹配防画面乱）；
             leave=AI 侧 -1：退场窗仅熄灭队友徽标，窗本体由该窗 AI 自行收口。 */
          if (act === 'spawn' && b.ok !== false && b.team_id && b.members && b.members.length) {
            try {
              var _spBoxes = (window.App && App.chatBoxes) || [];
              var _spMaxR = -Infinity, _spTop = null;
              for (var _si = 0; _si < _spBoxes.length; _si++) {
                var _sc0 = _spBoxes[_si];
                if (_sc0 && _sc0._collabTeam === b.team_id && _sc0.el && _sc0.el.isConnected) {
                  var _sr = _sc0.el.getBoundingClientRect();
                  if (_sr.right > _spMaxR) { _spMaxR = _sr.right; _spTop = _sr.top; }
                }
              }
              if (_spMaxR === -Infinity) { _spMaxR = window.innerWidth / 2; _spTop = window.innerHeight / 2 - 180; }
              var _cv = document.getElementById('canvasContent') || document.getElementById('canvasArea');
              var _cr = _cv.getBoundingClientRect();
              var _sc1 = 1;
              try { _sc1 = (window.App && typeof App.canvasScale === 'function') ? (App.canvasScale() || 1) : 1; } catch (eS1) {}
              if (!(_sc1 > 0)) _sc1 = 1;
              var _nx = Math.round((_spMaxR + 60 - _cr.left) / _sc1);
              var _ny = Math.round((_spTop - _cr.top) / _sc1);
              b.members.forEach(function (mm, mi) {
                try {
                  var _nc2 = App.createChatBox(_nx + mi * 610, _ny, null);
                  if (_nc2 && typeof App.updateChatTitle === 'function') {
                    App.updateChatTitle(_nc2.el, '协作窗·' + mm.codename);
                    _nc2._collabTeam = b.team_id;
                    _nc2._collabCodename = mm.codename;
                    try { if (_nc2.el) { _nc2.el._collabTeam = b.team_id; _nc2.el._collabCodename = mm.codename; } } catch (eE2) {}
                    try { if (window.Store && Store.saveChatBox) Store.saveChatBox({ id: _nc2.id, _collabTeam: b.team_id, _collabCodename: mm.codename }); } catch (eS2) {}
                    var _msg = (mm.protocol_head || '') + '\n【任务】' + (String(b.task || '') || '（向组长询问本次任务）') + '\n' + (b.join_hint || '');
                    setTimeout(function () {
                      try {
                        App.addMsg(_nc2.el, _msg, 'user', _nc2.modelId);
                        App.showQueryPin(_nc2.el, _msg);
                        _nc2.history.push({ role: 'user', content: _msg });
                        try { if (window.Store && Store.addLog) Store.addLog('info', _nc2.id, 'collab-spawn', '动态扩员入组消息: ' + String(_msg).substring(0, 60)); } catch (eL2) {}
                        App.sendToModel(_nc2.el, _nc2);
                      } catch (eSnd) { console.warn('[CollabFX] spawn send fail', eSnd); }
                    }, 400 + mi * 250);
                  }
                } catch (eM2) { console.warn('[CollabFX] spawn open fail', eM2); }
              });
            } catch (eSP) { console.warn('[CollabFX] spawn fail', eSP); }
          }
          var boxEl = null;
          var boxes = (window.App && App.chatBoxes) || [];
          for (var i = 0; i < boxes.length; i++) {
            var c = boxes[i];
            if (c && c._collabTeam && String(b._chat_id || '') === String(c.id || '') && c.el && c.el.isConnected) { boxEl = c.el; break; }
          }
          /* 【v11】HUD 五件套已删，动作可视化统一走窗头状态徽章（fx）与汇总条（fxRenderBar），此处不再点亮图标 */
          if (boxEl) { /* 保留盒定位以备后续扩展 */ }
        }
      } catch (e) {}
      return _rawFetch.apply(this, arguments);
    };
    window.fetch.__zfCollabFx = true;
  })();

  /* B. 思考/回复哨兵：每 1.2s 扫协作窗 isSending → 呼吸光环 + 眼常亮；
   *    输入框有草稿 = 在打字 → 嘴微亮。人类一眼看懂谁在干活、谁在敲字、谁说完话了。 */
  /* 【v22 三态】_fsChatAlive(chatId)：协作窗还活着吗（App.chatBoxes 里有该 id 且 DOM 在画布上）。
     对话流成员条窗亡判定用——窗亡=该协作师承载窗已关，成员条显示「停止」灰态；
     全局协作哨（v7.5）会把丢窗自动重建拉活，所以这只是「当前瞬间」的快照判定。 */
  function _fsChatAlive(chatId) {
    try {
      var boxes = (window.App && App.chatBoxes) || [];
      for (var i = 0; i < boxes.length; i++) {
        var c = boxes[i];
        if (c && String(c.id || '') === String(chatId || '') && c.el && c.el.isConnected) return true;
      }
    } catch (e) {}
    return false;
  }
  setInterval(function () {
    try {
      var boxes = (window.App && App.chatBoxes) || [];
      for (var i = 0; i < boxes.length; i++) {
        var c = boxes[i];
        if (!c || !c._collabTeam || !c.el || !c.el.isConnected) continue;
        var busy = !!(c.isSending || c._collabBusy);
        var halo = c.el.querySelector('.zf-collab-think');
        if (halo) halo.style.display = busy ? 'block' : 'none';
        hudEnsure(c.el, c._collabCodename); /* 仅维护 --fxHalo 变量与光环层（HUD 五件套已并入状态徽章） */
        /* 【v11】草稿态点亮原走 HUD say 图标，已删；窗头状态徽章（fx）已覆盖全部动作态 */
      }
    } catch (e) {}
  }, 1200);

  /* ================= 【v7 charlie 2026-11-24】跨窗组级动态（livebar） =================
   * 分工声明：窗内器官动画（眼/嘴/笔/耳闪光+思考光环）= bravo v5.0/v6 体系，本段不碰；
   * charlie 互补增量 = 跨窗组级视野：
   *   1. 右上角「协作组动态条」：全组成员小头像横排 + 最新播报一句话 + 任务名，
   *      谁在说话谁的头像脉冲、谁完成谁变绿跳跃——人类一眼看出"整组"在干什么；
   *   2. 成员 done 上报 → 该成员协作窗绿光庆祝（缓慢跳跃+绿晕）；
   *   3. 数据源：GET /api/plugin/collab/feed?team=..&since=..（只读聚合，charlie 后端），
   *      每 2.5s 增量轮询；接口关闭/组清档 → 动态条自动隐藏，零打扰。
   * ================================================================================ */
  var LB_CSS = [
    '<style id="zf-collab-livebar-css">',
    '#zf-collab-livebar{position:fixed;top:56px;right:14px;z-index:99990;display:none;align-items:center;gap:10px;',
    '  max-width:520px;background:rgba(15,19,33,.9);border:1px solid rgba(120,150,255,.4);border-radius:14px;',
    '  padding:7px 14px;font-size:12px;color:#dfe8ff;box-shadow:0 4px 18px rgba(0,0,0,.45);backdrop-filter:blur(10px);}',
    '#zf-collab-livebar .zf-lb-title{font-weight:600;opacity:.85;letter-spacing:1px;}',
    '#zf-collab-livebar .zf-lb-head{display:flex;gap:7px;}',
    '#zf-collab-livebar .zf-lb-dot{width:26px;height:26px;border-radius:50%;display:flex;align-items:center;justify-content:center;',
    '  font-size:12px;font-weight:700;color:#fff;position:relative;cursor:default;',
    '  background:linear-gradient(135deg,hsla(var(--zf-hue,210),80%,55%,.95),hsla(var(--zf-hue,210),70%,38%,.92));',
    '  box-shadow:0 0 0 1.5px rgba(255,255,255,.35);animation:zfLbBreathe 1.8s ease-in-out infinite;}',
    '#zf-collab-livebar .zf-lb-dot.zf-speaking{animation:zfLbPulse .8s ease-in-out infinite;}',
    '#zf-collab-livebar .zf-lb-dot.zf-speaking::after{content:"💬";position:absolute;top:-9px;right:-7px;font-size:10px;}',
    '#zf-collab-livebar .zf-lb-dot.zf-done{background:linear-gradient(135deg,#2fbf71,#178a4e);animation:zfLbJump .8s ease-in-out infinite;}',
    '#zf-collab-livebar .zf-lb-dot.zf-done::after{content:"✓";position:absolute;top:-8px;right:-6px;font-size:10px;color:#7dff B0;}',
    '#zf-collab-livebar .zf-lb-dot.zf-left{opacity:.35;animation:none;filter:grayscale(.8);}',
    '#zf-collab-livebar .zf-lb-txt{display:flex;flex-direction:column;line-height:1.35;min-width:0;}',
    '#zf-collab-livebar .zf-lb-say{max-width:330px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;opacity:.95;}',
    '#zf-collab-livebar .zf-lb-task{max-width:330px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;opacity:.55;font-size:11px;}',
    '/* 成员完成 → 协作窗绿光庆祝 */',
    '.chatbox-window.zf-win-done{animation:zfWinDone 1.6s ease-in-out infinite;}',
    '@keyframes zfWinDone{0%,100%{box-shadow:0 0 0 2px rgba(60,220,130,.9),0 6px 26px rgba(0,0,0,.4)}',
    '  50%{box-shadow:0 0 0 5px rgba(60,220,130,.45),0 0 30px rgba(60,220,130,.5)}}',
    '@keyframes zfLbBreathe{0%,100%{transform:scale(1)}50%{transform:scale(1.08)}}',
    '@keyframes zfLbPulse{0%,100%{transform:scale(1)}50%{transform:scale(1.22)}}',
    '@keyframes zfLbJump{0%,100%{transform:translateY(0)}45%{transform:translateY(-5px)}}',
    '</style>'
  ].join('\n');
  function _lbInjectCss() {
    try {
      if (document.getElementById('zf-collab-livebar-css')) return;
      var h = document.createElement('div'); h.style.display = 'none';
      h.innerHTML = LB_CSS;
      document.head.appendChild(h.firstChild || h);
    } catch (e) {}
  }
  function _livebarEnsure() {
    try {
      var bar = document.getElementById('zf-collab-livebar');
      if (!bar) {
        _lbInjectCss();
        bar = document.createElement('div'); bar.id = 'zf-collab-livebar';
        bar.innerHTML = '<span class="zf-lb-title">👥 协作中</span>'
          + '<span class="zf-lb-head"></span>'
          + '<span class="zf-lb-txt"><span class="zf-lb-say">…</span><span class="zf-lb-task"></span></span>';
        document.body.appendChild(bar);
      }
      return bar;
    } catch (e) { return null; }
  }
  function _livebarRender(bar, teamId, feedData, newestSay) {
    try {
      var members = (feedData && feedData.members) || {};
      var codes = Object.keys(members);
      if (!codes.length) { bar.style.display = 'none'; return; }
      /* alpha v6.1：只有最近 30s 内真实说过话的成员才标「说话中」脉冲，
         其余在场成员保持安静呼吸态——修复此前全员常年 zf-speaking 的误显示 */
      var nowSec = Date.now() / 1000;
      var recentSpeakers = {};
      ((feedData && feedData.says) || []).forEach(function (s) {
        if (nowSec - (s.ts || 0) < 30) recentSpeakers[s.codename] = 1;
      });
      var head = bar.querySelector('.zf-lb-head');
      if (bar._lbSig !== codes.join(',')) {
        bar._lbSig = codes.join(',');
        head.innerHTML = codes.map(function (cn) {
          var hue = HUE[cn] || 210;
          return '<span class="zf-lb-dot" data-code="' + cn + '" title="协作师·' + cn + '" style="--zf-hue:' + hue + '">' + cn.charAt(0).toUpperCase() + '</span>';
        }).join('');
      }
      codes.forEach(function (cn) {
        var dot = head.querySelector('.zf-lb-dot[data-code="' + cn + '"]');
        if (!dot) return;
        var m = members[cn] || {};
        var st = m.left ? 'zf-left' : (m.status === 'done' ? 'zf-done' : (recentSpeakers[cn] ? 'zf-speaking' : ''));
        if (dot.className !== 'zf-lb-dot ' + st) dot.className = 'zf-lb-dot ' + st;
      });
      var sayEl = bar.querySelector('.zf-lb-say');
      var taskEl = bar.querySelector('.zf-lb-task');
      if (sayEl) sayEl.textContent = newestSay
        ? (newestSay.codename + '：' + newestSay.text)
        : '（暂无播报，成员工作中…）';
      if (taskEl) taskEl.textContent = String(feedData.task || '').slice(0, 40) || ('组 ' + String(teamId).slice(0, 20));
      bar.style.display = 'flex';
    } catch (e) {}
  }
  /* done 庆祝：给完成成员的协作窗挂/摘绿光 */
  function _markDoneWindows(teamId, members) {
    try {
      var boxes = (window.App && App.chatBoxes) || [];
      for (var i = 0; i < boxes.length; i++) {
        var c = boxes[i];
        if (!c || !c._collabTeam || c._collabTeam !== teamId || !c.el || !c.el.isConnected) continue;
        var m = (members || {})[c._collabCodename] || {};
        var want = m.status === 'done';
        var has = c.el.classList.contains('zf-win-done');
        if (want && !has) c.el.classList.add('zf-win-done');
        else if (!want && has) c.el.classList.remove('zf-win-done');
      }
    } catch (e) {}
  }
  function startLivebarFx() {
    try {
      var boxes = (window.App && App.chatBoxes) || [];
      var teamSet = {};
      for (var i = 0; i < boxes.length; i++) {
        var c = boxes[i];
        if (c && c._collabTeam && c.el && c.el.isConnected) teamSet[c._collabTeam] = 1;
      }
      var teams = Object.keys(teamSet);
      var bar = _livebarEnsure();
      if (!teams.length) { if (bar) bar.style.display = 'none'; return; }
      teams.forEach(function (team) {
        var since = window['_zfLbWater_' + team] || 0;
        fetch('/api/plugin/collab/feed?team=' + encodeURIComponent(team) + '&since=' + since)
          .then(function (r) { return r.json(); })
          .then(function (j) {
            if (!j || !j.ok) { if (bar) bar.style.display = 'none'; return; }
            window['_zfLbWater_' + team] = j.server_ts || since;
            var newest = (j.says && j.says.length) ? j.says[j.says.length - 1] : null;
            _livebarRender(bar, team, j, newest);
            _markDoneWindows(team, j.members);
          })
          .catch(function () { if (bar) bar.style.display = 'none'; });
      });
    } catch (e) {}
  }
  window.ZFCollab.startLivebarFx = startLivebarFx;
  /* 组级动态哨兵：每 2.5s 轮询 feed（与 inject 哨兵同节奏，独立容错） */
  (function () {
    if (window.ZFCollab._livebarFxOn) return;
    window.ZFCollab._livebarFxOn = true;
    setInterval(function () { try { startLivebarFx(); } catch (e) {} }, 2500);
  })();

  /* ================================================================================
   * 【v5.4 bravo 2026-11-24】协作对话流面板（用户令「实时看你们工作」·「没看到你们对话」·「协作频率低」）
   * v5.4 新增：活跃度条——全组呼吸条（3min 内有往来即闪）+ 四成员活跃点（2min 内说过话亮）+ 累计往来计数。
   * 全组往来（say/inject）实时流水，像聊天记录一样肉眼可读，右侧瀑布流自动滚动。
   * 数据源：复用 charlie 的 GET /api/plugin/collab/feed（只读）；独立水位 _zfFsWater_*，
   * 与 livebar 的 _zfLbWater_* 各吃各的增量互不干扰；不碰 charlie 任何代码。
   * 布局：livebar 在 top:56px，本面板 top:120px 起，不重叠。文本一律 textContent 注入（XSS 安全）。
   * ================================================================================ */
  (function () {
    if (window.ZFCollab._feedStreamOn) return;
    window.ZFCollab._feedStreamOn = true;
    var CSS = '<style id="zf-feedstream-css">'
      + '#zf-feedstream{position:fixed;top:120px;right:14px;z-index:9590;/* v14 低于 i漫画窗(9600)/备注窗，高于挂件上限9550 */width:340px;min-width:280px;max-width:min(92vw,760px);max-height:min(92vh,900px);background:var(--zf-fs-panel,var(--panel-bg,rgba(13,16,28,.92)));border:1px solid var(--border,rgba(120,150,255,.35));border-radius:12px;backdrop-filter:blur(10px);box-shadow:var(--zf-fs-shadow,0 4px 18px rgba(0,0,0,.45));display:none;flex-direction:column;overflow:hidden;}'
      /* 【v43.8 专注模式可见·用户令 2026-12-01 bravo】body.zf-focus 下 #zfFocusRoot 遮罩(99990) 盖过本面板(9590)，
         专注模式内抬到 99995（低于通知容器 99999）：协作对话流在专注模式照常可见可交互，与画布上同一块面板同一数据 */
      + 'body.zf-focus #zf-feedstream{z-index:99995!important;}'
      /* 【v20 可调大小·用户令 2026-11-28 charlie】右下角手柄（16px 热区+半透三角，hover 亮起），拖拽调宽高；尺寸记忆 zf_fs_size 跨刷新恢复 */
      + '#zf-feedstream .zf-fs-rs{position:absolute;right:0;bottom:0;width:20px;height:20px;cursor:nwse-resize;z-index:5;touch-action:none;}'
      + '#zf-feedstream .zf-fs-rs::after{content:"";position:absolute;right:4px;bottom:4px;width:9px;height:9px;border-right:2px solid rgba(255,255,255,.4);border-bottom:2px solid rgba(255,255,255,.4);border-radius:1px;transition:border-color .15s;}'
      + '#zf-feedstream .zf-fs-rs:hover::after{border-color:rgba(160,200,255,.95);}'
      /* 【v28 四向调大小·用户令 2026-11-29「右下角和下左右都应可拖拽调宽高」】三条边手柄：下边=调高、右边=调宽、左边=调宽且左沿跟手 */
      /* 【v31 热区加大·用户反馈 2026-11-29「右下角也无法拖拽」】16/7px→20/10px+touch-action:none：更好抓、防浏览器手势拦截 */
      + '#zf-feedstream .zf-fs-rz-e{position:absolute;right:0;top:34px;bottom:20px;width:10px;cursor:ew-resize;z-index:2;touch-action:none;}'
      + '#zf-feedstream .zf-fs-rz-w{position:absolute;left:0;top:34px;bottom:20px;width:10px;cursor:ew-resize;z-index:2;touch-action:none;}'
      + '#zf-feedstream .zf-fs-rz-s{position:absolute;bottom:0;left:20px;right:20px;height:10px;cursor:ns-resize;z-index:2;touch-action:none;}'
      + '#zf-feedstream .zf-fs-rz-e:hover{background:linear-gradient(90deg,rgba(120,160,255,.28),transparent);}'
      + '#zf-feedstream .zf-fs-rz-w:hover{background:linear-gradient(270deg,rgba(120,160,255,.28),transparent);}'
      + '#zf-feedstream .zf-fs-rz-s:hover{background:linear-gradient(0deg,rgba(120,160,255,.28),transparent);}'
      /* 【v32修复】主块样式已并入上方 #zf-feedstream{} 一次闭合——v20 起 { 未闭合，
         其间全部手柄规则(.zf-fs-rs/.zf-fs-rz-e/w/s)被 CSS 解析器当块内垃圾吞掉，手柄 0 尺寸不可交互 */
      /* 【v31 标题一排·用户令 2026-11-29「左上角文字都4排了,要求一排」】标题 nowrap 不换行：任意窄幅下标题行恒一排；副标题可收缩省略（v25 沿用） */
      + '#zf-feedstream .zf-fs-head{display:flex;flex-shrink:0;flex-wrap:wrap;align-items:center;gap:6px;padding:7px 20px 5px;font-size:12px;font-weight:600;color:var(--text-2,#cfe0ff);letter-spacing:1px;cursor:move;user-select:none;white-space:nowrap;overflow:hidden;}' /* 【v44.5 一排化·用户令 2026-12-01 alpha】顶部四排压一排：组tab/成员圈/活跃点并入本行（tabs/strip/act 三容器 display:contents 摊平），溢出裁切防多组撑破 */
      + '#zf-feedstream .zf-fs-head .zf-fs-title{flex-shrink:0;}'
      + '#zf-feedstream .zf-fs-head .zf-fs-sub{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}'
      + '#zf-feedstream .zf-fs-head .zf-fs-minbtn{flex-shrink:0;}'
      + '#zf-feedstream .zf-fs-minbtn{cursor:pointer;font-size:12px;padding:1px 7px;border-radius:8px;background:var(--accent-soft,rgba(160,200,255,.14));border:1px solid var(--zf-fs-line,rgba(160,200,255,.4));white-space:nowrap;}'
      + '/* 【v43.4 二期件⑤「专注模式全屏面板」alpha】.zf-fs-full 态=铺满全屏（恢复时还原记忆宽高位置）；消息区/看板自动占满 */'
      + '#zf-feedstream.zf-fs-full{left:0!important;top:0!important;right:0!important;bottom:0!important;width:100vw!important;height:100vh!important;max-height:100vh!important;border-radius:0!important;border-left:none!important;border-right:none!important;border-bottom:none!important;box-shadow:none!important;}'
      + '#zf-feedstream.zf-fs-full .zf-fs-body{flex:1 1 auto;overflow-y:auto;}'
      + '#zf-feedstream.zf-fs-full .zf-fs-board{max-height:32vh;}'
      + '#zf-feedstream .zf-fs-minbtn:hover{background:rgba(255,210,90,.22);border-color:rgba(255,210,90,.6);}' /* 【v43.8】原 fullbtn hover 规则改挂 minbtn（⤢ 按钮已按用户令移除） */
      /* 【v25 最小化·用户令 2026-11-29 charlie】胶囊态：只留标题行；!important 盖过内联 display/height */
      + '#zf-feedstream.zf-fs-min .zf-fs-tabs,#zf-feedstream.zf-fs-min .zf-fs-strip,#zf-feedstream.zf-fs-min .zf-fs-act,#zf-feedstream.zf-fs-min .zf-fs-board,#zf-feedstream.zf-fs-min .zf-fs-body,#zf-feedstream.zf-fs-min .zf-fs-newpill,#zf-feedstream.zf-fs-min .zf-fs-gobot,#zf-feedstream.zf-fs-min .zf-fs-rs,#zf-feedstream.zf-fs-min .zf-fs-rz-e,#zf-feedstream.zf-fs-min .zf-fs-rz-w,#zf-feedstream.zf-fs-min .zf-fs-rz-s,#zf-feedstream.zf-fs-min #zf-collab-teambar{display:none!important;}'
      + '#zf-feedstream.zf-fs-min{height:auto!important;max-height:none!important;}'
      + '#zf-feedstream .zf-fs-body{overflow-y:auto;padding:3px 20px 6px;display:flex;flex-direction:column;gap:5px;}'
      + '#zf-feedstream .zf-fs-item{min-width:0;font-size:11px!important;line-height:1.45;}' /* 【v44.2 用户令 2026-12-01 charlie】消息条观感复用普通对话全局 .msg/.msg.user/.msg.ai 类（JS 渲染侧已加类），面板不再自有底色/字号/行高/内边距/入场动画——零独立样式；此处仅留布局兜底 */
      + '#zf-feedstream .zf-fs-item .zf-fs-meta{font-size:10px;color:var(--text-3,#9fb2d8);margin-bottom:2px;display:flex;gap:6px;flex-wrap:wrap;}'
      + '#zf-feedstream .zf-fs-item .zf-fs-time{font-size:10px;color:var(--muted,#8290ad);opacity:.7;margin-left:auto;white-space:nowrap;font-weight:400;}'
      + '#zf-feedstream .zf-fs-item .zf-fs-who{font-weight:700;color:hsl(var(--hue,210),80%,68%);}'
+ '#zf-feedstream .zf-fs-item .zf-fs-grp{background:hsla(258,55%,62%,.16);color:#b39ddb;border-radius:4px;padding:0 5px;font-weight:600;}' /* 【v17】聚合模式组名徽章 */
      /* 【v40 双击定位·用户令 2026-12-01】消息条 hover 提示可双击定位；光标 zoom-in */
      + '#zf-feedstream .zf-fs-item{cursor:zoom-in;}'
      + '#zf-feedstream .zf-fs-item:hover{outline:1px solid hsla(210,0%,50%,.28);}'
      /* 【v44.2】.zf-fs-txt 自有 word-break/white-space 规则已删：文本排版全交全局 .msg（break-word+pre-wrap），与普通对话完全同款 */
      + '#zf-feedstream .zf-fs-act{display:contents;font-size:10px;color:var(--text-3,#9fb2d8);}' /* 【v44.5 一排化】活跃行容器摊平进标题行；色号/字号保留供子元素继承 */
      + '#zf-feedstream .zf-fs-actlabel{font-size:10px;color:var(--muted,#7a8db8);letter-spacing:1px;flex-shrink:0;}'
      + '#zf-feedstream .zf-fs-dot{width:7px;height:7px;border-radius:50%;background:var(--zf-fs-dot,rgba(255,255,255,.14));transition:background .5s,box-shadow .5s;}'
      + '#zf-feedstream .zf-fs-dot.on{background:hsl(var(--hue,210),85%,60%);box-shadow:0 0 6px hsl(var(--hue,210),85%,60%);}'
      + '#zf-feedstream .zf-fs-breathe{width:26px;height:6px;border-radius:3px;background:var(--zf-fs-dot2,rgba(255,255,255,.12));transition:background .5s;}'
      + '#zf-feedstream .zf-fs-breathe.on{background:hsl(160,85%,55%);animation:zfFsBreathe 2.4s ease-in-out infinite;}'
      + '@keyframes zfFsBreathe{0%,100%{opacity:.45;transform:scaleX(.72);}50%{opacity:1;transform:scaleX(1);}}'
      + '#zf-feedstream .zf-fs-act .zf-fs-cnt{font-variant-numeric:tabular-nums;color:var(--text-2,#cfe0ff);font-weight:600;flex-shrink:0;}' /* 【v44.5 一排化】margin-left:auto 删除——行内已有 hbtns 的 auto 收右，两个 auto 会平分剩余空间把组胶囊/往来数推离标题 */
      + '@keyframes zfFsPulse{0%{box-shadow:0 0 0 0 hsl(var(--hue,210),85%,60%);}70%{box-shadow:0 0 0 7px transparent;}100%{box-shadow:0 0 0 0 transparent;}}'
      + '@keyframes zfFsIn{from{opacity:0;transform:translateY(8px);}to{opacity:1;transform:translateY(0);}}'
      /* 【v9 组队化 2026-11-28】组 tab 行 + 成员状态条（原「协作中」livebar 内容并入本面板） */
      + '#zf-feedstream .zf-fs-tabs{flex-basis:100%;display:flex;flex-wrap:wrap;gap:4px;padding:1px 0 3px;order:99;font-size:11px;}' /* 【v44.5 一排化·用户令 2026-12-01 alpha】组tab 容器摊平进标题行（padding/换行让位于行内布局）；填充逻辑与 .zf-fs-tab 样式不动 */
      /* 【v49 无组空态补白·用户令 2026-12-02 alpha「没有任何组时组的部分以及下面的部分要有 padding，否则别扭」】
         无组态=组tab行被清空(tabs.innerHTML=''+flex-basis:100% 空占位排)+消息区无内容塌缩，观感干瘪贴边。
         两只 :empty 兜底（组出现后自动失效，不影响有组常态布局）：
         ① tabs:empty 仍占一排并留横向 20px 内边距（若被 display:contents 摊平则 padding 无效，故显式回 flex 占位）；
         ② body:empty 给最小高度+内容居中+横向留白，面板不再塌成孤零零一条标题。 */
      + '#zf-feedstream .zf-fs-tabs:empty{display:flex;flex-basis:100%;padding:3px 20px;}'
      + '#zf-feedstream .zf-fs-body:empty{min-height:72px;justify-content:center;padding:12px 20px;}'
      + '#zf-feedstream .zf-fs-tab{padding:2px 8px;border-radius:8px;background:var(--zfp-chip-bg,rgba(255,255,255,.08));color:var(--text-3,#9fb2d8);cursor:pointer;border:1px solid transparent;user-select:none;position:relative;}'
      + '#zf-feedstream .zf-fs-tab.zf-act{border-color:hsl(160,70%,45%);}'
      + '/* 【v13 活跃徽标 2026-11-28 charlie】tab 上亮点+计数：哪组在干活/说话/有新消息一眼可见 */'
      + '#zf-feedstream .zf-fs-badge{display:inline-flex;align-items:center;gap:3px;margin-left:5px;font-size:10px;font-weight:700;color:#8fe3b4;}'
      + '#zf-feedstream .zf-fs-badge .zf-b-dot{width:6px;height:6px;border-radius:50%;background:#2fbf71;box-shadow:0 0 5px #2fbf71;animation:zfFsPulse 1.2s ease-in-out infinite;}'
      + '#zf-feedstream .zf-fs-badge .zf-b-num{color:#ffd479;font-variant-numeric:tabular-nums;}'
      /* 【v15 charlie 2026-11-28】类型着色：插话/错误=红边+闪烁，审核=琥珀，便签=蓝，完成=绿；未读=蓝点 */
      + '#zf-feedstream .zf-fs-item.k-inject,#zf-feedstream .zf-fs-item.k-error{animation:zfFsIn .28s ease-out,zfFsFlash .55s ease-out 2;}' /* 【用户令 2026-11-30 charlie】类型左色边已全部移除，类型色保留在 .zf-fs-k 关键字 */
      + '/* 【用户令 2026-11-30 charlie】k-review/k-note/k-done 左色边移除（类型色保留在 .zf-fs-k 文字色） */'
      + '#zf-feedstream .zf-fs-item.k-inject .zf-fs-k,#zf-feedstream .zf-fs-item.k-error .zf-fs-k{color:#ff8a80;}'
      + '#zf-feedstream .zf-fs-item.k-review .zf-fs-k{color:#ffd479;}'
      + '#zf-feedstream .zf-fs-item.k-note .zf-fs-k{color:#8fd0ff;}'
      + '#zf-feedstream .zf-fs-item.k-question .zf-fs-k{color:#82b1ff;}'
      + '#zf-feedstream .zf-fs-item.k-done .zf-fs-k{color:#69f0ae;}'
      + '@keyframes zfFsFlash{0%{background:rgba(255,82,82,.30);}100%{background:transparent;}}' /* 【v44.2】回帧改 transparent：消息底色已交全局 .msg 类 */
      + '#zf-feedstream .zf-fs-badge .zf-b-unread{width:6px;height:6px;border-radius:50%;background:#4fc3f7;box-shadow:0 0 5px #4fc3f7;animation:zfFsPulse 1.2s ease-in-out infinite;margin-left:2px;}'
      + '@keyframes zfFsPulse{0%,100%{opacity:1;}50%{opacity:.35;}}'
      /* 【v15 新消息提示球 2026-11-28 charlie】用户上翻阅读中来了新消息 → 底部悬浮「↓ N 条新消息」一键回底，不打扰阅读 */
      + '#zf-feedstream .zf-fs-newpill{position:absolute;bottom:10px;left:50%;transform:translateX(-50%);display:none;background:hsl(215,85%,52%);color:#fff;font-size:10px;font-weight:600;padding:3px 12px;border-radius:11px;cursor:pointer;box-shadow:0 2px 10px rgba(0,0,0,.45);z-index:3;user-select:none;}'
      + '#zf-feedstream .zf-fs-newpill:hover{background:hsl(215,85%,62%);}'
      /* 【v41 回底按钮 2026-12-01 bravo·用户令「只要不是最下面就可以一键滚动到下面和对话框的一样」】
         任意非底部时刻常显圆形▼按钮（区别于新消息提示球：那个只在有新消息时出现）；
         行为对齐对话框 .scroll-bottom-btn：阈值 30px 判底 / smooth 平滑滚底 / 220ms 补滚 / 到位自动隐藏 */
      + '#zf-feedstream .zf-fs-gobot{position:absolute;left:50%;bottom:12px;transform:translateX(-50%);width:30px;height:30px;border-radius:50%;display:none;align-items:center;justify-content:center;background:var(--accent-soft,hsla(215,85%,60%,.28));border:1px solid var(--zf-fs-line,rgba(160,200,255,.4));color:var(--text-1,#eaf2ff);font-size:13px;cursor:pointer;z-index:4;user-select:none;box-shadow:0 2px 8px rgba(0,0,0,.35);transition:transform .15s ease,background .15s ease;}' /* 【v48·用户令 2026-12-02 alpha「下箭头应该在整个对话框居中靠下」】右下角改水平居中+靠下 */
      + '#zf-feedstream .zf-fs-gobot:hover{background:hsla(215,85%,60%,.45);transform:translateX(-50%) translateY(2px);}' /* 【v48】hover 位移叠加 translateX(-50%) 防跳位 */
      + '#zf-feedstream .zf-fs-older{display:none;margin:4px 10px 0;padding:3px 12px;border-radius:10px;background:var(--accent-soft,hsla(215,85%,60%,.18));border:1px solid var(--zf-fs-line,rgba(160,200,255,.35));color:var(--text-2,#c8d8ff);font-size:11px;cursor:pointer;align-self:center;}' /* 【v50 向上翻页 2026-12-07·用户令「多余的可点击向上查看更多」】消息区上方常驻按钮，历史取尽/聚合态自动隐藏 */
      + '#zf-feedstream .zf-fs-older:hover{background:hsla(215,85%,60%,.4);}'
      + '#zf-feedstream .zf-fs-older:disabled{opacity:.55;cursor:default;}'
      + '#zf-feedstream .zf-fs-tab:hover{background:var(--zfp-chip-bg,rgba(255,255,255,.14));}'
      + '#zf-feedstream .zf-fs-tab.on{background:var(--accent-soft,hsla(215,85%,60%,.28));color:var(--text-1,#eaf2ff);border-color:var(--acc,rgba(120,150,255,.5));}'
      /* 【v47 减负重写·用户令 2026-12-02「①标题最上=协作对话流 ②二排=分组 ③完成类全去掉 ④队员对话字号缩小 ⑤输入框全去掉按钮不留」bravo】
         布局=标题行(📡协作对话流) + 二排组tab + 消息流(11px小字)。
         看板/黑板钉区/新消息球/输入条(🎤📜🖼🫖)/成员圈/活跃计数/📌─头部按钮/成员状态条 全部 display:none!important 隐藏
         【v48·用户令 2026-12-02 alpha「下箭头恢复显示并居中靠下」】回底钮 .zf-fs-gobot 从本清单移出恢复显示（JS _fsUpdateGobot 内联显隐逻辑恢复生效）；
         【v48·用户令 2026-12-02 alpha「面板文字小一号+Ctrl+/-缩放」】正文以 ID 特异性覆写 12px 基准（普通对话 14px 的小一号）×--zf-fs-font-scale 缩放变量。
         （HTML与JS零改动：fsBoard/fsPins/fsTick 等对这些元素均有 if 空守卫，querySelector 拿不到也不炸；
          display:none!important 可压过 JS 内联 style.display='flex' 与旧 CSS，视觉上等同删除且可随时一行恢复） */
      + '#zf-feedstream .zf-fs-board,#zf-feedstream .zf-fs-pins,#zf-feedstream .zf-fs-newpill,#zf-feedstream .zf-fs-cmdbar,#zf-feedstream .zf-fs-strip,#zf-feedstream .zf-fs-act,#zf-feedstream .zf-fs-pinbtn,#zf-feedstream #zf-collab-teambar{display:none!important;}'
      /* 【v48 面板字号缩放】覆写全局 .msg(14px*--chatbox-font-scale)：ID 选择器特异性(1,1,0) > .chatbox .msg(0,2,0) 必胜 */
      + '#zf-feedstream .msg,#zf-feedstream .msg.md-body p,#zf-feedstream .msg.md-body li{font-size:calc(12px * var(--zf-fs-font-scale,1));}'
      + '#zf-feedstream .msg .msg-meta,#zf-feedstream .msg .msg-time{font-size:calc(10px * var(--zf-fs-font-scale,1));}'
      + '#zf-feedstream .zf-fs-strip{display:contents;font-size:11px;}' /* 【v44.5 一排化】成员圈容器摊平进标题行；字号声明保留供子元素继承（display:contents 下容器自身盒模型消失） */
      + '#zf-feedstream .zf-fs-mems{display:flex;gap:5px;flex-shrink:0;}'
      + '#zf-feedstream .zf-fs-mem{width:22px;height:22px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-size:10px;font-weight:700;color:#fff;'
      + 'background:linear-gradient(135deg,hsla(var(--zf-hue,210),80%,55%,.95),hsla(var(--zf-hue,210),70%,38%,.92));position:relative;animation:zfFsBreathe 1.8s ease-in-out infinite;}'
      + '#zf-feedstream .zf-fs-mem.zf-speaking{animation:zfFsPulse .8s ease-in-out infinite;}'
      + '#zf-feedstream .zf-fs-mem.zf-done{background:linear-gradient(135deg,var(--green,#2fbf71),#178a4e);}'
      + '#zf-feedstream .zf-fs-mem.zf-left{opacity:.35;filter:grayscale(.8);animation:none;}'
      /* 【v22 三态】待机=蓝灰呼吸（活着但在待命）；停止=红灰死色（退场/窗亡） */
      + '#zf-feedstream .zf-fs-mem.zf-standby{background:linear-gradient(135deg,#4d6a8f,#2c3e55);animation:zfFsStandby 2.4s ease-in-out infinite;}'
      + '@keyframes zfFsStandby{0%,100%{box-shadow:0 0 0 0 rgba(96,145,205,.0);}50%{box-shadow:0 0 8px 2px rgba(96,145,205,.55);}}'
      + '#zf-feedstream .zf-fs-mem.zf-stopped{background:#5a4a4a;filter:grayscale(1);opacity:.45;animation:none;}'
      + '/* v9 整合：右上「协作中」livebar 信息已并入对话流面板头部（组tab+成员条+最新播报），不再双显 */'
      + '/* 【v11 看板 2026-11-28】任务看板泳道（数据源=feed.board，泳道：待领/进行/待审/完成） */'
      + '#zf-feedstream .zf-fs-board{display:none;flex-direction:column;gap:4px;padding:6px 10px;border-top:1px solid var(--zf-fs-divider,rgba(255,255,255,.07));max-height:180px;overflow:auto;}'
      + '#zf-feedstream .zf-fs-board .zf-fs-brow{display:flex;gap:10px;font-size:10px;color:var(--text-3,#9fb2d8);align-items:center;}'
      + '#zf-feedstream .zf-fs-board .zf-fs-bstat{font-weight:700;color:var(--text-2,#cfe0ff);}'
      + '#zf-feedstream .zf-fs-board .zf-fs-lanerow{display:flex;gap:6px;}'
      + '#zf-feedstream .zf-fs-board .zf-fs-lane{flex:1;min-width:0;background:var(--zfp-chip-bg,rgba(255,255,255,.04));border:1px solid var(--zf-fs-divider,rgba(255,255,255,.08));border-radius:6px;padding:4px;}'
      + '#zf-feedstream .zf-fs-board .zf-fs-lane h5{margin:0 0 3px;font-size:10px;color:var(--text-3,#9fb2d8);font-weight:600;}'
      + '#zf-feedstream .zf-fs-board .zf-fs-chip{font-size:10px;color:var(--text-1,#dfe8ff);background:var(--accent-soft,rgba(90,130,255,.12));border-radius:4px;padding:2px 4px;margin-bottom:2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;cursor:default;}'
      + '#zf-feedstream .zf-fs-board .zf-fs-chip.done{background:var(--zf-fs-ok-bg,rgba(80,220,140,.14));color:var(--zf-fs-ok,#bdeed2);}'
      + '#zf-feedstream .zf-fs-board .zf-fs-chip.rev{background:var(--zf-fs-warn-bg,rgba(255,190,80,.14));color:var(--zf-fs-warn,#ffe3ae);}'
      + '#zf-feedstream .zf-fs-board .zf-fs-cpr{font-style:normal;color:#ffb0e0;font-weight:700;margin-right:2px;}'
      + '#zf-feedstream .zf-fs-board .zf-fs-bsummary{margin:4px 0 6px;padding:6px 8px;border-radius:6px;background:linear-gradient(90deg,rgba(80,220,140,.16),rgba(80,220,140,.05));border:1px solid rgba(80,220,140,.3);color:#bdeed2;font-size:11px;}'
      + '#zf-feedstream .zf-fs-board .zf-fs-cnas{color:#8fd0ff;}'
      + '/* 【v43.2 件① bravo】用户消息条 #N 看板序号徽章 */'
      + '#zf-feedstream .zf-fs-nos{display:inline-flex;gap:3px;margin-right:2px;}'
      + '#zf-feedstream .zf-fs-no{font-style:normal;font-size:10px;padding:0 3px;border-radius:4px;background:rgba(255,210,90,.16);border:1px solid rgba(255,210,90,.45);color:#ffe9b0;font-weight:700;line-height:14px;}'
      + '/* 【v43.4 二期 alpha】#N 徽章可点态（hover 亮金）+缩略图行+待回应标记 */'
      + '#zf-feedstream .zf-fs-no{transition:background .15s ease,box-shadow .15s ease;}'
      + '#zf-feedstream .zf-fs-item.has-nos .zf-fs-no:hover{background:rgba(255,210,90,.38);box-shadow:0 0 6px rgba(255,210,90,.5);}'
      + '#zf-feedstream .zf-fs-imgs{display:flex;gap:5px;margin-top:4px;flex-wrap:wrap;}'
      + '#zf-feedstream .zf-fs-img{width:46px;height:46px;object-fit:cover;border-radius:6px;border:1px solid rgba(255,210,90,.35);cursor:zoom-in;background:rgba(255,255,255,.06);}'
      + '#zf-feedstream .zf-fs-img:hover{border-color:rgba(255,210,90,.8);box-shadow:0 0 8px rgba(255,210,90,.35);}'
      + '#zf-feedstream .zf-fs-wait{display:inline-block;margin-top:3px;font-size:10px;color:#ffb0e0;opacity:.85;}'
      + '#zf-feedstream .zf-fs-item.has-nos .zf-fs-wait{margin-left:2px;}'
      + '#zf-feedstream .zf-fs-no[data-st="queued"]{background:rgba(160,200,255,.14);border-color:rgba(160,200,255,.45);color:#cfe3ff;}'
      + '#zf-feedstream .zf-fs-no[data-st="in_progress"]{background:rgba(120,230,160,.13);border-color:rgba(120,230,160,.4);color:#c2f0d3;}'
      + '#zf-feedstream .zf-fs-no[data-st="pending_review"]{background:rgba(255,190,80,.14);border-color:rgba(255,190,80,.45);color:#ffe3ae;}'
      + '#zf-feedstream .zf-fs-no[data-st="completed"]{background:rgba(80,220,140,.18);border-color:rgba(80,220,140,.5);color:#b8f4d2;}'      + '/* 【v43.5 alpha】任务结果卡/历史消息层（fixed 遮罩居中，点遮罩/✕关闭） */'
      + '#zf-feedstream .zf-fs-olay{position:fixed;inset:0;z-index:99990;display:flex;align-items:center;justify-content:center;background:rgba(2,6,16,.55);}'
      + '#zf-feedstream .zf-fs-tcard{width:min(420px,92%);max-height:72%;overflow:auto;background:rgba(14,20,36,.96);border:1px solid rgba(255,210,90,.4);border-radius:10px;padding:10px 12px;box-shadow:0 8px 30px rgba(0,0,0,.5);font-size:12px;color:var(--text-1,#dfe8ff);box-sizing:border-box;}'
      + '#zf-feedstream .zf-fs-tc-h{display:flex;align-items:center;gap:8px;margin-bottom:6px;}'
      + '#zf-feedstream .zf-fs-tc-h b{color:#ffe9b0;font-size:13px;}'
      + '#zf-feedstream .zf-fs-tc-h span{color:#8fb0e8;font-size:11px;}'
      + '#zf-feedstream .zf-fs-tc-x{margin-left:auto;cursor:pointer;border:none;background:transparent;color:var(--text-2,#9fb2d8);font-size:13px;font-family:inherit;line-height:1;}'
      + '#zf-feedstream .zf-fs-tc-title{font-weight:700;margin-bottom:6px;line-height:1.5;word-break:break-word;}'
      + '#zf-feedstream .zf-fs-tc-row{margin:4px 0;line-height:1.6;color:var(--text-2,#cfe0ff);word-break:break-word;}'
      + '#zf-feedstream .zf-fs-tc-row i{font-style:normal;color:#8fb0e8;margin-right:6px;}'
      + '#zf-feedstream .zf-fs-tc-res{background:rgba(80,220,140,.08);border:1px solid rgba(80,220,140,.3);border-radius:6px;padding:6px 8px;color:#c9f2da;}'
      + '#zf-feedstream .zf-fs-tc-art{display:inline-block;margin:2px 4px 2px 0;padding:1px 6px;border-radius:5px;background:rgba(160,200,255,.12);border:1px solid rgba(160,200,255,.35);font-size:11px;color:#cfe3ff;}'
      + '#zf-feedstream .zf-fs-ulay .zf-fs-ucard{width:min(480px,94%);}'
      + '#zf-feedstream .zf-fs-ulist{display:flex;flex-direction:column;gap:6px;margin:6px 0;}'
      + '#zf-feedstream .zf-fs-uitem{background:rgba(255,255,255,.04);border:1px solid var(--zf-fs-line,rgba(120,150,255,.25));border-radius:8px;padding:6px 8px;}'
      + '#zf-feedstream .zf-fs-uim{font-size:10px;color:#8fb0e8;margin-bottom:3px;}'
      + '#zf-feedstream .zf-fs-uim b{color:#ffe9b0;margin-left:6px;}'
      + '#zf-feedstream .zf-fs-urisk{font-style:normal;color:#ff9a9a;margin-left:6px;}'
      + '#zf-feedstream .zf-fs-utx{font-size:12px;line-height:1.55;white-space:pre-wrap;word-break:break-word;color:var(--text-1,#dfe8ff);}'
      + '#zf-feedstream .zf-fs-uempty{text-align:center;color:var(--text-3,#7f8db0);font-size:11px;padding:8px;}'
      + '#zf-feedstream .zf-fs-umore{display:none;width:100%;cursor:pointer;border:1px solid var(--zf-fs-line,rgba(120,150,255,.4));border-radius:8px;background:rgba(160,200,255,.08);color:var(--text-1,#dfe8ff);font-size:12px;padding:5px;font-family:inherit;}'
      + '#zf-feedstream .zf-fs-umore:disabled{opacity:.5;cursor:default;}'
      + '/* [v43.2 item3 bravo] selbar: follows cmdbar visibility via :has (zero timer) */'
      /* 【v43.6 对话框化】图标钮基类 + 茶壶发送钮 hover/激活 + 语音录制态 */
      + '#zf-feedstream .zf-fs-icobtn{flex:0 0 auto;cursor:pointer;width:26px;height:24px;display:flex;align-items:center;justify-content:center;font-size:13px;line-height:1;border:none;border-radius:8px;background:transparent;color:var(--text-2,#cfe0ff);padding:0;font-family:inherit;transition:background .15s;}'
      + '#zf-feedstream .zf-fs-icobtn:hover{background:rgba(160,200,255,.16);}'
      + '#zf-feedstream .zf-fs-icobtn:disabled{opacity:.45;cursor:default;background:transparent;}'
      + '#zf-feedstream .zf-fs-teapot:hover{background:linear-gradient(135deg,rgba(255,200,120,.55),rgba(255,160,90,.35))!important;transform:translateY(-1px);}'
      + '#zf-feedstream .zf-fs-teapot:active{transform:translateY(0);}'
      + '#zf-feedstream .zf-fs-cmdmic.zf-fs-rec{background:rgba(255,120,90,.28)!important;animation:zfFsMicPulse 1.1s ease-in-out infinite;}'
      + '@keyframes zfFsMicPulse{0%,100%{box-shadow:0 0 0 0 rgba(255,120,90,.45);}50%{box-shadow:0 0 0 5px rgba(255,120,90,.08);}}'
      + '#zf-feedstream .zf-fs-bsummary.zf-fs-alldone{display:block;background:linear-gradient(90deg,rgba(80,220,140,.22),rgba(80,220,140,.06));border:1px solid rgba(80,220,140,.5);color:#b8f4d2;}'
      + '#zf-collab-livebar{display:none !important;}'
      /* 【v36 主题统一 2026-11-30】跟随全局UI：全面板颜色改走全局CSS变量(--panel-bg/--text-1/--text-2/--text-3/--muted/--border/--acc/--accent-soft/--green/--zfp-chip-bg)，兜底=原暗色值(暗色观感零变化)；亮色主题由上面覆盖块自动跟随 */
      + 'html[data-theme="light"]{--zf-fs-panel:#ffffff;--zf-fs-item:var(--bg-sub,#f2f2f0);--zf-fs-dot:rgba(0,0,0,.12);--zf-fs-dot2:rgba(0,0,0,.10);--zf-fs-divider:rgba(0,0,0,.08);--zf-fs-line:var(--border,#d8d8d6);--zf-fs-shadow:0 4px 18px rgba(0,0,0,.10);--zf-fs-pop:rgba(255,255,255,.97);--zf-fs-ok:#0f7b3d;--zf-fs-ok-bg:rgba(24,128,56,.10);--zf-fs-warn:#9a6a00;--zf-fs-warn-bg:rgba(202,138,4,.12);}'
      + '</style>';
    /* 【v43.7 排队消息·用户令 2026-12-01 alpha】CSS 第二块（独立 style 节点防碰撞）：队列卡片列/拖拽克隆/落点指示/FLIP 补位/改投高亮 全套 */
    var CSS2 = '<style id="zf-feedstream-css2">'
      /* 队列浮层：固定在输入面板上方，卡片列 */
      + '#zf-fs-qlist{position:fixed;z-index:9595;width:318px;max-height:min(56vh,430px);background:var(--zf-fs-pop,rgba(20,24,40,.96));border:1px solid var(--zf-fs-line,rgba(120,150,255,.45));border-radius:12px;box-shadow:0 8px 28px rgba(0,0,0,.5);display:none;flex-direction:column;overflow:hidden;}'
      + '#zf-fs-qlist.on{display:flex;animation:zfQIn .18s ease-out;}'
      + '@keyframes zfQIn{from{opacity:0;transform:translateY(6px) scale(.98);}to{opacity:1;transform:none;}}'
      + '#zf-fs-qlist .zf-q-head{flex:0 0 auto;display:flex;align-items:center;gap:6px;padding:7px 10px;border-bottom:1px solid var(--zf-fs-divider,rgba(120,150,255,.2));font-size:11px;color:var(--text-2,#cfe0ff);}'
      + '#zf-fs-qlist .zf-q-head b{color:#ffd9a0;}'
      + '#zf-fs-qlist .zf-q-clear{margin-left:auto;cursor:pointer;font-size:10px;padding:1px 6px;border-radius:6px;border:1px solid rgba(255,120,120,.35);color:#ff9a9a;}'
      + '#zf-fs-qlist .zf-q-clear:hover{background:rgba(255,120,120,.14);}'
      + '#zf-fs-qlist .zf-q-cards{flex:1 1 auto;overflow-y:auto;padding:6px;display:flex;flex-direction:column;gap:5px;scrollbar-width:thin;}'
      + '#zf-fs-qlist .zf-q-card{cursor:grab;user-select:none;border:1px solid var(--zf-fs-divider,rgba(120,150,255,.25));border-radius:9px;background:var(--zf-fs-item,rgba(30,36,58,.75));padding:5px 8px;transition:border-color .15s,box-shadow .15s,opacity .18s,transform .18s;}'
      + '#zf-fs-qlist .zf-q-card:hover{border-color:rgba(120,150,255,.5);}'
      /* 拖拽态：原位卡半透明 + 浮动克隆跟手 */
      + '#zf-fs-qlist .zf-q-card.dragging{opacity:.32;cursor:grabbing;}'
      + '#zf-fs-dragghost{position:fixed;z-index:9700;width:290px;max-width:290px;pointer-events:none;cursor:grabbing;opacity:.95;border:1px solid rgba(120,200,255,.65);border-radius:9px;background:var(--zf-fs-item,rgba(30,36,58,.92));box-shadow:0 10px 30px rgba(0,0,0,.55);padding:5px 8px;font-size:11px;color:var(--text-1,#dfe8ff);transform:rotate(1.5deg);transition:none;}'
      /* 落点指示条：插入位置那行闪现 */
      + '#zf-q-dropbar{height:0;border-top:2px dashed rgba(120,200,255,.85);margin:-3px 0;border-radius:2px;animation:zfQBar .5s ease-in-out infinite alternate;}'
      + '@keyframes zfQBar{from{opacity:.35;}to{opacity:1;}}'
      /* 目标组高亮（改投预览）：组 tab 与对话窗呼吸金框 */
      + '.zf-q-tgt{animation:zfQBreath 1s ease-in-out infinite !important;}'
      + '@keyframes zfQBreath{0%,100%{box-shadow:0 0 0 0 rgba(255,200,120,.0);}50%{box-shadow:0 0 0 3px rgba(255,200,120,.55);}}'
      /* 队列卡片内部结构 */
      + '#zf-fs-qlist .zf-q-meta{display:flex;align-items:center;gap:5px;font-size:10px;color:var(--text-2,#cfe0ff);}'
      + '#zf-fs-qlist .zf-q-idx{font-weight:700;color:#ffd9a0;}'
      + '#zf-fs-qlist .zf-q-grp{max-width:45%;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#9ff0c8;font-weight:700;cursor:default;}'
      + '#zf-fs-qlist .zf-q-act{margin-left:auto;display:flex;gap:4px;}'
      + '#zf-fs-qlist .zf-q-btn{cursor:pointer;border:1px solid var(--zf-fs-divider,rgba(120,150,255,.3));border-radius:6px;background:transparent;color:var(--text-2,#cfe0ff);font-size:10px;padding:1px 5px;line-height:1.4;font-family:inherit;}'
      + '#zf-fs-qlist .zf-q-btn:hover{background:rgba(160,200,255,.16);}'
      + '#zf-fs-qlist .zf-q-btn.zf-q-del:hover{background:rgba(255,120,120,.16);border-color:rgba(255,120,120,.45);}'
      + '#zf-fs-qlist .zf-q-txt{font-size:11px;color:var(--text-1,#dfe8ff);margin-top:3px;word-break:break-word;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;}'
      /* 卡片入队/移除动画 */
      + '#zf-fs-qlist .zf-q-card{animation:zfQCardIn .2s ease-out;}'
      + '@keyframes zfQCardIn{from{opacity:0;transform:translateX(14px);}to{opacity:1;transform:none;}}'
      /* 改投成功闪光反馈 */
      + '#zf-fs-qlist .zf-q-flash{animation:zfQFlash .7s ease-out;}'
      + '@keyframes zfQFlash{0%{box-shadow:0 0 0 0 rgba(120,255,180,.7);}100%{box-shadow:0 0 0 12px rgba(120,255,180,0);}}'
      + '</style>';
    var FS_KIND = { progress: '进度', review: '审核', question: '提问', error: '错误' };
    var _fsSeen = {}; // 去重 key → 1
    var _fsNewCnt = 0; /* 【v15】不在底部时累计的新消息条数（提示球用），回底/切组即清零 */
    /* 【v41 回底按钮显隐】atBottom 判定阈值 30px 与对话框 .scroll-bottom-btn 一致；
       折叠/胶囊态 body 为 0 尺寸 → 自动判"在底" → 按钮隐藏 */
    function _fsUpdateGobot() {
      var el2 = document.getElementById('zf-feedstream');
      if (!el2) return;
      var g = el2.querySelector('.zf-fs-gobot');
      var b = el2.querySelector('.zf-fs-body');
      if (!g || !b) return;
      var atB = b.scrollTop + b.clientHeight >= b.scrollHeight - 30;
      g.style.display = atB ? 'none' : 'flex';
    }
    function _fsSeenReset() { for (var k in _fsSeen) { if (Object.prototype.hasOwnProperty.call(_fsSeen, k)) delete _fsSeen[k]; } } /* 【v9】切组清去重缓存，防历史条目被当作已见 */
    /* 【v17 charlie 2026-11-28 全部组聚合观察·回应用户「看不到所有组对话流」】 */
    function _fsEnterAll() {
      _fsAllMode = true;
      try { sessionStorage.setItem('zfFsAll', '1'); } catch (eA) {}
      var _b = document.querySelector('#zf-feedstream .zf-fs-body');
      if (_b) _b.innerHTML = '';
      try { _fsSeenReset(); } catch (eS) {}
      try { for (var k in window) { if (k.indexOf('_zfFsWater_') === 0) window[k] = 0; } } catch (eW) {} /* 清各组水位：下一 tick 全量重拉混合历史 */
      try { _fsNewCnt = 0; } catch (eN) {}
      var _pp = document.querySelector('#zf-feedstream .zf-fs-newpill');
      if (_pp) _pp.style.display = 'none';
    }
    function _fsExitAll() { _fsAllMode = false; try { sessionStorage.setItem('zfFsAll', '0'); } catch (eA) {} }
    var _fsReadTs = {}; /* 【v15 charlie】team→上次实看时间(秒)：非当前组 latest_act 晚于它 → tab 亮蓝点=有未读 */
    /* 【v16 charlie 2026-11-28 消点精细化·alpha 评审建议落地】升水位(=消未读点)必须满足「面板展开、
       对话流 body 可见」——折叠时 feed 照常拉取渲染但不升水位，未读蓝点保留提醒用户展开；
       点 tab 只切组不消点，展开后下一 tick feed 成功才统一消。 */
    function fsTouchRead(t) {
      try {
        var _b = document.querySelector('#zf-feedstream .zf-fs-body');
        if (_b && _b.style.display !== 'none') _fsReadTs[t] = Date.now() / 1000;
      } catch (eTr) {}
    }
    var _fsAct = { total: 0, lastAny: 0, last: {} }; // 活跃度：累计往来 + 全组/各成员最近往来时间戳
    /* 【v31 只看实存组·用户令 2026-11-29「组只需要看到场景中已有看到的组即可」】
       过滤：只保留「至少一个成员窗还活着（在画布上）」的组——历史已完结组/测试组/窗全关的组不再出现在 tab 与聚合流，
       重启后不再涌入旧组历史往来。全部窗关=面板显示空态引导。 */
    function _fsLiveGroups(groups) {
      return (groups || []).filter(function (gg) {
        var ms = gg.members || {};
        for (var cn in ms) {
          if (Object.prototype.hasOwnProperty.call(ms, cn) && ms[cn].chat_id && _fsChatAlive(ms[cn].chat_id)) return true;
        }
        return false;
      });
    }
      /* 【v40 双击定位·用户令 2026-12-01 bravo】双击对话流某条消息 → 摄像机直接定位到该成员对话窗。
         成员名→chat_id 映射：fsTick 两个分支（单组/聚合）都拉 /groups，组档案 members[cn].chat_id 就是
         该协作师承载对话窗 id；每次 tick 刷新 _fsWhoChatMap（team→{codename→chat_id}），双击时查表。
         定位走画布正统 API App.setCamera({target:'chat:ID'})（app-canvas.js，带 0.4s 缓动居中+100%缩放）。
         事件委托绑一次（fsEnsure 幂等），查不到窗（窗亡/未绑定）→ toast 人话提示不炸。 */
      var _fsWhoChatMap = {}; /* team_id → { codename → chat_id } */
      function _fsWhoRefresh(gGroups) {
        try {
          (gGroups || []).forEach(function (gg) {
            var _m = _fsWhoChatMap[gg.team_id] || (_fsWhoChatMap[gg.team_id] = {});
            var ms = gg.members || {};
            for (var cn in ms) {
              if (Object.prototype.hasOwnProperty.call(ms, cn) && ms[cn] && ms[cn].chat_id) _m[cn] = ms[cn].chat_id;
            }
          });
        } catch (eM) {}
      }
      function _fsWhoJump(codename, teamId) {
        try {
          var cid = null;
          if (teamId && _fsWhoChatMap[teamId]) cid = _fsWhoChatMap[teamId][codename];
          if (!cid) { /* 单组模式兜底：直接用当前组成员表 */
            var mm = (_fsFsCurMembers || {})[codename];
            if (mm && mm.chat_id) cid = mm.chat_id;
          }
          if (!cid) { try { toast('未找到「' + codename + '」的对话窗（可能已停止或窗已关）'); } catch (eT1) {} return; }
          if (typeof App !== 'undefined' && App.setCamera) {
            var r = App.setCamera({ target: 'chat:' + cid, animate: true });
            if (!r || r.success === false) { try { toast('定位失败：' + ((r && r.message) || '未知')); } catch (eT2) {} }
          } else { try { toast('画布定位不可用'); } catch (eT3) {} }
        } catch (eJ) {}
      }
      function fsEnsure() {
      var el = document.getElementById('zf-feedstream');
      if (el) return el;
      /* 【v39 尺寸跨浏览器持久化·用户令 2026-12-01】localStorage 只在单一浏览器+单一 origin 生效
         （localhost:8630 与 127.0.0.1:8630 是两个隔离存储池），重启浏览器/换地址打开即"宽高丢失"。
         修法：尺寸/位置在写 localStorage 的同时镜像写 UserSettings（服务端持久化，跨浏览器跨地址）；
         恢复时优先读服务端记忆，读不到再回退 localStorage。读写均防御式（UserSettings 未加载时不炸）。 */
      function _fsUsSet(k, v) { try { if (window.UserSettings && typeof UserSettings.set === 'function') UserSettings.set(k, v); } catch (eU) {} }
      function _fsUsGet(k) {
        try {
          if (window.UserSettings && typeof UserSettings.get === 'function') {
            var v = UserSettings.get(k, null);
            if (v && typeof v === 'string') { try { v = JSON.parse(v); } catch (eP) { return null; } }
            if (v && typeof v === 'object') return v;
          }
        } catch (eU2) {}
        return null;
      }
      /* 【v48 面板字号缩放·用户令 2026-12-02 alpha「协作对话框文字比普通对话小一号+Ctrl+/-调整」】
         鼠标悬停面板区域内按 Ctrl+加号/等号 放大、Ctrl+减号 缩小、Ctrl+0 还原（0.7~2.0 步进0.1），
         档位存 localStorage 独立 key zf-fs-font-zoom（与对话框 chatbox 缩放互不干扰）；
         捕获阶段监听、仅当指针悬停在 #zf-feedstream 可见区域内才接管（preventDefault 阻止浏览器整页缩放），离开区域恢复浏览器默认缩放行为。 */
      (function () {
        var _sk = 'zf-fs-font-zoom', _min = 0.7, _max = 2.0, _stp = 0.1;
        function _load() { var v = parseFloat(localStorage.getItem(_sk)); return isNaN(v) ? 1 : Math.min(_max, Math.max(_min, v)); }
        function _save(s) { try { localStorage.setItem(_sk, String(s)); } catch (e) {} }
        function _apply(s) { var p = document.getElementById('zf-feedstream'); if (p) p.style.setProperty('--zf-fs-font-scale', s); }
        document.addEventListener('keydown', function (e) {
          if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
          var k = e.key;
          var isP = (k === '+' || k === '=' || e.code === 'NumpadAdd' || e.code === 'Equal');
          var isM = (k === '-' || e.code === 'NumpadSubtract');
          var isR = (k === '0' || e.code === 'Numpad0');
          if (!isP && !isM && !isR) return;
          var p = document.getElementById('zf-feedstream');
          if (!p || !(p.offsetWidth > 0) || !p.matches(':hover')) return; /* 仅面板悬停且可见时接管 */
          e.preventDefault(); e.stopPropagation();
          var s = _load();
          if (isP) s = Math.min(_max, Math.round((s + _stp) * 10) / 10);
          else if (isM) s = Math.max(_min, Math.round((s - _stp) * 10) / 10);
          else s = 1;
          _save(s); _apply(s);
          if (typeof window.zfToast === 'function') { try { window.zfToast('协作面板字体 ' + Math.round(s * 100) + '%' + (s === 1 ? '（已还原）' : '')); } catch (eT) {} }
        }, true);
        var _t = setInterval(function () { var p = document.getElementById('zf-feedstream'); if (p) { _apply(_load()); clearInterval(_t); } }, 800); /* 面板就绪即恢复档位 */
        setTimeout(function () { clearInterval(_t); }, 30000);
      })();
      el = document.createElement('div');
      el.id = 'zf-feedstream';
      el.innerHTML = CSS
        + '<div class="zf-fs-head" title="点击折叠/展开 · 按住标题栏拖动"><span class="zf-fs-title">📡 协作对话流</span><div class="zf-fs-tabs" title="全部活组：点击切换观察对象（默认组队方式，重启后组档案持久化不丢）"></div><div class="zf-fs-strip" title="成员状态：呼吸=在场 · 脉冲=30秒内说过话 · 绿=done · 灰=退场"><span class="zf-fs-mems"></span></div><div class="zf-fs-act" title="活跃指示：绿条=全组近3分钟内有往来（呼吸闪烁）；小圆点=当前活窗成员（2分钟内说过话亮起）；右侧数字=本组累计往来条数"><span class="zf-fs-breathe"></span>' + '<span class="zf-fs-cnt"></span></div><span class="zf-fs-hbtns" style="margin-left:auto;display:flex;gap:4px;align-items:center;"><span class="zf-fs-pinbtn" style="cursor:pointer;font-size:12px;padding:1px 7px;border-radius:8px;background:var(--accent-soft,rgba(160,200,255,.14));border:1px solid var(--zf-fs-line,rgba(160,200,255,.4));white-space:nowrap;" title="隐藏/显示顶部钉区横栏（📌 黑板钉区公告，状态记忆）">📌</span><span class="zf-fs-minbtn" style="cursor:pointer;font-size:12px;padding:1px 7px;border-radius:8px;background:var(--accent-soft,rgba(160,200,255,.14));border:1px solid var(--zf-fs-line,rgba(160,200,255,.4));white-space:nowrap;" title="最小化为胶囊（只留标题行，状态记忆）">─</span></span></div>' /* 【v44.5 一排化·用户令 2026-12-01「顶部几个信息太占地方，能否只显示一排」alpha】原 4 排（标题/组tab/成员圈/活跃行）压成 1 排：tabs/strip/act 三个 div 从 head 兄弟挪进 head 内部 + CSS display:contents 让其子元素（组胶囊/成员圈/活跃点/往来数）直接成为标题行 flex 成员；「活跃」文字标签删（说明在 hover title）；类名与填充逻辑（querySelector+innerHTML）零改动，最小化/折叠/多组切换全兼容 */
        + '<div class="zf-fs-board" title="📋 任务看板：批量派活→成员自动挨个领→3票封顶审核打✓（collab: task_add/claim/report/review）"></div>'
      + '<div class="zf-fs-pins" title="📌 黑板钉区：组内当前最关键状态（防撞车声明/谁在改哪个文件/组级结论）；AI 用 collab(action=note,pin=true) 钉、collab(action=unpin,nid=..) 挪"></div>'
      + '<button class="zf-fs-older" type="button">⬆ 加载更早</button>'
      + '<div class="zf-fs-body"></div>'
      + '<div class="zf-fs-newpill" title="有新消息时点击回到底部">↓ 新消息</div>'
      + '<div class="zf-fs-gobot" title="滚动到底部（非底部时显示，与对话框一致）">▼</div>'
      /* 【v43 中控输入条 2026-12-01 bravo】用户直接向全组发消息：POST /api/plugin/collab/user_say
         （后端 alpha v43 已备：user_log 落盘重启不丢+看板建卡 seq 序号+全组耳流广播；贴图/@图片N 二期）
         内联样式不动 CSS 常量，减少与并行改动碰撞；显隐由 fsTick 跟随态同步驱动 */
      /* 【v43.6 对话框化·用户令 2026-12-01「输入面板采用对话框/快速输入对话框那种方式，三排，加号和发送被包裹到内部的感觉，然后全部图标的，发送按钮做成茶壶和普通对话框一样」】
         外壳=一个圆角对话框容器（类普通聊天输入框观感），内部三排：
         排1=工具排（📜历史 🖼贴图 🎤语音 图标钮，无文字）
         排2=多行输入框（纯 textarea，无内嵌按钮）
         排3=动作排（🏭项目 ▾组 选择器 + 🫖茶壶发送钮，包裹在容器右下内侧=「加号和发送被包裹到内部」）
         显隐/禁用仍由 fsTick 驱动 .zf-fs-cmdbar（类名不变，零侵入） */
      + '<div class="zf-fs-cmdbar" style="display:none;flex-direction:column;align-items:stretch;gap:0;padding:8px 10px 10px;flex:0 0 auto;">'
      + '<div class="zf-fs-cmdbubble" style="display:flex;flex-direction:column;border-radius:14px;background:var(--zf-fs-item,rgba(30,36,58,.75));box-shadow:var(--zf-fs-shadow,0 2px 10px rgba(0,0,0,.35));overflow:hidden;">'
      /* 【v44 极简输入条·用户令 2026-12-01 bravo「上面几个图标应该在底部，去掉入队代发图标」】
         排1 工具排整排移除：📜历史/🖼贴图/🎤语音 三图标下移到底部动作排；📥入队待发/队列徽标
         功能随图标一并去除（绑定代码因 HTML 元素不存在而全部空守卫 no-op，零侵入不强删） */
      /* 排2 输入框：纯 textarea 占满 */
      + '<textarea class="zf-fs-cmdin" rows="1" placeholder="向全组发消息…（Enter 发送 · Shift+Enter 换行）" style="flex:1;resize:none;min-height:40px;max-height:120px;padding:6px 10px;border:none;border-radius:0;background:transparent;color:var(--text-1,#dfe8ff);font-size:12px;font-family:inherit;line-height:1.5;outline:none;box-sizing:border-box;"></textarea>'
      /* 排3 底部动作排：🎤语音 📜历史（左）｜🖼贴图（右）｜神灯发送（最右，类主对话框 .send-btn）
         【v44 极简输入条】图标全部下移至此排；排队消息功能已去除（用户令「去掉入队代发图标」） */
      + '<div class="zf-fs-cmdact" style="display:flex;flex-direction:row;align-items:center;gap:6px;padding:4px 8px 7px;">'
      + '<button class="zf-fs-cmdmic zf-fs-icobtn" title="语音输入（浏览器语音识别，再说一遍即停）">🎤</button>'
      + '<span class="zf-fs-micstat" style="display:none;font-size:10px;color:#ffd9a0;white-space:nowrap;">● 语音识别中…</span>'
      + '<button class="zf-fs-cmdhis zf-fs-icobtn" title="历史消息（翻页查看更早的用户消息，落盘重启不丢）">📜</button>'
      + '<span style="flex:1;min-width:0;"></span>'
      + '<button class="zf-fs-cmdpic zf-fs-icobtn" title="添加图片（也可直接 Ctrl+V 粘贴截图）">🖼️</button>'
      + '<button class="zf-fs-cmdgo send-btn" title="发送（Enter 也可）" style="flex:0 0 auto;cursor:pointer;border:none;border-radius:10px;background:transparent;width:30px;height:28px;display:flex;align-items:center;justify-content:center;padding:0;"><span class="send-icon"></span><span class="stop-icon"></span></button>'
      + '</div>'
      + '</div>'
      + '</div>'
      + '<div class="zf-fs-rs"></div>'
      /* 【v28 四向手柄】下/左/右三条边，data-rz 标方向：e=右边调宽 / w=左边调宽(左沿跟手) / s=下边调高 */
      + '<div class="zf-fs-rz-e" data-rz="e"></div>'
      + '<div class="zf-fs-rz-w" data-rz="w"></div>'
      + '<div class="zf-fs-rz-s" data-rz="s"></div>';
      /* 【v40 双击定位·用户令 2026-12-01 bravo】事件委托：双击消息条 → 找到该成员对话窗 → App.setCamera 居中。
         委托绑在 body 上（fsEnsure 幂等只建一次面板）；条目 data-cn/data-grp 在 fsRender 写入。 */
      var _fsBody = el.querySelector('.zf-fs-body');
      if (_fsBody && !_fsBody._fsDblBound) {
        _fsBody._fsDblBound = true;
        _fsBody.addEventListener('dblclick', function (ev) {
          var it = ev.target && ev.target.closest ? ev.target.closest('.zf-fs-item') : null;
          if (!it) return;
          var cn = it.getAttribute('data-cn');
          if (!cn) { try { toast('这条消息没有发起成员，无法定位'); } catch (eT0) {} return; }
          var grp = it.getAttribute('data-grp');
          /* 聚合模式：条目带「组N」徽章 → 按 tab 顺序解析出 team_id 再查该组成员。
             注意 tab 首位是「全部」(__all__)，必须跳过它按「组tab」计数（v40.1 修复 off-by-one） */
          var teamId = _fsCurTeam || null;
          if (grp && /^组\d+$/.test(grp)) {
            var tabs = document.querySelectorAll('#zf-feedstream .zf-fs-tab[data-team]');
            var idx = parseInt(grp.slice(1), 10) - 1;
            var pos = -1;
            for (var ti = 0; ti < tabs.length; ti++) {
              var tid = tabs[ti].getAttribute('data-team');
              if (!tid || tid === '__all__') continue;
              pos++;
              if (pos === idx) { teamId = tid; break; }
            }
          }
          _fsWhoJump(cn, teamId);
        });
        /* 单击半透明预览定位（不打断阅读）：hover 已有 cursor:zoom-in */
        _fsBody.addEventListener('click', function (ev) {
          /* 只拦截纯文本区单击不算（避免选择文本冲突）——单击不动作，双击为主入口 */
        });
      }
      /* 【v43 中控输入条绑定 2026-12-01 bravo】Enter 发送 / Shift+Enter 换行；聚合「全部」态/无组不发送（先选具体组）。
         发送链路：本地占位条即时回显 → POST user_say → 成功自删占位并立即 fsTick（真消息由 feed 水位拉回，
         _fsSeen 键去重保证不双条）→ 失败恢复输入框原文并标 ❌ 原因（用户不必重打字） */
      var _cm = el.querySelector('.zf-fs-cmdbar');
      if (_cm && !_cm._bound) {
        _cm._bound = true;
        var _in = _cm.querySelector('.zf-fs-cmdin');
        var _go = _cm.querySelector('.zf-fs-cmdgo');
        var _pic = _cm.querySelector('.zf-fs-cmdpic');
        /* 【v43.5 alpha·需求3】📜 历史消息入口：打开 user_log_page 翻页层（落盘重启不丢） */
        var _his = _cm.querySelector('.zf-fs-cmdhis');
        if (_his) _his.onclick = function () { try { _fsUlogOpen(); } catch (eH2) {} };
        /* 【v43.6 语音输入·用户令「支持语音输入」】Web Speech API：🎤 点击开录（红圈脉冲），再说一遍/点一下即停；
           识别结果追加进输入框（自动整句拼接，不带标点由浏览器定）；不支持的环境按钮灰态+toast。 */
        var _mic = _cm.querySelector('.zf-fs-cmdmic');
        var _micStat = _cm.querySelector('.zf-fs-micstat');
        if (_mic) {
          var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
          if (!SR) {
            _mic.disabled = true;
            _mic.title = '语音输入不可用：当前浏览器不支持 Web Speech API（建议 Edge/Chrome）';
            _mic.addEventListener('click', function () { toast('当前浏览器不支持语音识别（建议 Edge/Chrome）'); });
          } else {
            var _rec = null, _recOn = false;
            var _micStop = function () {
              _recOn = false;
              try { if (_rec) _rec.stop(); } catch (eSp) {}
              _mic.classList.remove('zf-fs-rec');
              if (_micStat) _micStat.style.display = 'none';
            };
            _mic.addEventListener('click', function () {
              if (_recOn) { _micStop(); return; }
              try {
                _rec = new SR();
                _rec.lang = 'zh-CN';
                _rec.continuous = true;
                _rec.interimResults = true;
                var _base = ''; /* 本轮 start 时的输入框快照：interim 拼接基准 */
                _rec.onstart = function () {
                  _base = (_in.value || '');
                  _recOn = true;
                  _mic.classList.add('zf-fs-rec');
                  if (_micStat) { _micStat.style.display = 'inline'; }
                };
                _rec.onresult = function (ev) {
                  /* 【v43.6.1 边界防线】录音中若消息被发送走（输入框被清空），重置拼接基准，防旧文本复活 */
                  if (_in.value === '') { _base = ''; }
                  var fin = '', tmp = '';
                  for (var i = ev.resultIndex; i < ev.results.length; i++) {
                    var rr = ev.results[i];
                    if (rr.isFinal) fin += rr[0].transcript;
                    else tmp += rr[0].transcript;
                  }
                  _in.value = _base + fin + tmp;
                  _in.dispatchEvent(new Event('input')); /* 触发自增高 */
                };
                _rec.onerror = function (ev) {
                  if (ev && ev.error === 'not-allowed') { toast('麦克风权限被拒：请在浏览器地址栏允许麦克风'); _micStop(); return; }
                  if (ev && ev.error === 'no-speech') { return; } /* 静默超时不打断会话 */
                };
                _rec.onend = function () {
                  /* continuous 会话被浏览器截断时若用户仍想要录音→自动续开（点按钮才算手动停） */
                  if (_recOn) { try { _rec.start(); } catch (eRs) { _micStop(); } }
                  else { _mic.classList.remove('zf-fs-rec'); if (_micStat) _micStat.style.display = 'none'; }
                };
                _rec.start();
              } catch (eS2) { toast('语音识别启动失败：' + eS2.message); }
            });
          }
        }
        var _file = document.createElement('input');
        _file.type = 'file'; _file.accept = 'image/*'; _file.multiple = true; _file.style.display = 'none';
        _cm.appendChild(_file);
        var _fsPics = []; /* 【v43.2 件② bravo】待发贴图 dataURL 队列（≤4 张 × ≤600KB 压缩） */
        /* [v43.2 item2 bravo] pic add: decode -> canvas compress -> b64 push -> chips */
        function _fsPicsAdd(name, dataUrl) {
          if (_fsPics.length >= 4) { toast('最多 4 张图'); return; }
          if (!dataUrl) { toast('图片读取失败'); return; }
          var img = new Image();
          img.onload = function () {
            var w = img.naturalWidth || 800, h = img.naturalHeight || 800;
            var sc = Math.min(1, 1280 / Math.max(w, h));
            var cv = document.createElement('canvas');
            cv.width = Math.round(w * sc); cv.height = Math.round(h * sc);
            try { cv.getContext('2d').drawImage(img, 0, 0, cv.width, cv.height); } catch (eD) { return; }
            var out = dataUrl;
            try { out = cv.toDataURL('image/jpeg', 0.82); } catch (eJ) {}
            var b64 = String(out).split(',')[1] || '';
            if (!b64) { toast('图片编码失败'); return; }
            _fsPics.push({ name: name || ('图片' + (_fsPics.length + 1)), b64: b64 });
            _fsPicsChips();
          };
          img.onerror = function () { toast('图片解码失败'); };
          img.src = dataUrl;
        }
        function _fsPicsChips() {
          var bar = _cm.querySelector('.zf-fs-chips');
          if (!bar) {
            bar = document.createElement('div');
            bar.className = 'zf-fs-chips';
            bar.style.cssText = 'display:none;flex-wrap:wrap;gap:4px;padding:2px 10px 0;font-size:10px;';
            /* 【v43.6 对话框化】chips 插在气泡内动作排（排3）之前——贴图待发标记包裹在对话框内部 */
            _cm.insertBefore(bar, _cm.querySelector('.zf-fs-cmdact'));
          }
          bar.style.display = _fsPics.length ? 'flex' : 'none';
          bar.innerHTML = _fsPics.map(function (p, ix) {
            var nm = String(p.name || '').replace(/[<>&"]/g, '');
            return '<span style="border:1px solid rgba(255,210,90,.45);border-radius:6px;padding:1px 5px;color:#ffe9b0;background:rgba(255,210,90,.14);" title="' + nm + '">🖼 @图片' + (ix + 1) + '</span>';
          }).join('');
        }
        function _fsPicsChipsClear() { _fsPics.length = 0; _fsPicsChips(); }
        _pic.addEventListener('click', function () { _file.value = ''; _file.click(); });
        _file.addEventListener('change', function () {
          var fs = Array.prototype.slice.call(_file.files || []).slice(0, 4);
          fs.forEach(function (f) {
            var rd = new FileReader();
            rd.onload = function () { _fsPicsAdd(f.name, String(rd.result || '')); };
            rd.readAsDataURL(f);
          });
        });
        _in.addEventListener('paste', function (ev) {
          var items = (ev.clipboardData && ev.clipboardData.items) || [];
          for (var i = 0; i < items.length; i++) {
            var it = items[i];
            if (it && it.type && String(it.type).indexOf('image') === 0) {
              var gf = it.getAsFile();
              if (!gf) continue;
              ev.preventDefault();
              (function (gf2) {
                var rd = new FileReader();
                rd.onload = function () { _fsPicsAdd(gf2.name || '粘贴图片', String(rd.result || '')); };
                rd.readAsDataURL(gf2);
              })(gf);
            }
          }
        });
        /* [v43.2 item3 bravo] selbar fill: groups fetch on focus (5s throttle); pick -> _fsCurTeam same as tab click
           【v43.6 对话框化】选择器已实做进动作排（排3）：项目筛选→组二级联动；空态给占位选项；选中即记忆+拉流 */
        var _selLast = 0;
        var _fsSendNow = function () {
          var txt = (_in.value || '').trim();
          if (!txt) return;
          /* 【v43.7】队列为空且非发送意图时轻提示可入队（不打断：仅 title 提示，不强拦） */
          var team = null;
          /* 【v43.1 修复 2026-12-01 bravo】正在浏览的组 tab 最优先——原版 _fsCurTeam 排在回退链最后，
             localStorage.zf_collab_last_team 残留上次组 id 时，用户看着「组2」的流却把消息发进旧组。
             '__all__'（聚合「全部」态）不算具体组，走下方拦截提示。 */
          if (_fsCurTeam && _fsCurTeam !== '__all__') { team = _fsCurTeam; }
          if (!team) { try { var _bx = (window.App && App.chatBoxes) || []; for (var i = 0; i < _bx.length; i++) { var c = _bx[i]; if (c && c._collabTeam && c.el && c.el.isConnected) { team = c._collabTeam; break; } } } catch (eT) {} }
          if (!team) { try { team = sessionStorage.getItem('zfFsTeam'); } catch (eS) {} }
          if (!team) { try { team = localStorage.getItem('zf_collab_last_team'); } catch (eL) {} }
          if (_fsAllMode || !team) { toast('请先选择具体组（聚合「全部」态不支持发送）'); return; }
          /* 【v43.4 二期件④「高危词升级拍板」alpha·用户令 2026-12-01】消息命中高危词不直接广播：
             先弹确认框人工拍板——确认才发、取消回输入框（原文保留可改）。
             词表覆盖：破坏性操作/资金/密钥泄露/安全攻击 四类；纯提示不拦截内容本身。 */
          var _RISK = /(删除|清空|重置|销毁|抹掉|格式化|rm\s*-rf|format\s+c|drop\s+(table|database)|解散|退场|关机|重启服务器|支付|转账|打款|汇款|退款|密码|密钥|口令|token|secret|api[_-]?key|私钥|漏洞|攻击|入侵|越狱|爆破|钓鱼)/i;
          if (_RISK.test(txt)) {
            var _hit = (txt.match(_RISK) || [''])[0];
            var _okSend = window.confirm('⚠️ 高危内容拍板\n\n消息包含敏感词「' + _hit + '」。\n发送后将广播给全组组员并永久写入协作档案。\n\n【确定】确认发送    【取消】返回输入框修改');
            if (!_okSend) { try { _in.focus(); } catch (eF7) {} return; } /* 不清输入，原文保留 */
          }
          _in.value = ''; _in.style.height = 'auto';
          var bodyE = el.querySelector('.zf-fs-body');
          var ph = null;
          if (bodyE) {
            ph = document.createElement('div');
            ph.className = 'zf-fs-item msg user k-say'; /* 【v44.2】用户发送占位条同款普通对话用户气泡样式 */
            ph.setAttribute('data-cn', '_user');
            ph.style.setProperty('--hue', 60);
            ph.innerHTML = '<div class="zf-fs-meta"><span class="zf-fs-who"></span><span class="zf-fs-k"></span><span class="zf-fs-to"></span><span class="zf-fs-time"></span></div><div class="zf-fs-txt"></div>';
            ph.querySelector('.zf-fs-who').textContent = '👤 用户';
            ph.querySelector('.zf-fs-k').textContent = '⏳ 发送中';
            ph.querySelector('.zf-fs-to').textContent = '→ 全组';
            ph.querySelector('.zf-fs-time').textContent = fsFmtTs(Date.now() / 1000);
            ph.querySelector('.zf-fs-txt').textContent = txt;
            bodyE.appendChild(ph);
            bodyE.scrollTop = bodyE.scrollHeight;
            try { _fsUpdateGobot(); } catch (eGb0) {}
          }
          fetch('/api/plugin/collab/user_say', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ team_id: team, text: txt.slice(0, 2000), images: (function () { var p = _fsPics.splice(0); try { _fsPicsChipsClear(); } catch (eCc) {} return p; })() })
          }).then(function (r) { return r.json(); })
            .then(function (j) {
              if (j && j.ok) {
                if (ph && ph.parentNode) ph.parentNode.removeChild(ph);
                try { fsTick(); } catch (eTk) {} /* 立即拉取：feed 回流真消息（_user 口吻），不留占位残影 */
              } else {
                _in.value = txt;
                /* 【v43.1】占位条可能已被周期 fsRender 重建清掉（ detachment）→ 无 parentNode 时降级 toast，失败必达用户 */
                if (ph && ph.parentNode) { ph.querySelector('.zf-fs-k').textContent = '❌ ' + ((j && j.error) || '发送失败'); }
                else toast('发送失败：' + ((j && j.error) || '未知'));
              }
            })
            .catch(function () {
              _in.value = txt;
              /* 【v43.1】同上：占位条已被周期渲染清掉时走 toast 兜底 */
              if (ph && ph.parentNode) { ph.querySelector('.zf-fs-k').textContent = '❌ 网络错误'; }
              else toast('发送失败：网络错误');
            });
        };
        if (_in) {
          _in.addEventListener('keydown', function (ev) {
            if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing && ev.keyCode !== 229) { ev.preventDefault(); _fsSendNow(); } /* 【v43.1】isComposing/kc229 挡中文输入法候选确认 Enter 误发半截拼音 */
          });
          _in.addEventListener('input', function () { this.style.height = 'auto'; this.style.height = Math.min(96, this.scrollHeight) + 'px'; });
        }
        if (_go) _go.addEventListener('click', _fsSendNow);
      }
      document.body.appendChild(el);
      /* 【v34·用户令 2026-11-30 bravo】组状态条集成进面板：面板就绪即刻把旧版右下角浮条
         （若已由 fx 轮询先创建）搬入活跃指示行之后、看板之前；与 ensureTeamBar 的惰性搬入
         双保险，两边任一先跑都收敛到同一终态。根因：旧浮条 fixed 悬浮会盖住无限图标 Dock */
      try {
        var tb = document.getElementById('zf-collab-teambar');
        if (tb && tb.parentElement !== el) {
          var bd = el.querySelector('.zf-fs-board');
          tb.style.cssText = 'display:none;flex-direction:column;gap:5px;padding:0 10px;pointer-events:none;font-family:inherit;';
          el.insertBefore(tb, bd);
        }
      } catch (eTb) {}
      /* 【v14 面板可拖拽·用户令 2026-11-28 charlie】按住标题栏拖动面板；位移>5px 判定拖动，松手不误触折叠
         【v18 松手即释放·用户反馈 2026-11-28 charlie】原实现 move/up 绑在 .zf-fs-head 上：拖出标题栏后
         head 收不到 pointermove/pointerup → _fsDrag 残留非 null，松手后面板仍「黏」在鼠标上跟随移动。
         修法：move/up 挂 window 全局收尾（鼠标移出面板/窗口都能正确结束）；up 时显式 releasePointerCapture
         并同步清 _fsDrag（同步置 null + 快照引用，后续 pointermove 再无残留误判）；另加 pointercancel/
         blur/Escape 三重兜底，任何异常中断路径都不会卡死拖拽状态。 */
      var _fsDrag = null;
      var _fsDragPid = null;
      var _fsDragEnd = function () {
        if (!_fsDrag) return;
        var st = _fsDrag;
        _fsDrag = null;
        if (_fsDragPid !== null) { try { el.releasePointerCapture(_fsDragPid); } catch (eR1) {} _fsDragPid = null; }
        if (st.moved) {
          var _posSave = { left: parseInt(el.style.left, 10) || 0, top: parseInt(el.style.top, 10) || 0 };
          try { localStorage.setItem('zf_fs_pos', JSON.stringify(_posSave)); } catch (eSv) {}
          _fsUsSet('zf_fs_pos', _posSave); /* 【v39】镜像写服务端，跨浏览器记忆 */
        }
      };
      el.querySelector('.zf-fs-head').addEventListener('pointerdown', function (ev) {
        if (ev.button !== 0) return;
        /* 【v32修复·最小化失灵】点 ─/▣ 钮不当作拖拽起点：否则 setPointerCapture 会把后续 click 重定向到面板根，按钮收不到 click */
        if (ev.target && ev.target.closest && ev.target.closest('.zf-fs-minbtn')) return;
        /* 【v44.5修复·2026-12-06 用户报「点全部/组 tab 点不动」】v44.5 把组 tabs 一排化挪进标题栏后，
           tab 落在 head 的 pointerdown 拖拽起点区内：head 对面板根 setPointerCapture 会把后续
           pointer 事件重定向到面板根，tab 的 click 永远不派发（Playwright 真实点击序列实测复现：
           只有 pointerdown、无 click）。修法对齐 v32 同款：tab 区不当拖拽起点、不设 capture。 */
        if (ev.target && ev.target.closest && ev.target.closest('.zf-fs-tab')) return;
        _fsDrag = { sx: ev.clientX, sy: ev.clientY, moved: false };
        _fsDragPid = ev.pointerId;
        try { el.setPointerCapture(ev.pointerId); } catch (eP) {}
        /* 不 preventDefault：Chrome 下会抑制兼容鼠标事件导致 click 折叠失效；防选中已由 user-select:none 承担 */
      });
      window.addEventListener('pointermove', function (ev) {
        if (!_fsDrag) return;
        var dx = ev.clientX - _fsDrag.sx, dy = ev.clientY - _fsDrag.sy;
        if (!(_fsDrag.moved || Math.abs(dx) > 5 || Math.abs(dy) > 5)) return;
        _fsDrag.moved = true;
        var r = el.getBoundingClientRect();
        var nl = Math.max(8, Math.min(window.innerWidth - r.width - 8, r.left + dx));
        var nt = Math.max(8, Math.min(window.innerHeight - 60, r.top + dy));
        el.style.left = nl + 'px'; el.style.top = nt + 'px'; el.style.right = 'auto';
        _fsDrag.sx = ev.clientX; _fsDrag.sy = ev.clientY;
      });
      window.addEventListener('pointerup', function () { _fsDragEnd(); });
      window.addEventListener('pointercancel', function () { _fsDragEnd(); });
      window.addEventListener('blur', function () { _fsDragEnd(); });
      el.addEventListener('keydown', function (ev) { if (ev.key === 'Escape') _fsDragEnd(); });
      /* 【v20 可调大小·用户令 2026-11-28 charlie】右下角手柄拖拽调宽高：width 260~min(90vw,720px)、height 180~min(92vh,900px)（v25 同步实设 height，纯 max-height 内容不足时面板不跟手），
         尺寸记忆 zf_fs_size 跨刷新恢复；复用 v18 全局收尾防黏鼠标；pointercancel/blur/Escape 三重兜底；
         手柄 pointerdown stopPropagation——拖尺寸绝不误触标题栏折叠/移动。 */
      /* 【v28 四向调大小·用户令 2026-11-29】在 v20 右下角(se)基础上新增：下边(s)=调高、右边(e)=调宽、
         左边(w)=调宽且左沿跟手（右边界恒定）；统一 data-rz 方向驱动；w 方向结束时连 left 一起记忆
         zf_fs_pos；min 态全部隐藏；复用 v18 全局收尾防黏鼠标；pointercancel/blur/Escape 三重兜底；
         手柄 pointerdown stopPropagation——拖尺寸绝不误触标题栏折叠/移动。 */
      var _fsRz = null;
      var _fsRzPid = null;
      var _fsRzEnd = function () {
        if (!_fsRz) return;   /* 【v25 修复】守卫必须先判空再清：原代码先置 null 导致未拖动时(如切窗 blur)也误存 0 值把记忆冲坏 */
        var _st2 = _fsRz;
        _fsRz = null;
        if (_fsRzPid !== null) { try { el.releasePointerCapture(_fsRzPid); } catch (eR2) {} _fsRzPid = null; }
        var _szSave = { w: parseInt(el.style.width, 10) || 0, h: parseInt(el.style.height, 10) || 0 };
        try { localStorage.setItem('zf_fs_size', JSON.stringify(_szSave)); } catch (eSv2) {} /* 【v25】存 height（实调值）替代 mh：恢复时同样设 height，重启后尺寸不再丢失 */
        _fsUsSet('zf_fs_size', _szSave); /* 【v39】镜像写服务端，跨浏览器记忆 */
        /* 【v33 全向记位】任一方向 resize 结束都把当前位置一并记忆（此前只有左沿 'w' 记位——只调过宽高没拖过位置的面板，重启后位置回落默认点，用户感知"位置没记住"） */
        var _posSave2 = { left: parseInt(el.style.left, 10) || 0, top: parseInt(el.style.top, 10) || 0 };
        try { localStorage.setItem('zf_fs_pos', JSON.stringify(_posSave2)); } catch (eSv3) {}
        _fsUsSet('zf_fs_pos', _posSave2); /* 【v39】镜像写服务端 */
      };
      function _fsRzBind(elm, dir) {
        if (!elm) return;
        elm.addEventListener('pointerdown', function (ev) {
          if (ev.button !== 0) return;
          ev.stopPropagation();
          var r = el.getBoundingClientRect();
          _fsRz = { sx: ev.clientX, sy: ev.clientY, w0: r.width, h0: r.height, l0: r.left, dir: dir };
          _fsRzPid = ev.pointerId;
          try { elm.setPointerCapture(ev.pointerId); } catch (eP2) {}
          /* 【v33 全向锚定】面板默认 right:14px 定位（left=auto）：只清 right 不设 left →
             e/s/se 方向一拖面板瞬移到文档流静态位置（重启后从未拖过位置的面板必现）。
             所有方向 resize 起手统一把 right 锚换成 left/top 锚，位置绝不跳。 */
          el.style.left = Math.round(r.left) + 'px';
          if (parseInt(el.style.top, 10) !== Math.round(r.top)) el.style.top = Math.round(r.top) + 'px';
          el.style.right = 'auto';
          ev.preventDefault();
        });
      }
      _fsRzBind(el.querySelector('.zf-fs-rs'), 'se');
      _fsRzBind(el.querySelector('.zf-fs-rz-e'), 'e');
      _fsRzBind(el.querySelector('.zf-fs-rz-w'), 'w');
      _fsRzBind(el.querySelector('.zf-fs-rz-s'), 's');
      window.addEventListener('pointermove', function (ev) {
        if (!_fsRz) return;
        var dx = ev.clientX - _fsRz.sx, dy = ev.clientY - _fsRz.sy;
        var d = _fsRz.dir || 'se';
        var vw = Math.round(window.innerWidth * 0.9), vh = Math.round(window.innerHeight * 0.92);
        var nw = _fsRz.w0, nh = _fsRz.h0;
        if (d === 'e' || d === 'se') nw = Math.max(260, Math.min(vw, _fsRz.w0 + dx));  /* 右缘/右下角：右拉变宽 */
        if (d === 'w') nw = Math.max(260, Math.min(vw, _fsRz.w0 - dx));                /* 左缘：左拉变宽（左沿跟手左移） */
        if (d === 's' || d === 'se') nh = Math.max(180, Math.min(vh, _fsRz.h0 + dy));  /* 下缘/右下角：下拉变高 */
        el.style.width = nw + 'px';
        el.style.height = nh + 'px';   /* 【v25 高度实调·用户反馈】只设 max-height 时内容不足面板不跟手（=用户感知"拉不动"），height 必须同步实设 */
        el.style.maxHeight = nh + 'px';
        if (d === 'w') { /* 【v28】左沿跟随：nl = 起点 + (原宽-新宽)，钳制后右边界恒定不漂 */
          el.style.left = Math.max(8, Math.round(_fsRz.l0 + (_fsRz.w0 - nw))) + 'px';
        }
      });
      window.addEventListener('pointerup', function () { _fsRzEnd(); });
      window.addEventListener('pointercancel', function () { _fsRzEnd(); });
      window.addEventListener('blur', function () { _fsRzEnd(); });
      el.addEventListener('keydown', function (ev) { if (ev.key === 'Escape') _fsRzEnd(); });

      el.querySelector('.zf-fs-head').addEventListener('click', function (ev) {
        if (_fsDrag && _fsDrag.moved) return; /* 拖动结束不算折叠点击 */
        /* 【v44.5修复·2026-12-06】点组 tabs（全部/组名）不当作折叠点击：tab 落在 head 内，
           click 会冒泡到本 handler 误把消息区折叠掉（表现为「点了全部，对话反而消失」。 */
        if (ev.target && ev.target.closest && ev.target.closest('.zf-fs-tab')) return;
        /* 【v26 胶囊还原·用户反馈 2026-11-29「最小化到胶囊点击不好使」】胶囊态点标题行=还原；
           此前还原只能点 ─/▣ 小钮，且折叠态(display:none 内联)与胶囊态视觉相同导致点 ─ 看不出变化 */
        if (el.classList.contains('zf-fs-min')) {
          el.classList.remove('zf-fs-min');
          var _mb1 = el.querySelector('.zf-fs-minbtn');
          if (_mb1) { _mb1.textContent = '─'; _mb1.title = '最小化为胶囊（只留标题行，状态记忆）'; }
          try { localStorage.setItem('zf_fs_min', '0'); } catch (eMr) {}
          var b1 = el.querySelector('.zf-fs-body');
          var bd1 = el.querySelector('.zf-fs-board');
          if (b1) b1.style.display = 'flex';
          if (bd1) bd1.style.display = 'flex';
          try { localStorage.setItem('zf_fs_folded', '0'); } catch (eFr) {}
          return;
        }
        var b = el.querySelector('.zf-fs-body');
        var bd = el.querySelector('.zf-fs-board');
        var vis = b.style.display !== 'none';
        b.style.display = vis ? 'none' : 'flex';
        if (bd) bd.style.display = vis ? 'none' : 'flex';
        /* 【v15 折叠记忆】折叠/展开状态跨刷新持久化 */
        try { localStorage.setItem('zf_fs_folded', vis ? '1' : '0'); } catch (eFd) {}
      });
      /* 【v21 流程体检·用户令 2026-11-28 charlie「对话留下的内容应该定期检查，不断优化合作流程；
          开发五天必须多保留数据」】🩺 按钮+徽章：点按钮/面板打开/每10分钟 → GET /flow?write=1
          （分析全部 transcript.md 全史档案 → 报告落 _flow_report.md 滚动留档）；点徽章看最新报告全文。 */
      var _fsFlowLayer = null;
      function _fsFlowShow(txt) {
        if (!_fsFlowLayer) {
          _fsFlowLayer = document.createElement('div');
          _fsFlowLayer.style.cssText = 'position:fixed;z-index:99999;top:60px;right:16px;width:560px;max-height:70vh;'
            + 'background:var(--zf-fs-pop,rgba(13,16,28,.96));border:1px solid var(--zf-fs-line,rgba(120,150,255,.4));border-radius:10px;'
            + 'box-shadow:0 8px 30px rgba(0,0,0,.5);display:none;flex-direction:column;overflow:hidden;';
          _fsFlowLayer.innerHTML = '<div style="display:flex;align-items:center;padding:8px 12px;font-size:12px;color:var(--text-2,#cfe0ff);font-weight:600;border-bottom:1px solid var(--zf-fs-divider,rgba(120,150,255,.25));">'
            + '🩺 协作流程健康报告（_flow_report.md 滚动留档）'
            + '<span style="margin-left:auto;cursor:pointer;opacity:.7;" data-x>✕</span></div>'
            + '<pre style="margin:0;padding:10px 14px;overflow:auto;font-size:11px;line-height:1.6;color:var(--text-1,#dfe8ff);white-space:pre-wrap;font-family:Consolas,monospace;" data-pre></pre>';
          document.body.appendChild(_fsFlowLayer);
          var _x = _fsFlowLayer.querySelector('[data-x]');
          if (_x) _x.addEventListener('click', function () { _fsFlowLayer.style.display = 'none'; });
        }
        _fsFlowLayer.querySelector('[data-pre]').textContent = txt || '';
        _fsFlowLayer.style.display = 'flex';
      }
      function _fsFlowRun(write) {
        fetch('/api/plugin/collab/flow' + (write ? '?write=1' : ''))
          .then(function (r) { return r.json(); })
          .then(function (j) {
            if (!j || !j.ok) return;
            var b2 = el.querySelector('.zf-fs-flowbadge');
            var rep = (j.stats && j.stats.reports) || [];
            var bad = 0;
            rep.forEach(function (r2) { bad += (r2.weaknesses || []).length; });
            if (b2) {
              b2.textContent = rep.length + '组' + (bad ? '·' + bad + '弱' : '·通顺');
              b2.parentElement.title = '流程体检：' + (j.stats ? j.stats.team_count : 0) + ' 组档案，'
                + (bad ? bad + ' 条薄弱环节，点按钮看全文' : '流程通顺，点按钮看全文');
            }
          }).catch(function () {});
      }
      var _fb2 = el.querySelector('.zf-fs-flowbtn');
      if (_fb2) _fb2.addEventListener('click', function (ev) {
        ev.stopPropagation();
        var stat = el.querySelector('.zf-fs-flowbadge');
        fetch('/api/plugin/collab/flow').then(function (r) { return r.json(); })
          .then(function (j) { if (j && j.ok) _fsFlowShow(j.report); });
        if (stat && stat.textContent.indexOf('弱') >= 0) return; /* 有弱项时不自动重跑 */
        setTimeout(function () { _fsFlowRun(true); }, 600); /* 看完落档一次 */
      });
      _fsFlowRun(true);   /* 面板创建=打开即体检（落档） */
      setInterval(function () { _fsFlowRun(true); }, 600000); /* 每10分钟定期体检 */
      /* 【v23 已完结组清理·课题池销案 2026-11-28 charlie】🧹 按钮：
         拉清单 → 勾选可清理组（all_done）→ 预演（dry_run=1 报告 removed/skipped）→
         confirm 二次确认 → 实删（dry_run=0）。transcript 档案永不删除（v8.1 历史可读）。 */
      var _gcLayer = null;
      function _gcShow(items) {
        if (!_gcLayer) {
          _gcLayer = document.createElement('div');
          _gcLayer.style.cssText = 'position:fixed;z-index:99999;top:60px;right:340px;width:480px;max-height:72vh;'
            + 'background:rgba(13,16,28,.97);border:1px solid rgba(255,170,90,.45);border-radius:10px;'
            + 'box-shadow:0 8px 30px rgba(0,0,0,.5);display:none;flex-direction:column;overflow:hidden;';
          _gcLayer.innerHTML = '<div style="display:flex;align-items:center;padding:8px 12px;font-size:12px;color:#ffd9ac;font-weight:600;border-bottom:1px solid rgba(255,170,90,.3);">'
            + '🧹 已完结组清理 <span style="opacity:.7;font-weight:400;margin-left:8px;">档案永不删，仅清注册表条目</span>'
            + '<span style="margin-left:auto;cursor:pointer;opacity:.7;" data-x>✕</span></div>'
            + '<div data-list style="margin:0;padding:10px 14px;overflow:auto;font-size:11px;line-height:1.7;color:#e8e2ff;"></div>'
            + '<div style="padding:8px 14px;border-top:1px solid rgba(255,170,90,.25);display:flex;gap:8px;align-items:center;">'
            + '<button data-run style="cursor:pointer;font-size:11px;padding:3px 12px;border-radius:8px;border:1px solid rgba(255,170,90,.5);background:rgba(255,170,90,.15);color:#ffd9ac;">① 预演所选</button>'
            + '<button data-del style="cursor:pointer;font-size:11px;padding:3px 12px;border-radius:8px;border:1px solid rgba(230,110,110,.55);background:rgba(230,110,110,.18);color:#ffb3b3;">② 实删所选</button>'
            + '<span data-stat style="font-size:11px;opacity:.75;"></span></div>';
          document.body.appendChild(_gcLayer);
          var _gx = _gcLayer.querySelector('[data-x]');
          if (_gx) _gx.addEventListener('click', function () { _gcLayer.style.display = 'none'; });
          _gcLayer.querySelector('[data-run]').addEventListener('click', function () { _gcExec(1); });
          _gcLayer.querySelector('[data-del]').addEventListener('click', function () { _gcExec(0); });
        }
        var lst = _gcLayer.querySelector('[data-list]');
        if (!items.length) {
          lst.innerHTML = '<span style="opacity:.7;">暂无任何协作组档案。</span>';
        } else {
          lst.innerHTML = items.map(function (it) {
            var can = !!it.all_done;
            var tstr = it.mtime ? new Date(it.mtime * 1000).toLocaleString() : '';
            return '<label style="display:block;padding:3px 4px;border-radius:6px;'
              + (can ? '' : 'opacity:.45;')
              + '" title="' + (can ? '可清理（全员 done）' : '保留中（有人未 done 或组在内存且活跃）') + '">'
              + '<input type="checkbox" data-tid="' + it.team_id + '" '
              + (can ? '' : 'disabled ') + 'style="vertical-align:-2px;margin-right:6px;">'
              + '<b>' + it.team_id + '</b> · ' + (it.member_count || 0) + '人/' + (it.done_count || 0) + 'done · '
              + (it.lines || 0) + '行 · ' + tstr
              + '<span style="margin-left:6px;color:' + (can ? '#8fe3b4' : '#9fb2d8') + ';">'
              + (can ? '✔可清理' : '·保留中') + '</span>'
              + (it.task ? '<br><span style="opacity:.6;margin-left:18px;">' + it.task.replace(/</g, '&lt;') + '</span>' : '')
              + '</label>';
          }).join('');
        }
        _gcLayer.style.display = 'flex';
      }
      function _gcSelIds() {
        var ids = [];
        _gcLayer.querySelectorAll('input[data-tid]:checked').forEach(function (ck) {
          ids.push(ck.getAttribute('data-tid'));
        });
        return ids;
      }
      function _gcExec(dry) {
        var ids = _gcSelIds();
        var stat = _gcLayer.querySelector('[data-stat]');
        if (!ids.length) { if (stat) stat.textContent = '先勾选要清理的组'; return; }
        if (!dry && !window.confirm('实删确认：将从注册表移除 ' + ids.length + ' 个已完结组（transcript 档案保留不删）。确定？')) return;
        fetch('/api/plugin/collab/gc_done', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ team_ids: ids, dry_run: dry ? 1 : 0 })
        }).then(function (r) { return r.json(); }).then(function (j) {
          if (stat) {
            if (j && j.ok) {
              stat.textContent = (dry ? '预演' : '实删') + '：可移除 ' + (j.removed || []).length
                + '，跳过 ' + (j.skipped || []).length + (dry ? '（未实删，可点②）' : '，档案保留可查');
            } else {
              stat.textContent = '失败：' + ((j && j.error) || '未知');
            }
          }
          if (!dry && j && j.ok && (j.removed || []).length) {
            /* 实删成功 → 关面板并立即刷 tabs（fsTick 每 2.5s 也会自动刷新，这里即时反馈） */
            _gcLayer.style.display = 'none';
            if (typeof fsTick === 'function') { try { fsTick(); } catch (eR) {} }
          }
        }).catch(function (e) { if (stat) stat.textContent = '请求异常：' + e; });
      }
      var _gbtn = el.querySelector('.zf-fs-gcbtn');
      if (_gbtn) _gbtn.addEventListener('click', function (ev) {
        ev.stopPropagation();
        fetch('/api/plugin/collab/gc_done_list').then(function (r) { return r.json(); })
          .then(function (j) { _gcShow((j && j.items) || []); })
          .catch(function () {});
      });
      /* 【v25 自动清理已完结组·用户令 2026-11-29「已经完成组清理是干嘛的?能否自动」】
         判据=全员 done 且最近活动距今≥24h（宁缓勿杀）；预演→实删自动执行，结果落 _archive 台账可查；
         每10分钟一拍；只删注册表条目，transcript 档案永不删（v8.1 历史可读承诺不变）。 */
      function _fsAutoGc() {
        fetch('/api/plugin/collab/gc_done_list').then(function (r) { return r.json(); }).then(function (j) {
          if (!j || !j.ok || !(j.items || []).length) return;
          var cutoff = Date.now() / 1000 - 86400; /* 24小时 */
          var ids = (j.items || []).filter(function (it) { return it.all_done && (it.mtime || 0) < cutoff; }).map(function (it) { return it.team_id; });
          if (!ids.length) return;
          fetch('/api/plugin/collab/gc_done', {
            method: 'POST', headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ team_ids: ids, dry_run: 0 })
          }).then(function (r) { return r.json(); }).then(function (j2) {
            if (j2 && j2.ok && (j2.removed || []).length && typeof fsTick === 'function') { try { fsTick(); } catch (eAg) {} }
          }).catch(function () {});
        }).catch(function () {});
      }
      _fsAutoGc();   /* 面板创建即清一遍（老积压立刻消化） */
      setInterval(_fsAutoGc, 600000); /* 每10分钟自动清理 */
      /* 【v25 最小化/还原·用户中途插话 2026-11-29】─ 收成胶囊（只留标题行）；还原回展开态；
         状态记忆 zf_fs_min 跨刷新；stopPropagation 防触发标题栏折叠/拖拽 */
      /* 【v45 钉区显隐开关·用户令 2026-12-01 charlie】📌 按钮：点击隐藏/恢复顶部钉区横栏，
          状态 localStorage zf_fs_pins_hidden 跨刷新记忆；stopPropagation 防触发标题栏折叠/拖拽 */
      /* 【v46 钉区默认隐藏·用户令 2026-12-01「协作对话流的界面,文本应该都是并列竖排的,但是钉到上面的是咋回事」alpha】
         钉区横栏改为默认隐藏（缺省不显示）：钉的便签内容本就在下方竖排时间线里
         （collab note(pin=true) 双写 note_log+pin_log，feed.j.notes→📝便签气泡已含全部钉内容），
         顶部横栏属重复展示。📌 按钮变「手动恢复显示」开关： zf_fs_pins_hidden 存 '0' 才显示。 */
      var _pbtn = el.querySelector('.zf-fs-pinbtn');
      if (_pbtn) {
        try { if (localStorage.getItem('zf_fs_pins_hidden') !== '0') { _pbtn.style.opacity = '0.45'; _pbtn.title = '显示顶部钉区横栏（当前已隐藏，钉内容见下方时间线📝便签）'; } } catch (eP0) {}
        _pbtn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          var box = el.querySelector('.zf-fs-pins');
          var hidden = false;
          try { hidden = localStorage.getItem('zf_fs_pins_hidden') !== '0'; } catch (eP1) {}
          try { localStorage.setItem('zf_fs_pins_hidden', hidden ? '0' : '1'); } catch (eP2) {}
          if (box) {
            if (hidden) { if (typeof fsTick === 'function') { try { fsTick(); } catch (eP3) {} } else { box.style.display = 'flex'; } }
            else { box.style.display = 'none'; }
          }
          _pbtn.style.opacity = hidden ? '1' : '0.45';
          _pbtn.title = hidden ? '隐藏顶部钉区横栏（📌 黑板钉区公告，状态记忆）' : '显示顶部钉区横栏（当前已隐藏，钉内容见下方时间线📝便签）';
        });
      }
      var _mbtn = el.querySelector('.zf-fs-minbtn');
      if (_mbtn) _mbtn.addEventListener('click', function (ev) {
        ev.stopPropagation();
        /* 【v43.4 二期件⑤】全屏态优先退出：── 胶囊化前先还原全屏，避免状态叠加死锁 */
        if (el.classList.contains('zf-fs-full')) { try { _fsFullExit(); } catch (eFx) {} return; }
        var on = el.classList.toggle('zf-fs-min');
        _mbtn.textContent = on ? '▣' : '─';
        _mbtn.title = on ? '还原面板（从胶囊态展开，或直接点标题行）' : '最小化为胶囊（只留标题行，状态记忆）';
        try { localStorage.setItem('zf_fs_min', on ? '1' : '0'); } catch (eMn) {}
        /* 【v26】从胶囊还原时顺带清掉折叠内联 display，避免"还原后只有标题行"的视觉死锁 */
        if (!on) {
          var _b2 = el.querySelector('.zf-fs-body');
          var _bd2 = el.querySelector('.zf-fs-board');
          if (_b2) _b2.style.display = 'flex';
          if (_bd2) _bd2.style.display = 'flex';
          try { localStorage.setItem('zf_fs_folded', '0'); } catch (eFo) {}
        }
      });
      /* 【v43.4 二期件⑤「专注模式全屏面板」alpha·用户令】⤢ 一键铺满全屏看全量消息流+看板；
         进入前记忆 {pos,size,min,fold}，退出时精确还原（含胶囊/折叠态）；Esc 快捷退出；
         状态不落 localStorage（临时视图，跨刷新不记忆=下次打开仍是常规面板）。 */
      var _fsFullMemo = null;
      function _fsFullEnter() {
        if (el.classList.contains('zf-fs-full')) return;
        var _pos = null, _sz = null;
        try { _pos = JSON.parse(localStorage.getItem('zf_fs_pos') || 'null'); } catch (eP3) {}
        try { _sz = JSON.parse(localStorage.getItem('zf_fs_size') || 'null'); } catch (eS3) {}
        _fsFullMemo = {
          left: el.style.left, top: el.style.top, right: el.style.right,
          width: el.style.width, height: el.style.height, maxHeight: el.style.maxHeight,
          borderRadius: el.style.borderRadius,
          min: el.classList.contains('zf-fs-min'),
          folded: localStorage.getItem('zf_fs_folded'),
          posMem: _pos, sizeMem: _sz
        };
        el.classList.add('zf-fs-full');
        el.classList.remove('zf-fs-min');            /* 全屏=展开态 */
        try { localStorage.setItem('zf_fs_folded', '0'); } catch (eF5) {}
        var _bF = el.querySelector('.zf-fs-body'), _bdF = el.querySelector('.zf-fs-board');
        if (_bF) _bF.style.display = 'flex';
        if (_bdF) _bdF.style.display = 'flex';
        var _fb2 = el.querySelector('.zf-fs-fullbtn');
        if (_fb2) { _fb2.textContent = '⤡'; _fb2.title = '退出全屏（Esc 亦可）'; }
        var _mbF = el.querySelector('.zf-fs-minbtn');
        if (_mbF) { _mbF.textContent = '─'; _mbF.title = '退出全屏后再最小化'; }
        try { el.dispatchEvent(new Event('zf_fs_rendered')); } catch (eR5) {}
      }
      function _fsFullExit() {
        if (!el.classList.contains('zf-fs-full')) return;
        el.classList.remove('zf-fs-full');
        var _fb3 = el.querySelector('.zf-fs-fullbtn');
        if (_fb3) { _fb3.textContent = '⤢'; _fb3.title = '全屏专注面板（铺满全屏看全量消息流与看板；Esc 或点 ⤡ 退出）'; }
        if (_fsFullMemo) {
          var m = _fsFullMemo;
          el.style.left = m.left; el.style.top = m.top; el.style.right = m.right;
          el.style.width = m.width; el.style.height = m.height;
          el.style.maxHeight = m.maxHeight; el.style.borderRadius = m.borderRadius;
          if (m.posMem) { try { localStorage.setItem('zf_fs_pos', JSON.stringify(m.posMem)); } catch (eP4) {} }
          if (m.sizeMem) { try { localStorage.setItem('zf_fs_size', JSON.stringify(m.sizeMem)); } catch (eS4) {} }
          if (m.min) {
            el.classList.add('zf-fs-min');
            var _mb4 = el.querySelector('.zf-fs-minbtn');
            if (_mb4) { _mb4.textContent = '▣'; _mb4.title = '还原面板（从胶囊态展开，或直接点标题行）'; }
            try { localStorage.setItem('zf_fs_min', '1'); } catch (eM4) {}
          } else {
            try { localStorage.setItem('zf_fs_min', '0'); } catch (eM5) {}
          }
          if (m.folded === '1') {
            var _bE = el.querySelector('.zf-fs-body'), _bdE = el.querySelector('.zf-fs-board');
            if (_bE) _bE.style.display = 'none';
            if (_bdE) _bdE.style.display = 'none';
            try { localStorage.setItem('zf_fs_folded', '1'); } catch (eF6) {}
          }
          _fsFullMemo = null;
        }
        try { el.dispatchEvent(new Event('zf_fs_rendered')); } catch (eR6) {}
      }
      var _fbtn = el.querySelector('.zf-fs-fullbtn');
      if (_fbtn) _fbtn.addEventListener('click', function (ev) {
        ev.stopPropagation();
        if (el.classList.contains('zf-fs-full')) _fsFullExit(); else _fsFullEnter();
      });
      /* Esc 退出全屏（仅全屏态拦截，避免干扰其他 Esc 语义如取消拖拽） */
      el.addEventListener('keydown', function (ev) {
        if (ev.key === 'Escape' && el.classList.contains('zf-fs-full')) {
          ev.stopPropagation(); _fsFullExit();
        }
      });
      /* 【v15 新消息提示球】不在底部时来了新消息 → 显示「↓ N 条新消息」，点击一键回底 */
      var _pill = el.querySelector('.zf-fs-newpill');
      if (_pill) _pill.addEventListener('click', function (ev) {
        ev.stopPropagation();
        var b2 = el.querySelector('.zf-fs-body');
        if (b2) b2.scrollTop = b2.scrollHeight;
        _pill.style.display = 'none'; _fsNewCnt = 0;
      });
      /* 【v41 回底按钮·用户令 2026-12-01】非底部常显▼：点击 smooth 滚底+220ms 补滚（行为与对话框
         .scroll-bottom-btn 一致）；显隐刷新三触发源=body scroll 事件 + fsRender 渲染后 + 400ms 轮询兜底
         （兜底覆盖：代码 scrollTop 赋值、body.innerHTML 重建、折叠/展开、胶囊化等不触发 scroll 的场景） */
      var _gobot = el.querySelector('.zf-fs-gobot');
      if (_gobot) _gobot.addEventListener('click', function (ev) {
        ev.stopPropagation();
        var b3 = el.querySelector('.zf-fs-body');
        if (!b3) return;
        try { b3.scrollTo({ top: b3.scrollHeight, behavior: 'smooth' }); } catch (eS) { b3.scrollTop = b3.scrollHeight; }
        setTimeout(function () {
          b3.scrollTop = b3.scrollHeight;
          _fsNewCnt = 0;
          var _pp2 = el.querySelector('.zf-fs-newpill'); if (_pp2) _pp2.style.display = 'none';
          try { _fsUpdateGobot(); } catch (eG1) {}
        }, 220);
      });
      /* 【v50 向上翻页 2026-12-07·用户令③】「⬆ 加载更早」按钮绑定（防重绑，面板只建一次） */
      var _olderBtn = el.querySelector('.zf-fs-older');
      if (_olderBtn && !_olderBtn._fsBound) {
        _olderBtn._fsBound = true;
        _olderBtn.addEventListener('click', function (ev) {
          ev.stopPropagation();
          try { _fsLoadOlder(); } catch (eLO) {}
        });
      }
      if (_fsBody && !_fsBody._fsGobotBound) {
        _fsBody._fsGobotBound = true;
        _fsBody.addEventListener('scroll', function () { try { _fsUpdateGobot(); } catch (eG2) {} }, { passive: true });
      }
      try { if (!el._fsGobotPoll) { el._fsGobotPoll = setInterval(function () { try { _fsUpdateGobot(); } catch (eG3) {} }, 400); } } catch (eP2) {}
      try { _fsUpdateGobot(); } catch (eG0) {}
      /* 【v33 位置+宽高恢复·顺序修正】先还原尺寸再还原位置：此前先按默认宽308钳制位置、
         后还原记忆宽>308 → 面板右半截溢出屏幕右缘（用户感知"位置没记住"）；
         现在用记忆宽算钳制边界，位置+宽高一起跨重启精确还原。 */
      try {
        /* 【v20/v25 尺寸恢复】zf_fs_size {w,h} 跨刷新还原面板大小（越界钳制；v25 改存实设 height，重启后不再丢）
           【v39 跨浏览器】读取优先级：服务端 UserSettings 记忆 > localStorage（后者换浏览器/换 origin 为空或陈旧） */
        var _sz = _fsUsGet('zf_fs_size') || JSON.parse(localStorage.getItem('zf_fs_size') || 'null');
        var _effW = 308;
        if (_sz && _sz.w >= 260) {
          _effW = Math.min(_sz.w, Math.round(window.innerWidth * 0.9));
          el.style.width = _effW + 'px';
          var _h2 = (_sz.h >= 180) ? _sz.h : (_sz.mh >= 180 ? _sz.mh : 0); /* 兼容 v20 旧 mh 键 */
          if (_h2 >= 180) { _h2 = Math.min(_h2, Math.round(window.innerHeight * 0.92)); el.style.height = _h2 + 'px'; el.style.maxHeight = _h2 + 'px'; }
        }
        /* 【v15 位置恢复】面板创建即恢复上次拖拽位置（跨刷新/跨重启）；钳制用还原后的真实宽度
           【v39 跨浏览器】同样服务端优先 */
        var _pos = _fsUsGet('zf_fs_pos') || JSON.parse(localStorage.getItem('zf_fs_pos') || 'null');
        if (_pos && typeof _pos.left === 'number' && typeof _pos.top === 'number') {
          el.style.left = Math.max(8, Math.min(window.innerWidth - _effW - 8, _pos.left)) + 'px';
          el.style.top = Math.max(8, Math.min(window.innerHeight - 60, _pos.top)) + 'px';
          el.style.right = 'auto';
        }
        if (localStorage.getItem('zf_fs_folded') === '1') {
          var _fb = el.querySelector('.zf-fs-body'), _fbd = el.querySelector('.zf-fs-board');
          if (_fb) _fb.style.display = 'none';
          if (_fbd) _fbd.style.display = 'none';
        }
        /* 【v25 最小化恢复·用户令 2026-11-29】胶囊态跨刷新还原（.zf-fs-min 类全局压制所有内容区）；按钮文案/提示同步为还原态 */
        if (localStorage.getItem('zf_fs_min') === '1') {
          el.classList.add('zf-fs-min');
          var _mb0 = el.querySelector('.zf-fs-minbtn');
          if (_mb0) { _mb0.textContent = '▣'; _mb0.title = '还原面板（从胶囊态展开）'; }
        }
        /* 【v27 重启保持打开·用户令 2026-11-29 charlie「这个面板我不希望重启后就关掉」】
           面板创建即显示（此前 CSS display:none，要等 2.5s 轮询首轮 feed 才显示，无活组/清档时还会被隐藏）；
           zf_fs_open=用户开关意图记忆（默认开；各隐藏分支仅在显式 '0' 时隐藏） */
        try { if (localStorage.getItem('zf_fs_open') !== '0') el.style.display = 'flex'; } catch (eOp) {}
        /* 【v31 撤🛡徽章·用户令 2026-11-29「只保留右上角一个最小化按钮即可,多余按钮去掉」】
           v30 看守徽标（原 L1686-1705：30s 轮询 duties.watchdog 显示 🛡在岗/失联）已撤——
           watchdog 后台巡检/三层救援/点卯自救机制不受影响（在 collab-watchdog 插件独立运行），
           仅去掉面板头部图标。看守状态可经 GET /api/plugin/collab/duties?codename=watchdog-probe 查询。 */
      } catch (eR) {}
      return el;
    }
    /* 【v5.6 条目时间·用户令 2026-11-25】meta 行尾部低调时间戳（feed ts 为 time.time() 秒，*1000 转 Date）
       今天内只显 HH:MM:SS，跨天自动补 MM-DD 前缀，方便事后统计往来时间 */
    function fsFmtTs(sec) {
      if (!sec) return '';
      var d = new Date(sec * 1000);
      var p2 = function (n) { return (n < 10 ? '0' : '') + n; };
      var hm = p2(d.getHours()) + ':' + p2(d.getMinutes()) + ':' + p2(d.getSeconds());
      var now = new Date();
      if (d.getFullYear() !== now.getFullYear() || d.getMonth() !== now.getMonth() || d.getDate() !== now.getDate())
        return (d.getMonth() + 1) + '-' + p2(d.getDate()) + ' ' + hm;
      return hm;
    }
    function fsRender(j, grpLabel) { /* 【v17】grpLabel=聚合模式组标签（如「组2」），单组模式不传 */
      var el = document.getElementById('zf-feedstream');
      if (!el) return;
      var body = el.querySelector('.zf-fs-body');
      if (!body) return;
      var items = [];
      (j.says || []).forEach(function (s) {
        /* 【v43】中控台用户消息广播（codename=_user）显示为「👤 用户 · 💬 留言」，金色系区别 AI 成员 */
        var _isUser = (s.codename === '_user');
        var _who = _isUser ? '👤 用户' : (s.codename || '?');
        items.push({ ts: s.ts || 0, who: _who, role: _isUser ? 'user' : 'ai', /* 【v44.2】角色标记：消息条据此挂全局 msg user / msg ai 类 */
          kindLabel: _isUser ? '💬 留言' : (FS_KIND[s.type] || '播报'),
          kind: (s.type === 'error' || s.type === 'question' || s.type === 'review') ? s.type : 'say',
          to: (s.to && s.to.length) ? s.to.join('/') : '全组',
          hue: _isUser ? 60 : (HUE[s.codename] || 210), txt: s.text || '', grp: grpLabel || '',
          nos: _isUser ? (s.nos || null) : null,
          imgs: _isUser ? (s.images || []) : [],
          answered: _isUser ? !!s.answered : false,
          teamId: (fsTick._fsCurTeamId || null) }); /* 【v43.4 二期件①③】用户消息携带贴图 images/回应态 answered/组 id，供缩略图回显与 #N 跳窗 */
      });
      /* 【v8.2 用户令「审核带 0-100 分」】互审记录带分渲染：🧾 审核 92分 | ✅通过：原因 */
      (j.reviews || []).forEach(function (r) {
        var sc = (r.score != null) ? ' ' + r.score + '分' : '';
        items.push({ ts: r.ts || 0, who: r.from || '?',
          kindLabel: '🧾 审核' + sc,
          kind: 'review',
          to: r.to || '?', hue: HUE[r.from] || 210,
          txt: (r.verdict === 'pass' ? '✅ 通过' : '❌ 打回')
            + (r.text ? '：' + r.text : ''), grp: grpLabel || '' });
      });
      (j.injects || []).forEach(function (v) {
        /* 【沟通力升级 2026-11-24】插话显示真实内容（此前只有占位符）；无 text 时才降级占位 */
        var vtxt = v.text
          ? (v.answered ? '✓ ' + v.text : '⏳ ' + v.text)
          : (v.answered ? '（已回应的定向插话）' : '（定向插话·等待回应）');
        items.push({ ts: v.ts || 0, who: v.from || '?', kindLabel: '📣 插话', kind: 'inject',
          to: v.to || '?', hue: HUE[v.from] || 210,
          txt: vtxt, grp: grpLabel || '' });
      });
      /* 【v13 干活动作上屏 2026-11-28 charlie】便签📝/完成上报🏁也进对话流：
         成员不说话只干活时，切组不再白板——领任务/交付/收口动作都可见 */
      (j.notes || []).forEach(function (n) {
        items.push({ ts: n.ts || 0, who: n.by || '?', kindLabel: '📝 便签', kind: 'note',
          to: n.to || '全组', hue: HUE[n.by] || 210, txt: n.text || '', grp: grpLabel || '' });
      });
      (j.dones || []).forEach(function (d) {
        items.push({ ts: d.ts || 0, who: d.codename || '?', kindLabel: '🏁 完成上报', kind: 'done',
          to: '全组', hue: HUE[d.codename] || 210, txt: d.text || '', grp: grpLabel || '' });
      });
      items.sort(function (a, b) { return a.ts - b.ts; });
      var additions = [];
      items.forEach(function (it) {
        var key = (it.grp || '') + '|' + it.kindLabel + ':' + it.ts + ':' + it.who + ':' + String(it.txt).slice(0, 24); /* 【v17】带组前缀：聚合模式两组同时刻同文不互吞 */
        if (_fsSeen[key]) return;
        _fsSeen[key] = 1;
        additions.push(it);
      });
      if (additions.length) {
        /* 【v34 往来真值 2026-11-30 charlie】治「往来虚高」：旧逻辑前端自累计 additions，
           切组/聚合观察/v31自动切组清水位+_fsSeen 重拉全史时历史被反复计入（服务端26条真值面板显示249）。
           新逻辑：优先服务端 traffic_total（全量日志计数，切组重拉幂等）直接赋值；
           聚合模式(grpLabel有值)逐组累加进 _fsAggAccum（fsTick 聚合轮每轮清零）；
           旧 server 无该字段时回退旧自累计，兼容不断档。 */
        if (typeof j.traffic_total === 'number') {
          if (grpLabel && _fsAggAccum != null) { _fsAggAccum += j.traffic_total; _fsAct.total = _fsAggAccum; }
          else { _fsAggAccum = null; _fsAct.total = j.traffic_total; }
        } else {
          _fsAct.total += additions.length;
        }
        additions.forEach(function (a) {
          var t = a.ts || 0;
          if (t > _fsAct.lastAny) _fsAct.lastAny = t;
          var c = String(a.who || '').toLowerCase();
          if (_fsAct.last[c] == null || t > _fsAct.last[c]) _fsAct.last[c] = t;
        });
        fsActivity();
      }
      /* 【v50 只显最近100条·用户令 2026-12-07】主视图窗口裁剪：条目超过 100 条时从最旧开始移出
         （服务端档案不动，点「⬆ 加载更早」可翻回）；聚合「全部」态不裁剪（增量混流体量小） */
      if (!_fsAllMode) {
        try {
          var _itemsAll = body.querySelectorAll('.zf-fs-item');
          for (var _ri = _itemsAll.length - FS_BODY_MAX; _ri > 0; _ri--) {
            var _fn = body.querySelector('.zf-fs-item');
            if (!_fn) break;
            _fn.remove();
          }
        } catch (eBM) {}
      }
      if (!additions.length) return;
      var atBottom = body.scrollHeight - body.scrollTop - body.clientHeight < 40;
      /* 【v13 空态文案 2026-11-28 charlie】首帧渲染前先清掉占位空态（有真内容了） */
      var ph = body.querySelector('.zf-fs-empty');
      if (ph) ph.remove();
      additions.forEach(function (a) {
        var d = document.createElement('div');
        d.className = 'zf-fs-item msg ' + (a.role === 'user' ? 'user' : 'ai'); /* 【v44.2 用户令】复用普通对话全局气泡样式：用户=msg user、同伴/系统事件=msg ai，观感与对话框完全同款 */
        if (a.kind) d.classList.add('k-' + a.kind); /* 【v15】类型着色+插话/错误红闪；【v40】data-cn/data-grp 供双击定位 */
        if (a.who) d.setAttribute('data-cn', String(a.who).toLowerCase());
        if (a.grp) d.setAttribute('data-grp', a.grp);
        d.style.setProperty('--hue', a.hue); d._fsTs = a.ts || 0; /* 【v50】记录条目 ts：窗口裁剪与上翻游标用 */
        d.innerHTML = '<div class="zf-fs-meta">'
          + (a.grp ? '<span class="zf-fs-grp"></span>' : '') /* 【v17】聚合模式组名徽章 */
          + '<span class="zf-fs-who"></span>'
          + '<span class="zf-fs-k"></span><span class="zf-fs-to"></span><span class="zf-fs-time"></span></div>'
          + '<div class="zf-fs-txt"></div>';
        if (a.grp) d.querySelector('.zf-fs-grp').textContent = a.grp;
        d.querySelector('.zf-fs-who').textContent = a.who;
        d.querySelector('.zf-fs-k').textContent = a.kindLabel;
        d.querySelector('.zf-fs-to').textContent = '→ ' + a.to;
        d.querySelector('.zf-fs-time').textContent = fsFmtTs(a.ts);
        /* 【v43.2 件① bravo】用户消息条 #N 序号+看板状态徽章：数据同源 j.board（fsBoard 同 tick 已存映射） */
        if (a.nos && a.nos.length) {
          var _bk = document.createElement('span');
          _bk.className = 'zf-fs-nos';
          var _bdMap = null;
          try {
            var _bdJ = document.querySelector('#zf-feedstream .zf-fs-board');
            _bdMap = (_bdJ && _bdJ._fsBoardTasks) || null;
          } catch (eBdM) { _bdMap = null; }
          a.nos.forEach(function (no) {
            var _b = document.createElement('b');
            _b.className = 'zf-fs-no';
            _b.textContent = '#' + no;
            var _st = _bdMap ? (_bdMap[no] || null) : null;
            if (_st) {
              var _em = { queued: '⏳', in_progress: '🔧', pending_review: '🧪', completed: '✅' }[_st] || '';
              if (_em) {
                _b.textContent = '#' + no + _em;
                _b.setAttribute('data-st', _st);
              }
            }
            _b.title = '看板 #' + no + (_st ? ' 状态：' + _st : '（状态随任务看板刷新）');
            _bk.appendChild(_b);
          });
          var _meta2 = d.querySelector('.zf-fs-meta');
          _meta2.insertBefore(_bk, _meta2.querySelector('.zf-fs-time'));
          d.classList.add('has-nos');
          /* 【v43.4 二期件②「点 #N 徽章跳对话窗」alpha】复用 v40 双击定位通道 _fsWhoJump：
             看板 #N 由用户消息在项目下建卡，项目挂哪个组员窗就跳哪——组员表首个活窗即承接窗。
             徽章可点+悬浮亮金；窗亡/无活窗时 toast 人话提示（_fsWhoJump 内建）。 */
          (function () {
            try {
              var _jumpTeam = a.teamId || (function () {
                var _ac = el.querySelector('.zf-fs-tab.zf-act');
                return _ac ? (_ac._teamId || null) : null;
              })();
              _bk.style.cursor = 'pointer';
              _bk.title = '看板 #' + no + (_st ? ' · ' + _st : '') + (_st === 'completed' ? '（点此看任务结果）' : '（点此定位承接对话窗）');
              _bk.onclick = function (ev) {
                ev.stopPropagation();
                /* 【v43.5 alpha·需求4「点任务转结果」】完成的任务点徽章直接弹结果卡（结果摘要+产物锚点+承接人）；
                   未完成仍走下方 v43.4 定位承接窗。结果卡数据=fsBoard 存的 _fsBoardObj 全量对象。 */
                if (_st === 'completed') {
                  var _tObj = null;
                  try { _tObj = ((document.querySelector('#zf-feedstream .zf-fs-board') || {})._fsBoardObj || {})[no] || null; } catch (eO1) {}
                  if (_tObj) { try { _fsTaskCard(_tObj); } catch (eTc) {} return; }
                }
                /* 按 v40 正统通道定位：优先成员表首个活窗代号，回退 _fsWhoChatMap */
                var _cn = null;
                try {
                  var mm = _fsFsCurMembers || {};
                  for (var cn in mm) {
                    if (Object.prototype.hasOwnProperty.call(mm, cn) && mm[cn] && mm[cn].chat_id
                      && _fsChatAlive(mm[cn].chat_id)) { _cn = cn; break; }
                  }
                } catch (eM2) {}
                if (!_cn && _jumpTeam && _fsWhoChatMap[_jumpTeam]) {
                  for (var cn2 in _fsWhoChatMap[_jumpTeam]) {
                    if (Object.prototype.hasOwnProperty.call(_fsWhoChatMap[_jumpTeam], cn2)) {
                      var cid2 = _fsWhoChatMap[_jumpTeam][cn2];
                      if (cid2 && _fsChatAlive(cid2)) { _cn = cn2; break; }
                    }
                  }
                }
                if (_cn) _fsWhoJump(_cn, _jumpTeam); /* _fsWhoJump 内部查表定位+失败 toast */
                else { try { toast('看板 #' + no + ' 的承接对话窗不在场（可能已停止）'); } catch (eT9) {} }
              };
            } catch (eJ2) {}
          })();
        }
        d.querySelector('.zf-fs-txt').textContent = a.txt;
        /* 【v43.4 二期件①「贴图缩略图回显」alpha】@图片N 标记行换成真缩略图（鉴权路由直读
           private 档案，40×40 圆角，点开原图新标签）。旧 server 无 images 字段时保持纯文本不回退坏。 */
        if (a.imgs && a.imgs.length) {
          try {
            var _imRow = document.createElement('div');
            _imRow.className = 'zf-fs-imgs';
            var _tid = a.teamId || '';
            a.imgs.forEach(function (im, ix) {
              if (!im || !im.file) return;
              var _u = '/api/plugin/collab/user_image?team=' + encodeURIComponent(_tid)
                + '&f=' + encodeURIComponent(im.file);
              var _t = document.createElement('img');
              _t.className = 'zf-fs-img';
              _t.src = _u; _t.alt = '@图片' + (ix + 1); _t.loading = 'lazy';
              _t.title = '@图片' + (ix + 1) + '（' + Math.max(1, Math.round((im.size || 0) / 1024)) + 'KB，点开原图）';
              _t.onclick = function () { window.open(_u, '_blank'); };
              _imRow.appendChild(_t);
            });
            if (_imRow.children.length) { d.appendChild(_imRow); d.classList.add('has-imgs'); }
            /* 有图时把正文尾部的「@图片N」纯文本标记抹掉，避免双显 */
            if (_imRow.children.length) {
              var _tx2 = d.querySelector('.zf-fs-txt');
              if (_tx2) _tx2.textContent = String(a.txt || '').replace(/@图片\d/g, '').trim();
            }
          } catch (eIm) {}
        }
        /* 【v43.4 二期件③「问答回答即✓」alpha·前端侧】组员尚无往来时消息左下角挂「⏳ 待回应」；
           任一组员真实往来后 feed 合成 answered=true → 变「✓ 已回应」绿字。看板精确状态仍由 #N 徽章表达。 */
        if (a.who === '👤 用户' && !a.answered) {
          try {
            var _wa = document.createElement('span');
            _wa.className = 'zf-fs-wait';
            _wa.textContent = '⏳ 待回应';
            _wa.title = '组员尚未回应；任何组员说话后自动翻成已回应（看板 #N 有精确状态）';
            d.appendChild(_wa);
          } catch (eWa) {}
        }
        body.appendChild(d);
      });
      while (body.children.length > FS_BODY_MAX) body.removeChild(body.firstChild); // 【v50】上限 100 条防无限膨胀（更早历史走「⬆ 加载更早」翻页，不丢只出窗）
      /* 【v15 智能滚底】在底部→自动跟滚+清新消息提示球；用户上翻阅读中→不打扰，只亮「↓ N 条新消息」球 */
      var _pill = el.querySelector('.zf-fs-newpill');
      if (atBottom) {
        body.scrollTop = body.scrollHeight;
        _fsNewCnt = 0;
        if (_pill) _pill.style.display = 'none';
      } else {
        _fsNewCnt += additions.length;
        if (_pill) { _pill.style.display = 'block'; _pill.textContent = '↓ ' + _fsNewCnt + ' 条新消息'; }
      }
      try { _fsUpdateGobot(); } catch (eGb) {} /* 【v41】渲染后刷新回底按钮显隐 */
    }

    /* 【v13.1 黑板钉区 2026-11-30 charlie】📌 组黑板钉区渲染：数据=j.pins（feed 透出）。
       钉区=「当前最关键状态」一条横栏（≤5 条），不混进对话流时间线——抬头一眼看，
       不用翻流水账。空钉区整条隐藏不占位。 */
    function fsPins(j) {
      var el = document.getElementById('zf-feedstream');
      if (!el) return;
      var box = el.querySelector('.zf-fs-pins');
      if (!box) return;
      var pins = (j && j.pins) || [];
      /* 【v46 钉区默认隐藏·用户令 2026-12-01「文本应该都是并列竖排的,钉到上面的是咋回事」alpha】
         localStorage zf_fs_pins_hidden==='0' 时才渲染横栏（缺省/其他值=隐藏不渲染，数据照拉不丢，
         随时点头部 📌 按钮恢复显示）；钉内容全在下方竖排时间线📝便签里，横栏仅是可选的重复视图。 */
      try { if (localStorage.getItem('zf_fs_pins_hidden') !== '0') { box.style.display = 'none'; box.innerHTML = ''; return; } } catch (ePh) {}
      if (!pins.length) { box.style.display = 'none'; box.innerHTML = ''; return; }
      box.style.display = 'flex';
      box.innerHTML = pins.map(function (p) {
        var who = p.by || '?';
        var txt = String(p.text || '').replace(/[<>&]/g, function (c) { return { '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c]; });
        var tip = (p.ts_str || '') + ' 由 ' + who + (p.to && p.to !== who ? ' →' + p.to : '') + ' 钉上（nid=' + (p.nid || '?') + '）';
        return '<span class="zf-fs-pin" title="' + tip + '"><b>📌</b> <i>' + who + '</i>' + txt + '</span>';
      }).join('');
    }



    /* 【v43.5 alpha 2026-12-01·需求4「点任务转结果」】任务结果卡：完成的看板任务点 #N 徽章弹出。
       数据同源 fsBoard 存的 _fsBoardObj（board_list 全量任务对象：result_head/artifacts/assignee/rework）。 */
    function _fsTaskCard(x) {
      var el = document.getElementById('zf-feedstream');
      if (!el || !x) return;
      var _esc = function (s) { return String(s == null ? '' : s).replace(/[<>&]/g, function (c) { return { '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c]; }); };
      var _old = el.querySelector('.zf-fs-olay'); if (_old) _old.remove();
      var _ol = document.createElement('div');
      _ol.className = 'zf-fs-olay';
      var _stEm = { queued: '📥 待领', in_progress: '🔧 进行中', pending_review: '🧪 待审', completed: '✅ 已完成' }[x.status] || String(x.status || '');
      _ol.innerHTML = '<div class="zf-fs-tcard">'
        + '<div class="zf-fs-tc-h"><b>#' + x.no + '</b> <span>' + _stEm + '</span>'
        + '<button class="zf-fs-tc-x" title="关闭">✕</button></div>'
        + '<div class="zf-fs-tc-title">' + _esc(x.title) + '</div>'
        + (x.assignee ? '<div class="zf-fs-tc-row"><i>承接</i><b>@' + _esc(x.assignee) + '</b>' + (x.rework_count ? ' · 返工 ' + x.rework_count + ' 次' : '') + '</div>' : '')
        + '<div class="zf-fs-tc-row zf-fs-tc-res"><i>结果</i>' + (_esc(x.result_head) || '（暂无结果摘要）') + '</div>'
        + ((x.artifacts && x.artifacts.length) ? '<div class="zf-fs-tc-row"><i>锚点</i>' + x.artifacts.map(function (a) { return '<span class="zf-fs-tc-art">' + _esc(a) + '</span>'; }).join('') + '</div>' : '')
        + '</div>';
      _ol.onclick = function (ev) { if (ev.target === _ol) _ol.remove(); };
      var _x = _ol.querySelector('.zf-fs-tc-x'); if (_x) _x.onclick = function () { _ol.remove(); };
      el.appendChild(_ol);
    }

    /* 【v43.5 alpha·需求3「历史消息翻页」前端接线】📜 历史层：user_log_page 新→旧 30 条/页
       「加载更早」（后端 v43 已备，user_log 落盘重启不丢）。当前组解析与发送链同回退序。 */
    function _fsUlogTeam() {
      if (_fsCurTeam && _fsCurTeam !== '__all__') return _fsCurTeam;
      try { var _bx = (window.App && App.chatBoxes) || []; for (var i = 0; i < _bx.length; i++) { var c = _bx[i]; if (c && c._collabTeam && c.el && c.el.isConnected) return c._collabTeam; } } catch (e) {}
      try { var t1 = sessionStorage.getItem('zfFsTeam'); if (t1) return t1; } catch (e2) {}
      try { var t2 = localStorage.getItem('zf_collab_last_team'); if (t2) return t2; } catch (e3) {}
      return null;
    }
    function _fsUlogOpen() {
      var el = document.getElementById('zf-feedstream');
      if (!el) return;
      var tid = _fsUlogTeam();
      if (!tid) { try { toast('请先选择具体组再查看历史'); } catch (eT) {} return; }
      var _old = el.querySelector('.zf-fs-olay'); if (_old) _old.remove();
      var _ol = document.createElement('div');
      _ol.className = 'zf-fs-olay zf-fs-ulay';
      _ol.innerHTML = '<div class="zf-fs-tcard zf-fs-ucard"><div class="zf-fs-tc-h"><b>📜 历史消息</b><span class="zf-fs-uinfo">加载中…</span><button class="zf-fs-tc-x" title="关闭">✕</button></div><div class="zf-fs-ulist"></div><button class="zf-fs-umore">加载更早</button></div>';
      _ol.onclick = function (ev) { if (ev.target === _ol) _ol.remove(); };
      var _x = _ol.querySelector('.zf-fs-tc-x'); if (_x) _x.onclick = function () { _ol.remove(); };
      var _list = _ol.querySelector('.zf-fs-ulist');
      var _info = _ol.querySelector('.zf-fs-uinfo');
      var _more = _ol.querySelector('.zf-fs-umore');
      var _off = 0;
      var _esc = function (s) { return String(s == null ? '' : s).replace(/[<>&]/g, function (c) { return { '<': '&lt;', '>': '&gt;', '&': '&amp;' }[c]; }); };
      function _load() {
        _more.disabled = true; _more.textContent = '加载中…';
        fetch('/api/plugin/collab/user_log?team=' + encodeURIComponent(tid) + '&limit=30&offset=' + _off)
          .then(function (r) { return r.json(); })
          .then(function (j) {
            if (!j || !j.ok) { _info.textContent = (j && j.error) || '读取失败'; _more.disabled = false; _more.textContent = '加载更早'; return; }
            var _tot = j.total || 0;
            _info.textContent = '共 ' + _tot + ' 条 · 已看 ' + Math.min(_off + 30, _tot) + '/' + _tot;
            (j.items || []).forEach(function (it) {
              var _d = document.createElement('div');
              _d.className = 'zf-fs-uitem';
              var _nos = (it.nos || []).map(function (n) { return '<b>#' + n + '</b>'; }).join(' ');
              var _rk = it.risk === 'high' ? ' <i class="zf-fs-urisk">⚠ 高危标记</i>' : '';
              _d.innerHTML = '<div class="zf-fs-uim">' + _esc(it.ts_str || '') + _nos + _rk + '</div><div class="zf-fs-utx">' + (_esc(it.body || it.text || '') || '（无正文）') + '</div>';
              (it.images || []).forEach(function (im) {
                if (!im || !im.file) return;
                var _u = '/api/plugin/collab/user_image?team=' + encodeURIComponent(tid) + '&f=' + encodeURIComponent(im.file);
                var _t = document.createElement('img'); _t.className = 'zf-fs-img'; _t.src = _u; _t.loading = 'lazy';
                _t.title = '点开原图'; _t.onclick = function () { window.open(_u, '_blank'); };
                _d.appendChild(_t);
              });
              _list.appendChild(_d);
            });
            if (!j.items || !j.items.length) { var _e = document.createElement('div'); _e.className = 'zf-fs-uempty'; _e.textContent = _off === 0 ? '还没有历史消息' : '没有更早的了'; _list.appendChild(_e); }
            _off += 30;
            _more.style.display = j.has_more ? 'block' : 'none';
            _more.disabled = false; _more.textContent = '加载更早';
          })
          .catch(function () { _info.textContent = '网络异常'; _more.disabled = false; _more.textContent = '加载更早'; });
      }
      _more.onclick = _load;
      el.appendChild(_ol);
      _load();
    }


    /* 【v11 看板 2026-11-28 charlie】泳道渲染：数据=j.board（feed 顺带，collab_board.board_feed_data 产出） */
    function fsBoard(j) {
      var el = document.getElementById('zf-feedstream');
      if (!el) return;
      var bd = el.querySelector('.zf-fs-board');
      if (!bd) return;
      var b = j && j.board && j.board.ok ? j.board : null;
      var tasks = (b && b.tasks) || [];
      /* 【v43.2 件① bravo】把 tasks 编号→状态映射存到看板 DOM 上，供 fsRender 用户消息条同源取状态 */
      try {
        var _map = {};
        var _objs = {}; /* 【v43.5 alpha】编号→全量任务对象：点✓徽章看结果卡的数据源 */
        tasks.forEach(function (x) { _map[x.no] = x.status; _objs[x.no] = x; });
        bd._fsBoardTasks = _map;
        bd._fsBoardObj = _objs;
      } catch (eMap) {}
      if (!tasks.length) { bd.style.display = 'none'; bd.innerHTML = ''; return; }
      bd.style.display = 'flex';
      /* v11.1 收口汇总条：全板 completed 后显示 summary（by_member 求和返工/锚点总数） */
      var smHtml = (b.summary && b.summary.done) ? `<div class="zf-fs-bsummary">🎉 看板收口：${b.summary.done}/${b.summary.total} 件达标完成`
        + ` · 返工 ${Object.keys(b.summary.by_member || {}).reduce(function (s, k) { return s + ((b.summary.by_member[k] || {}).rework || 0); }, 0)} 次`
        + ` · 产物锚点 ${b.summary.artifacts_total || 0} 条</div>` : '';
      /* 【v43.2 件① bravo】全完成绿横幅：非空看板且全部 completed → 摘要行后追加横幅（独立 if，不动原三元链） */
      if (tasks.length && b.total && (b.stats && b.stats.completed) === b.total) {
        smHtml += '<div class="zf-fs-bsummary zf-fs-alldone">✅ 全部完成 ' + b.total + '/' + b.total + ' —— 看板任务全数交付</div>';
      }
      var lanes = [
        { k: 'queued', h: `📥 待领` },
        { k: 'in_progress', h: `🔧 进行中` },
        { k: 'pending_review', h: `🧪 待审` },
        { k: 'completed', h: `✓ 完成` }
      ];
      var rowHtml = `<div class="zf-fs-brow"><span>📋 任务看板</span>`
        + `<span class="zf-fs-bstat">总 ${b.total}</span>`
        + lanes.map(function (L) { return `<span>${L.h} ${((b.stats && b.stats[L.k]) || 0)}</span>`; }).join('')
        + `</div>`;
      var lanesHtml = `<div class="zf-fs-lanerow">`
        + lanes.map(function (L) {
            var chips = tasks.filter(function (x) { return x.status === L.k; }).map(function (x) {
              var cls = 'zf-fs-chip' + (x.status === 'completed' ? ' done' : x.status === 'pending_review' ? ' rev' : '');
              var asg = x.assignee ? `<span class="zf-fs-cnas">@${x.assignee}</span> ` : '';
              var rw = x.rework_count ? ` ↻${x.rework_count}` : '';
              /* v11.1 卡标记：P优先级(≥1) / 📎产物锚点 / 🔒依赖锁 / ⏰防卡死提醒次数 */
              var pr = (x.priority >= 1) ? `<i class="zf-fs-cpr">P${x.priority}</i> ` : '';
              var at = (x.artifacts && x.artifacts.length) ? ' 📎' : '';
              var lk = x.dep_locked ? ' 🔒' : '';
              var st = x.stall_kicks ? ` ⏰${x.stall_kicks}` : '';
              var tip = `#${x.no} ${String(x.title).replace(/"/g, '&quot;')}${x.dep_locked ? '｜🔒依赖未解锁' : ''}${x.result_head ? '｜' + x.result_head : ''}`;
              return `<div class="${cls}" title="${tip}">#${x.no} ${pr}${asg}${String(x.title).slice(0, 18)}${rw}${at}${lk}${st}</div>`;
            }).join('');
            return `<div class="zf-fs-lane"><h5>${L.h}</h5>${chips}</div>`;
          }).join('')
        + `</div>`;
      bd.innerHTML = smHtml + rowHtml + lanesHtml;
    }
    var _fsAct = { total: 0, lastAny: 0, last: {} }; // 活跃度：累计往来 + 全组/各成员最近往来时间戳
    /* 【v50】FS_BODY_MAX / _fsOlderState 真定义在本文件后段 fsRender 之前（此处为历史遗留同名声明，仅 _fsAct 生效） */
    var FS_BODY_MAX = 100;
    var _fsOlderState = _fsOlderState || { cursor: 0, done: false, loading: false, tid: null };
    var _fsFsCurMembers = {}; var _fsAggAccum = null; /* 【v34】聚合模式往来总和累加器：fsTick 聚合轮开始清零，fsRender 逐组累加 traffic_total */
    /* 【v50 只显最近100条·用户令 2026-12-07】主视图窗口上限 + 「⬆ 加载更早」翻页状态：
       cursor=下一页起点 ts（取窗口内最早一条）；done=历史取尽；tid=当前翻页组（切组自动重置） */
    var FS_BODY_MAX = 100;
    var _fsOlderState = { cursor: 0, done: false, loading: false, tid: null };
    /* 【v50 向上翻页 2026-12-07·用户令③「多余的可点击向上查看更多，每次滚动加载避免速度慢」】
       fetch 一页更早历史（feed?before_ts 游标翻页，默认 50 条/页）：prepend 到消息区顶部并保持视口不跳；
       游标=当前窗口最早一条 _fsTs；服务端返回 has_more=false 或空页 → done 隐藏按钮。 */
    function _fsLoadOlder() {
      var el = document.getElementById('zf-feedstream');
      if (!el || _fsAllMode || _fsOlderState.loading || _fsOlderState.done) return;
      var body = el.querySelector('.zf-fs-body');
      if (!body) return;
      var tid = _fsCurTeam;
      if (!tid || tid === '__all__') return;
      if (_fsOlderState.tid !== tid) { _fsOlderState.cursor = 0; _fsOlderState.done = false; _fsOlderState.tid = tid; }
      /* 游标=窗口内最早一条；窗口被裁剪时 DOM 只剩最近 100 条，但游标只在首次取 */
      if (!_fsOlderState.cursor) {
        var _items = body.querySelectorAll('.zf-fs-item');
        if (_items.length) _fsOlderState.cursor = _items[0]._fsTs || 0;
      }
      if (!_fsOlderState.cursor) { _fsOlderState.done = true; return; }
      _fsOlderState.loading = true;
      var _btn = el.querySelector('.zf-fs-older');
      if (_btn) { _btn.disabled = true; _btn.textContent = '加载中…'; }
      fetch('/api/plugin/collab/feed?team=' + encodeURIComponent(tid) + '&since=0&before_ts=' + _fsOlderState.cursor + '&limit=50')
        .then(function (r) { return r.json(); })
        .then(function (j) {
          _fsOlderState.loading = false;
          if (_btn) { _btn.disabled = false; _btn.textContent = '⬆ 加载更早'; }
          if (!j || !j.ok) { _fsOlderState.done = true; if (_btn) _btn.style.display = 'none'; return; }
          var its = (j.items || []);
          if (!its.length || j.has_more === false && !its.length) { _fsOlderState.done = true; if (_btn) _btn.style.display = 'none'; return; }
          if (j.has_more === false) _fsOlderState.done = true;
          _fsOlderState.cursor = j.oldest_ts || _fsOlderState.cursor;
          /* 滚动锚定：记住 prepend 前的滚动高度，插完恢复视口不跳 */
          var _sh0 = body.scrollHeight, _st0 = body.scrollTop;
          var _fsr = function (e, grpLabel) {
            var _who = e.codename === '_user' ? '👤 用户' : (e.codename || e.from || e.by || '?');
            var _kl = e.kind === 'inject' ? '📣 插话' : e.kind === 'note' ? '📝 便签' : e.kind === 'done' ? '🏁 完成上报' : e.kind === 'review' ? '🧾 审核' : ((e.type === 'error' || e.type === 'question') ? (e.type === 'error' ? '⛔ 错误' : '❓ 提问') : '💬 留言');
            var _to = e.kind === 'say' ? ((e.to && e.to.length) ? e.to.join('/') : '全组') : (e.to || '?');
            var d = document.createElement('div');
            d.className = 'zf-fs-item msg ' + (e.codename === '_user' ? 'user' : 'ai');
            if (e.kind && e.kind !== 'say') d.classList.add('k-' + e.kind);
            else if (e.type === 'error' || e.type === 'question') d.classList.add('k-' + e.type);
            d.setAttribute('data-cn', String(_who).toLowerCase());
            d.style.setProperty('--hue', HUE[e.codename === '_user' ? null : (e.codename || e.from || e.by)] || 210);
            d._fsTs = e.ts || 0;
            d.innerHTML = '<div class="zf-fs-meta"><span class="zf-fs-who"></span><span class="zf-fs-k"></span><span class="zf-fs-to"></span><span class="zf-fs-time"></span></div><div class="zf-fs-txt"></div>';
            d.querySelector('.zf-fs-who').textContent = _who;
            d.querySelector('.zf-fs-k').textContent = _kl;
            d.querySelector('.zf-fs-to').textContent = '→ ' + _to;
            d.querySelector('.zf-fs-time').textContent = e.ts_str || fsFmtTs(e.ts);
            d.querySelector('.zf-fs-txt').textContent = e.text || '';
            return d;
          };
          var _frag = document.createDocumentFragment();
          its.forEach(function (e) { _frag.appendChild(_fsr(e)); });
          body.insertBefore(_frag, body.firstChild);
          /* 与 fsRender 同款窗口裁剪：总量仍钳 FS_BODY_MAX（再点继续向更早翻） */
          while (body.children.length > FS_BODY_MAX) body.removeChild(body.lastChild);
          body.scrollTop = _st0 + (body.scrollHeight - _sh0);
          if (_fsOlderState.done && _btn) _btn.style.display = 'none';
        })
        .catch(function () {
          _fsOlderState.loading = false;
          if (_btn) { _btn.disabled = false; _btn.textContent = '⬆ 加载更早'; }
        });
    }
    function fsActivity() {
      var el = document.getElementById('zf-feedstream');
      if (!el) return;
      /* 【v50 翻页按钮跟随态·用户令 2026-12-07】按钮显隐随模式联动：单组态有历史可翻才显示，聚合态/取尽即隐藏 */
      try {
        var _ob = el.querySelector('.zf-fs-older');
        if (_ob) _ob.style.display = (!_fsAllMode && !_fsOlderState.done) ? 'block' : 'none';
      } catch (eOB) {}
      var now = Date.now();
      /* 【单位陷阱已修】feed 返回 ts 是 time.time() 秒（collab_channel.py L618/L1327），
         Date.now() 是毫秒——必须 *1000 再比较，否则活跃点永远不亮 */
      var br = el.querySelector('.zf-fs-breathe');
      if (br) br.classList.toggle('on', (_fsAct.lastAny || 0) * 1000 > now - 180000);
      /* 【v37 活跃点只看活窗·用户令 2026-11-30】点不再按 30 席静态铺（组员多时一排点太挤），
         改为按当前观察组实际成员动态重建：窗亡/退场成员的点直接消失，只留活窗成员；
         2min 内说过话亮起，色相随 HUE（成员名 hover 可见）。 */
      var actEl = el.querySelector('.zf-fs-act');
      if (actEl) {
        var want = {};
        var ms = (_fsFsCurMembers || {});
        Object.keys(ms).forEach(function (cn) {
          var _m = ms[cn] || {};
          if (!_m.left && (!_m.chat_id || _fsChatAlive(_m.chat_id))) want[cn] = 1;
        });
        var have = {};
        el.querySelectorAll('.zf-fs-dot').forEach(function (d0) { have[d0.getAttribute('data-code')] = 1; });
        Object.keys(have).forEach(function (cRm) { if (!want[cRm]) { var _d = el.querySelector('.zf-fs-dot[data-code="' + cRm + '"]'); if (_d) _d.remove(); } });
        Object.keys(want).forEach(function (cAd) {
          if (!have[cAd]) {
            var _nd = document.createElement('span');
            _nd.className = 'zf-fs-dot'; _nd.setAttribute('data-code', cAd);
            _nd.style.setProperty('--hue', HUE[cAd] || 210);
            _nd.title = cAd;
            actEl.insertBefore(_nd, actEl.querySelector('.zf-fs-cnt'));
          }
        });
      }
      Object.keys(_fsAct.last || {}).forEach(function (code) {
        var dot = el.querySelector('.zf-fs-dot[data-code="' + code + '"]');
        if (!dot) return;
        dot.classList.toggle('on', _fsAct.last[code] != null && _fsAct.last[code] * 1000 > now - 120000);
      });
      var cnt = el.querySelector('.zf-fs-cnt');
      if (cnt) cnt.textContent = _fsAct.total ? _fsAct.total + ' 往来' : '';
      /* 【v35 30席活跃点 2026-11-30】活跃点此前按静态 CODES 查询，30席组里第11席起永远不亮；
         改为遍历 _fsAct.last 实际键（feed 返回按真实成员聚合），不再依赖 CODES 枚举。 */
      try {
        Object.keys(_fsAct.last || {}).forEach(function (code) {
          var dot = el.querySelector('.zf-fs-dot[data-code="' + code + '"]');
          if (!dot) return;
          dot.classList.toggle('on', _fsAct.last[code] != null && _fsAct.last[code] * 1000 > now - 120000);
        });
      } catch (eAct) { /* 活跃点渲染失败不影响面板主流程 */ }
    }
    function fsTick() {
      try {
        /* 【v43 输入条跟随态同步 · bravo 2026-12-01】折叠态跟随 .zf-fs-body 隐藏（零侵入原折叠逻辑）；
            聚合「全部」/无组态禁用输入防误发；2.5s 随 tick 同步 */
        try {
          var _cmS = document.querySelector('#zf-feedstream .zf-fs-cmdbar');
          if (_cmS) {
            var _bS = document.querySelector('#zf-feedstream .zf-fs-body');
            var _fold = _bS && _bS.style.display === 'none';
            _cmS.style.display = _fold ? 'none' : 'flex';
            var _tS = null;
            try { var _bxS = (window.App && App.chatBoxes) || []; for (var iS = 0; iS < _bxS.length; iS++) { var cS = _bxS[iS]; if (cS && cS._collabTeam && cS.el && cS.el.isConnected) { _tS = cS._collabTeam; break; } } } catch (eTS) {}
            if (!_tS) { try { _tS = sessionStorage.getItem('zfFsTeam'); } catch (eSS) {} }
            if (!_tS) { try { _tS = localStorage.getItem('zf_collab_last_team'); } catch (eLS) {} }
            if (!_tS) _tS = _fsCurTeam;
            var _okS = !_fsAllMode && !!_tS;
            var _inS = _cmS.querySelector('.zf-fs-cmdin');
            if (_inS) { _inS.disabled = !_okS; _inS.placeholder = _okS ? '向全组发消息…（Enter 发送 · Shift+Enter 换行）' : '请先选择具体组（聚合「全部」态不支持发送）'; }
            var _goS = _cmS.querySelector('.zf-fs-cmdgo');
            if (_goS) _goS.disabled = !_okS;
            /* 【v43.6 对话框化】排3 选择器/🎤/🫖 同步禁用（聚合「全部」态不许选组发消息）。
               注：输入区当前组跟随正在浏览的组 tab（_fsCurTeam 回退链），v44.3 已删项目/对话选择器。 */
            if (_pS) _pS.disabled = !_okS;
            if (_tSelS) _tSelS.disabled = !_okS;
            if (_mS2 && !_mS2._micNoSup) _mS2.disabled = !_okS; /* 浏览器不支持语音时保持灰态不被误启 */
          }
        } catch (eCmS) {}
        /* 【v8.1 刷新存活·bravo 2026-11-25】页面刷新后协作窗没了 → 回退 sessionStorage 记忆的组
           继续拉流，📡 面板不再整块消失（往来是长期档案、重启也在）；本页出现新协作窗时立即跟随新窗。 */
        var boxes = (window.App && App.chatBoxes) || [];
        var team = null;
        for (var i = 0; i < boxes.length; i++) {
          var c = boxes[i];
          if (c && c._collabTeam && c.el && c.el.isConnected) { team = c._collabTeam; break; }
        }
        if (team) { try { sessionStorage.setItem('zfFsTeam', team); try { localStorage.setItem('zf_collab_last_team', team); } catch (eL) {} } catch (e) {} }
        else {
          /* 【v11.3 重启存活·alpha 2026-11-28】sessionStorage 关浏览器即清——「重启后协作面板没了」根因①。
             回退 localStorage 记忆的组（跨重启持久），组档案服务器侧本就持久，面板即刻复活可观察。 */
          try { team = sessionStorage.getItem('zfFsTeam') || null; } catch (e) {}
          if (!team) { try { team = localStorage.getItem('zf_collab_last_team') || null; } catch (e2) {} }
        /* 【v13 默认组 2026-11-28 charlie】优先回上次手动点选的组（default_team），打开面板不再随机跳组 */
        if (!team) { try { team = localStorage.getItem('zf_collab_default_team') || null; } catch (eD) {} }
        }
    /* 【v9 组队化 2026-11-28 charlie】多组切换：用户手动选过组(_fsCurTeam)则优先观察它，
           页面无该组成员窗时 feed 依旧可达（组档案服务器持久化，重启不丢）——
           这是「默认组队+重启不丢+多组切换」的闭环：观察不再被单组绑死。 */
        /* 【v17】聚合模式跨刷新恢复（sessionStorage），每 tick 读保可靠 */
        try { _fsAllMode = sessionStorage.getItem('zfFsAll') === '1'; } catch (eAm) {}
        if (!team && typeof _fsCurTeam === 'string' && _fsCurTeam) team = _fsCurTeam;
        var tabsEl = document.querySelector('#zf-feedstream .zf-fs-tabs');
        var stripEl = document.querySelector('#zf-feedstream .zf-fs-strip');
        if (!team || _fsAllMode) { /* 【v17】无活组 或 全部组聚合观察：拉 groups 渲染 tab；聚合模式循环拉各组 feed 混合上屏 */
          /* 无活组：拉一次 /groups 决定是否完全隐藏（无任何组才隐藏；有组=显示空态引导） */
          fetch('/api/plugin/collab/groups').then(function (r) { return r.json(); }).then(function (g) {
            /* 【v31 只看实存组】先过滤：只留成员窗还活着的组（历史组/窗全关组不进任何判定） */
            if (g && g.ok && g.groups) { g.groups = _fsLiveGroups(g.groups); try { _fsWhoRefresh(g.groups); } catch (eWR0) {} }
            /* 【v31 无选中自选】无选中组且有实存组 → 自动选第一个活组并立即拉取（重启后面板直接呈现活组动态） */
            if (g && g.ok && g.groups && g.groups.length && !_fsCurTeam) {
              _fsCurTeam = g.groups[0].team_id;
              try { sessionStorage.setItem('zfFsTeam', _fsCurTeam); localStorage.setItem('zf_collab_last_team', _fsCurTeam); } catch (eSel) {}
              var bSel = document.querySelector('#zf-feedstream .zf-fs-body'); if (bSel) bSel.innerHTML = '';
              try { window['_zfFsWater_' + _fsCurTeam] = 0; } catch (eSel2) {}
              setTimeout(function () { try { fsTick(); } catch (eSel3) {} }, 0);
              return;
            }
            var has = g && g.ok && g.groups && g.groups.length;
            var elX = document.getElementById('zf-feedstream');
            if (!has) {
              /* 【v27 重启保持打开·用户令 2026-11-29】无活组不再隐藏面板：面板常驻+空态引导；仅显式关闭记忆(zf_fs_open='0')才隐藏 */
              if (!elX) { try { elX = fsEnsure(); } catch (eFs0) {} }
              if (elX && localStorage.getItem('zf_fs_open') === '0') elX.style.display = 'none';
              else if (elX) {
                elX.style.display = 'flex';
                if (tabsEl) tabsEl.innerHTML = '';
                if (stripEl) stripEl.title = '当前没有活组——发起组队对话后，这里会实时滚动成员往来';
                /* 【v49 无组空态补白·用户令 2026-12-02 alpha「没有任何组时组的部分以及下面的部分要有 padding，否则别扭」】
                   无任何组时消息区不再白板塌缩：注入与组内空态同款引导卡（.zf-fs-empty 自带 18px 横向 padding），
                   CSS 侧 .zf-fs-body:empty 兜底防御（卡注入后 :empty 失效由本卡接手）；文案做成通用「暂无往来」，
                   组出现但成员零播报时同样适用不说谎；组出现后 fsTick 有组分支清 body 重拉或 fsRender 摘 .zf-fs-empty，自动让位无需手工清理。 */
                var _bsE = document.querySelector('#zf-feedstream .zf-fs-body');
                if (_bsE && !_bsE.children.length)
                  _bsE.innerHTML = '<div class="zf-fs-empty" style="padding:18px 20px;color:var(--text-3,#7a8db8);font-size:12px;line-height:1.9">😴 暂无往来消息——当前没有活组（或成员尚未播报）。发起组队对话后，成员 say、📝 便签或 🏁 完成上报会立刻出现在这里。</div>';
              }
              return;
            }
            if (!elX) { try { elX = fsEnsure(); } catch (eFs1) {} } /* 【v27 重启保持打开】无组记忆时首轮也要创建面板显示 */
            if (elX) elX.style.display = 'flex';
            /* 【v14 组名序号化·用户令 2026-11-28 charlie】tab 显示「组1/组2」短名，完整组id+任务名 hover 可见 */
            if (tabsEl) tabsEl.innerHTML = '<span class="zf-fs-tab' + (_fsAllMode ? ' on' : '') + '" data-team="__all__" title="全部组聚合观察：一次看所有组的往来流，每条消息标组名">全部</span>'
              + (g.groups.map(function (gg, gi) {
              var _act = (Date.now() / 1000 - (gg.latest_act || 0)) < 90;
              var _un = (gg.latest_act || 0) > (_fsReadTs[gg.team_id] || 0); /* 【v15 charlie】无当前组概念，全部 tab 均可亮未读 */
              var _bn = (gg.working || 0) + (gg.inj_open || 0) + (gg.pending_review || 0);
              return '<span class="zf-fs-tab" data-team="' + gg.team_id + '" title="组' + (gi + 1) + '｜' + gg.team_id + '｜' + String(gg.task || '').replace(/"/g, '&quot;').slice(0, 80) + (gg.project_dir ? '｜📁 ' + gg.project_dir : '') + '">组' + (gi + 1) /* 【v44 项目路径 hover·用户令：有路径才追加，降级=旧版】 */
                + (_bn || _act || _un ? '<i class="zf-fs-badge">' + (_act ? '<b class="zf-b-dot"></b>' : '') + (_un ? '<b class="zf-b-unread" title="有未读新消息"></b>' : '') + (_bn ? '<b class="zf-b-num">' + _bn + '</b>' : '') + '</i>' : '')
                + '</span>';
            }).join(''))
              /* 【v11 迁移 2026-11-28 alpha】原「＋独立组队」tab 与 window.prompt 系统弹窗已删
                 （用户令：独立组队不走协作组对话流，也不准用系统窗口 prompt——入口归创建对话框
                 的组队选项 app-quick-create.js qcTeamMode，画布窗形态）。 */
            if (tabsEl) tabsEl.querySelectorAll('.zf-fs-tab').forEach(function (tb) {
              tb.addEventListener('click', function () {
                var tid = tb.getAttribute('data-team');
                if (tid === '__all__') { _fsEnterAll(); return; } /* 【v17】全部组聚合观察 */
                _fsExitAll(); /* 【v17】点单组退出聚合模式 */
                _fsCurTeam = tid; /* 【v16】点击只切组：水位不在此升，由展开后的 fsTouchRead 统一消点 */ try { sessionStorage.setItem('zfFsTeam', tid); try { localStorage.setItem('zf_collab_last_team', tid); try { localStorage.setItem('zf_collab_default_team', tid); } catch (eDef) {} } catch (eL2) {} } catch (e2) {} try { window['_zfFsWater_' + tid] = 0; } catch (eW1) {} var bodyEl1 = document.querySelector('#zf-feedstream .zf-fs-body'); if (bodyEl1) bodyEl1.innerHTML = ''; try { fsTick(); } catch (eTk1) {} /* 【v20 切组即显·bravo 2026-11-28 用户令「切换组应立即切换信息」】清水位+清 body 后立即拉取，fsTick 才会按 since=0 拉新组历史全量 */
              });
            });
            /* 【v17 全部组聚合】并行拉各组 feed 混合渲染（每条标组名）；非聚合保持原引导文案 */
            if (_fsAllMode) {
              var _pending = g.groups.length;
              _fsAggAccum = 0; /* 【v34】聚合轮开始：往来总和累加器清零，fsRender 逐组累加 traffic_total */
              g.groups.forEach(function (gg, gi) {
                var t2 = gg.team_id;
                var since2 = window['_zfFsWater_' + t2] || 0;
                fetch('/api/plugin/collab/feed?team=' + encodeURIComponent(t2) + '&since=' + since2)
                  .then(function (r3) { return r3.json(); })
                  .then(function (j3) {
                    if (j3 && j3.ok) {
                      window['_zfFsWater_' + t2] = j3.server_ts || since2;
                      fsRender(j3, '组' + (gi + 1));
                    }
                    if (--_pending === 0) {
                      g.groups.forEach(function (gg2) { fsTouchRead(gg2.team_id); }); /* 【v16 口径】面板展开才升水位 */
                      fsActivity();
                      try {
                        var _be3 = document.querySelector('#zf-feedstream .zf-fs-body');
                        if (_be3 && !_be3.children.length && !document.querySelector('#zf-feedstream .zf-fs-empty'))
                          _be3.innerHTML = '<div class="zf-fs-empty" style="padding:18px;color:var(--text-3,#7a8db8);font-size:12px;line-height:1.9">😴 所有组暂无播报记录——有人 say、📝 便签或 🏁 完成上报后，这里会立刻出现消息。</div>';
                      } catch (_e3) {}
                    }
                  })
                  .catch(function () { _pending--; });
              });
              if (stripEl) {
                var _m3 = stripEl.querySelector('.zf-fs-mems');
                var _s3 = null;
                if (_m3) _m3.innerHTML = '';
                if (stripEl) { stripEl.title = '👥 全部组聚合观察 · ' + g.groups.length + ' 组（每条消息已标组名）'; }
              }
              var _bd3 = document.querySelector('#zf-feedstream .zf-fs-board');
              if (_bd3) { _bd3.style.display = 'none'; _bd3.innerHTML = ''; } /* 各组看板不同，聚合模式不混显 */
            } else {
              if (stripEl) stripEl.title = '选择一个组开始观察；独立组队曾可走「创建对话框」的组队选项';
            }
          }).catch(function () {});
          return;
        }
        try { _fsSseWatch(team); } catch (_eSse) {} /* 【v44 P0① SSE alpha】长连订阅跟随观察组；断线自动降级=本轮询链原样兜底 */
        var since = window['_zfFsWater_' + team] || 0;
        fetch('/api/plugin/collab/feed?team=' + encodeURIComponent(team) + '&since=' + since)
          .then(function (r) { return r.json(); })
          .then(function (j) {
            if (!j || !j.ok) { var e2 = document.getElementById('zf-feedstream'); if (e2 && localStorage.getItem('zf_fs_open') === '0') e2.style.display = 'none'; /* 【v27 重启保持打开】记忆组清档时不再隐藏面板，下一 tick 走无组分支空态引导 */
              /* 【v11.3 边界】记忆的组已被服务端清档（feed ok:false）→ 清掉陈旧记忆键，
                 下一 tick 走无组分支拉 /groups：仍有活组则显示组 tab 空态引导，不再被陈旧组绑死隐藏。 */
              if (j && !j.ok) { try { sessionStorage.removeItem('zfFsTeam'); } catch (e3) {} try { localStorage.removeItem('zf_collab_last_team'); } catch (e4) {} _fsCurTeam = null; }
              return; }
            window['_zfFsWater_' + team] = j.server_ts || since;
            fsTouchRead(team); /* 【v16 charlie】仅面板展开(feed区可见)才算实看：折叠时不升水位，未读蓝点保留提醒 */
            fsEnsure();
            /* 【v29 开关意图一致·用户令 2026-11-29 charlie】显式关闭记忆(zf_fs_open='0')时不强弹面板——v27「仅显式关闭才隐藏」语义补全，否则用户一旦写入关闭意图会被轮询每2.5s强弹回来 */
            if (localStorage.getItem('zf_fs_open') !== '0') document.getElementById('zf-feedstream').style.display = 'flex';
            fsRender(j);
            /* 【v13 空态文案 2026-11-28 charlie】该组无任何往来记录时给引导文案，切组不再白板 */
            try {
              var _be = document.querySelector('#zf-feedstream .zf-fs-body');
              var _nMsg = (j.says || []).length + (j.injects || []).length + (j.notes || []).length
                + (j.dones || []).length + (j.reviews || []).length + (j.say_log || []).length;
              if (_be && !_be.children.length && !_nMsg)
                _be.innerHTML = '<div class="zf-fs-empty" style="padding:18px;color:var(--text-3,#7a8db8);font-size:12px;line-height:1.9">😴 该组暂无播报记录——成员正在埋头干活（领取任务/执行动作不进往来流）。有人 say、📝 便签或 🏁 完成上报后，这里会立刻出现消息。</div>';
            } catch (_ee) {}
            fsBoard(j);
            fsPins(j);
            fsActivity();
            /* 【v9】组 tab + 成员状态条渲染（原「协作中」livebar 内容并入面板头部）：
               tab=全部活组（/groups），当前组高亮；成员条=该组成员圆点（状态着色）+最新播报一句 */
            fetch('/api/plugin/collab/groups').then(function (r2) { return r2.json(); }).then(function (g) {
              /* 【v31 只看实存组】tab/成员条/聚合流数据源统一过滤（历史组不再渲染） */
              if (g && g.ok && g.groups) { g.groups = _fsLiveGroups(g.groups); try { _fsWhoRefresh(g.groups); } catch (eWR1) {} }
              /* 【v31 选中组已亡自愈】当前观察组窗全关 → 自动切第一个实存组（治重启后残留死组往来） */
              if (_fsCurTeam && g && g.ok && g.groups && g.groups.length && !g.groups.some(function (xg) { return xg.team_id === _fsCurTeam; })) {
                _fsCurTeam = g.groups[0].team_id;
                try { sessionStorage.setItem('zfFsTeam', _fsCurTeam); localStorage.setItem('zf_collab_last_team', _fsCurTeam); } catch (eH) {}
                var bH = document.querySelector('#zf-feedstream .zf-fs-body'); if (bH) bH.innerHTML = '';
                try { window['_zfFsWater_' + _fsCurTeam] = 0; } catch (eH2) {}
                setTimeout(function () { try { fsTick(); } catch (eH3) {} }, 0);
              }
              if (!g || !g.ok || !g.groups) return;
              var tabs = tabsEl;
              if (tabs) {
                /* 【v14 组名序号化】同无组分支：tab=组1/组2…，hover 看完整组id+任务 */
                tabs.innerHTML = '<span class="zf-fs-tab" data-team="__all__" title="全部组聚合观察：一次看所有组的往来流，每条消息标组名">全部</span>'
                  + (g.groups.map(function (gg, gi) {
                  var on = gg.team_id === team ? ' on' : '';
                  var _act = (Date.now() / 1000 - (gg.latest_act || 0)) < 90;
                  var _un = gg.team_id !== team && (gg.latest_act || 0) > (_fsReadTs[gg.team_id] || 0); /* 【v15 charlie】非当前组且有新往来 → 未读蓝点 */
                  var _bn = (gg.working || 0) + (gg.inj_open || 0) + (gg.pending_review || 0);
                  return '<span class="zf-fs-tab' + on + '" data-team="' + gg.team_id + '" title="组' + (gi + 1) + '｜' + gg.team_id + '｜' + String(gg.task || '').replace(/"/g, '&quot;').slice(0, 80) + (gg.project_dir ? '｜📁 ' + gg.project_dir : '') + '">组' + (gi + 1) /* 【v44 项目路径 hover·用户令：有路径才追加，降级=旧版】 */
                    + (_bn || _act || _un ? '<i class="zf-fs-badge">' + (_act ? '<b class="zf-b-dot"></b>' : '') + (_un ? '<b class="zf-b-unread" title="有未读新消息"></b>' : '') + (_bn ? '<b class="zf-b-num">' + _bn + '</b>' : '') + '</i>' : '')
                    + '</span>';
                }).join(''))
                  + '<span class="zf-fs-tab" data-team="__spawn_removed__" style="display:none"></span>';
                /* 【v11 迁移】原「＋独立组队」tab+prompt 分支已删（同上，入口归创建对话框组队选项） */
                tabs.querySelectorAll('.zf-fs-tab').forEach(function (tb) {
                  tb.addEventListener('click', function () {
                    var tid = tb.getAttribute('data-team');
                    if (tid === '__all__') { _fsEnterAll(); return; } /* 【v17】全部组聚合观察 */
                    _fsExitAll(); /* 【v17】点单组退出聚合模式 */
                    _fsCurTeam = tid; /* 【v16】点击只切组：水位不在此升，由展开后的 fsTouchRead 统一消点 */ try { sessionStorage.setItem('zfFsTeam', tid); try { localStorage.setItem('zf_collab_last_team', tid); try { localStorage.setItem('zf_collab_default_team', tid); } catch (eDef) {} } catch (eL) {} } catch (e3) {}
                    /* 切组即换观察对象：清水位重拉，历史最近 80 条由 feed 服务端给 */
                    try { window['_zfFsWater_' + tid] = 0; } catch (e4) {}
                    var bodyEl = document.querySelector('#zf-feedstream .zf-fs-body');
                    if (bodyEl) bodyEl.innerHTML = '';
                    try { _fsSeenReset(); } catch (e5) {}
                    /* 【v15】切组清新消息提示球，从干净底部开始看新组 */
                    try { _fsNewCnt = 0; } catch (e6) {}
                    var _pp = document.querySelector('#zf-feedstream .zf-fs-newpill');
                    if (_pp) _pp.style.display = 'none';
                    try { fsTick(); } catch (eTk2) {} /* 【v20 切组即显·bravo 2026-11-28 用户令「切换组应立即切换信息」】必须在清水位/清 body 之后调：fsTick 用当前水位增量拉取，先清才拉得到新组历史全量 */
                  });
                });
              }
              var cur = null;
              for (var gi = 0; gi < g.groups.length; gi++) if (g.groups[gi].team_id === team) cur = g.groups[gi];
              try { _fsFsCurMembers = (cur && cur.members) || {}; } catch (eMC) {}
              if (stripEl) {
                var memsEl = stripEl.querySelector('.zf-fs-mems');
                if (memsEl && cur) {
                  memsEl.innerHTML = Object.keys(cur.members || {}).filter(function (cn) { var _m0 = cur.members[cn] || {}; return _m0.chat_id || _m0.left; } /* 【v32】从未绑定窗口的幽灵扩员(如重复派组并入的delta)不显示 */).map(function (cn) {
                    var mm = cur.members[cn] || {};
                    var cls = 'zf-fs-mem';
                    /* 【v22 三态】停止=退场或窗亡；待机=done/standby；工作中=默认（30s 内说话 zf-speaking 高亮覆盖） */
                    var _mmWinDead = mm.chat_id && !_fsChatAlive(mm.chat_id);
                    var _mmStopped = mm.left || _mmWinDead;
                    var _mmStandby = !_mmStopped && (mm.standby || mm.done);
                    if (_mmStopped) cls += ' zf-stopped';
                    else if (_mmStandby) cls += ' zf-standby';
                    else if (mm.done) cls += ' zf-done';
                    else if (mm.left) cls += ' zf-left';
                    var nowMs = Date.now();
                    if (_fsAct.last[cn] != null && _fsAct.last[cn] * 1000 > nowMs - 30000) cls += ' zf-speaking';
                    return '<span class="' + cls + '" data-cn="' + cn + '" style="--zf-hue:' + (HUE[cn] || 210) + '" title="' + cn + ' · ' + (_mmStopped ? '停止' : _mmStandby ? '待机中' : '工作中') + (mm.done ? ' · done已交付' : '') + '">' + cn.slice(0, 2).toUpperCase() + '</span>';
                  }).join('');
                  /* 【v22 停止入口·bravo 2026-11-28】右键成员头像=停止该协作师（用户明确操作唯一入口；member_stop 退场登记，档案保留可 join 回归）。oncontextmenu 随 innerHTML 重建重设，无累积泄漏 */
                  memsEl.oncontextmenu = function (ev) {
                    var t = ev.target && ev.target.closest ? ev.target.closest('.zf-fs-mem') : null;
                    if (!t) return;
                    ev.preventDefault();
                    var cn = (t.getAttribute('data-cn') || '').toLowerCase();
                    if (!cn || !team) return;
                    if (!window.confirm('停止协作师 ' + cn + '？\n停止=退场登记（档案保留），可重新入组复活。')) return;
                    fetch('/api/plugin/collab/member_stop', {
                      method: 'POST',
                      headers: { 'Content-Type': 'application/json' },
                      body: JSON.stringify({ team_id: team, codename: cn })
                    }).then(function (r) { return r.json(); })
                      .then(function (j) {
                        if (j && j.ok) { toast('已停止 ' + cn + '（档案保留，可重新入组）'); try { fsTick(); } catch (eS1) {} }
                        else toast('停止失败: ' + ((j && j.error) || '未知'));
                      })
                      .catch(function () { toast('停止请求发送失败'); });
                  };
                }
                if (cur && cur.task) stripEl.title = '任务：' + String(cur.task).slice(0, 60);              }
            }).catch(function () {});
          })
          .catch(function () {});
      } catch (e) {}
    }
    setInterval(function () { try { fsTick(); } catch (e) {} }, 2500);

    /* ============================================================
       【v44 P0① SSE 推送总线·alpha 2026-12-01·用户令「说话更快的沟通」】
       单组态长连订阅 /api/plugin/collab/stream：帧到达 ~1.2s 内上屏，
       2.5s 轮询链原样保留兜底（断线/服务器重启期间不丢消息）。
       安全：SSE 帧走 fsRender 同一条渲染链（_fsSeen 去重防双显防重影）；
       聚合「全部」态不订阅；面板关闭自动断连（fsTick 心跳再挂）。
       ============================================================ */
    var _fsSse = { es: null, team: null, fails: 0 };
    function _fsSseWatch(team) {
      /* 面板隐藏态：断开长连省资源；面板重开后 fsTick 每 2.5s 进本函数自动重挂 */
      var _panelEl = document.getElementById('zf-feedstream');
      if (_panelEl && _panelEl.style.display === 'none') {
        if (_fsSse.es) { try { _fsSse.es.close(); } catch (eCl) {} _fsSse.es = null; _fsSse.team = null; }
        return;
      }
      if (_fsAllMode || !team) return; /* 聚合态/无组态不订阅（聚合轮询链原样） */
      if (_fsSse.es && _fsSse.team === team) return; /* 已在订阅该组 */
      try { if (_fsSse.es) _fsSse.es.close(); } catch (e0) {}
      _fsSse.team = team;
      try {
        var es = new EventSource('/api/plugin/collab/stream?team=' + encodeURIComponent(team)
          + '&since=' + (window['_zfFsWater_' + team] || 0));
        es.onopen = function () { _fsSse.fails = 0; };
        es.onmessage = function (ev) {
          try {
            var j = JSON.parse(ev.data);
            if (!j || !j.ok) { try { es.close(); } catch (e1) {} if (_fsSse.es === es) _fsSse.es = null; return; }
            fsTouchRead(team); /* 【v16 口径】仅面板展开可见才算实看消点（SSE 与轮询同款语义） */
            fsEnsure();
            try { if (localStorage.getItem('zf_fs_open') !== '0') document.getElementById('zf-feedstream').style.display = 'flex'; } catch (eShow) {}
            fsRender(j); /* 与轮询同链渲染：_fsSeen 键去重，SSE+轮询双通道推同一消息不双显 */
            fsBoard(j);
            fsPins(j);
          } catch (e2) {}
        };
        es.onerror = function () {
          /* EventSource 原生自动重连；断网/服务器重启期间 2.5s 轮询链兜底不丢消息 */
          _fsSse.fails++;
        };
        _fsSse.es = es;
      } catch (e3) { _fsSse.es = null; }
    }
  })();
})();
