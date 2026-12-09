// ========== app-minimap-organize-dock.js - 总览 dock 段（S5 拆分自 app-minimap-organize.js）==========
// 范围：原文件 L3655-4237 原文搬移（_canvasBackendBridge 总览canvas后端桥 / buildDock 停靠条 /
//       zf-chat-hidden·zf-group-hidden 隐藏样式注入与 5s 恢复轮询 / 组隐藏联动 _applyGroupHiddenToDom）。
// 依赖：主闭包 7 符号经 window.__MO_DEPS 桥接入（bravo 剥码终审，全部只读）；
//       本文件必须在 app-minimap-organize.js 之后加载（index.html 已按此顺序挂载）。
// 口径：原文件头【⚠️ 部分作废·口径澄清】注释仍以 app-minimap-organize.js 头部为准，本段为其中「现行实现」部分。
(function() {
    'use strict';
    /* S5 拆分自 app-minimap-organize.js（原 L3655-4237 原文搬移，零逻辑改动） */
    var D = window.__MO_DEPS || {};
    var selected = D.selected, ensureDom = D.ensureDom, _collectTargets = D._collectTargets,
        render = D.render, close = D.close, toggle = D.toggle, _applyGroupHiddenToDom = D._applyGroupHiddenToDom;

    // ===== 【总览即整理 M3】canvas 后端桥：总览模式下把工具条借到画布底部 =====
    // 原理：ZFCanvasOverview 负责真窗口点选/框选/拖动（el 引用与 boxes 一致），
    //   点停靠条按钮时先把总览选择集同步进 selected → collectBoxes() 重建 boxes →
    //   再触发面板内同 id 按钮的原生 click，动作函数零改动。
    (function _canvasBackendBridge() {
        if (window.__zfMoCanvasBridge) return;
        window.__zfMoCanvasBridge = true;

        var dock = null;
        // 允许借到总览用的按钮（排除重命名/解散/×/播放/排列——依赖面板画布或语义不合）
        //   【M3 补全】放行 moGroupBtn（建组）：showNamePop 已加总览态定位兜底，命名框可正常显示。
        var ALLOW = {};   /* 分组/回收按钮已移除，总览 dock 仅借角色派发按钮 */
        // 【修复】角色按钮改按 data-role 属性放行（见 buildDock），不再依赖文字白名单 ALLOW_ROLE。

        function selectedFromOverview() {
            try {
                if (!window.ZFCanvasOverview) return 0;
                var list = window.ZFCanvasOverview.selected() || [];
                selected.clear();
                list.forEach(function (el) { selected.add(el); });
                return list.length;
            } catch (e) { return 0; }
        }

        // 【缩小整理·一排】总览态直接横向重排选中的真实对话框（chatbox），
        //   解决"对话太远根本看不到"：写真实 style.left/top（与 overview 拖动同一机制），
        //   面板里的「1排」(arrangeRows) 只改面板 boxes 数据、关面板才写回，不能用于总览态，故单列此函数。
        function arrangeRealRow(list) {
            try {
                if (!list || !list.length) return;
                if (list.length < 2) {
                    // 一排语义需≥2个才有意义；单窗点击给明确提示，避免静默无反应（与按钮 title 一致）
                    try { if (window.Toast) Toast.show('一排至少需要选择 2 个对话框'); else _dlgAlert('一排至少需要选择 2 个对话框'); } catch (eT) {}
                    return;
                }
                var items = list.map(function (el) {
                    return {
                        el: el,
                        left: parseFloat(el.style.left) || 0,
                        top: parseFloat(el.style.top) || 0,
                        w: (el.offsetWidth || 300)
                    };
                });
                // 按当前视觉顺序：先按 top 分行带、再按 left
                items.sort(function (a, b) { return (a.top - b.top) || (a.left - b.left); });
                var GAP = 40;
                var baseTop = Math.min.apply(null, items.map(function (i) { return i.top; }));
                var x = Math.min.apply(null, items.map(function (i) { return i.left; }));
                items.forEach(function (i) {
                    i.el.style.left = Math.round(x) + 'px';
                    i.el.style.top = Math.round(baseTop) + 'px';
                    /* 【错位修复 v2】同步内存态 chat.x/y：只写 el.style 不改 chat.x/y，
                       后续按 chat.x/y 落库/刷新的模块会把窗口按旧坐标写回 → 退出整理后错位。
                       （与 commitPendingToReal v7 同一口径） */
                    try {
                        var _cid = i.el.id;
                        var _acb = (window.App && window.App.chatBoxes) || [];
                        for (var ai = 0; ai < _acb.length; ai++) {
                            if (_acb[ai] && (_acb[ai].id === _cid || (_acb[ai].el && _acb[ai].el === i.el))) {
                                _acb[ai].x = Math.round(x);
                                _acb[ai].y = Math.round(baseTop);
                                break;
                            }
                        }
                    } catch (eS) {}
                    x += i.w + GAP;
                });
                // 全量持久化（复用 overview 拖动结束的保存方式，无需逐个匹配 el）
                try {
                    var boxes = (window.App && window.App.chatBoxes) || [];
                    for (var i = 0; i < boxes.length; i++) {
                        try { if (window.Store && Store.saveChatBox) Store.saveChatBox(boxes[i]); } catch (e0) {}
                    }
                } catch (e1) {}
                try { if (window.ZFCanvasOverview && ZFCanvasOverview.refresh) ZFCanvasOverview.refresh(); } catch (e2) {}
            } catch (err) { try { console.error('[整理dock] 一排重排异常:', err); } catch (e3) {} }
        }

        function buildDock() {
            ensureDom();
            if (dock) return dock;
            dock = document.createElement('div');
            dock.className = 'mo-canvas-dock';
            dock.style.cssText = 'display:none;position:fixed;left:50%;bottom:48px;transform:translateX(-50%);z-index:9002;align-items:center;gap:6px;padding:4px 6px;border-radius:14px;background:transparent;border:1px solid transparent;';
            /* 底部浮条按钮（2026-11-22 用户令 v4.1：整体加大/文字悬浮在图标上方/hover 深黑底/固定尺寸防抖动）：
               「新建」+「一排」+「隐藏」+「显示」+「省电」+「派出」+「建组」+「展开」+「总结」+「继续」+「返回·最右」（共 11 枚）：
               · bottom 演进：18px（与 #zfAppDock bottom:10px 完全叠死）→ 88px（用户嫌太靠上）→ 48px（用户令下移40px。
                 注：#zfAppDock 顶≈64px（10+4+46），48px 与其有约16px交叠区，用户实view后拍板，若冲突再微调）；
               · 按钮固定 46×46，文字走 .mo-btn-tip 绝对定位浮层（不改布局流）→ hover 零位移防抖动；
               · 新建=QuickCreate.toggle()，与双击空白/右键空白/Tab 同一入口；
               · 派出=派出团队面板（15 角色全量，弹出宿主 bottom 已同步上调）；
               · 建组/展开=原右上角 zfGrpToolbar 图标工具栏并入（app-canvas-groups.js showToolbar 已置空壳）；
               · 省电=一键批量真隐藏（P1-1 策划案 20261122，走 zf-chat-hidden 通道，流式/选中/活跃豁免，再点恢复本次的）；
               · 返回=退出缩小i整理（与 Esc 等价），固定 dock 最末（最右侧）。
               ⚠ 历史教训：改按钮数量/顺序/文字/位置务必同步本注释。 */
            // 【缩小整理·一排】追加一排按钮：把总览选中的真实对话框横向排成一行（解决对话太远看不到）
            (function () {
                var rb = document.createElement('button');
                rb.className = 'mo-btn mo-arr mo-dock-row1';
                rb.textContent = '一排';
                rb.title = '把总览中选中的（未选中则全部可见）对话框横向排成 1 排，间距 40px，解决对话太远看不到';
                rb.addEventListener('click', function (e) {
                    e.stopPropagation();
                    var n = selectedFromOverview();
                    var list = (window.ZFCanvasOverview && ZFCanvasOverview.selected && ZFCanvasOverview.selected()) || [];
                    if (!list.length) {
                        // 未选中：对全部可见 chatbox 一排
                        //   【对齐 title「全部可见」】两重通用过滤（不依赖任何隐藏态类名）：
                        //   ① offsetParent !== null 挡掉 display:none/整体脱离布局的对话框；
                        //   ② getComputedStyle(el).visibility !== 'hidden' 挡掉所有「保留布局但视觉
                        //      隐藏」的窗。canvas-lod.css 的 .lod-hidden 即用 visibility:hidden
                        //      （保留布局，offsetParent 仍非 null，第①重挡不住）。这里改用 computed
                        //      visibility 通用判定，而非硬编码 'lod-hidden' 类名 —— 这样未来若新增
                        //      任何以 visibility:hidden 隐藏窗口的态（不限类名）也会被自动排除，
                        //      彻底消除「漏排视觉隐藏窗」隐患（审核#2 前瞻观察收口，本轮修复）。
                        //      注：一排为低频点击、chatbox 数量有限，逐个 getComputedStyle 可接受。
                        try { list = Array.prototype.slice.call(document.querySelectorAll('.chatbox')).filter(function (el) { if (el.offsetParent === null) return false; try { return window.getComputedStyle(el).visibility !== 'hidden'; } catch (e1) { return true; } }); } catch (e2) { list = []; }
                    }
                    if (!list.length) {
                        try { if (window.Toast) Toast.show('没有可排的对话框'); else _dlgAlert('没有可排的对话框'); } catch (e3) {}
                        return;
                    }
                    arrangeRealRow(list);
                });
                dock.appendChild(rb);
            })();
            /* =====【隐藏/显示 v2】两个独立按钮（无图标）=====
               隐藏语义（需求拍板 2026-11-21）：
               · 无限画布普通模式 & i缩略图：真隐藏（display:none，彻底移出渲染树 → 真实提升帧率）；
               · i缩小整理模式：留框（透明占位虚线框，仍可点选/框选，不丢位置）；
               · 专注模式：同样真隐藏（不在整理模式范围内）。
               状态持久化 localStorage['zf_chat_hidden_ids']，刷新/重启不丢。 */
            (function () {
                function _sel() {
                    var list = (window.ZFCanvasOverview && ZFCanvasOverview.selected && ZFCanvasOverview.selected()) || [];
                    if (!list.length) {
                        /* 未选中：对全部可见 chatbox 生效（与「一排」按钮同一双重过滤口径） */
                        try { list = Array.prototype.slice.call(document.querySelectorAll('.chatbox')).filter(function (el) { if (el.offsetParent === null) return false; try { return window.getComputedStyle(el).visibility !== 'hidden'; } catch (e1) { return true; } }); } catch (e2) { list = []; }
                    }
                    return list;
                }
                /* 隐藏按钮 */
                var hb = document.createElement('button');
                hb.className = 'mo-btn mo-arr mo-dock-hide';
                hb.textContent = '隐藏';
                hb.title = '把总览中选中的（未选中则全部可见）对话框隐藏：普通画布与i缩略图完全不可见（真隐藏提帧率），整理模式中留透明虚线框';
                hb.addEventListener('click', function (e) {
                    e.stopPropagation();
                    var sel = _sel().filter(function (el) { return !el.classList.contains('zf-chat-hidden'); });
                    if (!sel.length) { try { if (window.Toast) Toast.show('没有可隐藏的对话框'); } catch (eT) {} return; }
                    var ids; try { ids = JSON.parse(localStorage.getItem('zf_chat_hidden_ids') || '[]'); } catch (eJ) { ids = []; }
                    sel.forEach(function (el) { el.classList.add('zf-chat-hidden'); if (ids.indexOf(el.id) < 0) ids.push(el.id); });
                    try { localStorage.setItem('zf_chat_hidden_ids', JSON.stringify(ids)); } catch (eS) {}
                    try { window.dispatchEvent(new CustomEvent('zf-chat-hidden-changed')); } catch (eE) {}
                    try { if (window.Toast) Toast.show('已隐藏 ' + sel.length + ' 个对话框：普通画布/i缩略图真隐藏（提帧率），整理模式留虚线框', true); } catch (eT2) {}
                });
                dock.appendChild(hb);
                /* 显示按钮 */
                var sb = document.createElement('button');
                sb.className = 'mo-btn mo-arr mo-dock-show';
                sb.textContent = '显示';
                sb.title = '把选中的已隐藏对话框恢复显示（未选中则恢复全部隐藏对话框）';
                sb.addEventListener('click', function (e) {
                    e.stopPropagation();
                    var picked = (window.ZFCanvasOverview && ZFCanvasOverview.selected && ZFCanvasOverview.selected()) || [];
                    var sel = picked.length ? picked.filter(function (el) { return el.classList.contains('zf-chat-hidden'); }) : Array.prototype.slice.call(document.querySelectorAll('.chatbox.zf-chat-hidden'));
                    if (!sel.length) { try { if (window.Toast) Toast.show('没有已隐藏的对话框可显示'); } catch (eT) {} return; }
                    var ids; try { ids = JSON.parse(localStorage.getItem('zf_chat_hidden_ids') || '[]'); } catch (eJ) { ids = []; }
                    sel.forEach(function (el) { el.classList.remove('zf-chat-hidden'); ids = ids.filter(function (i) { return i !== el.id; }); });
                    try { localStorage.setItem('zf_chat_hidden_ids', JSON.stringify(ids)); } catch (eS) {}
                    try { window.dispatchEvent(new CustomEvent('zf-chat-hidden-changed')); } catch (eE) {}
                    try { if (window.Toast) Toast.show('已显示 ' + sel.length + ' 个对话框', true); } catch (eT2) {}
                });
                dock.appendChild(sb);
            })();
            /* =====【P1-1 一键省电 v1 策划案 20261122】=====
               语义：把「未选中 / 未流式 / 非最近活跃」的可见对话批量走既有 zf-chat-hidden 真隐藏通道
               （display:none 移出渲染树 → 真实提帧率）；再点「省电」只恢复【本次省电隐藏】的窗，
               不动用户此前手动隐藏的。用户主动触发，不违反 2026-12「对话不隐藏」法令。
               豁免：总览选中窗、data-streaming=1 流式窗、UserSettings.last_active_chat_id 最近活跃窗、
               焦点所在窗。按钮激活态不持久化：刷新后隐藏集仍在（zf_chat_hidden_ids 持久），
               按钮回「未激活」态，用「显示」按钮即可批量恢复。 */
            (function () {
                var pb = document.createElement('button');
                pb.className = 'mo-btn mo-arr mo-dock-power';
                pb.textContent = '省电';
                pb.title = '一键省电：把未选中/未流式/非活跃的对话批量隐藏（真隐藏提帧率）；再点恢复本次隐藏的。流式中、总览选中、最近活跃的对话不受影响';
                var _myIds = null; // null=未激活；数组=本次省电新增隐藏的 id 集
                pb.addEventListener('click', function (e) {
                    e.stopPropagation();
                    var ids; try { ids = JSON.parse(localStorage.getItem('zf_chat_hidden_ids') || '[]'); } catch (eJ) { ids = []; }
                    if (_myIds === null) {
                        /* 激活：收集豁免集 → 逐窗挂 zf-chat-hidden */
                        var keep = {};
                        var sel = (window.ZFCanvasOverview && ZFCanvasOverview.selected && ZFCanvasOverview.selected()) || [];
                        sel.forEach(function (el) { keep[el.id] = 1; });
                        try {
                            var la = (window.UserSettings && UserSettings.get && UserSettings.get('last_active_chat_id')) || null;
                            if (la) keep[String(la)] = 1;
                        } catch (eU) {}
                        var boxes = document.querySelectorAll('.chatbox');
                        var hidden = 0;
                        var mine = [];
                        for (var i = 0; i < boxes.length; i++) {
                            var bx = boxes[i];
                            if (keep[bx.id]) continue;                                  // 选中/最近活跃豁免
                            if (bx.getAttribute('data-streaming') === '1') continue;    // 流式中豁免
                            if (bx.classList.contains('zf-chat-hidden')) continue;      // 已隐藏的不重复登记
                            try { if (bx.contains(document.activeElement)) continue; } catch (eF) {} // 焦点窗豁免
                            bx.classList.add('zf-chat-hidden');
                            if (ids.indexOf(bx.id) < 0) { ids.push(bx.id); mine.push(bx.id); }
                            hidden++;
                        }
                        try { localStorage.setItem('zf_chat_hidden_ids', JSON.stringify(ids)); } catch (eS) {}
                        try { window.dispatchEvent(new CustomEvent('zf-chat-hidden-changed')); } catch (eE) {}
                        _myIds = mine.length ? mine : null; // 无新增可隐藏 → 不进入激活态，按钮保持可再次点
                        try { if (window.Toast) Toast.show(hidden ? ('⚡ 已省电隐藏 ' + hidden + ' 个对话（流式/选中/活跃除外）· 再点「省电」恢复') : '没有可省电隐藏的对话（都已隐藏或全在豁免中）', true); } catch (eT) {}
                    } else {
                        /* 恢复：只恢复本次省电新增的 id，用户手动隐藏的不动 */
                        var n = 0;
                        _myIds.forEach(function (mid) {
                            var el = document.getElementById(mid);
                            if (el && el.classList.contains('zf-chat-hidden')) { el.classList.remove('zf-chat-hidden'); n++; }
                            ids = ids.filter(function (x) { return x !== mid; });
                        });
                        try { localStorage.setItem('zf_chat_hidden_ids', JSON.stringify(ids)); } catch (eS2) {}
                        try { window.dispatchEvent(new CustomEvent('zf-chat-hidden-changed')); } catch (eE2) {}
                        _myIds = null;
                        try { if (window.Toast) Toast.show('已恢复 ' + n + ' 个省电对话', true); } catch (eT2) {}
                    }
                    pb.classList.toggle('mo-power-on', _myIds !== null);
                });
                dock.appendChild(pb);
            })();
            document.body.appendChild(dock);
            /* 【复用派出团队面板·v20261103】dock 追加「☰ 派出团队」入口：点击在 dock 上方弹出
               ZFCrewPanel（15 角色全量卡通卡+叮嘱+➤），与旧 4 个快速按钮并存。
               派发接管（onDispatch）：混编 payLoad.picks × 框选目标 全组合，复用 dispatchRole
               的 roleStatus 登记 + seq*500 真串行骨架；施工队等吃 box 参数的角色以伪 box 验证。 */
            (function () {
                if (dock.__crewEntryAdded) return;
                dock.__crewEntryAdded = true;
                var cb = document.createElement('button');
                cb.className = 'mo-btn mo-arr mo-dock-crew';
                cb.textContent = '派出';
                cb.title = '打开派出团队面板（15 角色全量）：点卡通卡选人数、写一句话叮嘱、➤ 错峰派出到框选的对话';
                cb.addEventListener('click', function (e) {
                    e.stopPropagation();
                    /* 【重复标题修复 v2 20261130】已弹过（host 存活）时直接切换隐藏，不重复挂载面板 */
                    var _openHost = dock.__crewHost;
                    if (_openHost && _openHost.parentNode) {
                        if (_openHost.__docClose) window.removeEventListener('mousedown', _openHost.__docClose, true);
                        _openHost.parentNode.removeChild(_openHost);
                        dock.__crewHost = null;
                        return;
                    }
                    /* 【框选针对修复 v2】先同步总览框选到 selected 集合：
                       原来只调 collectBoxes() 不同步选中，selected 为空时 _collectTargets()
                       回退到全部对话 → 框选了部分对话却派给全部。改为：框选了 N 个 → 只派这 N 个；
                       未框选 → 提示先框选，不再静默派全部。 */
                    var nSel = selectedFromOverview();
                    if (!nSel) { try { if (window.Toast) Toast.show('请先在总览中点选/框选要派出团队的目标对话'); else _dlgAlert('请先在总览中点选/框选要派出团队的目标对话'); } catch (e3) {} return; }
                    try { collectBoxes(); } catch (e2) {}
                    var targets = _collectTargets();
                    var firstChat = targets[0];
                    /* 弹出宿主：fixed 定位浮层，dock 上方居中 */
                    var host = document.createElement('div');
                    host.style.cssText = 'position:fixed;left:50%;bottom:120px;transform:translateX(-50%);z-index:9003;max-height:70vh;overflow:auto;background:rgba(24,26,38,.95);border:1px solid rgba(120,130,160,.4);border-radius:12px;padding:8px;box-shadow:0 10px 40px rgba(0,0,0,.5);';
                    document.body.appendChild(host);
                    dock.__crewHost = host; /* 【v2】登记到 dock，供重复点击切换隐藏 */
                    var closeHost = function () { if (host.__docClose) window.removeEventListener('mousedown', host.__docClose, true); if (host.parentNode) host.parentNode.removeChild(host); dock.__crewHost = null; };
                    /* 点面板外自动关（不含 dock 自己）。
                       【空白点击关闭修复 v2 20261130】原来挂 document 捕获，但总览态
                       app-canvas-overview.js 的 mousedown 捕获处理器先注册先执行，对空白处
                       preventDefault+stopPropagation → _docClose 永远收不到事件 → 空白点击
                       关不掉。改挂 window 捕获（window 早于 document 触发），抢在 stopPropagation 之前。 */
                    setTimeout(function () {
                        var _docClose = function (ev) {
                            var _tt = ev.target;
                            /* 点在面板内或 dock（含其按钮）上：不关 */
                            if (!host.contains(_tt) && !dock.contains(_tt)) { closeHost(); window.removeEventListener('mousedown', _docClose, true); }
                        };
                        window.addEventListener('mousedown', _docClose, true);
                        host.__docClose = _docClose;
                    }, 0);
                    var dispatched = false;
                    var okMount = window.ZFCrewPanel && window.ZFCrewPanel.mountTo
                        ? ZFCrewPanel.mountTo(host, firstChat, { collapsed: false, hideHead: true, onDispatch: function (payload) {
                            dispatched = true;
                            closeHost();
                            /* 混编派发：picks{roleKey:n} × targets 全组合，复用 seq*500 真串行 + roleStatus 登记 */
                            /* 【拖拽排序 v1.1】优先按面板传来的 orderedKeys（用户拖拽排序），兼容旧面板回退 Object.keys */
                            var entries = [];
                            var _rkList = (payload.orderedKeys && payload.orderedKeys.length) ? payload.orderedKeys : Object.keys(payload.picks || {});
                            _rkList.forEach(function (rk) {
                                var n = payload.picks[rk];
                                if (!n) return;
                                var def = null;
                                (window.ZFCrewPanel && ZFCrewPanel.ROLES || []).forEach(function (r) { if (r.key === rk) def = r; });
                                if (!def) return;
                                for (var j = 0; j < n; j++) targets.forEach(function (ch) { entries.push({ def: def, chat: ch, label: def.name }); });
                            });
                            if (!entries.length) return;
                            var _run = function () {
                                var ok = 0, fail = 0, done = 0, seq = 0;
                                entries.forEach(function (en) {
                                    (function (en, delayMs) {
                                        setTimeout(function () {
                                            try {
                                                /* 伪 box 派发（与 dispatchRole 现行做法一致）；施工队走 chat 参数不吃 box */
                                                en.def.fn({ el: en.chat.el }, en.chat, 1);
                                                var prev = en.chat.roleStatus && en.chat.roleStatus.role === en.label ? en.chat.roleStatus : null;
                                                en.chat.roleStatus = { role: en.label, round: (prev ? (prev.round || 0) : 0) + 1, state: '进行中', at: Date.now() };
                                                try { Store.saveChatBox(en.chat); } catch (eS) {}
                                                ok++;
                                            } catch (eD) { fail++; }
                                            done++;
                                            if (done === entries.length) {
                                                try { if (App.toast) App.toast('派出团队混编派发完成：成功 ' + ok + ' 个' + (fail ? '，失败 ' + fail + ' 个' : ''), !fail); } catch (eT) {}
                                                try { render(); } catch (eR) {}
                                            }
                                        }, delayMs);
                                    })(en, seq * 500);
                                    seq++;
                                });
                            };
                            if (entries.length > 5) {
                                /* 复用自绘确认框风格：总数超 5 二次确认 */
                                var ov = document.createElement('div');
                                ov.style.cssText = 'position:fixed;inset:0;z-index:100000;background:rgba(0,0,0,.45);display:flex;align-items:center;justify-content:center;';
                                var dlg = document.createElement('div');
                                dlg.style.cssText = 'background:#1c2230;color:#dde5f0;border:1px solid #3a4658;border-radius:10px;padding:18px 22px;box-shadow:0 10px 40px rgba(0,0,0,.5);font:14px/1.6 system-ui;max-width:360px;';
                                dlg.innerHTML = '<div style="margin-bottom:14px;">混编派发共 ' + entries.length + ' 个新窗（' + targets.length + ' 个对话 × 多角色），确认？</div>'
                                    + '<div style="text-align:right;"><button data-c="0" style="padding:6px 18px;margin-right:8px;border-radius:8px;border:1px solid #4a5870;background:transparent;color:#8fa0b8;cursor:pointer;">取消</button>'
                                    + '<button data-c="1" style="padding:6px 18px;border-radius:8px;border:1px solid #4da3ff;background:#2b5fb0;color:#fff;cursor:pointer;">确认</button></div>';
                                ov.appendChild(dlg); document.body.appendChild(ov);
                                ov.addEventListener('click', function (ev) {
                                    var b = ev.target.closest('button'); if (!b) return;
                                    document.body.removeChild(ov);
                                    if (b.dataset.c === '1') _run();
                                });
                            } else _run();
                        } })
                        : null;
                    if (!okMount) {
                        closeHost();
                        try { if (window.Toast) Toast.show('派出团队面板模块未加载（chatbox-crew-panel.js）'); else _dlgAlert('派出团队面板模块未加载'); } catch (e4) {}
                    }
                });
                dock.appendChild(cb);
            })();
            /* 【返回按钮】dock 追加「返回」：退出总览i整理（与 Esc 等价，位置自动写回）。
               创建后先按顺序落位，最终由末尾图标化 v3 段 appendChild 收敛到 dock 最末（最右侧）。 */
            (function () {
                var xb = document.createElement('button');
                xb.className = 'mo-btn mo-arr mo-dock-exit';
                xb.textContent = '返回';
                xb.title = '返回主窗口（退出总览i整理，位置自动写回）';
                xb.addEventListener('click', function (e) {
                    e.stopPropagation();
                    try {
                        if (window.App && typeof window.App.canvasOverviewToggle === 'function') { window.App.canvasOverviewToggle(); return; }
                        if (window.MinimapOrganize && typeof window.MinimapOrganize.close === 'function') { window.MinimapOrganize.close(); }
                    } catch (e1) { try { console.error('[整理dock] 返回失败:', e1); } catch (e2) {} }
                });
                dock.appendChild(xb);
            })();
            /* 【分组操作并入 dock v2 20261121】原右上角图标工具栏（📁建组/✚展开）取消，
               按用户令改为纯文字按钮并入底部 dock 一排（现显示为「建组」「展开」两枚）。
               ⚠ 按钮顺序调整务必同步 buildDock 头部注释。 */
            (function () {
                var gb = document.createElement('button');
                gb.className = 'mo-btn mo-arr mo-dock-group';
                gb.textContent = '建组';
                gb.title = '建分组：把当前框选/点选的对话编为一组（快捷键 G）';
                gb.addEventListener('click', function (e) {
                    e.stopPropagation();
                    try {
                        if (window.ZFCanvasGroups && typeof window.ZFCanvasGroups.create === 'function') { window.ZFCanvasGroups.create(); return; }
                        try { if (window.Toast) Toast.show('分组模块未加载'); } catch (e3) {}
                    } catch (e1) { try { console.error('[整理dock] 建分组失败:', e1); } catch (e2) {} }
                });
                dock.appendChild(gb);
                var eb = document.createElement('button');
                eb.className = 'mo-btn mo-arr mo-dock-expand';
                eb.textContent = '展开';
                eb.title = '展开全部：展开所有折叠的分组卡片';
                eb.addEventListener('click', function (e) {
                    e.stopPropagation();
                    try {
                        if (window.ZFCanvasGroups && typeof window.ZFCanvasGroups.expandAll === 'function') { window.ZFCanvasGroups.expandAll(); return; }
                        try { if (window.Toast) Toast.show('分组模块未加载'); } catch (e3) {}
                    } catch (e1) { try { console.error('[整理dock] 展开全部失败:', e1); } catch (e2) {} }
                });
                dock.appendChild(eb);
            })();
            /* =====【dock 并入「总结/继续」v2 2026-11-30 用户令】=====
               框选后的总结/继续不再做成独立浮条菜单按钮（app-organize-mode.js showBar 总览态已精简为
               compact 轻提示
                【注入 v1 2026-12-13 用户令】第三枚「注入」→ window.ZFOrganize.injectFromOverview()，
                弹输入框填任务指令 → 所选上下文作背景+用户文字作指令，新开对话自动发送；），改为 dock 常驻两枚图标（位于「展开」与「返回」之间）：
               点图标 → window.ZFOrganize.runFromOverview(mode) 读取总览选中集批量总结/继续；
               新对话创建在最右侧选中对话右边缘+50px（世界坐标，与该对话 y 对齐）。
               ⚠ 历史教训：改按钮数量/顺序/文字/位置务必同步 buildDock 头部注释。 */
            (function () {
                function _orgRun(mode) {
                    try {
                        if (window.ZFOrganize && typeof window.ZFOrganize.runFromOverview === 'function') { window.ZFOrganize.runFromOverview(mode); return; }
                        try { if (window.Toast) Toast.show('总结/继续模块未加载（app-organize-mode.js）'); } catch (e3) {}
                    } catch (e1) { try { console.error('[整理dock] 总结/继续失败:', e1); } catch (e2) {} }
                }
                var ob = document.createElement('button');
                ob.className = 'mo-btn mo-arr mo-dock-orgsum';
                ob.textContent = '总结';
                ob.title = '总结选中对话：把框选/点选的全部对话内容整理成一份总结文档（新对话紧挨最右选中对话右侧 50px 创建）';
                ob.addEventListener('click', function (e) { e.stopPropagation(); _orgRun('summary'); });
                dock.appendChild(ob);
                var cb2 = document.createElement('button');
                cb2.className = 'mo-btn mo-arr mo-dock-orgcont';
                cb2.textContent = '继续';
                cb2.title = '继续选中对话：新开对话注入所选上下文，延续目标接着做（新对话紧挨最右选中对话右侧 50px 创建）';
                cb2.addEventListener('click', function (e) { e.stopPropagation(); _orgRun('continue'); });
                dock.appendChild(cb2);
                /* =====【注入文字并开始 v1 2026-12-13 用户令】=====
                   第三枚图标「注入」：弹自绘输入框填任务指令 → 确认后新开对话
                   （所选上下文作背景 + 用户输入作指令，自动发送）。实现：
                   window.ZFOrganize.injectFromOverview()（app-organize-mode.js）。 */
                var ib = document.createElement('button');
                ib.className = 'mo-btn mo-arr mo-dock-orginject';
                ib.textContent = '注入';
                ib.title = '注入文字并开始：弹输入框填写任务指令，确认后新开对话——所选对话内容作背景 + 你的文字作任务，自动发送';
                ib.addEventListener('click', function (e) {
                    e.stopPropagation();
                    try {
                        if (window.ZFOrganize && typeof window.ZFOrganize.injectFromOverview === 'function') { window.ZFOrganize.injectFromOverview(); return; }
                        try { if (window.Toast) Toast.show('注入模块未加载（app-organize-mode.js）'); } catch (e3) {}
                    } catch (e1) { try { console.error('[整理dock] 注入失败:', e1); } catch (e2) {} }
                });
                dock.appendChild(ib);
            })();
            /* 【新建对话按钮 v1 20261121】dock 追加「新建对话」：直接调 window.QuickCreate.toggle()，
               与双击空白/右键空白/Tab 完全同一入口（app-quick-create.js 的快速创建条）。 */
            (function () {
                var nb = document.createElement('button');
                nb.className = 'mo-btn mo-arr mo-dock-newchat';
                nb.textContent = '新建';
                nb.title = '新建对话：打开快速新建对话面板（与双击空白/右键空白/Tab 相同）';
                nb.addEventListener('click', function (e) {
                    e.stopPropagation();
                    try {
                        if (window.QuickCreate && typeof window.QuickCreate.toggle === 'function') { window.QuickCreate.toggle(); return; }
                        try { if (window.Toast) Toast.show('快速创建模块未加载'); } catch (e3) {}
                    } catch (e1) { try { console.error('[整理dock] 新建对话失败:', e1); } catch (e2) {} }
                });
                dock.appendChild(nb);
            })();
            /* =====【用户令 2026-12-06·批量关闭 v1·bravo】dock 追加「关闭」按钮 =====
               语义：框选（总览选中）的对话框 → 点「关闭」批量真关闭（走 App.closeChatBox 官方管线，
               含 _minimizedToTitle 最小化语义/chatbox-race 防抖/撤销记录，非粗暴 remove DOM）。
               锦上添花：①未选中时提示引导（不做全关误伤）；②流式豁免（正在思考/回答的对话不关，
               改由用户点单个窗的×手动关，防止杀掉干活中的对话）；③关闭前确认条（>3 个时弹确认，
               防手滑误删几十个对话）；④关完清空总览选区+刷新缩略图。
               入口：i缩小整理模式底部浮条（mo-canvas-dock），图标复用 dock 统一线性白线 SVG。
               等价键盘路径：总览态已支持 Delete=关闭选中（app-minimap-organize.js onKey）。 */
            (function () {
                var xb = document.createElement('button');
                xb.className = 'mo-btn mo-arr mo-dock-close';
                xb.textContent = '关闭';
                xb.title = '批量关闭：关掉总览中框选的对话框（正在思考/回答的自动豁免不关）。框选多个再点我，一键批量关闭';
                xb.addEventListener('click', function (e) {
                    e.stopPropagation();
                    try {
                        // 1. 取总览选中的对话框（与「一排/隐藏/省电」同一入口：ZFCanvasOverview.selected()）
                        var sel = (window.ZFCanvasOverview && ZFCanvasOverview.selected && ZFCanvasOverview.selected()) || [];
                        // 只留真实对话浮窗（分组头/随手标题等非 chatbox 节点忽略）
                        sel = sel.filter(function (el) { return el && el.classList && el.classList.contains('chatbox'); });
                        if (!sel.length) { try { if (window.Toast) Toast.show('先框选对话框，再点「关闭」批量关闭'); } catch (eT) {} return; }
                        // 2. 锦上添花①：流式豁免——正在思考/回答（data-streaming=1）的对话不关，防杀掉干活中的对话
                        var busy = [], ok = [];
                        sel.forEach(function (el) {
                            var isBusy = (el.getAttribute && el.getAttribute('data-streaming') === '1');
                            // 兜底：.chat-streaming 类（不同版本流式标记类名不同，双通道判断）
                            if (!isBusy && el.classList.contains('chat-streaming')) isBusy = true;
                            (isBusy ? busy : ok).push(el);
                        });
                        if (!ok.length) {
                            try { if (window.Toast) Toast.show('选中的 ' + busy.length + ' 个对话正在思考/回答中，已全部豁免不关'); } catch (eT2) {}
                            return;
                        }
                        // 3. 锦上添花②：关>3 个时二次确认，防手滑误删
                        var doClose = function () {
                            var closed = 0;
                            ok.forEach(function (el) {
                                try {
                                    // el ↔ chat 对象映射：主路径 c.el === el 直连（App.chatBoxes[].el 即 DOM 元素引用），id 匹配仅兜底
                                    var cid = el._zfChatId != null ? el._zfChatId : el.id;
                                    var chat = null;
                                    ((window.App && App.chatBoxes) || []).forEach(function (c) {
                                        if (c && (String(c.id) === String(cid) || c.el === el)) { chat = c; }
                                    });
                                    if (chat && typeof window.App.closeChatBox === 'function' && document.body.contains(chat.el)) {
                                        window.App.closeChatBox(chat); closed++;
                                    }
                                } catch (e1) { try { console.warn('[整理dock] 关闭单个对话失败:', e1); } catch (e2) {} }
                            });
                            // 4. 锦上添花③：清空总览选区 + 刷新（关闭是 220ms 动画后才移除 DOM，立即 refresh 会被关闲中元素污染）
                            try { if (window.ZFCanvasOverview && ZFCanvasOverview.clearSel) ZFCanvasOverview.clearSel(); } catch (e3) {}
                            setTimeout(function () {
                                try { if (window.ZFCanvasOverview && ZFCanvasOverview.refresh) ZFCanvasOverview.refresh(); } catch (e4) {}
                            }, 300);
                            var tip = '已关闭 ' + closed + ' 个对话框';
                            if (busy.length) tip += '；' + busy.length + ' 个正在思考/回答已豁免';
                            try { if (window.Toast) Toast.show(tip, true); } catch (eT3) {}
                        };
                        if (ok.length > 3) {
                            var msgC = '确定关闭选中的 ' + ok.length + ' 个对话框？' + (busy.length ? '\n（另有 ' + busy.length + ' 个正在思考/回答中，将自动豁免）' : '');
                            var askC = (typeof ConfirmDialog !== 'undefined' && ConfirmDialog.confirm)
                                ? ConfirmDialog.confirm({ title: '批量关闭对话框', message: msgC, okText: '关闭', danger: true })
                                : (typeof _dlgConfirm === 'function' ? _dlgConfirm(msgC) : null);
                            if (!askC) return;   /* 弹窗组件不可用时不执行（安全档，杜绝原生 confirm） */
                            askC.then(function (okc) { if (okc) doClose(); });
                            return;
                        }
                        doClose();
                    } catch (e0) { try { console.error('[整理dock] 批量关闭失败:', e0); } catch (e2) {} }
                });
                dock.appendChild(xb);
            })();
            /* =====【用户令 2026-11-22·图标化 v4】新建最左 + 返回最右 + 大图标纯透明默认态 =====
               · 新建 insertBefore 到 dock 首位；返回 appendChild 到 dock 最末（最右侧）；
               · 每枚 .mo-btn 固定 46×46（防 hover 抖动关键：尺寸恒定 → dock 总宽不变 → 居中平移不发生）；
               · 注入 22×22 线性 SVG 白线图标（stroke:currentColor，带投影保证浅色画布可读）；
               · 默认态：无背景无边框纯图标；
               · hover 态：深黑底（rgba(8,11,18,.85)）+白描边浮现——用户反馈浅蓝底看不清；图标微放大；
               · 文字走 .mo-btn-tip 绝对定位浮层（图标上方黑底白字），完全不进布局流 → 零抖动；
               · !important 压制 theme-paper-fix.css 的 [data-theme="light"] .mo-btn 浅底规则。 */
            (function () {
                var NS = 'http://www.w3.org/2000/svg';
                var ICONS = {
                    'mo-dock-newchat': '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
                    'mo-dock-close': '<path d="M4 6h16M8 6V4h8v2M6 6l1.5 14h9L18 6M10 10v6M14 10v6"/>',
                    'mo-dock-row1': '<rect x="3" y="9" width="5" height="6" rx="1"/><rect x="9.5" y="9" width="5" height="6" rx="1"/><rect x="16" y="9" width="5" height="6" rx="1"/>',
                    'mo-dock-hide': '<path d="M3 3l18 18"/><path d="M10.6 5.2A9.5 9.5 0 0 1 12 5c7 0 10 7 10 7a17.5 17.5 0 0 1-3.2 4.3M6.2 6.2A16.8 16.8 0 0 0 2 12s3 7 10 7a9.7 9.7 0 0 0 4-.8"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
                    'mo-dock-show': '<path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>',
                    'mo-dock-crew': '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.8-3.5 3.4-5.5 6.5-5.5s5.7 2 6.5 5.5"/><circle cx="17" cy="9" r="2.5"/><path d="M16.5 14.6c2.6.4 4.4 2.2 5 5.4"/>',
                    'mo-dock-exit': '<path d="M19 12H5"/><path d="M11 6l-6 6 6 6"/>',
                    'mo-dock-group': '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><path d="M12 10.5v5M9.5 13h5"/>',
                    'mo-dock-expand': '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
                    'mo-dock-power': '<path d="M13 2L6 13h5l-1 9 7-12h-5z"/>',
                    /* 总结=文档清单 / 继续=圆圈内播放三角 */
                    'mo-dock-orgsum': '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 8h6M9 12h6M9 16h4"/>',
                    'mo-dock-orgcont': '<circle cx="12" cy="12" r="9"/><path d="M10 8.5l6 3.5-6 3.5z"/>',
                    /* 【注入 v1 2026-12-13】纸+笔：矩形纸 + 斜置笔杆与笔尖 */
                    'mo-dock-orginject': '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8.5 15.5l1-3.2 5.8-5.8 2.2 2.2-5.8 5.8z"/>'
                };
                /* 顺序收敛：新建最左、返回最右（用户令 2026-11-22，与创建顺序解耦） */
                var nc = dock.querySelector('.mo-dock-newchat');
                if (nc && dock.firstChild !== nc) dock.insertBefore(nc, dock.firstChild);
                var xb = dock.querySelector('.mo-dock-exit');
                if (xb && dock.lastChild !== xb) dock.appendChild(xb);
                /* 统一样式：固定尺寸大图标，hover 深黑底 + 图标上方文字浮层（零布局位移） */
                if (!document.getElementById('zf-dock-icon-style')) {
                    var st = document.createElement('style');
                    st.id = 'zf-dock-icon-style';
                    st.textContent =
                        '.mo-canvas-dock .mo-btn{position:relative;display:flex;align-items:center;justify-content:center;width:46px;height:46px;padding:0;background:transparent !important;border:1px solid transparent !important;border-radius:12px;color:rgba(255,255,255,.92) !important;cursor:pointer;overflow:visible;transition:background-color .22s ease,border-color .22s ease,color .22s ease,box-shadow .22s ease,transform .22s cubic-bezier(.22,.61,.36,1);}' +
                        '.mo-canvas-dock .mo-btn svg{width:22px;height:22px;display:block;filter:drop-shadow(0 1px 2px rgba(0,0,0,.55));transition:transform .22s cubic-bezier(.34,1.56,.64,1);}' +
                        '.mo-canvas-dock .mo-btn svg *{fill:none;stroke:currentColor;stroke-width:1.8;stroke-linecap:round;stroke-linejoin:round;}' +
                        '.mo-canvas-dock .mo-btn .mo-btn-tip{position:absolute;bottom:calc(100% + 8px);left:50%;transform:translate(-50%,4px);padding:5px 10px;border-radius:8px;background:rgba(8,10,16,.92) !important;border:1px solid rgba(255,255,255,.18);color:#fff !important;font-size:13px;line-height:1;white-space:nowrap;opacity:0;pointer-events:none;box-shadow:0 4px 14px rgba(0,0,0,.45);transition:opacity .18s ease,transform .22s cubic-bezier(.22,.61,.36,1);}' +
                        '.mo-canvas-dock .mo-btn:hover{background:rgba(8,11,18,.85) !important;border-color:rgba(255,255,255,.25) !important;color:#fff !important;box-shadow:0 6px 18px rgba(0,0,0,.5);}' +
                        '.mo-canvas-dock .mo-btn:hover svg{transform:scale(1.08);}' +
                        '.mo-canvas-dock .mo-btn:hover .mo-btn-tip,.mo-canvas-dock .mo-btn:focus-visible .mo-btn-tip{opacity:1;transform:translate(-50%,0);}' +
                        '.mo-canvas-dock .mo-btn:active{transform:scale(.94);box-shadow:0 2px 8px rgba(0,0,0,.3);}' +
                        /* 【P1-1 省电激活态】蓝底提示当前处于省电（批量隐藏）状态 */
                        '.mo-canvas-dock .mo-btn.mo-power-on{background:rgba(40,110,230,.5) !important;border-color:rgba(120,180,255,.65) !important;}';
                    document.head.appendChild(st);
                }
                /* 逐按钮注入图标 + 文字包浮层 span（已注入过跳过，防 dock 重建后重复） */
                Array.prototype.forEach.call(dock.querySelectorAll('.mo-btn'), function (btn) {
                    if (btn.__iconDone) return;
                    var cls = '';
                    for (var k in ICONS) { if (btn.classList.contains(k)) { cls = k; break; } }
                    if (!cls) return;
                    var svg = document.createElementNS(NS, 'svg');
                    svg.setAttribute('viewBox', '0 0 24 24');
                    svg.setAttribute('aria-hidden', 'true');
                    svg.innerHTML = ICONS[cls];
                    btn.insertBefore(svg, btn.firstChild);
                    /* 裸文字节点移出布局流，包成 span.mo-btn-tip（图标上方悬浮文字） */
                    Array.prototype.slice.call(btn.childNodes).forEach(function (n) {
                        if (n.nodeType === 3 && n.textContent.trim()) {
                            btn.removeChild(n);
                            var sp = document.createElement('span');
                            sp.className = 'mo-btn-tip';
                            sp.textContent = n.textContent.trim();
                            btn.appendChild(sp);
                        }
                    });
                    btn.__iconDone = true;
                });
            })();
            return dock;
        }

        function showDock(v) {
            if (v) {
                buildDock();
                // 【防御】面板 overlay 整树重渲染后 __srcBtn 可能失联，重建 dock 保证引用新鲜
                if (dock && (!dock.isConnected || Array.prototype.some.call(dock.children, function (c) { return c.__srcBtn && !c.__srcBtn.isConnected; }))) {
                    dock.remove(); dock = null; buildDock();
                }
                dock.style.display = 'flex';
            }
            else if (dock) dock.style.display = 'none';
        }

        window.addEventListener('wb-canvas-change', function (e) {
            showDock(!!(e.detail && e.detail.on));
        });

        /* =====【隐藏/显示 v1】样式注入 + 启动恢复（挂在此 IIFE 内，与 dock 同生命周期） ===== */
        (function () {
            /* 1) 注入全局样式（一次性）【现行口径：v3 全模式真隐藏，策划案 20261122 §三#4】：
               · 无限画布普通模式 & i缩略图 & 专注模式 & i缩小整理模式：一律 display:none →
                 彻底移出渲染树，真实提升帧率（下方 v3 注释为准）。
               · 【过时说明，勿照此还原】v1/v2 曾让整理模式「留虚线框」，v3 已取消；
                 「留虚线框占位」语义现在由另一通道 .qn-gone 承担（css/qn-gone-hidden.css，
                 visibility:hidden+content-visibility:hidden+pointer-events:none）。 */
            var st = document.createElement('style');
            st.id = 'zf-chat-hidden-style';
            st.textContent =
                'body:not(.zf-overview-mode) .chatbox.zf-chat-hidden{display:none !important;}' +
                'body.zf-overview-mode .chatbox.zf-chat-hidden{display:none !important;}' +
                /* 【组隐藏联动 v1】折叠/隐藏组的成员：在无限画布普通模式与i导航中同款真隐藏（display:none 跳过渲染 → 真实提帧率），整理模式中留 content-visibility:hidden 虚线框 */
                'body:not(.zf-overview-mode) .chatbox.zf-group-hidden{display:none !important;}' +
                'body.zf-overview-mode .chatbox.zf-group-hidden{display:none !important;}' +
                /* 【v3 整理模式也真隐藏】隐藏对话 display:none 彻底移出渲染树（真实提帧率）；
                   整理模式中的「已隐藏·虚线框」占位提示随之取消——需要恢复时用「显示」按钮/框选恢复，功能不受影响（类名与 localStorage 机制不变）。 */
            document.head.appendChild(st);

            /* 2) 启动/运行期恢复：按 localStorage 的 id 集合给对应 chatbox 补挂 zf-chat-hidden 类。
               节点可能晚于本脚本挂载（异步创建/恢复会话），用低频轮询兜底（5s，低调不抢帧）。 */
            function _readIds() { try { return JSON.parse(localStorage.getItem('zf_chat_hidden_ids') || '[]'); } catch (e) { return []; } }
            function applyHiddenToDom() {
                var ids = _readIds();
                if (!ids.length) return;
                var boxes = document.querySelectorAll('.chatbox');
                for (var i = 0; i < boxes.length; i++) {
                    if (ids.indexOf(boxes[i].id) >= 0 && !boxes[i].classList.contains('zf-chat-hidden')) boxes[i].classList.add('zf-chat-hidden');
                }
            }
            applyHiddenToDom();
            setInterval(applyHiddenToDom, 5000);
            window.addEventListener('zf-chat-hidden-changed', applyHiddenToDom);
            /* 【组隐藏联动 v1】折叠/隐藏组类同步：启动一次+低频轮询兜底（组晚于 chatbox 挂载场景），saveGroups 实时驱动 */
            try { if (typeof _applyGroupHiddenToDom === 'function') { _applyGroupHiddenToDom(); setInterval(_applyGroupHiddenToDom, 5000); } } catch (eG) {}

            /* 3) 防呆：localStorage 里有 id 但画布已无该对话（被关闭）→ 清理孤儿 id */
            setInterval(function () {
                var ids = _readIds();
                if (!ids.length) return;
                var alive = {};
                document.querySelectorAll('.chatbox').forEach(function (el) { alive[el.id] = 1; });
                /* 【策划案 20261123·三种模式积累性修复 #21】以数据层判活：会话恢复是异步的（数据先于 DOM 就绪），
                   只看 DOM 会把「尚未渲染出来」的隐藏对话当成已删除而清掉它的隐藏状态。
                   App.chatBoxes 与已保存记录一并算作存活。 */
                try {
                    ((window.App && App.chatBoxes) || []).forEach(function (b) { if (b && b.id != null) alive[String(b.id)] = 1; });
                    ((typeof Store !== 'undefined' && Store.data && Store.data.chatBoxes) || []).forEach(function (b) { if (b && b.id != null) alive[String(b.id)] = 1; });
                } catch (eA) {}
                var kept = ids.filter(function (i) { return alive[i]; });
                if (kept.length !== ids.length) { try { localStorage.setItem('zf_chat_hidden_ids', JSON.stringify(kept)); } catch (e) {} }
            }, 15000);
        })();
    })();
})();